"""One-time (and whenever the session expires) login. You type your credentials; this script never sees them.

    python login.py

A normal Chrome window opens on Robin. Sign in with Touchstone + Duo exactly as usual,
make sure you see Robin's page, then press Enter in this terminal.
Only the resulting session cookies are kept, in ./robin-profile (readable by you only).
"""
import os
import stat
import sys
from pathlib import Path

import yaml
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).parent
PROFILE = ROOT / "robin-profile"


def lock_down(path: Path) -> None:
    """Owner-only permissions on the profile folder (macOS/Linux)."""
    if os.name == "posix":
        for p in [path, *path.rglob("*")]:
            try:
                p.chmod(stat.S_IRWXU if p.is_dir() else stat.S_IRUSR | stat.S_IWUSR)
            except OSError:
                pass


def main() -> None:
    cfg = yaml.safe_load((ROOT / "config.yaml").read_text())
    PROFILE.mkdir(exist_ok=True)
    lock_down(PROFILE)
    with sync_playwright() as p:
        browser = cfg.get("browser", "chromium")
        ctx = p.chromium.launch_persistent_context(
            str(PROFILE), headless=False, channel=None if browser == "chromium" else browser)
        page = ctx.pages[0] if ctx.pages else ctx.new_page()
        page.goto(cfg["robin_url"])
        input("\nSign in in the browser window (Touchstone + Duo).\n"
              "When you can see Robin, press Enter here... ")
        url = page.url
        ok = cfg["robin_host"] in url and "/login" not in url
        ctx.close()
    lock_down(PROFILE)
    if ok:
        print("Saved. book_room.py will reuse this session until it expires.")
    else:
        sys.exit(f"Still not on Robin (page was {url}). Run login.py again.")


if __name__ == "__main__":
    main()
