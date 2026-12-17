"""`notify.sb_notify`: a plain notify service for senders that only know `notify.*`.

SB Watch (and anything else that would call notify.mobile_app_*) can point at
`notify.sb_notify` instead. A message becomes an SB Notify notice; the companion app's
`clear_notification` message clears it. HA-free so it is tested offline.

Key: `<source>:<tag>`. The source is `data.source`, else the title as a slug
("Garage Door Open timeout" → garage_door_open_timeout), so each sender (each SB Watch
rule) can be set on its own in Settings. A clear carries only the tag, so it clears
every open notice whose key ends in `:<tag>`; a renamed sender's old notice goes the same way.
"""

from __future__ import annotations

import re
from typing import Any, Iterable

CLEAR = "clear_notification"


def slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", (text or "").lower()).strip("_")


def _same_tag(keys: Iterable[str], tag: str) -> list[str]:
    return [k for k in keys if k == tag or k.endswith(f":{tag}")]


def translate(message: str, title: str | None, data: dict[str, Any] | None, open_keys: Iterable[str]) -> list[tuple[str, dict]]:
    """A notify call → SB Notify service calls, as (service, fields) pairs."""
    data = dict(data or {})
    keys = list(open_keys)
    tag = str(data.get("tag") or data.get("notification_id") or "").strip()
    if message == CLEAR:
        return [("clear", {"key": k}) for k in _same_tag(keys, tag)] if tag else []
    title = (title or "").strip()
    source = slug(str(data.get("source") or "")) or slug(title) or "notify"
    tag = tag or slug(title) or "message"
    key = str(data.get("key") or f"{source}:{tag}")
    calls = [("clear", {"key": k}) for k in _same_tag(keys, tag) if k != key]
    fields: dict[str, Any] = {"key": key, "title": title or message, "message": message if title else "",
                              "ttl": 0, "loud": bool(data.get("loud")) or data.get("priority") == "high"}
    url = data.get("clickAction") or data.get("url")
    if url:
        fields["url"] = str(url)
    return [*calls, ("notify", fields)]
