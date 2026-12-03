from __future__ import annotations

from datetime import UTC, date, datetime

from flask_sqlalchemy import SQLAlchemy
from sqlalchemy import CheckConstraint, UniqueConstraint, event
from sqlalchemy.orm import Session
from flask import has_request_context, session as web_session


db = SQLAlchemy()


class User(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    login = db.Column(db.String(80), nullable=False, unique=True, index=True)
    password_hash = db.Column(db.String(255), nullable=False)
    role = db.Column(db.String(20), nullable=False, default="admin")
    active = db.Column(db.Boolean, nullable=False, default=True)


class Client(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    full_name = db.Column(db.String(160), nullable=False, index=True)
    contact = db.Column(db.String(120), nullable=False, unique=True, index=True)
    display_theme = db.Column(db.String(20), nullable=False, default="forest")
    preferred_direction = db.Column(db.String(20), nullable=False, default="all")
    motion_enabled = db.Column(db.Boolean, nullable=False, default=True)
    created_at = db.Column(db.DateTime, nullable=False, default=lambda: datetime.now(UTC))
    memberships = db.relationship("Membership", back_populates="client", cascade="all, delete-orphan")

    __table_args__ = (UniqueConstraint("contact", name="uq_client_contact"),)


class Membership(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    client_id = db.Column(db.Integer, db.ForeignKey("client.id"), nullable=False, index=True)
    starts_on = db.Column(db.Date, nullable=False)
    ends_on = db.Column(db.Date, nullable=False)
    unlimited = db.Column(db.Boolean, nullable=False, default=False)
    remaining_visits = db.Column(db.Integer)
    request_id = db.Column(db.String(80), unique=True, index=True)
    client = db.relationship("Client", back_populates="memberships")
    payments = db.relationship("Payment", back_populates="membership", cascade="all, delete-orphan")
    freezes = db.relationship("MembershipFreeze", back_populates="membership", order_by="MembershipFreeze.id")

    __table_args__ = (
        CheckConstraint("ends_on >= starts_on", name="ck_membership_date_order"),
        CheckConstraint("remaining_visits IS NULL OR remaining_visits >= 0", name="ck_membership_visits_nonnegative"),
    )

    @property
    def status(self) -> str:
        if self.ends_on < date.today():
            return "expired"
        if self.starts_on > date.today():
            return "upcoming"
        return "frozen" if any(item.starts_on <= date.today() <= item.ends_on for item in self.freezes) else "active"


class MembershipFreeze(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    membership_id = db.Column(db.Integer, db.ForeignKey("membership.id"), nullable=False, unique=True)
    starts_on = db.Column(db.Date, nullable=False)
    ends_on = db.Column(db.Date, nullable=False)
    membership = db.relationship("Membership", back_populates="freezes")


class TrialRequest(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    full_name = db.Column(db.String(160), nullable=False)
    contact = db.Column(db.String(120), nullable=False)
    direction = db.Column(db.String(40), nullable=False)
    created_at = db.Column(db.DateTime, nullable=False, default=lambda: datetime.now(UTC))
    handled = db.Column(db.Boolean, nullable=False, default=False)


class Payment(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    membership_id = db.Column(db.Integer, db.ForeignKey("membership.id"), nullable=False, index=True)
    amount = db.Column(db.Numeric(12, 2), nullable=False)
    status = db.Column(db.String(20), nullable=False, default="paid")
    external_reference = db.Column(db.String(120), nullable=False)
    request_id = db.Column(db.String(80), nullable=False, unique=True, index=True)
    created_at = db.Column(db.DateTime, nullable=False, default=lambda: datetime.now(UTC))
    membership = db.relationship("Membership", back_populates="payments")

    __table_args__ = (CheckConstraint("amount > 0", name="ck_payment_positive"),)


class TrainingSession(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    title = db.Column(db.String(120), nullable=False)
    coach = db.Column(db.String(120), nullable=False)
    coach_user_id = db.Column(db.Integer, db.ForeignKey("user.id"), index=True)
    starts_at = db.Column(db.DateTime, nullable=False, index=True)
    duration_minutes = db.Column(db.Integer, nullable=False)
    capacity = db.Column(db.Integer, nullable=False)
    booked_count = db.Column(db.Integer, nullable=False, default=0)
    bookings = db.relationship("TrainingBooking", back_populates="session")

    __table_args__ = (
        CheckConstraint("duration_minutes > 0", name="ck_session_duration_positive"),
        CheckConstraint("capacity > 0", name="ck_session_capacity_positive"),
        CheckConstraint("booked_count >= 0 AND booked_count <= capacity", name="ck_session_booking_capacity"),
    )


class TrainingBooking(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    session_id = db.Column(db.Integer, db.ForeignKey("training_session.id"), nullable=False, index=True)
    client_id = db.Column(db.Integer, db.ForeignKey("client.id"), nullable=False, index=True)
    active = db.Column(db.Boolean, nullable=False, default=True)
    created_at = db.Column(db.DateTime, nullable=False, default=lambda: datetime.now(UTC))
    session = db.relationship("TrainingSession", back_populates="bookings")
    client = db.relationship("Client")

    __table_args__ = (UniqueConstraint("session_id", "client_id", name="uq_booking_session_client"),)


class Attendance(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    client_id = db.Column(db.Integer, db.ForeignKey("client.id"), nullable=False)
    membership_id = db.Column(db.Integer, db.ForeignKey("membership.id"), nullable=False)
    booking_id = db.Column(db.Integer, db.ForeignKey("training_booking.id"), unique=True)
    actor_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False)
    request_id = db.Column(db.String(80), unique=True, nullable=False)
    created_at = db.Column(db.DateTime, default=lambda: datetime.now(UTC), nullable=False)


class AuditEvent(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    actor_id = db.Column(db.Integer)
    entity = db.Column(db.String(80), nullable=False)
    entity_id = db.Column(db.Integer)
    action = db.Column(db.String(40), nullable=False)
    created_at = db.Column(db.DateTime, default=lambda: datetime.now(UTC), nullable=False)


class PurchaseOrder(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    client_id = db.Column(db.Integer, db.ForeignKey("client.id"), nullable=False)
    plan_id = db.Column(db.String(40), nullable=False)
    gateway = db.Column(db.String(40), nullable=False)
    amount = db.Column(db.Numeric(12, 2), nullable=False)
    request_id = db.Column(db.String(80), unique=True, nullable=False)
    status = db.Column(db.String(20), default="pending", nullable=False)
    membership_id = db.Column(db.Integer, db.ForeignKey("membership.id"))


# Аудитте құпиясөз, байланыс және төлем деректемелері сақталмайды.


@event.listens_for(Session, "after_flush")
def record_changes(session, context):
    for collection, action in ((session.new, "жасалды"), (session.dirty, "өзгерді"), (session.deleted, "жойылды")):
        for obj in list(collection):
            if isinstance(obj, (Client, Membership, MembershipFreeze, TrialRequest, Payment, TrainingSession, TrainingBooking, Attendance, PurchaseOrder)):
                if action == "өзгерді" and not session.is_modified(obj, include_collections=False):
                    continue
                session.add(AuditEvent(actor_id=web_session.get("user_id") if has_request_context() else None, entity=obj.__tablename__, entity_id=obj.id, action=action))


@event.listens_for(AuditEvent, "before_update")
@event.listens_for(AuditEvent, "before_delete")
def protect_audit(mapper, connection, target):
    raise ValueError("Аудит жазбасы өзгертілмейді.")
