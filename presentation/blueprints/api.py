"""REST API blueprint."""

from __future__ import annotations

import hmac
import os

from flask import Blueprint, Response, current_app, jsonify, request
from flask_jwt_extended import jwt_required
from werkzeug.utils import secure_filename

from application.commands import (
    ClearCacheCommand,
    RotateJwtSecretCommand,
    SubmitSummarizationCommand,
    UpdateSettingsCommand,
)
from application.exports import EXPORT_FORMATS
from application.queries import (
    GetSettingsQuery,
    GetSystemStatusQuery,
    GetTaskDownloadQuery,
    GetTaskStatisticsQuery,
    GetTaskStatusQuery,
    ListTaskHistoryQuery,
)
from config import config
from modules.document_extractor import DocumentError, extract_document
from presentation.blueprints.helpers import (
    enforce_rate_limit,
    get_authenticated_user,
    get_container,
    get_request_identity,
    is_admin_request,
    task_owner_scope,
)

api_bp = Blueprint("api", __name__)


def _url_error(url: str) -> str | None:
    """Motivo pelo qual *url* não pode ser resumida, ou ``None`` se parece válida.

    Validação só de sintaxe, sem DNS: rejeita na hora o que nunca daria certo
    (texto solto, host sem domínio, IP privado literal). A checagem completa de
    SSRF, com resolução de nomes, continua em ``WebScraper`` antes de cada pedido.
    """
    import ipaddress
    from urllib.parse import urlparse

    try:
        parsed = urlparse(url)
        hostname = (parsed.hostname or "").lower()
        _ = parsed.port  # porta inválida levanta ValueError
    except ValueError:
        return "URL inválida."

    if parsed.scheme not in ("http", "https") or not hostname:
        return "URL inválida: use um endereço http(s) completo, como https://site.com/artigo."

    try:
        ip_obj = ipaddress.ip_address(hostname)
    except ValueError:
        ip_obj = None

    if ip_obj is not None:
        if not ip_obj.is_global:
            return "Endereços de rede privada ou local não são permitidos."
        return None

    if hostname == "localhost" or hostname.endswith(
        (".local", ".internal", ".localhost", ".corp", ".home.arpa")
    ):
        return "Endereços de rede privada ou local não são permitidos."

    labels = hostname.split(".")
    if len(labels) < 2 or not all(labels) or not labels[-1].isalpha() or len(labels[-1]) < 2:
        return "URL inválida: o endereço precisa de um domínio, como site.com."
    return None


def _normalise_url(url: str) -> str:
    url = url.strip()
    if not url.startswith(("http://", "https://")):
        if url.startswith("www."):
            url = url[4:]
        url = "https://" + url
    return url


def _choice(data: dict, field: str, default: str, allowed: tuple[str, ...]) -> str | None:
    """Lê *field* de *data*; ausente ou ``null`` vira *default*. ``None`` = inválido."""
    value = data.get(field)
    if value is None:
        return default
    if not isinstance(value, str) or value.strip().lower() not in allowed:
        return None
    return value.strip().lower()


@api_bp.post("/api/sumarizar")
def api_summarize():
    limited = enforce_rate_limit("submit")
    if limited:
        return limited

    data = request.get_json(silent=True)
    if not isinstance(data, dict) or not data:
        return jsonify({"success": False, "error": "JSON body required."}), 400

    raw_url = data.get("url")
    if not isinstance(raw_url, str) or not raw_url.strip():
        return jsonify({"success": False, "error": "Informe a URL do artigo."}), 400
    url = _normalise_url(raw_url)
    url_error = _url_error(url)
    if url_error:
        return jsonify({"success": False, "error": url_error}), 400

    method = _choice(data, "method", "extractive", ("extractive", "generative"))
    if method is None:
        return jsonify(
            {"success": False, "error": 'method must be "extractive" or "generative".'}
        ), 400

    length = _choice(data, "length", "medium", ("short", "medium", "long"))
    if length is None:
        return jsonify(
            {"success": False, "error": 'length must be "short", "medium", or "long".'}
        ), 400

    idempotency_key = request.headers.get("X-Idempotency-Key")
    owner_id, _role = get_request_identity()

    container = get_container()
    busy = _busy_response(container)
    if busy:
        return busy

    task = container.submit_task_handler.handle(
        SubmitSummarizationCommand(
            url=url,
            method=method,
            length=length,
            idempotency_key=idempotency_key,
            owner_id=owner_id,
        )
    )
    return jsonify({"success": True, "task_id": task.id, "message": "Summarisation started."})


def _busy_response(container):
    dispatcher = getattr(container, "task_dispatcher", None)
    if dispatcher is None or not dispatcher.is_saturated():
        return None
    response = jsonify(
        {
            "success": False,
            "error": "Servidor ocupado: muitos resumos em andamento. "
            "Tente de novo em alguns segundos.",
        }
    )
    response.headers["Retry-After"] = "15"
    return response, 503


