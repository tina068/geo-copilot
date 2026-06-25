"""
Unit tests for HTML parser (parser.py).
"""

from __future__ import annotations

from pathlib import Path

import pytest

from app.page_evidence.parser import HtmlParser
from app.page_evidence.schemas import Headings, LinksInfo, TextBlock, JsonLdBlock

FIXTURES_DIR = Path(__file__).parent.parent.parent.parent / "tests" / "fixtures"


def _read_fixture(name: str) -> str:
    """Read a test fixture file."""
    path = FIXTURES_DIR / name
    if not path.exists():
        pytest.skip(f"Fixture not found: {path}")
    return path.read_text(encoding="utf-8")


class TestExtractTitle:
    def test_extract_title_from_product_page(self):
        html = _read_fixture("example_com_product.html")
        parser = HtmlParser(html, "https://example.com/product/xt-100")
        title = parser.extract_title()
        assert title == "XT-100 智能手表 | 未来科技"

    def test_extract_title_minimal_page(self):
        html = _read_fixture("minimal_page.html")
        parser = HtmlParser(html, "https://example.com")
        title = parser.extract_title()
        assert title == "Minimal Page"

    def test_no_title_returns_none(self):
        html = "<html><body><p>No title here</p></body></html>"
        parser = HtmlParser(html, "https://example.com")
        assert parser.extract_title() is None


class TestExtractMetaDescription:
    def test_extract_description_product_page(self):
        html = _read_fixture("example_com_product.html")
        parser = HtmlParser(html, "https://example.com/product/xt-100")
        desc = parser.extract_meta_description()
        assert desc is not None
        assert "智能手表" in desc

    def test_no_meta_description_returns_none(self):
        html = _read_fixture("minimal_page.html")
        parser = HtmlParser(html, "https://example.com")
        assert parser.extract_meta_description() is None


class TestExtractCanonical:
    def test_extract_canonical_product_page(self):
        html = _read_fixture("example_com_product.html")
        parser = HtmlParser(html, "https://example.com/product/xt-100")
        canonical = parser.extract_canonical()
        assert canonical == "https://example.com/product/xt-100"

    def test_no_canonical_returns_none(self):
        html = _read_fixture("minimal_page.html")
        parser = HtmlParser(html, "https://example.com")
        assert parser.extract_canonical() is None


class TestExtractLang:
    def test_extract_lang_from_html_attribute(self):
        html = _read_fixture("example_com_product.html")
        parser = HtmlParser(html, "https://example.com/product/xt-100")
        lang = parser.extract_lang()
        assert lang == "zh-CN"

    def test_extract_lang_en(self):
        html = _read_fixture("no_structured_data.html")
        parser = HtmlParser(html, "https://example.com")
        lang = parser.extract_lang()
        assert lang == "en"

    def test_no_lang_returns_none(self):
        html = "<html><head></head><body><p>text</p></body></html>"
        parser = HtmlParser(html, "https://example.com")
        assert parser.extract_lang() is None


class TestExtractHeadings:
    def test_extract_headings_product_page(self):
        html = _read_fixture("example_com_product.html")
        parser = HtmlParser(html, "https://example.com/product/xt-100")
        headings = parser.extract_headings()
        assert isinstance(headings, Headings)
        assert len(headings.h1) == 1
        assert "XT-100" in headings.h1[0]
        assert len(headings.h2) >= 4  # 产品概述, 核心功能, 技术规格, 用户评价, 相关产品
        assert len(headings.h3) >= 2

    def test_extract_headings_no_headings_page(self):
        html = _read_fixture("minimal_page.html")
        parser = HtmlParser(html, "https://example.com")
        headings = parser.extract_headings()
        assert headings.h1 == []
        assert headings.h2 == []

    def test_extract_headings_blog_page(self):
        html = _read_fixture("no_structured_data.html")
        parser = HtmlParser(html, "https://example.com")
        headings = parser.extract_headings()
        assert len(headings.h1) == 1
        assert "Gardening" in headings.h1[0]
        assert len(headings.h2) == 3


