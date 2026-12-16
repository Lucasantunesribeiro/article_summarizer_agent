"""SPA: arquivos da raiz do build saem como arquivo, o resto vira index.html."""

from __future__ import annotations

import pytest


@pytest.fixture
def dist(app_instance, tmp_path):
    pasta = tmp_path / "dist"
    (pasta / "sub").mkdir(parents=True)
    (pasta / "index.html").write_text(
        '<!doctype html><title>spa</title><div id="root"><!--shell--><h1>Resuma</h1><!--/shell--></div>',
        encoding="utf-8",
    )
    (pasta / "robots.txt").write_text("User-agent: *\nAllow: /\n", encoding="utf-8")
    (pasta / "favicon.svg").write_text(
        "<svg xmlns='http://www.w3.org/2000/svg'/>", encoding="utf-8"
    )
    (pasta / "sub" / "interno.txt").write_text("não", encoding="utf-8")
    (tmp_path / "fora.txt").write_text("fora do build", encoding="utf-8")
    app_instance.static_folder = str(tmp_path)
    return pasta


def test_robots_txt_sai_como_texto(client, dist):
    resposta = client.get("/robots.txt")
    assert resposta.status_code == 200
    assert resposta.mimetype == "text/plain"
    assert b"User-agent" in resposta.data


def test_favicon_sai_como_svg(client, dist):
    resposta = client.get("/favicon.svg")
    assert resposta.mimetype == "image/svg+xml"


def test_rota_do_react_recebe_o_index(client, dist):
    resposta = client.get("/historico")
    assert b"<title>spa</title>" in resposta.data


@pytest.mark.parametrize("caminho", ["/sub/interno.txt", "/../fora.txt", "/%2E%2E/fora.txt"])
def test_nao_serve_subpasta_nem_fora_do_build(client, dist, caminho):
    resposta = client.get(caminho)
    assert b"fora do build" not in resposta.data
    assert "não".encode() not in resposta.data


def test_pagina_inicial_leva_a_primeira_tela_estatica(client, dist):
    resposta = client.get("/")
    assert b"<h1>Resuma</h1>" in resposta.data


@pytest.mark.parametrize("caminho", ["/login", "/historico", "/privacidade"])
def test_outras_rotas_recebem_o_index_sem_a_primeira_tela(client, dist, caminho):
    resposta = client.get(caminho)
    assert resposta.status_code == 200
    assert resposta.mimetype == "text/html"
    assert resposta.headers["Cache-Control"] == "no-cache"
    assert b'<div id="root"></div>' in resposta.data
    assert b"Resuma" not in resposta.data


@pytest.fixture
def assets(dist):
    pasta = dist / "assets"
    pasta.mkdir()
    (pasta / "index-abc123.js").write_text("console.log(1)", encoding="utf-8")
    return pasta


def test_asset_com_hash_tem_cache_imutavel(client, assets):
    resposta = client.get("/assets/index-abc123.js")
    assert resposta.status_code == 200
    assert "javascript" in resposta.mimetype
    assert resposta.headers["Cache-Control"] == "public, max-age=31536000, immutable"


def test_asset_inexistente_da_404_sem_cache(client, assets):
    resposta = client.get("/assets/index-antigo.js")
    assert resposta.status_code == 404
    assert b"<title>spa</title>" not in resposta.data
    assert "immutable" not in resposta.headers.get("Cache-Control", "")


@pytest.mark.parametrize("caminho", ["/", "/login"])
def test_index_continua_sem_cache(client, assets, caminho):
    resposta = client.get(caminho)
    assert resposta.headers["Cache-Control"] == "no-cache"
