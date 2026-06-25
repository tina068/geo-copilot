"""
Pydantic data models for the Page Evidence module (Role B).

Every model here strictly represents facts extracted from a page.
No LLM output, no fabricated data — only evidence from real scraping.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from pydantic import (
    BaseModel,
    Field,
    HttpUrl,
    field_validator,
    model_validator,
)


# ---------------------------------------------------------------------------
# Sub-models
# ---------------------------------------------------------------------------


class SafeURLResult(BaseModel):
    """Result of URL safety validation."""

    is_safe: bool = Field(..., description="Whether the URL passed all safety checks")
    normalized_url: str = Field(
        ...,
        description="Normalized form of the URL (lowercase host, default port stripped, etc.)",
    )
    error: str | None = Field(
        default=None,
        description="Human-readable error message when is_safe=False",
    )


class TextBlock(BaseModel):
    """A single text block extracted from the page body."""

    evidence_ref: str = Field(
        ...,
        description="Unique reference ID, e.g. 'block_001'",
        pattern=r"^block_\d{3,}$",
    )
    text: str = Field(
        ...,
        description="The extracted text content",
        min_length=1,
    )
    type: str = Field(
        default="paragraph",
        description="Block type: 'paragraph', 'section', 'list', 'heading'",
    )
    tag: str | None = Field(
        default=None,
        description="HTML tag the text was extracted from (p, div, section, li, etc.)",
    )


class JsonLdBlock(BaseModel):
    """A JSON-LD structured data block found on the page."""

    evidence_ref: str = Field(
        ...,
        description="Unique reference ID, e.g. 'schema_001'",
        pattern=r"^schema_\d{3,}$",
    )
    schema_type: str = Field(
        ...,
        description="The @type value from the JSON-LD block, e.g. 'Product', 'FAQPage'",
    )
    raw: dict[str, Any] = Field(
        ...,
        description="The complete parsed JSON-LD object",
    )


class RobotsInfo(BaseModel):
    """Information about the page's robots.txt."""

    exists: bool = Field(..., description="Whether robots.txt was found")
    allows_gptbot: bool = Field(
        default=False,
        description="Whether GPTBot is allowed to crawl",
    )
    allows_claudebot: bool = Field(
        default=False,
        description="Whether ClaudeBot (CCBot) is allowed to crawl",
    )
    allows_googlebot: bool = Field(
        default=False,
        description="Whether Googlebot is allowed to crawl",
    )
    evidence: str | None = Field(
        default=None,
        description="Relevant excerpt from robots.txt",
    )


class LlmsTxtInfo(BaseModel):
    """Information about the page's llms.txt (AI-friendly page summary)."""

    exists: bool = Field(..., description="Whether llms.txt was found")
    url: str | None = Field(
        default=None,
        description="URL of the llms.txt file",
    )
    evidence: str | None = Field(
        default=None,
        description="First ~200 chars of llms.txt content",
    )


class SitemapInfo(BaseModel):
    """Information about the page's sitemap.xml."""

    exists: bool = Field(..., description="Whether sitemap.xml was found")
    url: str | None = Field(
        default=None,
        description="URL of the sitemap",
    )


class LinksInfo(BaseModel):
    """Count of internal vs external links found on the page."""

    internal: int = Field(default=0, description="Number of same-domain links")
    external: int = Field(default=0, description="Number of off-domain links")


class Headings(BaseModel):
    """Heading structure extracted from the page."""

    h1: list[str] = Field(default_factory=list)
    h2: list[str] = Field(default_factory=list)
    h3: list[str] = Field(default_factory=list)


class ErrorInfo(BaseModel):
    """A structured error entry."""

    code: str = Field(
        ...,
        description="Machine-readable error code, e.g. 'SSRF_BLOCKED', 'FETCH_TIMEOUT'",
    )
    message: str = Field(
        ...,
        description="Human-readable error message",
    )


# ---------------------------------------------------------------------------
# Main output model
# ---------------------------------------------------------------------------


