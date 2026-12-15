"""Id do pedido no log de acesso e rate limit com Redis instável."""

from __future__ import annotations

import runpy
from pathlib import Path
from types import SimpleNamespace

import pytest

from modules import rate_limiter
from modules.rate_limiter import RedisRateLimiter

ROOT = Path(__file__).resolve().parent.parent


class _BrokenPipeline:
    def incr(self, key):
        return self

    def expire(self, key, seconds):
        return self

    def execute(self):
        raise ConnectionError("redis fora do ar")


class _FlakyRedis:
    """Cai e volta conforme o atributo `up`."""

    def __init__(self):
        self.up = True
        self.counts: dict[str, int] = {}

    def pipeline(self):
        if not self.up:
            return _BrokenPipeline()
        redis = self

        class _Pipe:
            def __init__(self):
                self.key = None

            def incr(self, key):
                self.key = key
                return self

            def expire(self, key, seconds):
                return self

            def execute(self):
                redis.counts[self.key] = redis.counts.get(self.key, 0) + 1
                return [redis.counts[self.key], True]

        return _Pipe()


@pytest.fixture
def flaky(monkeypatch):
    fake = _FlakyRedis()
    import redis as redis_lib

    monkeypatch.setattr(redis_lib, "from_url", lambda *a, **kw: fake)
    return fake


class TestRedisRateLimiterFallback:
    def test_redis_fora_do_ar_conta_na_memoria_em_vez_de_liberar(self, flaky):
        limiter = RedisRateLimiter("redis://x", max_requests=2, window_seconds=60)
        flaky.up = False

        resultados = [limiter.is_allowed("1.2.3.4") for _ in range(3)]

        assert resultados == [True, True, False]

    def test_volta_a_usar_o_redis_quando_ele_responde(self, flaky):
        limiter = RedisRateLimiter("redis://x", max_requests=1, window_seconds=60)
        flaky.up = False
        limiter.is_allowed("1.2.3.4")
        flaky.up = True

        assert limiter.is_allowed("5.6.7.8") is True
        assert sum(flaky.counts.values()) == 1

    def test_log_da_falha_nao_traz_a_mensagem_do_redis(self, flaky, caplog):
        limiter = RedisRateLimiter("redis://x", max_requests=5, window_seconds=60)
        flaky.up = False

        with caplog.at_level("WARNING", logger=rate_limiter.__name__):
            limiter.is_allowed("1.2.3.4")
            limiter.is_allowed("1.2.3.4")

        avisos = [r.getMessage() for r in caplog.records if r.levelname == "WARNING"]
        assert len(avisos) == 1
        assert "ConnectionError" in avisos[0]
        assert "fora do ar" not in avisos[0]


class TestRequestId:
    def test_id_valido_do_cliente_volta_na_resposta(self, client):
        response = client.get("/health/live", headers={"X-Request-ID": "abc-123.x_y"})
        assert response.headers["X-Request-ID"] == "abc-123.x_y"

    @pytest.mark.parametrize(
        "enviado",
        ["id;x=1", "%0Afalso", "a" * 65, "com espaço", "<script>"],
    )
    def test_id_fora_do_formato_e_trocado_por_um_novo(self, client, enviado):
        response = client.get("/health/live", headers={"X-Request-ID": enviado})
        devolvido = response.headers["X-Request-ID"]
        assert devolvido != enviado
        assert len(devolvido) == 36

    def test_sem_id_o_servidor_gera_um(self, client):
        assert len(client.get("/health/live").headers["X-Request-ID"]) == 36


class TestGunicornAccessLog:
    def test_formato_tem_id_do_pedido_e_nao_tem_ip_nem_navegador(self):
        glogging = pytest.importorskip("gunicorn.glogging", exc_type=ImportError)
        conf = runpy.run_path(str(ROOT / "gunicorn.conf.py"))

        response = SimpleNamespace(
            status="200 OK",
            headers=[("Content-Type", "text/html"), ("X-Request-ID", "id-do-pedido")],
            sent=512,
        )
        request = SimpleNamespace(headers=[("User-Agent", "NavegadorX"), ("Referer", "http://r")])
        environ = {
            "REQUEST_METHOD": "GET",
            "RAW_URI": "/api/x?segredo=1",
            "PATH_INFO": "/api/x",
            "QUERY_STRING": "segredo=1",
            "SERVER_PROTOCOL": "HTTP/1.1",
            "REMOTE_ADDR": "203.0.113.9",
            "HTTP_USER_AGENT": "NavegadorX",
            "HTTP_REFERER": "http://r",
        }
        from datetime import timedelta

        cfg = SimpleNamespace(access_log_format=conf["access_log_format"])
        logger = glogging.Logger.__new__(glogging.Logger)
        logger.cfg = cfg
        atoms = logger.atoms(response, request, environ, timedelta(milliseconds=42))
        linha = conf["access_log_format"] % atoms

        assert "req=id-do-pedido" in linha
        assert '"GET /api/x"' in linha
        for proibido in ("203.0.113.9", "NavegadorX", "http://r", "segredo"):
            assert proibido not in linha

    def test_render_e_docker_usam_o_mesmo_arquivo(self):
        assert "--config gunicorn.conf.py" in (ROOT / "render-start.sh").read_text()
        assert '"--config", "gunicorn.conf.py"' in (ROOT / "Dockerfile").read_text()


class TestMigrationsKeepAppLogging:
    def test_upgrade_schema_nao_desliga_loggers_nem_troca_o_handler(self, monkeypatch):
        import logging

        import database

        monkeypatch.delenv("SKIP_DB_MIGRATIONS_ON_STARTUP", raising=False)
        nomes = ["modules.rate_limiter", "infrastructure.pipeline", "infrastructure.container"]
        for nome in nomes:
            logging.getLogger(nome)
        handlers_antes = list(logging.getLogger().handlers)

        database.upgrade_schema.__wrapped__()

        assert [n for n in nomes if logging.getLogger(n).disabled] == []
        assert logging.getLogger().handlers == handlers_antes
