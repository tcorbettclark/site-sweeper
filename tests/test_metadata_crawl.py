from __future__ import annotations

import asyncio
import functools
import io
import threading
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

import pytest
from rich.console import Console

from site_sweeper_cli.crawler import crawl
from site_sweeper_cli.metadata import (
    OFF,
    ChecksConfig,
    DEFAULT_SEVERITIES,
    load_checks_config,
)

FIXTURE = Path(__file__).parent / "fixtures" / "site"
CONFIG = Path(__file__).parent / "fixtures" / "site-sweeper.toml"


class _QuietHandler(SimpleHTTPRequestHandler):
    def log_message(self, *args):  # noqa: D401 - silence test server
        pass


@pytest.fixture(scope="module")
def site_url():
    handler = functools.partial(_QuietHandler, directory=str(FIXTURE))
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{httpd.server_address[1]}"
    finally:
        httpd.shutdown()
        thread.join(timeout=5)


def _console() -> Console:
    return Console(file=io.StringIO(), force_terminal=False)


def _crawl(start_url: str, config: ChecksConfig, *, traverse: bool = True):
    return asyncio.run(
        crawl(
            start_url,
            delay_ms=0,
            check_canonical=False,
            check_external=False,
            take_screenshots=False,
            sizes=["desktop"],
            traverse=traverse,
            checks_config=config,
            console=_console(),
        )
    )


def _path(url: str) -> str:
    return urlparse(url).path


def _findings_by_path(page_findings: dict) -> dict[str, set[str]]:
    return {
        _path(url): {finding.check_id for finding in findings}
        for url, findings in page_findings.items()
    }


def only(check_id: str, severity: str = "note") -> ChecksConfig:
    severities = {check: OFF for check in DEFAULT_SEVERITIES}
    severities[check_id] = severity
    return ChecksConfig(severities=severities)


@pytest.fixture(scope="module")
def default_result(site_url):
    config = load_checks_config(str(CONFIG))
    return site_url, _crawl(site_url + "/", config)


def test_fixture_produces_exactly_the_expected_findings(default_result):
    site_url, result = default_result
    by_path = _findings_by_path(result.metadata_findings)

    assert by_path == {
        "/no-metadata/": {
            "title-missing",
            "description-missing",
            "h1-missing",
        },
        "/heading-skip/": {"heading-skip"},
    }
    # Clean pages, and the ignored page, produce no per-page findings.
    for path in (
        "/",
        "/shared-title-a/",
        "/shared-title-b/",
        "/shared-description-a/",
        "/shared-description-b/",
        "/h1-not-in-title/",
        "/h1-in-title/",
        "/ignored/",
    ):
        assert path not in by_path


def test_duplicate_findings_list_every_url_in_the_group(default_result):
    site_url, result = default_result
    by_check = {finding.check_id: finding for finding in result.site_findings}

    assert set(by_check) == {"title-duplicate", "description-duplicate"}

    title_group = by_check["title-duplicate"]
    assert {_path(url) for url in title_group.urls} == {
        "/shared-title-a/",
        "/shared-title-b/",
    }

    description_group = by_check["description-duplicate"]
    assert {_path(url) for url in description_group.urls} == {
        "/shared-description-a/",
        "/shared-description-b/",
    }


def test_clean_and_ignored_pages_have_no_findings(default_result):
    site_url, result = default_result
    by_path = _findings_by_path(result.metadata_findings)
    assert by_path.get("/", set()) == set()
    assert "/ignored/" not in by_path


def test_missing_and_duplicate_findings_are_errors(default_result):
    site_url, result = default_result
    assert result.has_metadata_errors() is True


def test_title_h1_mismatch_is_off_by_default(site_url):
    result = _crawl(site_url + "/h1-not-in-title/", ChecksConfig(), traverse=False)
    assert "title-h1-mismatch" not in {
        finding.check_id
        for findings in result.metadata_findings.values()
        for finding in findings
    }


def test_title_h1_mismatch_on_flags_only_the_mismatched_page(site_url):
    config = only("title-h1-mismatch")

    mismatched = _crawl(site_url + "/h1-not-in-title/", config, traverse=False)
    assert _findings_by_path(mismatched.metadata_findings) == {
        "/h1-not-in-title/": {"title-h1-mismatch"}
    }

    matched = _crawl(site_url + "/h1-in-title/", config, traverse=False)
    assert _findings_by_path(matched.metadata_findings) == {}


def test_all_checks_off_behaves_like_the_previous_release(site_url):
    config = ChecksConfig(severities={check: OFF for check in DEFAULT_SEVERITIES})
    result = _crawl(site_url + "/", config)
    assert result.metadata_findings == {}
    assert result.site_findings == []
    assert result.has_metadata_errors() is False
