"""Command/query handlers related to summarization tasks."""

from __future__ import annotations

import logging
import os
from dataclasses import asdict
from datetime import datetime, timedelta
from math import ceil
from uuid import uuid4

from application.commands import CompleteTaskCommand, FailTaskCommand, SubmitSummarizationCommand
from application.event_bus import EventBus
from application.exports import TaskExport, build_task_export
from application.ports import PipelineRunner
from application.queries import (
    GetSystemStatusQuery,
    GetTaskDownloadQuery,
    GetTaskStatisticsQuery,
    GetTaskStatusQuery,
    ListTaskHistoryQuery,
)
from domain.entities import DEMO_OWNER_ID, SummarizationTask
from domain.events import TaskCompleted, TaskFailed, TaskSubmitted
from domain.repositories import SettingsRepository, TaskRepository

logger = logging.getLogger(__name__)

STALE_TASK_MESSAGE = (
    "Tarefa interrompida: o servidor reiniciou ou demorou demais. Envie o pedido de novo."
)


def stale_task_age_seconds() -> int:
    """Idade a partir da qual uma tarefa não terminada é considerada órfã."""
    return max(60, int(os.getenv("TASK_STALE_SECONDS", "600")))


def is_stale(task: SummarizationTask, *, now: datetime | None = None) -> bool:
    if task.status.value not in ("queued", "processing"):
        return False
    now = now or datetime.utcnow()
    return now - task.created_at > timedelta(seconds=stale_task_age_seconds())


def reap_stale_tasks(
    task_repository: TaskRepository,
    fail_task_handler: FailTaskHandler,
    *,
    now: datetime | None = None,
) -> int:
    """Marca como falhas as tarefas órfãs (thread morta num reinício, por exemplo).

    Sem isso a tarefa fica "processando" para sempre e o frontend consulta sem fim.
    """
    now = now or datetime.utcnow()
    cutoff = now - timedelta(seconds=stale_task_age_seconds())
    try:
        stale = task_repository.list_unfinished(cutoff)
    except Exception as exc:
        logger.warning("Could not list stale tasks: %s", exc)
        return 0
    reaped = 0
    for task in stale:
        try:
            fail_task_handler.handle(FailTaskCommand(task_id=task.id, error=STALE_TASK_MESSAGE))
            reaped += 1
        except Exception as exc:
            logger.warning("Could not reap stale task %s: %s", task.id, exc)
    if reaped:
        logger.info("Marked %d stale task(s) as failed.", reaped)
    return reaped


# Campos internos que não vão para o cliente: o id do dono, a chave de
# idempotência (hash) e os caminhos de disco dos arquivos gerados.
_PRIVATE_TASK_FIELDS = ("owner_id", "idempotency_key", "files_created")


def serialize_task(task: SummarizationTask) -> dict:
    data = asdict(task)
    for name in _PRIVATE_TASK_FIELDS:
        data.pop(name, None)
    data["is_example"] = task.owner_id == DEMO_OWNER_ID
    data["status"] = task.status.value
    data["created_at"] = task.created_at.isoformat()
    data["finished_at"] = task.finished_at.isoformat() if task.finished_at else None
    if task.status.value == "done":
        data["result"] = {
            "summary": task.summary or "",
            "statistics": task.statistics or {},
            "method_used": task.method_used or "",
            "execution_time": task.execution_time or 0,
        }
    return data


class SubmitSummarizationHandler:
    def __init__(
        self,
        task_repository: TaskRepository,
        event_bus: EventBus,
        outbox_repository=None,
    ) -> None:
        self._task_repository = task_repository
        self._event_bus = event_bus
        self._outbox_repository = outbox_repository

    def handle(self, command: SubmitSummarizationCommand) -> SummarizationTask:
        import hashlib

        idempotency_key = None
        if command.idempotency_key:
            # O dono entra no hash: a mesma chave enviada por outra pessoa não
            # devolve a tarefa (e a URL) de quem usou a chave primeiro.
            scoped_key = f"{command.owner_id or ''}:{command.idempotency_key}"
            idempotency_key = hashlib.sha256(scoped_key.encode()).hexdigest()[:64]
            existing = self._task_repository.get_by_idempotency_key(idempotency_key)
            if existing and existing.status.value != "failed":
                return existing

        task = SummarizationTask(
            id=str(uuid4()),
            url=command.url,
            method=command.method,
            length=command.length,
            message="Queued...",
            idempotency_key=idempotency_key,
            owner_id=command.owner_id,
        )
        self._task_repository.add(task)
        if self._outbox_repository is not None:
            try:
                from domain.entities import OutboxEntry

                outbox_entry = OutboxEntry(
                    id=str(uuid4()),
                    event_type="task.submitted",
                    aggregate_id=task.id,
                    payload={
                        "task_id": task.id,
                        "url": task.url,
                        "method": task.method,
                        "length": task.length,
                    },
                )
                self._outbox_repository.add(outbox_entry)
            except Exception:
                pass
        self._event_bus.publish(
            TaskSubmitted(
                aggregate_id=task.id,
                payload={
                    "task_id": task.id,
                    "url": task.url,
                    "method": task.method,
                    "length": task.length,
                    # Texto do upload: só no evento em memória, nunca na outbox.
                    "document": command.document,
                },
            )
        )
        return task


