"""Checks for page titles, meta descriptions and headings.

The checks here are deliberately free of any judgement about wording,
keywords or ranking.  They answer questions that can only be answered for
the crawl as a whole (is every title unique?) or that are cheap to answer
once the page has been fetched (is there an ``h1``?).

Duplicate checks are a property of the crawl, so they are evaluated in a
second pass after every page has been fetched.  The extracted metadata is
kept on each :class:`~site_sweeper_cli.crawler.PageResult`, so no second
fetch is required.
"""

from __future__ import annotations

import tomllib
from dataclasses import dataclass, field
from fnmatch import fnmatch
from pathlib import Path
from urllib.parse import urlparse

from playwright.async_api import Page

# ---------------------------------------------------------------------------
# Severities
# ---------------------------------------------------------------------------

OFF = "off"
NOTE = "note"
WARN = "warn"
ERROR = "error"

VALID_SEVERITIES = {OFF, NOTE, WARN, ERROR}

#: The default severity for every check.  A site can override any of these
#: through the ``[checks]`` table of its config file.
DEFAULT_SEVERITIES: dict[str, str] = {
    "title-missing": ERROR,
    "title-length": NOTE,
    "title-duplicate": ERROR,
    "description-missing": WARN,
    "description-length": NOTE,
    "description-duplicate": WARN,
    "h1-missing": WARN,
    "h1-multiple": WARN,
    "heading-skip": NOTE,
    # A house convention, not a general truth: off unless explicitly enabled
    # via ``title_h1 = true``.
    "title-h1-mismatch": OFF,
}

CHECK_IDS = tuple(DEFAULT_SEVERITIES)

TITLE_MIN = 15
TITLE_MAX = 65
DESCRIPTION_MIN = 50
DESCRIPTION_MAX = 160
DUPLICATE_VALUE_LIMIT = 80

CONFIG_FILENAME = "site-sweeper.toml"


# ---------------------------------------------------------------------------
# Findings
# ---------------------------------------------------------------------------


@dataclass
class Finding:
    """A single metadata finding.

    ``url`` is the page a per-page finding belongs to.  Crawl-wide findings
    (the duplicate checks) have no single page; they list every URL in
    ``urls`` and the shared ``value`` instead.
    """

    check_id: str
    severity: str
    message: str
    url: str | None = None
    urls: list[str] = field(default_factory=list)
    value: str | None = None

    @property
    def is_site_wide(self) -> bool:
        return self.url is None and bool(self.urls)


# ---------------------------------------------------------------------------
# Normalisation helpers
# ---------------------------------------------------------------------------


def normalize_text(value: str | None) -> str:
    """Collapse runs of whitespace and trim.  Case is preserved."""
    if not value:
        return ""
    return " ".join(value.split())


def duplicate_key(value: str | None) -> str:
    """Key used to group duplicate values.

    Whitespace is collapsed and trimmed and case is ignored when grouping, so
    that two titles differing only in case are reported as a duplicate.  The
    original (whitespace-normalised) text is preserved for the report; it is
    never lowercased into the output.
    """
    return normalize_text(value).casefold()


def truncate_value(value: str, limit: int = DUPLICATE_VALUE_LIMIT) -> str:
    """Truncate ``value`` to ``limit`` characters, ending in an ellipsis."""
    if len(value) <= limit:
        return value
    return value[: limit - 1] + "\u2026"


# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------


@dataclass
class ChecksConfig:
    severities: dict[str, str] = field(
        default_factory=lambda: dict(DEFAULT_SEVERITIES)
    )
    ignore: list[str] = field(default_factory=list)
    title_h1: bool = False

    def severity(self, check_id: str) -> str:
        return self.severities.get(check_id, OFF)

    def is_enabled(self, check_id: str) -> bool:
        return self.severity(check_id) != OFF

    def is_ignored(self, url: str) -> bool:
        if not self.ignore:
            return False
        parsed = urlparse(url)
        path = parsed.path or "/"
        candidates = {
            url,
            path,
            path.rstrip("/") or "/",
            path if path.endswith("/") else path + "/",
        }
        return any(
            fnmatch(candidate, pattern)
            for pattern in self.ignore
            for candidate in candidates
        )


def _coerce_severity(check_id: str, value: object) -> str:
    if not isinstance(value, str) or value.lower() not in VALID_SEVERITIES:
        raise ValueError(
            f"Invalid severity {value!r} for check '{check_id}'; "
            f"expected one of {', '.join(sorted(VALID_SEVERITIES))}"
        )
    return value.lower()


