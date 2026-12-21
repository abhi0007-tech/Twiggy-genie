import pytest
from sqlalchemy import text

from backend.config import Settings
from backend.database import DatabaseConfigurationError, create_database_engine, get_database_url


@pytest.mark.neon
def test_select_one_against_neon():
    """Opt-in: execute only SELECT 1; never create tables or run migrations."""
    engine = None
    failure = None
    result = None
    try:
        settings = Settings()
        url = get_database_url(settings)
        if not url.host.lower().endswith(".neon.tech"):
            failure = "DATABASE_URL does not target a Neon hostname. Connection details are hidden."
        else:
            engine = create_database_engine(settings)
            with engine.connect() as connection:
                result = connection.execute(text("SELECT 1")).scalar_one()
    except DatabaseConfigurationError as exc:
        failure = str(exc)
    except Exception:
        # Driver errors can contain connection details; never expose them in pytest.
        failure = "Neon SELECT 1 failed. Check network access, credentials, and TLS settings. Connection details are hidden."
    finally:
        if engine is not None:
            engine.dispose()

    if failure:
        pytest.fail(failure, pytrace=False)
    assert result == 1
