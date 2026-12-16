"""Upload de PDF/DOCX/TXT: extração, limites e endpoint /api/sumarizar-arquivo."""

from __future__ import annotations

import io
import zipfile

import pytest

from modules import document_extractor
from modules.document_extractor import DocumentError, extract_document

TEXTO = (
    "A fotossíntese converte luz em energia química nas plantas. "
    "Ela ocorre nos cloroplastos e libera oxigênio para a atmosfera. "
    "Sem esse processo, a maior parte da vida na Terra não existiria. "
) * 3


def _pdf_com_texto(texto: str, paginas: int = 1) -> bytes:
    """PDF mínimo com texto selecionável (fonte Helvetica embutida no leitor)."""
    objetos: list[bytes] = []
    kids = " ".join(f"{3 + 2 * i} 0 R" for i in range(paginas))
    objetos.append(b"<< /Type /Catalog /Pages 2 0 R >>")
    objetos.append(f"<< /Type /Pages /Kids [{kids}] /Count {paginas} >>".encode())
    fonte_id = 3 + 2 * paginas
    for i in range(paginas):
        stream = f"BT /F1 10 Tf 20 700 Td ({texto}) Tj ET".encode("latin-1")
        objetos.append(
            f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
            f"/Resources << /Font << /F1 {fonte_id} 0 R >> >> /Contents {4 + 2 * i} 0 R >>".encode()
        )
        objetos.append(
            b"<< /Length " + str(len(stream)).encode() + b" >>\nstream\n" + stream + b"\nendstream"
        )
    objetos.append(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>")

    saida = io.BytesIO()
    saida.write(b"%PDF-1.4\n")
    offsets = []
    for numero, corpo in enumerate(objetos, start=1):
        offsets.append(saida.tell())
        saida.write(f"{numero} 0 obj\n".encode() + corpo + b"\nendobj\n")
    xref = saida.tell()
    saida.write(f"xref\n0 {len(objetos) + 1}\n0000000000 65535 f \n".encode())
    for offset in offsets:
        saida.write(f"{offset:010d} 00000 n \n".encode())
    saida.write(
        f"trailer\n<< /Size {len(objetos) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF".encode()
    )
    return saida.getvalue()


def _docx_com_texto(texto: str) -> bytes:
    import docx

    documento = docx.Document()
    documento.core_properties.title = "Fotossíntese"
    documento.add_paragraph(texto)
    saida = io.BytesIO()
    documento.save(saida)
    return saida.getvalue()


class TestExtracao:
    def test_pdf_com_texto(self):
        resultado = extract_document(_pdf_com_texto("Texto de teste do PDF " * 10), "artigo.pdf")
        assert "Texto de teste do PDF" in resultado["content"]
        assert resultado["title"] == "artigo"

    def test_pdf_acima_do_limite_de_paginas(self, monkeypatch):
        monkeypatch.setattr(document_extractor, "MAX_PDF_PAGES", 1)
        with pytest.raises(DocumentError, match="2 páginas"):
            extract_document(_pdf_com_texto("abc " * 40, paginas=2), "longo.pdf")

    def test_pdf_corrompido(self):
        with pytest.raises(DocumentError, match="corrompido"):
            extract_document(b"%PDF-1.4\nlixo sem estrutura", "ruim.pdf")

    def test_docx_com_texto_e_titulo(self):
        resultado = extract_document(_docx_com_texto(TEXTO), "qualquer.docx")
        assert "cloroplastos" in resultado["content"]
        assert resultado["title"] == "Fotossíntese"

    def test_docx_zip_bomb_recusado(self, monkeypatch):
        monkeypatch.setattr(document_extractor, "MAX_DOCX_UNCOMPRESSED_BYTES", 1024)
        with pytest.raises(DocumentError, match="grande demais"):
            extract_document(_docx_com_texto(TEXTO), "bomba.docx")

    def test_zip_que_nao_e_docx(self):
        saida = io.BytesIO()
        with zipfile.ZipFile(saida, "w") as arquivo:
            arquivo.writestr("foto.jpg", b"x" * 10)
        with pytest.raises(DocumentError, match="Formato não suportado"):
            extract_document(saida.getvalue(), "disfarce.docx")

    def test_txt_em_utf8(self):
        resultado = extract_document(TEXTO.encode("utf-8"), "notas.txt")
        assert resultado["content"].startswith("A fotossíntese")

    def test_formato_desconhecido(self):
        with pytest.raises(DocumentError, match="Formato não suportado"):
            extract_document(b"\x89PNG\r\n\x1a\n...", "imagem.png")

    def test_arquivo_vazio(self):
        with pytest.raises(DocumentError, match="vazio"):
            extract_document(b"", "nada.txt")

    def test_texto_longo_e_cortado(self, monkeypatch):
        monkeypatch.setattr(document_extractor, "MAX_TEXT_CHARS", 50)
        resultado = extract_document(TEXTO.encode("utf-8"), "longo.txt")
        assert len(resultado["content"]) == 50
        assert resultado["truncated"] is True


class TestEndpoint:
    @pytest.fixture
    def eventos(self, app_instance, monkeypatch):
        capturados = []
        bus = app_instance.extensions["container"].submit_task_handler._event_bus
        monkeypatch.setattr(bus, "publish", capturados.append)
        return capturados

    def _enviar(self, client, conteudo: bytes, nome: str, **campos):
        dados = {"arquivo": (io.BytesIO(conteudo), nome), **campos}
        return client.post("/api/sumarizar-arquivo", data=dados, content_type="multipart/form-data")

    def test_docx_cria_tarefa_com_texto_no_evento(self, client, container, eventos):
        resposta = self._enviar(client, _docx_com_texto(TEXTO), "artigo.docx", method="extractive")

        assert resposta.status_code == 200
        task_id = resposta.get_json()["task_id"]
        tarefa = container.task_repository.get(task_id)
        assert tarefa.url == "arquivo://artigo.docx"
        assert "cloroplastos" in eventos[0].payload["document"]["content"]

    def test_texto_do_arquivo_nao_vai_para_a_outbox(self, client, container, eventos):
        from database import session_scope
        from models import OutboxEntry

        self._enviar(client, TEXTO.encode("utf-8"), "notas.txt")

        with session_scope() as session:
            payloads = [row.payload for row in session.query(OutboxEntry).all()]
        assert payloads
        assert all("document" not in p and "cloroplastos" not in str(p) for p in payloads)

    def test_sem_arquivo_400(self, client):
        resposta = client.post(
            "/api/sumarizar-arquivo", data={}, content_type="multipart/form-data"
        )
        assert resposta.status_code == 400

    def test_formato_invalido_400_com_mensagem(self, client):
        resposta = self._enviar(client, b"\x89PNG\r\n\x1a\n...", "foto.png")
        assert resposta.status_code == 400
        assert "PDF, DOCX ou TXT" in resposta.get_json()["error"]

    def test_pouco_texto_400(self, client):
        resposta = self._enviar(client, b"curto demais", "nota.txt")
        assert resposta.status_code == 400

    def test_metodo_invalido_400(self, client):
        resposta = self._enviar(client, TEXTO.encode(), "nota.txt", method="magico")
        assert resposta.status_code == 400

    def test_arquivo_acima_do_limite_413(self, app_instance, client):
        app_instance.config["MAX_CONTENT_LENGTH"] = 1024
        resposta = self._enviar(client, b"a" * 4096, "grande.txt")
        assert resposta.status_code == 413
        assert "grande demais" in resposta.get_json()["error"]


class TestPipelineComDocumento:
    def test_usa_o_texto_enviado_sem_baixar_nada(self, tmp_path):
        from infrastructure.pipeline import ArticlePipelineRunner
        from modules.cache import FilesystemCacheBackend

        class ScraperProibido:
            def scrape_article(self, url):
                raise AssertionError("upload não deve acessar a rede")

        runner = ArticlePipelineRunner(
            FilesystemCacheBackend(cache_dir=str(tmp_path)), web_scraper=ScraperProibido()
        )
        documento = extract_document(TEXTO.encode("utf-8"), "notas.txt")
        resultado = runner.run("arquivo://notas.txt", method="extractive", document=documento)

        assert resultado["success"] is True, resultado.get("error")
        assert resultado["statistics"]["title"] == "notas"