class PageEvidencePack(BaseModel):
    """
    Complete evidence pack for a single URL.

    This is the primary output of Role B and the primary input to Role C/D.
    Must validate with: pydantic.TypeAdapter(PageEvidencePack).validate_json(data)
    """

    # ---- Request identity ----
    url: str = Field(..., description="The original URL provided by the user")
    normalized_url: str = Field(
        ...,
        description="Normalized form of the URL after safety checks",
    )
    safe: bool = Field(
        ...,
        description="Whether the URL passed all safety validations",
    )

    # ---- Fetch metadata ----
    fetched_at: datetime | None = Field(
        default=None,
        description="ISO-8601 timestamp of when the page was fetched",
    )
    status_code: int | None = Field(
        default=None,
        description="HTTP status code returned by the target page",
    )
    content_type: str | None = Field(
        default=None,
        description="Content-Type header returned by the server",
    )

    # ---- Core SEO / page signals ----
    title: str | None = Field(
        default=None,
        description="Page <title> tag contents",
    )
    meta_description: str | None = Field(
        default=None,
        description="Content of <meta name='description'> tag",
    )
    canonical: str | None = Field(
        default=None,
        description="Canonical URL from <link rel='canonical'>",
    )
    lang: str | None = Field(
        default=None,
        description="Page language from <html lang='...'> or Content-Language header",
    )

    # ---- Structured extraction ----
    headings: Headings = Field(
        default_factory=Headings,
        description="H1/H2/H3 heading lists",
    )
    text_blocks: list[TextBlock] = Field(
        default_factory=list,
        description="Text content blocks extracted from the page",
    )
    json_ld: list[JsonLdBlock] = Field(
        default_factory=list,
        description="JSON-LD structured data blocks found on the page",
    )

    # ---- Crawler / site infrastructure ----
    robots: RobotsInfo | None = Field(
        default=None,
        description="robots.txt analysis",
    )
    llms_txt: LlmsTxtInfo | None = Field(
        default=None,
        description="llms.txt analysis",
    )
    sitemap: SitemapInfo | None = Field(
        default=None,
        description="sitemap.xml analysis",
    )

    # ---- Links ----
    links: LinksInfo = Field(
        default_factory=LinksInfo,
        description="Internal and external link counts",
    )

    # ---- Errors ----
    errors: list[ErrorInfo] = Field(
        default_factory=list,
        description="Errors encountered during evidence collection",
    )

    # ------------------------------------------------------------------
    # Validators
    # ------------------------------------------------------------------

    @field_validator("fetched_at", mode="before")
    @classmethod
    def _coerce_fetched_at(cls, v: Any) -> Any:
        """Accept ISO-8601 strings and convert to datetime."""
        if isinstance(v, str):
            # Handle 'Z' suffix
            v = v.replace("Z", "+00:00")
            return datetime.fromisoformat(v)
        return v

    @model_validator(mode="after")
    def _ensure_headings_not_none(self) -> "PageEvidencePack":
        """Ensure headings is never None — default to empty Headings."""
        if self.headings is None:
            object.__setattr__(self, "headings", Headings())
        return self

    @model_validator(mode="after")
    def _ensure_text_blocks_not_none(self) -> "PageEvidencePack":
        if self.text_blocks is None:
            object.__setattr__(self, "text_blocks", [])
        return self

    @model_validator(mode="after")
    def _ensure_json_ld_not_none(self) -> "PageEvidencePack":
        if self.json_ld is None:
            object.__setattr__(self, "json_ld", [])
        return self

    @model_validator(mode="after")
    def _ensure_errors_not_none(self) -> "PageEvidencePack":
        if self.errors is None:
            object.__setattr__(self, "errors", [])
        return self

    @model_validator(mode="after")
    def _ensure_links_not_none(self) -> "PageEvidencePack":
        if self.links is None:
            object.__setattr__(self, "links", LinksInfo())
        return self
