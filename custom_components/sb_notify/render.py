"""What each card looks like on the phone: register entries → HA Android notify payloads.

Pure Python. `since(epoch) -> str` formats a time for the card ("Oct 16 21:15"), and is
passed in so this module needs no time zone of its own. Which channel a card uses is
decided by policy.py from the user's settings and passed in.

Companion-app fields used (https://companion.home-assistant.io/docs/notifications/):
tag (replace in place), group (bundle), channel + importance (sound), alert_once
(update without sound), sticky (stays after a tap), timeout (seconds until it clears
itself), clickAction (where a tap goes), actions (buttons → mobile_app_notification_action).
"""

from __future__ import annotations

from collections.abc import Callable

from .const import (
    ACTION_DISMISS, ACTION_DISMISS_WARNINGS, CH_RESOLVED, CH_SUMMARY, GROUP, SUMMARY_LINES, TAG_SUMMARY,
)
from .register import alert_tag, notice_tag

CLEAR = "clear_notification"


def alert(a: dict, *, loud: bool, since: Callable[[float], str], channel: str, importance: str) -> dict:
    bits = [f"since {since(a['first_seen'])}"]
    if a["count"] > 1:
        bits.append(f"{a['count']:,} times")
    message = "\n".join(p for p in (a["message"], " · ".join(bits)) if p)
    actions = [{"action": ACTION_DISMISS + a["key"], "title": "Dismiss"}]
    if a.get("url"):
        actions.append({"action": "URI", "title": "Open", "uri": a["url"]})
    data = {
        "tag": alert_tag(a["key"]),
        "group": GROUP,
        "channel": channel,
        "importance": importance,
        "alert_once": not loud,
        "sticky": True,
        "actions": actions,
    }
    if a.get("url"):
        data["clickAction"] = a["url"]
    return {"title": a["title"], "message": message, "data": data}


def resolved(a: dict, *, linger_seconds: float) -> dict:
    data = {
        "tag": alert_tag(a["key"]),
        "group": GROUP,
        "channel": CH_RESOLVED,
        "importance": "low",
        "alert_once": True,
        "timeout": int(linger_seconds),
    }
    if a.get("url"):
        data["clickAction"] = a["url"]
    return {"title": f"Resolved: {a['title']}", "message": a.get("resolve_message") or "Back to normal", "data": data}


def notice(n: dict, *, now: float, loud: bool, channel: str, importance: str) -> dict:
    data = {
        "tag": notice_tag(n["key"]),
        "group": GROUP,
        "channel": channel,
        "importance": importance,
        "alert_once": not loud,
        "sticky": True,
    }
    if n["expires_at"] is not None:
        data["timeout"] = max(1, int(n["expires_at"] - now))
    if n.get("url"):
        data["clickAction"] = n["url"]
    if not n["message"]:                  # notify needs a message: a one-liner goes there, untitled
        return {"message": n["title"], "data": data}
    return {"title": n["title"], "message": n["message"], "data": data}


def _count(n: int, word: str) -> str:
    return f"{n} {word}" + ("" if n == 1 else "s")


def summary(alerts: list[dict], notices: list[dict], *, url: str) -> dict | None:
    """The one card that stands for everything open, or None when there is nothing.

    `alerts`: open alerts to list, worst first. `notices`: notices to list, newest first.
    Silent always; replaced in place. The title is the counts; Android shows the title and
    the first line when the card is collapsed, so the first line is the worst item."""
    if not alerts and not notices:
        return None
    crit = sum(1 for a in alerts if a["severity"] == "critical")
    warn = sum(1 for a in alerts if a["severity"] == "warning")
    parts = [f"{crit} critical" if crit else "", _count(warn, "warning") if warn else "",
             _count(len(notices), "notice") if notices else ""]
    titles = [a["title"] for a in alerts] + [n["title"] for n in notices]
    lines = titles[:SUMMARY_LINES]
    if len(titles) > SUMMARY_LINES:
        lines.append(f"+{len(titles) - SUMMARY_LINES} more")
    actions = [{"action": "URI", "title": "Open", "uri": url}]
    if warn:
        actions.append({"action": ACTION_DISMISS_WARNINGS, "title": "Dismiss warnings"})
    return {
        "title": " · ".join(p for p in parts if p),
        "message": "\n".join(lines),
        "data": {"tag": TAG_SUMMARY, "group": GROUP, "channel": CH_SUMMARY, "importance": "low",
                 "alert_once": True, "sticky": True, "clickAction": url, "actions": actions},
    }


def clear(tag: str) -> dict:
    return {"message": CLEAR, "data": {"tag": tag}}
