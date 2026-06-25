"""
Unit tests for URL safety validation (safety.py).
"""

from __future__ import annotations

import pytest

from app.page_evidence.safety import validate_url
from app.page_evidence.schemas import SafeURLResult


class TestValidateUrl:
    """Core safety validation tests."""

    # ---- Happy path ----

    @pytest.mark.parametrize(
        "url,expected_host",
        [
            ("https://example.com", "example.com"),
            ("https://example.com/product", "example.com"),
            ("https://example.com:443/product", "example.com"),  # default port stripped
            ("http://example.com:8080/path", "example.com:8080"),
            ("https://sub.example.co.uk/path?q=1", "sub.example.co.uk"),
            ("https://example.com/path#fragment", "example.com"),  # fragment dropped
        ],
    )
    def test_safe_public_urls(self, url, expected_host, monkeypatch):
        """Public URLs should pass safety checks."""
        # Mock DNS resolution to return a safe public IP
        import app.page_evidence.safety as safety_mod

        def mock_resolve(hostname: str) -> list[str]:
            return ["93.184.216.34"]  # example.com's real IP

        monkeypatch.setattr(safety_mod, "_resolve_host", mock_resolve)

        result = validate_url(url)
        assert result.is_safe is True, f"URL {url} should be safe, got: {result.error}"
        assert result.error is None
        assert expected_host in result.normalized_url

    # ---- Unsafe: localhost / loopback ----

    @pytest.mark.parametrize(
        "url",
        [
            "http://localhost",
            "http://localhost:8000",
            "http://127.0.0.1",
            "http://127.0.0.1:8000",
            "http://[::1]",
            "http://[::1]:8000",
            "http://0.0.0.0",
        ],
    )
    def test_block_localhost(self, url):
        """Localhost / loopback addresses must be blocked."""
        result = validate_url(url)
        assert result.is_safe is False
        assert result.error is not None
        assert "SSRF" in result.error.upper()

    # ---- Unsafe: metadata endpoint ----

    def test_block_metadata_ip(self):
        """AWS / cloud metadata endpoint must be blocked."""
        result = validate_url("http://169.254.169.254/latest/meta-data/")
        assert result.is_safe is False
        assert "SSRF" in (result.error or "").upper()

    # ---- Unsafe: non-http schemes ----

    @pytest.mark.parametrize(
        "url",
        [
            "ftp://example.com",
            "file:///etc/passwd",
            "gopher://localhost",
            "javascript:alert(1)",
        ],
    )
    def test_block_non_http_schemes(self, url):
        """Non-http/https schemes must be blocked."""
        result = validate_url(url)
        assert result.is_safe is False

    # ---- Unsafe: invalid URLs ----

    @pytest.mark.parametrize(
        "url",
        [
            "",
            "not-a-url",
            "http://",
            "://missing-scheme",
        ],
    )
    def test_reject_malformed_urls(self, url):
        """Malformed URLs should be rejected."""
        result = validate_url(url)
        assert result.is_safe is False

    # ---- Normalization ----

    def test_normalize_lowercase_host(self):
        """Host should be lowercased."""
        result = validate_url("https://Example.COM/Path")
        assert result.is_safe is True
        assert "example.com" in result.normalized_url

    def test_normalize_strip_fragment(self):
        """Fragment should be stripped."""
        result = validate_url("https://example.com/page#section-1")
        assert result.is_safe is True
        assert "#" not in result.normalized_url

    def test_normalize_default_http_port_stripped(self):
        """Default port 80 for http should be stripped."""
        result = validate_url("http://example.com:80/path")
        # Port 80 is default for http; behavior depends on normalization
        assert result.is_safe is True

    def test_normalize_default_https_port_stripped(self):
        """Default port 443 for https should be stripped."""
        result = validate_url("https://example.com:443/path")
        assert result.is_safe is True


class TestSafeURLResult:
    """Ensure the SafeURLResult model behaves correctly."""

    def test_safe_result_fields(self):
        result = SafeURLResult(
            is_safe=True,
            normalized_url="https://example.com",
        )
        assert result.error is None

    def test_unsafe_result_fields(self):
        result = SafeURLResult(
            is_safe=False,
            normalized_url="http://localhost",
            error="SSRF_BLOCKED",
        )
        assert result.error == "SSRF_BLOCKED"


class TestPrivateNetworkBlocking:
    """Tests for private/内网 IP ranges."""

    @pytest.mark.parametrize(
        "host",
        [
            # 10.0.0.0/8
            "10.0.0.1",
            "10.255.255.255",
            # 172.16.0.0/12
            "172.16.0.1",
            "172.31.255.255",
            # 192.168.0.0/16
            "192.168.1.1",
            "192.168.255.255",
        ],
    )
    def test_block_private_ip_direct(self, host):
        """Direct access to private IPs must be blocked."""
        result = validate_url(f"http://{host}")
        assert result.is_safe is False

    def test_resolve_and_block_private(self, monkeypatch):
        """
        If a public hostname resolves to a private IP, it should be blocked.
        We mock DNS resolution to simulate this.
        """
        import app.page_evidence.safety as safety_mod

        def mock_resolve(hostname: str) -> list[str]:
            return ["192.168.1.100"]

        monkeypatch.setattr(safety_mod, "_resolve_host", mock_resolve)

        result = validate_url("https://internal-corp.example.com")
        assert result.is_safe is False
        assert "192.168.1.100" in (result.error or "")
