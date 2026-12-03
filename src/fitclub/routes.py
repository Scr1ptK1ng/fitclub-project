from __future__ import annotations

import re
from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation
from functools import wraps
from itertools import groupby, islice
from pathlib import Path
from uuid import uuid4
from urllib.parse import urlsplit

from flask import Blueprint, current_app, flash, jsonify, redirect, render_template, request, session, url_for
from sqlalchemy import func, or_, text
from sqlalchemy.exc import IntegrityError
from werkzeug.security import check_password_hash, generate_password_hash

from .models import Attendance, Client, Membership, Payment, PurchaseOrder, TrainingBooking, TrainingSession, User, db
from .pm_radar import load_pm_radar_context
from .club_assistant import answer_question, ask_groq_assistant, is_groq_configured, sanitize_question
from .security import limiter, normalize_contact, roles_required


web = Blueprint("web", __name__)

KZ_MONTHS = {
    1: "ҚАҢТАР",
    2: "АҚПАН",
    3: "НАУРЫЗ",
    4: "СӘУІР",
    5: "МАМЫР",
    6: "МАУСЫМ",
    7: "ШІЛДЕ",
    8: "ТАМЫЗ",
    9: "ҚЫРКҮЙЕК",
    10: "ҚАЗАН",
    11: "ҚАРАША",
    12: "ЖЕЛТОҚСАН",
}

CLIENT_THEMES = {"forest": "Түнгі лайм", "sand": "Қола", "ocean": "Мұз"}
CLIENT_DIRECTIONS = {"all": "Барлық бағыт", "strength": "Күш", "yoga": "Йога", "boxing": "Бокс", "functional": "Функционалдық"}
DIRECTION_WORDS = {
    "strength": ("күш", "сил"),
    "yoga": ("йога", "стретч"),
    "boxing": ("бокс",),
    "functional": ("функционал",),
}


def preferred_training(item: TrainingSession, direction: str) -> bool:
    return any(word in item.title.casefold() for word in DIRECTION_WORDS.get(direction, ()))


def bookable_memberships(client_id: int):
    return Membership.query.filter(
        Membership.client_id == client_id,
        Membership.payments.any(Payment.status == "paid"),
        db.or_(Membership.unlimited.is_(True), Membership.remaining_visits > 0),
    ).options(db.selectinload(Membership.freezes))


def covers_training(membership: Membership, training: TrainingSession) -> bool:
    day = training.starts_at.date()
    return membership.starts_on <= day <= membership.ends_on and not any(
        freeze.starts_on <= day <= freeze.ends_on for freeze in membership.freezes
    )


def authentication_destination() -> str:
    destination = request.form.get("next", request.args.get("next", ""))
    try:
        parsed = urlsplit(destination)
    except ValueError:
        return ""
    if parsed.scheme or parsed.netloc or parsed.path not in {"/schedule", "/portal"}:
        return ""
    return parsed.geturl()


@web.get("/health")
def health():
    """Return readiness only when the application can query its database."""
    try:
        # A transport-only SELECT 1 would still pass against an empty SQLite
        # file. Query a required table so readiness also covers schema setup.
        db.session.execute(text('SELECT 1 FROM "user" LIMIT 1'))
    except Exception:
        db.session.rollback()
        return jsonify(status="unavailable", database="unavailable"), 503
    return jsonify(status="ok", database="ok"), 200


def admin_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if not session.get("user_id"):
            return redirect(url_for("web.login"))
        if session.get("role") != "admin":
            return "Forbidden", 403
        return view(*args, **kwargs)

    return wrapped


@web.route("/")
def index():
    from .operations import PLANS
    upcoming = TrainingSession.query.filter(TrainingSession.starts_at >= datetime.now()).order_by(TrainingSession.starts_at).limit(3).all()
    return render_template("home.html", upcoming=upcoming, plans=PLANS)


