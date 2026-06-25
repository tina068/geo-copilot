"""
HTML parser — extracts structured evidence from raw HTML.

Uses BeautifulSoup (lxml backend) for robust parsing of real-world HTML.
Extracts: title, meta description, canonical, lang, headings, text blocks,
JSON-LD structured data, and internal/external link counts.

Principle: only extract facts present in the HTML. Never fabricate data.
"""

from __future__ import annotations

import json
import logging
from typing import Any
from urllib.parse import urlparse

from bs4 import BeautifulSoup, Tag

from app.page_evidence.schemas import (
    Headings,
    JsonLdBlock,
    LinksInfo,
    TextBlock,
)

logger = logging.getLogger(__name__)

# HTML tags that carry meaningful visible text
TEXT_BLOCK_TAGS = {
    "p": "paragraph",
    "div": "section",
    "section": "section",
    "article": "section",
    "li": "list",
    "blockquote": "paragraph",
    "pre": "paragraph",
    "td": "paragraph",
    "th": "paragraph",
    "dd": "paragraph",
    "dt": "paragraph",
    "figcaption": "paragraph",
    "aside": "section",
    "main": "section",
}

# Tags whose text content should be completely ignored
SKIP_TAGS = {
    "script",
    "style",
    "noscript",
    "svg",
    "math",
    "template",
    "code",
    "kbd",
    "var",
    "samp",
}

# Minimum text length to consider a block worth extracting
MIN_TEXT_LENGTH = 20

# Maximum text blocks to extract (prevents unbounded output)
MAX_TEXT_BLOCKS = 200

# Maximum JSON-LD blocks to extract
MAX_JSON_LD_BLOCKS = 50


