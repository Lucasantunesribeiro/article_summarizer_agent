"""Extração de conteúdo: o texto corrido entra, ficha técnica e marcas de wiki saem."""

from __future__ import annotations

from bs4 import BeautifulSoup

from modules.web_scraper import WebScraper

# Recorte com a estrutura real de um artigo da Wikipédia.
WIKI_HTML = """
<html><body>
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
    ):
        assert noise not in content, noise