@web.route("/help", methods=["GET", "POST"])
@limiter.limit("15 per minute", methods=["POST"])
def club_help():
    question = request.form.get("question", "").strip()[:500] if request.method == "POST" else ""
    language = "ru" if request.form.get("language") == "ru" else "kk"
    groq_enabled = is_groq_configured()
    result = None
    if question and groq_enabled:
        from .operations import PLANS

        now = datetime.now()
        upcoming_free = (
            TrainingSession.query.filter(
                TrainingSession.starts_at > now,
                TrainingSession.booked_count < TrainingSession.capacity,
            )
            .order_by(TrainingSession.starts_at)
            .limit(8)
            .all()
        )
        schedule_lines = [
            f"- {item.title} ({item.coach}): {item.starts_at:%d.%m %H:%M}, бос орын: {item.capacity - item.booked_count}/{item.capacity}"
            for item in upcoming_free
        ]
        plans_lines = [
            f"- {plan['name']}: {plan['amount']} ₸ ({'лимитсіз, 30 күн' if key == 'unlimited' else str(plan.get('visits', 8)) + ' келу, 30 күн'})"
            for key, plan in PLANS.items()
        ]
        result = ask_groq_assistant(question, language=language, schedule_lines=schedule_lines, plans_lines=plans_lines)

    if question and result is None:
        result = answer_question(question, language)
        normalized = question.casefold()
        asks_about_classes = any(word in normalized for word in ("сабақ", "жаттығу", "кесте", "заняти", "трениров", "расписан"))
        asks_for_list = any(word in normalized for word in ("қандай", "қай", "алдағы", "бос", "какие", "сегодня", "завтра", "вечер", "свободн", "ближайш", "бүгін", "ертең", "кешке"))
        if result and (not result["fallback"] or asks_about_classes and asks_for_list) and asks_about_classes and asks_for_list:
            now = datetime.now()
            available = TrainingSession.query.filter(
                TrainingSession.starts_at > now,
                TrainingSession.booked_count < TrainingSession.capacity,
            ).order_by(TrainingSession.starts_at).all()
            if any(word in normalized for word in ("завтра", "ертең")):
                available = [item for item in available if item.starts_at.date() == (now + timedelta(days=1)).date()]
            elif any(word in normalized for word in ("сегодня", "бүгін")):
                available = [item for item in available if item.starts_at.date() == now.date()]
            if any(word in normalized for word in ("вечер", "кешке")):
                available = [item for item in available if item.starts_at.hour >= 17]
            available = available[:3]
            result = {
                "answer": (
                    ("Ближайшие занятия со свободными местами: " if language == "ru" else "Алдағы бос сабақтар: ")
                    + "\n".join(
                        f"{item.title} — {item.starts_at:%d.%m %H:%M} "
                        + (f"({item.capacity - item.booked_count} свободных мест)" if language == "ru" else f"({item.capacity - item.booked_count} бос орын)")
                        for item in available
                    )
                ) if available else (
                    "На это время свободных занятий нет. Проверьте расписание позже."
                    if language == "ru" else "Бұл уақытқа жарияланған бос сабақ жоқ. Кестені кейінірек тексеріңіз."
                ),
                "source": "schedule",
                "score": 1.0,
                "fallback": False,
            }
        elif result and not result["fallback"] and any(word in normalized for word in ("ұсын", "таңда", "қай тариф", "подбери тариф", "какой тариф")):
            if result["source"] == "membership":
                from .operations import PLANS
                match = re.search(r"\d+", question)
                count = int(match.group()) if match else None
                if count is not None and 0 < count <= 31:
                    plan = PLANS["basic" if count <= 8 else "unlimited"]
                    result = {**result, "answer": (
                        f"Для {count} посещений в месяц подойдёт демо тариф {plan['name']} ({plan['amount']} ₸). Условия уточните у клуба."
                        if language == "ru" else
                        f"Айына {count} келу жоспары үшін бастапқы нұсқа: {plan['name']} ({plan['amount']} ₸). Тариф шарттарын клуб әкімшісінен нақтылаңыз."
                    )}
            elif result["source"] in {"schedule", "booking", "availability"}:
                available = TrainingSession.query.filter(TrainingSession.starts_at > datetime.now(), TrainingSession.booked_count < TrainingSession.capacity).order_by(TrainingSession.starts_at).limit(3).all()
                result = {**result, "answer": (
                    ("Ближайшие свободные занятия: " if language == "ru" else "Алдағы бос сабақтар: ")
                    + "\n".join(f"{item.title} — {item.starts_at:%d.%m %H:%M}" for item in available)
                ) if available else (
                    "Сейчас свободных занятий нет. Проверьте расписание позже."
                    if language == "ru" else "Қазір жарияланған бос сабақ жоқ. Кестені кейінірек тексеріңіз."
                )}
    return render_template("help.html", result=result, language=language, groq_enabled=groq_enabled, question=sanitize_question(question))


