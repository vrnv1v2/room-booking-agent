"""Finds Robin's internal ID for each room in config.yaml and saves them to spaces.yaml. Run once
(and again if you add rooms).

    python discover_spaces.py           # automatic: reads the room list Robin's own page loads
    python discover_spaces.py --click   # fallback: you click each room on the map, it reads the ID
    python discover_spaces.py --scan    # diagnostic: shows where Robin's data mentions your rooms -> scan_output.txt

Nothing is sent anywhere: it only reads what Robin already sends your browser to draw the map.
"""
import json
import os
import re
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import parse_qs, urlencode, urlparse

import yaml
from playwright.sync_api import TimeoutError as PWTimeout, sync_playwright

ROOT = Path(__file__).parent
PROFILE = ROOT / "robin-profile"
OUT = ROOT / "spaces.yaml"


def code(room: str) -> str:
    return room.split()[0].upper()            # "E52-090L Student Interview Room" -> "E52-090L"


def floor_url(robin_url: str, floor: dict) -> str:
    now = datetime.now(timezone.utc).replace(second=0, microsecond=0)
    fmt = lambda d: d.strftime("%Y-%m-%dT%H:%M:%S+00:00")
    q = {"resetScroll": "false", "orgID": "mitsloan", "locations": floor["locations"], "levels": floor["levels"],
         "startTime": fmt(now), "endSpaceTime": fmt(now + timedelta(minutes=30))}
    return robin_url.rstrip("/") + "/officeV2?" + urlencode(q)


def space_id_from_url(url: str):
    qs = parse_qs(urlparse(url).query)
    sid = (qs.get("space_id") or [None])[0]
    if not sid and qs.get("csr"):
        try:
            sid = str(json.loads(qs["csr"][0]).get("id") or "") or None
        except (ValueError, AttributeError):
            sid = None
    return sid


def walk(obj, found: list):
    """Collect every {id, name} object anywhere in a JSON reply."""
    if isinstance(obj, dict):
        name = obj.get("name")
        # The map's room labels (atlas .../space_labels.json) carry the space's ID as ownerId,
        # not id; put them first so a real room label wins over any other object with that name.
        if obj.get("ownerType") == "spaces" and isinstance(name, str) and isinstance(obj.get("ownerId"), (int, str)):
            found.insert(0, {"id": obj["ownerId"], "name": " ".join(name.split())})
        elif isinstance(name, str) and isinstance(obj.get("id"), (int, str)):
            found.append(obj)
        for v in obj.values():
            walk(v, found)
    elif isinstance(obj, list):
        for v in obj:
            walk(v, found)


def launch(p, cfg):
    browser = cfg.get("browser", "chromium")
    return p.chromium.launch_persistent_context(
        str(PROFILE), headless=False, channel=None if browser == "chromium" else browser)


def automatic(cfg) -> dict:
    wanted = {code(r): r for r in cfg["rooms"]}
    result = {}
    with sync_playwright() as p:
        ctx = launch(p, cfg)
        page = ctx.pages[0] if ctx.pages else ctx.new_page()
        for floor in cfg["floors"]:
            seen = []

            def on_response(resp):
                if "json" in (resp.headers.get("content-type") or ""):
                    try:
                        walk(resp.json(), seen)
                    except Exception:
                        pass

            page.on("response", on_response)
            page.goto(floor_url(cfg["robin_url"], floor))
            try:
                page.wait_for_load_state("networkidle")
            except PWTimeout:
                # Robin keeps live connections open, so the page may never go fully quiet.
                print(f"  floor {floor['locations']}/{floor['levels']}: page still busy after 30s, reading what loaded")
            page.wait_for_timeout(4000)                 # let the map finish loading its rooms
            page.remove_listener("response", on_response)
            if cfg["robin_host"] not in page.url or "/login" in page.url:
                ctx.close()
                sys.exit("Not signed in. Run: python login.py")
            if "--debug" in sys.argv:
                # Lets you see Robin's exact names when a room code doesn't match.
                with open(ROOT / "discover_debug.txt", "a", encoding="utf-8") as f:
                    f.write(f"# floor {floor['locations']}/{floor['levels']}\n")
                    for key in sorted({(str(o["id"]), o["name"]) for o in seen}, key=lambda k: k[1]):
                        f.write(f"{key[0]}\t{key[1]}\n")
            for obj in seen:
                for c, room in wanted.items():
                    if room not in result and re.search(rf"(?<![\w-]){re.escape(c)}(?![\w])", obj["name"], re.I):
                        result[room] = {"space_id": str(obj["id"]), "location": floor["locations"],
                                        "level": floor["levels"], "robin_name": obj["name"]}
            print(f"  floor {floor['locations']}/{floor['levels']}: {len(seen)} items read, "
                  f"{sum(1 for v in result.values() if v['level'] == floor['levels'])} of your rooms found")
        ctx.close()
    return result