class ProcessTaskHandler:
    def __init__(
        self,
        task_repository: TaskRepository,
        pipeline_runner: PipelineRunner,
        event_bus: EventBus,
    ) -> None:
        self._task_repository = task_repository
        self._pipeline_runner = pipeline_runner
        self._event_bus = event_bus

    def handle(
        self,
        task_id: str,
        url: str,
        method: str,
        length: str,
        document: dict | None = None,
    ) -> dict:
        try:
            from modules.metrics import ACTIVE_TASKS

            ACTIVE_TASKS.inc()
        except Exception:
            pass
        task = self._task_repository.get(task_id)
        if not task:
            try:
                from modules.metrics import ACTIVE_TASKS

                ACTIVE_TASKS.dec()
            except Exception:
                pass
            raise ValueError(f"Task {task_id} not found.")

        task.mark_processing()
        self._task_repository.update(task)
        try:
            result = self._pipeline_runner.run(url, method=method, length=length, document=document)
            if result.get("success"):
                completed = CompleteTaskCommand(task_id=task_id, result=result)
                return CompleteTaskHandler(self._task_repository, self._event_bus).handle(completed)

            failure = FailTaskCommand(task_id=task_id, error=result.get("error", "Unknown error"))
            return FailTaskHandler(self._task_repository, self._event_bus).handle(failure)
        except Exception as exc:
            failure = FailTaskCommand(task_id=task_id, error=str(exc))
            return FailTaskHandler(self._task_repository, self._event_bus).handle(failure)
        finally:
            try:
                from modules.metrics import ACTIVE_TASKS

                ACTIVE_TASKS.dec()
            except Exception:
                pass


class CompleteTaskHandler:
    def __init__(self, task_repository: TaskRepository, event_bus: EventBus) -> None:
        self._task_repository = task_repository
        self._event_bus = event_bus

    def handle(self, command: CompleteTaskCommand) -> dict:
        task = self._task_repository.get(command.task_id)
        if not task:
            raise ValueError(f"Task {command.task_id} not found.")
        task.mark_completed(command.result)
        self._task_repository.update(task)
        try:
            from modules.metrics import SUMMARIZATION_DURATION, SUMMARIZATION_REQUESTS

            SUMMARIZATION_REQUESTS.labels(
                status="success", method=task.method or "extractive"
            ).inc()
            if task.execution_time:
                SUMMARIZATION_DURATION.observe(task.execution_time)
        except Exception:
            pass
        self._event_bus.publish(
            TaskCompleted(
                aggregate_id=task.id,
                payload={
                    "task_id": task.id,
                    "url": task.url,
                    "method_used": task.method_used,
                    "execution_time": task.execution_time,
                },
            )
        )
        return command.result


class FailTaskHandler:
    def __init__(self, task_repository: TaskRepository, event_bus: EventBus) -> None:
        self._task_repository = task_repository
        self._event_bus = event_bus

    def handle(self, command: FailTaskCommand) -> dict:
        task = self._task_repository.get(command.task_id)
        if not task:
            raise ValueError(f"Task {command.task_id} not found.")
        task.mark_failed(command.error)
        self._task_repository.update(task)
        try:
            from modules.metrics import SUMMARIZATION_REQUESTS

            SUMMARIZATION_REQUESTS.labels(
                status="failure", method=task.method or "extractive"
            ).inc()
        except Exception:
            pass
        self._event_bus.publish(
            TaskFailed(
                aggregate_id=task.id,
                payload={"task_id": task.id, "url": task.url, "error": command.error},
            )
        )
        return {"success": False, "error": command.error}


class GetTaskStatusHandler:
    def __init__(
        self,
        task_repository: TaskRepository,
        fail_task_handler: FailTaskHandler | None = None,
    ) -> None:
        self._task_repository = task_repository
        self._fail_task_handler = fail_task_handler

    def handle(self, query: GetTaskStatusQuery) -> dict | None:
        task = self._task_repository.get(query.task_id)
        if task and self._fail_task_handler is not None and is_stale(task):
            try:
                self._fail_task_handler.handle(
                    FailTaskCommand(task_id=task.id, error=STALE_TASK_MESSAGE)
                )
                task = self._task_repository.get(query.task_id)
            except Exception as exc:
                logger.warning("Could not fail stale task %s: %s", task.id, exc)
        return serialize_task(task) if task else None


class GetTaskDownloadHandler:
    def __init__(self, task_repository: TaskRepository) -> None:
        self._task_repository = task_repository

    def handle(self, query: GetTaskDownloadQuery) -> TaskExport | None:
        task = self._task_repository.get(query.task_id)
        if not task:
            return None
        return build_task_export(task, query.fmt)


class ListTaskHistoryHandler:
    def __init__(self, task_repository: TaskRepository) -> None:
        self._task_repository = task_repository

    def handle(self, query: ListTaskHistoryQuery) -> dict:
        tasks, total = self._task_repository.list_recent(
            page=query.page,
            per_page=query.per_page,
            statuses=("done", "failed", "error"),
            owner_ids=query.owner_ids,
        )
        total_pages = max(1, ceil(total / query.per_page)) if query.per_page else 1
        return {
            "tasks": [serialize_task(task) for task in tasks],
            "page": query.page,
            "per_page": query.per_page,
            "total": total,
            "total_pages": total_pages,
        }


class GetTaskStatisticsHandler:
    def __init__(self, task_repository: TaskRepository) -> None:
        self._task_repository = task_repository

    def handle(self, query: GetTaskStatisticsQuery) -> dict:
        return self._task_repository.get_statistics(owner_ids=query.owner_ids)


class GetSystemStatusHandler:
    def __init__(
        self,
        pipeline_runner: PipelineRunner,
        settings_repository: SettingsRepository,
    ) -> None:
        self._pipeline_runner = pipeline_runner
        self._settings_repository = settings_repository

    def handle(self, query: GetSystemStatusQuery) -> dict:
        status = self._pipeline_runner.get_status()
        status["settings_overrides"] = self._settings_repository.get_all()
        return status
