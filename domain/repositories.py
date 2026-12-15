"""Repository contracts used by the application layer."""

from __future__ import annotations

from abc import ABC, abstractmethod
from datetime import datetime
from typing import Any

from .entities import AuditLogEntry, OutboxEntry, SummarizationTask, User


class TaskRepository(ABC):
    @abstractmethod
    def add(self, task: SummarizationTask) -> None: ...

    @abstractmethod
    def update(self, task: SummarizationTask) -> None: ...

    @abstractmethod
    def get(self, task_id: str) -> SummarizationTask | None: ...

    @abstractmethod
    def list_recent(
        self,
        page: int = 1,
        per_page: int = 20,
        statuses: tuple[str, ...] | None = None,
        owner_ids: tuple[str, ...] | None = None,
    ) -> tuple[list[SummarizationTask], int]:
        """Tarefas mais recentes. owner_ids=None lista de todos (uso de admin)."""

    @abstractmethod
    def get_statistics(self, owner_ids: tuple[str, ...] | None = None) -> dict[str, int]: ...

    @abstractmethod
    def get_by_idempotency_key(self, key: str) -> SummarizationTask | None: ...

    @abstractmethod
    def list_unfinished(
        self, created_before: datetime, limit: int = 200
    ) -> list[SummarizationTask]:
        """Tarefas ainda em fila ou processando criadas antes de *created_before*."""


class UserRepository(ABC):
    @abstractmethod
    def add(self, user: User) -> None: ...

    @abstractmethod
    def update(self, user: User) -> None: ...

    @abstractmethod
    def get_by_username(self, username: str) -> User | None: ...

    @abstractmethod
    def get_by_id(self, user_id: str) -> User | None: ...


class AuditLogRepository(ABC):
    @abstractmethod
    def add(self, entry: AuditLogEntry) -> None: ...


class SettingsRepository(ABC):
    @abstractmethod
    def get_all(self) -> dict[str, Any]: ...

    @abstractmethod
    def set_many(self, values: dict[str, Any]) -> dict[str, Any]: ...


class OutboxRepository(ABC):
    @abstractmethod
    def add(self, entry: OutboxEntry) -> None: ...

    @abstractmethod
    def get_pending(self, limit: int = 100) -> list[OutboxEntry]: ...

    @abstractmethod
    def mark_published(self, entry_id: str) -> None: ...

    @abstractmethod
    def mark_failed(self, entry_id: str) -> None: ...
