# Changelog

All notable changes to this project are documented here. The format is based
on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and this project
adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [0.2.1] - 2026-12-13

### Changed

- The Playwright Chromium browser is now downloaded automatically, using the
  Python environment that runs site-sweeper, when it is missing. Previously the
  run stopped and asked you to install it manually.

## [0.2.0] - 2026-07-14

### Added

- Checks for `<title>`, `<meta name="description">` and headings. These are
  evaluated after the crawl, so they can reason about the site as a whole:
  - `title-missing`, `title-length`, `title-duplicate`
  - `description-missing`, `description-length`, `description-duplicate`
  - `h1-missing`, `h1-multiple`, `heading-skip`
  - `title-h1-mismatch` (off unless `title_h1 = true`)
- Configuration through a `site-sweeper.toml` file (or `--config <path>`):
  each check can be set to `off`, `note`, `warn` or `error`, and an `ignore`
  list excludes deliberately unindexed pages.
- `--report <path>` writes a machine-readable JSON report of metadata findings,
  including the check id and page URL for each finding, so results can be
  diffed between runs.

### Changed

- **The new checks are enabled by default.** `title-missing` and
  `title-duplicate` default to `error`, so a first run against a site with
  missing or duplicated titles will now exit non-zero where it previously
  exited zero. Other checks default to `warn` or `note`, which do not affect
  the exit code. Set any check to `off` to restore the previous behaviour
  exactly; a site that turns every check off behaves as the previous release.

[0.2.0]: https://github.com/tcorbettclark/site-sweeper/releases/tag/v0.2.0
[0.2.1]: https://github.com/tcorbettclark/site-sweeper/releases/tag/v0.2.1