def by_clicking(cfg) -> dict:
    result = yaml.safe_load(OUT.read_text()) if OUT.exists() else {}
    wanted = {code(r): r for r in cfg["rooms"]}
    with sync_playwright() as p:
        ctx = launch(p, cfg)
        page = ctx.pages[0] if ctx.pages else ctx.new_page()
        for floor in cfg["floors"]:
            page.goto(floor_url(cfg["robin_url"], floor))
            print(f"\nFloor {floor['locations']}/{floor['levels']} is open.")
            while True:
                a = input("Click one of your rooms on the map, then press Enter here (n = next floor): ").strip()
                if a.lower() == "n":
                    break
                # A pasted address wins; otherwise check every tab, newest first,
                # since Robin may open the room in a new tab.
                urls = [a] if a.lower().startswith("http") else [pg.url for pg in reversed(ctx.pages)]
                sid = next((s for s in map(space_id_from_url, urls) if s), None)
                if not sid:
                    print("  No room in the address yet. Address seen:", urls[0][:160] if urls else "none")
                    print("  Open the room's booking form, or paste its address here instead of pressing Enter.")
                    continue
                c = input(f"  Space {sid}: which room is it? (e.g. E52-090L): ").strip().upper()
                if c not in wanted:
                    print(f"  {c} isn't in config.yaml rooms; skipped.")
                    continue
                result[wanted[c]] = {"space_id": sid, "location": floor["locations"], "level": floor["levels"],
                                     "robin_name": c}
                print(f"  Saved {wanted[c]} -> {sid}")
        ctx.close()
    return result


# ---------- --scan: find where Robin keeps the room names (diagnostic only, saves no rooms) ----------

SCAN_OUT = ROOT / "scan_output.txt"
SKIP_TYPES = ("image/", "font/", "audio/", "video/")
MAX_PER_SOURCE = 30          # one room list can hold dozens of matches; cap so the output stays readable
ID_LIKE = re.compile(r"""(?i)["']?\b([a-z_]*id)["']?\s*[:=]\s*["']?([\w-]{1,40})""")
SECRETS = [
    (re.compile(r"eyJ[\w-]{8,}\.[\w-]{8,}\.[\w-]*"), "[jwt hidden]"),
    (re.compile(r"""(?i)(token|secret|password|authorization|cookie|session|bearer)(["']?\s*[:=]?\s*["']?)[^\s"',;}&]+"""),
     r"\1\2[hidden]"),
    (re.compile(r"[A-Za-z0-9+/_-]{40,}={0,2}"), "[long value hidden]"),
]


def loose_pattern(rooms) -> str:
    """E52-090L..E52-090H -> E52[sep]?090 and E51-214..E51-238 -> E51[sep]?2, so spacing differences still match."""
    by_building = {}
    for r in rooms:
        building, _, number = code(r).partition("-")
        by_building.setdefault(building, []).append(number)
    parts = [re.escape(b) + r"(?:[\s_-]|%20)?" + re.escape(os.path.commonprefix(nums)[:3])
             for b, nums in by_building.items()]
    return r"(?<![A-Za-z0-9])(?:" + "|".join(parts) + ")"


def strip_query(url: str) -> str:
    u = urlparse(url)
    return f"{u.scheme}://{u.netloc}{u.path}"


def redact(s: str) -> str:
    for rx, repl in SECRETS:
        s = rx.sub(repl, s)
    return s


def excerpt(text: str, start: int, end: int) -> str:
    s = text[max(0, start - 75):end + 75]
    s = re.sub(r"\s+", " ", s)
    return redact(re.sub(r"[^\x20-\x7e]", ".", s))


def ids_in(snippet: str) -> list:
    return sorted({f"{k}={v}" for k, v in ID_LIKE.findall(snippet)})


def watch_network(page, rx, hits: list):
    """Searches every readable response body and websocket message; keeps only short excerpts."""
    def scan_text(method, url, ctype, text):
        ms = list(rx.finditer(text))
        for m in ms[:MAX_PER_SOURCE]:
            ex = excerpt(text, m.start(), m.end())
            hits.append((method, strip_query(url), ctype, m.group(0), ex, ids_in(ex)))
        if len(ms) > MAX_PER_SOURCE:
            hits.append((method, strip_query(url), ctype, f"(+{len(ms) - MAX_PER_SOURCE} more matches)", "", []))

    def on_response(resp):
        ctype = (resp.headers.get("content-type") or "?").split(";")[0].strip()
        if ctype.startswith(SKIP_TYPES):
            return
        try:
            body = resp.body()
        except Exception:                     # redirects and aborted requests have no body
            return
        scan_text(resp.request.method, resp.url, ctype, body.decode("utf-8", "replace"))

    def on_websocket(ws):
        ws.on("framereceived", lambda payload: scan_text(
            "WS", ws.url, "websocket message",
            payload if isinstance(payload, str) else payload.decode("utf-8", "replace")))

    page.on("response", on_response)
    page.on("websocket", on_websocket)
    return lambda: (page.remove_listener("response", on_response),
                    page.remove_listener("websocket", on_websocket))


