"""Resumos de exemplo para o visitante ver o produto antes de pedir o primeiro.

Os resumos em ``demo_tasks.json`` saíram da pipeline extrativa real rodada
sobre artigos públicos da Wikipédia (licença CC BY-SA: a URL de cada um fica
na tarefa como atribuição). Para gerar de novo, rode a pipeline com
``method="extractive"`` nas mesmas URLs e salve os campos deste arquivo.

A carga é idempotente: cada exemplo tem id fixo (UUID v5 da URL) e só é
inserido se ainda não existe. Falha aqui nunca derruba o app; só fica no log.
"""

from __future__ import annotations

import json
import logging
import uuid
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from domain.entities import DEMO_OWNER_ID, SummarizationTask, TaskStatus
from domain.repositories import TaskRepository

logger = logging.getLogger(__name__)

DEMO_TASKS_FILE = Path(__file__).with_name("demo_tasks.json")
_DEMO_NAMESPACE = uuid.UUID("6f1d3c2a-9b4e-5f70-8a21-3c4d5e6f7a8b")


def demo_task_id(url: str) -> str:
    return str(uuid.uuid5(_DEMO_NAMESPACE, url))


def build_demo_tasks(items: list[dict[str, Any]], now: datetime) -> list[SummarizationTask]:
    tasks = []
    for position, item in enumerate(items):
        # Um minuto de distância entre eles mantém a ordem do arquivo no histórico.
        created_at = now - timedelta(minutes=position + 1)
        tasks.append(
            SummarizationTask(
                id=demo_task_id(item["url"]),
                url=item["url"],
                method=item["method_used"],
                length=item["length"],
                status=TaskStatus.DONE,
                progress=100,
                message="Done!",
                created_at=created_at,
                finished_at=created_at + timedelta(seconds=item["execution_time"]),
                summary=item["summary"],
                statistics=item["statistics"],
                method_used=item["method_used"],
                execution_time=item["execution_time"],
                owner_id=DEMO_OWNER_ID,
            )
        )
    return tasks


def seed_demo_tasks(repository: TaskRepository, path: Path = DEMO_TASKS_FILE) -> int:
    """Grava os exemplos que faltam e devolve quantos foram inseridos."""
    try:
        items = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        logger.warning("Demo tasks not loaded from %s: %s", path, exc)
        return 0

    inserted = 0
    for task in build_demo_tasks(items, datetime.utcnow()):
        try:
            if repository.get(task.id) is None:
                repository.add(task)
                inserted += 1
        except Exception as exc:  # noqa: BLE001 - outro processo pode ter inserido antes
            logger.info("Demo task %s skipped: %s", task.id, exc)
    if inserted:
        logger.info("Seeded %d demo task(s).", inserted)
    return inserted
