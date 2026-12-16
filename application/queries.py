"""Query DTOs for read operations."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(slots=True)
class GetTaskStatusQuery:
    task_id: str


@dataclass(slots=True)
class GetTaskDownloadQuery:
    task_id: str
    fmt: str


@dataclass(slots=True)
class ListTaskHistoryQuery:
    page: int = 1
    per_page: int = 20
    # None = todas as tarefas (admin); tupla = só as desses donos.
    owner_ids: tuple[str, ...] | None = None


@dataclass(slots=True)
class GetTaskStatisticsQuery:
    owner_ids: tuple[str, ...] | None = None


@dataclass(slots=True)
class GetSystemStatusQuery:
    pass


@dataclass(slots=True)
class GetSettingsQuery:
    pass