DOM_SCAN_JS = """([src]) => {
  const rx = new RegExp(src, "gi");
  const out = [];
  const idsOf = el => {
    const ids = [];
    for (let e = el, d = 0; e && e.nodeType === 1 && d < 4; e = e.parentElement, d++)
      for (const a of e.attributes)
        if (/id/i.test(a.name) && a.value && a.value.length <= 60) ids.push(`${a.name}=${a.value}`);
    return ids.slice(0, 8);
  };
  const check = (kind, text, el) => {
    for (const m of text.matchAll(rx)) out.push({kind, text, start: m.index, end: m.index + m[0].length,
                                                 match: m[0], ids: idsOf(el)});
  };
  for (const el of document.querySelectorAll("*")) {
    const tag = el.tagName.toLowerCase();
    const kind = tag === "script" ? "inline script" : (el instanceof SVGElement ? "svg text" : "page text");
    if (tag !== "style")
      for (const n of el.childNodes) if (n.nodeType === 3 && n.nodeValue.trim()) check(kind, n.nodeValue, el);
    for (const a of ["title", "aria-label"]) { const v = el.getAttribute(a); if (v) check("attribute " + a, v, el); }
  }
  return out;
}"""


def scan_page(page, pattern: str, hits: list):
    """The map may only show names on the page itself (text, SVG labels, title/aria-label)."""
    for frame in page.frames:
        try:
            found = frame.evaluate(DOM_SCAN_JS, [pattern])
        except Exception:
            continue
        for f in found[:MAX_PER_SOURCE * 4]:
            ex = excerpt(f["text"], f["start"], f["end"])
            hits.append(("PAGE", strip_query(frame.url), f["kind"], f["match"], ex,
                         sorted(set(f["ids"]) | set(ids_in(ex)))))


def scan(cfg):
    pattern = loose_pattern(cfg["rooms"])
    rx = re.compile(pattern, re.I)
    full_codes = {code(r): re.compile(r"(?<![A-Za-z0-9])" + re.escape(code(r).split("-")[0]) + r"(?:[\s_-]|%20)?"
                                      + re.escape(code(r).partition("-")[2]) + r"(?![A-Za-z0-9])", re.I)
                  for r in cfg["rooms"]}
    with open(SCAN_OUT, "w", encoding="utf-8") as out:
        def log(line=""):
            print(line)
            out.write(line + "\n")

        log(f"Robin room scan, {datetime.now():%Y-%m-%d %H:%M}. Looking for: {pattern}")
        log("Shows request method, address without its query string, content type and a short excerpt.")
        log("No cookies, headers, tokens or full responses are recorded.")
        all_excerpts = []
        with sync_playwright() as p:
            ctx = launch(p, cfg)
            page = ctx.pages[0] if ctx.pages else ctx.new_page()
            for floor in cfg["floors"]:
                hits = []
                stop = watch_network(page, rx, hits)
                page.goto(floor_url(cfg["robin_url"], floor))
                try:
                    page.wait_for_load_state("networkidle")
                except PWTimeout:
                    pass                          # Robin keeps live connections open; read what loaded
                page.wait_for_timeout(8000)       # let the map finish drawing its rooms
                stop()
                if cfg["robin_host"] not in page.url or "/login" in page.url:
                    ctx.close()
                    log("Not signed in. Run: python login.py")
                    sys.exit(1)
                scan_page(page, pattern, hits)

                log(f"\n===== floor locations={floor['locations']} levels={floor['levels']}: {len(hits)} matches =====")
                for method, url, ctype, match, ex, ids in hits:
                    log(f"\n{method} {url}  [{ctype}]  match: {match}")
                    if ex:
                        log(f"   ...{ex}...")
                        all_excerpts.append(ex)
                    if ids:
                        log(f"   id-like fields: {', '.join(ids)}")
            ctx.close()

        seen = [c for c, crx in full_codes.items() if any(crx.search(e) for e in all_excerpts)]
        log(f"\n===== summary =====\nFull room codes seen in excerpts: {len(seen)} of {len(full_codes)}")
        log("  seen:     " + (", ".join(seen) or "none"))
        log("  not seen: " + (", ".join(c for c in full_codes if c not in seen) or "none"))
        log(f"\nSaved to {SCAN_OUT.name}. Nothing was written to spaces.yaml.")


def main():
    cfg = yaml.safe_load((ROOT / "config.yaml").read_text())
    if not PROFILE.exists():
        sys.exit("No saved login. Run: python login.py")
    if "--scan" in sys.argv:
        return scan(cfg)                     # diagnostic only: never touches spaces.yaml
    if "--debug" in sys.argv:
        (ROOT / "discover_debug.txt").write_text("", encoding="utf-8")
    result = by_clicking(cfg) if "--click" in sys.argv else automatic(cfg)
    OUT.write_text(yaml.safe_dump(result, sort_keys=False, allow_unicode=True))
    missing = [r for r in cfg["rooms"] if r not in result]
    print(f"\nSaved {len(result)} of {len(cfg['rooms'])} rooms to spaces.yaml.")
    for r, v in result.items():
        print(f"  {r:36} -> {v['space_id']}   (Robin calls it: {v['robin_name']})")
    if missing:
        print("\nNot found:", ", ".join(code(r) for r in missing))
        print("Check they're on one of the floors in config.yaml, or run: python discover_spaces.py --click")


if __name__ == "__main__":
    main()
