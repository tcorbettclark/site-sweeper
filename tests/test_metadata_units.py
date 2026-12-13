from __future__ import annotations

from site_sweeper_cli.crawler import PageResult
from site_sweeper_cli.metadata import (
    ERROR,
    OFF,
    ChecksConfig,
    DEFAULT_SEVERITIES,
    duplicate_key,
    evaluate_metadata,
    evaluate_page_metadata,
    has_errors,
    load_checks_config,
    normalize_text,
    truncate_value,
)

LONG_TITLE = "A shared title for every page"


def page(
    url: str,
    title: str | None = None,
    description: str | None = None,
    headings: list[int] | None = None,
    h1_texts: list[str] | None = None,
    canonical: str | None = None,
    status: int | None = 200,
    is_html: bool = True,
) -> PageResult:
    return PageResult(
        url=url,
        status=status,
        canonical=canonical,
        is_html=is_html,
        title=title,
        description=description,
        headings=headings or [],
        h1_texts=h1_texts or [],
        metadata_checked=True,
    )


def ids_for(page_findings: dict, url: str) -> set[str]:
    return {finding.check_id for finding in page_findings.get(url, [])}


def all_off() -> ChecksConfig:
    return ChecksConfig(severities={check: OFF for check in DEFAULT_SEVERITIES})


# -- normalisation ---------------------------------------------------------


def test_normalize_collapses_whitespace_and_trims() -> None:
    assert normalize_text("  Hello \n\t World  ") == "Hello World"
    assert normalize_text(None) == ""


def test_duplicate_key_ignores_case_for_grouping() -> None:
    assert duplicate_key("Hello  World") == duplicate_key("hello world")


def test_truncate_value_uses_ellipsis_at_limit() -> None:
    value = "x" * 100
    truncated = truncate_value(value)
    assert len(truncated) == 80
    assert truncated.endswith("\u2026")


# -- per-page checks -------------------------------------------------------


def test_missing_title_description_and_h1() -> None:
    findings, _ = evaluate_metadata(
        [page("https://example.com/p/", headings=[])], ChecksConfig()
    )
    assert ids_for(findings, "https://example.com/p/") == {
        "title-missing",
        "description-missing",
        "h1-missing",
    }


def test_title_and_description_length_boundaries() -> None:
    cases = {
        14: True,
        15: False,
        65: False,
        66: True,
    }
    for length, flagged in cases.items():
        config = all_off()
        config.severities["title-length"] = "note"
        findings, _ = evaluate_metadata(
            [page("https://example.com/p/", title="t" * length)], config
        )
        assert (
            "title-length" in ids_for(findings, "https://example.com/p/")
        ) is flagged

    for length, flagged in {49: True, 50: False, 160: False, 161: True}.items():
        config = all_off()
        config.severities["description-length"] = "note"
        findings, _ = evaluate_metadata(
            [page("https://example.com/p/", description="d" * length)], config
        )
        assert (
            "description-length" in ids_for(findings, "https://example.com/p/")
        ) is flagged


def test_empty_title_and_description_count_as_missing() -> None:
    findings, _ = evaluate_metadata(
        [page("https://example.com/p/", title="   ", description="  ")],
        ChecksConfig(),
    )
    assert {"title-missing", "description-missing"} <= ids_for(
        findings, "https://example.com/p/"
    )


def test_heading_skip_and_multiple_h1() -> None:
    _, _ = evaluate_metadata([], ChecksConfig())

    config = all_off()
    for check in ("heading-skip", "h1-multiple", "h1-missing"):
        config.severities[check] = "warn"

    skip, _ = evaluate_metadata(
        [page("https://example.com/s/", headings=[1, 3])], config
    )
    assert ids_for(skip, "https://example.com/s/") == {"heading-skip"}

    fine, _ = evaluate_metadata(
        [page("https://example.com/f/", headings=[1, 2, 3])], config
    )
    assert ids_for(fine, "https://example.com/f/") == set()

    multiple, _ = evaluate_metadata(
        [page("https://example.com/m/", headings=[1, 1])], config
    )
    assert "h1-multiple" in ids_for(multiple, "https://example.com/m/")


def test_title_h1_mismatch_on_and_off() -> None:
    title = "A page title about something else"
    headings = [1]
    h1_texts = ["Different Heading"]

    off_findings = evaluate_page_metadata(
        "https://example.com/p/", title, None, h1_texts, headings, ChecksConfig()
    )
    assert "title-h1-mismatch" not in {f.check_id for f in off_findings}

    config = all_off()
    config.severities["title-h1-mismatch"] = "note"
    on_findings = evaluate_page_metadata(
        "https://example.com/p/", title, None, h1_texts, headings, config
    )
    assert "title-h1-mismatch" in {f.check_id for f in on_findings}

    contains_findings = evaluate_page_metadata(
        "https://example.com/p/",
        "A prefix \u2014 Different Heading",
        None,
        h1_texts,
        headings,
        config,
    )
    assert "title-h1-mismatch" not in {f.check_id for f in contains_findings}


