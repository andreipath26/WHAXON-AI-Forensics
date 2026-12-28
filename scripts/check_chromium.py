"""Fail-closed Chromium preflight for local and CI browser qualification."""
from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path


def chromium_path() -> Path:
    """Return the explicitly configured or Playwright-managed Chromium path."""
    from playwright.sync_api import sync_playwright

    with sync_playwright() as playwright:
        configured = os.environ.get("WHAXON_TEST_CHROMIUM")
        return Path(configured) if configured else Path(playwright.chromium.executable_path)


def verify_chromium() -> Path:
    """Verify the binary exists and can launch a headless browser."""
    from playwright.sync_api import Error as PlaywrightError
    from playwright.sync_api import sync_playwright

    executable = chromium_path()
    if not executable.is_file():
        raise RuntimeError(
            "Chromium is unavailable: expected an executable at "
            f"{executable}. Install it with `python -m playwright install chromium` "
            "or set WHAXON_TEST_CHROMIUM to a valid executable."
        )
    if not os.access(executable, os.X_OK):
        raise RuntimeError(f"Chromium is unavailable: {executable} exists but is not executable.")

    try:
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(executable_path=str(executable), headless=True)
            browser.close()
    except (OSError, PlaywrightError) as exc:
        raise RuntimeError(
            "Chromium is unavailable: the executable was found but could not launch headlessly "
            f"({type(exc).__name__}: {exc}). Check browser dependencies or set "
            "WHAXON_TEST_CHROMIUM to a compatible Chromium executable."
        ) from exc
    return executable


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--github-env",
        type=Path,
        help="Append WHAXON_TEST_CHROMIUM to a GitHub Actions environment file.",
    )
    args = parser.parse_args()
    try:
        executable = verify_chromium()
    except RuntimeError as exc:
        print(f"Chromium qualification preflight failed: {exc}", file=sys.stderr)
        return 1
    if args.github_env:
        with args.github_env.open("a", encoding="utf-8") as env_file:
            env_file.write(f"WHAXON_TEST_CHROMIUM={executable}\n")
    print(f"Chromium qualification preflight passed: {executable}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