def find_config_path(explicit: str | None, cwd: str | Path = ".") -> Path | None:
    if explicit:
        path = Path(explicit)
        if not path.is_file():
            raise FileNotFoundError(f"Config file not found: {path}")
        return path
    candidate = Path(cwd) / CONFIG_FILENAME
    if candidate.is_file():
        return candidate
    return None


def load_checks_config(
    explicit_path: str | None = None, cwd: str | Path = "."
) -> ChecksConfig:
    """Load the ``[checks]`` configuration.

    A missing config file (when no explicit path is given) yields the default
    severities.  With an explicit path, a missing file raises.
    """
    config = ChecksConfig()
    path = find_config_path(explicit_path, cwd)
    if path is None:
        return config

    with path.open("rb") as handle:
        data = tomllib.load(handle)

    checks = data.get("checks", {})
    if not isinstance(checks, dict):
        raise ValueError("'checks' must be a table in the config file")

    for check_id, value in checks.items():
        if check_id not in DEFAULT_SEVERITIES:
            raise ValueError(
                f"Unknown check id '{check_id}'; expected one of "
                f"{', '.join(CHECK_IDS)}"
            )
        config.severities[check_id] = _coerce_severity(check_id, value)

    config.title_h1 = bool(data.get("title_h1", False))
    if config.title_h1 and "title-h1-mismatch" not in checks:
        # Enabling the convention turns it on at its (note) default severity,
        # unless the checks table says otherwise.
        config.severities["title-h1-mismatch"] = NOTE

    ignore = data.get("ignore", [])
    if not isinstance(ignore, list) or not all(
        isinstance(item, str) for item in ignore
    ):
        raise ValueError("'ignore' must be a list of URL patterns")
    config.ignore = list(ignore)

    return config


# ---------------------------------------------------------------------------
# Extraction
# ---------------------------------------------------------------------------


@dataclass
class ExtractedMetadata:
    title: str | None = None
    description: str | None = None
    headings: list[int] = field(default_factory=list)
    h1_texts: list[str] = field(default_factory=list)


async def extract_page_metadata(page: Page) -> ExtractedMetadata:
    """Extract title, description, heading levels and h1 texts from a page."""
    data = await page.evaluate(
        """() => {
            const titleEl = document.querySelector('title');
            const descEl = document.querySelector('meta[name="description" i]');
            const headingEls = Array.from(
                document.querySelectorAll('h1, h2, h3, h4, h5, h6')
            );
            return {
                title: titleEl ? titleEl.textContent : null,
                description: descEl ? descEl.getAttribute('content') : null,
                headings: headingEls.map(
                    h => parseInt(h.tagName.substring(1), 10)
                ),
                h1_texts: headingEls
                    .filter(h => h.tagName === 'H1')
                    .map(h => h.textContent),
            };
        }"""
    )
    return ExtractedMetadata(
        title=data.get("title"),
        description=data.get("description"),
        headings=[int(level) for level in data.get("headings", [])],
        h1_texts=list(data.get("h1_texts", [])),
    )


# ---------------------------------------------------------------------------
# Per-page checks
# ---------------------------------------------------------------------------


def _page_message(url: str, text: str) -> str:
    return f"{url}: {text}"


def evaluate_page(
    url: str,
    title: str | None,
    description: str | None,
    headings: list[int],
    config: ChecksConfig,
) -> list[Finding]:
    findings: list[Finding] = []

    def add(check_id: str, text: str) -> None:
        severity = config.severity(check_id)
        if severity == OFF:
            return
        findings.append(
            Finding(
                check_id=check_id,
                severity=severity,
                message=_page_message(url, text),
                url=url,
            )
        )

    # -- title -------------------------------------------------------------
    normalized_title = normalize_text(title)
    if not normalized_title:
        add("title-missing", "page has no title")
    else:
        length = len(normalized_title)
        if length > TITLE_MAX or length < TITLE_MIN:
            add(
                "title-length",
                f"title is {length} characters (expected "
                f"{TITLE_MIN}\u2013{TITLE_MAX})",
            )

    # -- description -------------------------------------------------------
    normalized_description = normalize_text(description)
    if not normalized_description:
        add("description-missing", "page has no meta description")
    else:
        length = len(normalized_description)
        if length > DESCRIPTION_MAX or length < DESCRIPTION_MIN:
            add(
                "description-length",
                f"description is {length} characters (expected "
                f"{DESCRIPTION_MIN}\u2013{DESCRIPTION_MAX})",
            )

    # -- headings ----------------------------------------------------------
    h1_headings = [level for level in headings if level == 1]
    if not h1_headings:
        add("h1-missing", "page has no h1")
    elif len(h1_headings) > 1:
        add("h1-multiple", f"page has {len(h1_headings)} h1 elements")

    for previous, current in zip(headings, headings[1:]):
        if current > previous + 1:
            add(
                "heading-skip",
                f"heading level jumps from h{previous} to h{current}",
            )

    return findings


