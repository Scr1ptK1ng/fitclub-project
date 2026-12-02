"""Бизнес ережелері мен қауіпсіздік шекараларының регрессиясы."""
from datetime import date, datetime, timedelta
import os
from unittest.mock import patch

import pytest
from werkzeug.security import generate_password_hash

from fitclub import create_app
from fitclub.models import Attendance, AuditEvent, Client, Membership, Payment, TrainingBooking, TrainingSession, User, db


@pytest.fixture
def app(tmp_path):
    app = create_app({"TESTING": True, "SECRET_KEY": "test", "DEMO_PAYMENTS": True, "SQLALCHEMY_DATABASE_URI": "sqlite:///" + (tmp_path / "test.db").as_posix()})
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


def test_coach_ownership_attendance_and_report(app):
    with app.app_context():
        coach = User.query.filter_by(role="coach").one()
        training = TrainingSession(title="Йога", coach="Тест", coach_user_id=coach.id, starts_at=datetime.now() - timedelta(minutes=10), capacity=5, duration_minutes=60)
        db.session.add_all([training, Membership(client_id=1, starts_on=date.today(), ends_on=date.today(), unlimited=True)])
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
