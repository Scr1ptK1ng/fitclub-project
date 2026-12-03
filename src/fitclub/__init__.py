from __future__ import annotations

import os
from datetime import date, datetime, time, timedelta
from decimal import Decimal

import click
from flask import Flask, session
from flask_migrate import Migrate
from werkzeug.middleware.proxy_fix import ProxyFix
from werkzeug.security import generate_password_hash
from sqlalchemy import text

from .models import Client, Membership, Payment, TrainingSession, User, db
from .routes import web
from .security import csrf, limiter


def create_app(test_config: dict | None = None) -> Flask:
    app = Flask(__name__)
    on_render = os.environ.get("RENDER") == "true"
    default_demo_flag = "1" if on_render else "0"
    app.config.from_mapping(
        SECRET_KEY=os.environ.get("FITCLUB_SECRET_KEY", "development-only-change-me"),
        SQLALCHEMY_DATABASE_URI=os.environ.get("FITCLUB_DATABASE_URL", "sqlite:///fitclub.db"),
        SQLALCHEMY_TRACK_MODIFICATIONS=False,
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        SESSION_COOKIE_SECURE=os.environ.get("FITCLUB_ENV") == "production" or on_render,
        MAX_CONTENT_LENGTH=1024 * 1024,
        RATELIMIT_STORAGE_URI=os.environ.get("FITCLUB_REDIS_URL", "memory://"),
        DEMO_PAYMENTS=os.environ.get("FITCLUB_DEMO_PAYMENTS", default_demo_flag) == "1",
        TRIAL_REQUESTS_ENABLED=os.environ.get("FITCLUB_TRIAL_REQUESTS", default_demo_flag) == "1",
        MONTHLY_REVENUE_TARGET=max(1, int(os.environ.get("FITCLUB_MONTHLY_REVENUE_TARGET", "100000"))),
    )
    if on_render or os.environ.get("FITCLUB_ENV") == "production":
        app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1)
    if test_config:
        app.config.update(test_config)
        if app.testing:
            app.config.setdefault("WTF_CSRF_ENABLED", False)
            app.config.setdefault("RATELIMIT_ENABLED", False)
    database_url = app.config["SQLALCHEMY_DATABASE_URI"]
    if isinstance(database_url, str) and database_url.startswith(("postgresql://", "postgres://")):
        app.config["SQLALCHEMY_DATABASE_URI"] = "postgresql+psycopg://" + database_url.split("://", 1)[1]
    if os.environ.get("FITCLUB_ENV") == "production":
        if len(app.config["SECRET_KEY"]) < 32 or app.config["SECRET_KEY"] == "development-only-change-me":
            raise RuntimeError("Өндірістік ортада кездейсоқ, кемінде 32 таңбалық SECRET_KEY қажет.")
        if not os.environ.get("FITCLUB_REDIS_URL"):
            raise RuntimeError("Өндірістік ортаға ортақ Redis шектеуі қажет.")

    db.init_app(app)
    csrf.init_app(app)
    limiter.init_app(app)
    Migrate(app, db)
    app.register_blueprint(web)
    from .operations import operations
    app.register_blueprint(operations)

    @app.before_request
    def refresh_identity():
        if session.get("user_id"):
            user = db.session.get(User, session["user_id"])
            if not user or not user.active:
                session.clear()
            else:
                session["role"] = user.role

    @app.after_request
    def security_headers(response):
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "same-origin"
        response.headers["Content-Security-Policy"] = "default-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; script-src 'self'; frame-ancestors 'none'; form-action 'self'"
        if app.config["SESSION_COOKIE_SECURE"]:
            response.headers["Strict-Transport-Security"] = "max-age=31536000"
        return response

    @app.cli.command("init-db")
    def init_db_command() -> None:
        """Дерекқор схемасын және алғашқы әкімшіні дайындау."""
        db.create_all()
        login = os.environ.get("FITCLUB_ADMIN_LOGIN")
        password = os.environ.get("FITCLUB_ADMIN_PASSWORD")
        if login and password and not User.query.filter_by(login=login).first():
            db.session.add(User(login=login, password_hash=generate_password_hash(password), role="admin"))
            db.session.commit()
            click.echo("Әкімші жасалды.")
        click.echo("Дерекқор дайындалды.")

    @app.cli.command("check-db")
    def check_db_command() -> None:
        """Іске қосар алдында міндетті кестелердің дайын екенін тексеру."""
        try:
            for table in ("user", "client", "membership", "payment"):
                db.session.execute(text(f'SELECT 1 FROM "{table}" LIMIT 1'))
        except Exception as exc:
            db.session.rollback()
            raise click.ClickException("Дерекқор схемасы дайын емес. init-db орындаңыз.") from exc
        click.echo("Дерекқор схемасы дайын.")

    @app.cli.command("init-admin")
    def init_admin_command() -> None:
        """Миграциядан кейін алғашқы әкімші аккаунтын жасау."""
        login = os.environ.get("FITCLUB_ADMIN_LOGIN")
        password = os.environ.get("FITCLUB_ADMIN_PASSWORD")
        if not login or not password or len(password) < 12:
            raise click.ClickException("Әкімші логині және кемінде 12 таңбалық құпиясөзі қажет.")
        if not User.query.filter_by(login=login).first():
            db.session.add(User(login=login, password_hash=generate_password_hash(password), role="admin"))
            db.session.commit()
        click.echo("Әкімші дайын.")

    @app.cli.command("seed-demo")
    def seed_demo_command() -> None:
        """Add presentation-ready demo records without replacing user data."""
        today = date.today()
        samples = [
            ("Аружан Нұрлан", "member@fitclub.kz", True, None, "paid", Decimal("24000")),
            ("Данияр Қасым", "+77015550102", False, 8, "pending", Decimal("18000")),
            ("Мадина Әли", "+77015550103", False, 2, "paid", Decimal("20000")),
        ]
        for index, (name, contact, unlimited, visits, payment_status, amount) in enumerate(samples, start=1):
            client = Client.query.filter_by(contact=contact).first()
            if not client:
                client = Client(full_name=name, contact=contact)
                db.session.add(client)
                db.session.flush()
            membership = Membership.query.filter_by(client_id=client.id, request_id=f"demo-membership-{index}").first()
            if not membership:
                membership = Membership(
                    client=client,
                    starts_on=today - timedelta(days=12),
                    ends_on=today + timedelta(days=18 + index * 4),
                    unlimited=unlimited,
                    remaining_visits=visits,
                    request_id=f"demo-membership-{index}",
                )
                db.session.add(membership)
                db.session.flush()
            if not Payment.query.filter_by(request_id=f"demo-payment-{index}").first():
                db.session.add(Payment(
                    membership=membership,
                    amount=amount,
                    status=payment_status,
                    external_reference=f"DEMO-{202600 + index}",
                    request_id=f"demo-payment-{index}",
                ))
        if not User.query.filter_by(login="member@fitclub.kz").first():
            db.session.add(User(login="member@fitclub.kz", password_hash=generate_password_hash("MemberDemo2026"), role="client"))
        if TrainingSession.query.count() == 0:
            for day_offset, title, coach in [(2, "Йога", "Аружан"), (3, "Күш жаттығуы", "Данияр"), (4, "Стретчинг", "Мадина")]:
                db.session.add(TrainingSession(
                    title=title, coach=coach,
                    starts_at=datetime.combine(today + timedelta(days=day_offset), time(18, 0)),
                    duration_minutes=60, capacity=12,
                ))
        db.session.commit()
        click.echo("Demo data added.")

    return app
