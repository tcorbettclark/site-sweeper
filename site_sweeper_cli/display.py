from __future__ import annotations

from rich.console import Console
from rich.markup import escape

from .crawler import CrawlResult, PageResult
from .metadata import Finding

_SEVERITY_STYLE = {
    "error": "red",
    "warn": "yellow",
    "note": "cyan",
}


def _invert_by_source(data: dict[str, list[str]]) -> dict[str, list[str]]:
    by_source: dict[str, set[str]] = {}
    for target, sources in data.items():
        for source in sources:
            by_source.setdefault(source, set()).add(target)
    return {k: sorted(v) for k, v in sorted(by_source.items())}


def _print_metadata_findings(
    findings: list[Finding], console: Console, indent: str = "  "
) -> None:
    for finding in findings:
        style = _SEVERITY_STYLE.get(finding.severity, "yellow")
        console.print(
            f"{indent}[{style}]\u26a0 [bold]{escape(finding.check_id)}[/bold] "
            f"{escape(finding.message)}[/{style}]"
        )


def print_summary(result: CrawlResult, console: Console | None = None) -> None:
    if console is None:
        console = Console()

    pages = list(result.pages.values())
    total = len(pages)

    broken_by_source = _invert_by_source(result.broken_links)
    broken_external_by_source = _invert_by_source(result.broken_external_links)
    blocked_external_by_source = _invert_by_source(result.blocked_external_links)
    non_canonical_by_source = _invert_by_source(result.non_canonical_links)
    missing_canonical_by_source = _invert_by_source(result.missing_canonical)

    ok_count = 0
    broken_page_count = 0
    for p in pages:
        has_issues = _page_has_issues(
            p,
            broken_by_source,
            broken_external_by_source,
            blocked_external_by_source,
            non_canonical_by_source,
            missing_canonical_by_source,
            result.metadata_findings,
        )
        if p.status and 200 <= p.status < 400 and not has_issues:
            ok_count += 1
        if p.status is None or (p.status and p.status >= 400):
            broken_page_count += 1

    canonical_issue_count = sum(1 for p in pages if p.canonical_issues)
    missing_canonical_count = len(result.missing_canonical)
    non_canonical_count = len(result.non_canonical_links)
    broken_external_count = len(result.broken_external_links)
    blocked_external_count = len(result.blocked_external_links)
    metadata_finding_count = sum(
        len(findings) for findings in result.metadata_findings.values()
    ) + len(result.site_findings)

    console.print(f"\n[bold]Sweep complete![/bold] Visited {total} page(s)\n")

    for p in pages:
        if not _page_has_issues(
            p,
            broken_by_source,
            broken_external_by_source,
            blocked_external_by_source,
            non_canonical_by_source,
            missing_canonical_by_source,
            result.metadata_findings,
        ):
            continue

        console.print(f"[bold]{p.url}[/bold]")

        if p.status is None:
            console.print("  [red]\u26a0 Failed to load[/red]")
        elif p.status and p.status >= 400:
            console.print(f"  [red]\u26a0 Broken ({p.status})[/red]")

        for issue in p.canonical_issues:
            console.print(f"  [yellow]\u26a0 {issue}[/yellow]")

        _print_metadata_findings(
            result.metadata_findings.get(p.url, []), console
        )

        if p.url in missing_canonical_by_source:
            targets = missing_canonical_by_source[p.url]
            console.print("  Links to pages missing canonical tags:")
            for target in targets:
                console.print(f"    [yellow]{target}[/yellow]")

        if p.url in non_canonical_by_source:
            targets = non_canonical_by_source[p.url]
            console.print("  Non-canonical links:")
            for target_url in targets:
                target_page = result.pages.get(target_url)
                canonical = target_page.canonical if target_page else "?"
                console.print(
                    f"    [yellow]{target_url}[/yellow] \u2192 should be [green]{canonical}[/green]"
                )

        if p.url in broken_by_source:
            targets = broken_by_source[p.url]
            console.print("  Broken links:")
            for target_url in targets:
                target_page = result.pages.get(target_url)
                if target_page and target_page.status:
                    console.print(f"    [red]{target_url}[/red] ({target_page.status})")
                else:
                    console.print(f"    [red]{target_url}[/red]")

        if p.url in broken_external_by_source:
            targets = broken_external_by_source[p.url]
            console.print("  Broken external links:")
            for target_url in targets:
                console.print(f"    [red]{target_url}[/red]")

        if p.url in blocked_external_by_source:
            targets = blocked_external_by_source[p.url]
            console.print("  Blocked external links (likely bot protection):")
            for target_url in targets:
                console.print(f"    [magenta]{target_url}[/magenta]")

        console.print("")

    if result.site_findings:
        console.print("[bold]Site-wide[/bold]")
        for finding in result.site_findings:
            style = _SEVERITY_STYLE.get(finding.severity, "yellow")
            console.print(
                f"  [{style}]\u26a0 [bold]{escape(finding.check_id)}[/bold] "
                f"{escape(finding.message)}[/{style}]"
            )
        console.print("")

    summary_parts = [
        f"[green]{ok_count} OK[/green]",
        f"[red]{broken_page_count} broken[/red]",
    ]
    if broken_external_count:
        summary_parts.append(f"[red]{broken_external_count} broken external[/red]")
    if blocked_external_count:
        summary_parts.append(
            f"[magenta]{blocked_external_count} blocked external[/magenta]"
        )
    summary_parts.extend(
        [
            f"[yellow]{canonical_issue_count} canonical issues[/yellow]",
            f"[yellow]{missing_canonical_count} missing canonical[/yellow]",
            f"[yellow]{non_canonical_count} non-canonical links[/yellow]",
        ]
    )
    if metadata_finding_count:
        summary_parts.append(
            f"[yellow]{metadata_finding_count} metadata findings[/yellow]"
        )
    console.print(" | ".join(summary_parts))


def _page_has_issues(
    p: PageResult,
    broken_by_source: dict[str, list[str]],
    broken_external_by_source: dict[str, list[str]],
    blocked_external_by_source: dict[str, list[str]],
    non_canonical_by_source: dict[str, list[str]],
    missing_canonical_by_source: dict[str, list[str]],
    metadata_findings: dict[str, list[Finding]] | None = None,
) -> bool:
    if p.status is None or (p.status and p.status >= 400):
        return True
    if p.canonical_issues:
        return True
    if metadata_findings and metadata_findings.get(p.url):
        return True
    if p.url in broken_by_source:
        return True
    if p.url in broken_external_by_source:
        return True
    if p.url in blocked_external_by_source:
        return True
    if p.url in non_canonical_by_source:
        return True
    if p.url in missing_canonical_by_source:
        return True
    return False
