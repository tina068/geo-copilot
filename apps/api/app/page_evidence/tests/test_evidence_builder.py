"""
Integration tests for EvidenceBuilder (evidence_builder.py).

Tests the full pipeline: safety → fetch → parse → pack.
Mock external HTTP calls to avoid network dependency.
"""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

import pytest
from pydantic import TypeAdapter

from app.page_evidence.evidence_builder import EvidenceBuilder
from app.page_evidence.fetcher import PageFetchResult
from app.page_evidence.schemas import PageEvidencePack

FIXTURES_DIR = Path(__file__).parent.parent.parent.parent / "tests" / "fixtures"


def _read_fixture(name: str) -> str:
    path = FIXTURES_DIR / name
    if not path.exists():
        pytest.skip(f"Fixture not found: {path}")
    return path.read_text(encoding="utf-8")


@pytest.mark.asyncio
class TestEvidenceBuilder:
    """Integration tests for the full evidence pipeline."""

    # --- Unsafe URL ---

    async def test_unsafe_url_returns_errors(self):
        """An unsafe URL (localhost) should fail fast with SSRF_BLOCKED."""
        builder = EvidenceBuilder()
        pack = await builder.build("http://localhost:8000/api")

        assert pack.safe is False
        assert len(pack.errors) > 0
        assert pack.errors[0].code == "SSRF_BLOCKED"
        assert pack.title is None
        assert pack.text_blocks == []
        assert pack.json_ld == []
        assert pack.status_code is None

    async def test_unsafe_url_private_ip(self):
        """A private IP should be blocked."""
        builder = EvidenceBuilder()
        pack = await builder.build("http://192.168.1.1/admin")
        assert pack.safe is False
        assert any("SSRF" in (e.code or "") for e in pack.errors)

    # --- Successful fetch & parse (mocked) ---

    async def test_successful_build(self, monkeypatch):
        """Full pipeline with a mock fetcher returning a real HTML fixture."""
        html = _read_fixture("example_com_product.html")

        async def mock_fetch(self, url: str) -> PageFetchResult:
            return PageFetchResult(
                final_url="https://example.com/product/xt-100",
                status_code=200,
                content=html,
                content_type="text/html; charset=utf-8",
                headers={"content-type": "text/html; charset=utf-8"},
            )

        monkeypatch.setattr(
            "app.page_evidence.fetcher.PageFetcher.fetch", mock_fetch
        )

        # Also mock robots/llms/sitemap to avoid real HTTP
        async def mock_robots(url):
            from app.page_evidence.schemas import RobotsInfo
            return RobotsInfo(
                exists=False,
                allows_gptbot=False,
                allows_claudebot=False,
                allows_googlebot=False,
            )

        async def mock_llms(url):
            from app.page_evidence.schemas import LlmsTxtInfo
            return LlmsTxtInfo(exists=False)

        async def mock_sitemap(url):
            from app.page_evidence.schemas import SitemapInfo
            return SitemapInfo(exists=False)

        monkeypatch.setattr(
            "app.page_evidence.robots.check_robots_txt", mock_robots
        )
        monkeypatch.setattr(
            "app.page_evidence.robots.check_llms_txt", mock_llms
        )
        monkeypatch.setattr(
            "app.page_evidence.robots.check_sitemap", mock_sitemap
        )

        builder = EvidenceBuilder()
        pack = await builder.build("https://example.com/product/xt-100")

        # Basic assertions
        assert pack.safe is True
        assert pack.url == "https://example.com/product/xt-100"
        assert pack.status_code == 200
        assert pack.title is not None
        assert "XT-100" in pack.title
        assert pack.meta_description is not None
        assert "智能手表" in pack.meta_description
        assert pack.canonical == "https://example.com/product/xt-100"
        assert pack.lang == "zh-CN"

        # Headings
        assert len(pack.headings.h1) == 1
        assert len(pack.headings.h2) >= 4

        # Text blocks
        assert len(pack.text_blocks) > 0
        for block in pack.text_blocks:
            assert block.evidence_ref.startswith("block_")

        # JSON-LD
        assert len(pack.json_ld) >= 2
        product_schemas = [s for s in pack.json_ld if s.schema_type == "Product"]
        assert len(product_schemas) == 1

        # Links
        assert pack.links.internal > 0
        assert pack.links.external > 0

        # Fetched at
        assert pack.fetched_at is not None
        assert isinstance(pack.fetched_at, datetime)

        # No errors
        assert pack.errors == []

    # --- Fetch failure ---

    async def test_fetch_timeout(self, monkeypatch):
        """Fetch timeout should produce an error pack."""

        # Mock DNS resolution to avoid DNS lookup failure
        import app.page_evidence.safety as safety_mod

        monkeypatch.setattr(
            safety_mod, "_resolve_host", lambda hostname: ["93.184.216.34"]
        )

        async def mock_fetch(self, url: str) -> PageFetchResult:
            return PageFetchResult(
                final_url=url,
                error="FETCH_TIMEOUT: 页面抓取超时 (10s)",
            )

        monkeypatch.setattr(
            "app.page_evidence.fetcher.PageFetcher.fetch", mock_fetch
        )

        builder = EvidenceBuilder()
        pack = await builder.build("https://slow-site.example.com")

        # safe=False when fetch fails (the spec's error output shows safe:false)
        assert pack.safe is False
        assert len(pack.errors) > 0
        assert pack.errors[0].code == "FETCH_TIMEOUT"
        assert pack.title is None
        assert pack.text_blocks == []

    # --- Page not found (404) ---

    async def test_page_not_found(self, monkeypatch):
        """404 should produce PAGE_NOT_FOUND error."""

        async def mock_fetch(self, url: str) -> PageFetchResult:
            return PageFetchResult(
                final_url=url,
                status_code=404,
                content="<html><body><h1>404 Not Found</h1></body></html>",
                content_type="text/html",
            )

        monkeypatch.setattr(
            "app.page_evidence.fetcher.PageFetcher.fetch", mock_fetch
        )

        # Mock infrastructure checks
        async def mock_none(*args, **kwargs):
            return None
        # We need proper return types, but evidence_builder handles None gracefully
        # Actually, let me use proper types:
        async def mock_robots(url):
            from app.page_evidence.schemas import RobotsInfo
            return RobotsInfo(exists=False, allows_gptbot=False, allows_claudebot=False, allows_googlebot=False)
        async def mock_llms(url):
            from app.page_evidence.schemas import LlmsTxtInfo
            return LlmsTxtInfo(exists=False)
        async def mock_sitemap(url):
            from app.page_evidence.schemas import SitemapInfo
            return SitemapInfo(exists=False)

        monkeypatch.setattr("app.page_evidence.robots.check_robots_txt", mock_robots)
        monkeypatch.setattr("app.page_evidence.robots.check_llms_txt", mock_llms)
        monkeypatch.setattr("app.page_evidence.robots.check_sitemap", mock_sitemap)

        builder = EvidenceBuilder()
        pack = await builder.build("https://example.com/404")

        assert pack.status_code == 404
        assert len(pack.errors) >= 1
        assert any(e.code == "PAGE_NOT_FOUND" for e in pack.errors)

    # --- JSON schema validation ---

    async def test_pack_passes_type_adapter_validation(self, monkeypatch):
        """PageEvidencePack must pass pydantic.TypeAdapter validation."""
        html = _read_fixture("example_com_product.html")

        async def mock_fetch(self, url: str) -> PageFetchResult:
            return PageFetchResult(
                final_url=url,
                status_code=200,
                content=html,
                content_type="text/html; charset=utf-8",
            )

        monkeypatch.setattr(
            "app.page_evidence.fetcher.PageFetcher.fetch", mock_fetch
        )

        # Mock the async checks to avoid network
        async def mock_robots(url):
            from app.page_evidence.schemas import RobotsInfo
            return RobotsInfo(exists=False, allows_gptbot=False, allows_claudebot=False, allows_googlebot=False)
        async def mock_llms(url):
            from app.page_evidence.schemas import LlmsTxtInfo
            return LlmsTxtInfo(exists=False)
        async def mock_sitemap(url):
            from app.page_evidence.schemas import SitemapInfo
            return SitemapInfo(exists=False)

        monkeypatch.setattr("app.page_evidence.robots.check_robots_txt", mock_robots)
        monkeypatch.setattr("app.page_evidence.robots.check_llms_txt", mock_llms)
        monkeypatch.setattr("app.page_evidence.robots.check_sitemap", mock_sitemap)

        builder = EvidenceBuilder()
        pack = await builder.build("https://example.com/product")

        # This is the acceptance criterion from the spec
        adapter = TypeAdapter(PageEvidencePack)
        json_str = adapter.dump_json(pack)
        validated = adapter.validate_json(json_str)

        assert isinstance(validated, PageEvidencePack)
        assert validated.title == pack.title

    # --- Empty pack factory ---

    async def test_build_returns_valid_pack_on_failure(self):
        """Even when everything fails, we should get a valid pack (not an exception)."""
        builder = EvidenceBuilder()
        pack = await builder.build("http://localhost:9999")
        assert isinstance(pack, PageEvidencePack)
        assert pack.safe is False
        # pack should be JSON-serializable
        adapter = TypeAdapter(PageEvidencePack)
        json_bytes = adapter.dump_json(pack)
        assert json_bytes