# -- crawl-wide checks -----------------------------------------------------


def test_single_duplicate_finding_lists_every_page() -> None:
    pages = [
        page(f"https://example.com/page-{i}/", title=LONG_TITLE)
        for i in range(19)
    ]
    _, site_findings = evaluate_metadata(pages, ChecksConfig())

    assert len(site_findings) == 1
    finding = site_findings[0]
    assert finding.check_id == "title-duplicate"
    assert finding.severity == ERROR
    assert len(finding.urls) == 19
    assert has_errors({}, site_findings) is True


def test_duplicate_comparison_ignores_case_but_reports_original() -> None:
    pages = [
        page("https://example.com/a/", title="A Shared Title For Pages"),
        page("https://example.com/b/", title="a shared title for pages"),
    ]
    _, site_findings = evaluate_metadata(pages, ChecksConfig())
    assert len(site_findings) == 1
    assert site_findings[0].check_id == "title-duplicate"
    assert site_findings[0].value == "A Shared Title For Pages"


def test_pages_sharing_a_canonical_are_not_duplicates() -> None:
    canonical = "https://example.com/page/"
    pages = [
        page("https://example.com/page", title=LONG_TITLE, canonical=canonical),
        page("https://example.com/page/", title=LONG_TITLE, canonical=canonical),
    ]
    _, site_findings = evaluate_metadata(pages, ChecksConfig())
    assert site_findings == []


def test_all_checks_off_produces_no_findings() -> None:
    pages = [
        page("https://example.com/a/", title=None, headings=[]),
        page("https://example.com/b/", title=LONG_TITLE),
        page("https://example.com/c/", title=LONG_TITLE),
    ]
    findings, site_findings = evaluate_metadata(pages, all_off())
    assert findings == {}
    assert site_findings == []
    assert has_errors(findings, site_findings) is False


def test_ignored_pages_are_not_reported() -> None:
    config = ChecksConfig(ignore=["/ignored/", "/wip/*"])
    pages = [
        page("https://example.com/ignored/", title=None, headings=[]),
        page("https://example.com/wip/draft/", title=None, headings=[]),
        page("https://example.com/kept/", title="A perfectly ordinary page"),
    ]
    findings, _ = evaluate_metadata(pages, config)
    assert "https://example.com/ignored/" not in findings
    assert "https://example.com/wip/draft/" not in findings
    assert "https://example.com/kept/" in findings


def test_error_pages_are_not_evaluated() -> None:
    findings, _ = evaluate_metadata(
        [
            page(
                "https://example.com/missing/",
                title=None,
                headings=[],
                status=404,
            )
        ],
        ChecksConfig(),
    )
    assert findings == {}


# -- config loading --------------------------------------------------------


def test_load_config_overrides_severities_and_ignore(tmp_path) -> None:
    config_file = tmp_path / "site-sweeper.toml"
    config_file.write_text(
        """
ignore = ["/not-found/"]
title_h1 = true

[checks]
title-missing = "warn"
h1-missing = "off"
"""
    )
    config = load_checks_config(str(config_file))
    assert config.severity("title-missing") == "warn"
    assert config.severity("h1-missing") == OFF
    # Absent keys keep their defaults.
    assert config.severity("description-missing") == DEFAULT_SEVERITIES[
        "description-missing"
    ]
    # title_h1 turns the convention on at its note default.
    assert config.severity("title-h1-mismatch") == "note"
    assert config.ignore == ["/not-found/"]


def test_checks_table_overrides_title_h1_default(tmp_path) -> None:
    config_file = tmp_path / "site-sweeper.toml"
    config_file.write_text(
        """
title_h1 = true

[checks]
title-h1-mismatch = "error"
"""
    )
    config = load_checks_config(str(config_file))
    assert config.severity("title-h1-mismatch") == ERROR


def test_unknown_check_id_is_rejected(tmp_path) -> None:
    config_file = tmp_path / "site-sweeper.toml"
    config_file.write_text(
        """
[checks]
not-a-check = "warn"
"""
    )
    try:
        load_checks_config(str(config_file))
    except ValueError as exc:
        assert "Unknown check id" in str(exc)
    else:  # pragma: no cover - the assertion above should fail first
        raise AssertionError("expected ValueError")


def test_invalid_severity_is_rejected(tmp_path) -> None:
    config_file = tmp_path / "site-sweeper.toml"
    config_file.write_text(
        """
[checks]
title-missing = "fatal"
"""
    )
    try:
        load_checks_config(str(config_file))
    except ValueError as exc:
        assert "Invalid severity" in str(exc)
    else:  # pragma: no cover
        raise AssertionError("expected ValueError")


def test_missing_default_config_yields_defaults(tmp_path) -> None:
    config = load_checks_config(cwd=tmp_path)
    assert config.severities == DEFAULT_SEVERITIES
    assert config.ignore == []
