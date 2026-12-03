"""Қатысу, басшы есебі және демонстрациялық өздігінен сатып алу."""
from datetime import date, datetime, time, timedelta
from uuid import uuid4

from flask import Blueprint, abort, current_app, flash, redirect, render_template, request, session, url_for
from sqlalchemy import func
from sqlalchemy.exc import IntegrityError
from werkzeug.security import generate_password_hash

from .models import Attendance, AuditEvent, Client, Membership, MembershipFreeze, Payment, PurchaseOrder, TrainingBooking, TrainingSession, TrialRequest, User, db
from .security import limiter, normalize_contact, roles_required

operations = Blueprint("operations", __name__)
PLANS = {
    "basic": {"name": "Негізгі · 8 келу", "amount": 18000, "visits": 8, "days": 30},
    "unlimited": {"name": "Лимитсіз · 30 күн", "amount": 24000, "visits": None, "days": 30},
}


def current_client():
    user = db.get_or_404(User, session["user_id"])
    return Client.query.filter_by(contact=user.login).first_or_404()


@operations.post("/trial")
@limiter.limit("3 per hour")
def request_trial():
    if not current_app.config["TRIAL_REQUESTS_ENABLED"]:
        abort(503)
    name = request.form.get("full_name", "").strip()[:160]
    contact = normalize_contact(request.form.get("contact", ""))[:120]
    direction = request.form.get("direction", "")
    if not name or not contact or direction not in {"strength", "yoga", "boxing", "functional"} or request.form.get("consent") != "yes":
        abort(400)
    db.session.add(TrialRequest(full_name=name, contact=contact, direction=direction))
    db.session.commit()
    flash("Өтінім қабылданды. Бұл демо орта: нақты клубтан қоңырау түспейді.", "success")
    return redirect(url_for("web.index", _anchor="trial"))


@operations.post("/trial/<int:trial_id>/handled")
@roles_required("admin")
def handle_trial(trial_id):
    item = db.get_or_404(TrialRequest, trial_id)
    item.handled = True
    db.session.commit()
    return redirect(url_for("operations.staff"))


@operations.post("/memberships/<int:membership_id>/freeze")
@roles_required("client")
def freeze_membership(membership_id):
    client = current_client()
    membership = Membership.query.filter_by(id=membership_id, client_id=client.id).with_for_update().first_or_404()
    if membership.status != "active" or membership.freezes or not Payment.query.filter_by(membership_id=membership.id, status="paid").first():
        abort(409)
    now = datetime.now()
    today = now.date()
    resumes_at = datetime.combine(today + timedelta(days=7), time.min)
    if TrainingBooking.query.join(TrainingSession).filter(TrainingBooking.client_id == client.id, TrainingBooking.active.is_(True), TrainingSession.starts_at >= now, TrainingSession.starts_at < resumes_at).first():
        abort(409, description="Алдағы жеті күнге жазылған сабақты алдымен тоқтатыңыз.")
    membership.ends_on += timedelta(days=7)
    db.session.add(MembershipFreeze(membership_id=membership.id, starts_on=today, ends_on=today + timedelta(days=6)))
    try:
        db.session.commit()
    except IntegrityError:
        db.session.rollback()
        if MembershipFreeze.query.filter_by(membership_id=membership_id).first():
            abort(409)
        raise
    flash("Абонемент жеті күнге мұздатылды; аяқталу мерзімі жеті күнге ұзартылды.", "success")
    return redirect(url_for("web.portal"))


@operations.get("/staff")
@roles_required("admin", "coach")
def staff():
    query = TrainingSession.query
    if session["role"] == "coach":
        query = query.filter_by(coach_user_id=session["user_id"])
    return render_template("staff.html", trainings=query.order_by(TrainingSession.starts_at.desc()).limit(100).all(), clients=Client.query.all() if session["role"] == "admin" else [], now=datetime.now(), trial_requests=TrialRequest.query.order_by(TrialRequest.id.desc()).limit(30).all() if session["role"] == "admin" else [])


@operations.post("/staff/users")
@roles_required("admin")
def create_staff():
    role = request.form.get("role")
    login = normalize_contact(request.form.get("login", ""))
    password = request.form.get("password", "")
    if role not in {"coach", "manager"} or not 1 <= len(login) <= 80 or len(password) < 12:
        abort(400)
    db.session.add(User(login=login, password_hash=generate_password_hash(password), role=role))
    try:
        db.session.commit()
    except IntegrityError:
        db.session.rollback()
        abort(409)
    return redirect(url_for("operations.staff"))


