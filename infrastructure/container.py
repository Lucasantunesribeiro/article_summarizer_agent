"""Dependency container and runtime wiring."""

from __future__ import annotations

import logging
import os
import threading
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from functools import lru_cache
from typing import Any
from uuid import uuid4

from application.commands import FailTaskCommand
from application.event_bus import EventBus
from application.handlers.admin_handlers import (
    ClearCacheHandler,
    GetSettingsHandler,
    RotateJwtSecretHandler,
    UpdateSettingsHandler,
)
from application.handlers.auth_handlers import AuthenticateUserHandler
from application.handlers.task_handlers import (
    FailTaskHandler,
    GetSystemStatusHandler,
    GetTaskDownloadHandler,
    GetTaskStatisticsHandler,
    GetTaskStatusHandler,
    ListTaskHistoryHandler,
    ProcessTaskHandler,
    SubmitSummarizationHandler,
    reap_stale_tasks,
)
from application.ports import PipelineRunner
from config import config
from domain.entities import AuditLogEntry
from domain.events import TaskCompleted, TaskFailed, TaskSubmitted
from infrastructure.auth import AdminBootstrapper, PasswordService
from infrastructure.demo_seed import seed_demo_tasks
from infrastructure.pipeline import LazyPipelineRunner
from infrastructure.repositories import (
    SqlAlchemyAuditLogRepository,
    SqlAlchemyOutboxRepository,
    SqlAlchemySettingsRepository,
    SqlAlchemyTaskRepository,
    SqlAlchemyUserRepository,
)
from infrastructure.runtime_settings import RuntimeSettingsApplier
from modules.cache import create_cache_backend
from modules.rate_limiter import create_rate_limiter
from modules.secrets_manager import secrets_manager

logger = logging.getLogger(__name__)


@dataclass(slots=True)
class RuntimeContainer:
    pipeline_runner: PipelineRunner
    submit_task_handler: SubmitSummarizationHandler
    process_task_handler: ProcessTaskHandler
    get_task_status_handler: GetTaskStatusHandler
    get_task_download_handler: GetTaskDownloadHandler
    list_task_history_handler: ListTaskHistoryHandler
    get_task_statistics_handler: GetTaskStatisticsHandler
    get_system_status_handler: GetSystemStatusHandler
    authenticate_user_handler: AuthenticateUserHandler
    clear_cache_handler: ClearCacheHandler
    rotate_jwt_secret_handler: RotateJwtSecretHandler
    get_settings_handler: GetSettingsHandler
    update_settings_handler: UpdateSettingsHandler
    task_repository: SqlAlchemyTaskRepository
    user_repository: SqlAlchemyUserRepository
    audit_repository: SqlAlchemyAuditLogRepository
    settings_repository: SqlAlchemySettingsRepository
    outbox_repository: SqlAlchemyOutboxRepository
    password_service: PasswordService
    rate_limiters: dict[str, Any]
    secrets_manager: Any
    task_dispatcher: AsyncTaskDispatcher | None = None


class DispatcherBusyError(RuntimeError):
    """A fila local de tarefas está cheia; o pedido deve ser repetido depois."""


