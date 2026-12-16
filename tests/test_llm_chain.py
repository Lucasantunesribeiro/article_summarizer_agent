"""Cadeia de provedores de LLM gratuitos — sempre com fakes, nunca rede real.

Cobre:
- ordem Groq -> Gemini -> OpenRouter -> extrativo e o motivo registrado;
- montagem da cadeia a partir das variáveis de ambiente;
- adaptador compatível com OpenAI (Groq/OpenRouter) com sessão HTTP falsa;
- metadados de modelo/provedor nas estatísticas do pipeline.
"""

from __future__ import annotations

import json

import pytest
import requests

from config import config
from modules.llm import FakeLLMClient, LLMOutputError, LLMPermanentError, LLMTransientError
from modules.llm.base import LLMRequest
from modules.llm.fake import DEFAULT_FAKE_SUMMARY
from modules.llm.openai_compat import OpenAICompatLLMClient
from modules.llm.providers import (
    GROQ_DEFAULT_MODEL,
    OPENROUTER_DEFAULT_MODEL,
    build_llm_chain,
    configured_providers,
    provider_order,
)
from modules.retry import RetryBudgetExceeded
from modules.summarizer import (
    EXTRACTIVE_MODEL_NAME,
    Summarizer,
    describe_llm_failure,
)

# Guardado antes do fixture autouse que bloqueia os adaptadores reais.
_REAL_COMPAT_GENERATE = OpenAICompatLLMClient.generate

SENTENCES = [
    "Machine learning lets systems learn patterns from data without explicit rules.",
    "Supervised learning uses labelled examples to predict outcomes for new inputs.",
    "Unsupervised learning finds structure such as clusters in unlabelled data.",
    "Reinforcement learning trains agents through rewards and penalties.",
]
PROCESSED = {"sentences": SENTENCES, "clean_text": " ".join(SENTENCES), "language": "en"}
SECRET = "chave-de-teste-nao-real-123"


class FakeClock:
    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.now += seconds


def make_summarizer(*clients) -> Summarizer:
    clock = FakeClock()
    return Summarizer(llm_clients=list(clients), sleep=clock.sleep, clock=clock)


def rate_limited(n: int) -> list[BaseException]:
    return [LLMTransientError("429", status=429, retry_after=1) for _ in range(n)]


# ---------------------------------------------------------------------------
# Ordem da cadeia e fallback
# ---------------------------------------------------------------------------


