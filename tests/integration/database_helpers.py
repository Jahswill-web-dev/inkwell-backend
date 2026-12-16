from alembic.config import Config

from app.core.config import Settings


def alembic_config(database_url: str) -> Config:
    config = Config("alembic.ini")
    config.set_main_option("sqlalchemy.url", database_url)
    return config


def require_test_url(settings: Settings) -> str:
    assert settings.test_database_url is not None
    return settings.test_database_url