@api_bp.post("/api/sumarizar-arquivo")
def api_summarize_file():
    """Resume um PDF, DOCX ou TXT enviado como ``multipart/form-data``.

    O texto é extraído aqui, no pedido, para que um arquivo ilegível volte
    como erro na hora (400), sem criar tarefa. O texto segue para o pipeline
    junto do evento; o arquivo em si não é gravado.
    """
    limited = enforce_rate_limit("submit")
    if limited:
        return limited

    upload = request.files.get("arquivo")
    if upload is None or not upload.filename:
        return jsonify({"success": False, "error": "Envie um arquivo no campo 'arquivo'."}), 400

    method = _choice(request.form, "method", "extractive", ("extractive", "generative"))
    if method is None:
        return jsonify(
            {"success": False, "error": 'method must be "extractive" or "generative".'}
        ), 400
    length = _choice(request.form, "length", "medium", ("short", "medium", "long"))
    if length is None:
        return jsonify(
            {"success": False, "error": 'length must be "short", "medium", or "long".'}
        ), 400

    filename = secure_filename(upload.filename) or "documento"
    try:
        document = extract_document(upload.read(), filename)
    except DocumentError as exc:
        return jsonify({"success": False, "error": str(exc)}), 400
    if len(document["content"].strip()) < 100:
        return jsonify({"success": False, "error": "O arquivo tem pouco texto para resumir."}), 400

    owner_id, _role = get_request_identity()
    container = get_container()
    busy = _busy_response(container)
    if busy:
        return busy

    task = container.submit_task_handler.handle(
        SubmitSummarizationCommand(
            url=f"arquivo://{filename}",
            method=method,
            length=length,
            owner_id=owner_id,
            document=document,
        )
    )
    return jsonify({"success": True, "task_id": task.id, "message": "Summarisation started."})


@api_bp.get("/api/tarefa/<task_id>")
def api_task_status(task_id: str):
    limited = enforce_rate_limit("polling")
    if limited:
        return limited

    task = get_container().get_task_status_handler.handle(GetTaskStatusQuery(task_id=task_id))
    if not task:
        return jsonify({"success": False, "error": "Task not found."}), 404
    return jsonify({"success": True, "task": task})


@api_bp.get("/api/download/<task_id>/<fmt>")
def api_download(task_id: str, fmt: str):
    if fmt not in EXPORT_FORMATS:
        return jsonify({"success": False, "error": "Formato inválido. Use txt, md ou json."}), 400
    export = get_container().get_task_download_handler.handle(
        GetTaskDownloadQuery(task_id=task_id, fmt=fmt)
    )
    if not export:
        return jsonify({"success": False, "error": "Resumo não encontrado ou não concluído."}), 404
    return Response(
        export.content,
        mimetype=export.mimetype,
        headers={"Content-Disposition": f'attachment; filename="{export.filename}"'},
    )


@api_bp.get("/api/status")
def api_status():
    return jsonify(
        {
            "success": True,
            "status": get_container().get_system_status_handler.handle(GetSystemStatusQuery()),
        }
    )


@api_bp.get("/api/historico")
@jwt_required()
def api_historico():
    page = request.args.get("page", 1, type=int)
    per_page = min(request.args.get("per_page", 20, type=int), 100)
    data = get_container().list_task_history_handler.handle(
        ListTaskHistoryQuery(page=max(page, 1), per_page=per_page, owner_ids=task_owner_scope())
    )
    return jsonify({"success": True, **data})


@api_bp.get("/api/estatisticas")
@jwt_required()
def api_statistics():
    return jsonify(
        {
            "success": True,
            "stats": get_container().get_task_statistics_handler.handle(
                GetTaskStatisticsQuery(owner_ids=task_owner_scope())
            ),
        }
    )


@api_bp.post("/api/limpar-cache")
@jwt_required()
def api_clear_cache():
    limited = enforce_rate_limit("admin")
    if limited:
        return limited
    if not is_admin_request():
        return jsonify({"success": False, "error": "Unauthorised."}), 403

    user = get_authenticated_user()
    result = get_container().clear_cache_handler.handle(
        ClearCacheCommand(
            actor_user_id=user.id if user else None,
            actor_username=user.username if user else None,
        )
    )
    return jsonify(result)