class AsyncTaskDispatcher:
    """Despacha tarefas para o Celery ou, sem broker, para um pool local limitado.

    No plano gratuito do Render (512 MB, sem worker separado) cada resumo roda
    dentro do processo web. Threads sem limite derrubaram o serviço com 9
    tarefas simultâneas, então o modo local usa um pool de ``TASK_WORKERS``
    threads e recusa pedidos quando há ``TASK_QUEUE_MAX`` tarefas esperando.
    """

    def __init__(
        self,
        process_task_handler: ProcessTaskHandler,
        *,
        max_workers: int | None = None,
        max_backlog: int | None = None,
    ) -> None:
        self._process_task_handler = process_task_handler
        self._celery_available = False
        self._max_workers = max(1, max_workers or int(os.getenv("TASK_WORKERS", "2")))
        backlog = max_backlog if max_backlog is not None else int(os.getenv("TASK_QUEUE_MAX", "8"))
        self._max_backlog = max(0, backlog)
        self._executor: ThreadPoolExecutor | None = None
        self._in_flight = 0
        self._lock = threading.Lock()

        broker_url = os.getenv("CELERY_BROKER_URL") or os.getenv("RABBITMQ_URL")
        if not broker_url:
            logger.info(
                "Celery broker not configured; using thread pool (%d workers, queue %d).",
                self._max_workers,
                self._max_backlog,
            )
            return

        try:
            from celery_app import celery as celery_app  # noqa: PLC0415

            celery_app.control.inspect(timeout=1.0).ping()
            self._celery_available = True
        except Exception as exc:
            logger.warning("Celery not available (%s) — using thread dispatcher.", exc)

    @property
    def mode(self) -> str:
        return "celery" if self._celery_available else "thread"

    @property
    def capacity(self) -> int:
        return self._max_workers + self._max_backlog

    @property
    def in_flight(self) -> int:
        with self._lock:
            return self._in_flight

    def is_saturated(self) -> bool:
        if self._celery_available:
            return False
        with self._lock:
            return self._in_flight >= self.capacity

    def dispatch(
        self,
        task_id: str,
        url: str,
        method: str,
        length: str,
        document: dict | None = None,
    ) -> None:
        if self._celery_available:
            from tasks.summarization_task import summarize_article  # noqa: PLC0415

            # Só manda o texto quando há upload: mensagens de URL ficam iguais
            # às de antes, e um worker antigo na fila continua entendendo.
            extra = {"document": document} if document is not None else {}
            summarize_article.delay(task_id, url, method, length, **extra)
            return

        with self._lock:
            if self._in_flight >= self.capacity:
                raise DispatcherBusyError(
                    "Servidor ocupado: muitos resumos em andamento. Tente de novo em instantes."
                )
            self._in_flight += 1
            if self._executor is None:
                self._executor = ThreadPoolExecutor(
                    max_workers=self._max_workers, thread_name_prefix="summarize"
                )
            executor = self._executor
        try:
            executor.submit(self._run, task_id, url, method, length, document)
        except Exception:
            with self._lock:
                self._in_flight -= 1
            raise

    def _run(self, task_id: str, url: str, method: str, length: str, document: dict | None) -> None:
        try:
            extra = {"document": document} if document is not None else {}
            self._process_task_handler.handle(task_id, url, method, length, **extra)
        except Exception:
            logger.exception("Unhandled error while processing task %s", task_id)
        finally:
            with self._lock:
                self._in_flight -= 1


def _build_rate_limiters() -> dict[str, Any]:
    return {
        "submit": create_rate_limiter(
            max_requests=config.rate_limit.max_requests,
            window_seconds=config.rate_limit.window_seconds,
        ),
        "auth": create_rate_limiter(
            max_requests=config.rate_limit.auth_max_requests,
            window_seconds=config.rate_limit.auth_window_seconds,
        ),
        "polling": create_rate_limiter(
            max_requests=config.rate_limit.polling_max_requests,
            window_seconds=config.rate_limit.polling_window_seconds,
        ),
        "admin": create_rate_limiter(
            max_requests=config.rate_limit.admin_max_requests,
            window_seconds=config.rate_limit.admin_window_seconds,
        ),
    }


def _build_default_settings() -> dict[str, Any]:
    return {
        "scraping.timeout": config.scraping.timeout,
        "scraping.max_retries": config.scraping.max_retries,
        "scraping.max_content_bytes": config.scraping.max_content_bytes,
        "summarization.default_method": config.summarization.method,
        "summarization.default_length": config.summarization.summary_length,
        "summarization.gemini_model_id": config.gemini.model_id,
        "output.cache_enabled": config.output.cache_enabled,
        "output.cache_ttl": config.output.cache_ttl,
        "rate_limit.submit.max_requests": config.rate_limit.max_requests,
        "rate_limit.submit.window_seconds": config.rate_limit.window_seconds,
        "rate_limit.auth.max_requests": config.rate_limit.auth_max_requests,
        "rate_limit.auth.window_seconds": config.rate_limit.auth_window_seconds,
        "rate_limit.polling.max_requests": config.rate_limit.polling_max_requests,
        "rate_limit.polling.window_seconds": config.rate_limit.polling_window_seconds,
        "rate_limit.admin.max_requests": config.rate_limit.admin_max_requests,
        "rate_limit.admin.window_seconds": config.rate_limit.admin_window_seconds,
    }