@web.get("/schedule")
def schedule():
    upcoming = TrainingSession.query.filter(TrainingSession.starts_at > datetime.now()).order_by(TrainingSession.starts_at, TrainingSession.id)
    client = None
    booked_ids = set()
    if session.get("role") == "client" and session.get("user_id"):
        user = db.session.get(User, session["user_id"])
        if user:
            client = Client.query.filter_by(contact=user.login).first()
        if client:
            booked_ids = {item.session_id for item in TrainingBooking.query.filter_by(client_id=client.id, active=True).all()}
    direction = request.args.get("direction", "all")
    if direction not in CLIENT_DIRECTIONS:
        direction = "all"
    only_available = request.args.get("available") == "1"
    if only_available:
        upcoming = upcoming.filter(or_(TrainingSession.booked_count < TrainingSession.capacity, TrainingSession.id.in_(booked_ids)))
    if direction == "all":
        sessions = upcoming.limit(50).all()
    else:
        # SQLite's default case conversion does not handle Cyrillic titles.
        matches = (item for item in upcoming.yield_per(50) if preferred_training(item, direction))
        sessions = list(islice(matches, 50))
    eligible = bookable_memberships(client.id).all() if client else []
    bookable_ids = {item.id for item in sessions if any(covers_training(membership, item) for membership in eligible)}
    days = [(day, list(items)) for day, items in groupby(sessions, key=lambda item: item.starts_at.date())]
    return render_template("schedule.html", days=days, booked_ids=booked_ids, bookable_ids=bookable_ids, direction=direction, directions=CLIENT_DIRECTIONS, only_available=only_available, session_count=len(sessions))


@web.route("/schedule/new", methods=["GET", "POST"])
@admin_required
def new_training_session():
    if request.method == "POST":
        try:
            title = request.form.get("title", "").strip()
            coach = request.form.get("coach", "").strip()
            starts_at = datetime.fromisoformat(request.form.get("starts_at", ""))
            duration = int(request.form.get("duration_minutes", ""))
            capacity = int(request.form.get("capacity", ""))
            if not 1 <= len(title) <= 120 or not 1 <= len(coach) <= 120 or starts_at.tzinfo is not None:
                raise ValueError("invalid session")
            if starts_at <= datetime.now() or not 0 < duration <= 2_147_483_647 or not 0 < capacity <= 2_147_483_647:
                raise ValueError("invalid session")
            ends_at = starts_at + timedelta(minutes=duration)
            coach_id = request.form.get("coach_user_id", type=int)
            if coach_id:
                coach_user = User.query.filter_by(id=coach_id, role="coach", active=True).with_for_update().first()
                if not coach_user:
                    raise ValueError("coach")
            elif not current_app.testing:
                raise ValueError("coach")
            existing_sessions = TrainingSession.query.filter_by(coach_user_id=coach_id).all() if coach_id else TrainingSession.query.filter_by(coach=coach).all()
            if any(item.starts_at < ends_at and item.starts_at + timedelta(minutes=item.duration_minutes) > starts_at for item in existing_sessions):
                raise ValueError("overlap")
        except (ValueError, OverflowError):
            flash("Атауы, жаттықтырушы, болашақ уақыт, ұзақтығы және орын санын тексеріңіз.", "error")
            return render_template("training-form.html", values=request.form), 400
        db.session.add(TrainingSession(title=title, coach=coach, coach_user_id=coach_id, starts_at=starts_at, duration_minutes=duration, capacity=capacity))
        db.session.commit()
        flash("Жаттығу кестеге қосылды.", "success")
        return redirect(url_for("web.schedule"))
    return render_template("training-form.html", values={})


