"""
Page fetcher — retrieves HTML content from a validated URL.

Primary path: Crawl4AI (handles JS-rendered pages).
Fallback:  httpx + BeautifulSoup (always available, fast for static pages).

All limits (timeout, redirects, response size) are read from core.config.
"""

from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass, field
from typing import Any

from app.core.config import settings

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Internal result type (not part of the public PageEvidencePack)
# ---------------------------------------------------------------------------


@dataclass
class PageFetchResult:
    """Raw result from a page fetch."""

    final_url: str
    status_code: int | None = None
    content: str | None = None
    content_type: str | None = None
    headers: dict[str, str] = field(default_factory=dict)
    error: str | None = None
    elapsed_ms: float = 0.0


# ---------------------------------------------------------------------------
# Fetcher interface
# ---------------------------------------------------------------------------


class BaseFetcher:
    """Abstract base for page fetchers."""

    async def fetch(self, url: str) -> PageFetchResult:
        raise NotImplementedError


# ---------------------------------------------------------------------------
# Crawl4AI fetcher (primary)
# ---------------------------------------------------------------------------


class Crawl4AiFetcher(BaseFetcher):
    """Fetch pages using Crawl4AI (supports JavaScript rendering)."""

    async def fetch(self, url: str) -> PageFetchResult:
        try:
            from crawl4ai import AsyncWebCrawler, CacheMode, CrawlerRunConfig  # type: ignore[import-untyped]
        except ImportError:
            return PageFetchResult(
                final_url=url,
                error="Crawl4AI 未安装，无法使用 JS 渲染抓取",
            )

        config = CrawlerRunConfig(
            timeout=settings.FETCH_TIMEOUT_SECONDS * 1000,  # ms
            max_redirects=settings.MAX_REDIRECTS,
            cache_mode=CacheMode.BYPASS,
            word_count_threshold=settings.MAX_RESPONSE_SIZE_BYTES,
        )

        try:
            async with AsyncWebCrawler() as crawler:
                result = await crawler.arun(url=url, config=config)

                if not result.success:
                    return PageFetchResult(
                        final_url=result.url or url,
                        status_code=result.status_code,
                        error=result.error_message or "Crawl4AI 抓取失败",
                    )

                # Truncate content if it exceeds the limit
                content = result.html or ""
                if len(content.encode("utf-8")) > settings.MAX_RESPONSE_SIZE_BYTES:
                    content = _truncate_utf8(content, settings.MAX_RESPONSE_SIZE_BYTES)

                return PageFetchResult(
                    final_url=result.url or url,
                    status_code=result.status_code or 200,
                    content=content,
                    content_type=_extract_content_type(result.response_headers or {}),
                    headers=result.response_headers or {},
                )

        except asyncio.TimeoutError:
            return PageFetchResult(
                final_url=url,
                error=f"FETCH_TIMEOUT: 页面抓取超时 ({settings.FETCH_TIMEOUT_SECONDS}s)",
            )
        except Exception as exc:
            logger.exception("Crawl4AI fetch failed for %s", url)
            return PageFetchResult(
                final_url=url,
                error=f"FETCH_ERROR: {exc}",
            )


# ---------------------------------------------------------------------------
# Httpx fallback fetcher
# ---------------------------------------------------------------------------


class HttpxFetcher(BaseFetcher):
    """Fetch pages using httpx (fast, no JS rendering)."""

    async def fetch(self, url: str) -> PageFetchResult:
        import time

        start = time.monotonic()

        try:
            import httpx
        except ImportError:
            return PageFetchResult(
                final_url=url,
                error="httpx 未安装，无法抓取页面",
            )

        timeout = httpx.Timeout(
            timeout=settings.FETCH_TIMEOUT_SECONDS,
        )

        async with httpx.AsyncClient(
            timeout=timeout,
            headers={"User-Agent": settings.USER_AGENT},
            follow_redirects=True,
            max_redirects=settings.MAX_REDIRECTS,
        ) as client:
            try:
                response = await client.get(url)

                # Stream and enforce size limit
                content_bytes = await response.aread()
                if len(content_bytes) > settings.MAX_RESPONSE_SIZE_BYTES:
                    content_bytes = content_bytes[: settings.MAX_RESPONSE_SIZE_BYTES]

                # Attempt to decode
                content = _decode_content(content_bytes, response)

                elapsed = (time.monotonic() - start) * 1000

                return PageFetchResult(
                    final_url=str(response.url),
                    status_code=response.status_code,
                    content=content,
                    content_type=response.headers.get("content-type"),
                    headers=dict(response.headers),
                    elapsed_ms=elapsed,
                )

            except httpx.TimeoutException:
                return PageFetchResult(
                    final_url=url,
                    error=f"FETCH_TIMEOUT: 页面抓取超时 ({settings.FETCH_TIMEOUT_SECONDS}s)",
                )
            except httpx.TooManyRedirects:
                return PageFetchResult(
                    final_url=url,
                    error=f"FETCH_TOO_MANY_REDIRECTS: 重定向次数超过限制 ({settings.MAX_REDIRECTS})",
                )
            except Exception as exc:
                logger.exception("httpx fetch failed for %s", url)
                return PageFetchResult(
                    final_url=url,
                    error=f"FETCH_ERROR: {exc}",
                )


# ---------------------------------------------------------------------------
# Composite fetcher (tries Crawl4AI, falls back to httpx)
# ---------------------------------------------------------------------------


class PageFetcher(BaseFetcher):
    """
    Composite page fetcher.

    Tries Crawl4AI first (for JS-rendered pages), then falls back to httpx.
    """

    def __init__(self) -> None:
        self._crawl4ai = Crawl4AiFetcher()
        self._httpx = HttpxFetcher()

    async def fetch(self, url: str) -> PageFetchResult:
        # Try Crawl4AI first
        result = await self._crawl4ai.fetch(url)
        if result.content is not None and result.error is None:
            return result

        logger.info(
            "Crawl4AI unavailable or failed for %s, falling back to httpx", url
        )
        return await self._httpx.fetch(url)


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------


def _truncate_utf8(text: str, max_bytes: int) -> str:
    """Truncate a string to at most max_bytes when encoded as UTF-8."""
    encoded = text.encode("utf-8")
    if len(encoded) <= max_bytes:
        return text
    # Walk backwards to avoid splitting a multi-byte character
    truncated = encoded[:max_bytes]
    return truncated.decode("utf-8", errors="ignore")


def _decode_content(content_bytes: bytes, response: Any) -> str:
    """Decode response bytes to string, respecting Content-Type charset."""
    content_type = response.headers.get("content-type", "")
    charset = "utf-8"
    if "charset=" in content_type:
        charset = content_type.split("charset=")[-1].split(";")[0].strip()
    try:
        return content_bytes.decode(charset)
    except (UnicodeDecodeError, LookupError):
        return content_bytes.decode("utf-8", errors="replace")


def _extract_content_type(headers: dict[str, str]) -> str | None:
    """Extract content-type from a headers dict."""
    for key, value in headers.items():
        if key.lower() == "content-type":
            return value
    return None
