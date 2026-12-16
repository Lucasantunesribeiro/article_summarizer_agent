"""Extração de conteúdo: o texto corrido entra, ficha técnica e marcas de wiki saem."""

from __future__ import annotations

from bs4 import BeautifulSoup

from modules.web_scraper import WebScraper

# Recorte com a estrutura real de um artigo da Wikipédia.
WIKI_HTML = """
<html><head><title>Python (programming language) - Wikipedia</title></head><body>
<header class="mw-body-header"><h1 id="firstHeading">Python (programming language)</h1></header>
<div id="siteSub">From Wikipedia, the free encyclopedia</div>
<main><article>
  <div class="shortdescription">General-purpose programming language</div>
  <table class="infobox"><tr><th>Paradigm</th><td>Multi-paradigm</td></tr>
    <tr><th>Designed by</th><td>Guido van Rossum</td></tr></table>
  <p>Python is a high-level, general-purpose programming language that emphasizes
  code readability with the use of significant indentation.<sup class="reference">[1]</sup></p>
  <h2>History<span class="mw-editsection">[edit]</span></h2>
  <p>Python was conceived in the late 1980s by Guido van Rossum as a successor
  to the ABC programming language, and its first release appeared in 1991.</p>
  <p>As of December 2026<sup class="noprint asof-tag update">[update]</sup> the foundation
  supports several release lines of the language at the same time.</p>
  <div class="navbox">Topics WSGI ASGI History of Python Zen of Python</div>
  <div class="reflist"><ol class="references"><li>Reference one</li></ol></div>
</article></main>
</body></html>
"""


def test_wiki_noise_is_removed_from_article_text():
    data = WebScraper()._extract_content(BeautifulSoup(WIKI_HTML, "html.parser"), "https://x")
    content = data["content"]

    assert content.startswith("Python is a high-level")
    assert "first release appeared in 1991" in content
    for noise in (
        "Paradigm",
        "Multi-paradigm",
        "[1]",
        "[edit]",
        "Topics WSGI",
        "Reference one",
        "free encyclopedia",
        "History",
        "[update]",
    ):
        assert noise not in content, noise


def test_title_comes_from_h1_even_when_header_is_removed():
    """O <h1> mora no <header>, que a limpeza remove; o título não pode cair no <title>."""
    data = WebScraper()._extract_content(BeautifulSoup(WIKI_HTML, "html.parser"), "https://x")
    assert data["title"] == "Python (programming language)"
