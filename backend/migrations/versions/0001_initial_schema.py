"""Create the initial 13-table commerce and conversation schema.

Revision ID: 0001_initial_schema
Revises: None
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0001_initial_schema"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table('restaurants',
    sa.Column('id', sa.String(length=32), nullable=False),
    sa.Column('name', sa.Text(), nullable=False),
    sa.Column('city', sa.String(length=100), nullable=False),
    sa.Column('cuisine', sa.Text(), nullable=False),
    sa.Column('description', sa.Text(), nullable=False),
    sa.Column('lat', sa.Numeric(precision=9, scale=6), nullable=False),
    sa.Column('lng', sa.Numeric(precision=9, scale=6), nullable=False),
    sa.Column('rating', sa.Numeric(precision=2, scale=1), nullable=False),
    sa.Column('open_hours', sa.String(length=32), nullable=False),
    sa.Column('is_open', sa.Boolean(), server_default=sa.text('true'), nullable=False),
    sa.Column('price_band', sa.SmallInteger(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.CheckConstraint('lat BETWEEN -90 AND 90', name='ck_restaurants_lat'),
    sa.CheckConstraint('lng BETWEEN -180 AND 180', name='ck_restaurants_lng'),
    sa.CheckConstraint('price_band BETWEEN 1 AND 4', name='ck_restaurants_price_band'),
    sa.CheckConstraint('rating BETWEEN 0 AND 5', name='ck_restaurants_rating'),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_restaurants_city'), 'restaurants', ['city'], unique=False)
    op.create_table('users',
    sa.Column('id', sa.Uuid(), nullable=False),
    sa.Column('email', sa.String(length=320), nullable=True),
    sa.Column('password_hash', sa.Text(), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('email')
    )
    op.create_table('addresses',
    sa.Column('id', sa.Uuid(), nullable=False),
    sa.Column('user_id', sa.Uuid(), nullable=False),
    sa.Column('label', sa.String(length=100), server_default='Default', nullable=False),
    sa.Column('address_line', sa.Text(), nullable=True),
    sa.Column('city', sa.String(length=100), nullable=False),
    sa.Column('lat', sa.Numeric(precision=9, scale=6), nullable=False),
    sa.Column('lng', sa.Numeric(precision=9, scale=6), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.CheckConstraint('lat BETWEEN -90 AND 90', name='ck_addresses_lat'),
    sa.CheckConstraint('lng BETWEEN -180 AND 180', name='ck_addresses_lng'),
    sa.ForeignKeyConstraint(['user_id'], ['users.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('id', 'user_id', name='uq_addresses_id_user')
    )
    op.create_index(op.f('ix_addresses_user_id'), 'addresses', ['user_id'], unique=False)
    op.create_table('carts',
    sa.Column('id', sa.Uuid(), nullable=False),
    sa.Column('user_id', sa.Uuid(), nullable=False),
    sa.Column('restaurant_id', sa.String(length=32), nullable=True),
    sa.Column('version', sa.Integer(), server_default='0', nullable=False),
    sa.Column('budget_limit', sa.Numeric(precision=12, scale=2), nullable=True),
    sa.Column('budget_source', sa.String(length=16), nullable=True),
    sa.Column('budget_strict', sa.Boolean(), server_default=sa.text('false'), nullable=False),
    sa.Column('eta_limit_minutes', sa.Integer(), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.CheckConstraint("(budget_limit IS NULL AND budget_source IS NULL AND NOT budget_strict) OR (budget_limit IS NOT NULL AND budget_source IS NOT NULL AND ((budget_source = 'profile' AND NOT budget_strict) OR (budget_source = 'request' AND budget_strict)))", name='ck_carts_budget_policy'),
    sa.CheckConstraint('budget_limit >= 0', name='ck_carts_budget'),
    sa.CheckConstraint('eta_limit_minutes > 0', name='ck_carts_eta'),
    sa.CheckConstraint('version >= 0', name='ck_carts_version'),
    sa.ForeignKeyConstraint(['restaurant_id'], ['restaurants.id'], ondelete='RESTRICT'),
    sa.ForeignKeyConstraint(['user_id'], ['users.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('id', 'restaurant_id', name='uq_carts_id_restaurant'),
    sa.UniqueConstraint('id', 'user_id', name='uq_carts_id_user'),
    sa.UniqueConstraint('user_id', name='uq_carts_user')
    )
    op.create_table('conversations',
    sa.Column('id', sa.Uuid(), nullable=False),
    sa.Column('user_id', sa.Uuid(), nullable=False),
    sa.Column('chat_allergies', postgresql.ARRAY(sa.Text()), server_default=sa.text("'{}'::text[]"), nullable=False),
    sa.Column('pending_action', sa.String(length=64), nullable=True),
    sa.Column('pending_payload', postgresql.JSONB(none_as_null=True, astext_type=sa.Text()), nullable=True),
    sa.Column('pending_cart_version', sa.Integer(), nullable=True),
    sa.Column('pending_expires_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('pending_used_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.CheckConstraint("pending_payload IS NULL OR jsonb_typeof(pending_payload) = 'object'", name='ck_conversations_pending_payload'),
    sa.CheckConstraint('(pending_action IS NULL AND pending_payload IS NULL AND pending_cart_version IS NULL AND pending_expires_at IS NULL AND pending_used_at IS NULL) OR (pending_action IS NOT NULL AND pending_payload IS NOT NULL AND pending_cart_version IS NOT NULL AND pending_expires_at IS NOT NULL)', name='ck_conversations_pending_complete'),
    sa.CheckConstraint('pending_cart_version >= 0', name='ck_conversations_pending_version'),
    sa.CheckConstraint('pending_used_at IS NULL OR (pending_used_at >= created_at AND pending_used_at <= pending_expires_at)', name='ck_conversations_pending_used'),
    sa.ForeignKeyConstraint(['user_id'], ['users.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index('ix_conversations_user_created', 'conversations', ['user_id', 'created_at'], unique=False)
    op.create_table('dishes',
    sa.Column('id', sa.String(length=32), nullable=False),
    sa.Column('restaurant_id', sa.String(length=32), nullable=False),
    sa.Column('name', sa.Text(), nullable=False),
    sa.Column('veg_type', sa.String(length=8), nullable=False),
    sa.Column('jain_friendly', sa.Boolean(), server_default=sa.text('false'), nullable=False),
    sa.Column('spice_level', sa.SmallInteger(), nullable=False),
    sa.Column('allergens', postgresql.ARRAY(sa.Text()), server_default=sa.text("'{}'::text[]"), nullable=False),
    sa.Column('price', sa.Numeric(precision=12, scale=2), nullable=False),
    sa.Column('prep_minutes', sa.SmallInteger(), nullable=False),
    sa.Column('rating', sa.Numeric(precision=2, scale=1), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.CheckConstraint("veg_type IN ('veg', 'egg', 'nonveg')", name='ck_dishes_veg_type'),
    sa.CheckConstraint('prep_minutes > 0', name='ck_dishes_prep'),
    sa.CheckConstraint('price >= 0', name='ck_dishes_price'),
    sa.CheckConstraint('rating BETWEEN 0 AND 5', name='ck_dishes_rating'),
    sa.CheckConstraint('spice_level BETWEEN 0 AND 5', name='ck_dishes_spice'),
    sa.ForeignKeyConstraint(['restaurant_id'], ['restaurants.id'], ondelete='RESTRICT'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('id', 'restaurant_id', name='uq_dishes_id_restaurant')
    )
    op.create_index(op.f('ix_dishes_restaurant_id'), 'dishes', ['restaurant_id'], unique=False)
    op.create_table('user_profiles',
    sa.Column('user_id', sa.Uuid(), nullable=False),
    sa.Column('diet', sa.String(length=16), nullable=False),
    sa.Column('allergens', postgresql.ARRAY(sa.Text()), server_default=sa.text("'{}'::text[]"), nullable=False),
    sa.Column('default_budget', sa.Numeric(precision=12, scale=2), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.CheckConstraint("diet IN ('veg', 'jain', 'eggetarian', 'nonveg')", name='ck_profiles_diet'),
    sa.CheckConstraint('default_budget >= 0', name='ck_profiles_budget'),
    sa.ForeignKeyConstraint(['user_id'], ['users.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('user_id')
    )
    op.create_table('cart_items',
    sa.Column('cart_id', sa.Uuid(), nullable=False),
    sa.Column('dish_id', sa.String(length=32), nullable=False),
    sa.Column('restaurant_id', sa.String(length=32), nullable=False),
    sa.Column('quantity', sa.Integer(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.CheckConstraint('quantity > 0', name='ck_cart_items_quantity'),
    sa.ForeignKeyConstraint(['cart_id', 'restaurant_id'], ['carts.id', 'carts.restaurant_id'], name='fk_cart_items_cart_restaurant', ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['dish_id', 'restaurant_id'], ['dishes.id', 'dishes.restaurant_id'], name='fk_cart_items_dish_restaurant', ondelete='RESTRICT'),
    sa.PrimaryKeyConstraint('cart_id', 'dish_id')
    )
    op.create_table('messages',
    sa.Column('id', sa.Uuid(), nullable=False),
    sa.Column('conversation_id', sa.Uuid(), nullable=False),
    sa.Column('role', sa.String(length=16), nullable=False),
    sa.Column('content', sa.Text(), nullable=False),
    sa.Column('tool_call_id', sa.String(length=128), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.CheckConstraint("role IN ('system', 'user', 'assistant', 'tool')", name='ck_messages_role'),
    sa.ForeignKeyConstraint(['conversation_id'], ['conversations.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index('ix_messages_conversation_created', 'messages', ['conversation_id', 'created_at'], unique=False)
    op.create_table('order_confirmations',
    sa.Column('id', sa.Uuid(), nullable=False),
    sa.Column('user_id', sa.Uuid(), nullable=False),
    sa.Column('cart_id', sa.Uuid(), nullable=False),
    sa.Column('cart_version', sa.Integer(), nullable=False),
    sa.Column('address_id', sa.Uuid(), nullable=False),
    sa.Column('items_snapshot', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
    sa.Column('prices_snapshot', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
    sa.Column('address_snapshot', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
    sa.Column('limits_snapshot', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
    sa.Column('total_amount', sa.Numeric(precision=12, scale=2), nullable=False),
    sa.Column('warning_codes', postgresql.ARRAY(sa.Text()), server_default=sa.text("'{}'::text[]"), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('expires_at', sa.DateTime(timezone=True), server_default=sa.text("CURRENT_TIMESTAMP + INTERVAL '5 minutes'"), nullable=False),
    sa.Column('used_at', sa.DateTime(timezone=True), nullable=True),
    sa.CheckConstraint("jsonb_typeof(address_snapshot) = 'object'", name='ck_confirmations_address'),
    sa.CheckConstraint("jsonb_typeof(items_snapshot) = 'array'", name='ck_confirmations_items'),
    sa.CheckConstraint("jsonb_typeof(limits_snapshot) = 'object'", name='ck_confirmations_limits'),
    sa.CheckConstraint("jsonb_typeof(prices_snapshot) = 'object'", name='ck_confirmations_prices'),
    sa.CheckConstraint('cart_version >= 0', name='ck_confirmations_version'),
    sa.CheckConstraint('expires_at > created_at', name='ck_confirmations_expiry'),
    sa.CheckConstraint('total_amount >= 0', name='ck_confirmations_total'),
    sa.CheckConstraint('used_at IS NULL OR (used_at >= created_at AND used_at <= expires_at)', name='ck_confirmations_used'),
    sa.ForeignKeyConstraint(['address_id', 'user_id'], ['addresses.id', 'addresses.user_id'], name='fk_confirmations_owned_address', ondelete='RESTRICT'),
    sa.ForeignKeyConstraint(['cart_id', 'user_id'], ['carts.id', 'carts.user_id'], name='fk_confirmations_owned_cart', ondelete='RESTRICT'),
    sa.ForeignKeyConstraint(['user_id'], ['users.id'], ondelete='RESTRICT'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('id', 'user_id', name='uq_confirmations_id_user')
    )
    op.create_table('orders',
    sa.Column('id', sa.Uuid(), nullable=False),
    sa.Column('user_id', sa.Uuid(), nullable=False),
    sa.Column('confirmation_id', sa.Uuid(), nullable=False),
    sa.Column('restaurant_id', sa.String(length=32), nullable=False),
    sa.Column('restaurant_name', sa.Text(), nullable=False),
    sa.Column('address_snapshot', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
    sa.Column('total_amount', sa.Numeric(precision=12, scale=2), nullable=False),
    sa.Column('status', sa.String(length=24), server_default='PLACED', nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.CheckConstraint("jsonb_typeof(address_snapshot) = 'object'", name='ck_orders_address'),
    sa.CheckConstraint("status IN ('PLACED', 'ACCEPTED', 'PREPARING', 'OUT_FOR_DELIVERY', 'DELIVERED', 'CANCELLED')", name='ck_orders_status'),
    sa.CheckConstraint('total_amount >= 0', name='ck_orders_total'),
    sa.ForeignKeyConstraint(['confirmation_id', 'user_id'], ['order_confirmations.id', 'order_confirmations.user_id'], name='fk_orders_owned_confirmation', ondelete='RESTRICT'),
    sa.ForeignKeyConstraint(['restaurant_id'], ['restaurants.id'], ondelete='RESTRICT'),
    sa.ForeignKeyConstraint(['user_id'], ['users.id'], ondelete='RESTRICT'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('confirmation_id', name='uq_orders_confirmation')
    )
    op.create_index('ix_orders_user_created', 'orders', ['user_id', 'created_at'], unique=False)
    op.create_table('order_items',
    sa.Column('id', sa.Uuid(), nullable=False),
    sa.Column('order_id', sa.Uuid(), nullable=False),
    sa.Column('dish_id', sa.String(length=32), nullable=True),
    sa.Column('dish_id_snapshot', sa.String(length=32), nullable=False),
    sa.Column('dish_name', sa.Text(), nullable=False),
    sa.Column('unit_price', sa.Numeric(precision=12, scale=2), nullable=False),
    sa.Column('quantity', sa.Integer(), nullable=False),
    sa.CheckConstraint('quantity > 0', name='ck_order_items_quantity'),
    sa.CheckConstraint('unit_price >= 0', name='ck_order_items_price'),
    sa.ForeignKeyConstraint(['dish_id'], ['dishes.id'], ondelete='SET NULL'),
    sa.ForeignKeyConstraint(['order_id'], ['orders.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_order_items_order_id'), 'order_items', ['order_id'], unique=False)
    op.create_table('order_status_history',
    sa.Column('id', sa.Uuid(), nullable=False),
    sa.Column('order_id', sa.Uuid(), nullable=False),
    sa.Column('status', sa.String(length=24), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.CheckConstraint("status IN ('PLACED', 'ACCEPTED', 'PREPARING', 'OUT_FOR_DELIVERY', 'DELIVERED', 'CANCELLED')", name='ck_order_history_status'),
    sa.ForeignKeyConstraint(['order_id'], ['orders.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index('ix_order_history_order_created', 'order_status_history', ['order_id', 'created_at'], unique=False)


def downgrade() -> None:
    op.drop_index('ix_order_history_order_created', table_name='order_status_history')
    op.drop_table('order_status_history')
    op.drop_index(op.f('ix_order_items_order_id'), table_name='order_items')
    op.drop_table('order_items')
    op.drop_index('ix_orders_user_created', table_name='orders')
    op.drop_table('orders')
    op.drop_table('order_confirmations')
    op.drop_index('ix_messages_conversation_created', table_name='messages')
    op.drop_table('messages')
    op.drop_table('cart_items')
    op.drop_table('user_profiles')
    op.drop_index(op.f('ix_dishes_restaurant_id'), table_name='dishes')
    op.drop_table('dishes')
    op.drop_index('ix_conversations_user_created', table_name='conversations')
    op.drop_table('conversations')
    op.drop_table('carts')
    op.drop_index(op.f('ix_addresses_user_id'), table_name='addresses')
    op.drop_table('addresses')
    op.drop_table('users')
    op.drop_index(op.f('ix_restaurants_city'), table_name='restaurants')
    op.drop_table('restaurants')
