"""Histórico por dono e sessão de visitante.

Antes, /api/historico e /api/estatisticas devolviam as tarefas de todos os
usuários. Agora cada sessão vê só as próprias; o admin vê todas; o visitante
vê as próprias mais os exemplos de demonstração.
"""

from __future__ import annotations

import json
from uuid import uuid4

import pytest

from domain.entities import SummarizationTask, TaskStatus
from infrastructure.demo_seed import DEMO_TASKS_FILE, demo_task_id, seed_demo_tasks

# Exemplos que o app carrega ao subir (infrastructure/demo_tasks.json).
DEMO_URLS = {item["url"] for item in json.loads(DEMO_TASKS_FILE.read_text(encoding="utf-8"))}


def _add_done_task(container, owner_id: str | None, url: str) -> str:
    task = SummarizationTask(
        id=str(uuid4()),
        url=url,
        method="extractive",
        length="medium",
        status=TaskStatus.DONE,
        progress=100,
        summary="Resumo.",
        owner_id=owner_id,
    )
    container.task_repository.add(task)
    return task.id


def _history_urls(client, headers=None) -> set[str]:
    response = client.get("/api/historico", headers=headers or {})
    assert response.status_code == 200
    return {task["url"] for task in response.get_json()["tasks"]}


@pytest.fixture
def seeded(container, viewer_headers):
    """Uma tarefa do viewer, uma de outro usuário, uma anônima e um exemplo."""
    _add_done_task(container, "viewer-user-id", "https://example.com/do-viewer")
    _add_done_task(container, "outro-usuario", "https://example.com/de-outro")
    _add_done_task(container, None, "https://example.com/anonima")
    _add_done_task(container, "demo", "https://example.com/exemplo")
    return container


class TestHistoryScope:
    def test_user_sees_only_own_tasks(self, client, seeded, viewer_headers):
        assert _history_urls(client, viewer_headers) == {"https://example.com/do-viewer"}

    def test_user_stats_count_only_own_tasks(self, client, seeded, viewer_headers):
        stats = client.get("/api/estatisticas", headers=viewer_headers).get_json()["stats"]
        assert stats["total"] == 1
        assert stats["done"] == 1

    def test_admin_sees_every_task(self, client, seeded, admin_headers):
        assert (
            _history_urls(client, admin_headers)
            == {
                "https://example.com/do-viewer",
                "https://example.com/de-outro",
                "https://example.com/anonima",
                "https://example.com/exemplo",
            }
            | DEMO_URLS
        )


class TestGuestSession:
    def test_guest_login_creates_session_without_account(self, client, container):
        response = client.post("/api/auth/guest")
        assert response.status_code == 200
        user = response.get_json()["user"]
        assert user["role"] == "guest"
        assert user["id"].startswith("guest-")
        assert container.user_repository.get_by_id(user["id"]) is None

        me = client.get("/api/auth/me").get_json()["user"]
        assert me["id"] == user["id"]
        assert me["role"] == "guest"

    def test_guest_sees_own_tasks_and_examples(self, client, seeded):
        guest_id = client.post("/api/auth/guest").get_json()["user"]["id"]
        _add_done_task(seeded, guest_id, "https://example.com/do-visitante")
        assert (
            _history_urls(client)
            == {
                "https://example.com/do-visitante",
                "https://example.com/exemplo",
            }
            | DEMO_URLS
        )

    def test_guest_has_no_admin_access(self, client):
        client.post("/api/auth/guest")
        csrf = client.get_cookie("csrf_access_token").value
        headers = {"X-CSRF-TOKEN": csrf}
        assert client.get("/api/settings").status_code == 403
        assert client.put("/api/settings", json={}, headers=headers).status_code == 403
        assert client.post("/api/limpar-cache", headers=headers).status_code == 403

    def test_guest_session_has_no_refresh_token(self, client):
        client.post("/api/auth/guest")
        assert client.get_cookie("refresh_token_cookie") is None


class TestSubmitRecordsOwner:
    def test_submit_with_session_records_owner(self, client, container, viewer_headers):
        response = client.post(
            "/api/sumarizar", json={"url": "https://example.com/artigo"}, headers=viewer_headers
        )
        assert response.status_code == 200
        task = container.task_repository.get(response.get_json()["task_id"])
        assert task.owner_id == "viewer-user-id"

    def test_anonymous_submit_has_no_owner(self, client, container):
        response = client.post("/api/sumarizar", json={"url": "https://example.com/artigo"})
        assert response.status_code == 200
        task = container.task_repository.get(response.get_json()["task_id"])
        assert task.owner_id is None

    def test_same_idempotency_key_from_other_user_is_a_new_task(
        self, client, viewer_headers, admin_headers
    ):
        key = {"X-Idempotency-Key": "mesma-chave"}
        first = client.post(
            "/api/sumarizar",
            json={"url": "https://example.com/a"},
            headers={**viewer_headers, **key},
        ).get_json()["task_id"]
        second = client.post(
            "/api/sumarizar",
            json={"url": "https://example.com/a"},
            headers={**admin_headers, **key},
        ).get_json()["task_id"]
        assert first != second


class TestDemoTasks:
    def test_examples_are_loaded_once(self, container):
        assert len(DEMO_URLS) >= 3
        for url in DEMO_URLS:
            task = container.task_repository.get(demo_task_id(url))
            assert task is not None and task.status == TaskStatus.DONE and task.summary
        # O app já carregou ao subir: carregar de novo não duplica.
        assert seed_demo_tasks(container.task_repository) == 0

    def test_guest_history_marks_examples(self, client, container):
        client.post("/api/auth/guest")
        tasks = client.get("/api/historico").get_json()["tasks"]
        examples = {t["url"] for t in tasks if t["is_example"]}
        assert examples == DEMO_URLS

    def test_task_payload_hides_internal_fields(self, client, container):
        task_id = demo_task_id(next(iter(DEMO_URLS)))
        task = client.get(f"/api/tarefa/{task_id}").get_json()["task"]
        for private in ("owner_id", "idempotency_key", "files_created"):
            assert private not in task
            assert private not in task.get("result", {})

    def test_example_can_be_downloaded(self, client):
        task_id = demo_task_id("https://en.wikipedia.org/wiki/Python_(programming_language)")
        body = client.get(f"/api/download/{task_id}/md").get_data(as_text=True)
        assert body.startswith("# Python (programming language)")
        assert "Python is a high-level" in body
