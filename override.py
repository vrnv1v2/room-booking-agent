"""Tell the nightly agent about exceptions, in plain English.

    python override.py "don't book wednesday"
    python override.py "skip tomorrow"
    python override.py "skip dec 24"
    python override.py "thursday 3pm to 5pm"          # one-off time change
    python override.py "friday E52-320"               # one-off room change
    python override.py list
    python override.py clear                          # remove all overrides
    python override.py undo wednesday                 # remove the override for one day

It always prints how it understood you. Overrides live in overrides.yaml (you can edit that by hand too).
Past dates are cleaned up automatically.
"""
import re
import sys
from datetime import date, timedelta
from pathlib import Path

import yaml

ROOT = Path(__file__).parent
FILE = ROOT / "overrides.yaml"
WEEKDAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
MONTHS = ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"]
SKIP_WORDS = r"\b(don'?t|do not|skip|no|cancel|not|off)\b"
TIME_RE = r"(\d{1,2})(?::(\d{2}))?\s*(am|pm)"


def load() -> dict:
    data = yaml.safe_load(FILE.read_text()) if FILE.exists() else None
    data = data or {}
    today = date.today().isoformat()
    return {k: v for k, v in data.items() if str(k) >= today}   # drop past dates


def save(data: dict) -> None:
    FILE.write_text(yaml.safe_dump(dict(sorted(data.items())), sort_keys=False))


def parse_date(text: str, today: date | None = None) -> date | None:
    today = today or date.today()
    t = text.lower()
    if m := re.search(r"\b(\d{4})-(\d{2})-(\d{2})\b", t):
        return date(int(m[1]), int(m[2]), int(m[3]))
    if "day after tomorrow" in t:
        return today + timedelta(days=2)
    if "tomorrow" in t or "tmrw" in t:
        return today + timedelta(days=1)
    if "tonight" in t or re.search(r"\btoday\b", t):
        return today
    if m := re.search(r"\b(" + "|".join(MONTHS) + r")[a-z]*\.?\s+(\d{1,2})\b", t):
        d = date(today.year, MONTHS.index(m[1]) + 1, int(m[2]))
        return d if d >= today else d.replace(year=today.year + 1)
    for i, name in enumerate(WEEKDAYS):
        if re.search(rf"\b{name}\b|\b{name[:3]}\b", t):
            ahead = (i - today.weekday()) % 7 or 7   # the next one coming up, never today
            return today + timedelta(days=ahead)
    return None


def fmt_time(h: str, m: str | None, ap: str) -> str:
    return f"{int(h)}:{m or '00'} {ap.upper()}"


def parse(text: str, rooms_known: list[str], today: date | None = None) -> tuple[date, dict]:
    d = parse_date(text, today)
    if d is None:
        sys.exit(f"Couldn't find a day in: {text!r}. Try 'wednesday', 'tomorrow', 'dec 17' or 2026-12-17.")
    t = text.lower()
    times = re.findall(TIME_RE, t)
    # "E52-090L" in your sentence -> "E52-090L Student Interview Room" from config.yaml
    by_code = {r.split()[0].lower(): r for r in rooms_known}
    codes = re.findall(r"\b[a-z]\d{1,3}-\d{2,4}[a-z]?\b", t)
    rooms = [by_code.get(c, c.upper()) for c in codes]
    if re.search(SKIP_WORDS, t) and not times and not rooms:
        return d, {"skip": True}
    change = {}
    if len(times) >= 2:
        change["start"], change["end"] = fmt_time(*times[0]), fmt_time(*times[1])
    elif len(times) == 1:
        sys.exit("Give both a start and an end time, e.g. '3pm to 5pm'.")
    if rooms:
        change["rooms"] = rooms
    if not change:
        sys.exit(f"Not sure what to do on {d}. Say 'skip', give times ('3pm to 5pm'), or name a room.")
    return d, change


def describe(d: str, o: dict) -> str:
    day = date.fromisoformat(d)
    label = f"{day:%a %b} {day.day}"
    if o.get("skip"):
        return f"{label}: don't book"
    parts = []
    if "start" in o:
        parts.append(f"{o['start']}-{o['end']}")
    if "rooms" in o:
        parts.append("rooms " + ", ".join(o["rooms"]))
    return f"{label}: book with " + ", ".join(parts)


def main() -> None:
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    text = " ".join(sys.argv[1:])
    data = load()
    if text.strip().lower() == "list":
        print("\n".join(describe(k, v) for k, v in data.items()) or "No overrides. Every booking day uses config.yaml.")
        return
    if text.strip().lower() == "clear":
        save({})
        print("Cleared all overrides.")
        return
    if text.lower().startswith("undo"):
        d = parse_date(text)
        if d and data.pop(d.isoformat(), None) is not None:
            save(data)
            print(f"Removed override for {d:%a %b} {d.day}.")
        else:
            print("No override found for that day.")
        return
    cfg = yaml.safe_load((ROOT / "config.yaml").read_text())
    d, o = parse(text, cfg.get("rooms", []))
    data[d.isoformat()] = o
    save(data)
    print("Got it ->", describe(d.isoformat(), o))


if __name__ == "__main__":
    main()
