"""Unit tests for deterministic source URL and report citation validation."""

from __future__ import annotations

from app.tools.validation import (
    CITATION_DISCLAIMER,
    analyze_report_citations,
    is_valid_http_url,
    validate_sources,
)


def test_source_url_validation_detects_empty_and_malformed_urls() -> None:
    """validate_sources should distinguish valid, empty, and malformed URLs."""
    assert is_valid_http_url("https://example.com/research") is True
    assert is_valid_http_url("http://localhost:8000/test") is True
    assert is_valid_http_url("ftp://example.com/file") is False
    assert is_valid_http_url("not-a-url") is False
    assert is_valid_http_url("") is False

    sources = [
        {"title": "Valid 1", "url": "https://example.com/a", "content": "A", "score": 0.9},
        {"title": "Empty", "url": "   ", "content": "B", "score": 0.8},
        {"title": "Malformed", "url": "htp:/broken-url", "content": "C", "score": 0.7},
        {"title": "Valid 2", "url": "https://example.org/b", "content": "D", "score": 0.6},
    ]

    result = validate_sources(sources)

    assert result.total_sources == 4
    assert result.valid_urls == ["https://example.com/a", "https://example.org/b"]
    assert result.empty_url_indices == [2]
    assert result.malformed_urls == ["htp:/broken-url"]
    assert result.all_urls_valid is False


def test_citation_coverage_and_reference_matching() -> None:
    """analyze_report_citations should compute citation coverage and detect unmatched URLs."""
    sources = [
        {"title": "Source 1", "url": "https://example.com/one/", "content": "One", "score": 0.9},
        {"title": "Source 2", "url": "https://example.com/two", "content": "Two", "score": 0.8},
    ]
    report = (
        "## Executive Summary\n"
        "Claim supported by [Source 1](https://example.com/one).\n"
        "Another external link https://invented.example.com/fake.\n\n"
        "## References\n"
        "- Source 1: https://example.com/one\n"
    )

    result = analyze_report_citations(report, sources)

    assert result.cited_source_urls == ["https://example.com/one/"]
    assert result.uncited_source_urls == ["https://example.com/two"]
    assert result.unmatched_report_urls == ["https://invented.example.com/fake"]
    assert result.has_references_section is True
    assert result.citation_coverage == 0.5
    assert result.citation_coverage_percent == 50.0
    assert result.disclaimer == CITATION_DISCLAIMER


def test_citation_coverage_handles_missing_references_and_no_sources() -> None:
    """analyze_report_citations should handle zero sources and missing References safely."""
    result = analyze_report_citations("## Executive Summary\nNo sources.", [])

    assert result.source_validation.total_sources == 0
    assert result.has_references_section is False
    assert result.citation_coverage == 0.0
    assert result.citation_coverage_percent == 0.0


def test_duplicate_sources_and_invalid_hostnames_do_not_distort_coverage() -> None:
    """Duplicate source URLs (including trailing slash/case variants) should count once."""
    assert is_valid_http_url("https://.com") is False
    assert is_valid_http_url("https://example..com") is False
    assert is_valid_http_url("https://example.com:badport") is False

    sources = [
        {"title": "Primary", "url": "https://Example.com/paper/", "content": "A", "score": 0.9},
        {"title": "Duplicate", "url": "https://example.com/paper", "content": "A", "score": 0.8},
        {"title": "Second", "url": "https://example.org/study", "content": "B", "score": 0.7},
    ]
    report = (
        "## Executive Summary\n"
        "Finding from https://example.com/paper.\n\n"
        "## References\n"
        "- https://example.com/paper\n"
    )

    result = analyze_report_citations(report, sources)

    assert result.source_validation.duplicate_url_count == 1
    assert len(result.source_validation.valid_urls) == 2
    assert len(result.cited_source_urls) == 1
    assert result.citation_coverage == 0.5
    assert result.citation_coverage_percent == 50.0
