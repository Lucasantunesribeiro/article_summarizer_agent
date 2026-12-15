"""
Summarizer — Dispatcher for Extractive and Generative Summarisation
====================================================================

Dois caminhos:
  - ExtractiveSummarizer: TF-IDF + posição + similaridade de cosseno.
    Roda localmente, sem chave de API.
  - Generativo: cadeia de provedores gratuitos atrás da porta ``LLMClient``
    (Gemini → Groq → OpenRouter, ver ``modules.llm.providers``). Cada
    provedor é tentado em ordem; se todos falharem (ou nenhum estiver
    configurado) o resumo extrativo é usado e o motivo fica registrado em
    ``fallback_reason`` para a interface mostrar.
"""

from __future__ import annotations

import logging
import re
import time
from collections.abc import Callable, Sequence

import numpy as np
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics.pairwise import cosine_similarity

from config import config

logger = logging.getLogger(__name__)

EXTRACTIVE_MODEL_NAME = "extractive-tfidf"
EXTRACTIVE_PROVIDER = "local"


def describe_llm_failure(exc: BaseException) -> str:
    """Motivo curto, em português e sem dados sensíveis, para a interface."""
    from modules.llm.base import (  # noqa: PLC0415
        LLMOutputError,
        LLMPermanentError,
        LLMTransientError,
    )
    from modules.retry import RetryBudgetExceeded  # noqa: PLC0415

    if isinstance(exc, RetryBudgetExceeded):
        return "tempo esgotado"
    if isinstance(exc, LLMTransientError):
        if exc.status == 429:
            return "limite de uso gratuito atingido"
        return "instabilidade temporária"
    if isinstance(exc, LLMPermanentError):
        if exc.status in (401, 403):
            return "chave inválida ou sem permissão"
        if exc.status == 404:
            return "modelo não encontrado"
        return "erro do provedor"
    if isinstance(exc, LLMOutputError):
        return "resposta rejeitada pela validação"
    return "erro inesperado"


# ---------------------------------------------------------------------------
# Top-level dispatcher
# ---------------------------------------------------------------------------