class HtmlParser:
    """
    Parse HTML content and extract structured evidence.

    Usage::

        parser = HtmlParser(html_content, base_url="https://example.com/page")
        result = parser.parse()
    """

    def __init__(self, html: str, base_url: str) -> None:
        self.html = html
        self.base_url = base_url
        self.base_domain = self._extract_domain(base_url)
        self.soup = BeautifulSoup(html, "lxml")
        self._block_counter = 0
        self._schema_counter = 0

    # ------------------------------------------------------------------
    # Public parse method — returns a dict for the evidence builder
    # ------------------------------------------------------------------

    def parse(self) -> dict[str, Any]:
        """Run all extractors and return a dict suitable for PageEvidencePack."""
        return {
            "title": self.extract_title(),
            "meta_description": self.extract_meta_description(),
            "canonical": self.extract_canonical(),
            "lang": self.extract_lang(),
            "headings": self.extract_headings(),
            "text_blocks": self.extract_text_blocks(),
            "json_ld": self.extract_json_ld(),
            "links": self.extract_links(),
        }

    # ------------------------------------------------------------------
    # Individual extractors
    # ------------------------------------------------------------------

    def extract_title(self) -> str | None:
        """Extract the page <title>."""
        tag = self.soup.find("title")
        if tag:
            text = tag.get_text(strip=True)
            return text if text else None
        return None

    def extract_meta_description(self) -> str | None:
        """Extract <meta name='description' content='...'>."""
        tag = self.soup.find("meta", attrs={"name": "description"})
        if tag and isinstance(tag, Tag):
            content = tag.get("content", "")
            if isinstance(content, str):
                return content.strip() or None
        return None

    def extract_canonical(self) -> str | None:
        """Extract canonical URL from <link rel='canonical' href='...'>."""
        tag = self.soup.find("link", rel="canonical")
        if tag and isinstance(tag, Tag):
            href = tag.get("href", "")
            if isinstance(href, str):
                return href.strip() or None
        return None

    def extract_lang(self) -> str | None:
        """Extract page language from <html lang='...'>."""
        html_tag = self.soup.find("html")
        if html_tag and isinstance(html_tag, Tag):
            lang = html_tag.get("lang", "")
            if isinstance(lang, str):
                return lang.strip() or None

        # Fallback: Content-Language meta tag
        meta = self.soup.find("meta", attrs={"http-equiv": "content-language"})
        if meta and isinstance(meta, Tag):
            content = meta.get("content", "")
            if isinstance(content, str):
                return content.strip() or None

        return None

    def extract_headings(self) -> Headings:
        """Extract H1, H2, H3 text lists."""
        h1 = [self._clean_text(tag.get_text()) for tag in self.soup.find_all("h1")]
        h2 = [self._clean_text(tag.get_text()) for tag in self.soup.find_all("h2")]
        h3 = [self._clean_text(tag.get_text()) for tag in self.soup.find_all("h3")]

        # Filter out empty strings
        return Headings(
            h1=[h for h in h1 if h],
            h2=[h for h in h2 if h],
            h3=[h for h in h3 if h],
        )

    def extract_text_blocks(self) -> list[TextBlock]:
        """
        Extract visible text blocks from the page body.

        Walks the DOM and picks up <p>, <section>, <li> and other text-bearing
        elements, skipping scripts, styles, and boilerplate.
        """
        blocks: list[TextBlock] = []
        seen_texts: set[str] = set()  # deduplicate identical blocks

        body = self.soup.find("body")
        if body is None:
            return blocks

        for tag in body.find_all(TEXT_BLOCK_TAGS.keys()):
            if self._block_counter >= MAX_TEXT_BLOCKS:
                break

            # Skip if inside a skipped parent
            if self._has_skip_ancestor(tag):
                continue

            text = self._clean_text(tag.get_text())
            if not text or len(text) < MIN_TEXT_LENGTH:
                continue

            # Deduplicate (common in nested divs)
            if text in seen_texts:
                continue
            seen_texts.add(text)

            self._block_counter += 1
            block_type = TEXT_BLOCK_TAGS.get(tag.name, "paragraph")

            blocks.append(
                TextBlock(
                    evidence_ref=f"block_{self._block_counter:03d}",
                    text=text,
                    type=block_type,
                    tag=tag.name,
                )
            )

        return blocks

    def extract_json_ld(self) -> list[JsonLdBlock]:
        """
        Extract JSON-LD structured data blocks from <script type='application/ld+json'>.
        """
        blocks: list[JsonLdBlock] = []

        for script in self.soup.find_all("script", type="application/ld+json"):
            if self._schema_counter >= MAX_JSON_LD_BLOCKS:
                break

            raw_text = script.string or script.get_text()
            if not raw_text or not raw_text.strip():
                continue

            try:
                data = json.loads(raw_text.strip())
            except json.JSONDecodeError:
                logger.debug("Failed to parse JSON-LD block")
                continue

            # JSON-LD can be a single object or an array of objects
            items = data if isinstance(data, list) else [data]

            for item in items:
                if self._schema_counter >= MAX_JSON_LD_BLOCKS:
                    break
                if not isinstance(item, dict):
                    continue

                schema_type = item.get("@type", "Thing")
                if isinstance(schema_type, list):
                    schema_type = schema_type[0] if schema_type else "Thing"

                self._schema_counter += 1
                blocks.append(
                    JsonLdBlock(
                        evidence_ref=f"schema_{self._schema_counter:03d}",
                        schema_type=str(schema_type),
                        raw=item,
                    )
                )

        return blocks

    def extract_links(self) -> LinksInfo:
        """Count internal vs external <a href> links."""
        internal = 0
        external = 0

        for a_tag in self.soup.find_all("a", href=True):
            href = a_tag.get("href", "")
            if not isinstance(href, str):
                continue
            href = href.strip()
            if not href or href.startswith("#") or href.startswith("javascript:"):
                continue

            domain = self._extract_domain(href)
            if domain and domain == self.base_domain:
                internal += 1
            elif domain:
                external += 1
            # Relative URLs (no domain) are internal
            elif href.startswith("/") or not href.startswith("http"):
                internal += 1

        return LinksInfo(internal=internal, external=external)

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _clean_text(text: str) -> str:
        """Normalize whitespace in extracted text."""
        # Replace all whitespace runs with a single space
        import re

        text = re.sub(r"\s+", " ", text)
        return text.strip()

    @staticmethod
    def _extract_domain(url: str) -> str:
        """Extract the netloc (host:port stripped) from a URL."""
        try:
            parsed = urlparse(url)
            return parsed.netloc.lower()
        except Exception:
            return ""

    @staticmethod
    def _has_skip_ancestor(tag: Tag) -> bool:
        """Check if *tag* is nested inside a script, style, or other skip tag."""
        for parent in tag.parents:
            if parent.name and parent.name.lower() in SKIP_TAGS:
                return True
        return False
