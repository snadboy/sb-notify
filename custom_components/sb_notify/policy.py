"""Where an alert or notice shows and how it sounds: the user's settings, applied.

Pure Python, no Home Assistant import (tested offline).

Settings (edited on the sidebar page's Settings tab, stored in .storage/sb_notify.settings):

    types:   {critical|warning|info|notice|question: {show, sound}}   what happens by default
    sources: {<source>: {show?, sound?}}                      overrides, one per source

    show:  "card"    its own card on the phone
           "summary" a line on the one summary card
           "page"    only on the SB Notify page in HA
    sound: "ring" | "silent" | "alarm" (the phone channel named in `alarm_channel`)

A source is an alert's `source`, else the part of its key before the first ':'
("laundry:dryer" → laundry). An override's sound may be left unset: then the automation
decides (a notice's `loud`, an alert's `channel`), and failing that the type's default.
That is how laundry rings when it finishes but not when it starts.

A question (a notice with buttons) is its own type. The summary card has no room for its
buttons, so "summary" means "card" for it; "page" is honoured, the page shows the buttons.
"""

from __future__ import annotations

import copy

from .const import CH_CRITICAL, CH_NOTICE, CH_NOTICE_LOUD, CH_WARNING

SHOWS = ("card", "summary", "page")
SOUNDS = ("ring", "silent", "alarm")

DEFAULT_SETTINGS: dict = {
    "types": {
        "critical": {"show": "card", "sound": "ring"},
        "warning": {"show": "summary", "sound": "silent"},
        "info": {"show": "page", "sound": "silent"},
        "notice": {"show": "summary", "sound": "silent"},
        "question": {"show": "card", "sound": "ring"},
    },
    "sources": {},
    "critical_renotify_hours": 4.0,   # a critical alert with its own card rings again this often
    "warning_renotify_hours": 24.0,   # a warning with its own card is shown once more after this
    "resolved_minutes": 15.0,         # a "Resolved" card stays this long
    "dismiss_return_hours": 24.0,     # a dismissed alert still open comes back after this (0 = never)
    "alarm_channel": "alarm",
    "summary_url": "/sb-notify",      # where the summary card's tap and Open button go
    "seen_sources": [],               # every source that has sent something, for the Settings tab
}


def merged(stored: dict | None) -> dict:
    """Defaults filled in under whatever is stored (new keys appear after an upgrade)."""
    out = copy.deepcopy(DEFAULT_SETTINGS)
    for k, v in (stored or {}).items():
        if k == "types":
            for t, d in (v or {}).items():
                out["types"].setdefault(t, {}).update({x: y for x, y in (d or {}).items() if y})
        elif k == "sources":
            out["sources"] = {s: {x: y for x, y in (d or {}).items() if y} for s, d in (v or {}).items()}
        elif v is not None:
            out[k] = v
    return out


def source_of(item: dict) -> str:
    return str(item.get("source") or str(item["key"]).split(":", 1)[0])


def decide(settings: dict, item: dict, kind: str) -> tuple[str, str]:
    """(show, sound) for an alert (kind "alert") or a notice (kind "notice").

    sound is one of SOUNDS, or "custom" when the automation named its own channel."""
    question = kind == "notice" and bool(item.get("buttons"))
    typ = item.get("severity", "warning") if kind == "alert" else "question" if question else "notice"
    t = settings["types"].get(typ, {})
    o = settings["sources"].get(source_of(item), {})
    show = o.get("show") or t.get("show") or "summary"
    if question and show == "summary":
        show = "card"
    sound = o.get("sound")
    if not sound:
        if item.get("channel"):
            sound = "custom"
        elif item.get("loud"):
            sound = "ring"
        elif question and item.get("loud") is False:
            sound = "silent"
        else:
            sound = t.get("sound") or "silent"
    return show, sound


def channel(settings: dict, item: dict, kind: str, sound: str) -> tuple[str, str]:
    """(channel name, importance) for an item's own card."""
    if sound == "alarm":
        return settings.get("alarm_channel") or "alarm", "high"
    if sound == "custom":
        return item["channel"], "high"
    if kind == "alert":
        return (CH_CRITICAL, "high") if sound == "ring" else (CH_WARNING, "low")
    return (CH_NOTICE_LOUD, "default") if sound == "ring" else (CH_NOTICE, "low")
