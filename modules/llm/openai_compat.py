"""Adaptador da porta ``LLMClient`` para APIs compatíveis com OpenAI.

Serve aos provedores gratuitos usados como reserva do Gemini:

- **Groq** (``https://api.groq.com/openai/v1``) — plano gratuito, sem cartão.
- **OpenRouter** (``https://openrouter.ai/api/v1``) — modelos com sufixo ``:free``.

Os dois expõem ``POST /chat/completions`` no formato da OpenAI, então um só
adaptador basta. Como no adaptador Gemini, este cliente **não re-tenta**:
classifica o erro (transitório × permanente) e devolve para
``modules.retry`` decidir.

A chave de API nunca aparece em mensagem de erro nem em log: só o nome do
provedor, o status HTTP e um trecho curto da mensagem devolvida pela API.
"""

from __future__ import annotations

import logging
from typing import Any

import requests

from modules.retry import TRANSIENT_HTTP_STATUSES, parse_retry_after

from .base import LLMPermanentError, LLMRequest, LLMResponse, LLMTransientError

logger = logging.getLogger(__name__)

_MAX_ERROR_DETAIL = 200


def _error_detail(response: requests.Response) -> str:
    """Extrai a mensagem de erro da API, curta e sem eco do corpo inteiro."""
    try:
        payload = response.json()
    except ValueError:
        return ""
    error = payload.get("error") if isinstance(payload, dict) else None
    message = error.get("message") if isinstance(error, dict) else error
    return str(message or "")[:_MAX_ERROR_DETAIL]


class OpenAICompatLLMClient:
    """Implementação de :class:`modules.llm.base.LLMClient` via ``/chat/completions``.

    Args:
        provider: nome curto exibido na interface (``groq``, ``openrouter``).
        base_url: raiz da API, sem barra final.
        api_key: chave do provedor (lida de variável de ambiente pelo chamador).
        model_id: identificador do modelo no provedor.
        max_input_chars: teto de caracteres do artigo no prompt. Planos
            gratuitos têm limite de tokens por minuto bem menor que o Gemini.
        min_output_tokens: piso de tokens de saída; modelos com raciocínio
            gastam parte do orçamento antes de responder.
        extra_body: campos extras do provedor (ex.: ``reasoning_effort``).
        extra_headers: cabeçalhos extras (ex.: ``X-Title`` do OpenRouter).
        session: ``requests.Session`` injetável nos testes.
    """

    def __init__(
        self,
        *,
        provider: str,
        base_url: str,
        api_key: str,
        model_id: str,
        max_input_chars: int | None = None,
        min_output_tokens: int = 0,
        extra_body: dict[str, Any] | None = None,
        extra_headers: dict[str, str] | None = None,
        session: requests.Session | None = None,
    ) -> None:
        if not api_key:
            raise ValueError(f"Chave de API ausente para o provedor {provider!r}.")
        if not model_id:
            raise ValueError(f"Modelo não definido para o provedor {provider!r}.")
        self.provider = provider
        self.model_name = model_id
        self.max_input_chars = max_input_chars
        self._url = base_url.rstrip("/") + "/chat/completions"
        self._api_key = api_key
        self._min_output_tokens = min_output_tokens
        self._extra_body = dict(extra_body or {})
        self._extra_headers = dict(extra_headers or {})
        self._session = session or requests.Session()

    def __repr__(self) -> str:  # nunca expõe a chave
        return f"OpenAICompatLLMClient(provider={self.provider!r}, model={self.model_name!r})"

    def _payload(self, request: LLMRequest) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "model": self.model_name,
            "messages": [
                {"role": "system", "content": request.system_instruction},
                {"role": "user", "content": request.user_content},
            ],
            "temperature": request.temperature,
            "max_tokens": max(request.max_output_tokens, self._min_output_tokens),
        }
        if request.json_schema is not None:
            # JSON mode é o denominador comum entre Groq e OpenRouter; o
            # esquema exato continua garantido por validate_summary_output.
            payload["response_format"] = {"type": "json_object"}
        payload.update(self._extra_body)
        return payload

    def generate(self, request: LLMRequest) -> LLMResponse:
        headers = {
            "Authorization": f"Bearer {self._api_key}",
            "Content-Type": "application/json",
            **self._extra_headers,
        }
        label = f"{self.provider}/{self.model_name}"
        try:
            response = self._session.post(
                self._url,
                json=self._payload(request),
                headers=headers,
                timeout=max(1.0, request.timeout_seconds),
            )
        except (requests.Timeout, requests.ConnectionError) as exc:
            raise LLMTransientError(f"{label}: falha de rede ({type(exc).__name__})") from exc
        except requests.RequestException as exc:
            raise LLMPermanentError(f"{label}: erro de requisição ({type(exc).__name__})") from exc

        status = response.status_code
        if status >= 400:
            detail = _error_detail(response)
            message = f"{label}: HTTP {status}" + (f" — {detail}" if detail else "")
            if status in TRANSIENT_HTTP_STATUSES:
                raise LLMTransientError(
                    message,
                    status=status,
                    retry_after=parse_retry_after(response.headers.get("Retry-After")),
                )
            raise LLMPermanentError(message, status=status)

        try:
            data = response.json()
            choice = data["choices"][0]
            text = choice["message"]["content"] or ""
        except (ValueError, KeyError, IndexError, TypeError) as exc:
            raise LLMTransientError(f"{label}: resposta fora do formato esperado") from exc

        usage_raw = data.get("usage") or {}
        usage = {
            "prompt_tokens": usage_raw.get("prompt_tokens"),
            "candidates_tokens": usage_raw.get("completion_tokens"),
            "total_tokens": usage_raw.get("total_tokens"),
        }
        # O provedor pode resolver um alias (ex.: "~z-ai/glm-latest:free")
        # para o modelo concreto; mostramos o que de fato respondeu.
        model = str(data.get("model") or self.model_name)
        return LLMResponse(text=text, model=model, usage=usage)
