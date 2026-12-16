"""Arquivo de download (txt, md, json) montado a partir da tarefa salva no banco.

O download lia os arquivos gravados em ``outputs/`` no fim da pipeline. No
Render free o disco é apagado a cada deploy e a cada hibernação (15 min sem
acesso), então quase todo resumo antigo respondia "File not found on server".
Montar o arquivo a partir do banco faz o download valer enquanto a tarefa
existir, e nenhum caminho de arquivo vindo do banco é aberto.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any

from domain.entities import SummarizationTask, TaskStatus

EXPORT_FORMATS: dict[str, str] = {
    "txt": "text/plain; charset=utf-8",
    "md": "text/markdown; charset=utf-8",
    "json": "application/json; charset=utf-8",
}


@dataclass(frozen=True, slots=True)
class TaskExport:
    filename: str
    content: str
    mimetype: str


def build_task_export(task: SummarizationTask, fmt: str) -> TaskExport | None:
    """Arquivo de *task* no formato *fmt*, ou None se não há o que exportar."""
    if fmt not in EXPORT_FORMATS or task.status != TaskStatus.DONE or not task.summary:
        return None
    data = _export_data(task)
    render = {"txt": _render_txt, "md": _render_md, "json": _render_json}[fmt]
    return TaskExport(
        filename=f"resumo-{task.id[:8]}.{fmt}",
        content=render(data),
        mimetype=EXPORT_FORMATS[fmt],
    )


def _export_data(task: SummarizationTask) -> dict[str, Any]:
    stats = task.statistics or {}
    return {
        "title": stats.get("title") or "",
        "url": task.url,
        "language": stats.get("language") or "",
        "summary": task.summary or "",
        "method": task.method_used or stats.get("method_used") or task.method,
        "model": stats.get("model_used") or "",
        "provider": stats.get("provider") or "",
        "length": task.length,
        "created_at": task.created_at.isoformat(),
        "finished_at": task.finished_at.isoformat() if task.finished_at else None,
        "execution_time_s": round(task.execution_time or 0.0, 2),
        "words_original": stats.get("words_original"),
        "words_summary": stats.get("words_summary"),
        "compression_ratio": stats.get("compression_ratio"),
    }


def _ratio(data: dict[str, Any]) -> str:
    ratio = data["compression_ratio"]
    return f"{ratio:.1%}" if isinstance(ratio, (int, float)) else "—"


def _render_txt(data: dict[str, Any]) -> str:
    lines = ["RESUMO DO ARTIGO", "=" * 50, ""]
    if data["title"]:
        lines.append(f"Título: {data['title']}")
    lines += [
        f"URL: {data['url']}",
        f"Método: {data['method']}" + (f" ({data['model']})" if data["model"] else ""),
        f"Gerado em: {data['finished_at'] or data['created_at']}",
        "",
        "-" * 50,
        "",
        data["summary"],
        "",
        "-" * 50,
        f"Palavras no artigo: {data['words_original'] or '—'}",
        f"Palavras no resumo: {data['words_summary'] or '—'}",
        f"Taxa de compressão: {_ratio(data)}",
    ]
    return "\n".join(lines) + "\n"


def _md_cell(value: Any) -> str:
    # "|" quebraria a tabela; quebra de linha também.
    return str(value).replace("|", "\\|").replace("\n", " ")


def _render_md(data: dict[str, Any]) -> str:
    title = data["title"] or "Resumo do artigo"
    rows = [
        ("URL", data["url"]),
        ("Método", data["method"]),
        ("Modelo", data["model"] or "—"),
        ("Gerado em", data["finished_at"] or data["created_at"]),
        ("Palavras no artigo", data["words_original"] or "—"),
        ("Palavras no resumo", data["words_summary"] or "—"),
        ("Taxa de compressão", _ratio(data)),
    ]
    table = "\n".join(f"| {label} | {_md_cell(value)} |" for label, value in rows)
    return (
        f"# {_md_cell(title)}\n\n"
        f"## Resumo\n\n{data['summary']}\n\n"
        f"## Detalhes\n\n| Campo | Valor |\n|---|---|\n{table}\n"
    )


def _render_json(data: dict[str, Any]) -> str:
    return json.dumps(data, ensure_ascii=False, indent=2) + "\n"