class TestProviderChain:
    def test_first_provider_answers_without_fallback_reason(self):
        gemini = FakeLLMClient(provider="gemini", model_name="gemini-3.5-flash-lite")
        groq = FakeLLMClient(provider="groq")
        result = make_summarizer(gemini, groq).summarize(PROCESSED, method="generative")

        assert result["method_used"] == "generative"
        assert result["provider"] == "gemini"
        assert result["model_name"] == "gemini-3.5-flash-lite"
        assert result["fallback_reason"] is None
        assert result["requested_method"] == "generative"
        assert groq.call_count == 0

    def test_rate_limited_gemini_falls_to_groq(self, monkeypatch):
        monkeypatch.setattr(config.gemini, "max_attempts", 2)
        gemini = FakeLLMClient(provider="gemini", failures=rate_limited(5))
        groq = FakeLLMClient(provider="groq", model_name=GROQ_DEFAULT_MODEL)
        result = make_summarizer(gemini, groq).summarize(PROCESSED, method="generative")

        assert result["method_used"] == "generative"
        assert result["provider"] == "groq"
        assert result["model_name"] == GROQ_DEFAULT_MODEL
        assert result["summary"] == DEFAULT_FAKE_SUMMARY
        assert gemini.call_count == 2  # respeitou max_attempts antes de passar adiante
        assert result["fallback_reason"] == (
            "gemini: limite de uso gratuito atingido; respondido por groq"
        )

    def test_invalid_output_moves_to_next_provider(self):
        bad = FakeLLMClient(provider="gemini", responses=["isto não é JSON"])
        good = FakeLLMClient(provider="openrouter")
        result = make_summarizer(bad, good).summarize(PROCESSED, method="generative")
        assert result["provider"] == "openrouter"
        assert "resposta rejeitada pela validação" in result["fallback_reason"]

    def test_all_providers_fail_uses_extractive_with_reason(self, monkeypatch):
        monkeypatch.setattr(config.summarization, "use_fallback", True)
        gemini = FakeLLMClient(provider="gemini", failures=[LLMPermanentError("x", status=401)])
        groq = FakeLLMClient(provider="groq", failures=[LLMPermanentError("x", status=404)])
        result = make_summarizer(gemini, groq).summarize(PROCESSED, method="generative")

        assert result["method_used"] == "extractive"
        assert result["requested_method"] == "generative"
        assert result["provider"] == "local"
        assert result["model_name"] == EXTRACTIVE_MODEL_NAME
        assert result["summary"]
        assert result["fallback_reason"] == (
            "gemini: chave inválida ou sem permissão, groq: modelo não encontrado; "
            "resumo extrativo usado"
        )

    def test_empty_chain_explains_missing_configuration(self, monkeypatch):
        monkeypatch.setattr(config.summarization, "use_fallback", True)
        result = make_summarizer().summarize(PROCESSED, method="generative")
        assert result["method_used"] == "extractive"
        assert result["fallback_reason"] == (
            "nenhum provedor de IA configurado; resumo extrativo usado"
        )

    def test_without_fallback_the_last_error_propagates(self, monkeypatch):
        monkeypatch.setattr(config.summarization, "use_fallback", False)
        gemini = FakeLLMClient(provider="gemini", failures=[LLMPermanentError("x", status=400)])
        with pytest.raises(LLMPermanentError):
            make_summarizer(gemini).summarize(PROCESSED, method="generative")

    def test_without_fallback_and_without_providers_raises(self, monkeypatch):
        monkeypatch.setattr(config.summarization, "use_fallback", False)
        with pytest.raises(RuntimeError, match="Nenhum provedor"):
            make_summarizer().summarize(PROCESSED, method="generative")

    def test_shared_deadline_skips_remaining_providers(self, monkeypatch):
        """O orçamento de tempo vale para a cadeia inteira, não por provedor."""
        monkeypatch.setattr(config.summarization, "use_fallback", True)
        monkeypatch.setattr(config.gemini, "total_timeout", 10)
        monkeypatch.setattr(config.gemini, "max_attempts", 50)
        slow = FakeLLMClient(provider="gemini", failures=rate_limited(50))
        groq = FakeLLMClient(provider="groq")
        result = make_summarizer(slow, groq).summarize(PROCESSED, method="generative")

        assert groq.call_count == 0
        assert result["method_used"] == "extractive"
        assert "tempo esgotado" in result["fallback_reason"]

    def test_extractive_request_never_touches_chain(self):
        gemini = FakeLLMClient(provider="gemini")
        result = make_summarizer(gemini).summarize(PROCESSED, method="extractive")
        assert gemini.call_count == 0
        assert result["provider"] == "local"
        assert result["fallback_reason"] is None

    def test_client_input_cap_truncates_prompt(self):
        small = FakeLLMClient(provider="groq", max_input_chars=120)
        big = FakeLLMClient(provider="gemini")
        make_summarizer(small).summarize(PROCESSED, method="generative")
        make_summarizer(big).summarize(PROCESSED, method="generative")
        assert len(small.calls[0].user_content) < len(big.calls[0].user_content)

    def test_chain_is_built_from_environment_lazily(self, monkeypatch):
        built = []

        def fake_build():
            built.append(True)
            return [FakeLLMClient(provider="groq")]

        monkeypatch.setattr("modules.llm.providers.build_llm_chain", fake_build)
        summarizer = Summarizer()
        assert built == []  # nada é montado só por instanciar
        result = summarizer.summarize(PROCESSED, method="generative")
        assert result["provider"] == "groq"
        summarizer.summarize(PROCESSED, method="generative")
        assert len(built) == 1  # montada uma vez e reaproveitada


@pytest.mark.parametrize(
    ("exc", "expected"),
    [
        (LLMTransientError("x", status=429), "limite de uso gratuito atingido"),
        (LLMTransientError("x", status=503), "instabilidade temporária"),
        (LLMTransientError("x"), "instabilidade temporária"),
        (LLMPermanentError("x", status=401), "chave inválida ou sem permissão"),
        (LLMPermanentError("x", status=403), "chave inválida ou sem permissão"),
        (LLMPermanentError("x", status=404), "modelo não encontrado"),
        (LLMPermanentError("x", status=400), "erro do provedor"),
        (LLMOutputError("x"), "resposta rejeitada pela validação"),
        (RetryBudgetExceeded("x"), "tempo esgotado"),
        (ValueError("x"), "erro inesperado"),
    ],
)
def test_describe_llm_failure(exc, expected):
    assert describe_llm_failure(exc) == expected


# ---------------------------------------------------------------------------
# Montagem a partir do ambiente
# ---------------------------------------------------------------------------


