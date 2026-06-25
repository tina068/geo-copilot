"""
URL safety validation (SSRF protection).

Validates that a user-supplied URL is safe to fetch:
- Only http/https schemes
- No localhost / loopback addresses
- No private / reserved IP ranges
- No cloud metadata endpoints
"""

from __future__ import annotations

import ipaddress
import socket
from urllib.parse import urlparse, urlunparse

from app.core.config import settings
from app.page_evidence.schemas import SafeURLResult


def validate_url(raw_url: str) -> SafeURLResult:
    """
    Validate and normalize a URL for safety.

    Returns a SafeURLResult with is_safe=True and a normalized URL on success,
    or is_safe=False with an error message on failure.
    """
    # ---- Step 1: basic parseability ----
    try:
        parsed = urlparse(raw_url.strip())
    except Exception:
        return SafeURLResult(
            is_safe=False,
            normalized_url=raw_url,
            error="URL 格式无法解析",
        )

    # ---- Step 2: scheme check ----
    scheme = (parsed.scheme or "").lower()
    if scheme not in settings.ALLOWED_SCHEMES:
        return SafeURLResult(
            is_safe=False,
            normalized_url=raw_url,
            error=f"不支持的协议 '{scheme}' — 仅允许 http/https",
        )

    # ---- Step 3: hostname presence ----
    hostname = (parsed.hostname or "").lower()
    if not hostname:
        return SafeURLResult(
            is_safe=False,
            normalized_url=raw_url,
            error="URL 缺少有效的主机名",
        )

    # ---- Step 4: blocked hostname list (exact & suffix match) ----
    for blocked in settings.BLOCKED_HOSTS:
        if hostname == blocked.lower() or hostname.endswith(f".{blocked.lower()}"):
            return SafeURLResult(
                is_safe=False,
                normalized_url=raw_url,
                error=f"SSRF_BLOCKED: 禁止访问主机 '{hostname}' (匹配黑名单 '{blocked}')",
            )

    # ---- Step 5: DNS-resolve hostname to IP(s) ----
    try:
        ip_addresses = _resolve_host(hostname)
    except Exception as exc:
        return SafeURLResult(
            is_safe=False,
            normalized_url=raw_url,
            error=f"DNS 解析失败 '{hostname}': {exc}",
        )

    if not ip_addresses:
        return SafeURLResult(
            is_safe=False,
            normalized_url=raw_url,
            error=f"无法解析主机 '{hostname}'",
        )

    # ---- Step 6: check each resolved IP against blocked networks ----
    for ip_str in ip_addresses:
        ip_addr = ipaddress.ip_address(ip_str)

        # Loopback
        if ip_addr.is_loopback:
            return SafeURLResult(
                is_safe=False,
                normalized_url=raw_url,
                error=f"SSRF_BLOCKED: '{hostname}' 解析为环回地址 {ip_str}",
            )

        # Private
        if ip_addr.is_private:
            return SafeURLResult(
                is_safe=False,
                normalized_url=raw_url,
                error=f"SSRF_BLOCKED: '{hostname}' 解析为私有地址 {ip_str}",
            )

        # Link-local
        if ip_addr.is_link_local:
            return SafeURLResult(
                is_safe=False,
                normalized_url=raw_url,
                error=f"SSRF_BLOCKED: '{hostname}' 解析为链路本地地址 {ip_str}",
            )

        # Reserved
        if ip_addr.is_reserved:
            return SafeURLResult(
                is_safe=False,
                normalized_url=raw_url,
                error=f"SSRF_BLOCKED: '{hostname}' 解析为保留地址 {ip_str}",
            )

        # Explicit blocked network CIDR check
        for net_str in settings.BLOCKED_NETWORKS:
            net = ipaddress.ip_network(net_str, strict=False)
            if ip_addr in net:
                return SafeURLResult(
                    is_safe=False,
                    normalized_url=raw_url,
                    error=f"SSRF_BLOCKED: '{hostname}' ({ip_str}) 属于禁止网络 {net_str}",
                )

    # ---- Step 7: normalize the URL ----
    normalized = _normalize_url(parsed, scheme, hostname)

    return SafeURLResult(
        is_safe=True,
        normalized_url=normalized,
        error=None,
    )


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------


def _resolve_host(hostname: str) -> list[str]:
    """
    Resolve a hostname to its IPv4 and IPv6 addresses.

    Uses getaddrinfo to avoid blocking the event loop for too long,
    but this is a sync function — callers should run it in a thread
    executor when used from async context.
    """
    results: set[str] = set()
    try:
        for family in (socket.AF_INET, socket.AF_INET6):
            try:
                info = socket.getaddrinfo(hostname, None, family, socket.SOCK_STREAM)
                for item in info:
                    addr = item[4][0]
                    results.add(addr)
            except socket.gaierror:
                continue
    except Exception:
        # Broad catch: if DNS fails entirely, return empty list
        pass
    return list(results) if results else []


def _normalize_url(parsed, scheme: str, hostname: str) -> str:
    """
    Produce a clean, canonical URL form:
    - Lowercase scheme + host
    - Remove default port (80 for http, 443 for https)
    - Remove fragment
    - Keep path + query
    """
    port = parsed.port
    if (scheme == "http" and port == 80) or (scheme == "https" and port == 443):
        netloc = hostname
    elif port is not None:
        netloc = f"{hostname}:{port}"
    else:
        netloc = hostname

    normalized = urlunparse(
        (
            scheme,
            netloc,
            parsed.path or "/",
            parsed.params,
            parsed.query,
            "",  # drop fragment
        )
    )
    return normalized
