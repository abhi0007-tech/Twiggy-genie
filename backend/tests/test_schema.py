from io import StringIO

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import DateTime, Numeric, String

from backend import models
from backend.config import Settings
from backend.database import Base


EXPECTED_TABLES = {
    "users", "user_profiles", "addresses", "restaurants", "dishes", "carts", "cart_items",
    "order_confirmations", "orders", "order_items", "order_status_history", "conversations", "messages",
    "groups", "group_members", "group_items",
}


def test_exact_application_tables_and_eval_user_columns():
    assert set(Base.metadata.tables) == EXPECTED_TABLES
    assert models.User.__table__.c.email.nullable
    assert models.User.__table__.c.password_hash.nullable
    assert "password" not in models.User.__table__.c
    assert "pending_actions" not in Base.metadata.tables


def test_money_and_timestamps_have_safe_types():
    money_fields = {
        "user_profiles": ["default_budget"], "dishes": ["price"], "carts": ["budget_limit"],
        "order_confirmations": ["total_amount"], "orders": ["total_amount"], "order_items": ["unit_price"],
    }
    for table_name, columns in money_fields.items():
        for name in columns:
            column = Base.metadata.tables[table_name].c[name]
            assert isinstance(column.type, Numeric)
            assert column.type.scale == 2
    for table in Base.metadata.tables.values():
        for column in table.c:
            if isinstance(column.type, DateTime):
                assert column.type.timezone


def test_catalogue_fields_match_inspected_files():
    assert set(models.Restaurant.__table__.c.keys()) >= {
        "id", "name", "city", "cuisine", "description", "lat", "lng", "rating", "open_hours", "is_open", "price_band",
    }
    assert set(models.Dish.__table__.c.keys()) >= {
        "id", "restaurant_id", "name", "veg_type", "jain_friendly", "spice_level", "allergens", "price", "prep_minutes", "rating",
    }
    assert isinstance(models.Restaurant.__table__.c.id.type, String)
    assert isinstance(models.Dish.__table__.c.id.type, String)


def test_offline_migration_creates_only_expected_tables():
    config = Config("alembic.ini", output_buffer=StringIO())
    config.attributes["settings"] = Settings(_env_file=None, database_url="postgresql://synthetic@localhost/preview")
    command.upgrade(config, "head", sql=True)
    sql = config.output_buffer.getvalue()

    assert sql.count("CREATE TABLE ") == 17  # 16 application tables + Alembic bookkeeping.
    for name in EXPECTED_TABLES:
        assert f"CREATE TABLE {name} (" in sql
    assert "DROP TABLE" not in sql
    assert "pending_actions" not in sql
    assert "TIMESTAMP WITH TIME ZONE" in sql
    assert "ALTER TABLE carts ADD COLUMN eta_source" in sql
    assert "UPDATE carts SET eta_source = 'request' WHERE eta_limit_minutes IS NOT NULL" in sql
    assert "ck_carts_eta_source" in sql
    assert "ck_group_items_quantity" in sql and "fk_group_items_member" in sql
    groups_sql = sql.split("0002_cart_eta_source -> 0003_group_orders")[1]
    assert groups_sql.count("CREATE TABLE ") == 3 and "ALTER TABLE" not in groups_sql and "DROP" not in groups_sql


@pytest.mark.parametrize("app_env", ["production", "staging", "test"])
def test_online_migrations_refuse_other_environments(app_env):
    config = Config("alembic.ini")
    config.attributes["settings"] = Settings(_env_file=None, app_env=app_env)
    with pytest.raises(RuntimeError, match="require APP_ENV=development"):
        command.upgrade(config, "head")