def owned_training(training_id):
    training = db.get_or_404(TrainingSession, training_id)
    if session["role"] == "coach" and training.coach_user_id != session["user_id"]:
        abort(403)
    return training


@operations.get("/staff/sessions/<int:training_id>")
@roles_required("admin", "coach")
def roster(training_id):
    training = owned_training(training_id)
    bookings = TrainingBooking.query.filter_by(session_id=training.id, active=True).all()
    attended = {a.booking_id for a in Attendance.query.filter(Attendance.booking_id.in_([b.id for b in bookings])).all()}
    return render_template("roster.html", training=training, bookings=bookings, attended=attended, started=training.starts_at <= datetime.now())


@operations.post("/attendance")
@roles_required("admin", "coach")
def attend():
    request_id = request.form.get("request_id", "")[:80]
    if not request_id:
        abort(400)
    booking_id = request.form.get("booking_id", type=int)
    booking = db.get_or_404(TrainingBooking, booking_id) if booking_id else None
    when = date.today()
    if booking:
        training = owned_training(booking.session_id)
        if not booking.active or training.starts_at > datetime.now():
            abort(409)
        client_id, when = booking.client_id, training.starts_at.date()
    else:
        if session["role"] != "admin":
            abort(403)
        client_id = request.form.get("client_id", type=int)
    destination = url_for("operations.roster", training_id=booking.session_id) if booking else url_for("operations.staff")
    previous = Attendance.query.filter_by(request_id=request_id).first()
    if previous:
        if previous.client_id != client_id or previous.booking_id != booking_id:
            abort(409)
        return redirect(destination)
    if booking and Attendance.query.filter_by(booking_id=booking.id).first():
        return redirect(destination)
    membership = Membership.query.filter(Membership.client_id == client_id, Membership.starts_on <= when, Membership.ends_on >= when).filter(db.or_(Membership.unlimited.is_(True), Membership.remaining_visits > 0)).filter(~Membership.freezes.any(db.and_(MembershipFreeze.starts_on <= when, MembershipFreeze.ends_on >= when))).order_by(Membership.ends_on).with_for_update().first()
    if not membership:
        abort(409, description="Жарамды абонемент немесе келу қалдығы жоқ.")
    if not membership.unlimited:
        changed = Membership.query.filter(Membership.id == membership.id, Membership.remaining_visits > 0).update({Membership.remaining_visits: Membership.remaining_visits - 1})
        if not changed:
            db.session.rollback()
            abort(409)
    db.session.add(Attendance(client_id=client_id, membership_id=membership.id, booking_id=booking_id, actor_id=session["user_id"], request_id=request_id))
    try:
        db.session.commit()
    except IntegrityError:
        db.session.rollback()
        # Бір уақытта қайталанған сұрау лимитті екінші рет шегермейді.
        repeated = Attendance.query.filter_by(request_id=request_id, client_id=client_id, booking_id=booking_id).first()
        if not repeated and not (booking_id and Attendance.query.filter_by(booking_id=booking_id).first()):
            abort(409)
    flash("Қатысу тіркелді.", "success")
    return redirect(destination)


@operations.get("/reports")
@roles_required("admin", "manager")
def reports():
    try:
        start = date.fromisoformat(request.args.get("start", date.today().replace(day=1).isoformat()))
        end = date.fromisoformat(request.args.get("end", date.today().isoformat()))
        if end < start or end == date.max or (end - start).days > 366:
            raise ValueError
    except ValueError:
        abort(400)
    until = end + timedelta(days=1)
    visits = Attendance.query.filter(Attendance.created_at >= start, Attendance.created_at < until).all()
    revenue = db.session.scalar(db.select(func.coalesce(func.sum(Payment.amount), 0)).where(Payment.status == "paid", Payment.created_at >= start, Payment.created_at < until))
    active = db.session.scalar(db.select(func.count(func.distinct(Membership.client_id))).where(Membership.starts_on <= end, Membership.ends_on >= end, db.or_(Membership.unlimited.is_(True), Membership.remaining_visits > 0)))
    daily = db.session.query(func.date(Payment.created_at), func.sum(Payment.amount)).filter(Payment.status == "paid", Payment.created_at >= start, Payment.created_at < until).group_by(func.date(Payment.created_at)).all()
    return render_template("reports.html", start=start, end=end, active=active, revenue=revenue, group=sum(v.booking_id is not None for v in visits), free=sum(v.booking_id is None for v in visits), daily=daily)


