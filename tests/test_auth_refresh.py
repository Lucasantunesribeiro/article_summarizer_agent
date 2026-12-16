"""Renovação da sessão por cookie (POST /api/auth/refresh).

O frontend (frontend/src/api/client.ts) chama o refresh quando um pedido
recebe 401 e manda no cabeçalho X-CSRF-TOKEN o valor do cookie
csrf_refresh_token. Estes testes travam esse contrato do lado do servidor.
"""

from __future__ import annotations

import os
from datetime import timedelta

import jwt
from flask_jwt_extended import create_access_token, create_refresh_token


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


def _expired_access(app_instance) -> str:
    with app_instance.app_context():
        return create_access_token(
            identity="guest-antigo",
            additional_claims={"role": "guest", "username": "Visitante"},
            expires_delta=timedelta(seconds=-60),
        )


def _cleared(response, name: str) -> bool:
    return any(
        c.startswith(f"{name}=;") and "Expires=Thu, 01 Jan 1970" in c
        for c in response.headers.getlist("Set-Cookie")
    )


class TestSessaoVencida:
    """Cookie vencido ou de outra chave não pode virar 401 a cada visita."""

    def test_me_com_acesso_vencido_e_sem_refresh_vira_nao_logado(self, client, app_instance):
        client.set_cookie("access_token_cookie", _expired_access(app_instance))

        response = client.get("/api/auth/me")

        assert response.status_code == 200
        assert response.get_json() == {"success": True, "user": None}
        assert _cleared(response, "access_token_cookie")

    def test_me_com_cookie_de_outra_chave_vira_nao_logado(self, client):
        forjado = jwt.encode(
            {"sub": "x", "type": "access"},
            "chave-de-outro-servidor-com-32-bytes-ou-mais",
            algorithm="HS256",
        )
        client.set_cookie("access_token_cookie", forjado)

        response = client.get("/api/auth/me")

        assert response.status_code == 200
        assert response.get_json()["user"] is None

    def test_me_com_acesso_vencido_e_refresh_pede_renovacao(self, client, app_instance):
        _login_with_cookies(client)
        client.set_cookie("access_token_cookie", _expired_access(app_instance))

        assert client.get("/api/auth/me").status_code == 401

        csrf = client.get_cookie("csrf_refresh_token").value
        assert client.post("/api/auth/refresh", headers={"X-CSRF-TOKEN": csrf}).status_code == 200
        me = client.get("/api/auth/me").get_json()
        assert me["user"]["username"] == os.environ["ADMIN_USER"]

    def test_refresh_vencido_apaga_os_cookies(self, client, app_instance):
        with app_instance.app_context():
            vencido = create_refresh_token(identity="x", expires_delta=timedelta(seconds=-60))
        client.set_cookie("refresh_token_cookie", vencido)
        # O navegador manda o CSRF que veio junto com o token (cookie
        # csrf_refresh_token); aqui ele sai do próprio token.
        csrf = jwt.decode(vencido, options={"verify_signature": False})["csrf"]

        response = client.post("/api/auth/refresh", headers={"X-CSRF-TOKEN": csrf})

        assert response.status_code == 401
        assert _cleared(response, "refresh_token_cookie")

    def test_refresh_com_csrf_errado_nao_apaga_a_sessao(self, client):
        _login_with_cookies(client)
        csrf = client.get_cookie("csrf_access_token").value

        response = client.post("/api/auth/refresh", headers={"X-CSRF-TOKEN": csrf})

        assert response.status_code == 401
        assert not _cleared(response, "refresh_token_cookie")