class Summarizer:
    """Despacha para a cadeia de LLMs ou para o extrativo."""

    def __init__(
        self,
        llm_client: object | None = None,
        *,
        llm_clients: Sequence[object] | None = None,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        """
        Args:
            llm_client: um único cliente da porta ``LLMClient`` (ex.:
                ``FakeLLMClient`` em testes). Atalho para ``llm_clients=[...]``.
            llm_clients: cadeia explícita de clientes, em ordem de preferência.
                Sem nenhum dos dois, a cadeia é montada sob demanda a partir
                das variáveis de ambiente (``build_llm_chain``).
            sleep, clock: injetáveis para testes de retry sem espera real.
        """
        self._extractive = ExtractiveSummarizer()
        if llm_clients is not None:
            self._chain: list[object] | None = list(llm_clients)
        elif llm_client is not None:
            self._chain = [llm_client]
        else:
            self._chain = None  # montada na primeira chamada generativa
        self._sleep = sleep
        self._clock = clock

    def llm_chain(self) -> list[object]:
        if self._chain is None:
            try:
                from modules.llm.providers import build_llm_chain  # noqa: PLC0415

                self._chain = build_llm_chain()
            except Exception as exc:  # noqa: BLE001
                logger.warning("Falha ao montar a cadeia de LLM: %s", exc)
                self._chain = []
        return self._chain

    def summarize(
        self,
        processed_data: dict,
        method: str | None = None,
        length: str | None = None,
    ) -> dict:
        """Generate a summary from processed text data.

        Args:
            processed_data: Dict produced by TextProcessor.process_text().
            method: Per-call override ("extractive" / "generative").
            length: Per-call override ("short" / "medium" / "long").

        Returns:
            Dict with at least: summary, method_used, requested_method,
            provider, model_name and fallback_reason (None when the requested
            method was honoured by the first provider).
        """
        sentences: list[str] = processed_data.get("sentences", [])
        if not sentences:
            raise ValueError("No sentences in processed_data.")

        # Resolve per-call overrides; never mutate the global singleton.
        effective_method = method or config.summarization.method
        effective_length = length or config.summarization.summary_length

        if effective_method == "generative":
            result = self._summarize_generative(processed_data, sentences, effective_length)
        else:
            result = self._summarize_extractive(processed_data, sentences, effective_length)
            result["fallback_reason"] = None

        result["requested_method"] = effective_method
        result.setdefault("method_used", effective_method)
        result["original_sentence_count"] = len(sentences)
        result["summary_length_setting"] = effective_length
        result["language"] = processed_data.get("language", "unknown")
        return result

    def _summarize_extractive(
        self, processed_data: dict, sentences: list[str], length: str
    ) -> dict:
        result = self._extractive.summarize(sentences, processed_data, length=length)
        result["provider"] = EXTRACTIVE_PROVIDER
        result["model_name"] = EXTRACTIVE_MODEL_NAME
        return result

    def _summarize_generative(
        self, processed_data: dict, sentences: list[str], length: str
    ) -> dict:
        from modules.gemini_summarizer import LLMSummarizer  # noqa: PLC0415
        from modules.retry import RetryPolicy  # noqa: PLC0415

        chain = self.llm_chain()
        failures: list[tuple[str, str]] = []
        last_exc: BaseException | None = None
        deadline = self._clock() + config.gemini.total_timeout

        for client in chain:
            provider = str(getattr(client, "provider", "llm"))
            remaining = deadline - self._clock()
            if remaining <= 1:
                failures.append((provider, "tempo esgotado"))
                break
            policy = RetryPolicy(
                max_attempts=max(1, config.gemini.max_attempts),
                base_delay=config.gemini.retry_base_delay,
                max_delay=config.gemini.retry_max_delay,
                total_timeout=remaining,
            )
            try:
                result = LLMSummarizer(
                    client,  # type: ignore[arg-type]
                    retry_policy=policy,
                    sleep=self._sleep,
                    clock=self._clock,
                ).summarize(processed_data, length=length)
            except Exception as exc:  # noqa: BLE001 — qualquer falha passa ao próximo
                reason = describe_llm_failure(exc)
                logger.warning("Provedor %s falhou (%s): %s", provider, reason, exc)
                failures.append((provider, reason))
                last_exc = exc
                continue

            result["provider"] = provider
            result["fallback_reason"] = (
                _format_failures(failures) + f"; respondido por {provider}" if failures else None
            )
            return result

        if not config.summarization.use_fallback:
            if last_exc is not None:
                raise last_exc
            raise RuntimeError("Nenhum provedor de IA configurado para o modo generativo.")

        reason = _format_failures(failures) if chain else "nenhum provedor de IA configurado"
        logger.info("Modo generativo indisponível (%s) — usando extrativo.", reason)
        result = self._summarize_extractive(processed_data, sentences, length)
        result["fallback_reason"] = f"{reason}; resumo extrativo usado"
        return result


def _format_failures(failures: list[tuple[str, str]]) -> str:
    return ", ".join(f"{provider}: {reason}" for provider, reason in failures)


# ---------------------------------------------------------------------------
# Extractive summariser
# ---------------------------------------------------------------------------


class ExtractiveSummarizer:
    """TF-IDF + position + cosine-similarity sentence ranking."""

    def summarize(
        self,
        sentences: list[str],
        processed_data: dict,
        length: str | None = None,
    ) -> dict:
        if len(sentences) < 2:
            return {
                "summary": sentences[0] if sentences else "",
                "selected_sentences": sentences,
                "sentence_scores": [1.0] if sentences else [],
                "method_used": "extractive",
            }

        language = processed_data.get("language", "en")
        stop_words = self._get_stop_words(language)

        tfidf_scores = self._tfidf_scores(sentences, stop_words)
        position_scores = self._position_scores(sentences)
        length_scores = self._length_scores(sentences)
        similarity_scores = self._similarity_scores(sentences, stop_words)

        combined = self._combine_scores(
            tfidf_scores, position_scores, length_scores, similarity_scores
        )

        selected_idx = self._select_diverse(sentences, combined, length=length)
        selected = [sentences[i] for i in selected_idx]
        summary = self._join_sentences(selected)

        return {
            "summary": summary,
            "selected_sentences": selected,
            "sentence_scores": [combined[i] for i in selected_idx],
            "all_scores": combined,
            "selection_indices": selected_idx,
            "method_used": "extractive",
        }

    # --- Scoring ---

    def _get_stop_words(self, language: str) -> str | list[str]:
        """Return stop words appropriate for *language*.

        sklearn's TfidfVectorizer only understands "english" as a string;
        for other languages we pass a list from NLTK.
        """
        if language == "en":
            return "english"
        nltk_map = {
            "pt": "portuguese",
            "es": "spanish",
            "fr": "french",
            "de": "german",
            "it": "italian",
            "ru": "russian",
        }
        if language in nltk_map:
            try:
                from nltk.corpus import stopwords as _sw  # noqa: PLC0415

                return list(_sw.words(nltk_map[language]))
            except Exception as exc:
                logger.debug("Could not load %s stopwords: %s", language, exc)
        return "english"

    def _tfidf_scores(
        self, sentences: list[str], stop_words: str | list[str] = "english"
    ) -> list[float]:
        try:
            vec = TfidfVectorizer(
                stop_words=stop_words,
                lowercase=True,
                max_features=1000,
                ngram_range=(1, 2),
            )
            matrix = vec.fit_transform(sentences)
            scores = np.array(matrix.sum(axis=1)).flatten()
            if scores.max() > 0:
                scores /= scores.max()
            return scores.tolist()
        except Exception as exc:
            logger.warning("TF-IDF scoring failed: %s", exc)
            return [1.0] * len(sentences)

    def _position_scores(self, sentences: list[str]) -> list[float]:
        n = len(sentences)
        scores = []
        for i in range(n):
            if i < n * 0.1:
                scores.append(1.0)
            elif i > n * 0.9:
                scores.append(0.8)
            else:
                scores.append(0.5)
        return scores

    def _length_scores(self, sentences: list[str]) -> list[float]:
        scores = []
        for s in sentences:
            wc = len(s.split())
            if 10 <= wc <= 30:
                scores.append(1.0)
            elif wc < 5:
                scores.append(0.3)
            elif wc > 50:
                scores.append(0.5)
            else:
                scores.append(0.7)
        return scores

    def _similarity_scores(
        self, sentences: list[str], stop_words: str | list[str] = "english"
    ) -> list[float]:
        try:
            doc = " ".join(sentences)
            vec = TfidfVectorizer(stop_words=stop_words, lowercase=True)
            matrix = vec.fit_transform(sentences + [doc])
            sims = cosine_similarity(matrix[:-1], matrix[-1:]).flatten()
            return sims.tolist()
        except Exception as exc:
            logger.warning("Similarity scoring failed: %s", exc)
            return [1.0] * len(sentences)

    def _combine_scores(
        self,
        tfidf: list[float],
        position: list[float],
        length: list[float],
        similarity: list[float],
    ) -> list[float]:
        w = {"tfidf": 0.4, "position": 0.2, "length": 0.2, "similarity": 0.2}
        return [
            w["tfidf"] * tfidf[i]
            + w["position"] * position[i]
            + w["length"] * length[i]
            + w["similarity"] * similarity[i]
            for i in range(len(tfidf))
        ]

    # --- Selection ---

    def _select_diverse(
        self,
        sentences: list[str],
        scores: list[float],
        length: str | None = None,
    ) -> list[int]:
        effective_length = length or config.summarization.summary_length
        target = config.summarization.extractive_sentences.get(effective_length, 5)
        target = min(target, len(sentences))

        ranked = sorted(enumerate(scores), key=lambda x: x[1], reverse=True)
        selected_idx: list[int] = []
        selected_texts: list[str] = []

        for idx, _score in ranked:
            if len(selected_idx) >= target:
                break
            if self._is_diverse(sentences[idx], selected_texts):
                selected_idx.append(idx)
                selected_texts.append(sentences[idx])

        selected_idx.sort()
        return selected_idx

    def _is_diverse(self, candidate: str, selected: list[str]) -> bool:
        if not selected:
            return True
        cand_words = set(candidate.lower().split())
        for s in selected:
            sel_words = set(s.lower().split())
            union = cand_words | sel_words
            if union:
                jaccard = len(cand_words & sel_words) / len(union)
                if jaccard > 0.3:
                    return False
        return True

    def _join_sentences(self, sentences: list[str]) -> str:
        text = " ".join(sentences)
        text = re.sub(r"\s+", " ", text).strip()
        if text and text[0].islower():
            text = text[0].upper() + text[1:]
        if text and text[-1] not in ".!?":
            text += "."
        return text
