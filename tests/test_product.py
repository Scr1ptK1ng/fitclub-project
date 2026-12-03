"""Бизнес ережелері мен қауіпсіздік шекараларының регрессиясы."""
from datetime import date, datetime, timedelta
import os
from unittest.mock import patch

import pytest
from werkzeug.security import generate_password_hash

from fitclub import create_app
from fitclub.models import Attendance, AuditEvent, Client, Membership, MembershipFreeze, Payment, PurchaseOrder, TrainingBooking, TrainingSession, TrialRequest, User, db


@pytest.fixture
def app(tmp_path):
    app = create_app({"TESTING": True, "SECRET_KEY": "test", "DEMO_PAYMENTS": True, "TRIAL_REQUESTS_ENABLED": True, "SQLALCHEMY_DATABASE_URI": "sqlite:///" + (tmp_path / "test.db").as_posix()})
    with app.app_context():
        db.create_all()
        for role in ("admin", "client", "coach", "manager"):
            db.session.add(User(login=role, password_hash=generate_password_hash("password12345"), role=role))
        db.session.add(Client(full_name="Тест Әлі", contact="client"))
        db.session.commit()
    yield app
    with app.app_context():
        db.session.remove()
        db.engine.dispose()


def login(client, role):
    return client.post("/login", data={"login": role, "password": "password12345"})


def test_purchase_idempotency_and_server_price(app):
    client = app.test_client()
    login(client, "client")
    result = client.post("/checkout", data={"plan_id": "basic", "gateway": "kaspi-demo", "request_id": "unique", "amount": "1"})
    assert result.status_code == 302
    for _ in range(2):
        assert client.post(result.location).status_code == 302
    with app.app_context():
        assert Payment.query.count() == 1
        assert Payment.query.one().amount == 18000
        assert Membership.query.one().remaining_visits == 8
    assert client.post("/checkout", data={"plan_id": "unlimited", "gateway": "kaspi-demo", "request_id": "unique"}).status_code == 409


def test_public_plan_path_and_trial_queue(app):
    visitor = app.test_client()
    home = visitor.get("/").get_data(as_text=True)
    assert "Қозғалыс" in home
    assert "request_id" not in home
    assert visitor.post("/trial", data={"full_name": "Сынақ", "contact": "trial@example.kz", "direction": "yoga"}).status_code == 400
    assert visitor.post("/trial", data={"full_name": "Сынақ", "contact": "trial@example.kz", "direction": "yoga", "consent": "yes"}).status_code == 302
    registered = visitor.post("/register?plan=basic", data={"full_name": "Жаңа Клиент", "contact": "new@example.kz", "password": "strong-pass", "plan": "basic"})
    assert registered.status_code == 302
    assert "/orders/" in registered.location
    assert "Демо төлемді растау" in visitor.get(registered.location).get_data(as_text=True)
    confirmed = visitor.post(registered.location)
    assert confirmed.status_code == 302 and confirmed.location.endswith("/schedule")
    with app.app_context():
        assert TrialRequest.query.count() == 1
        assert PurchaseOrder.query.count() == 1
        assert Payment.query.count() == 1


def test_short_registration_validates_contact_and_opens_portal(app):
    visitor = app.test_client()
    form = visitor.get("/register").get_data(as_text=True)
    assert 'name="confirmation"' not in form
    invalid = visitor.post("/register", data={"full_name": "Аян Серік", "contact": "nonsense", "password": "strong-pass"})
    assert invalid.status_code == 400
    registered = visitor.post("/register", data={"full_name": "Аян Серік", "contact": "8 (700) 000-00-00", "password": "strong-pass"})
    assert registered.status_code == 302 and registered.location.endswith("/portal")
    portal = visitor.get(registered.location).get_data(as_text=True)
    assert "Аян Серік" in portal and "Алдағы жазылуларым" in portal
    with app.app_context():
        assert Client.query.filter_by(contact="+77000000000").count() == 1


