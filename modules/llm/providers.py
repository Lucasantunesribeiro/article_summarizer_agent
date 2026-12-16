"""Monta a cadeia de provedores de LLM a partir das variáveis de ambiente.

Ordem padrão (todos gratuitos, sem cartão):

1. **Groq** — ``GROQ_API_KEY``; modelo ``GROQ_MODEL_ID``. É o principal: responde
   em menos de 1 s, contra vários segundos do Gemini.
2. **Gemini** — ``GEMINI_API_KEY``; modelo ``GEMINI_MODEL_ID``.
3. **OpenRouter** — ``OPENROUTER_API_KEY``; modelo ``OPENROUTER_MODEL_ID`` (``:free``).

Provedor sem chave é simplesmente pulado. ``LLM_PROVIDERS`` (lista separada
por vírgulas) muda a ordem ou desliga provedores. Se nenhum estiver
configurado, a cadeia fica vazia e o sumarizador usa o método extrativo,
registrando o motivo.
"""

from __future__ import annotations

import logging
import os
from collections.abc import Callable, Mapping

from config import config

from .base import LLMClient

logger = logging.getLogger(__name__)

DEFAULT_PROVIDER_ORDER = ("groq", "gemini", "openrouter")

# Plano gratuito do Groq (dez/2026): 10 RPM, 100 RPD e 8 mil tokens/min para
# openai/gpt-oss-20b. O teto de entrada mantém prompt + saída abaixo disso.
GROQ_DEFAULT_MODEL = "openai/gpt-oss-20b"
GROQ_MAX_INPUT_CHARS = 12_000
# OpenRouter: 20 RPM e 50 RPD para modelos ":free" em contas sem créditos.
OPENROUTER_DEFAULT_MODEL = "google/gemma-4-31b-it:free"
OPENROUTER_MAX_INPUT_CHARS = 30_000


def _env(env: Mapping[str, str], name: str, default: str = "") -> str:
    return (env.get(name) or default).strip()


def _build_gemini(env: Mapping[str, str]) -> LLMClient | None:
    api_key = _env(env, "GEMINI_API_KEY") or config.gemini.api_key
    if not api_key:
        return None
    from .gemini import GeminiLLMClient  # noqa: PLC0415 — SDK pesado, só se houver chave

    client = GeminiLLMClient(api_key=api_key, model_id=config.gemini.model_id)
    client.provider = "gemini"  # type: ignore[attr-defined]
    return client


def _build_groq(env: Mapping[str, str]) -> LLMClient | None:
    api_key = _env(env, "GROQ_API_KEY")
    if not api_key:
        return None
    from .openai_compat import OpenAICompatLLMClient  # noqa: PLC0415

    model_id = _env(env, "GROQ_MODEL_ID", GROQ_DEFAULT_MODEL)
    # gpt-oss raciocina antes de responder; "low" economiza o limite de tokens.
    extra_body = {"reasoning_effort": "low"} if model_id.startswith("openai/gpt-oss") else None
    return OpenAICompatLLMClient(
        provider="groq",
        base_url="https://api.groq.com/openai/v1",
        api_key=api_key,
        model_id=model_id,
        max_input_chars=int(_env(env, "GROQ_MAX_INPUT_CHARS", str(GROQ_MAX_INPUT_CHARS))),
        min_output_tokens=2048,
        extra_body=extra_body,
    )


def _build_openrouter(env: Mapping[str, str]) -> LLMClient | None:
    api_key = _env(env, "OPENROUTER_API_KEY")
    if not api_key:
        return None
    from .openai_compat import OpenAICompatLLMClient  # noqa: PLC0415

    return OpenAICompatLLMClient(
        provider="openrouter",
        base_url="https://openrouter.ai/api/v1",
        api_key=api_key,
        model_id=_env(env, "OPENROUTER_MODEL_ID", OPENROUTER_DEFAULT_MODEL),
        max_input_chars=int(
            _env(env, "OPENROUTER_MAX_INPUT_CHARS", str(OPENROUTER_MAX_INPUT_CHARS))
        ),
        min_output_tokens=2048,
        extra_headers={"X-Title": "Sumarizador.ai"},
    )


_BUILDERS: dict[str, Callable[[Mapping[str, str]], LLMClient | None]] = {
    "gemini": _build_gemini,
    "groq": _build_groq,
    "openrouter": _build_openrouter,
}


def provider_order(env: Mapping[str, str] | None = None) -> list[str]:
    env = os.environ if env is None else env
    raw = _env(env, "LLM_PROVIDERS")
    if not raw:
        return list(DEFAULT_PROVIDER_ORDER)
    names = [name.strip().lower() for name in raw.split(",") if name.strip()]
    unknown = [name for name in names if name not in _BUILDERS]
    if unknown:
        logger.warning("LLM_PROVIDERS com provedor desconhecido ignorado: %s", unknown)
    return [name for name in names if name in _BUILDERS]


def build_llm_chain(env: Mapping[str, str] | None = None) -> list[LLMClient]:
    """Instancia os provedores configurados, na ordem de preferência.

    Erro ao criar um provedor (ex.: SDK ausente) não derruba os demais.
    """
    env = os.environ if env is None else env
    chain: list[LLMClient] = []
    for name in provider_order(env):
        try:
            client = _BUILDERS[name](env)
        except Exception as exc:  # noqa: BLE001 — um provedor quebrado não derruba a cadeia
            logger.warning("Provedor de LLM %s indisponível: %s", name, type(exc).__name__)
            continue
        if client is not None:
            chain.append(client)
    logger.info(
        "Cadeia de LLM: %s",
        [f"{getattr(c, 'provider', '?')}/{c.model_name}" for c in chain] or "vazia (só extrativo)",
    )
    return chain


def configured_providers(env: Mapping[str, str] | None = None) -> list[str]:
    """Nomes dos provedores com chave definida, sem instanciar clientes (para /health)."""
    env = os.environ if env is None else env
    keys = {"gemini": "GEMINI_API_KEY", "groq": "GROQ_API_KEY", "openrouter": "OPENROUTER_API_KEY"}
    return [name for name in provider_order(env) if _env(env, keys[name])]
