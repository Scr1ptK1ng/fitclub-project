from __future__ import annotations

import json
import os
import tempfile
import unittest
import urllib.error
from datetime import date, datetime, timedelta
from pathlib import Path
from unittest import mock

from werkzeug.security import generate_password_hash

from fitclub import create_app
from fitclub.models import Client, Membership, Payment, TrainingBooking, TrainingSession, User, db


class FitClubTestCase(unittest.TestCase):
    def setUp(self):
        self.tempdir = tempfile.TemporaryDirectory()
        database = Path(self.tempdir.name) / "test.db"
        self.app = create_app({
            "TESTING": True,
            "SECRET_KEY": "test-key",
            "SQLALCHEMY_DATABASE_URI": f"sqlite:///{database.as_posix()}",
        })
        with self.app.app_context():
            db.create_all()
            db.session.add(User(login="admin", password_hash=generate_password_hash("correct-password"), role="admin"))
            db.session.commit()
        self.client = self.app.test_client()

    def tearDown(self):
        with self.app.app_context():
            db.session.remove()
            db.drop_all()
            db.engine.dispose()
        self.tempdir.cleanup()

    def login(self, password="correct-password"):
        return self.client.post("/login", data={"login": "admin", "password": password}, follow_redirects=True)

    def test_health_is_public_and_checks_database(self):
        response = self.client.get("/health")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json(), {"status": "ok", "database": "ok"})

    def test_health_rejects_database_without_schema(self):
        empty_database = Path(self.tempdir.name) / "empty.db"
        empty_app = create_app({
            "TESTING": True,
            "SECRET_KEY": "test-key",
            "SQLALCHEMY_DATABASE_URI": f"sqlite:///{empty_database.as_posix()}",
        })
        response = empty_app.test_client().get("/health")
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.get_json(), {"status": "unavailable", "database": "unavailable"})
        with empty_app.app_context():
            db.session.remove()
            db.engine.dispose()

    def test_startup_schema_check(self):
        ready = self.app.test_cli_runner().invoke(args=["check-db"])
        self.assertEqual(ready.exit_code, 0)
        empty_database = Path(self.tempdir.name) / "startup-empty.db"
        empty_app = create_app({
            "TESTING": True,
            "SQLALCHEMY_DATABASE_URI": f"sqlite:///{empty_database.as_posix()}",
        })
        missing = empty_app.test_cli_runner().invoke(args=["check-db"])
        self.assertNotEqual(missing.exit_code, 0)
        self.assertIn("схемасы дайын емес", missing.output)
        with empty_app.app_context():
            db.session.remove()
            db.engine.dispose()

    def test_public_ai_help_and_private_data(self):
        self.assertEqual(self.client.get("/help").status_code, 200)
        response = self.client.post("/help", data={"question": "Абонемент қашан бітеді? +77015550101"})
        self.assertEqual(response.status_code, 200)
        self.assertIn("Абонемент мерзімі", response.get_data(as_text=True))
        self.assertNotIn("+77015550101", response.get_data(as_text=True))
        unknown = self.client.post("/help", data={"question": "Ауа райы қандай?"})
        self.assertIn("расталған жауап табылмады", unknown.get_data(as_text=True))

    def test_help_uses_actual_schedule_for_russian_evening_question(self):
        tomorrow_evening = (datetime.now() + timedelta(days=1)).replace(hour=18, minute=0, second=0, microsecond=0)
        with self.app.app_context():
            db.session.add_all([
                TrainingSession(title="Кешкі йога", coach="Тест", starts_at=tomorrow_evening, duration_minutes=60, capacity=8),
                TrainingSession(title="Таңғы бокс", coach="Тест", starts_at=tomorrow_evening.replace(hour=9), duration_minutes=60, capacity=8),
            ])
            db.session.commit()
        response = self.client.post("/help", data={"question": "Какие занятия есть завтра вечером?"})
        body = response.get_data(as_text=True)
        self.assertIn("Кешкі йога", body)
        self.assertNotIn("Таңғы бокс", body)
        russian = self.client.post("/help", data={"question": "Какие занятия есть завтра вечером?", "language": "ru"})
        russian_body = russian.get_data(as_text=True)
        self.assertIn("Кешкі йога", russian_body)
        self.assertIn("свободных мест", russian_body)
        self.assertNotIn("Таңғы бокс", russian_body)

    def test_login_success_and_wrong_password_is_generic(self):
        response = self.login("wrong")
        self.assertEqual(response.status_code, 200)
        self.assertIn("Кіру деректері қате".encode(), response.data)
        response = self.login()
        self.assertEqual(response.status_code, 200)
        self.assertIn("Клиенттер".encode(), response.data)

    def test_clients_require_authentication(self):
        response = self.client.get("/clients")
        self.assertEqual(response.status_code, 302)
        self.assertTrue(response.headers["Location"].endswith("/login"))

    def test_register_validate_duplicate_and_search(self):
        self.login()
        missing = self.client.post("/clients/new", data={"full_name": "", "contact": "+77010000000"})
        self.assertEqual(missing.status_code, 400)
        created = self.client.post("/clients/new", data={"full_name": "Аян Серік", "contact": "+77010000000"}, follow_redirects=True)
        self.assertEqual(created.status_code, 200)
        self.assertIn("Аян Серік".encode(), created.data)
        duplicate = self.client.post("/clients/new", data={"full_name": "Басқа адам", "contact": "+77010000000"})
        self.assertEqual(duplicate.status_code, 409)
        by_name = self.client.get("/clients?q=Аян")
        self.assertIn("Аян Серік".encode(), by_name.data)
        empty = self.client.get("/clients?q=жоқ")
        self.assertIn("Клиент табылмады".encode(), empty.data)
        with self.app.app_context():
            self.assertEqual(Client.query.count(), 1)

    def test_open_limited_and_unlimited_membership(self):
        self.login()
        today = date.today()
        self.client.post("/clients/new", data={"full_name": "Аян Серік", "contact": "+77010000000"})
        with self.app.app_context():
            client_id = Client.query.one().id
        invalid = self.client.post(f"/clients/{client_id}/memberships/new", data={
            "starts_on": "2026-11-01", "ends_on": "2026-10-31", "kind": "limited", "remaining_visits": "0"
        })
        self.assertEqual(invalid.status_code, 400)
        limited = self.client.post(f"/clients/{client_id}/memberships/new", data={
            "starts_on": today.isoformat(), "ends_on": (today + timedelta(days=30)).isoformat(), "kind": "limited", "remaining_visits": "8"
        }, follow_redirects=True)
        self.assertIn("Белсенді".encode(), limited.data)
        unlimited = self.client.post(f"/clients/{client_id}/memberships/new", data={
            "starts_on": (today + timedelta(days=31)).isoformat(), "ends_on": (today + timedelta(days=61)).isoformat(), "kind": "unlimited", "remaining_visits": ""
        }, follow_redirects=True)
        self.assertEqual(unlimited.status_code, 200)
        with self.app.app_context():
            self.assertEqual(Membership.query.count(), 2)
            self.assertIsNone(Membership.query.order_by(Membership.id.desc()).first().remaining_visits)

    def test_public_registration_creates_client_portal(self):
        home = self.client.get("/")
        self.assertEqual(home.status_code, 200)
        self.assertIn("Қозғалыс".encode(), home.data)
        self.assertIn(b'href="/register"', home.data)
        response = self.client.post("/register", data={
            "full_name": "Жанар Қали", "contact": "zhanar@example.kz", "password": "strong-pass"
        }, follow_redirects=True)
        self.assertIn("Тіркелу сәтті аяқталды".encode(), response.data)
        self.assertIn("Жанар Қали".encode(), response.data)
        self.assertIn("Абонемент ашылмаған".encode(), response.data)
        forbidden = self.client.get("/clients")
        self.assertEqual(forbidden.status_code, 403)

    def test_extend_membership_is_idempotent_and_preserves_history(self):
        self.login()
        with self.app.app_context():
            person = Client(full_name="Аян Серік", contact="+77010000000")
            initial = Membership(client=person, starts_on=date(2026, 11, 1), ends_on=date(2026, 12, 1), unlimited=True)
            db.session.add_all([person, initial])
            db.session.commit()
            membership_id = initial.id
        payload = {"starts_on": "2026-12-02", "ends_on": "2027-01-02", "request_id": "extend-001"}
        first = self.client.post(f"/memberships/{membership_id}/extend", data=payload, follow_redirects=True)
        self.assertIn("Абонемент ұзартылды".encode(), first.data)
        second = self.client.post(f"/memberships/{membership_id}/extend", data=payload, follow_redirects=True)
        self.assertIn("екінші кезең жасалмады".encode(), second.data)
        with self.app.app_context():
            self.assertEqual(Membership.query.count(), 2)

    def test_payment_is_positive_and_idempotent_without_card_data(self):
        self.login()
        with self.app.app_context():
            person = Client(full_name="Аян Серік", contact="+77010000000")
            membership = Membership(client=person, starts_on=date(2026, 11, 1), ends_on=date(2026, 12, 1), unlimited=True)
            db.session.add_all([person, membership])
            db.session.commit()
            membership_id = membership.id
        invalid = self.client.post(f"/memberships/{membership_id}/payments/new", data={
            "amount": "-1", "status": "paid", "external_reference": "cash-42", "request_id": "pay-001"
        })
        self.assertEqual(invalid.status_code, 400)
        payload = {"amount": "20000", "status": "paid", "external_reference": "cash-42", "request_id": "pay-001"}
        first = self.client.post(f"/memberships/{membership_id}/payments/new", data=payload, follow_redirects=True)
        self.assertIn("20000.00".encode(), first.data)
        second = self.client.post(f"/memberships/{membership_id}/payments/new", data=payload, follow_redirects=True)
        self.assertIn("қайталама төлем жасалмады".encode(), second.data)
        with self.app.app_context():
            self.assertEqual(Payment.query.count(), 1)
            self.assertFalse(hasattr(Payment.query.one(), "card_number"))

    def test_schedule_booking_capacity_and_cancellation(self):
        starts = datetime.now() + timedelta(days=2)
        self.assertEqual(self.client.get("/schedule").status_code, 200)
        self.assertEqual(self.client.get("/schedule/new").status_code, 302)
        self.login()
        created = self.client.post("/schedule/new", data={
            "title": "Йога", "coach": "Аружан", "starts_at": starts.strftime("%Y-%m-%dT%H:%M"),
            "duration_minutes": "60", "capacity": "1",
        }, follow_redirects=True)
        self.assertIn("Йога".encode(), created.data)
        with self.app.app_context():
            training_id = TrainingSession.query.one().id
            person = Client(full_name="Жанар Қали", contact="zhanar@example.kz")
            db.session.add_all([person, User(login=person.contact, password_hash=generate_password_hash("strong-pass"), role="client")])
            db.session.flush()
            db.session.add(Membership(client=person, starts_on=starts.date() - timedelta(days=1), ends_on=starts.date() + timedelta(days=7), unlimited=True))
            db.session.flush()
            membership = Membership.query.filter_by(client_id=person.id).one()
            db.session.add(Payment(membership=membership, amount=24000, status="paid", external_reference="TEST-BOOK", request_id="test-book-paid"))
            db.session.commit()
        self.client.post("/logout")
        self.client.post("/login", data={"login": "zhanar@example.kz", "password": "strong-pass"})
        self.client.post(f"/schedule/{training_id}/book")
        self.client.post(f"/schedule/{training_id}/book")
        with self.app.app_context():
            self.assertEqual(TrainingSession.query.one().booked_count, 1)
            self.assertEqual(TrainingBooking.query.filter_by(active=True).count(), 1)
        self.client.post(f"/schedule/{training_id}/cancel")
        with self.app.app_context():
            self.assertEqual(TrainingSession.query.one().booked_count, 0)
        self.client.post(f"/schedule/{training_id}/book")
        with self.app.app_context():
            self.assertEqual(TrainingSession.query.one().booked_count, 1)

    def test_upgraded_pages_and_filters_render_cleanly(self):
        self.login()
        today = date.today()
        with self.app.app_context():
            person = Client(full_name="Аружан Нұрлан", contact="aruzhan@fitclub.kz")
            membership = Membership(
                client=person,
                starts_on=today - timedelta(days=25),
                ends_on=today + timedelta(days=5),
                unlimited=True,
                request_id="ui-test-m1",
            )
            payment = Payment(
                membership=membership,
                amount=24000,
                status="pending",
                external_reference="KASPI-2026-01",
                request_id="ui-test-p1",
            )
            client_user = User(login="aruzhan@fitclub.kz", password_hash=generate_password_hash("MemberPass123"), role="client")
            db.session.add_all([person, membership, payment, client_user])
            db.session.commit()
            client_id = person.id
            membership_id = membership.id

        for path, snippet in [
            ("/dashboard", "Басқару панелі"),
            ("/dashboard", "Назар аударатын абонементтер"),
            ("/clients/new", "Клиентті тіркеу"),
            (f"/clients/{client_id}", "Аружан Нұрлан"),
            (f"/clients/{client_id}/memberships/new", "Абонемент түрі"),
            (f"/memberships/{membership_id}/extend", "Қайта басқанда абонемент екі рет жасалмайды"),
            (f"/memberships/{membership_id}/payments/new", "Төлем күйі"),
            ("/clients?status=active", "Аружан Нұрлан"),
            ("/clients?status=pending", "Аружан Нұрлан"),
            ("/clients?status=expired", "Клиент табылмады"),
            ("/pm-radar", "AI PM Радар"),
        ]:
            res = self.client.get(path)
            self.assertEqual(res.status_code, 200, f"GET {path} failed")
            self.assertIn(snippet.encode(), res.data, f"Snippet missing on {path}")

        self.client.post("/logout")
        portal_res = self.client.post(
            "/login",
            data={"login": "aruzhan@fitclub.kz", "password": "MemberPass123"},
            follow_redirects=True,
        )
        self.assertEqual(portal_res.status_code, 200)
        self.assertIn("Лимитсіз абонемент".encode(), portal_res.data)
        self.assertIn("<progress".encode(), portal_res.data)

    def test_groq_club_assistant_redacts_pii_and_falls_back_on_error(self):
        captured: dict[str, object] = {}

        class _FakeGroqResp:
            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

            def read(self) -> bytes:
                return json.dumps(
                    {
                        "model": "llama-3.3-70b-versatile",
                        "choices": [{"message": {"content": "Сіздің ДСИ (ИМТ) = 18.5. Кешкі йога сабағына жазылуды ұсынамын."}}],
                    }
                ).encode("utf-8")

        def _fake_urlopen(req, timeout=12):
            captured["body"] = json.loads(req.data.decode("utf-8"))
            return _FakeGroqResp()

        with mock.patch.dict(os.environ, {"GROQ_API_KEY": "gsk_test_fake_key"}):
            with mock.patch("urllib.request.urlopen", side_effect=_fake_urlopen):
                res = self.client.post(
                    "/help",
                    data={"question": "Бойым 180 салмағым 60 +77015550101 user@test.kz 990101300123 сабақ ұсын"},
                )
            self.assertEqual(res.status_code, 200)
            html = res.get_data(as_text=True)
            self.assertIn("Groq AI (llama-3.3-70b-versatile)", html)
            self.assertIn("18.5", html)
            sent_user_msg = captured["body"]["messages"][1]["content"]
            self.assertNotIn("+77015550101", sent_user_msg)
            self.assertNotIn("user@test.kz", sent_user_msg)
            self.assertNotIn("990101300123", sent_user_msg)

            with mock.patch("urllib.request.urlopen", side_effect=urllib.error.URLError("offline")):
                fallback_res = self.client.post("/help", data={"question": "Абонемент қашан бітеді?"})
            self.assertEqual(fallback_res.status_code, 200)
            self.assertIn("Абонемент мерзімі", fallback_res.get_data(as_text=True))


if __name__ == "__main__":
    unittest.main()
