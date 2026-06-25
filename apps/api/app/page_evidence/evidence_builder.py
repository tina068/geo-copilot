"""
Evidence Builder — orchestrates the full page evidence pipeline.

Flow:
    1. validate_url()        → SafeURLResult
    2. If safe: fetch()      → PageFetchResult
    3. If fetched: parse()   → dict of extracted fields
    4. robots / llms / sitemap checks (best-effort)
    5. Aggregate into PageEvidencePack

All facts come from real scraping. No LLM. No fabrication.
"""

from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timezone

from app.core.config import settings
from app.page_evidence.fetcher import PageFetcher
from app.page_evidence.parser import HtmlParser
from app.page_evidence.robots import (
    check_llms_txt,
    check_robots_txt,
    check_sitemap,
)
from app.page_evidence.safety import validate_url
from app.page_evidence.schemas import (
    ErrorInfo,
    Headings,
    LinksInfo,
    LlmsTxtInfo,
    PageEvidencePack,
    RobotsInfo,
    SitemapInfo,
)

logger = logging.getLogger(__name__)


class EvidenceBuilder:
    """
    Build a PageEvidencePack for a given raw URL.

    Usage::

        builder = EvidenceBuilder()
        pack = await builder.build("https://example.com/product")
    """

    def __init__(self) -> None:
        self._fetcher = PageFetcher()

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    async def build(self, raw_url: str) -> PageEvidencePack:
        """
        Execute the full evidence-gathering pipeline for *raw_url*.

        Returns a PageEvidencePack even when errors occur — callers should
        inspect ``pack.safe`` and ``pack.errors`` to decide how to proceed.
        """
        errors: list[ErrorInfo] = []
        fetched_at: datetime | None = None

        # ---- Step 1: safety validation ----
        safety = validate_url(raw_url)
        if not safety.is_safe:
            errors.append(
                ErrorInfo(
                    code="SSRF_BLOCKED",
                    message=safety.error or "URL 安全校验未通过",
                )
            )
            return self._empty_pack(raw_url, safety.normalized_url, errors)

        normalized_url = safety.normalized_url

        # ---- Step 2: fetch ----
        fetch_result = await self._fetcher.fetch(normalized_url)
        fetched_at = datetime.now(timezone.utc)

        if fetch_result.error:
            # Map fetch errors to error codes
            error_code = "FETCH_ERROR"
            if "TIMEOUT" in fetch_result.error:
                error_code = "FETCH_TIMEOUT"
            elif "TOO_MANY_REDIRECTS" in fetch_result.error:
                error_code = "FETCH_TOO_MANY_REDIRECTS"

            errors.append(ErrorInfo(code=error_code, message=fetch_result.error))

            # For fetch errors, we still try robots/llms/sitemap (best-effort)
            # but we can't parse the page itself
            pack = self._empty_pack(raw_url, normalized_url, errors)
            pack.fetched_at = fetched_at
            pack.status_code = fetch_result.status_code

            # Best-effort: still check robots infrastructure
            pack.robots = await self._safe_check_robots(normalized_url)
            pack.llms_txt = await self._safe_check_llms(normalized_url)
            pack.sitemap = await self._safe_check_sitemap(normalized_url)

            return pack

        # ---- Step 3: check if status code indicates an error ----
        if fetch_result.status_code and fetch_result.status_code >= 400:
            if fetch_result.status_code == 404:
                errors.append(
                    ErrorInfo(
                        code="PAGE_NOT_FOUND",
                        message=f"页面不存在 (HTTP {fetch_result.status_code})",
                    )
                )
            else:
                errors.append(
                    ErrorInfo(
                        code="HTTP_ERROR",
                        message=f"服务器返回 HTTP {fetch_result.status_code}",
                    )
                )

        # ---- Step 4: parse HTML ----
        parse_data: dict = {}
        if fetch_result.content:
            try:
                parser = HtmlParser(fetch_result.content, normalized_url)
                parse_data = parser.parse()
            except Exception as exc:
                logger.exception("HTML parsing failed for %s", normalized_url)
                errors.append(
                    ErrorInfo(
                        code="PARSE_ERROR",
                        message=f"HTML 解析失败: {exc}",
                    )
                )

        # ---- Step 5: robots / llms / sitemap checks (parallel, best-effort) ----
        robots_info: RobotsInfo | None = None
        llms_info: LlmsTxtInfo | None = None
        sitemap_info: SitemapInfo | None = None

        try:
            robots_info, llms_info, sitemap_info = await asyncio.gather(
                self._safe_check_robots(normalized_url),
                self._safe_check_llms(normalized_url),
                self._safe_check_sitemap(normalized_url),
            )
        except Exception:
            logger.exception("Infrastructure checks failed for %s", normalized_url)

        # ---- Step 6: build the pack ----
        return PageEvidencePack(
            url=raw_url,
            normalized_url=normalized_url,
            safe=True,
            fetched_at=fetched_at,
            status_code=fetch_result.status_code,
            content_type=fetch_result.content_type,
            title=parse_data.get("title"),
            meta_description=parse_data.get("meta_description"),
            canonical=parse_data.get("canonical"),
            lang=parse_data.get("lang"),
            headings=parse_data.get("headings", Headings()),
            text_blocks=parse_data.get("text_blocks", []),
            json_ld=parse_data.get("json_ld", []),
            robots=robots_info,
            llms_txt=llms_info,
            sitemap=sitemap_info,
            links=parse_data.get("links", LinksInfo()),
            errors=errors,
        )

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _empty_pack(
        url: str,
        normalized_url: str,
        errors: list[ErrorInfo],
    ) -> PageEvidencePack:
        """Return a minimal pack representing a failed / unsafe URL."""
        return PageEvidencePack(
            url=url,
            normalized_url=normalized_url,
            safe=False,
            fetched_at=None,
            status_code=None,
            title=None,
            meta_description=None,
            canonical=None,
            lang=None,
            headings=Headings(),
            text_blocks=[],
            json_ld=[],
            robots=None,
            llms_txt=None,
            sitemap=None,
            links=LinksInfo(),
            errors=errors,
        )

    @staticmethod
    async def _safe_check_robots(normalized_url: str) -> RobotsInfo:
        """Check robots.txt, returning a default on failure."""
        try:
            return await check_robots_txt(normalized_url)
        except Exception:
            logger.debug("robots.txt check failed", exc_info=True)
            return RobotsInfo(
                exists=False,
                allows_gptbot=False,
                allows_claudebot=False,
                allows_googlebot=False,
            )

    @staticmethod
    async def _safe_check_llms(normalized_url: str) -> LlmsTxtInfo:
        """Check llms.txt, returning a default on failure."""
        try:
            return await check_llms_txt(normalized_url)
        except Exception:
            logger.debug("llms.txt check failed", exc_info=True)
            return LlmsTxtInfo(exists=False)

    @staticmethod
    async def _safe_check_sitemap(normalized_url: str) -> SitemapInfo:
        """Check sitemap.xml, returning a default on failure."""
        try:
            return await check_sitemap(normalized_url)
        except Exception:
            logger.debug("sitemap check failed", exc_info=True)
            return SitemapInfo(exists=False)