class TestBuildChain:
    def test_no_keys_means_empty_chain(self):
        assert build_llm_chain({}) == []
        assert configured_providers({}) == []

    def test_groq_and_openrouter_defaults(self):
        chain = build_llm_chain({"GROQ_API_KEY": SECRET, "OPENROUTER_API_KEY": SECRET})
        assert [(c.provider, c.model_name) for c in chain] == [
            ("groq", GROQ_DEFAULT_MODEL),
            ("openrouter", OPENROUTER_DEFAULT_MODEL),
        ]
        assert chain[0].max_input_chars == 12_000

    def test_groq_comes_first_then_gemini(self):
        chain = build_llm_chain({"GEMINI_API_KEY": SECRET, "GROQ_API_KEY": SECRET})
        assert [c.provider for c in chain] == ["groq", "gemini"]
        assert chain[1].model_name == config.gemini.model_id

    def test_full_default_order(self):
        env = {"GEMINI_API_KEY": SECRET, "GROQ_API_KEY": SECRET, "OPENROUTER_API_KEY": SECRET}
        assert [c.provider for c in build_llm_chain(env)] == ["groq", "gemini", "openrouter"]
        assert configured_providers(env) == ["groq", "gemini", "openrouter"]

    def test_order_override_and_unknown_names(self):
        env = {
            "LLM_PROVIDERS": "openrouter, groq, inexistente",
            "GROQ_API_KEY": SECRET,
            "OPENROUTER_API_KEY": SECRET,
        }
        assert provider_order(env) == ["openrouter", "groq"]
        assert [c.provider for c in build_llm_chain(env)] == ["openrouter", "groq"]
        assert configured_providers(env) == ["openrouter", "groq"]

    def test_model_override(self):
        chain = build_llm_chain({"GROQ_API_KEY": SECRET, "GROQ_MODEL_ID": "qwen/qwen3.8-27b"})
        assert chain[0].model_name == "qwen/qwen3.8-27b"
        assert "reasoning_effort" not in chain[0]._payload(_request())

    def test_default_gemini_model_is_stable(self):
        assert "preview" not in config.gemini.model_id


# ---------------------------------------------------------------------------
# Adaptador compatível com OpenAI
# ---------------------------------------------------------------------------


class FakeResponse:
    def __init__(self, status: int, body=None, headers=None):
        self.status_code = status
        self._body = body
        self.headers = headers or {}

    def json(self):
        if isinstance(self._body, Exception):
            raise self._body
        return self._body


class FakeSession:
    def __init__(self, outcome):
        self.outcome = outcome
        self.posts: list[dict] = []

    def post(self, url, json=None, headers=None, timeout=None):  # noqa: A002
        self.posts.append({"url": url, "json": json, "headers": headers, "timeout": timeout})
        if isinstance(self.outcome, Exception):
            raise self.outcome
        return self.outcome


def _request() -> LLMRequest:
    return LLMRequest(
        system_instruction="Responda em JSON.",
        user_content="artigo",
        max_output_tokens=1024,
        temperature=0.2,
        timeout_seconds=12,
        json_schema={"type": "object"},
    )


def _client(outcome, **kwargs) -> tuple[OpenAICompatLLMClient, FakeSession]:
    session = FakeSession(outcome)
    client = OpenAICompatLLMClient(
        provider="groq",
        base_url="https://api.groq.com/openai/v1/",
        api_key=SECRET,
        model_id="openai/gpt-oss-20b",
        session=session,
        **kwargs,
    )
    return client, session


def _ok_body(text: str, model: str = "openai/gpt-oss-20b") -> dict:
    return {
        "model": model,
        "choices": [{"message": {"content": text}}],
        "usage": {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15},
    }


