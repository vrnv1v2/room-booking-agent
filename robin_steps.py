"""How the agent talks to MIT Sloan's Robin. Built from your recording; you shouldn't need to edit it.

Sloan's Robin opens a ready-to-fill booking form straight from an address, e.g.
  .../mitsloan/officeV2?...&event=new&space_id=112837&started_at=2026-12-16T14:00:00.000Z&ended_at=...
so the agent never clicks the map, calendar or time pickers. It opens that address,
types the title, clicks Save, and checks Robin's own reply to the save.
"""
import json
from datetime import datetime, timezone
from urllib.parse import urlencode

from playwright.sync_api import Page, TimeoutError as PWTimeout



def _z(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")


def _plus00(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S+00:00")


def booking_url(robin_url: str, space: dict, start: datetime, end: datetime) -> str:
    """The same address Robin itself builds when you click a room and 'New event'."""
    sid = str(space["space_id"])
    q = {
        "resetScroll": "false", "orgID": "mitsloan",
        "locations": space["location"], "levels": space["level"],
        "startTime": _plus00(start), "endSpaceTime": _plus00(end), "endResourceTime": _plus00(end),
        "selectedDates": json.dumps([_plus00(start)]),
        "csr": json.dumps({"type": "spaces", "id": sid}, separators=(",", ":")),
        "event": "new", "started_at": _z(start), "ended_at": _z(end), "space_id": sid,
    }
    return robin_url.rstrip("/") + "/officeV2?" + urlencode(q)


TELEMETRY = ("track", "analytic", "telemetry", "metric", "sentry", "segment", "amplitude", "log", "beacon")


def _save_reply_matcher(host: str):
    """Robin's reply to the Save click: a write request to Robin's own servers, not analytics."""
    def match(resp) -> bool:
        url = resp.url.lower()
        return (resp.request.method in ("POST", "PUT", "PATCH") and host in url
                and resp.request.resource_type in ("fetch", "xhr")
                and not any(w in url for w in TELEMETRY))
    return match


def _reply_ok(resp) -> bool:
    if resp.status >= 400:
        return False
    try:  # GraphQL-style APIs report errors inside a 200
        body = resp.json()
        return not (isinstance(body, dict) and body.get("errors"))
    except Exception:
        return True


def _fill_title(page: Page, box, title: str) -> bool:
    """Robin redraws the form once its data arrives, which can wipe a title typed too early."""
    try:
        page.wait_for_load_state("networkidle", timeout=5000)
    except PWTimeout:
        pass                                                       # Robin keeps live connections open
    for _ in range(3):
        box.fill(title)
        page.wait_for_timeout(1000)
        if box.input_value() == title:
            return True
    return False


def book(page: Page, robin_url: str, host: str, space: dict, start: datetime, end: datetime,
         title: str, dry_run: bool) -> str:
    """Returns 'booked', 'would-book' (dry run), 'unavailable', or 'unsure' (check Robin by hand)."""
    page.goto(booking_url(robin_url, space, start, end))
    title_box = page.get_by_role("textbox", name="Title")          # from your recording
    try:
        title_box.wait_for(timeout=15000)
    except PWTimeout:
        return "unavailable"                                       # form didn't open for this room/time
    if not _fill_title(page, title_box, title):
        return "unavailable"
    save = page.get_by_role("button", name="Save")                 # from your recording
    if not save.is_enabled():
        return "unavailable"                                       # Robin greys out Save on conflicts
    if dry_run:
        return "would-book"

    # Robin's page also sends ordinary lookups as POSTs, so a write reply alone doesn't prove a
    # booking: it only counts once the form has closed and no write request was refused.
    is_write = _save_reply_matcher(host)
    replies = []
    on_resp = lambda r: replies.append(_reply_ok(r)) if is_write(r) else None
    page.on("response", on_resp)
    try:
        save.click()
        try:
            title_box.wait_for(state="hidden", timeout=15000)
            closed = True
        except PWTimeout:
            closed = False
        page.wait_for_timeout(1000)                                # let the last replies arrive
    finally:
        page.remove_listener("response", on_resp)

    if not all(replies):
        return "unavailable"                                       # Robin refused the save, e.g. a conflict
    if closed:
        return "booked"
    # Form still open: nothing was sent means Save did nothing; a sent-and-accepted write is
    # ambiguous, so don't try another room (that could double-book) and let the user check.
    return "unsure" if replies else "unavailable"


def logged_in(page: Page, host: str) -> bool:
    return host in page.url and "/login" not in page.url