@operations.get("/audit")
@roles_required("manager")
def audit():
    query = AuditEvent.query
    entity_id = request.args.get("entity_id", type=int)
    if entity_id is not None:
        query = query.filter_by(entity_id=entity_id)
    return render_template("audit.html", events=query.order_by(AuditEvent.id.desc()).limit(200).all())


@operations.post("/checkout")
@roles_required("client")
def checkout():
    if not current_app.config["DEMO_PAYMENTS"]:
        abort(503, description="Демо төлем өшірілген.")
    client = current_client()
    plan_id, gateway = request.form.get("plan_id"), request.form.get("gateway")
    request_id = request.form.get("request_id", "")[:80]
    if plan_id not in PLANS or gateway not in {"kaspi-demo", "halyk-demo"} or not request_id:
        abort(400)
    order = PurchaseOrder.query.filter_by(request_id=request_id).first()
    if order and (order.client_id != client.id or order.plan_id != plan_id or order.gateway != gateway):
        abort(409)
    if not order:
        order = PurchaseOrder(client_id=client.id, plan_id=plan_id, amount=PLANS[plan_id]["amount"], gateway=gateway, request_id=request_id)
        db.session.add(order)
        try:
            db.session.commit()
        except IntegrityError:
            db.session.rollback()
            order = PurchaseOrder.query.filter_by(request_id=request_id).first()
            if not order or (order.client_id, order.plan_id, order.gateway) != (client.id, plan_id, gateway):
                abort(409)
    return redirect(url_for("operations.order", order_id=order.id))


@operations.route("/orders/<int:order_id>", methods=["GET", "POST"])
@roles_required("client")
def order(order_id):
    client = current_client()
    order = PurchaseOrder.query.filter_by(id=order_id, client_id=client.id).with_for_update().first_or_404()
    if request.method == "POST":
        if not current_app.config["DEMO_PAYMENTS"]:
            abort(503)
        if order.status == "pending":
            # Шартты жаңарту SQLite-де де екі төлемнің қатар өтуін тоқтатады.
            changed = PurchaseOrder.query.filter_by(id=order.id, status="pending").update({PurchaseOrder.status: "paid"})
            if not changed:
                db.session.rollback()
                return redirect(url_for("web.schedule"))
            # Different orders for the same client must allocate periods in sequence.
            db.session.execute(db.select(Client.id).where(Client.id == client.id).with_for_update())
            plan = PLANS[order.plan_id]
            latest = db.session.scalar(db.select(func.max(Membership.ends_on)).where(Membership.client_id == client.id))
            start = max(date.today(), latest + timedelta(days=1)) if latest else date.today()
            membership = Membership(client_id=client.id, starts_on=start, ends_on=start + timedelta(days=plan["days"] - 1), unlimited=plan["visits"] is None, remaining_visits=plan["visits"], request_id="order-" + order.request_id)
            db.session.add(membership)
            db.session.flush()
            db.session.add(Payment(membership=membership, amount=order.amount, status="paid", external_reference="DEMO-" + order.gateway + "-" + str(order.id), request_id="order-" + order.request_id))
            order.membership_id = membership.id
            db.session.commit()
        flash("Демо төлем расталды. Енді кестеден сабақ таңдаңыз.", "success")
        return redirect(url_for("web.schedule"))
    if order.membership_id:
        membership = db.session.get(Membership, order.membership_id)
        starts_on, ends_on = membership.starts_on, membership.ends_on
    else:
        latest = db.session.scalar(db.select(func.max(Membership.ends_on)).where(Membership.client_id == client.id))
        starts_on = max(date.today(), latest + timedelta(days=1)) if latest else date.today()
        ends_on = starts_on + timedelta(days=PLANS[order.plan_id]["days"] - 1)
    return render_template("order.html", order=order, starts_on=starts_on, ends_on=ends_on)


@operations.app_context_processor
def shared_context():
    return {"plans": PLANS, "new_request_id": lambda: uuid4().hex, "coach_accounts": User.query.filter_by(role="coach", active=True).all() if session.get("role") == "admin" else []}