@api_bp.post("/api/admin/rotate-secret")
@jwt_required()
def api_rotate_secret():
    limited = enforce_rate_limit("admin")
    if limited:
        return limited
    if not is_admin_request():
        return jsonify({"success": False, "error": "Unauthorised."}), 403

    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        data = {}
    try:
        grace_period = int(data.get("grace_period", 3600))
    except (TypeError, ValueError):
        grace_period = -1
    if not 0 <= grace_period <= 7 * 24 * 3600:
        return jsonify(
            {"success": False, "error": "grace_period deve ser um inteiro entre 0 e 604800."}
        ), 400
    new_secret = data.get("new_secret")
    if new_secret is not None and (not isinstance(new_secret, str) or len(new_secret) < 32):
        return jsonify(
            {"success": False, "error": "new_secret deve ser texto com pelo menos 32 caracteres."}
        ), 400

    user = get_authenticated_user()
    result = get_container().rotate_jwt_secret_handler.handle(
        RotateJwtSecretCommand(
            actor_user_id=user.id if user else None,
            actor_username=user.username if user else None,
            new_secret=new_secret,
            grace_period_seconds=grace_period,
        )
    )
    return jsonify(result)


@api_bp.get("/api/settings")
@jwt_required()
def api_get_settings():
    # Limites de uso e de scraping são detalhe de operação: só o admin lê.
    user = get_authenticated_user()
    if not user or not user.can_manage_system():
        return jsonify({"success": False, "error": "Forbidden."}), 403
    return jsonify(
        {
            "success": True,
            "settings": get_container().get_settings_handler.handle(GetSettingsQuery()),
        }
    )


@api_bp.put("/api/settings")
@jwt_required()
def api_update_settings():
    user = get_authenticated_user()
    if not user or not user.can_manage_system():
        return jsonify({"success": False, "error": "Forbidden."}), 403

    payload = request.get_json(silent=True) or {}
    values = payload.get("settings", {})
    if not isinstance(values, dict):
        return jsonify({"success": False, "error": "settings must be an object."}), 400

    saved = get_container().update_settings_handler.handle(
        UpdateSettingsCommand(
            actor_user_id=user.id,
            actor_username=user.username,
            values=values,
        )
    )
    return jsonify({"success": True, "settings": saved})


@api_bp.post("/api/settings/test")
@jwt_required()
def api_test_settings():
    user = get_authenticated_user()
    if not user or not user.can_manage_system():
        return jsonify({"success": False, "error": "Forbidden."}), 403
    return jsonify(
        {
            "success": True,
            "message": "Configuration validated.",
            "status": get_container().get_system_status_handler.handle(GetSystemStatusQuery()),
        }
    )


def _metrics_access_error():
    """Decide se o pedido pode ler /metrics; devolve a resposta de erro ou None.

    - Com METRICS_TOKEN definido: exige ``Authorization: Bearer <valor>``,
      comparado em tempo constante.
    - Sem METRICS_TOKEN: aberto só em desenvolvimento (FLASK_DEBUG=true, como
      no docker compose com Prometheus). Em produção responde 404, para não
      expor métricas internas na demo pública.
    """
    expected = os.getenv("METRICS_TOKEN", "")
    if expected:
        auth = request.headers.get("Authorization", "")
        provided = auth[7:] if auth.startswith("Bearer ") else ""
        if not hmac.compare_digest(provided.encode(), expected.encode()):
            return jsonify({"error": "unauthorized"}), 401
        return None
    if os.getenv("FLASK_DEBUG", "false").lower() == "true":
        return None
    return jsonify({"error": "Not found"}), 404


@api_bp.get("/metrics")
def metrics():
    denied = _metrics_access_error()
    if denied is not None:
        return denied
    prometheus = current_app.extensions.get("prometheus")  # type: ignore[name-defined]
    if not prometheus:
        return Response("prometheus_client not installed", status=501, mimetype="text/plain")
    return Response(
        prometheus["generate_latest"](prometheus["registry"]),
        mimetype="text/plain; version=0.0.4",
    )


@api_bp.get("/health/live")
def health_live():
    """Liveness: só confirma que o processo responde, sem tocar banco ou Redis.

    Usado pelo health check do Render e pelo keep-alive: assim os pings não
    acordam o Postgres gratuito (Neon cobra horas de computação ativa).
    """
    return jsonify({"status": "ok"}), 200


@api_bp.get("/health")
def health():
    checks = {"agent": True}

    redis_url = os.getenv("REDIS_URL", "")
    if redis_url:
        try:
            import redis as redis_lib

            redis_lib.from_url(redis_url).ping()
            checks["redis"] = True
        except Exception:
            checks["redis"] = False
    else:
        checks["redis"] = None

    try:
        from database import init_db

        init_db()
        checks["db"] = True
    except Exception:
        checks["db"] = False

    from modules.llm.providers import configured_providers

    status_code = 200 if all(value is not False for value in checks.values()) else 503
    return (
        jsonify(
            {
                "status": "ok" if status_code == 200 else "degraded",
                "checks": checks,
                "gemini_model": config.gemini.model_id,
                # Só os nomes dos provedores com chave definida, nunca a chave.
                "llm_providers": configured_providers(),
                "summarization_method": config.summarization.method,
            }
        ),
        status_code,
    )