def test_client_can_filter_book_and_cancel_from_portal(app):
    with app.app_context():
        training = TrainingSession(title="Йога", coach="Аружан", starts_at=datetime.now() + timedelta(days=2), duration_minutes=60, capacity=5)
        other = TrainingSession(title="Күш жаттығуы", coach="Данияр", starts_at=datetime.now() + timedelta(days=3), duration_minutes=60, capacity=5)
        full = TrainingSession(title="Бокс", coach="Мади", starts_at=datetime.now() + timedelta(days=4), duration_minutes=60, capacity=1, booked_count=1)
        membership = Membership(client_id=1, starts_on=date.today(), ends_on=date.today() + timedelta(days=30), unlimited=True)
        db.session.add_all([training, other, full, membership])
        db.session.flush()
        db.session.add(Payment(membership_id=membership.id, amount=24000, status="paid", external_reference="DEMO", request_id="portal-paid"))
        db.session.commit()
        training_id = training.id
    browser = app.test_client()
    login(browser, "client")
    yoga_schedule = browser.get("/schedule?direction=yoga").get_data(as_text=True)
    assert "Йога" in yoga_schedule and "Күш жаттығуы" not in yoga_schedule
    available_schedule = browser.get("/schedule?available=1").get_data(as_text=True)
    assert "<h3>Йога</h3>" in available_schedule and "<h3>Бокс</h3>" not in available_schedule
    booked = browser.post(f"/schedule/{training_id}/book", data={"return_to": "portal"})
    assert booked.status_code == 302 and booked.location.endswith("/portal")
    portal = browser.get("/portal").get_data(as_text=True)
    assert "Аружан" in portal and f'/schedule/{training_id}/cancel' in portal
    cancelled = browser.post(f"/schedule/{training_id}/cancel", data={"return_to": "portal"})
    assert cancelled.status_code == 302 and cancelled.location.endswith("/portal")
    with app.app_context():
        assert TrainingBooking.query.one().active is False
        assert TrainingSession.query.filter_by(id=training_id).one().booked_count == 0


def test_freeze_once_blocks_booking_and_extends_end_date(app):
    with app.app_context():
        membership = Membership(client_id=1, starts_on=date.today(), ends_on=date.today() + timedelta(days=30), unlimited=False, remaining_visits=8)
        training = TrainingSession(title="Йога", coach="Тест", starts_at=datetime.now() + timedelta(days=2), duration_minutes=60, capacity=8)
        db.session.add_all([membership, training])
        db.session.flush()
        db.session.add(Payment(membership_id=membership.id, amount=18000, status="paid", external_reference="DEMO", request_id="freeze-paid"))
        db.session.commit()
        membership_id, training_id, old_end = membership.id, training.id, membership.ends_on
    client = app.test_client()
    login(client, "client")
    assert client.post(f"/memberships/{membership_id}/freeze").status_code == 302
    assert client.post(f"/memberships/{membership_id}/freeze").status_code == 409
    client.post(f"/schedule/{training_id}/book")
    with app.app_context():
        assert MembershipFreeze.query.count() == 1
        assert Membership.query.one().ends_on == old_end + timedelta(days=7)
        assert Membership.query.one().status == "frozen"
        assert TrainingBooking.query.count() == 0


def test_free_visit_once_and_exhaustion(app):
    with app.app_context():
        db.session.add(Membership(client_id=1, starts_on=date.today(), ends_on=date.today(), unlimited=False, remaining_visits=1))
        db.session.commit()
    client = app.test_client()
    login(client, "admin")
    payload = {"client_id": 1, "request_id": "visit-one"}
    assert client.post("/attendance", data=payload).status_code == 302
    assert client.post("/attendance", data=payload).status_code == 302
    assert client.post("/attendance", data={**payload, "request_id": "visit-two"}).status_code == 409
    with app.app_context():
        assert Membership.query.one().remaining_visits == 0
        assert Attendance.query.count() == 1


def test_booking_requires_paid_membership(app):
    with app.app_context():
        training = TrainingSession(title="Йога", coach="Тест", starts_at=datetime.now() + timedelta(days=1), capacity=1, duration_minutes=60)
        membership = Membership(client_id=1, starts_on=date.today(), ends_on=date.today() + timedelta(days=2), unlimited=True)
        db.session.add_all([training, membership])
        db.session.commit()
        training_id = training.id
        membership_id = membership.id
    client = app.test_client()
    login(client, "client")
    client.post(f"/schedule/{training_id}/book")
    with app.app_context():
        assert TrainingBooking.query.count() == 0
        db.session.add(Payment(membership_id=membership_id, amount=18000, status="paid", external_reference="TEST", request_id="payment-one"))
        db.session.commit()
    client.post(f"/schedule/{training_id}/book")
    with app.app_context():
        assert TrainingBooking.query.count() == 1


