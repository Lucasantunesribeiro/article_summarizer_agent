"""URL do banco: driver fixo e escape para o Alembic (Neon/Supabase)."""

from __future__ import annotations

import configparser

import pytest

from db_url import escape_for_alembic_ini, normalize_database_url


@pytest.mark.parametrize(
    "raw",
    [
        "postgres://u:p@host/db",
        "postgresql://u:p@host/db",
        "postgresql+psycopg2://u:p@host/db",
        "  postgresql://u:p@host/db  ",
    ],
)
def test_postgres_urls_use_psycopg3(raw):
    assert normalize_database_url(raw) == "postgresql+psycopg://u:p@host/db"


def test_neon_query_parameters_are_preserved():
    url = "postgresql://u:p@ep-x-pooler.sa-east-1.aws.neon.tech/neondb?sslmode=require&channel_binding=require"
    assert normalize_database_url(url) == (
        "postgresql+psycopg://u:p@ep-x-pooler.sa-east-1.aws.neon.tech/neondb"
        "?sslmode=require&channel_binding=require"
    )


@pytest.mark.parametrize(
    "url", ["sqlite:///./dev.db", "postgresql+psycopg://u:p@h/db", "mysql://u@h/db"]
)
def test_other_urls_pass_through(url):
    assert normalize_database_url(url) == url


def test_percent_encoded_password_survives_alembic_config():
    """Senha com '@' chega como %40; o ConfigParser do Alembic precisa de %%."""
    url = "postgresql+psycopg://user:pa%40ss%25@host/db"
    parser = configparser.ConfigParser()
    parser.add_section("alembic")
    parser.set("alembic", "sqlalchemy.url", escape_for_alembic_ini(url))
    assert parser.get("alembic", "sqlalchemy.url") == url

    # Sem o escape, é exatamente o erro que set_main_option do Alembic daria.
    with pytest.raises(ValueError, match="interpolation"):
        parser.set("alembic", "raw", url)


def test_psycopg3_driver_is_installed():
    from sqlalchemy.dialects.postgresql import psycopg

    assert psycopg.PGDialect_psycopg.import_dbapi() is not None