@web.post("/schedule/<int:session_id>/book")
def book_training(session_id: int):
    destination = "web.portal" if request.form.get("return_to") == "portal" and session.get("role") == "client" else "web.schedule"
    if session.get("role") == "admin" and request.form.get("return_to") == "staff":
        destination = "operations.staff"
    if not session.get("user_id"):
        return redirect(url_for("web.login"))
    if session.get("role") not in {"client", "admin"}:
        return "Forbidden", 403
    user = db.session.get(User, session["user_id"])
    client = db.get_or_404(Client, request.form.get("client_id", type=int)) if session["role"] == "admin" else Client.query.filter_by(contact=user.login).first_or_404()
    training = db.get_or_404(TrainingSession, session_id)
    if training.starts_at <= datetime.now():
        flash("Бұл жаттығуға жазылу аяқталды.", "error")
        return redirect(url_for(destination))
    existing = TrainingBooking.query.filter_by(session_id=session_id, client_id=client.id).first()
    if existing and existing.active:
        flash("Сіз бұл жаттығуға бұрын жазылдыңыз.", "success")
        return redirect(url_for(destination))
    if not any(covers_training(membership, training) for membership in bookable_memberships(client.id)):
        flash("Жазылу үшін жаттығу күнінде жарамды, төленген абонемент қажет.", "error")
        return redirect(url_for(destination))
    try:
        if existing:
            claimed = TrainingBooking.query.filter_by(id=existing.id, active=False).update({TrainingBooking.active: True})
            if not claimed:
                db.session.rollback()
                flash("Сіз бұл жаттығуға бұрын жазылдыңыз.", "success")
                return redirect(url_for(destination))
        else:
            db.session.add(TrainingBooking(session_id=session_id, client_id=client.id))
            db.session.flush()
        changed = TrainingSession.query.filter(
            TrainingSession.id == session_id,
            TrainingSession.booked_count < TrainingSession.capacity,
            TrainingSession.starts_at > datetime.now(),
        ).update({TrainingSession.booked_count: TrainingSession.booked_count + 1}, synchronize_session=False)
        if not changed:
            db.session.rollback()
            flash("Бос орын қалмады немесе жазылу аяқталды.", "error")
            return redirect(url_for(destination))
        db.session.commit()
    except IntegrityError:
        db.session.rollback()
        flash("Жазылу қазір орындалмады. Қайталап көріңіз.", "error")
        return redirect(url_for(destination))
    flash("Жаттығуға жазылдыңыз.", "success")
    return redirect(url_for(destination))


@web.post("/schedule/<int:session_id>/cancel")
def cancel_training(session_id: int):
    destination = "web.portal" if request.form.get("return_to") == "portal" and session.get("role") == "client" else "web.schedule"
    if not session.get("user_id"):
        return redirect(url_for("web.login"))
    if session.get("role") not in {"client", "admin"}:
        return "Forbidden", 403
    user = db.session.get(User, session["user_id"])
    client = db.get_or_404(Client, request.form.get("client_id", type=int)) if session["role"] == "admin" else Client.query.filter_by(contact=user.login).first_or_404()
    booking = TrainingBooking.query.filter_by(session_id=session_id, client_id=client.id, active=True).first()
    if booking and booking.session.starts_at > datetime.now():
        changed = TrainingBooking.query.filter_by(id=booking.id, active=True).update({TrainingBooking.active: False})
        if changed:
            TrainingSession.query.filter_by(id=session_id).update({TrainingSession.booked_count: TrainingSession.booked_count - 1})
        db.session.commit()
        flash("Жазылу тоқтатылды.", "success")
    if session["role"] == "admin" and request.form.get("return_to") == "roster":
        return redirect(url_for("operations.roster", training_id=session_id))
    return redirect(url_for(destination))


@web.route("/login", methods=["GET", "POST"])
@limiter.limit("5 per minute", methods=["POST"])
def login():
    next_page = authentication_destination()
    if request.method == "POST":
        login_value = normalize_contact(request.form.get("login", ""))
        password = request.form.get("password", "")
        user = User.query.filter_by(login=login_value, active=True).first()
        if user and check_password_hash(user.password_hash, password):
            session.clear()
            session["user_id"] = user.id
            session["role"] = user.role
            if user.role == "client":
                client = Client.query.filter_by(contact=user.login).first()
                if client:
                    session["display_theme"] = client.display_theme
                    session["motion_enabled"] = client.motion_enabled
            destinations = {"admin": "web.dashboard", "manager": "operations.reports", "coach": "operations.staff", "client": "web.portal"}
            if user.role == "client" and next_page:
                return redirect(next_page)
            return redirect(url_for(destinations[user.role]))
        flash("Кіру деректері қате.", "error")
    return render_template("login.html", next_page=next_page)


