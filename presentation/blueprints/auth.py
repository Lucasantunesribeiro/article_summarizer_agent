"""Authentication blueprint."""

from __future__ import annotations

from datetime import timedelta
from uuid import uuid4

from flask import Blueprint, current_app, jsonify, request
from flask_jwt_extended import (
    create_access_token,
    create_refresh_token,
    get_jwt,
    get_jwt_identity,
    set_access_cookies,
    set_refresh_cookies,
    unset_jwt_cookies,
    unset_refresh_cookies,
    verify_jwt_in_request,
)
from flask_jwt_extended.exceptions import CSRFError, JWTExtendedException, NoAuthorizationError
from jwt.exceptions import PyJWTError

from application.commands import AuthenticateUserCommand
from presentation.blueprints.helpers import (
    GUEST_ID_PREFIX,
    GUEST_ROLE,
    enforce_rate_limit,
    get_container,
)

GUEST_SESSION = timedelta(hours=24)

auth_bp = Blueprint("auth", __name__, url_prefix="/api/auth")


def _build_tokens(user):
    additional_claims = {"role": user.role.value, "username": user.username}
    access_token = create_access_token(identity=user.id, additional_claims=additional_claims)
    refresh_token = create_refresh_token(identity=user.id, additional_claims=additional_claims)
    return access_token, refresh_token


@auth_bp.post("/login")
def api_login():
    limited = enforce_rate_limit("auth")
    if limited:
        return limited

    data = request.get_json(silent=True) or {}
    handler = get_container().authenticate_user_handler
    user = handler.handle(
        AuthenticateUserCommand(
            username=data.get("username", "").strip(),
            password=data.get("password", ""),
        )
    )
    if not user:
        return jsonify({"success": False, "error": "Invalid credentials."}), 401

    access_token, refresh_token = _build_tokens(user)
    # O refresh (30 dias) vai só no cookie HttpOnly: no corpo, um script
    # injetado na página poderia lê-lo e usá-lo fora do site. O token de
    # acesso (24 h) segue no corpo para quem usa a API com Bearer.
    response = jsonify(
        {
            "success": True,
            "access_token": access_token,
            "user": {"id": user.id, "username": user.username, "role": user.role.value},
        }
    )
    set_access_cookies(response, access_token)
    set_refresh_cookies(response, refresh_token)
    return response


@auth_bp.post("/register")
def api_register():
    limited = enforce_rate_limit("auth")
    if limited:
        return limited

    data = request.get_json(silent=True) or {}
    username = data.get("username", "").strip()
    password = data.get("password", "")
    if not username or not password:
        return jsonify({"success": False, "error": "Username and password required."}), 400

    container = get_container()
    if container.user_repository.get_by_username(username):
        return jsonify({"success": False, "error": "Username already taken."}), 409

    from datetime import datetime  # noqa: PLC0415
    from uuid import uuid4  # noqa: PLC0415

    from domain.entities import User, UserRole  # noqa: PLC0415

    user = User(
        id=str(uuid4()),
        username=username,
        password_hash=container.password_service.hash_password(password),
        role=UserRole.VIEWER,
        created_at=datetime.utcnow(),
        updated_at=datetime.utcnow(),
    )
    container.user_repository.add(user)

    access_token, refresh_token = _build_tokens(user)
    resp = jsonify(
        {
            "success": True,
            "access_token": access_token,
            "user": {"id": user.id, "username": user.username, "role": user.role.value},
        }
    )
    resp.status_code = 201
    set_access_cookies(resp, access_token)
    set_refresh_cookies(resp, refresh_token)
    return resp


@auth_bp.post("/guest")
def api_guest():
    """Sessão de visitante: sem cadastro, sem senha e sem acesso de admin.

    Cria só um token de acesso (24 h, sem refresh) com identidade
    "guest-<uuid>". Nada é gravado em users; o histórico do visitante são
    as tarefas com esse owner_id mais os exemplos de demonstração.
    """
    limited = enforce_rate_limit("auth")
    if limited:
        return limited

    user = {"id": f"{GUEST_ID_PREFIX}{uuid4()}", "username": "Visitante", "role": GUEST_ROLE}
    access_token = create_access_token(
        identity=user["id"],
        additional_claims={"role": GUEST_ROLE, "username": user["username"]},
        expires_delta=GUEST_SESSION,
    )
    response = jsonify({"success": True, "user": user})
    # Um refresh de sessão anterior devolveria a conta antiga; remove.
    unset_refresh_cookies(response)
    set_access_cookies(response, access_token)
    return response


@auth_bp.post("/logout")
def api_logout():
    response = jsonify({"success": True, "message": "Logged out."})
    unset_jwt_cookies(response)
    return response


# Token presente mas inutilizável: vencido, assinado com chave antiga
# (rotação ou SECRET_KEY efêmera de dev), revogado ou malformado.
_UNUSABLE_TOKEN_ERRORS = (JWTExtendedException, PyJWTError)


def _is_stale_token_error(exc: Exception) -> bool:
    # CSRF e "sem token" não dizem nada sobre o cookie guardado: apagar a
    # sessão nesses casos deixaria um site de fora deslogar a pessoa.
    return not isinstance(exc, (CSRFError, NoAuthorizationError))


@auth_bp.post("/refresh")
def api_refresh():
    try:
        verify_jwt_in_request(refresh=True)
    except _UNUSABLE_TOKEN_ERRORS as exc:
        response = jsonify({"success": False, "error": "Sessão expirada. Entre de novo."})
        if _is_stale_token_error(exc):
            # Sem isso o navegador reenviava o mesmo cookie morto a cada
            # visita: dois 401 no console por até 30 dias.
            unset_jwt_cookies(response)
        return response, 401
    container = get_container()
    user = container.user_repository.get_by_id(str(get_jwt_identity()))
    if not user or not user.is_active:
        return jsonify({"success": False, "error": "User not found."}), 404

    access_token = create_access_token(
        identity=user.id,
        additional_claims={"role": user.role.value, "username": user.username},
    )
    response = jsonify({"success": True, "access_token": access_token})
    set_access_cookies(response, access_token)
    return response


@auth_bp.get("/me")
def api_me():
    # Visitante sem sessão recebe 200 com user=None: "não logado" é um estado
    # normal, não um erro, e assim o navegador não registra 401 no console.
    try:
        verify_jwt_in_request(optional=True)
    except _UNUSABLE_TOKEN_ERRORS as exc:
        refresh_cookie = current_app.config["JWT_REFRESH_COOKIE_NAME"]
        if request.cookies.get(refresh_cookie) or not _is_stale_token_error(exc):
            # Conta com refresh: o 401 faz o cliente renovar e repetir o /me.
            return jsonify({"success": False, "error": "Sessão expirada."}), 401
        # Visitante de ontem ou cookie de outra chave: vira "não logado" e o
        # cookie morto é apagado, em vez de 401 a cada visita.
        response = jsonify({"success": True, "user": None})
        unset_jwt_cookies(response)
        return response
    identity = get_jwt_identity()
    if identity is None:
        return jsonify({"success": True, "user": None})
    claims = get_jwt()
    return jsonify(
        {
            "success": True,
            "user": {
                "id": str(get_jwt_identity()),
                "username": claims.get("username"),
                "role": claims.get("role"),
            },
        }
    )