@lru_cache(maxsize=1)
def build_runtime_container() -> RuntimeContainer:
    event_bus = EventBus()
    cache_backend = create_cache_backend(ttl=config.output.cache_ttl)
    pipeline_runner = LazyPipelineRunner(cache_backend=cache_backend)

    task_repository = SqlAlchemyTaskRepository()
    user_repository = SqlAlchemyUserRepository()
    audit_repository = SqlAlchemyAuditLogRepository()
    settings_repository = SqlAlchemySettingsRepository()
    outbox_repository = SqlAlchemyOutboxRepository()
    password_service = PasswordService()
    rate_limiters = _build_rate_limiters()
    settings_applier = RuntimeSettingsApplier(pipeline_runner, rate_limiters)

    bootstrapper = AdminBootstrapper(user_repository, password_service)
    bootstrapper.ensure_admin(config.auth.seed_admin_username, config.auth.seed_admin_password)
    seed_demo_tasks(task_repository)

    if not settings_repository.get_all():
        settings_repository.set_many(_build_default_settings())
    settings_applier.apply(settings_repository.get_all())

    submit_task_handler = SubmitSummarizationHandler(
        task_repository, event_bus, outbox_repository=outbox_repository
    )
    process_task_handler = ProcessTaskHandler(task_repository, pipeline_runner, event_bus)
    dispatcher = AsyncTaskDispatcher(process_task_handler)

    fail_task_handler = FailTaskHandler(task_repository, event_bus)

    def _dispatch_submitted(event) -> None:
        try:
            dispatcher.dispatch(
                task_id=event.payload["task_id"],
                url=event.payload["url"],
                method=event.payload["method"],
                length=event.payload["length"],
                document=event.payload.get("document"),
            )
        except DispatcherBusyError as exc:
            # Corrida rara: a fila encheu entre a checagem da API e o envio.
            fail_task_handler.handle(
                FailTaskCommand(task_id=event.payload["task_id"], error=str(exc))
            )

    event_bus.subscribe(TaskSubmitted, _dispatch_submitted)
    reap_stale_tasks(task_repository, fail_task_handler)

    def _record_task_event(event) -> None:
        audit_repository.add(
            AuditLogEntry(
                id=str(uuid4()),
                event_type=event.event_type,
                actor_user_id=None,
                task_id=event.payload.get("task_id"),
                payload=event.payload,
            )
        )

    event_bus.subscribe(TaskCompleted, _record_task_event)
    event_bus.subscribe(TaskFailed, _record_task_event)

    return RuntimeContainer(
        pipeline_runner=pipeline_runner,
        submit_task_handler=submit_task_handler,
        process_task_handler=process_task_handler,
        get_task_status_handler=GetTaskStatusHandler(
            task_repository, fail_task_handler=fail_task_handler
        ),
        get_task_download_handler=GetTaskDownloadHandler(task_repository),
        list_task_history_handler=ListTaskHistoryHandler(task_repository),
        get_task_statistics_handler=GetTaskStatisticsHandler(task_repository),
        get_system_status_handler=GetSystemStatusHandler(pipeline_runner, settings_repository),
        authenticate_user_handler=AuthenticateUserHandler(
            user_repository=user_repository,
            password_verifier=password_service,
            audit_repository=audit_repository,
            event_bus=event_bus,
        ),
        clear_cache_handler=ClearCacheHandler(
            pipeline_runner=pipeline_runner,
            audit_repository=audit_repository,
            event_bus=event_bus,
        ),
        rotate_jwt_secret_handler=RotateJwtSecretHandler(
            secrets_manager=secrets_manager,
            audit_repository=audit_repository,
            event_bus=event_bus,
        ),
        get_settings_handler=GetSettingsHandler(settings_repository),
        update_settings_handler=UpdateSettingsHandler(
            settings_repository,
            audit_repository,
            settings_applier=settings_applier,
        ),
        task_repository=task_repository,
        user_repository=user_repository,
        audit_repository=audit_repository,
        settings_repository=settings_repository,
        outbox_repository=outbox_repository,
        password_service=password_service,
        rate_limiters=rate_limiters,
        secrets_manager=secrets_manager,
        task_dispatcher=dispatcher,
    )
