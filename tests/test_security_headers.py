"""Cabeçalhos de segurança: a página só carrega recursos do próprio servidor."""

from __future__ import annotations


def _csp(client) -> dict[str, list[str]]:
    header = client.get("/health/live").headers["Content-Security-Policy"]
    directives = {}
    for part in header.split(";"):
        tokens = part.split()
        if tokens:
            directives[tokens[0]] = tokens[1:]
    return directives


def test_csp_nao_libera_dominio_externo(client):
    for directive, sources in _csp(client).items():
        externos = [s for s in sources if s.startswith(("http:", "https:")) or "." in s]
        assert externos == [], f"{directive} libera {externos}"


def test_fontes_so_do_proprio_servidor(client):
    assert _csp(client)["font-src"] == ["'self'"]


def test_script_sem_inline(client):
    assert _csp(client)["script-src"] == ["'self'"]
