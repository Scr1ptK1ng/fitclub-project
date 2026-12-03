"""Клиенттің интерфейс пен жаттығу талғамын сақтау.

Revision ID: 0003_preferences
Revises: 0002_experience
"""

from alembic import op
import sqlalchemy as sa


revision = "0003_preferences"
down_revision = "0002_experience"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("client", sa.Column("display_theme", sa.String(20), nullable=False, server_default="forest"))
    op.add_column("client", sa.Column("preferred_direction", sa.String(20), nullable=False, server_default="all"))
    op.add_column("client", sa.Column("motion_enabled", sa.Boolean(), nullable=False, server_default=sa.true()))


def downgrade():
    op.drop_column("client", "motion_enabled")
    op.drop_column("client", "preferred_direction")
    op.drop_column("client", "display_theme")