@web.route("/register", methods=["GET", "POST"])
@limiter.limit("3 per minute", methods=["POST"])
def register():
    next_page = authentication_destination()
    selected_plan = request.form.get("plan", request.args.get("plan", ""))
    values = {
        "full_name": request.form.get("full_name", "").strip(),
        "contact": normalize_contact(request.form.get("contact", "")),
    }
    if request.method == "POST":
        password = request.form.get("password", "")
        if selected_plan and selected_plan not in {"basic", "unlimited"}:
            flash("Тарифті қайта таңдаңыз.", "error")
            return render_template("register.html", values=values, selected_plan=selected_plan, next_page=next_page), 400
        contact_is_valid = len(values["contact"]) <= 80 and bool(re.fullmatch(r"\+7\d{10}|[^@\s]+@[^@\s]+\.[^@\s]+", values["contact"]))
        if not 2 <= len(values["full_name"]) <= 160 or not contact_is_valid:
            flash("Аты-жөніңізді және дұрыс телефон нөмірін не email енгізіңіз.", "error")
            return render_template("register.html", values=values, selected_plan=selected_plan, next_page=next_page), 400
        if len(password) < 8:
            flash("Құпиясөз кемінде 8 таңбадан тұруы тиіс.", "error")
            return render_template("register.html", values=values, selected_plan=selected_plan, next_page=next_page), 400
        if User.query.filter_by(login=values["contact"]).first() or Client.query.filter_by(contact=values["contact"]).first():
            flash("Бұл байланыс бұрын тіркелген.", "error")
            return render_template("register.html", values=values, selected_plan=selected_plan, next_page=next_page), 409
        account = User(login=values["contact"], password_hash=generate_password_hash(password), role="client")
        client = Client(full_name=values["full_name"], contact=values["contact"])
        db.session.add_all([client, account])
        order = None
        try:
            if selected_plan and current_app.config["DEMO_PAYMENTS"]:
                from .operations import PLANS

                db.session.flush()
                order = PurchaseOrder(client_id=client.id, plan_id=selected_plan, amount=PLANS[selected_plan]["amount"], gateway="kaspi-demo", request_id=uuid4().hex)
                db.session.add(order)
            db.session.commit()
        except IntegrityError:
            db.session.rollback()
            flash("Бұл байланыс бұрын тіркелген.", "error")
            return render_template("register.html", values=values, selected_plan=selected_plan, next_page=next_page), 409
        session.clear()
        session["user_id"] = account.id
        session["role"] = "client"
        session["display_theme"] = "forest"
        session["motion_enabled"] = True
        flash("Тіркелу сәтті аяқталды. Қош келдіңіз!", "success")
        if order:
            return redirect(url_for("operations.order", order_id=order.id))
        if selected_plan:
            return redirect(url_for("web.portal", plan=selected_plan, _anchor="tariffs"))
        return redirect(next_page or url_for("web.portal"))
    return render_template("register.html", values=values, selected_plan=selected_plan, next_page=next_page)


@web.post("/logout")
def logout():
    session.clear()
    return redirect(url_for("web.login"))


@web.route("/dashboard")
@roles_required("admin", "manager")
def dashboard():
    today = date.today()
    today_label = f"{today.day} {KZ_MONTHS[today.month]} · {today.year}"
    client_count = db.session.scalar(db.select(func.count(Client.id))) or 0
    active_memberships_list = [
        item for item in Membership.query.filter(Membership.starts_on <= today, Membership.ends_on >= today)
        .order_by(Membership.ends_on.asc()).all() if item.status == "active"
    ]
    active_memberships = len(active_memberships_list)
    expiring_soon = []
    for item in active_memberships_list:
        days_left = (item.ends_on - today).days
        low_visits = (not item.unlimited) and item.remaining_visits is not None and item.remaining_visits <= 3
        if days_left <= 7 or low_visits:
            expiring_soon.append({"membership": item, "days_left": days_left, "low_visits": low_visits})
        if len(expiring_soon) >= 6:
            break
    month_start = date(today.year, today.month, 1)
    paid_total = db.session.scalar(db.select(func.coalesce(func.sum(Payment.amount), 0)).where(Payment.status == "paid", Payment.created_at >= month_start)) or 0
    recent_clients = Client.query.order_by(Client.created_at.desc()).limit(5).all()
    return render_template(
        "dashboard.html",
        today=today,
        today_label=today_label,
        client_count=client_count,
        active_memberships=active_memberships,
        expiring_soon=expiring_soon,
        paid_total=paid_total,
        pending_payments=Payment.query.filter_by(status="pending").count(),
        recent_clients=recent_clients,
    )


@web.route("/pm-radar")
@admin_required
def pm_radar():
    repo_root = Path(__file__).resolve().parents[2]
    context = load_pm_radar_context(repo_root)
    return render_template("pm-radar.html", standalone=False, **context)


