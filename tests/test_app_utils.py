"""Utility tests for API helpers and shared infrastructure."""

from __future__ import annotations

from modules.rate_limiter import InMemoryRateLimiter
from presentation.blueprints.api import _normalise_url


class TestNormaliseUrl:
    def test_adds_https_to_bare_domain(self):
        assert _normalise_url("example.com") == "https://example.com"

    def test_strips_www_from_bare_input(self):
        assert _normalise_url("www.example.com") == "https://example.com"

    def test_preserves_existing_scheme(self):
        assert _normalise_url("https://www.example.com") == "https://www.example.com"

    def test_trims_whitespace(self):
        assert _normalise_url("  example.com/path  ") == "https://example.com/path"


class TestRateLimit:
    def test_first_request_allowed(self):
        limiter = InMemoryRateLimiter(max_requests=2, window_seconds=60)
        assert limiter.is_allowed("10.0.0.1") is True

    def test_exceeds_limit_returns_false(self):
        limiter = InMemoryRateLimiter(max_requests=2, window_seconds=60)
        ip = "10.0.0.2"
        assert limiter.is_allowed(ip) is True
        assert limiter.is_allowed(ip) is True
        assert limiter.is_allowed(ip) is False
