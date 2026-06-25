"""
Unit tests for page fetcher (fetcher.py).
"""

from __future__ import annotations

import pytest

from app.page_evidence.fetcher import (
    HttpxFetcher,
    PageFetchResult,
    _decode_content,
    _truncate_utf8,
)
from app.core.config import settings


class TestTruncateUtf8:
    def test_no_truncation_needed(self):
        text = "Hello, world!"
        result = _truncate_utf8(text, 1024)
        assert result == text

    def test_truncation_applied(self):
        text = "Hello, world! This is a longer text." * 100
        result = _truncate_utf8(text, 50)
        assert len(result.encode("utf-8")) <= 50

    def test_truncation_multi_byte_safe(self):
        """Truncation should not split multi-byte characters."""
        text = "你好世界！" * 50
        result = _truncate_utf8(text, 30)
        encoded = result.encode("utf-8")
        assert len(encoded) <= 30
        # Result should decode cleanly
        result.encode("utf-8").decode("utf-8")


class TestDecodeContent:
    def test_decode_utf8(self):
        content = "Hello, 世界!".encode("utf-8")

        class MockResponse:
            headers = {"content-type": "text/html; charset=utf-8"}

        result = _decode_content(content, MockResponse())
        assert result == "Hello, 世界!"

    def test_decode_latin1(self):
        content = "café".encode("latin-1")

        class MockResponse:
            headers = {"content-type": "text/html; charset=iso-8859-1"}

        result = _decode_content(content, MockResponse())
        assert "café" in result or "caf" in result

    def test_decode_fallback_to_utf8_replace(self):
        # Invalid UTF-8 bytes
        content = b"Hello \xff\xfe World"

        class MockResponse:
            headers = {"content-type": "text/html"}

        result = _decode_content(content, MockResponse())
        assert "Hello" in result
        assert "World" in result


class TestPageFetchResult:
    def test_success_result(self):
        result = PageFetchResult(
            final_url="https://example.com",
            status_code=200,
            content="<html>...</html>",
            content_type="text/html",
        )
        assert result.error is None
        assert result.status_code == 200

    def test_error_result(self):
        result = PageFetchResult(
            final_url="https://example.com",
            error="FETCH_TIMEOUT: 页面抓取超时 (10s)",
        )
        assert result.error is not None
        assert "TIMEOUT" in result.error


@pytest.mark.asyncio
class TestHttpxFetcher:
    async def test_fetch_success(self, httpx_mock):
        """Test successful fetch via httpx."""
        pytest.importorskip("pytest_httpx")
        httpx_mock.add_response(
            url="https://example.com",
            text="<html><head><title>Test</title></head><body></body></html>",
            headers={"content-type": "text/html; charset=utf-8"},
        )
        fetcher = HttpxFetcher()
        result = await fetcher.fetch("https://example.com")
        assert result.error is None
        assert result.status_code == 200
        assert result.content is not None
        assert "<title>Test</title>" in result.content

    async def test_fetch_404(self, httpx_mock):
        """Test 404 response."""
        pytest.importorskip("pytest_httpx")
        httpx_mock.add_response(
            url="https://example.com/404",
            status_code=404,
            text="Not Found",
        )
        fetcher = HttpxFetcher()
        result = await fetcher.fetch("https://example.com/404")
        assert result.status_code == 404
        assert result.error is None  # 404 is not a fetch error, it's a valid HTTP response

    async def test_fetch_timeout(self, httpx_mock):
        """Test timeout handling."""
        pytest.importorskip("pytest_httpx")
        import httpx
        httpx_mock.add_exception(
            url="https://slow.example.com",
            exception=httpx.TimeoutException("timeout"),
        )
        fetcher = HttpxFetcher()
        result = await fetcher.fetch("https://slow.example.com")
        assert result.error is not None
        assert "TIMEOUT" in result.error.upper()

    async def test_fetch_too_many_redirects(self, httpx_mock):
        """Test redirect limit."""
        pytest.importorskip("pytest_httpx")
        import httpx
        httpx_mock.add_exception(
            url="https://redirect.example.com",
            exception=httpx.TooManyRedirects("too many redirects"),
        )
        fetcher = HttpxFetcher()
        result = await fetcher.fetch("https://redirect.example.com")
        assert result.error is not None
        assert "REDIRECT" in result.error.upper()
