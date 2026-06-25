"""
CLI tool for testing page evidence extraction on a single URL.

Usage::
    cd apps/api
    python -m app.page_evidence.cli --url https://example.com
    python -m app.page_evidence.cli --url https://example.com --pretty
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys

from app.page_evidence.evidence_builder import EvidenceBuilder
from app.page_evidence.schemas import PageEvidencePack


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Extract page evidence from a URL (Role B CLI)",
    )
    parser.add_argument(
        "--url",
        required=True,
        help="The URL to analyze (e.g. https://example.com)",
    )
    parser.add_argument(
        "--pretty",
        action="store_true",
        default=True,
        help="Pretty-print the JSON output (default: True)",
    )
    parser.add_argument(
        "--compact",
        action="store_true",
        help="Output compact JSON (no indentation)",
    )
    args = parser.parse_args()

    builder = EvidenceBuilder()
    pack: PageEvidencePack = asyncio.run(builder.build(args.url))

    indent = None if args.compact else 2
    # Use TypeAdapter for proper JSON schema validation output
    from pydantic import TypeAdapter

    adapter = TypeAdapter(PageEvidencePack)
    json_str = adapter.dump_json(pack, indent=indent)

    if isinstance(json_str, bytes):
        json_str = json_str.decode("utf-8")

    print(json_str)

    # Exit non-zero if there were errors
    if pack.errors:
        sys.exit(1)


if __name__ == "__main__":
    main()
