"""The agent. You shouldn't need to edit this file: settings live in config.yaml.

    python book_room.py            # normal run (headless)
    python book_room.py --watch    # show the browser and slow it down, for testing

Robin books in fixed blocks (slot_hours, 2 by default), so a window like 10:00 AM-4:00 PM
is booked as 10-12, 12-2, 2-4, one after another. Each slot tries the room that got the
previous slot first, so you stay in one room whenever it's free.
"""
import sys
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import yaml
from playwright.sync_api import Error as PWError, TimeoutError as PWTimeout, sync_playwright

import robin_steps as steps
from notify import notify

ROOT = Path(__file__).parent
PROFILE = ROOT / "robin-profile"
SHOTS = ROOT / "screenshots"
LEDGER = ROOT / "bookings.yaml"        # what the agent has booked, so a rerun never double-books
DAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
TZ = ZoneInfo("America/New_York")


def read_yaml(path: Path) -> dict:
    data = yaml.safe_load(path.read_text()) if path.exists() else None
    return {str(k): v for k, v in (data or {}).items()}


def day_label(d: date) -> str:
    return f"{d:%a %b} {d.day}"


def fmt(t: datetime) -> str:
    return f"{t.hour % 12 or 12}:{t:%M} {t:%p}"


def slots(day: date, start: str, end: str, hours: float) -> list[tuple[datetime, datetime]]:
    """Back-to-back blocks in Boston time, e.g. 10:00 AM-4:00 PM, 2h -> 10-12, 12-2, 2-4."""
    parse = lambda s: datetime.combine(day, datetime.strptime(s.strip().upper(), "%I:%M %p").time(), TZ)
    t0, t1 = parse(start), parse(end)
    if t1 <= t0:
        raise ValueError(f"end ({end}) must be after start ({start})")
    out, step = [], timedelta(hours=hours)
    while t0 < t1:
        nxt = min(t0 + step, t1)
        out.append((t0, nxt))
        t0 = nxt
    return out


def run(cfg: dict, watch: bool) -> str:
    target = date.today() + timedelta(days=cfg["days_ahead"])
    o = read_yaml(ROOT / "overrides.yaml").get(target.isoformat(), {})
    if o.get("skip"):
        return f"Skipped {day_label(target)}: you said not to book."
    if DAYS[target.weekday()] not in cfg["weekdays"] and not o:
        return f"Skipped: {day_label(target)} isn't a booking day."
    if not PROFILE.exists():
        return "No saved login. Run: python login.py"
    spaces = read_yaml(ROOT / "spaces.yaml")
    if not spaces:
        return "No room IDs yet. Run: python discover_spaces.py"

    rooms = [r for r in o.get("rooms", cfg["rooms"]) if r in spaces]
    blocks = slots(target, o.get("start", cfg["start"]), o.get("end", cfg["end"]), cfg.get("slot_hours", 2))
    dry = cfg.get("dry_run", True)
    ledger = read_yaml(LEDGER)
    held = ledger.get(target.isoformat(), {})
    SHOTS.mkdir(exist_ok=True)

    lines, last_room = [], None
    with sync_playwright() as p:
        browser = cfg.get("browser", "chromium")
        ctx = p.chromium.launch_persistent_context(
            str(PROFILE), headless=not watch, slow_mo=400 if watch else 0,
            channel=None if browser == "chromium" else browser)
        page = ctx.pages[0] if ctx.pages else ctx.new_page()
        page.set_default_timeout(15000)
        try:
            page.goto(cfg["robin_url"])
            try:
                page.wait_for_load_state("networkidle")
            except PWTimeout:
                pass                      # Robin keeps live connections open, so it may never go quiet
            page.wait_for_timeout(3000)
            if not steps.logged_in(page, cfg["robin_host"]):
                return "Session expired. Run: python login.py"

            for s, e in blocks:
                key = fmt(s)
                if key in held:
                    lines.append(f"{fmt(s)}-{fmt(e)}: already booked ({held[key]})")
                    last_room = held[key]
                    continue
                order = ([last_room] if last_room in rooms else []) + [r for r in rooms if r != last_room]
                got = unsure = None
                for room in order:
                    outcome = steps.book(page, cfg["robin_url"], cfg["robin_host"], spaces[room], s, e,
                                         cfg.get("title", "Study"), dry)
                    try:                  # one picture per attempt, so a bad slot can be diagnosed
                        page.screenshot(path=str(SHOTS / f"{target}_{s:%H%M}_{room.split()[0]}_{outcome}.png"))
                    except PWError:
                        pass
                    if outcome in ("booked", "would-book"):
                        got = room
                        break
                    if outcome == "unsure":
                        unsure = room
                        break
                if unsure:
                    lines.append(f"{fmt(s)}-{fmt(e)}: NOT SURE it booked {unsure}. Check Robin "
                                 f"(screenshots/), and add it to bookings.yaml if it did.")
                elif got:
                    last_room = got
                    lines.append(f"{fmt(s)}-{fmt(e)}: {'would book' if dry else 'booked'} {got}")
                    if not dry:
                        held[key] = got
                        ledger[target.isoformat()] = held
                        LEDGER.write_text(yaml.safe_dump(ledger, sort_keys=True))
                else:
                    lines.append(f"{fmt(s)}-{fmt(e)}: no room free")
        except PWError as ex:
            lines.append(f"Run failed ({type(ex).__name__}): see screenshots/{date.today()}.png")
        finally:
            try:
                page.screenshot(path=str(SHOTS / f"{date.today()}.png"), full_page=True)
            except PWError:
                pass
            ctx.close()

    head = f"{'DRY RUN, ' if dry else ''}{day_label(target)}"
    tail = "" if dry or not any("booked" in l for l in lines) else "\nRemember to check in."
    return head + "\n" + "\n".join(lines) + tail


def main() -> None:
    cfg = yaml.safe_load((ROOT / "config.yaml").read_text())
    watch = "--watch" in sys.argv
    msg = run(cfg, watch)
    if "Run failed" in msg:                         # one retry; slots already booked are skipped
        msg = run(cfg, watch)
    notify(msg, cfg.get("ntfy_topic", ""))


if __name__ == "__main__":
    main()
