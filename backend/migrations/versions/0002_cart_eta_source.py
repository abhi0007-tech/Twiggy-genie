"""Record the source of request-only cart ETA limits without changing limits.

Revision ID: 0002_cart_eta_source
Revises: 0001_initial_schema
"""
from alembic import op
import sqlalchemy as sa


revision = "0002_cart_eta_source"
down_revision = "0001_initial_schema"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("carts", sa.Column("eta_source", sa.String(16), nullable=True))
    op.execute("UPDATE carts SET eta_source = 'request' WHERE eta_limit_minutes IS NOT NULL")
    op.create_check_constraint(
        "ck_carts_eta_source", "carts",
        "(eta_limit_minutes IS NULL AND eta_source IS NULL) OR "
        "(eta_limit_minutes IS NOT NULL AND eta_source IS NOT NULL AND eta_source = 'request')",
    )


def downgrade() -> None:
    op.drop_constraint("ck_carts_eta_source", "carts", type_="check")
    op.drop_column("carts", "eta_source")
