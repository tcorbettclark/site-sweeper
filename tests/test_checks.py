from __future__ import annotations

from site_sweeper_cli.checks import _urls_match_ignoring_alias
from site_sweeper_cli.crawler import _resolve_alias


def test_root_without_trailing_slash_matches_canonical_with_slash() -> None:
    # Regression: page https://host:8000 has an empty urlparse path while the
    # canonical origin https://example.com/ has "/". They are the same page.
    assert _urls_match_ignoring_alias(
        "https://alice.machine:8000",
        "https://corbettclark.com/",
        "https://alice.machine:8000",
        ["https://corbettclark.com"],
    )


def test_matching_path_under_alias_still_matches() -> None:
    assert _urls_match_ignoring_alias(
        "https://alice.machine:8000/about/",
        "https://corbettclark.com/about/",
        "https://alice.machine:8000",
        ["https://corbettclark.com"],
    )


def test_different_paths_do_not_match() -> None:
    assert not _urls_match_ignoring_alias(
        "https://alice.machine:8000/about/",
        "https://corbettclark.com/contact/",
        "https://alice.machine:8000",
        ["https://corbettclark.com"],
    )


def test_unrelated_hostname_does_not_match() -> None:
    assert not _urls_match_ignoring_alias(
        "https://alice.machine:8000/",
        "https://elsewhere.example/",
        "https://alice.machine:8000",
        ["https://corbettclark.com"],
    )


def test_resolve_alias_keeps_root_trailing_slash() -> None:
    assert (
        _resolve_alias(
            "https://alice.machine:8000",
            "https://alice.machine:8000",
            ["https://corbettclark.com"],
        )
        == "https://corbettclark.com/"
    )
