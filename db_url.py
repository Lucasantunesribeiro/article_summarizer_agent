"""Normalização da URL do banco, sem efeitos colaterais (usada pelo app e pelo Alembic)."""

from __future__ import annotations

# Driver explícito: o SQLAlchemy 2.0 usa psycopg2 para "postgresql://" e o 2.1
# usa psycopg 3. Fixar o driver evita depender da versão instalada.
POSTGRES_DRIVER_PREFIX = "postgresql+psycopg://"
_BARE_PREFIXES = ("postgres://", "postgresql://", "postgresql+psycopg2://")


def normalize_database_url(url: str) -> str:
    """Converte URLs de Postgres (Neon, Supabase, Heroku) para o driver psycopg 3.

    Mantém usuário, senha, host e parâmetros (``sslmode``, ``channel_binding``)
    como vieram; só troca o esquema. URLs de outros bancos passam intactas.
    """
    url = url.strip()
    for prefix in _BARE_PREFIXES:
        if url.startswith(prefix):
            return POSTGRES_DRIVER_PREFIX + url[len(prefix) :]
    return url


def escape_for_alembic_ini(url: str) -> str:
    """Escapa ``%`` para o ConfigParser do Alembic.

    Senhas com caracteres especiais chegam codificadas (ex.: ``%40``); sem o
    escape, ``set_main_option`` falha com erro de interpolação.
    """
    return url.replace("%", "%%")
