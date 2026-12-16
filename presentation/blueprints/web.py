"""Web blueprint — serves React SPA for all non-API routes."""

from __future__ import annotations

from pathlib import Path

from flask import (
    Blueprint,
    abort,
    current_app,
    make_response,
    redirect,
    send_file,
    send_from_directory,
    url_for,
)
from flask_jwt_extended import unset_jwt_cookies

web_bp = Blueprint("web", __name__)

# O index.html do build traz uma cópia estática da primeira tela da página
# inicial entre estes marcadores, para pintar antes do JavaScript. Nas outras
# rotas (login, histórico) ela apareceria por um instante no lugar errado, então
# sai antes de o arquivo ser enviado.
_SHELL_INICIO = "<!--shell-->"
_SHELL_FIM = "<!--/shell-->"


def _sem_shell(html: str) -> str:
    inicio = html.find(_SHELL_INICIO)
    fim = html.find(_SHELL_FIM)
    if inicio == -1 or fim < inicio:
        return html
    return html[:inicio] + html[fim + len(_SHELL_FIM) :]


_CACHE_IMUTAVEL = "public, max-age=31536000, immutable"


def _serve_spa(com_shell: bool = False):
    index = Path(current_app.static_folder) / "dist" / "index.html"
    if index.exists():
        if com_shell:
            return send_file(str(index))
        resposta = make_response(_sem_shell(index.read_text(encoding="utf-8")))
        resposta.mimetype = "text/html"
        resposta.headers["Cache-Control"] = "no-cache"
        return resposta
    # SPA not built — return a minimal placeholder so the API still works
    return (
        "<html><body><p>Frontend not built. Run <code>cd frontend && npm run build</code>.</p></body></html>",
        503,
    )


@web_bp.get("/")
def index():
    return _serve_spa(com_shell=True)


@web_bp.get("/assets/<path:filename>")
def dist_assets(filename: str):
    """Serve Vite-built JS/CSS assets from static/dist/assets/.

    Must be declared before the catch-all so Flask matches it first and
    returns the correct MIME type instead of serving index.html.
    """
    dist_assets_dir = Path(current_app.static_folder) / "dist" / "assets"
    resposta = send_from_directory(str(dist_assets_dir), filename)
    # O Vite põe o hash do conteúdo no nome (index-DDDkT25v.js): arquivo
    # mudou, nome mudou. Por isso o navegador e o Cloudflare podem guardar
    # por um ano sem perguntar de novo. O index.html segue sem cache, e é
    # ele que aponta para os nomes novos depois de cada deploy.
    resposta.headers["Cache-Control"] = _CACHE_IMUTAVEL
    return resposta


@web_bp.get("/logout")
def logout():
    """Clear JWT cookies and redirect to root (React handles the login page)."""
    response = redirect(url_for("web.index"))
    unset_jwt_cookies(response)
    return response


@web_bp.get("/<path:path>")
def react_fallback(path: str):
    """Catch-all for React Router client-side routes.

    API and auth prefixes are intentionally excluded — their 404s are
    handled by the errorhandler in app_factory.py which returns JSON.
    """
    if path.startswith("api/") or path.startswith("auth/"):
        abort(404)
    # Arquivos da raiz do build (robots.txt, favicon.svg), copiados pelo Vite
    # de frontend/public. Sem isso o navegador recebia o index.html no lugar
    # deles. Só o nível de cima: send_from_directory recusa "..".
    dist = Path(current_app.static_folder) / "dist"
    if "/" not in path and path != "index.html" and (dist / path).is_file():
        return send_from_directory(str(dist), path)
    return _serve_spa()
