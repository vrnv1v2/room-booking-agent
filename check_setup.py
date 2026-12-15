"""Checks your setup before you schedule anything.

    python check_setup.py
"""
import os
import re
import subprocess
from pathlib import Path

import yaml

ROOT = Path(__file__).parent
PROFILE = ROOT / "robin-profile"
ok = True


def check(cond: bool, good: str, bad: str) -> None:
    global ok
    print(("  OK   " if cond else "  FIX  ") + (good if cond else bad))
    ok &= cond


cfg = yaml.safe_load((ROOT / "config.yaml").read_text())
print("Config")
check(bool(cfg.get("rooms")), f"{len(cfg['rooms'])} rooms listed", "add rooms to config.yaml")
check(cfg.get("robin_host", "") in cfg.get("robin_url", ""), "robin_host matches robin_url",
      "robin_host should be part of robin_url")
print(f"  INFO dry_run is {cfg.get('dry_run', True)}"
      + (" (safe: nothing gets booked)" if cfg.get("dry_run", True) else " (LIVE: real bookings)"))

print("Room IDs")
sp = ROOT / "spaces.yaml"
found = yaml.safe_load(sp.read_text()) or {} if sp.exists() else {}
check(bool(found), f"spaces.yaml has {len(found)} of {len(cfg['rooms'])} rooms",
      "run: python discover_spaces.py")
missing = [r.split()[0] for r in cfg["rooms"] if r not in found]
if found and missing:
    print("  INFO not found yet (the agent skips these):", ", ".join(missing))

print("Login session")
check(PROFILE.exists(), "robin-profile exists", "run: python login.py")
if PROFILE.exists() and os.name == "posix":
    mode = PROFILE.stat().st_mode & 0o777
    check(mode == 0o700, "robin-profile is readable by you only", f"permissions are {oct(mode)}: run login.py again")

print("Git")
gi = (ROOT / ".gitignore").read_text() if (ROOT / ".gitignore").exists() else ""
check("robin-profile" in gi, "robin-profile is in .gitignore", "add robin-profile/ to .gitignore")
try:
    tracked = subprocess.run(["git", "ls-files", "robin-profile"], cwd=ROOT,
                             capture_output=True, text=True).stdout.strip()
    check(not tracked, "no session files tracked by git", "git is tracking robin-profile: git rm -r --cached robin-profile")
except FileNotFoundError:
    pass

print("Where this code connects (every URL in the .py files)")
hosts = set()
for f in ROOT.glob("*.py"):
    hosts |= set(re.findall(r"https?://([\w.-]+)", f.read_text()))
for h in sorted(hosts):
    print("  -", h)
print("  plus robin_url from config.yaml, and wherever Robin's own page sends your browser (Touchstone).")

print("\nAll good." if ok else "\nFix the items above before scheduling.")
