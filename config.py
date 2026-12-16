"""
Article Summarizer — Centralised Configuration
===============================================

All settings live here. Modules import from this module only.
Naming is English throughout; env-vars override defaults at startup.

Usage:
    from config import config
    timeout = config.scraping.timeout

    # Override via env:
    TIMEOUT_SCRAPING=60 python main.py
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from typing import Literal

# ---------------------------------------------------------------------------
# Sub-configurations
# ---------------------------------------------------------------------------


@dataclass
class ScrapingConfig:
    """HTTP content-fetching settings."""

    timeout: int = int(os.getenv("TIMEOUT_SCRAPING", "30"))
    max_retries: int = int(os.getenv("MAX_RETRIES_SCRAPING", "3"))
    retry_delay: float = 2.0
    backoff_factor: float = 2.0
    # Teto de espera entre tentativas e orçamento total (todas as tentativas +
    # esperas) de um fetch, em segundos.
    retry_max_delay: float = float(os.getenv("SCRAPING_RETRY_MAX_DELAY", "16"))
    total_timeout: float = float(os.getenv("SCRAPING_TOTAL_TIMEOUT", "90"))
    # Redirects são seguidos manualmente para revalidar SSRF a cada salto.
    max_redirects: int = int(os.getenv("SCRAPING_MAX_REDIRECTS", "5"))

    # Hard limit on response body to prevent memory exhaustion (bytes)
    max_content_bytes: int = 10 * 1024 * 1024  # 10 MB

    # SSRF: private / link-local / metadata CIDRs blocked before DNS lookup
    blocked_cidrs: list[str] = field(
        default_factory=lambda: [
            "0.0.0.0/8",  # "this network" (0.0.0.0 alcança o host local)
            "127.0.0.0/8",  # loopback
            "10.0.0.0/8",  # RFC-1918 private
            "172.16.0.0/12",  # RFC-1918 private
            "192.168.0.0/16",  # RFC-1918 private
            "169.254.0.0/16",  # link-local / EC2 metadata
            "100.64.0.0/10",  # CGNAT / shared address space
            "192.0.0.0/24",  # IETF protocol assignments
            "198.18.0.0/15",  # benchmarking
            "224.0.0.0/4",  # multicast
            "240.0.0.0/4",  # reservado / broadcast
            "::/128",  # IPv6 unspecified
            "64:ff9b::/96",  # NAT64 (pode mapear para IPv4 interno)
            "::1/128",  # IPv6 loopback
            "fc00::/7",  # IPv6 unique local
            "fe80::/10",  # IPv6 link-local
        ]
    )

    # Circuit breaker: how many failures before opening the circuit
    circuit_breaker_threshold: int = int(os.getenv("CIRCUIT_BREAKER_THRESHOLD", "3"))
    # Seconds the circuit stays OPEN before allowing a probe request
    circuit_breaker_timeout: int = int(os.getenv("CIRCUIT_BREAKER_TIMEOUT", "120"))

    headers: dict[str, str] = field(default_factory=dict)
    user_agents: list[str] = field(default_factory=list)

    def __post_init__(self) -> None:
        if not self.headers:
            self.headers = {
                "Accept": (
                    "text/html,application/xhtml+xml,application/xml;"
                    "q=0.9,image/avif,image/webp,image/apng,*/*;q=0.8"
                ),
                "Accept-Language": "en-US,en;q=0.9,pt-BR;q=0.8,pt;q=0.7",
                "Accept-Encoding": "gzip, deflate, br",
                "Connection": "keep-alive",
                "Upgrade-Insecure-Requests": "1",
                "Sec-Fetch-Dest": "document",
                "Sec-Fetch-Mode": "navigate",
                "Sec-Fetch-Site": "none",
                "Sec-Fetch-User": "?1",
                "Cache-Control": "max-age=0",
            }
        if not self.user_agents:
            self.user_agents = [
                (
                    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                    "AppleWebKit/537.36 (KHTML, like Gecko) "
                    "Chrome/131.0.0.0 Safari/537.36"
                ),
                (
                    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                    "AppleWebKit/537.36 (KHTML, like Gecko) "
                    "Chrome/131.0.0.0 Safari/537.36"
                ),
                (
                    "Mozilla/5.0 (X11; Linux x86_64) "
                    "AppleWebKit/537.36 (KHTML, like Gecko) "
                    "Chrome/131.0.0.0 Safari/537.36"
                ),
                (
                    "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:132.0) "
                    "Gecko/20100101 Firefox/132.0"
                ),
            ]


@dataclass
class ProcessingConfig:
    """Text cleaning and tokenisation settings."""

    min_paragraph_length: int = 50
    min_sentence_length: int = 10
    max_sentence_length: int = 500
    remove_short_paragraphs: bool = True
    preserve_structure: bool = True
    language_detection: bool = True


@dataclass
class SummarizationConfig:
    """Summary generation settings."""

    # "extractive" always works offline; "generative" requires GEMINI_API_KEY.
    method: Literal["extractive", "generative"] = os.getenv("SUMMARIZATION_METHOD", "extractive")  # type: ignore[assignment]

    summary_length: Literal["short", "medium", "long"] = os.getenv("SUMMARY_LENGTH", "medium")  # type: ignore[assignment]

    # Extractive: sentences per length
    extractive_sentences: dict[str, int] = field(
        default_factory=lambda: {"short": 3, "medium": 5, "long": 8}
    )

    # Generative (Gemini): token budget
    max_tokens: int = 1024
    temperature: float = 0.7

    # If generative fails, fall back to extractive automatically
    use_fallback: bool = True


@dataclass
class GeminiConfig:
    """Google Gemini API settings.

    Model IDs follow the google-genai SDK naming convention.
    Verify the latest stable IDs at:
      https://ai.google.dev/gemini-api/docs/models
    """

    api_key: str = field(default_factory=lambda: os.getenv("GEMINI_API_KEY", ""))

    # Modelo estável, rápido e com plano gratuito (sem data de desligamento
    # anunciada em dez/2026). O antigo gemini-2.5-flash-preview-05-20 foi
    # desligado em 18/11/2025, e gemini-2.5-flash já redireciona para este.
    model_id: str = field(
        default_factory=lambda: os.getenv("GEMINI_MODEL_ID", "gemini-3.5-flash-lite")
    )

    # Inclui tokens de raciocínio dos modelos que "pensam" antes de responder.
    max_output_tokens: int = int(os.getenv("GEMINI_MAX_OUTPUT_TOKENS", "2048"))
    temperature: float = 0.7

    # Truncate input to avoid large bills (characters, not tokens)
    max_input_chars: int = 30_000

    # Timeout por requisição (segundos)
    timeout: int = int(os.getenv("GEMINI_TIMEOUT", "30"))

    # Retry de erros transitórios (timeout, 429, 5xx)
    max_attempts: int = int(os.getenv("GEMINI_MAX_ATTEMPTS", "3"))
    retry_base_delay: float = float(os.getenv("GEMINI_RETRY_BASE_DELAY", "1"))
    retry_max_delay: float = float(os.getenv("GEMINI_RETRY_MAX_DELAY", "20"))
    # Orçamento total (tentativas + esperas) de uma sumarização, em segundos
    total_timeout: float = float(os.getenv("GEMINI_TOTAL_TIMEOUT", "90"))

    # Validação da saída: resumo maior que isso é rejeitado
    max_summary_chars: int = int(os.getenv("GEMINI_MAX_SUMMARY_CHARS", "4000"))


@dataclass
class OutputConfig:
    """File output and cache settings."""

    formats: list[str] = field(default_factory=lambda: ["txt", "md", "json"])
    include_metadata: bool = True
    include_statistics: bool = True
    output_dir: str = os.getenv("OUTPUT_DIR", "outputs")

    cache_enabled: bool = os.getenv("CACHE_ENABLED", "true").lower() == "true"
    cache_dir: str = ".cache"
    # Cache TTL in seconds (default 24 h)
    cache_ttl: int = int(os.getenv("CACHE_TTL", "86400"))


@dataclass
class LoggingConfig:
    """Logging settings."""

    level: Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"] = os.getenv("LOG_LEVEL", "INFO")  # type: ignore[assignment]
    format: str = "%(asctime)s - %(name)s - %(levelname)s - %(message)s"
    file_enabled: bool = True
    log_file: str = "summarizer.log"
    console_enabled: bool = True


@dataclass
class ModelConfig:
    """Legacy HuggingFace model settings (kept for extractive fallback)."""

    model_name: str = os.getenv("HF_MODEL_NAME", "facebook/bart-large-cnn")
    device: Literal["auto", "cpu", "cuda", "mps"] = os.getenv("HF_DEVICE", "auto")  # type: ignore[assignment]
    cache_dir: str = ".model_cache"
    load_in_8bit: bool = False


# ---------------------------------------------------------------------------
# Rate-limiting config (used by app.py)
# ---------------------------------------------------------------------------


@dataclass
class UploadConfig:
    """Upload de PDF/DOCX/TXT em /api/sumarizar-arquivo."""

    max_bytes: int = max(1, int(os.getenv("UPLOAD_MAX_MB", "10"))) * 1024 * 1024


@dataclass
class RateLimitConfig:
    """Simple per-IP rate-limit settings for the Flask API."""

    # Max requests per window per IP
    max_requests: int = int(os.getenv("RATE_LIMIT_MAX", "10"))
    # Window length in seconds
    window_seconds: int = int(os.getenv("RATE_LIMIT_WINDOW", "60"))
    auth_max_requests: int = int(os.getenv("AUTH_RATE_LIMIT_MAX", "5"))
    auth_window_seconds: int = int(os.getenv("AUTH_RATE_LIMIT_WINDOW", "300"))
    polling_max_requests: int = int(os.getenv("POLL_RATE_LIMIT_MAX", "60"))
    polling_window_seconds: int = int(os.getenv("POLL_RATE_LIMIT_WINDOW", "60"))
    admin_max_requests: int = int(os.getenv("ADMIN_RATE_LIMIT_MAX", "10"))
    admin_window_seconds: int = int(os.getenv("ADMIN_RATE_LIMIT_WINDOW", "300"))


@dataclass
class AuthConfig:
    """Authentication and authorisation settings."""

    seed_admin_username: str = os.getenv("ADMIN_USER", "admin")
    seed_admin_password: str = os.getenv("ADMIN_PASSWORD", "")
    jwt_expires_hours: int = int(os.getenv("JWT_EXPIRES_HOURS", "24"))
    jwt_cookie_csrf_protect: bool = os.getenv("JWT_COOKIE_CSRF_PROTECT", "true").lower() == "true"
    jwt_cookie_secure: bool = os.getenv("FLASK_DEBUG", "false").lower() != "true"


# ---------------------------------------------------------------------------
# Main Config class
# ---------------------------------------------------------------------------


class Config:
    """Aggregated configuration singleton.

    Import as:
        from config import config
    """

    def __init__(self) -> None:
        self.scraping = ScrapingConfig()
        self.processing = ProcessingConfig()
        self.summarization = SummarizationConfig()
        self.gemini = GeminiConfig()
        self.output = OutputConfig()
        self.logging = LoggingConfig()
        self.model = ModelConfig()
        self.rate_limit = RateLimitConfig()
        self.auth = AuthConfig()
        self.upload = UploadConfig()

    def update_from_args(self, args: object) -> None:
        """Apply CLI argument overrides (argparse namespace)."""
        if getattr(args, "method", None):
            self.summarization.method = args.method  # type: ignore[attr-defined]
        if getattr(args, "length", None):
            self.summarization.summary_length = args.length  # type: ignore[attr-defined]
        if getattr(args, "output_dir", None):
            self.output.output_dir = args.output_dir  # type: ignore[attr-defined]


# Singleton
config = Config()


# ---------------------------------------------------------------------------
# Module-level constants (imported directly by modules)
# ---------------------------------------------------------------------------

# CSS selectors for main article content — tried in order until one works
CONTENT_SELECTORS: list[str] = [
    "article",
    '[role="main"]',
    "main",
    ".post-content",
    ".article-content",
    ".entry-content",
    ".content",
    ".post-body",
    ".article-body",
    ".story-body",
    ".text",
    '[itemprop="articleBody"]',
    ".articleBody",
    ".article__body",
    ".article__content",
    ".post__content",
    ".post__body",
    "[data-testid='article-content']",
    "[data-content='article']",
    ".entry",
    ".single-content",
    ".content-node",
    "#content",
    "#main-content",
    ".main-content",
]

# Elements to strip before extracting text
UNWANTED_SELECTORS: list[str] = [
    "nav",
    "header",
    "footer",
    "aside",
    ".nav",
    ".header",
    ".footer",
    ".sidebar",
    ".advertisement",
    ".ads",
    ".ad",
    ".publicity",
    ".social-share",
    ".share-buttons",
    ".social-links",
    ".comments",
    ".comment",
    ".comment-section",
    ".related-articles",
    ".related-posts",
    ".more-stories",
    "script",
    "style",
    "noscript",
    "iframe",
    ".cookie-notice",
    ".cookie-banner",
    ".newsletter-signup",
    ".newsletter-popup",
    ".modal",
    ".popup",
    # Blocos que não são texto corrido: fichas técnicas, caixas de navegação,
    # marcas de referência e links de edição (padrão MediaWiki/Wikipédia,
    # comuns também em outros wikis). Sem isso o resumo extrativo começava
    # pela ficha técnica ("Paradigm Multi-paradigm ...") e trazia "[ 1 ]".
    "table.infobox",
    ".infobox",
    ".navbox",
    ".vertical-navbox",
    ".navbar",
    ".hatnote",
    ".shortdescription",
    "#siteSub",
    "#contentSub",
    ".mw-jump-link",
    ".mw-editsection",
    "#toc",
    ".toc",
    "sup.reference",
    ".reflist",
    ".references",
    ".mw-references-wrap",
    ".catlinks",
    ".printfooter",
    "figcaption",
    ".thumbcaption",
    # Marcas de manutenção ("[update]", "[citation needed]") que o próprio
    # wiki esconde na impressão.
    ".noprint",
]

# Supported ISO 639-1 language codes
SUPPORTED_LANGUAGES: list[str] = [
    "en",
    "es",
    "fr",
    "de",
    "it",
    "pt",
    "ru",
    "zh",
    "ja",
    "ko",
]

DEFAULT_LANGUAGE: str = "en"

# Output format → MIME type
SUPPORTED_FORMATS: dict[str, str] = {
    "txt": "text/plain",
    "md": "text/markdown",
    "json": "application/json",
}