@web.route("/portal")
def portal():
    if not session.get("user_id"):
        return redirect(url_for("web.login"))
    if session.get("role") != "client":
        return redirect(url_for({
            "admin": "web.dashboard",
            "coach": "operations.staff",
            "manager": "operations.reports",
        }[session["role"]]))
    today = date.today()
    user = db.session.get(User, session["user_id"])
    client = Client.query.filter_by(contact=user.login).first_or_404()
    memberships = Membership.query.filter_by(client_id=client.id).order_by(Membership.ends_on.desc()).all()
    attendance = Attendance.query.filter_by(client_id=client.id).order_by(Attendance.created_at.desc()).limit(5).all()
    booked_rows = TrainingBooking.query.join(TrainingSession).filter(TrainingBooking.client_id == client.id, TrainingBooking.active.is_(True), TrainingSession.starts_at >= datetime.now()).order_by(TrainingSession.starts_at).all()
    booked = {item.session_id for item in booked_rows}
    upcoming = TrainingSession.query.filter(TrainingSession.starts_at >= datetime.now()).order_by(TrainingSession.starts_at).limit(12).all()
    if client.preferred_direction != "all":
        upcoming.sort(key=lambda item: (not preferred_training(item, client.preferred_direction), item.starts_at))
    upcoming = upcoming[:4]
    eligible = bookable_memberships(client.id).all()
    bookable_ids = {item.id for item in upcoming if any(covers_training(membership, item) for membership in eligible)}
    current = next((item for item in memberships if item.starts_on <= today <= item.ends_on), memberships[0] if memberships else None)
    days_remaining = max((current.ends_on - today).days, 0) if current and current.ends_on >= today else 0
    total_days = max((current.ends_on - current.starts_on).days, 1) if current else 30
    ring_progress = min(max(round(days_remaining * 100 / total_days), 0), 100) if current and current.status == "active" else 0
    return render_template(
        "portal.html",
        client=client,
        memberships=memberships,
        attendance=attendance,
        attendance_count=Attendance.query.filter_by(client_id=client.id).count(),
        upcoming=upcoming,
        booked=booked,
        booked_rows=booked_rows,
        bookable_ids=bookable_ids,
        current=current,
        today=today,
        days_remaining=days_remaining,
        total_days=total_days,
        ring_progress=ring_progress,
        preferred_direction_label=CLIENT_DIRECTIONS.get(client.preferred_direction, CLIENT_DIRECTIONS["all"]),
    )


@web.route("/portal/settings", methods=["GET", "POST"])
@roles_required("client")
def portal_settings():
    user = db.session.get(User, session["user_id"])
    client = Client.query.filter_by(contact=user.login).first_or_404()
    if request.method == "POST":
        full_name = request.form.get("full_name", client.full_name).strip()
        theme = request.form.get("theme", "")
        direction = request.form.get("direction", "")
        motion = request.form.get("motion", "")
        if not 2 <= len(full_name) <= 160 or theme not in CLIENT_THEMES or direction not in CLIENT_DIRECTIONS or motion not in {"on", "off"}:
            flash("Баптаулардағы мәндерді қайта таңдаңыз.", "error")
            return render_template("portal-settings.html", client=client, themes=CLIENT_THEMES, directions=CLIENT_DIRECTIONS), 400
        client.full_name = full_name
        client.display_theme = theme
        client.preferred_direction = direction
        client.motion_enabled = motion == "on"
        db.session.commit()
        session["display_theme"] = theme
        session["motion_enabled"] = client.motion_enabled
        flash("Баптаулар сақталды.", "success")
        return redirect(url_for("web.portal_settings"))
    return render_template("portal-settings.html", client=client, themes=CLIENT_THEMES, directions=CLIENT_DIRECTIONS)


@web.route("/clients")
@admin_required
def clients():
    today = date.today()
    query = request.args.get("q", "").strip()
    status_filter = request.args.get("status", "all").strip() or "all"
    all_clients = Client.query.order_by(Client.created_at.desc()).all()

    def _latest_membership(person: Client):
        return max(person.memberships, key=lambda m: m.ends_on) if person.memberships else None

    def _latest_payment(membership: Membership | None):
        if not membership or not membership.payments:
            return None
        return max(membership.payments, key=lambda p: p.created_at)

    total_count = len(all_clients)
    active_count = 0
    pending_count = 0
    for person in all_clients:
        latest_m = _latest_membership(person)
        if latest_m and latest_m.status == "active":
            active_count += 1
        latest_p = _latest_payment(latest_m)
        if latest_p and latest_p.status == "pending":
            pending_count += 1

    if query:
        pattern = f"%{query}%"
        items = Client.query.filter(or_(Client.full_name.ilike(pattern), Client.contact.ilike(pattern))).order_by(Client.full_name).all()
    else:
        items = all_clients

    if status_filter in {"active", "expired", "pending", "none"}:
        filtered = []
        for person in items:
            latest_m = _latest_membership(person)
            latest_p = _latest_payment(latest_m)
            if status_filter == "active" and latest_m and latest_m.status == "active":
                filtered.append(person)
            elif status_filter == "expired" and latest_m and latest_m.status == "expired":
                filtered.append(person)
            elif status_filter == "pending" and latest_p and latest_p.status == "pending":
                filtered.append(person)
            elif status_filter == "none" and not latest_m:
                filtered.append(person)
        items = filtered

    return render_template(
        "clients.html",
        clients=items,
        query=query,
        status_filter=status_filter,
        today=today,
        total_count=total_count,
        active_count=active_count,
        pending_count=pending_count,
    )