class TestExtractTextBlocks:
    def test_extract_text_blocks_product_page(self):
        html = _read_fixture("example_com_product.html")
        parser = HtmlParser(html, "https://example.com/product/xt-100")
        blocks = parser.extract_text_blocks()
        assert isinstance(blocks, list)
        assert len(blocks) > 0
        # Each block must be a valid TextBlock
        for block in blocks:
            assert isinstance(block, TextBlock)
            assert block.evidence_ref.startswith("block_")
            assert len(block.text) >= 20
            assert block.type in ("paragraph", "section", "list", "heading")

    def test_text_block_evidence_refs_unique(self):
        html = _read_fixture("example_com_product.html")
        parser = HtmlParser(html, "https://example.com/product/xt-100")
        blocks = parser.extract_text_blocks()
        refs = [b.evidence_ref for b in blocks]
        assert len(refs) == len(set(refs)), "evidence_refs must be unique"

    def test_text_blocks_not_empty(self):
        html = _read_fixture("example_com_product.html")
        parser = HtmlParser(html, "https://example.com/product/xt-100")
        blocks = parser.extract_text_blocks()
        for block in blocks:
            assert block.text.strip(), f"Block {block.evidence_ref} has empty text"

    def test_minimal_page_has_paragraph(self):
        html = _read_fixture("minimal_page.html")
        parser = HtmlParser(html, "https://example.com")
        blocks = parser.extract_text_blocks()
        assert len(blocks) == 1
        assert blocks[0].text == "Just a simple page with minimal content."

    def test_empty_html_no_blocks(self):
        html = "<html><body></body></html>"
        parser = HtmlParser(html, "https://example.com")
        blocks = parser.extract_text_blocks()
        assert blocks == []


class TestExtractJsonLd:
    def test_extract_json_ld_product_page(self):
        html = _read_fixture("example_com_product.html")
        parser = HtmlParser(html, "https://example.com/product/xt-100")
        json_ld = parser.extract_json_ld()
        assert isinstance(json_ld, list)
        assert len(json_ld) == 2  # Product + BreadcrumbList

        # First should be Product
        product_schema = [s for s in json_ld if s.schema_type == "Product"]
        assert len(product_schema) == 1
        assert product_schema[0].evidence_ref == "schema_001"
        assert product_schema[0].raw["name"] == "XT-100 智能手表"

        # BreadcrumbList
        breadcrumb = [s for s in json_ld if s.schema_type == "BreadcrumbList"]
        assert len(breadcrumb) == 1

    def test_json_ld_evidence_refs_unique(self):
        html = _read_fixture("example_com_product.html")
        parser = HtmlParser(html, "https://example.com/product/xt-100")
        json_ld = parser.extract_json_ld()
        refs = [s.evidence_ref for s in json_ld]
        assert len(refs) == len(set(refs))

    def test_no_json_ld_returns_empty(self):
        html = _read_fixture("no_structured_data.html")
        parser = HtmlParser(html, "https://example.com")
        json_ld = parser.extract_json_ld()
        assert json_ld == []

    def test_minimal_page_no_json_ld(self):
        html = _read_fixture("minimal_page.html")
        parser = HtmlParser(html, "https://example.com")
        json_ld = parser.extract_json_ld()
        assert json_ld == []

    def test_malformed_json_ld_skipped(self):
        html = """<html><head>
        <script type="application/ld+json">{invalid json!!!}</script>
        </head><body></body></html>"""
        parser = HtmlParser(html, "https://example.com")
        json_ld = parser.extract_json_ld()
        assert json_ld == []


class TestExtractLinks:
    def test_extract_links_product_page(self):
        html = _read_fixture("example_com_product.html")
        parser = HtmlParser(html, "https://example.com/product/xt-100")
        links = parser.extract_links()
        assert isinstance(links, LinksInfo)
        assert links.internal > 0
        assert links.external > 0
        assert links.internal + links.external > 5

    def test_no_links_returns_zero(self):
        html = "<html><body><p>No links</p></body></html>"
        parser = HtmlParser(html, "https://example.com")
        links = parser.extract_links()
        assert links.internal == 0
        assert links.external == 0


class TestParseMethod:
    """Test the aggregate parse() method."""

    def test_parse_returns_dict_with_all_keys(self):
        html = _read_fixture("example_com_product.html")
        parser = HtmlParser(html, "https://example.com/product/xt-100")
        data = parser.parse()
        expected_keys = {
            "title", "meta_description", "canonical", "lang",
            "headings", "text_blocks", "json_ld", "links",
        }
        assert set(data.keys()) == expected_keys

    def test_parse_no_structured_data_page(self):
        html = _read_fixture("no_structured_data.html")
        parser = HtmlParser(html, "https://example.com")
        data = parser.parse()
        assert data["title"] is not None
        assert data["json_ld"] == []
        assert len(data["text_blocks"]) > 0
