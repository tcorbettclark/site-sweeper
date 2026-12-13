from __future__ import annotations

import asyncio
import json
import os
import subprocess
import sys
from urllib.parse import urlparse

import typer
from rich.console import Console

from .crawler import CrawlResult, crawl

app = typer.Typer(
    help="Sweep a website for links, screenshots, link data, and broken links."
)


def _launch_chromium() -> None:
    from playwright.sync_api import sync_playwright

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        browser.close()


def _install_chromium(console: Console) -> bool:
    """Install Playwright's Chromium with the interpreter running site-sweeper.

    Using ``sys.executable -m playwright`` guarantees the browser matches the
    Playwright version in this environment, which is the whole point of the
    earlier confusion between a global tool and a project virtualenv.
    """
    console.print(
        "\n[bold]Playwright's Chromium browser is not installed; "
        "downloading it now...[/bold]\n"
    )
    result = subprocess.run(
        [sys.executable, "-m", "playwright", "install", "chromium"],
        check=False,
    )
    return result.returncode == 0


def _ensure_playwright_chromium() -> None:
    """Make sure Playwright's Chromium is usable, installing it if needed.

    Chromium is required for every crawl (not just screenshots): it is the
    browser that loads each page, extracts its links and reads its canonical
    tag, title, description and headings.
    """
    console = Console()

    try:
        _launch_chromium()
        return
    except Exception:
        # Most likely the browser has not been downloaded yet. Attempt an
        # install and then retry the launch below.
        pass

    if not _install_chromium(console):
        console.print(
            "\n[bold red]Could not install Playwright's Chromium "
            "browser.[/bold red]\n"
            "Install it in the virtualenv that runs site-sweeper with:\n\n"
            "  [bold]python -m playwright install chromium[/bold]\n"
        )
        raise typer.Exit(code=1)

    try:
        _launch_chromium()
    except Exception as exc:
        reason = str(exc).strip().splitlines()[0] if str(exc).strip() else repr(exc)
        console.print(
            "\n[bold red]Playwright's Chromium browser still cannot be "
            "launched.[/bold red]\n"
            f"  {reason}\n"
        )
        raise typer.Exit(code=1)


def _derive_canonical_info(
    url: str, canonical_origin: str | None
) -> tuple[str | None, str]:
    start = urlparse(url)
    start_origin = f"{start.scheme}://{start.netloc}"

    if canonical_origin is None:
        return None, start_origin

    parsed = urlparse(canonical_origin)
    canonical_base = f"{parsed.scheme}://{parsed.netloc}"

    if parsed.hostname == start.hostname:
        return None, start_origin

    return canonical_base, start_origin


def _write_report(
    result: CrawlResult, report_path: str, start_url: str
) -> None:
    """Write a machine-readable report of metadata findings."""
    from .metadata import CHECK_IDS

    payload = {
        "start_url": start_url,
        "checks": list(CHECK_IDS),
        "findings": [],
        "site_findings": [],
    }
    for url in sorted(result.metadata_findings):
        for finding in result.metadata_findings[url]:
            payload["findings"].append(
                {
                    "check_id": finding.check_id,
                    "severity": finding.severity,
                    "url": finding.url or url,
                    "message": finding.message,
                }
            )
    for finding in result.site_findings:
        payload["site_findings"].append(
            {
                "check_id": finding.check_id,
                "severity": finding.severity,
                "urls": finding.urls,
                "value": finding.value,
                "message": finding.message,
            }
        )

    with open(report_path, "w") as handle:
        json.dump(payload, handle, indent=2)
        handle.write("\n")