def evaluate_page_metadata(
    url: str,
    title: str | None,
    description: str | None,
    h1_texts: list[str],
    headings: list[int],
    config: ChecksConfig,
) -> list[Finding]:
    """Evaluate every per-page check, including ``title-h1-mismatch``."""
    findings = evaluate_page(url, title, description, headings, config)

    if config.is_enabled("title-h1-mismatch") and h1_texts:
        normalized_title = normalize_text(title)
        if normalized_title:
            first_h1 = normalize_text(h1_texts[0])
            if first_h1 and first_h1 not in normalized_title:
                severity = config.severity("title-h1-mismatch")
                findings.append(
                    Finding(
                        check_id="title-h1-mismatch",
                        severity=severity,
                        message=_page_message(
                            url, "title does not contain the h1 text"
                        ),
                        url=url,
                    )
                )

    return findings


# ---------------------------------------------------------------------------
# Crawl-wide checks
# ---------------------------------------------------------------------------


def evaluate_duplicates(
    pages: list, config: ChecksConfig
) -> list[Finding]:
    """Group pages by duplicate title / description and report each group."""
    findings: list[Finding] = []

    for check_id, attribute, label in (
        ("title-duplicate", "title", "title"),
        ("description-duplicate", "description", "description"),
    ):
        if not config.is_enabled(check_id):
            continue
        groups: dict[str, list] = {}
        for page in pages:
            value = normalize_text(getattr(page, attribute, None))
            key = duplicate_key(value)
            if not key:
                continue
            groups.setdefault(key, []).append(page)

        for group in groups.values():
            if len(group) < 2:
                continue
            urls = sorted(page.url for page in group)
            value = normalize_text(getattr(group[0], attribute, None))
            shown = truncate_value(value)
            severity = config.severity(check_id)
            findings.append(
                Finding(
                    check_id=check_id,
                    severity=severity,
                    message=(
                        f"{len(urls)} pages share the same {label} "
                        f'"{shown}": ' + ", ".join(urls)
                    ),
                    urls=urls,
                    value=shown,
                )
            )

    return sorted(findings, key=lambda f: (f.check_id, f.urls))


def _representative_pages(pages: list, config: ChecksConfig) -> dict[str, object]:
    """Reduce pages to one entry per canonical URL.

    Pages are compared on their canonical URLs, so ``/page`` and ``/page/``
    are not mistaken for two pages with the same title.  Pages matching the
    ignore list are dropped entirely.
    """
    by_key: dict[str, object] = {}
    for page in pages:
        if not getattr(page, "is_html", False):
            continue
        status = getattr(page, "status", None)
        if status is not None and status >= 400:
            continue
        canonical = getattr(page, "canonical", None)
        if config.is_ignored(page.url) or (canonical and config.is_ignored(canonical)):
            continue
        key = canonical or page.url
        by_key.setdefault(key, page)
    return by_key


def evaluate_metadata(
    pages: list, config: ChecksConfig
) -> tuple[dict[str, list[Finding]], list[Finding]]:
    """Evaluate all metadata checks over an already-crawled set of pages.

    Returns ``(per_page_findings, site_wide_findings)`` where the first is
    keyed by page URL.
    """
    representatives = _representative_pages(pages, config)

    page_findings: dict[str, list[Finding]] = {}
    for page in representatives.values():
        findings = evaluate_page_metadata(
            page.url,
            getattr(page, "title", None),
            getattr(page, "description", None),
            list(getattr(page, "h1_texts", []) or []),
            list(getattr(page, "headings", []) or []),
            config,
        )
        if findings:
            page_findings[page.url] = findings

    site_findings = evaluate_duplicates(
        list(representatives.values()), config
    )
    return page_findings, site_findings


def all_findings(
    page_findings: dict[str, list[Finding]], site_findings: list[Finding]
) -> list[Finding]:
    findings: list[Finding] = []
    for entries in page_findings.values():
        findings.extend(entries)
    findings.extend(site_findings)
    return findings


def has_errors(
    page_findings: dict[str, list[Finding]], site_findings: list[Finding]
) -> bool:
    return any(f.severity == ERROR for f in all_findings(page_findings, site_findings))