@web.route("/clients/<int:client_id>")
@admin_required
def client_detail(client_id: int):
    client = db.get_or_404(Client, client_id)
    memberships = Membership.query.filter_by(client_id=client.id).order_by(Membership.ends_on.desc()).all()
    payments = Payment.query.join(Membership).filter(Membership.client_id == client.id).order_by(Payment.created_at.desc()).all()
    return render_template("client-detail.html", client=client, memberships=memberships, payments=payments, today=date.today())


@web.route("/clients/new", methods=["GET", "POST"])
@admin_required
def new_client():
    values = {"full_name": request.form.get("full_name", "").strip(), "contact": normalize_contact(request.form.get("contact", ""))}
    if request.method == "POST":
        if not 1 <= len(values["full_name"]) <= 160 or not 1 <= len(values["contact"]) <= 120:
            flash("Аты-жөні мен байланыс міндетті.", "error")
            return render_template("client-form.html", values=values), 400
        if Client.query.filter_by(contact=values["contact"]).first():
            flash("Бұл байланыспен клиент бар. Ықтимал дубль.", "error")
            return render_template("client-form.html", values=values), 409
        db.session.add(Client(**values))
        try:
            db.session.commit()
        except IntegrityError:
            db.session.rollback()
            flash("Бұл байланыспен клиент бар. Ықтимал дубль.", "error")
            return render_template("client-form.html", values=values), 409
        flash("Клиент тіркелді.", "success")
        return redirect(url_for("web.clients", q=values["contact"]))
    return render_template("client-form.html", values=values)


@web.route("/clients/<int:client_id>/memberships/new", methods=["GET", "POST"])
@admin_required
def new_membership(client_id: int):
    client = db.get_or_404(Client, client_id)
    today = date.today()
    if request.method == "POST":
        values = {
            "starts_on": request.form.get("starts_on", ""),
            "ends_on": request.form.get("ends_on", ""),
            "kind": request.form.get("kind", "limited"),
            "remaining_visits": request.form.get("remaining_visits", ""),
        }
        try:
            starts_on = date.fromisoformat(values["starts_on"])
            ends_on = date.fromisoformat(values["ends_on"])
            unlimited = values["kind"] == "unlimited"
            remaining = None if unlimited else int(values["remaining_visits"])
            if values["kind"] not in {"limited", "unlimited"} or ends_on < starts_on:
                raise ValueError("date-order")
            if not unlimited and not 0 < remaining <= 2_147_483_647:
                raise ValueError("visit-count")
        except (TypeError, ValueError):
            flash("Күндерді және лимитті абонемент үшін оң келу санын тексеріңіз.", "error")
            return render_template("membership-form.html", client=client, values=values, today=today), 400
        db.session.add(Membership(client=client, starts_on=starts_on, ends_on=ends_on, unlimited=unlimited, remaining_visits=remaining))
        db.session.commit()
        flash("Абонемент ашылды.", "success")
        return redirect(url_for("web.clients", q=client.contact))
    values = {
        "starts_on": today.isoformat(),
        "ends_on": (today + timedelta(days=30)).isoformat(),
        "kind": "limited",
        "remaining_visits": "12",
    }
    return render_template("membership-form.html", client=client, values=values, today=today)


