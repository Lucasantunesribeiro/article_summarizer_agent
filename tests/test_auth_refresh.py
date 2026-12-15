"""Renovação da sessão por cookie (POST /api/auth/refresh).

O frontend (frontend/src/api/client.ts) chama o refresh quando um pedido
recebe 401 e manda no cabeçalho X-CSRF-TOKEN o valor do cookie
csrf_refresh_token. Estes testes travam esse contrato do lado do servidor.
"""

from __future__ import annotations

import os


def _login_with_cookies(client) -> None:
    response = client.post(
        "/api/auth/login",
        json={"username": os.environ["ADMIN_USER"], "password": os.environ["ADMIN_PASSWORD"]},
    )
    assert response.status_code == 200


class TestRefresh:
    def test_refresh_with_refresh_csrf_issues_new_access_cookie(self, client):
        _login_with_cookies(client)
        csrf = client.get_cookie("csrf_refresh_token").value

        response = client.post("/api/auth/refresh", headers={"X-CSRF-TOKEN": csrf})

        assert response.status_code == 200
        cookies = response.headers.getlist("Set-Cookie")
        assert any(c.startswith("access_token_cookie=") for c in cookies)

    def test_refresh_rejects_access_csrf(self, client):
        _login_with_cookies(client)
        csrf = client.get_cookie("csrf_access_token").value

        response = client.post("/api/auth/refresh", headers={"X-CSRF-TOKEN": csrf})

        assert response.status_code == 401

    def test_refresh_without_csrf_is_rejected(self, client):
        _login_with_cookies(client)

        assert client.post("/api/auth/refresh").status_code == 401

    def test_guest_cannot_refresh(self, client):
        assert client.post("/api/auth/guest").status_code == 200

        assert client.post("/api/auth/refresh").status_code == 401
