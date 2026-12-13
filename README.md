# Site Sweeper

A command-line tool to sweep a website for all internal links, take screenshots, generate sitemap data, and check for broken links and canonical tag issues.

Uses [Playwright](https://playwright.dev/python/) (headless Chromium) to render pages, extract links, verify canonical tags, and capture screenshots.

![Site Sweeper demo output](demo/demo.svg)

![Site Sweeper demo](demo/demo.gif)

## Features

- **Crawl & traverse** — recursively follows all internal links from a starting URL
- **Broken link detection** — identifies internal pages returning 4xx/5xx status codes
- **Canonical tag validation** — checks for missing, mismatched, or malformed `<link rel="canonical">` tags
- **Title, description & heading checks** — verifies that every page has a unique, sensibly-sized `<title>` and meta description, and a single `<h1>` whose level structure does not skip
- **Non-canonical link detection** — flags internal links that point to non-canonical URLs (e.g. linking to `/page` when the canonical is `/page/`)
- **External link checking** — optionally verifies that external links are reachable
- **Screenshots** — captures page screenshots at configurable viewport sizes (mobile, tablet, desktop, desktop-lg)
- **Canonical links file** — writes a list of canonicalised internal paths for sitemap generation

## What it checks

Each finding names the page and has a check id and a severity. Severity is one of
`off`, `note`, `warn` or `error`; only `error` makes the exit code non-zero, and `note`
never affects it.

### Links and canonical tags

The tool already reports, in the same findings list:

- Broken internal links (4xx/5xx status or failed to load)
- Non-canonical internal links, and the canonical URL they should point at
- Missing canonical tags and other canonical-tag problems (missing, mismatched,
  containing `index.html`, or omitting a trailing slash)
- Broken and blocked external links (when `--external` is used)

### Titles, descriptions and headings

| Check id | Default | Rule |
| --- | --- | --- |
| `title-missing` | `error` | Page has no `<title>`, or its text is empty after trimming |
| `title-length` | `note` | Title is longer than 65 characters, or shorter than 15 |
| `title-duplicate` | `error` | Two or more pages share a title, after collapsing whitespace |
| `description-missing` | `warn` | Page has no `<meta name="description">`, or its content is empty |
| `description-length` | `note` | Description is longer than 160 characters, or shorter than 50 |
| `description-duplicate` | `warn` | Two or more pages share a description, after collapsing whitespace |
| `h1-missing` | `warn` | Page has no `<h1>` |
| `h1-multiple` | `warn` | Page has more than one `<h1>` |
| `heading-skip` | `note` | A heading level is skipped, e.g. `<h1>` followed by `<h3>` |
| `title-h1-mismatch` | `off` | The page's `<h1>` text does not appear inside its `<title>` (enable with `title_h1 = true`) |

The duplicate checks are properties of the whole crawl, so they are evaluated after every
page has been fetched and reported once per group, listing every URL. Pages are compared on
their canonical URLs only, so `/page` and `/page/` are not counted as two pages. Values are
compared after collapsing whitespace and trimming, and case is ignored when grouping (two
titles differing only in case are still a duplicate). Only the HTML that is served is
examined; nothing rendered by JavaScript is considered.

## Installation

Requires Python 3.13+ and [uv](https://docs.astral.sh/uv/) (or pip).

```bash
# Clone the repository
git clone https://github.com/tcorbettclark/site-sweeper.git
cd site-sweeper

# Install dependencies
uv sync

# Optional: pre-download the Playwright browser
uv run playwright install chromium
```

Or with pip:

```bash
pip install -e .

# Optional: pre-download Playwright's browser
playwright install chromium
```

site-sweeper drives a headless Chromium browser to load every page (this is
needed for all crawling, not just screenshots). If the browser is missing it is
downloaded automatically on the first run, using the same Python environment
that runs site-sweeper, so the version always matches. The explicit
`playwright install chromium` step above is only useful if you want to prepare
the browser ahead of time (for example in CI before going offline).

## Usage

```bash
site-sweeper <URL>
```

### Examples

Sweep a local site:

```bash
site-sweeper http://localhost:8000
```

Sweep a production site, treating `localhost` as an alias for the canonical origin:

```bash
site-sweeper http://localhost:8000 --canonical-origin https://example.com
```

Check only a single page (don't follow links):

```bash
site-sweeper http://localhost:8000 --single-page
```

Take screenshots at mobile and desktop sizes:

```bash
site-sweeper http://localhost:8000 --size mobile --size desktop
```

Skip screenshots and only check links:

```bash
site-sweeper http://localhost:8000 --no-screenshots
```

Check external links for broken URLs:

```bash
site-sweeper http://localhost:8000 --external
```

### Options

| Option | Default | Description |
| --- | --- | --- |
| `--delay` | `100` | Delay between page visits in milliseconds |
| `--screenshots` / `--no-screenshots` | `--screenshots` | Whether to take screenshots |
| `--screenshots-dir` | `./screenshots` | Directory to save screenshots |
| `--size` | `desktop` | Viewport size(s): `mobile`, `tablet`, `desktop`, `desktop-lg`. Can be specified multiple times |
| `--links` / `--no-links` | `--links` | Whether to write the canonical links file |
| `--links-path` | `canonical_links.txt` | Output path for the canonical links file |
| `--canonical` / `--no-canonical` | `--canonical` | Whether to check canonical tags |
| `--external` / `--no-external` | `--no-external` | Whether to check external links for broken URLs |
| `--traverse` / `--single-page` | `--traverse` | Traverse all linked pages, or check only the given URL |
| `--canonical-origin` | *(auto)* | The production origin for canonical checks (defaults to the crawled URL's origin) |
| `--config` | *(auto)* | Path to a configuration file (defaults to `./site-sweeper.toml` if present) |
| `--report` | *(none)* | Write a machine-readable JSON report of metadata findings to this path |

### Configuration

Metadata checks can be configured in a `site-sweeper.toml` file in the working
directory, or with `--config <path>`. Any check can be set to `off`, `note`, `warn`
or `error`; absent keys keep their default. `ignore` lists URL patterns (globs over the
path or the full URL) for pages that are published but deliberately unindexed, such as a
404 page or a work in progress.

```toml
# site-sweeper.toml
title_h1 = true            # enable the title-contains-h1 convention (default off)
ignore = ["/404/", "/wip/*", "/scratch/"]

[checks]
title-duplicate = "warn"    # override the default severity
description-duplicate = "error"
title-length = "off"
```

Nothing in the configuration names any particular site's text. If no config file is
present, every check runs at its default severity.

### Environment variables

| Variable | Description |
| --- | --- |
| `SITE_SWEEPER_SVG` | When set to a file path, saves the terminal output as an SVG file |

### Output

The tool prints a summary to the terminal showing:

- Pages that failed to load or returned error status codes
- Canonical tag issues (missing, mismatched, malformed)
- Title, description and heading findings (missing, wrong length, duplicate, heading structure)
- Non-canonical internal links and what the correct canonical URL should be
- Broken internal and external links

It also writes:

- **Report** (when `--report <path>` is used) — a JSON document listing every metadata finding with its check id, severity and page URL, plus the crawl-wide duplicate groups, so findings can be diffed between runs
- **Screenshots** to `./screenshots/` (or the configured directory), named `<hostname>_<path>_<size>.png`
- **Canonical links** to `canonical_links.txt` (or the configured path), containing one normalised path per line — suitable for sitemap generation

## Demo

A small static site is included in `demo/site/` that exercises all of site-sweeper's checks — broken links, missing canonicals, canonical mismatches, and non-canonical links.

To run the demo:

```bash
bash demo/demo.sh
```

This starts a local server, records a terminal demo, and generates `demo/demo.cast` and `demo/demo.gif`. It also saves screenshots and canonical links to `demo/`.

### What the demo checks

| Page | Issue |
| --- | --- |
| `/` | Proper canonical; links to everything including a broken page and an external link |
| `/about/` | Proper canonical |
| `/contact/` | Missing canonical tag |
| `/blog/post-one/` | Canonical mismatch (points to `/blog/post-two/`) |
| `/blog/post-two/` | Home links to `/blog/post-two` (no trailing slash) — non-canonical link |
| `/broken-page/` | 404 — broken link |

### Recording a demo video

`bash demo/demo.sh` handles recording automatically. It requires [asciinema](https://asciinema.org/) (installed via `uv sync`) and [agg](https://github.com/asciinema/agg) (`brew install agg`).

## License

[MIT](LICENSE)