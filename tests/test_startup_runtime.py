"""Tests for lazy web startup and Render bootstrap scripts."""

from __future__ import annotations

from pathlib import Path

from infrastructure.container import build_runtime_container

ROOT = Path(__file__).resolve().parents[1]


class TestLazyWebStartup:
    def test_create_app_does_not_initialize_pipeline(self, monkeypatch):
        import infrastructure.pipeline as pipeline_module
        from presentation.app_factory import create_app

        build_runtime_container.cache_clear()

        def fail_pipeline_init(self, cache_backend=None):
            raise AssertionError("ArticlePipelineRunner should not initialize during app startup")

        monkeypatch.setattr(pipeline_module.ArticlePipelineRunner, "__init__", fail_pipeline_init)

        app = create_app()

        assert app.extensions["container"].pipeline_runner.get_initialized_runner() is None
        build_runtime_container.cache_clear()

    def test_status_endpoint_works_before_pipeline_init(self, client, container):
        assert container.pipeline_runner.get_initialized_runner() is None

        response = client.get("/api/status")

        assert response.status_code == 200
        payload = response.get_json()
        assert payload["success"] is True
        assert payload["status"]["storage_info"]["output_directory"]
        assert container.pipeline_runner.get_initialized_runner() is None


class TestRenderBootstrapScripts:
    def test_render_build_provisions_required_nltk_data(self):
        build_script = (ROOT / "render-build.sh").read_text(encoding="utf-8")

        assert "python -m nltk.downloader" in build_script
        for resource in ("punkt", "punkt_tab", "stopwords", "wordnet"):
            assert resource in build_script

    def test_render_start_exports_nltk_data(self):
        start_script = (ROOT / "render-start.sh").read_text(encoding="utf-8")

        assert "export NLTK_DATA=" in start_script
