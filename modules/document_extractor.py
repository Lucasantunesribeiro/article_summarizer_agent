"""Extração de texto de PDF, DOCX e TXT.

Usado em dois caminhos: o scraper (arquivo baixado por URL) e o upload
(``POST /api/sumarizar-arquivo``). Os dois recebem bytes de fora, então os
limites ficam aqui, num lugar só:

- PDF com mais de ``MAX_PDF_PAGES`` páginas é recusado (parser lento demais
  no plano gratuito);
- DOCX é um zip: a soma dos tamanhos descompactados passa por
  ``MAX_DOCX_UNCOMPRESSED_BYTES`` antes de abrir, contra zip bomb;
- o texto final é cortado em ``MAX_TEXT_CHARS``.

Erro que a pessoa pode resolver vira ``DocumentError`` com mensagem em
português; a API devolve essa mensagem como está.
"""

from __future__ import annotations

import io
import logging
import zipfile
from pathlib import PurePath

import chardet

logger = logging.getLogger(__name__)

MAX_PDF_PAGES = 300
MAX_DOCX_UNCOMPRESSED_BYTES = 50 * 1024 * 1024
MAX_TEXT_CHARS = 400_000

SUPPORTED_EXTENSIONS = (".pdf", ".docx", ".txt", ".md")


class DocumentError(ValueError):
    """Arquivo que não dá para ler; a mensagem pode ir para a pessoa."""


def detect_kind(data: bytes, filename: str) -> str | None:
    """Tipo do arquivo pelo conteúdo, com a extensão só para texto puro."""
    if data.startswith(b"%PDF-"):
        return "pdf"
    if data.startswith(b"PK\x03\x04"):
        return "docx"
    if PurePath(filename.lower()).suffix in (".txt", ".md") and b"\x00" not in data[:4096]:
        return "txt"
    return None


def extract_document(data: bytes, filename: str) -> dict:
    """Extrai o texto de um arquivo enviado pela pessoa."""
    if not data:
        raise DocumentError("O arquivo está vazio.")
    kind = detect_kind(data, filename)
    title = PurePath(filename).stem or "Documento"
    if kind == "pdf":
        return extract_pdf(data, title)
    if kind == "docx":
        return extract_docx(data, title)
    if kind == "txt":
        return extract_txt(data, title)
    raise DocumentError("Formato não suportado. Envie um arquivo PDF, DOCX ou TXT.")


def extract_pdf(data: bytes, fallback_title: str) -> dict:
    """pypdf primeiro; pdfplumber se o texto vier ralo (layout em colunas)."""
    try:
        import pypdf  # noqa: PLC0415

        reader = pypdf.PdfReader(io.BytesIO(data))
        num_pages = len(reader.pages)
    except Exception as exc:
        logger.warning("PDF ilegível: %s", exc)
        raise DocumentError("Não foi possível ler o PDF: o arquivo parece corrompido.") from exc

    if num_pages > MAX_PDF_PAGES:
        raise DocumentError(
            f"O PDF tem {num_pages} páginas; o limite é {MAX_PDF_PAGES}. "
            "Envie só o trecho que quer resumir."
        )

    pages_text: list[str] = []
    try:
        for page in reader.pages:
            text = page.extract_text() or ""
            if text.strip():
                pages_text.append(text)
    except Exception as exc:
        logger.warning("pypdf falhou ao extrair texto: %s", exc)
        pages_text = []
    content = "\n\n".join(pages_text).strip()
    method = "pdf_pypdf"

    if len(content) < 100 and num_pages > 0:
        logger.info("pypdf extraiu pouco texto (%d caracteres); tentando pdfplumber", len(content))
        content = _pdfplumber_text(data)
        method = "pdf_pdfplumber"

    if not content:
        raise DocumentError(
            f"O PDF tem {num_pages} página(s), mas nenhum texto selecionável. "
            "Provavelmente é um documento digitalizado (imagem). "
            "Envie um PDF com texto ou copie o conteúdo para um arquivo .txt."
        )

    meta = reader.metadata or {}
    title = (meta.get("/Title") or "").strip() or fallback_title
    author = (meta.get("/Author") or "").strip() or "Unknown Author"
    return _result(content, title, author, method)


def _pdfplumber_text(data: bytes) -> str:
    try:
        import pdfplumber  # noqa: PLC0415

        with pdfplumber.open(io.BytesIO(data)) as pdf:
            pages = [page.extract_text() or "" for page in pdf.pages[:MAX_PDF_PAGES]]
        return "\n\n".join(text for text in pages if text.strip()).strip()
    except Exception as exc:
        logger.debug("pdfplumber falhou: %s", exc)
        return ""


def extract_docx(data: bytes, fallback_title: str) -> dict:
    _check_docx_archive(data)
    try:
        import docx  # noqa: PLC0415

        document = docx.Document(io.BytesIO(data))
    except Exception as exc:
        logger.warning("DOCX ilegível: %s", exc)
        raise DocumentError("Não foi possível ler o DOCX: o arquivo parece corrompido.") from exc

    paragraphs = [p.text for p in document.paragraphs if p.text.strip()]
    content = "\n\n".join(paragraphs).strip()
    if not content:
        raise DocumentError("O DOCX não tem texto para resumir.")

    props = document.core_properties
    title = (props.title or "").strip() or fallback_title
    author = (props.author or "").strip() or "Unknown Author"
    return _result(content, title, author, "docx_python_docx")


def _check_docx_archive(data: bytes) -> None:
    """Confere o zip antes de abrir: precisa ser um .docx e caber descompactado."""
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            entries = archive.infolist()
    except zipfile.BadZipFile as exc:
        raise DocumentError("Não foi possível ler o DOCX: o arquivo parece corrompido.") from exc

    if not any(entry.filename == "word/document.xml" for entry in entries):
        raise DocumentError("Formato não suportado. Envie um arquivo PDF, DOCX ou TXT.")
    uncompressed = sum(entry.file_size for entry in entries)
    if uncompressed > MAX_DOCX_UNCOMPRESSED_BYTES:
        raise DocumentError("O DOCX é grande demais depois de descompactado.")


def extract_txt(data: bytes, fallback_title: str) -> dict:
    detected = chardet.detect(data[:4096])
    encoding = "utf-8"
    if detected and detected.get("encoding") and detected.get("confidence", 0) > 0.6:
        encoding = detected["encoding"]
    try:
        content = data.decode(encoding, errors="replace").strip()
    except LookupError:
        content = data.decode("utf-8", errors="replace").strip()
    if not content:
        raise DocumentError("O arquivo de texto está vazio.")
    return _result(content, fallback_title, "Unknown Author", "txt_raw")


def _result(content: str, title: str, author: str, method: str) -> dict:
    truncated = len(content) > MAX_TEXT_CHARS
    if truncated:
        content = content[:MAX_TEXT_CHARS]
    return {
        "title": title,
        "author": author,
        "publish_date": "Unknown Date",
        "description": "",
        "content": content,
        "word_count": len(content.split()),
        "extraction_method": method,
        "truncated": truncated,
    }
