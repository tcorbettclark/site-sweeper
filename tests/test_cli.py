from __future__ import annotations

import sys

import pytest
import typer

from site_sweeper_cli import cli


class _Result:
    def __init__(self, returncode: int) -> None:
        self.returncode = returncode


def test_ensure_chromium_does_nothing_when_launch_works(monkeypatch) -> None:
    monkeypatch.setattr(cli, "_launch_chromium", lambda: None)

    def fail_run(*args, **kwargs):  # pragma: no cover - must not be called
        raise AssertionError("install should not run when the browser works")

    monkeypatch.setattr(cli.subprocess, "run", fail_run)
    cli._ensure_playwright_chromium()


def test_ensure_chromium_installs_then_retries(monkeypatch) -> None:
    launch_calls = {"n": 0}

    def fake_launch() -> None:
        launch_calls["n"] += 1
        if launch_calls["n"] == 1:
            raise RuntimeError("Executable doesn't exist")

    installs: list[list[str]] = []

    def fake_run(args, check=False):
        installs.append(args)
        return _Result(0)

    monkeypatch.setattr(cli, "_launch_chromium", fake_launch)
    monkeypatch.setattr(cli.subprocess, "run", fake_run)

    cli._ensure_playwright_chromium()

    assert launch_calls["n"] == 2
    assert len(installs) == 1
    # Installed with this interpreter, so it matches this Playwright version.
    assert installs[0][0] == sys.executable
    assert installs[0][1:] == ["-m", "playwright", "install", "chromium"]


def test_ensure_chromium_exits_when_install_fails(monkeypatch) -> None:
    def fake_launch() -> None:
        raise RuntimeError("Executable doesn't exist")

    monkeypatch.setattr(cli, "_launch_chromium", fake_launch)
    monkeypatch.setattr(cli.subprocess, "run", lambda *a, **k: _Result(1))

    with pytest.raises(typer.Exit) as excinfo:
        cli._ensure_playwright_chromium()
    assert excinfo.value.exit_code == 1


def test_ensure_chromium_exits_when_retry_fails(monkeypatch) -> None:
    def fake_launch() -> None:
        raise RuntimeError("still broken")

    monkeypatch.setattr(cli, "_launch_chromium", fake_launch)
    monkeypatch.setattr(cli.subprocess, "run", lambda *a, **k: _Result(0))

    with pytest.raises(typer.Exit) as excinfo:
        cli._ensure_playwright_chromium()
    assert excinfo.value.exit_code == 1