def _run_crawl(
    url: str,
    delay: int = 100,
    screenshots: bool = True,
    screenshots_dir: str = "./screenshots",
    sizes: list[str] | None = None,
    links: bool = True,
    links_path: str = "canonical_links.txt",
    canonical: bool = True,
    external: bool = False,
    traverse: bool = True,
    canonical_origin: str | None = None,
    config_path: str | None = None,
    report_path: str | None = None,
) -> None:
    from .metadata import load_checks_config

    try:
        checks_config = load_checks_config(config_path)
    except (FileNotFoundError, ValueError) as exc:
        Console().print(f"[red]Config error:[/red] {exc}")
        raise typer.Exit(code=1)

    _ensure_playwright_chromium()

    save_to_svg = os.environ.get("SITE_SWEEPER_SVG")

    if save_to_svg:
        console = Console(record=True, width=120)
    else:
        console = Console()

    canonical_aliases, effective_origin = _derive_canonical_info(url, canonical_origin)

    if canonical_aliases:
        console.print(f"[dim]Canonical origin: {canonical_aliases}[/dim]")
        console.print("[dim]  So pages fetched from[/dim]")
        console.print(f"[dim]    {effective_origin}[/dim]")
        console.print("[dim]  will pass self-referential declarations for[/dim]")
        console.print(f"[dim]    {canonical_aliases}[/dim]")
    else:
        console.print(
            f"[dim]Assuming canonical origin is {effective_origin} — "
            f"canonical tags must match this origin[/dim]"
        )

    console.print(f"\n[bold]Checking internal links starting from[/bold] {url}")

    result = asyncio.run(
        crawl(
            url,
            delay_ms=delay,
            check_canonical=canonical,
            take_screenshots=screenshots,
            screenshots_dir=screenshots_dir,
            sizes=sizes,
            traverse=traverse,
            check_external=external,
            canonical_aliases=[canonical_aliases] if canonical_aliases else None,
            checks_config=checks_config,
            console=console,
        )
    )

    from .display import print_summary

    print_summary(result, console=console)

    if report_path:
        _write_report(result, report_path, url)
        console.print(f"\n[green]Report written to[/green] {report_path}")

    if links and result.pages:
        from .links import write_internal_links

        all_urls = [pr.url for pr in result.pages.values()]
        path = write_internal_links(all_urls, links_path)
        console.print(f"\n[green]Canonical links written to[/green] {path}")

    if screenshots:
        console.print(f"[green]Screenshots saved to[/green] {screenshots_dir}")

    if save_to_svg:
        console.save_svg(save_to_svg)

    if result.has_metadata_errors():
        raise typer.Exit(code=1)


@app.command()
def sweep(
    url: str = typer.Argument(help="The starting URL to sweep"),
    delay: int = typer.Option(100, "--delay", help="Delay between page visits in ms"),
    screenshots: bool = typer.Option(
        True, "--screenshots/--no-screenshots", help="Take screenshots"
    ),
    screenshots_dir: str = typer.Option(
        "./screenshots", "--screenshots-dir", help="Directory for screenshots"
    ),
    size: list[str] = typer.Option(
        None,
        "--size",
        help="Viewport size(s) for screenshots: mobile, tablet, desktop, desktop-lg",
    ),
    links: bool = typer.Option(
        True, "--links/--no-links", help="Write canonical links file"
    ),
    links_path: str = typer.Option(
        "canonical_links.txt", "--links-path", help="Canonical links output path"
    ),
    canonical: bool = typer.Option(
        True, "--canonical/--no-canonical", help="Check canonical tags"
    ),
    external: bool = typer.Option(
        False, "--external/--no-external", help="Check external links for broken URLs"
    ),
    traverse: bool = typer.Option(
        True,
        "--traverse/--single-page",
        help="Traverse all linked pages or check only the given URL",
    ),
    canonical_origin: str = typer.Option(
        None,
        "--canonical-origin",
        help="The production origin for canonical checks (defaults to the crawled URL's origin)",
    ),
    config: str = typer.Option(
        None,
        "--config",
        help="Path to a config file (defaults to ./site-sweeper.toml if present)",
    ),
    report: str = typer.Option(
        None,
        "--report",
        help="Write a machine-readable JSON report of metadata findings to this path",
    ),
) -> None:
    from .screenshots import VIEWPORT_SIZES

    sizes = size or None
    if sizes:
        for s in sizes:
            if s not in VIEWPORT_SIZES:
                from rich.console import Console

                Console().print(
                    f"[red]Unknown size '{s}'. Choose from: "
                    f"{', '.join(VIEWPORT_SIZES.keys())}[/red]"
                )
                raise typer.Exit(code=1)

    _run_crawl(
        url=url,
        delay=delay,
        screenshots=screenshots,
        screenshots_dir=screenshots_dir,
        sizes=sizes,
        links=links,
        links_path=links_path,
        canonical=canonical,
        external=external,
        traverse=traverse,
        canonical_origin=canonical_origin,
        config_path=config,
        report_path=report,
    )
