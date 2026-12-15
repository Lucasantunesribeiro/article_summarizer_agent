"""Pool local de tarefas (limite de concorrência) e limpeza de tarefas órfãs."""

from __future__ import annotations

import threading
from datetime import datetime, timedelta

import pytest

from application.handlers.task_handlers import STALE_TASK_MESSAGE, reap_stale_tasks
from application.queries import GetTaskStatusQuery
from domain.entities import SummarizationTask, TaskStatus
from infrastructure.container import AsyncTaskDispatcher, DispatcherBusyError


class _BlockingHandler:
    """ProcessTaskHandler falso que segura a thread até o teste liberar."""

    def __init__(self) -> None:
        self.release = threading.Event()
        self.started = threading.Semaphore(0)
        self.calls: list[str] = []

    def handle(self, task_id, url, method, length):
        self.calls.append(task_id)
        self.started.release()
        self.release.wait(timeout=5)
        if task_id == "explode":
            raise RuntimeError("falha simulada")
        return {"success": True}


def _wait_idle(dispatcher: AsyncTaskDispatcher, timeout: float = 5.0) -> None:
    deadline = datetime.now() + timedelta(seconds=timeout)
    while dispatcher.in_flight and datetime.now() < deadline:
        threading.Event().wait(0.01)
    assert dispatcher.in_flight == 0


@pytest.fixture
def no_broker(monkeypatch):
    monkeypatch.delenv("CELERY_BROKER_URL", raising=False)
    monkeypatch.delenv("RABBITMQ_URL", raising=False)


class TestAsyncTaskDispatcher:
    def test_repassa_texto_do_upload_ao_handler(self, no_broker):
        recebidos = []

        class _Handler:
            def handle(self, task_id, url, method, length, document=None):
                recebidos.append(document)

        dispatcher = AsyncTaskDispatcher(_Handler(), max_workers=1, max_backlog=1)
        dispatcher.dispatch("u", "arquivo://a.txt", "extractive", "short", {"content": "x"})
        _wait_idle(dispatcher)
        assert recebidos == [{"content": "x"}]

    def test_rejects_beyond_workers_plus_backlog(self, no_broker):
        handler = _BlockingHandler()
        dispatcher = AsyncTaskDispatcher(handler, max_workers=1, max_backlog=1)

        dispatcher.dispatch("a", "https://example.com", "extractive", "short")
        dispatcher.dispatch("b", "https://example.com", "extractive", "short")
        assert dispatcher.is_saturated()
        with pytest.raises(DispatcherBusyError):
            dispatcher.dispatch("c", "https://example.com", "extractive", "short")

        handler.release.set()
        _wait_idle(dispatcher)
        assert handler.calls == ["a", "b"]
        assert not dispatcher.is_saturated()

    def test_runs_at_most_max_workers_at_once(self, no_broker):
        handler = _BlockingHandler()
        dispatcher = AsyncTaskDispatcher(handler, max_workers=2, max_backlog=5)
        for i in range(4):
            dispatcher.dispatch(f"t{i}", "https://example.com", "extractive", "short")

        assert handler.started.acquire(timeout=2)
        assert handler.started.acquire(timeout=2)
        # A terceira só começa quando uma das duas primeiras termina.
        assert not handler.started.acquire(timeout=0.2)
        assert dispatcher.in_flight == 4

        handler.release.set()
        _wait_idle(dispatcher)
        assert sorted(handler.calls) == ["t0", "t1", "t2", "t3"]

    def test_handler_exception_frees_the_slot(self, no_broker):
        handler = _BlockingHandler()
        handler.release.set()
        dispatcher = AsyncTaskDispatcher(handler, max_workers=1, max_backlog=0)

        dispatcher.dispatch("explode", "https://example.com", "extractive", "short")
        _wait_idle(dispatcher)
        dispatcher.dispatch("ok", "https://example.com", "extractive", "short")
        _wait_idle(dispatcher)
        assert handler.calls == ["explode", "ok"]

    def test_reports_thread_mode_without_broker(self, no_broker):
        dispatcher = AsyncTaskDispatcher(_BlockingHandler(), max_workers=1, max_backlog=0)
        assert dispatcher.mode == "thread"
        assert dispatcher.capacity == 1


def _old_task(task_id: str, status: TaskStatus, minutes_ago: int) -> SummarizationTask:
    return SummarizationTask(
        id=task_id,
        url="https://example.com/artigo",
        method="extractive",
        length="short",
        status=status,
        created_at=datetime.utcnow() - timedelta(minutes=minutes_ago),
    )


class TestStaleTaskReaper:
    def test_reaps_only_old_unfinished_tasks(self, container):
        repo = container.task_repository
        repo.add(_old_task("velha-fila", TaskStatus.QUEUED, 30))
        repo.add(_old_task("velha-proc", TaskStatus.PROCESSING, 30))
        repo.add(_old_task("recente", TaskStatus.PROCESSING, 1))
        done = _old_task("velha-feita", TaskStatus.PROCESSING, 30)
        done.mark_completed({"summary": "ok", "statistics": {}, "method_used": "extractive"})
        repo.add(done)

        from application.event_bus import EventBus
        from application.handlers.task_handlers import FailTaskHandler

        reaped = reap_stale_tasks(repo, FailTaskHandler(repo, EventBus()))

        assert reaped == 2
        assert repo.get("velha-fila").status == TaskStatus.FAILED
        assert repo.get("velha-proc").error == STALE_TASK_MESSAGE
        assert repo.get("recente").status == TaskStatus.PROCESSING
        assert repo.get("velha-feita").status == TaskStatus.DONE

    def test_polling_a_stale_task_returns_failed(self, container):
        container.task_repository.add(_old_task("orfa", TaskStatus.PROCESSING, 60))

        data = container.get_task_status_handler.handle(GetTaskStatusQuery(task_id="orfa"))

        assert data["status"] == "failed"
        assert data["error"] == STALE_TASK_MESSAGE

    def test_stale_threshold_is_configurable(self, container, monkeypatch):
        monkeypatch.setenv("TASK_STALE_SECONDS", "3600")
        container.task_repository.add(_old_task("meia-hora", TaskStatus.PROCESSING, 30))

        data = container.get_task_status_handler.handle(GetTaskStatusQuery(task_id="meia-hora"))

        assert data["status"] == "processing"


class TestSaturatedApi:
    def test_returns_503_with_retry_after_and_creates_no_task(self, client, container):
        container.task_dispatcher.is_saturated = lambda: True
        before = container.task_repository.get_statistics()["total"]

        response = client.post("/api/sumarizar", json={"url": "https://example.com/artigo"})

        assert response.status_code == 503
        assert response.headers["Retry-After"] == "15"
        assert response.get_json()["success"] is False
        assert container.task_repository.get_statistics()["total"] == before
