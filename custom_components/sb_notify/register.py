"""The register: every open problem (alert) and household notice, and the rules for them.

Pure Python, no Home Assistant import, so the rules can be tested offline. Every
method takes `now` (epoch seconds) and returns a list of EFFECTS for the caller to
carry out; the register itself never talks to a phone:

    {"op": "show_alert", "key": k, "loud": bool}   send/replace the alert's card
    {"op": "show_resolved", "key": k}              replace it with a short "Resolved" card
    {"op": "show_notice", "key": k, "loud": bool}  send/replace a notice's card
    {"op": "show_reply", "key": k, "title": t, "text": s, "seconds": n}
                                                   replace a question's card with a short answer
    {"op": "refresh"}                              nothing on the phone; save and redraw the page
    {"op": "clear", "tag": t}                      remove a card from the phone
    {"op": "event", "key": k, "state": s, "severity": v}   an alert changed state

Alerts:  raise → open → (dismiss → dismissed) → resolve → resolved → gone after `resolved`
         secs, into `history`. Raising an open key again only refreshes it; it notifies
         again only when the severity goes UP. `info` alerts are kept and shown in the
         sensor, never pushed.
Dismiss: the card leaves the phone and reminders stop. The alert stays in the register
         until resolved, and comes back to the phone once after `dismiss` seconds if still
         open (0 = never), or at once if its severity goes up. One button, by design
         (2026-11-02): a dismissed problem must not be able to go quiet for good.
Notices: notify → shown, replaced by key → cleared by `clear` or when their ttl runs out.
Questions: a notice with buttons. ask → asked → (answer) → running → finish: a short reply and
         gone, or asked again with a note when it failed, so it can be retried. A "remind me"
         button → waiting (off the phone) → asked again later. A button with neither just
         closes it. Every ask has a new `token`, so a button on an old card can't answer a
         newer question with the same key.
"""

from __future__ import annotations

from typing import Any

from .const import (
    DEFAULT_NOTICE_TTL, FAILED_MIN_SECONDS, HISTORY_SIZE, Q_ASKED, Q_RUNNING, Q_WAITING, REPLY_SECONDS, SEVERITIES, ST_DISMISSED, ST_OPEN, ST_RESOLVED, TAG_ALERT, TAG_NOTICE,
)


def rank(severity: str) -> int:
    return SEVERITIES.index(severity) if severity in SEVERITIES else 1


def alert_tag(key: str) -> str:
    return TAG_ALERT + key


def notice_tag(key: str) -> str:
    return TAG_NOTICE + key


def _migrate(a: dict) -> dict:
    """0.1.0 stored `acked` + `snoozed_until`; both became dismissed + `returns_at`."""
    if "snoozed_until" in a:
        a["returns_at"] = a.pop("snoozed_until")
    a.setdefault("returns_at", None)
    if a["state"] == "acked":
        a["state"] = ST_DISMISSED
    return a