def test_authentication_preserves_selected_class(app):
    browser = app.test_client()
    destination = "/schedule?direction=yoga#training-7"
    response = browser.post("/login", data={
        "login": "client", "password": "password12345", "next": destination,
    })
    assert response.location == destination
    browser.post("/logout")
    response = browser.post("/register", data={
        "full_name": "New Client", "contact": "selected-class@example.org",
        "password": "test-password", "next": destination,
    })
    assert response.location == destination


@pytest.mark.parametrize("destination", [
    "https://example.org/schedule", "//example.org/schedule",
    "/staff", "/clients", "http://[",
])
def test_authentication_rejects_unapproved_destinations(app, destination):
    browser = app.test_client()
    response = browser.post("/login", data={
        "login": "client", "password": "password12345", "next": destination,
    })
    assert response.location.endswith("/portal")


def test_schedule_filters_before_limit_and_portal_uses_training_date(app):
    now = datetime.now()
    with app.app_context():
        db.session.add_all(
            TrainingSession(
                title="Бокс", coach="Тест", starts_at=now + timedelta(hours=1, minutes=offset),
                duration_minutes=60, capacity=1, booked_count=1,
            )
            for offset in range(51)
        )
        yoga = TrainingSession(title="ЙОГА", coach="Тест", starts_at=now + timedelta(days=1), duration_minutes=60, capacity=1)
        db.session.add(yoga)
        db.session.commit()
        yoga_id, yoga_day = yoga.id, yoga.starts_at.date()
    browser = app.test_client()
    for query in ("direction=yoga", "available=1"):
        assert "<h3>ЙОГА</h3>" in browser.get(f"/schedule?{query}").get_data(as_text=True)

    with app.app_context():
        TrainingSession.query.filter(TrainingSession.id != yoga_id).delete()
        membership = Membership(client_id=1, starts_on=yoga_day, ends_on=yoga_day, unlimited=True)
        db.session.add(membership)
        db.session.flush()
        db.session.add(Payment(membership_id=membership.id, amount=24000, status="pending", external_reference="TEST", request_id="future-plan"))
        db.session.commit()
    login(browser, "client")
    book_url = f"/schedule/{yoga_id}/book"
    assert book_url not in browser.get("/portal").get_data(as_text=True)
    with app.app_context():
        Payment.query.one().status = "paid"
        db.session.commit()
    assert book_url in browser.get("/portal").get_data(as_text=True)
    browser.post(book_url)
    with app.app_context():
        assert TrainingBooking.query.one().active
        assert TrainingSession.query.one().booked_count == 1


def test_manual_payment_rejects_invalid_decimal_and_conflicting_retry(app):
    with app.app_context():
        db.session.add(Membership(client_id=1, starts_on=date.today(), ends_on=date.today(), unlimited=True))
        db.session.commit()
    browser = app.test_client()
    login(browser, "admin")
    url = "/memberships/1/payments/new"
    payload = {"status": "paid", "external_reference": "cash", "request_id": "manual-payment"}
    for amount in ("NaN", "Infinity", "0.001", "10000000000"):
        assert browser.post(url, data={**payload, "amount": amount}).status_code == 400
    assert browser.post(url, data={**payload, "amount": "100.50"}).status_code == 302
    assert browser.post(url, data={**payload, "amount": "100.5"}).status_code == 302
    assert browser.post(url, data={**payload, "amount": "100.51"}).status_code == 409
    with app.app_context():
        assert Payment.query.count() == 1


