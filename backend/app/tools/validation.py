"""Deterministic source URL and report citation validation utilities."""

from __future__ import annotations

import re
from typing import Any
from urllib.parse import urlparse

from pydantic import BaseModel, Field

CITATION_DISCLAIMER = (
    "Syntactic URL validation and citation matching confirm link presence only; "
    "they do not verify that the linked page contents support a claim."
)

_URL_PATTERN = re.compile(r"https?://[^\s\)\]>\"'<]+")
_REFERENCES_HEADING_PATTERN = re.compile(r"^#{1,6}\s*references\b", re.IGNORECASE | re.MULTILINE)


class SourceValidationResult(BaseModel):
    """Result of validating retrieved source URLs."""

    total_sources: int = 0
    valid_urls: list[str] = Field(default_factory=list)
    empty_url_indices: list[int] = Field(default_factory=list)
    malformed_urls: list[str] = Field(default_factory=list)
    duplicate_url_count: int = 0
    all_urls_valid: bool = True


class CitationValidationResult(BaseModel):
    """Deterministic citation coverage and URL correspondence summary."""

    source_validation: SourceValidationResult = Field(default_factory=SourceValidationResult)
    cited_source_urls: list[str] = Field(default_factory=list)
    uncited_source_urls: list[str] = Field(default_factory=list)
    unmatched_report_urls: list[str] = Field(default_factory=list)
    has_references_section: bool = False
    citation_coverage: float = 0.0
    citation_coverage_percent: float = 0.0
    disclaimer: str = CITATION_DISCLAIMER


def is_valid_http_url(url: str) -> bool:
    """Return True if the string is a syntactically valid HTTP/HTTPS URL."""
    cleaned = url.strip()
    if not cleaned or any(ch.isspace() for ch in cleaned):
        return False

    parsed = urlparse(cleaned)
    if parsed.scheme not in {"http", "https"}:
        return False
    if not parsed.netloc:
        return False

    try:
        _ = parsed.port
    except ValueError:
        return False

    host = parsed.hostname or ""
    if not host:
        return False
    if host != "localhost":
        if "." not in host:
            return False
        labels = host.split(".")
        if any(not label for label in labels):
            return False
    return True


def _normalize_url(url: str) -> str:
    """Normalize scheme, hostname casing, and trailing slash for URL matching."""
    cleaned = url.strip()
    parsed = urlparse(cleaned)
    if parsed.scheme and parsed.netloc:
        normalized_path = parsed.path.rstrip("/")
        rebuilt = f"{parsed.scheme.lower()}://{parsed.netloc.lower()}{normalized_path}"
        if parsed.query:
            rebuilt = f"{rebuilt}?{parsed.query}"
        return rebuilt
    return cleaned.rstrip("/")


def extract_urls_from_text(text: str) -> list[str]:
    """Extract unique HTTP/HTTPS URLs from report text in appearance order."""
    seen: set[str] = set()
    urls: list[str] = []
    for match in _URL_PATTERN.findall(text):
        cleaned = match.rstrip(".,;:*")
        if cleaned and cleaned not in seen:
            seen.add(cleaned)
            urls.append(cleaned)
    return urls


def validate_sources(sources: list[dict[str, Any]]) -> SourceValidationResult:
    """Validate retrieved source URLs for emptiness, syntax, and duplicates."""
    valid_urls: list[str] = []
    seen_normalized: set[str] = set()
    empty_url_indices: list[int] = []
    malformed_urls: list[str] = []
    duplicate_url_count = 0

    for index, source in enumerate(sources, start=1):
        raw_url = str(source.get("url") or "").strip()
        if not raw_url:
            empty_url_indices.append(index)
            continue

        if is_valid_http_url(raw_url):
            norm = _normalize_url(raw_url)
            if norm not in seen_normalized:
                seen_normalized.add(norm)
                valid_urls.append(raw_url)
            else:
                duplicate_url_count += 1
        else:
            malformed_urls.append(raw_url)

    return SourceValidationResult(
        total_sources=len(sources),
        valid_urls=valid_urls,
        empty_url_indices=empty_url_indices,
        malformed_urls=malformed_urls,
        duplicate_url_count=duplicate_url_count,
        all_urls_valid=not empty_url_indices and not malformed_urls,
    )


def analyze_report_citations(
    report: str,
    sources: list[dict[str, Any]],
) -> CitationValidationResult:
    """Check whether report URLs and References match retrieved source URLs."""
    source_validation = validate_sources(sources)
    valid_source_urls = source_validation.valid_urls
    normalized_to_source = {_normalize_url(url): url for url in valid_source_urls}

    report_urls = extract_urls_from_text(report)
    cited_norm_set: set[str] = set()
    unmatched_report_urls: list[str] = []

    for report_url in report_urls:
        norm = _normalize_url(report_url)
        if norm in normalized_to_source:
            cited_norm_set.add(norm)
        else:
            unmatched_report_urls.append(report_url)

    cited_source_urls = [
        url for url in valid_source_urls if _normalize_url(url) in cited_norm_set
    ]
    uncited_source_urls = [
        url for url in valid_source_urls if _normalize_url(url) not in cited_norm_set
    ]

    total_valid = len(valid_source_urls)
    coverage = (len(cited_source_urls) / total_valid) if total_valid > 0 else 0.0
    has_references = bool(_REFERENCES_HEADING_PATTERN.search(report))

    return CitationValidationResult(
        source_validation=source_validation,
        cited_source_urls=cited_source_urls,
        uncited_source_urls=uncited_source_urls,
        unmatched_report_urls=unmatched_report_urls,
        has_references_section=has_references,
        citation_coverage=round(coverage, 4),
        citation_coverage_percent=round(coverage * 100, 1),
    )
