"""Pipeline runner used by the application layer."""

from __future__ import annotations

import hashlib
import logging
import time
from pathlib import Path
from threading import Lock
from typing import Any

from config import config
from modules import FileManager, Summarizer, TextProcessor, WebScraper
from modules.cache import CacheBackend, create_cache_backend

logger = logging.getLogger(__name__)


class ArticlePipelineRunner:
    """Clean application-facing pipeline runner."""

    def __init__(
        self,
        cache_backend: CacheBackend | None = None,
        *,
        web_scraper: WebScraper | None = None,
        summarizer: Summarizer | None = None,
    ) -> None:
        self.cache_backend = cache_backend or create_cache_backend(ttl=config.output.cache_ttl)
        self.web_scraper = web_scraper or WebScraper()
        self.text_processor = TextProcessor()
        self.summarizer = summarizer or Summarizer()
        self.file_manager = FileManager(cache_backend=self.cache_backend)

    def run(
        self,
        url: str,
        method: str | None = None,
        length: str | None = None,
        document: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Resume a URL ou, com ``document``, um texto já extraído de um upload."""
        effective_method = method or config.summarization.method
        effective_length = length or config.summarization.summary_length
        start = time.time()

        # A chave inclui método e tamanho: antes, um resumo extrativo em cache
        # era devolvido para um pedido generativo (ou de outro tamanho) da mesma URL.
        cache_key = f"{effective_method}:{effective_length}:{url}"
        if document is not None:
            # Upload: o mesmo nome de arquivo pode ter outro conteúdo.
            digest = hashlib.sha256(document.get("content", "").encode()).hexdigest()
            cache_key = f"{effective_method}:{effective_length}:doc:{digest}"
        cached = self.file_manager.load_cached_result(cache_key)
        if cached:
            return cached

        try:
            scraped = document if document is not None else self.web_scraper.scrape_article(url)
            if not scraped.get("content") or len(scraped["content"].strip()) < 100:
                raise ValueError("Insufficient content extracted.")

            processed = self.text_processor.process_text(scraped["content"])
            if len(processed.get("sentences", [])) < 1:
                raise ValueError("Insufficient sentences after processing.")

            summary = self.summarizer.summarize(
                processed,
                method=effective_method,
                length=effective_length,
            )
            if not summary.get("summary"):
                raise ValueError("Generated summary is empty.")

            files = self.file_manager.save_results(summary, scraped, processed)
            # Quem gerou o resumo vai junto das estatísticas (coluna JSON da
            # tarefa), para a interface mostrar o modelo sem migração de banco.
            statistics = {
                **files["summary_stats"],
                "method_used": summary["method_used"],
                "requested_method": summary.get("requested_method", effective_method),
                "provider": summary.get("provider"),
                "model_used": summary.get("model_name"),
                "fallback_reason": summary.get("fallback_reason"),
                # Título e idioma alimentam o download montado a partir do banco.
                "title": scraped.get("title") or "",
                "language": processed.get("language") or "",
            }
            result: dict[str, Any] = {
                "success": True,
                "url": url,
                "execution_time": time.time() - start,
                "summary": summary["summary"],
                "method_used": summary["method_used"],
                "files_created": files["files_created"],
                "statistics": statistics,
                "timestamp": time.time(),
            }
            # Resumo extrativo entregue no lugar de um generativo não entra no
            # cache: assim que o provedor voltar, o pedido seguinte usa a IA.
            if summary["method_used"] == effective_method:
                self.file_manager.save_to_cache(cache_key, result)
            return result
        except Exception as exc:
            logger.error("Pipeline failed for %s: %s", url, exc)
            return {
                "success": False,
                "url": url,
                "error": str(exc),
                "execution_time": time.time() - start,
                "timestamp": time.time(),
            }

    def clear_cache(self) -> None:
        self.file_manager.clear_cache()
        self.web_scraper.clear_cache()

    def get_status(self) -> dict[str, Any]:
        return {
            "version": "3.0.0",
            "config": {
                "summarization_method": config.summarization.method,
                "summary_length": config.summarization.summary_length,
                "output_formats": config.output.formats,
                "cache_enabled": config.output.cache_enabled,
                "gemini_model": config.gemini.model_id,
            },
            "storage_info": self.file_manager.get_storage_info(),
            "modules_loaded": {
                "web_scraper": True,
                "text_processor": True,
                "summarizer": True,
                "file_manager": True,
            },
        }


class LazyPipelineRunner:
    """Delay heavy NLP and scraping initialization until a task needs it."""

    def __init__(self, cache_backend: CacheBackend | None = None) -> None:
        self._cache_backend = cache_backend or create_cache_backend(ttl=config.output.cache_ttl)
        self._runner: ArticlePipelineRunner | None = None
        self._lock = Lock()

    def _build_runner(self) -> ArticlePipelineRunner:
        return ArticlePipelineRunner(cache_backend=self._cache_backend)

    def _ensure_runner(self) -> ArticlePipelineRunner:
        runner = self._runner
        if runner is not None:
            return runner

        with self._lock:
            if self._runner is None:
                self._runner = self._build_runner()
            return self._runner

    def get_initialized_runner(self) -> ArticlePipelineRunner | None:
        return self._runner

    def set_cache_backend(self, cache_backend: CacheBackend) -> None:
        self._cache_backend = cache_backend
        if self._runner is not None:
            self._runner.cache_backend = cache_backend
            self._runner.file_manager.cache_backend = cache_backend

    def run(
        self,
        url: str,
        method: str | None = None,
        length: str | None = None,
        document: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        return self._ensure_runner().run(url, method=method, length=length, document=document)

    def clear_cache(self) -> None:
        if config.output.cache_enabled:
            self._cache_backend.clear_all()

        if self._runner is not None:
            self._runner.web_scraper.clear_cache()

    def get_status(self) -> dict[str, Any]:
        if self._runner is not None:
            return self._runner.get_status()

        return {
            "version": "3.0.0",
            "config": {
                "summarization_method": config.summarization.method,
                "summary_length": config.summarization.summary_length,
                "output_formats": config.output.formats,
                "cache_enabled": config.output.cache_enabled,
                "gemini_model": config.gemini.model_id,
            },
            "storage_info": self._get_storage_info(),
            "modules_loaded": {
                "web_scraper": True,
                "text_processor": True,
                "summarizer": True,
                "file_manager": True,
            },
        }

    def _get_storage_info(self) -> dict[str, Any]:
        output_dir = Path(config.output.output_dir)
        cache_dir = Path(config.output.cache_dir)

        output_dir.mkdir(parents=True, exist_ok=True)
        if config.output.cache_enabled:
            cache_dir.mkdir(parents=True, exist_ok=True)

        total_size = 0
        file_count = 0
        for file_path in output_dir.rglob("*"):
            if file_path.is_file():
                total_size += file_path.stat().st_size
                file_count += 1

        return {
            "output_directory": str(output_dir.absolute()),
            "total_files": file_count,
            "total_size_bytes": total_size,
            "total_size_mb": total_size / (1024 * 1024),
            "cache_enabled": config.output.cache_enabled,
            "cache_directory": str(cache_dir.absolute()) if config.output.cache_enabled else None,
        }
