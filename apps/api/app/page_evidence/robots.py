"""
Robots.txt / llms.txt / sitemap.xml checker.

For a given base URL, checks the existence and content of:
- robots.txt      — AI crawler allow/deny rules
- llms.txt         — AI-friendly summary (proposal: https://llmstxt.org)
- sitemap.xml      — standard sitemap

All HTTP calls go through the same httpx client pool and respect the
same timeout / size settings as the main page fetcher.
"""

from __future__ import annotations

import logging
from urllib.parse import urljoin, urlparse

from app.core.config import settings
from app.page_evidence.schemas import LlmsTxtInfo, RobotsInfo, SitemapInfo

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


async def check_robots_txt(base_url: str) -> RobotsInfo:
    """
    Fetch and parse robots.txt for the given base URL.

    Returns a RobotsInfo indicating whether major AI crawlers are allowed.
    """
    robots_url = _build_robots_url(base_url)
    content = await _fetch_text_resource(robots_url)

    if content is None:
        return RobotsInfo(
            exists=False,
            allows_gptbot=False,
            allows_claudebot=False,
            allows_googlebot=False,
            evidence=None,
        )

    return RobotsInfo(
        exists=True,
        allows_gptbot=_check_agent_allowed(content, "GPTBot"),
        allows_claudebot=_check_agent_allowed(content, "CCBot")
        or _check_agent_allowed(content, "ClaudeBot"),
        allows_googlebot=_check_agent_allowed(content, "Googlebot"),
        evidence=_trim_evidence(content, 500),
    )


async def check_llms_txt(base_url: str) -> LlmsTxtInfo:
    """
    Check for the presence of llms.txt (Markdown summary for LLMs).

    See: https://llmstxt.org
    """
    llms_url = urljoin(base_url.rstrip("/") + "/", "llms.txt")
    content = await _fetch_text_resource(llms_url)

    if content is None:
        return LlmsTxtInfo(exists=False, url=llms_url, evidence=None)

    return LlmsTxtInfo(
        exists=True,
        url=llms_url,
        evidence=_trim_evidence(content, 200),
    )


async def check_sitemap(base_url: str) -> SitemapInfo:
    """
    Check for the presence of sitemap.xml.
    """
    sitemap_url = urljoin(base_url.rstrip("/") + "/", "sitemap.xml")
    content = await _fetch_text_resource(sitemap_url)

    if content is None:
        return SitemapInfo(exists=False, url=sitemap_url)

    return SitemapInfo(exists=True, url=sitemap_url)


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------


def _build_robots_url(base_url: str) -> str:
    """Build the robots.txt URL from a base URL (scheme + host + /robots.txt)."""
    parsed = urlparse(base_url)
    return f"{parsed.scheme}://{parsed.netloc}/robots.txt"


def _check_agent_allowed(robots_content: str, agent_name: str) -> bool:
    """
    Parse robots.txt and check if *agent_name* is allowed.

    Implements a minimal robots.txt parser following the spec:
    - Group directives by User-agent blocks
    - A block starts when a ``User-agent:`` line is encountered
    - Most-specific matching block wins (exact agent match > wildcard)
    - Within a block, the last matching rule takes precedence
    - Defaults to allow when no matching rule is found
    """
    blocks = _parse_robots_blocks(robots_content)
    agent_lower = agent_name.lower()

    # Find the most specific matching block
    # Priority: exact agent match > wildcard match
    exact_block = None
    wildcard_block = None

    for block in blocks:
        if agent_lower in block["agents"]:
            exact_block = block
        if "*" in block["agents"] and wildcard_block is None:
            wildcard_block = block

    # The most specific block takes precedence
    target_block = exact_block or wildcard_block
    if target_block is None:
        return True  # default: allow all

    # Evaluate rules in order; last matching wins
    allowed = True
    for rule in target_block["rules"]:
        if rule["field"] == "allow":
            allowed = True
        elif rule["field"] == "disallow":
            if rule["value"] == "/":
                allowed = False

    return allowed


def _parse_robots_blocks(content: str) -> list[dict]:
    """
    Parse robots.txt into structured blocks.

    Each block is a dict with:
    - agents: list[str] — User-agent values (lowercased)
    - rules: list[dict] — list of {field, value} in order

    A new block starts when a User-agent: line is encountered
    after at least one directive has been seen.
    """
    lines = content.splitlines()
    blocks: list[dict] = []
    current_block: dict | None = None

    for raw_line in lines:
        line = raw_line.strip()

        # Skip comments and blank lines
        if not line or line.startswith("#"):
            continue

        if ":" not in line:
            continue

        field, _, value = line.partition(":")
        field = field.strip().lower()
        value = value.strip()

        if field == "user-agent":
            # Start a new block
            if current_block is not None:
                blocks.append(current_block)
            current_block = {"agents": [value.lower()], "rules": []}
        elif field in ("allow", "disallow") and current_block is not None:
            current_block["rules"].append({"field": field, "value": value})

    # Append the last block
    if current_block is not None:
        blocks.append(current_block)

    return blocks


def _trim_evidence(text: str, max_chars: int) -> str:
    """Trim evidence text to max_chars, adding ellipsis if truncated."""
    if len(text) <= max_chars:
        return text.strip()
    return text[:max_chars].strip() + "..."


async def _fetch_text_resource(url: str) -> str | None:
    """
    Fetch a text resource (robots.txt, llms.txt, sitemap.xml) and return
    its content as a string, or None if not found / error.
    """
    try:
        import httpx
    except ImportError:
        logger.warning("httpx not available, cannot fetch %s", url)
        return None

    timeout = httpx.Timeout(timeout=settings.FETCH_TIMEOUT_SECONDS)

    async with httpx.AsyncClient(
        timeout=timeout,
        headers={"User-Agent": settings.USER_AGENT},
        follow_redirects=True,
    ) as client:
        try:
            response = await client.get(url)
            if response.status_code == 200:
                # Enforce size limit
                content = response.text
                if len(content.encode("utf-8")) > settings.MAX_RESPONSE_SIZE_BYTES:
                    content = content[
                        : _truncate_to_bytes(content, settings.MAX_RESPONSE_SIZE_BYTES)
                    ]
                return content
            return None
        except Exception:
            logger.debug("Failed to fetch %s", url, exc_info=True)
            return None


def _truncate_to_bytes(text: str, max_bytes: int) -> int:
    """Return the char index that keeps the text under max_bytes in UTF-8."""
    encoded = text.encode("utf-8")
    if len(encoded) <= max_bytes:
        return len(text)
    truncated = encoded[:max_bytes]
    return len(truncated.decode("utf-8", errors="ignore"))
