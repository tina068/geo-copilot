"""
Unit tests for robots.txt / llms.txt / sitemap checker (robots.py).
"""

from __future__ import annotations

import pytest

from app.page_evidence.robots import (
    _check_agent_allowed,
    _build_robots_url,
    check_robots_txt,
    check_llms_txt,
    check_sitemap,
)
from app.page_evidence.schemas import RobotsInfo, LlmsTxtInfo, SitemapInfo


class TestBuildRobotsUrl:
    def test_build_from_https_url(self):
        url = _build_robots_url("https://example.com/product")
        assert url == "https://example.com/robots.txt"

    def test_build_from_http_url_with_port(self):
        url = _build_robots_url("http://example.com:8080/path")
        assert url == "http://example.com:8080/robots.txt"

    def test_build_from_root_url(self):
        url = _build_robots_url("https://example.com")
        assert url == "https://example.com/robots.txt"


class TestCheckAgentAllowed:
    """Test the core robots.txt parsing logic."""

    def test_allow_all(self):
        content = "User-agent: *\nAllow: /"
        assert _check_agent_allowed(content, "GPTBot") is True

    def test_disallow_all(self):
        content = "User-agent: *\nDisallow: /"
        assert _check_agent_allowed(content, "GPTBot") is False

    def test_agent_specific_allow(self):
        content = (
            "User-agent: *\nDisallow: /\n\n"
            "User-agent: GPTBot\nAllow: /\n"
        )
        assert _check_agent_allowed(content, "GPTBot") is True
        assert _check_agent_allowed(content, "Googlebot") is False

    def test_agent_specific_disallow(self):
        content = (
            "User-agent: *\nAllow: /\n\n"
            "User-agent: GPTBot\nDisallow: /admin/\n"
        )
        # GPTBot is allowed for everything except /admin/
        # Our simplified parser: last matching rule per agent wins
        # Since Disallow: /admin/ is not Disallow: /, GPTBot is still allowed
        assert _check_agent_allowed(content, "GPTBot") is True

    def test_block_gptbot_explicitly(self):
        content = (
            "User-agent: GPTBot\nDisallow: /\n\n"
            "User-agent: *\nAllow: /\n"
        )
        assert _check_agent_allowed(content, "GPTBot") is False

    def test_claudebot_as_ccbot(self):
        """CCBot is the user-agent for Claude/Anthropic."""
        content = "User-agent: CCBot\nAllow: /\n"
        assert _check_agent_allowed(content, "CCBot") is True

    def test_case_insensitive(self):
        content = "User-agent: gptbot\nAllow: /"
        assert _check_agent_allowed(content, "GPTBot") is True

    def test_comments_ignored(self):
        content = "# This is a comment\nUser-agent: *\nAllow: /"
        assert _check_agent_allowed(content, "GPTBot") is True

    def test_blank_lines_ignored(self):
        content = "\n\nUser-agent: *\n\nAllow: /\n\n"
        assert _check_agent_allowed(content, "GPTBot") is True

    def test_robots_disallow_all_fixture(self):
        from pathlib import Path
        fixtures = Path(__file__).parent.parent.parent.parent / "tests" / "fixtures"
        path = fixtures / "robots_disallow_all.txt"
        if path.exists():
            content = path.read_text(encoding="utf-8")
            assert _check_agent_allowed(content, "GPTBot") is False
            assert _check_agent_allowed(content, "CCBot") is False

    def test_robots_fixture_allows_bots(self):
        from pathlib import Path
        fixtures = Path(__file__).parent.parent.parent.parent / "tests" / "fixtures"
        path = fixtures / "example_com_robots.txt"
        if path.exists():
            content = path.read_text(encoding="utf-8")
            assert _check_agent_allowed(content, "GPTBot") is True
            assert _check_agent_allowed(content, "CCBot") is True
            assert _check_agent_allowed(content, "Googlebot") is True


class TestRobotsInfoModel:
    def test_default_values(self):
        info = RobotsInfo(exists=False)
        assert info.exists is False
        assert info.allows_gptbot is False
        assert info.allows_claudebot is False
        assert info.allows_googlebot is False
        assert info.evidence is None

    def test_all_allow(self):
        info = RobotsInfo(
            exists=True,
            allows_gptbot=True,
            allows_claudebot=True,
            allows_googlebot=True,
            evidence="User-agent: *\nAllow: /",
        )
        assert info.exists is True
        assert info.allows_gptbot is True


class TestLlmsTxtModel:
    def test_exists_true(self):
        info = LlmsTxtInfo(
            exists=True,
            url="https://example.com/llms.txt",
            evidence="# Product overview",
        )
        assert info.exists is True

    def test_exists_false(self):
        info = LlmsTxtInfo(exists=False)
        assert info.exists is False
        assert info.evidence is None


class TestSitemapModel:
    def test_exists_true(self):
        info = SitemapInfo(
            exists=True,
            url="https://example.com/sitemap.xml",
        )
        assert info.exists is True

    def test_exists_false(self):
        info = SitemapInfo(exists=False)
        assert info.exists is False


# ---------------------------------------------------------------------------
# Integration-style tests for robots fetching (mocked)
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
class TestRobotsCheckAsync:
    async def test_check_robots_txt_success(self, httpx_mock):
        """Test check_robots_txt with mocked httpx."""
        pytest.importorskip("pytest_httpx")
        httpx_mock.add_response(
            url="https://example.com/robots.txt",
            text="User-agent: GPTBot\nAllow: /\nUser-agent: CCBot\nAllow: /",
        )
        result = await check_robots_txt("https://example.com")
        assert result.exists is True
        assert result.allows_gptbot is True
        assert result.allows_claudebot is True

    async def test_check_robots_txt_not_found(self, httpx_mock):
        """404 from robots.txt should result in exists=False."""
        pytest.importorskip("pytest_httpx")
        httpx_mock.add_response(
            url="https://example.com/robots.txt",
            status_code=404,
        )
        result = await check_robots_txt("https://example.com")
        assert result.exists is False
        assert result.allows_gptbot is False

    async def test_check_llms_txt_found(self, httpx_mock):
        pytest.importorskip("pytest_httpx")
        httpx_mock.add_response(
            url="https://example.com/llms.txt",
            text="# My Site\n> Description here",
        )
        result = await check_llms_txt("https://example.com")
        assert result.exists is True
        assert result.url == "https://example.com/llms.txt"

    async def test_check_llms_txt_not_found(self, httpx_mock):
        pytest.importorskip("pytest_httpx")
        httpx_mock.add_response(
            url="https://example.com/llms.txt",
            status_code=404,
        )
        result = await check_llms_txt("https://example.com")
        assert result.exists is False

    async def test_check_sitemap_found(self, httpx_mock):
        pytest.importorskip("pytest_httpx")
        httpx_mock.add_response(
            url="https://example.com/sitemap.xml",
            text="<xml>...</xml>",
        )
        result = await check_sitemap("https://example.com")
        assert result.exists is True

    async def test_check_sitemap_not_found(self, httpx_mock):
        pytest.importorskip("pytest_httpx")
        httpx_mock.add_response(
            url="https://example.com/sitemap.xml",
            status_code=404,
        )
        result = await check_sitemap("https://example.com")
        assert result.exists is False