class TestOpenAICompatAdapter:
    def test_success_and_payload(self):
        body = _ok_body(json.dumps({"summary": "ok"}))
        client, session = _client(
            FakeResponse(200, body), min_output_tokens=2048, extra_body={"reasoning_effort": "low"}
        )
        response = _REAL_COMPAT_GENERATE(client, _request())

        assert response.text == '{"summary": "ok"}'
        assert response.model == "openai/gpt-oss-20b"
        assert response.usage["total_tokens"] == 15
        sent = session.posts[0]
        assert sent["url"] == "https://api.groq.com/openai/v1/chat/completions"
        assert sent["timeout"] == 12
        assert sent["headers"]["Authorization"] == f"Bearer {SECRET}"
        payload = sent["json"]
        assert payload["response_format"] == {"type": "json_object"}
        assert payload["max_tokens"] == 2048  # piso para modelos que raciocinam
        assert payload["reasoning_effort"] == "low"
        assert [m["role"] for m in payload["messages"]] == ["system", "user"]

    def test_resolved_alias_is_reported(self):
        client, _ = _client(FakeResponse(200, _ok_body("{}", model="z-ai/glm-5.3:free")))
        assert _REAL_COMPAT_GENERATE(client, _request()).model == "z-ai/glm-5.3:free"

    def test_rate_limit_is_transient_with_retry_after(self):
        client, _ = _client(
            FakeResponse(429, {"error": {"message": "slow down"}}, {"Retry-After": "7"})
        )
        with pytest.raises(LLMTransientError) as info:
            _REAL_COMPAT_GENERATE(client, _request())
        assert info.value.status == 429
        assert info.value.retry_after == 7

    @pytest.mark.parametrize("status", [500, 502, 503])
    def test_server_errors_are_transient(self, status):
        client, _ = _client(FakeResponse(status, ValueError("sem json")))
        with pytest.raises(LLMTransientError):
            _REAL_COMPAT_GENERATE(client, _request())

    @pytest.mark.parametrize("status", [400, 401, 403, 404])
    def test_client_errors_are_permanent_and_never_leak_key(self, status):
        client, _ = _client(FakeResponse(status, {"error": {"message": "bad"}}))
        with pytest.raises(LLMPermanentError) as info:
            _REAL_COMPAT_GENERATE(client, _request())
        assert info.value.status == status
        assert SECRET not in str(info.value)
        assert SECRET not in repr(client)

    @pytest.mark.parametrize("exc", [requests.Timeout("t"), requests.ConnectionError("c")])
    def test_network_errors_are_transient(self, exc):
        client, _ = _client(exc)
        with pytest.raises(LLMTransientError):
            _REAL_COMPAT_GENERATE(client, _request())

    def test_malformed_body_is_transient(self):
        client, _ = _client(FakeResponse(200, {"choices": []}))
        with pytest.raises(LLMTransientError):
            _REAL_COMPAT_GENERATE(client, _request())

    def test_requires_key_and_model(self):
        with pytest.raises(ValueError):
            OpenAICompatLLMClient(provider="groq", base_url="x", api_key="", model_id="m")
        with pytest.raises(ValueError):
            OpenAICompatLLMClient(provider="groq", base_url="x", api_key="k", model_id="")


# ---------------------------------------------------------------------------
# Pipeline: metadados e cache
# ---------------------------------------------------------------------------


@pytest.fixture
def scraper_stub(monkeypatch):
    from modules.web_scraper import WebScraper

    content = " ".join(SENTENCES * 4)

    def fake_scrape(self, url):
        return {"content": content, "title": "Artigo", "url": url, "status_code": 200}

    monkeypatch.setattr(WebScraper, "scrape_article", fake_scrape)


class TestPipelineMetadata:
    def _runner(self, tmp_path, monkeypatch, summarizer, cache=False):
        from infrastructure.pipeline import ArticlePipelineRunner
        from modules.cache import FilesystemCacheBackend

        monkeypatch.setattr(config.output, "output_dir", str(tmp_path))
        monkeypatch.setattr(config.output, "cache_enabled", cache)
        kwargs = {"summarizer": summarizer}
        if cache:
            kwargs["cache_backend"] = FilesystemCacheBackend(
                cache_dir=str(tmp_path / "cache"), ttl=60
            )
        return ArticlePipelineRunner(**kwargs)

    def test_statistics_carry_model_and_provider(self, scraper_stub, tmp_path, monkeypatch):
        fake = FakeLLMClient(provider="gemini", model_name="gemini-3.5-flash-lite")
        runner = self._runner(tmp_path, monkeypatch, make_summarizer(fake))
        result = runner.run("https://example.com/a", method="generative", length="short")

        assert result["success"] is True, result
        stats = result["statistics"]
        assert stats["provider"] == "gemini"
        assert stats["model_used"] == "gemini-3.5-flash-lite"
        assert stats["method_used"] == "generative"
        assert stats["requested_method"] == "generative"
        assert stats["fallback_reason"] is None
        assert "words_original" in stats  # estatísticas antigas continuam lá

    def test_extractive_fallback_is_not_cached(self, scraper_stub, tmp_path, monkeypatch):
        monkeypatch.setattr(config.summarization, "use_fallback", True)
        # Falha só na primeira chamada; na segunda o "provedor voltou".
        failing = FakeLLMClient(provider="gemini", failures=[LLMPermanentError("x", status=401)])
        runner = self._runner(tmp_path, monkeypatch, make_summarizer(failing), cache=True)
        url = "https://example.com/b"

        first = runner.run(url, method="generative", length="short")
        second = runner.run(url, method="generative", length="short")

        assert first["method_used"] == "extractive"
        assert first["statistics"]["model_used"] == EXTRACTIVE_MODEL_NAME
        assert "resumo extrativo usado" in first["statistics"]["fallback_reason"]
        assert second["method_used"] == "generative"  # provedor voltou, cache não segurou
        assert failing.call_count == 2
