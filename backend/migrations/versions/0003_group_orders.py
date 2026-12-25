"""Add the three group-order tables. Additive: no existing table changes.

Revision ID: 0003_group_orders
Revises: 0002_cart_eta_source
"""
from alembic import op
import sqlalchemy as sa


revision = "0003_group_orders"
down_revision = "0002_cart_eta_source"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "groups",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("host_user_id", sa.Uuid(), nullable=False),
        sa.Column("code", sa.String(length=6), nullable=False),
        sa.Column("restaurant_id", sa.String(length=32), nullable=True),
        sa.Column("status", sa.String(length=8), server_default="OPEN", nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint("status IN ('OPEN', 'MOVED', 'CLOSED')", name="ck_groups_status"),
        sa.CheckConstraint("code ~ '^[A-Z0-9]{6}$'", name="ck_groups_code"),
        sa.CheckConstraint("expires_at > created_at", name="ck_groups_expiry"),
        sa.ForeignKeyConstraint(["host_user_id"], ["users.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["restaurant_id"], ["restaurants.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("code", name="uq_groups_code"),
    )
    op.create_index(op.f("ix_groups_host_user_id"), "groups", ["host_user_id"], unique=False)
    op.create_table(
        "group_members",
        sa.Column("group_id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("seat", sa.SmallInteger(), nullable=False),
        sa.Column("joined_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint("seat >= 1", name="ck_group_members_seat"),
        sa.ForeignKeyConstraint(["group_id"], ["groups.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("group_id", "user_id"),
        sa.UniqueConstraint("group_id", "seat", name="uq_group_members_seat"),
    )
    op.create_index("ix_group_members_user", "group_members", ["user_id"], unique=False)
    op.create_table(
        "group_items",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("group_id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("dish_id", sa.String(length=32), nullable=False),
        sa.Column("quantity", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint("quantity BETWEEN 1 AND 20", name="ck_group_items_quantity"),
        sa.ForeignKeyConstraint(["dish_id"], ["dishes.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["group_id", "user_id"], ["group_members.group_id", "group_members.user_id"],
                                name="fk_group_items_member", ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("group_id", "user_id", "dish_id", name="uq_group_items_member_dish"),
    )
    op.create_index(op.f("ix_group_items_group_id"), "group_items", ["group_id"], unique=False)


def downgrade() -> None:
    op.drop_index(op.f("ix_group_items_group_id"), table_name="group_items")
    op.drop_table("group_items")
    op.drop_index("ix_group_members_user", table_name="group_members")
    op.drop_table("group_members")
    op.drop_index(op.f("ix_groups_host_user_id"), table_name="groups")
    op.drop_table("groups")