@web.route("/memberships/<int:membership_id>/extend", methods=["GET", "POST"])
@admin_required
def extend_membership(membership_id: int):
    previous = db.get_or_404(Membership, membership_id)
    if previous.ends_on == date.max:
        flash("Бұл абонементті ұзарту мүмкін емес.", "error")
        return redirect(url_for("web.client_detail", client_id=previous.client_id))
    min_start = previous.ends_on + timedelta(days=1)
    if request.method == "POST":
        values = {
            "starts_on": request.form.get("starts_on", ""),
            "ends_on": request.form.get("ends_on", ""),
            "request_id": request.form.get("request_id", "").strip(),
        }
        try:
            starts_on = date.fromisoformat(values["starts_on"])
            ends_on = date.fromisoformat(values["ends_on"])
            if not 1 <= len(values["request_id"]) <= 80 or ends_on < starts_on or starts_on < min_start:
                raise ValueError("invalid-extension")
        except (TypeError, ValueError):
            flash("Request ID және алдыңғы кезеңнен кейінгі дұрыс күндер қажет.", "error")
            return render_template("membership-extend.html", previous=previous, values=values, min_start=min_start), 400
        existing = Membership.query.filter_by(request_id=values["request_id"]).first()
        if not existing:
            db.session.add(Membership(
                client=previous.client,
                starts_on=starts_on,
                ends_on=ends_on,
                unlimited=previous.unlimited,
                remaining_visits=previous.remaining_visits,
                request_id=values["request_id"],
            ))
            try:
                db.session.commit()
            except IntegrityError:
                db.session.rollback()
                existing = Membership.query.filter_by(request_id=values["request_id"]).first()
                if not existing:
                    raise
        if existing:
            if (existing.client_id, existing.starts_on, existing.ends_on) != (previous.client_id, starts_on, ends_on):
                flash("Request ID басқа ұзарту сұрауына тиесілі.", "error")
                return render_template("membership-extend.html", previous=previous, values=values, min_start=min_start), 409
            flash("Бұл сұрау бұрын өңделген; екінші кезең жасалмады.", "success")
        else:
            flash("Абонемент ұзартылды; бұрынғы кезең тарихта сақталды.", "success")
        return redirect(url_for("web.clients", q=previous.client.contact))
    values = {
        "starts_on": min_start.isoformat(),
        "ends_on": date.fromordinal(min(min_start.toordinal() + 30, date.max.toordinal())).isoformat(),
        "request_id": f"ext-{previous.id}-{uuid4().hex[:6]}",
    }
    return render_template("membership-extend.html", previous=previous, values=values, min_start=min_start)


@web.route("/memberships/<int:membership_id>/payments/new", methods=["GET", "POST"])
@admin_required
def new_payment(membership_id: int):
    membership = db.get_or_404(Membership, membership_id)
    if request.method == "POST":
        values = {
            "amount": request.form.get("amount", ""),
            "status": request.form.get("status", "paid"),
            "external_reference": request.form.get("external_reference", "").strip(),
            "request_id": request.form.get("request_id", "").strip(),
        }
        try:
            amount = Decimal(values["amount"])
            if (
                not amount.is_finite()
                or not Decimal("0.01") <= amount <= Decimal("9999999999.99")
                or amount != round(amount, 2)
                or not 1 <= len(values["external_reference"]) <= 120
                or not 1 <= len(values["request_id"]) <= 80
            ):
                raise ValueError("invalid-payment")
            if values["status"] not in {"paid", "pending", "cancelled"}:
                raise ValueError("invalid-status")
        except (InvalidOperation, ValueError):
            flash("Оң сома, сыртқы сілтеме, request ID және дұрыс күй қажет.", "error")
            return render_template("payment-form.html", membership=membership, values=values), 400
        payment_values = dict(
            membership_id=membership.id, amount=amount, status=values["status"],
            external_reference=values["external_reference"], request_id=values["request_id"],
        )
        existing = Payment.query.filter_by(request_id=values["request_id"]).first()
        if not existing:
            db.session.add(Payment(**payment_values))
            try:
                db.session.commit()
            except IntegrityError:
                db.session.rollback()
                existing = Payment.query.filter_by(request_id=values["request_id"]).first()
                if not existing:
                    raise
        if existing:
            if any(getattr(existing, key) != value for key, value in payment_values.items()):
                flash("Request ID басқа төлемге тиесілі.", "error")
                return render_template("payment-form.html", membership=membership, values=values), 409
            flash("Бұл төлем сұрауы бұрын өңделген; қайталама төлем жасалмады.", "success")
        else:
            flash("Төлем күйі тіркелді.", "success")
        return redirect(url_for("web.clients", q=membership.client.contact))
    values = {
        "amount": "",
        "status": "paid",
        "external_reference": f"KASPI-{date.today().strftime('%Y%m%d')}-{membership.id:03d}",
        "request_id": f"pay-{membership.id}-{uuid4().hex[:6]}",
    }
    return render_template("payment-form.html", membership=membership, values=values)