def test_coach_ownership_attendance_and_report(app):
    with app.app_context():
        coach = User.query.filter_by(role="coach").one()
        training = TrainingSession(title="Йога", coach="Тест", coach_user_id=coach.id, starts_at=datetime.now() - timedelta(minutes=10), capacity=5, duration_minutes=60)
        db.session.add_all([training, Membership(client_id=1, starts_on=training.starts_at.date(), ends_on=date.today(), unlimited=True)])
        db.session.flush()
        booking = TrainingBooking(session_id=training.id, client_id=1)
        db.session.add(booking)
        db.session.commit()
        booking_id, training_id = booking.id, training.id
    client = app.test_client()
    login(client, "coach")
    assert client.get(f"/staff/sessions/{training_id}").status_code == 200
    assert client.get("/reports").status_code == 403
    assert client.get("/clients").status_code == 403
    assert client.post("/attendance", data={"booking_id": booking_id, "request_id": "coach-one"}).status_code == 302
    assert client.post("/attendance", data={"booking_id": booking_id, "request_id": "coach-two"}).status_code == 302
    with app.app_context():
        assert Attendance.query.count() == 1
        assert Membership.query.one().remaining_visits is None
        assert AuditEvent.query.count() > 0
        TrainingSession.query.one().coach_user_id = None
        db.session.commit()
    assert client.get(f"/staff/sessions/{training_id}").status_code == 403
    client.post("/logout")
    login(client, "manager")
    assert client.get("/reports").status_code == 200
    assert client.get("/audit").status_code == 200
    assert client.post("/audit").status_code == 405
    assert client.post("/clients/new").status_code == 403


def test_navigation_only_shows_authorized_audit(app):
    browser = app.test_client()
    login(browser, "admin")
    assert 'href="/audit"' not in browser.get("/dashboard").get_data(as_text=True)
    browser.post("/logout")
    login(browser, "manager")
    assert 'href="/audit"' in browser.get("/reports").get_data(as_text=True)


def test_client_preferences_persist_and_order_suggestions(app):
    with app.app_context():
        db.session.add_all([
            TrainingSession(title="Күш жаттығуы", coach="А", starts_at=datetime.now() + timedelta(days=1), duration_minutes=60, capacity=10),
            TrainingSession(title="Йога", coach="Б", starts_at=datetime.now() + timedelta(days=2), duration_minutes=60, capacity=10),
        ])
        db.session.commit()
    browser = app.test_client()
    login(browser, "client")
    assert browser.get("/portal/settings").status_code == 200
    response = browser.post("/portal/settings", data={"full_name": "Жаңа есім", "theme": "ocean", "direction": "yoga", "motion": "off"})
    assert response.status_code == 302
    with app.app_context():
        saved = Client.query.filter_by(contact="client").one()
        assert (saved.full_name, saved.display_theme, saved.preferred_direction, saved.motion_enabled) == ("Жаңа есім", "ocean", "yoga", False)
    portal = browser.get("/portal").get_data(as_text=True)
    assert "theme-ocean motion-off" in portal
    assert "Жаңа есім" in portal
    assert portal.index("<h3>Йога</h3>") < portal.index("<h3>Күш жаттығуы</h3>")
    browser.post("/logout")
    login(browser, "client")
    assert "theme-ocean motion-off" in browser.get("/portal").get_data(as_text=True)
    assert browser.post("/portal/settings", data={"theme": "unknown", "direction": "all", "motion": "on"}).status_code == 400
    with app.app_context():
        assert Client.query.filter_by(contact="client").one().display_theme == "ocean"
    browser.post("/logout")
    login(browser, "admin")
    assert browser.get("/portal/settings").status_code == 403


def test_csrf_and_rate_limit(tmp_path):
    app = create_app({"TESTING": True, "WTF_CSRF_ENABLED": True, "RATELIMIT_ENABLED": True, "SQLALCHEMY_DATABASE_URI": "sqlite:///" + (tmp_path / "secure.db").as_posix()})
    with app.app_context():
        db.create_all()
    client = app.test_client()
    assert client.post("/register", data={}).status_code == 400
    import re
    page = client.get("/login").get_data(as_text=True)
    token = re.search(r'name="csrf_token" value="([^"]+)"', page).group(1)
    results = [client.post("/login", data={"csrf_token": token, "login": "none", "password": "bad"}).status_code for _ in range(6)]
    assert 429 in results
    with app.app_context():
        db.session.remove()
        db.engine.dispose()


def test_production_rejects_default_secret():
    with patch.dict(os.environ, {"FITCLUB_ENV": "production", "FITCLUB_SECRET_KEY": "development-only-change-me"}):
        with pytest.raises(RuntimeError):
            create_app()
