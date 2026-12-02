"""Клуб витринасы: сынақ өтінімі және абонементті мұздату.

Revision ID: 0002_experience
Revises: b15ea9652a5e
"""
from alembic import op
import sqlalchemy as sa

revision = "0002_experience"
down_revision = "b15ea9652a5e"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table("membership_freeze",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("membership_id", sa.Integer(), sa.ForeignKey("membership.id"), nullable=False, unique=True),
        sa.Column("starts_on", sa.Date(), nullable=False),
        sa.Column("ends_on", sa.Date(), nullable=False))
    op.create_table("trial_request",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("full_name", sa.String(160), nullable=False),
        sa.Column("contact", sa.String(120), nullable=False),
        sa.Column("direction", sa.String(40), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("handled", sa.Boolean(), nullable=False))


def downgrade():
    op.drop_table("trial_request")
    op.drop_table("membership_freeze")