class Register:
    """`settings` (seconds): critical, warning, resolved, dismiss (0 = a dismissed alert never returns)."""

    def __init__(self, settings: dict[str, float], data: dict | None = None) -> None:
        self.settings = settings
        data = data or {}
        self.alerts: dict[str, dict[str, Any]] = {k: _migrate(a) for k, a in data.get("alerts", {}).items()}
        self.notices: dict[str, dict[str, Any]] = data.get("notices", {})
        self.history: list[dict[str, Any]] = data.get("history", [])

    def dump(self) -> dict:
        return {"alerts": self.alerts, "notices": self.notices, "history": self.history}

    # ── alerts ────────────────────────────────────────────────────────────────

    def raise_(self, key: str, title: str, now: float, *, message: str = "", severity: str = "warning",
               url: str | None = None, source: str | None = None, ttl: float | None = None,
               channel: str | None = None, escalate: bool = False) -> list[dict]:
        """`escalate`: this update is worse even at the same severity (an outage spreading):
        notify with sound and bring the card back if it was dismissed."""
        severity = severity if severity in SEVERITIES else "warning"
        a = self.alerts.get(key)
        if a is None or a["state"] == ST_RESOLVED:
            a = self.alerts[key] = {
                "key": key, "title": title, "message": message, "severity": severity, "url": url,
                "source": source, "ttl": ttl, "channel": channel, "state": ST_OPEN, "first_seen": now, "last_seen": now,
                "count": 1, "notified_at": None, "notify_count": 0, "returns_at": None,
                "resolved_at": None, "resolve_message": None,
            }
            return [self._event(a)] + self._push(a, now, loud=True)

        went_up = rank(severity) > rank(a["severity"])
        a.update(title=title, message=message, severity=severity, last_seen=now)
        for field, value in (("url", url), ("source", source), ("ttl", ttl), ("channel", channel)):   # left out = keep
            if value is not None:
                a[field] = value
        a["count"] += 1
        if went_up or escalate:           # worse than before: back on the phone, loud
            a["state"] = ST_OPEN
            a["returns_at"] = None
            return [self._event(a)] + self._push(a, now, loud=True)
        if a["state"] == ST_DISMISSED:    # dismissed: stays off the phone
            return []
        return self._push(a, now, loud=False, count=False)   # refresh the text silently

    def resolve(self, key: str, now: float, message: str | None = None) -> list[dict]:
        a = self.alerts.get(key)
        if a is None or a["state"] == ST_RESOLVED:
            return []
        on_phone = a["state"] == ST_OPEN and a["notify_count"] > 0
        a.update(state=ST_RESOLVED, resolved_at=now, resolve_message=message, returns_at=None)
        fx = [self._event(a)]
        if on_phone:                      # say so where it was seen, briefly
            fx.append({"op": "show_resolved", "key": key})
        a["on_phone"] = on_phone
        return fx

    def dismiss(self, key: str, now: float) -> list[dict]:
        a = self.alerts.get(key)
        if a is None or a["state"] != ST_OPEN:
            return []
        a["state"] = ST_DISMISSED
        back = self.settings.get("dismiss") or 0
        a["returns_at"] = now + back if back > 0 else None
        fx = [self._event(a)]
        if a["notify_count"]:
            fx.append({"op": "clear", "tag": alert_tag(key)})
        return fx

    # ── notices ───────────────────────────────────────────────────────────────

    def notify(self, key: str, title: str, now: float, *, message: str = "", url: str | None = None,
               ttl: float | None = None, loud: bool = False) -> list[dict]:
        ttl = DEFAULT_NOTICE_TTL if ttl is None else ttl
        self.notices[key] = {
            "key": key, "title": title, "message": message, "url": url, "loud": loud,
            "posted_at": now, "expires_at": now + ttl if ttl > 0 else None,
        }
        return [{"op": "show_notice", "key": key, "loud": loud}]

    def clear(self, key: str) -> list[dict]:
        if self.notices.pop(key, None) is None:
            return []
        return [{"op": "clear", "tag": notice_tag(key)}]

    # ── questions ─────────────────────────────────────────────────────────────

    def ask(self, key: str, title: str, now: float, *, buttons: list[dict], token: str, message: str = "",
            url: str | None = None, ttl: float | None = None, loud: bool | None = None) -> list[dict]:
        """`loud` left out = the user's setting for questions."""
        ttl = DEFAULT_NOTICE_TTL if ttl is None else ttl
        fx = self.notify(key, title, now, message=message, url=url, ttl=ttl)
        self.notices[key].update(loud=loud, ttl=ttl, buttons=buttons, token=token, state=Q_ASKED,
                                 pressed=None, note=None, asks_at=None)
        return fx

    def question(self, *, key: str | None = None, token: str | None = None) -> dict | None:
        for n in self.notices.values():
            if n.get("buttons") and (n["key"] == key if key is not None else n["token"] == token):
                return n
        return None

    def answer(self, key: str, button_id: str, now: float) -> tuple[dict | None, list[dict]]:
        """A button was pressed → (the button, effects), or (None, []) when there is nothing to
        do. The caller runs the button's actions, if it has any, and then calls `finish`."""
        n = self.question(key=key)
        b = next((b for b in n["buttons"] if b["id"] == button_id), None) if n else None
        if b is None or n["state"] == Q_RUNNING:
            return None, []
        if b["actions"]:
            n.update(state=Q_RUNNING, pressed=b["title"], note=None, asks_at=None)
            return b, [{"op": "refresh"}]
        if b["remind_after"]:
            n.update(state=Q_WAITING, note=None, asks_at=now + b["remind_after"], expires_at=None)
            return b, [{"op": "show_reply", "key": key, "title": n["title"], "text": None, "seconds": REPLY_SECONDS}]
        return b, self.clear(key)

    def finish(self, key: str, token: str, now: float, *, ok: bool, text: str) -> list[dict]:
        """The pressed button's actions ended. `text` says how, for the phone."""
        n = self.notices.get(key)
        if n is None or n.get("token") != token:      # cleared or asked again meanwhile
            return []
        if ok:
            del self.notices[key]
            return [{"op": "show_reply", "key": key, "title": n["title"], "text": text, "seconds": REPLY_SECONDS}]
        n.update(state=Q_ASKED, pressed=None, note=text)
        if n["expires_at"] is not None:
            n["expires_at"] = max(n["expires_at"], now + FAILED_MIN_SECONDS)
        return [{"op": "show_notice", "key": key, "loud": True}]

    def interrupted(self, now: float) -> list[dict]:
        """At start: buttons whose actions were under way when Home Assistant stopped."""
        fx: list[dict] = []
        for n in list(self.notices.values()):
            if n.get("state") == Q_RUNNING:
                fx += self.finish(n["key"], n["token"], now, ok=False, text=(
                    f"{n['pressed']}: Home Assistant restarted meanwhile, so check whether it worked."))
        return fx

    # ── time ──────────────────────────────────────────────────────────────────

    def tick(self, now: float) -> list[dict]:
        """Dismissals ending, re-notification, stale TTLs, and retiring what has run its course."""
        fx: list[dict] = []
        s = self.settings
        for key, a in list(self.alerts.items()):
            if a["state"] == ST_RESOLVED:
                if now - a["resolved_at"] >= s["resolved"]:
                    del self.alerts[key]
                    self._remember(a)
                    if a.get("on_phone"):
                        fx.append({"op": "clear", "tag": alert_tag(key)})
                continue
            if a["ttl"] and now - a["last_seen"] > a["ttl"]:
                fx += self.resolve(key, now, "No longer reported; assumed fixed")
                continue
            if a["state"] == ST_DISMISSED:
                if a["returns_at"] is not None and now >= a["returns_at"]:
                    a["returns_at"] = None
                    a["state"] = ST_OPEN
                    fx += [self._event(a)] + self._push(a, now, loud=True)
                continue
            if a["notified_at"] is None:
                continue
            since = now - a["notified_at"]
            if a["severity"] == "critical" and since >= s["critical"]:
                fx += self._push(a, now, loud=True)
            elif a["severity"] == "warning" and a["notify_count"] == 1 and since >= s["warning"]:
                fx += self._push(a, now, loud=True)
        for key, n in list(self.notices.items()):
            if n.get("state") == Q_RUNNING:
                continue                  # finish() decides
            if n.get("state") == Q_WAITING:
                if now >= n["asks_at"]:
                    n.update(state=Q_ASKED, asks_at=None, posted_at=now,
                             expires_at=now + n["ttl"] if n["ttl"] > 0 else None)
                    fx.append({"op": "show_notice", "key": key, "loud": True})
                continue
            if n["expires_at"] is not None and now >= n["expires_at"]:
                fx += self.clear(key)
        return fx

    # ── views ─────────────────────────────────────────────────────────────────

    def open_alerts(self) -> list[dict]:
        """Open and dismissed alerts, worst first, then oldest first."""
        live = [a for a in self.alerts.values() if a["state"] != ST_RESOLVED]
        return sorted(live, key=lambda a: (-rank(a["severity"]), a["first_seen"]))

    # ── internals ─────────────────────────────────────────────────────────────

    def _remember(self, a: dict) -> None:
        self.history.insert(0, {k: a.get(k) for k in (
            "key", "title", "severity", "source", "count", "first_seen", "resolved_at", "resolve_message")})
        del self.history[HISTORY_SIZE:]

    def _push(self, a: dict, now: float, *, loud: bool, count: bool = True) -> list[dict]:
        if a["severity"] == "info":
            return []
        if count or a["notified_at"] is None:
            a["notified_at"] = now
            a["notify_count"] += 1
        return [{"op": "show_alert", "key": a["key"], "loud": loud}]

    @staticmethod
    def _event(a: dict) -> dict:
        return {"op": "event", "key": a["key"], "state": a["state"], "severity": a["severity"]}
