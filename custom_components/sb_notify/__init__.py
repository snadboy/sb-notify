"""SB Notify — one door for phone notifications, in one Android group.

Alerts (something is broken): `sb_notify.raise` / `.resolve` / `.dismiss` keep a register
of open problems keyed by a stable `key`. Notices (household status): `sb_notify.notify` /
`.clear`, one per key, replaced in place and cleared when their ttl runs out. Questions:
`sb_notify.ask` is a notice with up to three buttons of the caller's own; a press (phone, page
or `sb_notify.answer`) runs that button's actions here and says whether it worked (answer.py).

What reaches the phone is the user's choice, set on the sidebar page's Settings tab
(policy.py): each alert or notice gets its own card, a line on the one summary card, or
stays on the page only; and rings, stays silent or uses the alarm channel. By default
only critical alerts get a card of their own; everything else is a line on the summary.

The rules live in register.py, the choice in policy.py and the card layouts in render.py
(all HA-free and tested offline); this module stores them, runs the clock and talks to
the phone. External systems (PKDB, Windmill, Ansible) call the same services over REST.
Senders that only know `notify.*` (SB Watch) use `notify.sb_notify` (bridge.py).

The sidebar page (/sb-notify) is one JS module served by this integration. It reads the
two sensors' attributes, calls the services, and reads/saves settings over websocket.
"""

from __future__ import annotations

import asyncio
import logging
import secrets
import time
from datetime import timedelta
from pathlib import Path
from typing import Any

import voluptuous as vol

from homeassistant.components import frontend, panel_custom, websocket_api
from homeassistant.components.http import StaticPathConfig
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EVENT_HOMEASSISTANT_STARTED, Platform
from homeassistant.core import Context, CoreState, Event, HomeAssistant, ServiceCall, callback
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.helpers.event import async_track_time_interval
from homeassistant.helpers.storage import Store
from homeassistant.loader import async_get_integration
from homeassistant.util import dt as dt_util

from . import answer, bridge, policy, render
from .const import (
    ACTION_ANSWER, ACTION_DISMISS, ACTION_DISMISS_WARNINGS, CH_CRITICAL, CH_NOTICE, CH_NOTICE_LOUD, CH_RESOLVED, CH_SUMMARY,
    CH_WARNING, CONF_CRITICAL_HOURS, CONF_DISMISS_HOURS, CONF_NOTIFY, CONF_RESOLVED_MINUTES, CONF_WARNING_HOURS,
    DEFAULTS, DOMAIN, EVENT_ALERT, EVENT_ANSWER, LEGACY_ACTIONS, PANEL_URL, Q_WAITING, SETTINGS_KEY, SEVERITIES, SIGNAL_UPDATE, ST_OPEN,
    ST_RESOLVED, STATIC_URL, STORE_KEY, STORE_VERSION, TAG_HEAD, TAG_SUMMARY, TICK_SECONDS,
    WORKING_AFTER_SECONDS,
)
from .register import Register, alert_tag, notice_tag

_LOGGER = logging.getLogger(__name__)
PLATFORMS = [Platform.SENSOR]

_secs = vol.All(cv.time_period, lambda td: td.total_seconds())
SCHEMAS = {
    "raise": vol.Schema({
        vol.Required("key"): cv.string,
        vol.Required("title"): cv.string,
        vol.Optional("message", default=""): cv.string,
        vol.Optional("severity", default="warning"): vol.In(SEVERITIES),
        vol.Optional("url"): cv.string,
        vol.Optional("source"): cv.string,
        vol.Optional("ttl"): _secs,
        vol.Optional("channel"): cv.string,
        vol.Optional("escalate", default=False): cv.boolean,
    }),
    "resolve": vol.Schema({vol.Required("key"): cv.string, vol.Optional("message"): cv.string}),
    "dismiss": vol.Schema({vol.Required("key"): cv.string}),
    "notify": vol.Schema({
        vol.Required("key"): cv.string,
        vol.Required("title"): cv.string,
        vol.Optional("message", default=""): cv.string,
        vol.Optional("url"): cv.string,
        vol.Optional("ttl"): _secs,
        vol.Optional("loud", default=False): cv.boolean,
    }),
    "clear": vol.Schema({vol.Required("key"): cv.string}),
    "ask": vol.Schema({
        vol.Required("key"): cv.string,
        vol.Required("title"): cv.string,
        vol.Optional("message", default=""): cv.string,
        vol.Required("buttons"): answer.BUTTONS_SCHEMA,
        vol.Optional("url"): cv.string,
        vol.Optional("ttl"): _secs,
        vol.Optional("loud"): cv.boolean,
    }),
    "answer": vol.Schema({vol.Required("key"): cv.string, vol.Required("button"): cv.string}),
}
NOTIFY_SCHEMA = vol.Schema({
    vol.Required("message"): cv.string,
    vol.Optional("title"): cv.string,
    vol.Optional("target"): object,
    vol.Optional("data"): dict,
}, extra=vol.ALLOW_EXTRA)

_RULE = vol.Schema({vol.Optional("show"): vol.Any(None, "", vol.In(policy.SHOWS)),
                    vol.Optional("sound"): vol.Any(None, "", vol.In(policy.SOUNDS))})
_HOURS = vol.All(vol.Coerce(float), vol.Range(min=0, max=24 * 30))
SETTINGS_SCHEMA = vol.Schema({
    vol.Optional("types"): {vol.In(["critical", "warning", "info", "notice", "question"]): _RULE},
    vol.Optional("sources"): {cv.string: _RULE},
    vol.Optional("critical_renotify_hours"): vol.All(vol.Coerce(float), vol.Range(min=0.25, max=48)),
    vol.Optional("warning_renotify_hours"): vol.All(vol.Coerce(float), vol.Range(min=1, max=24 * 7)),
    vol.Optional("resolved_minutes"): vol.All(vol.Coerce(float), vol.Range(min=1, max=24 * 60)),
    vol.Optional("dismiss_return_hours"): _HOURS,
    vol.Optional("alarm_channel"): vol.All(cv.string, vol.Length(min=1, max=60)),
    vol.Optional("summary_url"): vol.All(cv.string, vol.Length(min=1, max=200)),
}, extra=vol.REMOVE_EXTRA)


def _since(t: float) -> str:
    return dt_util.as_local(dt_util.utc_from_timestamp(t)).strftime("%b %-d %H:%M")


class Notifier:
    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        self.hass = hass
        self.entry = entry
        self.opts = {**DEFAULTS, **entry.options}
        self.store = Store(hass, STORE_VERSION, STORE_KEY)
        self.settings_store = Store(hass, STORE_VERSION, SETTINGS_KEY)
        self.settings = policy.merged(None)
        self.register = Register(self._seconds())
        self.posted: set[str] = set()       # tags SB Notify has put on the phone and not cleared
        self._summary: tuple | None = None
        self._regroup = False               # re-post own cards once (moved group / channel)
        self._unsubs: list = []
        self._answered: dict[str, float] = {}   # tokens of questions answered lately (a double tap)

    def _seconds(self) -> dict[str, float]:
        s = self.settings
        return {"critical": s["critical_renotify_hours"] * 3600, "warning": s["warning_renotify_hours"] * 3600,
                "resolved": s["resolved_minutes"] * 60, "dismiss": s["dismiss_return_hours"] * 3600}

    async def async_load(self) -> None:
        stored = await self.settings_store.async_load()
        if stored is None:                  # first 0.4.0 start: carry 0.3.0's timings over
            o = self.entry.options
            stored = {k: o[k] for k in (CONF_CRITICAL_HOURS, CONF_WARNING_HOURS, CONF_RESOLVED_MINUTES,
                                        CONF_DISMISS_HOURS) if k in o}
        self.settings = policy.merged(stored)
        data = await self.store.async_load() or {}
        self.register = Register(self._seconds(), data)
        summ = data.get("summary")
        self._summary = tuple(summ) if summ else None
        if "posted" in data:
            self.posted = set(data["posted"])
        else:                               # upgrade from 0.3.0: assume what it may have posted is there
            r = self.register
            self.posted = {alert_tag(k) for k, a in r.alerts.items() if a.get("notify_count")}
            self.posted |= {notice_tag(k) for k in r.notices}
            self.posted.add(TAG_HEAD)
            self._regroup = True

    def _dump(self) -> dict:
        return {**self.register.dump(), "summary": list(self._summary) if self._summary else None,
                "posted": sorted(self.posted)}

    @callback
    def start(self) -> None:
        self._unsubs.append(self.hass.bus.async_listen("mobile_app_notification_action", self._on_action))

        async def _tick(_now=None) -> None:
            await self.apply(self.register.tick(time.time()))

        async def _first() -> None:
            await self.apply(self.register.interrupted(time.time()))
            await self.resync()
            await _tick()

        @callback
        def _go(_event: Event | None = None) -> None:
            self._unsubs.append(async_track_time_interval(self.hass, _tick, timedelta(seconds=TICK_SECONDS)))
            self.hass.async_create_task(_first())

        # The phone's notify service only exists once mobile_app is up: start the clock then.
        if self.hass.state is CoreState.running:
            _go()
        else:
            self._unsubs.append(self.hass.bus.async_listen_once(EVENT_HOMEASSISTANT_STARTED, _go))

    @callback
    def stop(self) -> None:
        while self._unsubs:
            self._unsubs.pop()()

    # ── settings ──────────────────────────────────────────────────────────────

    def sources(self) -> list[str]:
        r = self.register
        found = {policy.source_of(x) for x in [*r.alerts.values(), *r.notices.values(), *r.history]}
        return sorted(found | set(self.settings["seen_sources"]) | set(self.settings["sources"]))

    def _seen(self, item: dict) -> None:
        src = policy.source_of(item)
        if src not in self.settings["seen_sources"]:
            self.settings["seen_sources"] = sorted({*self.settings["seen_sources"], src})
            self.settings_store.async_delay_save(lambda: self.settings, 1)

    async def save_settings(self, new: dict) -> None:
        keep = self.settings["seen_sources"]
        self.settings = policy.merged({**self.settings, **new, "seen_sources": keep})
        await self.settings_store.async_save(self.settings)
        self.register.settings = self._seconds()
        self._regroup = True                # channels may have changed: re-post own cards silently
        await self.resync()
        async_dispatcher_send(self.hass, SIGNAL_UPDATE)

    # ── services and phone buttons ────────────────────────────────────────────

    async def handle(self, call: ServiceCall) -> None:
        d = dict(call.data)
        if call.service == "answer":
            await self._answer_call(d["key"], d["button"], call.context)
            return
        if call.service == "ask":
            d["buttons"] = await answer.prepare(self.hass, d["buttons"])
        await self.apply(self._run(call.service, d))

    async def handle_notify(self, call: ServiceCall) -> None:
        """`notify.sb_notify`: a plain notify call, made into notices (bridge.py)."""
        calls = bridge.translate(call.data.get("message", ""), call.data.get("title"), call.data.get("data"),
                                 self.register.notices)
        fx: list[dict] = []
        for service, fields in calls:
            fx += self._run(service, fields)
        await self.apply(fx)

    def _run(self, service: str, d: dict[str, Any]) -> list[dict]:
        now = time.time()
        r = self.register
        match service:
            case "raise":
                key = d.pop("key")
                fx = r.raise_(key, d.pop("title"), now, **d)
                self._seen(r.alerts[key])
            case "resolve":
                fx = r.resolve(d["key"], now, d.get("message"))
            case "dismiss":
                fx = r.dismiss(d["key"], now)
            case "notify":
                key = d.pop("key")
                fx = r.notify(key, d.pop("title"), now, **d)
                self._seen(r.notices[key])
            case "ask":
                key = d.pop("key")
                fx = r.ask(key, d.pop("title"), now, token=secrets.token_hex(4), **d)
                self._seen(r.notices[key])
            case "clear":
                fx = r.clear(d["key"])
            case _:
                fx = []
        return fx

    async def _on_action(self, event: Event) -> None:
        action = str(event.data.get("action") or "")
        now = time.time()
        if action == ACTION_DISMISS_WARNINGS:
            fx: list[dict] = []
            for a in self.register.open_alerts():
                if a["state"] == ST_OPEN and a["severity"] == "warning":
                    fx += self.register.dismiss(a["key"], now)
            await self.apply(fx)
            return
        if action.startswith(ACTION_ANSWER):
            token, _, button_id = action[len(ACTION_ANSWER):].partition(":")
            n = self.register.question(token=token)
            if n is not None:
                await self._answer(n, button_id, event.context)
            elif now - self._answered.get(token, 0) > 60:     # else: the second tap of a double tap
                await self._send(render.too_late())
            return
        for prefix in (ACTION_DISMISS, *LEGACY_ACTIONS):
            if action.startswith(prefix):
                await self.apply(self.register.dismiss(action[len(prefix):], now))
                return

    # ── questions ─────────────────────────────────────────────────────────────

    async def _answer_call(self, key: str, button: str, context: Context) -> None:
        """`sb_notify.answer`, also what the page's buttons call. `button`: its id or its title."""
        n = self.register.question(key=key)
        if n is None:
            raise ServiceValidationError(f"There is no open question '{key}'")
        b = next((b for b in n["buttons"] if button in (b["id"], b["title"])), None)
        if b is None:
            raise ServiceValidationError(f"'{key}' has no button '{button}'")
        await self._answer(n, b["id"], context)

    async def _answer(self, n: dict, button_id: str, context: Context) -> None:
        now = time.time()
        key, token = n["key"], n["token"]
        b, fx = self.register.answer(key, button_id, now)
        if b is None:                       # already being carried out
            return
        self._answered = {t: at for t, at in self._answered.items() if now - at < 60} | {token: now}
        for f in fx:
            if f["op"] == "show_reply":
                at = dt_util.as_local(dt_util.utc_from_timestamp(n["asks_at"]))
                f["text"] = f"I'll ask again at {at.strftime('%-I:%M %p')}."
        await self.apply(fx)
        if b["actions"]:
            self.entry.async_create_background_task(
                self.hass, self._carry_out(key, token, b, context), f"{DOMAIN} answer {key}")
        else:
            self._fire_answer(key, b, "later" if b["remind_after"] else "closed", "", context)

    async def _carry_out(self, key: str, token: str, b: dict, context: Context) -> None:
        """Run a pressed button's actions and say what came of it. Dropped when the entry unloads
        or HA stops; the question is then still "running" and `interrupted` picks it up."""
        task = self.hass.async_create_task(answer.run(self.hass, b, context), f"{DOMAIN} button")
        try:
            done, _ = await asyncio.wait({task}, timeout=WORKING_AFTER_SECONDS)
            n = self.register.notices.get(key)
            if not done and n is not None and n.get("token") == token:
                await self._notice_card(n, quiet=True)          # "working on it…"
            result, why = await task
        finally:
            task.cancel()
        self._answered[token] = time.time()
        text = {"done": "done.", "sent": "sent, with no errors."}.get(result, f"that didn't work ({why[:200]}).")
        await self.apply(self.register.finish(key, token, time.time(), ok=result != "failed",
                                              text=f"{b['title']}: {text}"))
        self._fire_answer(key, b, result, why, context)

    @callback
    def _fire_answer(self, key: str, b: dict, result: str, detail: str, context: Context) -> None:
        self.hass.bus.async_fire(EVENT_ANSWER, {"key": key, "button": b["id"], "title": b["title"],
                                                "result": result, "detail": detail}, context=context)

    # ── effects ───────────────────────────────────────────────────────────────

    async def apply(self, fx: list[dict]) -> None:
        r = self.register
        for f in fx:
            match f["op"]:
                case "event":
                    self.hass.bus.async_fire(EVENT_ALERT, {k: f[k] for k in ("key", "state", "severity")})
                case "show_alert":
                    await self._alert_card(r.alerts[f["key"]], loud=f["loud"])
                case "show_resolved":
                    a = r.alerts[f["key"]]
                    if alert_tag(a["key"]) in self.posted:    # only where its own card was
                        await self._send(render.resolved(a, linger_seconds=r.settings["resolved"]))
                case "show_notice":
                    if f["key"] in r.notices:                 # an action may have cleared it meanwhile
                        await self._notice_card(r.notices[f["key"]])
                case "show_reply":
                    tag = notice_tag(f["key"])
                    if tag in self.posted:
                        await self._send(render.reply(tag, f["title"], f["text"], seconds=f["seconds"]))
                        self.posted.discard(tag)              # it goes away by itself
                case "clear":
                    await self._clear(f["tag"])
        await self._update_summary()
        if fx:
            self.store.async_delay_save(self._dump, 1)
            async_dispatcher_send(self.hass, SIGNAL_UPDATE)

    async def _alert_card(self, a: dict, *, loud: bool) -> None:
        show, sound = policy.decide(self.settings, a, "alert")
        if show == "card" and a["state"] == ST_OPEN and a["severity"] != "info":
            ch, imp = policy.channel(self.settings, a, "alert", sound)
            await self._send(render.alert(a, loud=loud and sound != "silent", since=_since, channel=ch, importance=imp))
        else:
            await self._clear(alert_tag(a["key"]))

    async def _notice_card(self, n: dict, *, quiet: bool = False) -> None:
        if n.get("state") == Q_WAITING:     # "remind me": its time has not come
            return
        show, sound = policy.decide(self.settings, n, "notice")
        if show == "card":
            ch, imp = policy.channel(self.settings, n, "notice", sound)
            await self._send(render.notice(n, now=time.time(), loud=not quiet and sound != "silent",
                                           channel=ch, importance=imp))
        else:
            await self._clear(notice_tag(n["key"]))

    async def resync(self) -> None:
        """Make the phone match the register and the settings: post missing own cards
        (silently), clear cards that now belong on the summary, refresh the summary."""
        r = self.register
        regroup, self._regroup = self._regroup, False
        for a in list(r.alerts.values()):
            tag = alert_tag(a["key"])
            if a["state"] == ST_RESOLVED:
                continue                    # its Resolved card clears itself
            show, _ = policy.decide(self.settings, a, "alert")
            wants = show == "card" and a["state"] == ST_OPEN and a["severity"] != "info"
            if wants and (regroup or tag not in self.posted):
                await self._alert_card(a, loud=False)
            elif not wants:
                await self._clear(tag)
        for n in list(r.notices.values()):
            show, _ = policy.decide(self.settings, n, "notice")
            if show == "card" and (regroup or notice_tag(n["key"]) not in self.posted):
                await self._notice_card(n, quiet=True)
            elif show != "card":
                await self._clear(notice_tag(n["key"]))
        await self._clear(TAG_HEAD)
        await self._update_summary(force=regroup)
        self.store.async_delay_save(self._dump, 1)

    async def _update_summary(self, *, force: bool = False) -> None:
        r = self.register
        alerts = [a for a in r.open_alerts() if a["state"] == ST_OPEN and a["severity"] != "info"
                  and policy.decide(self.settings, a, "alert")[0] != "page"]
        notices = [n for n in sorted(r.notices.values(), key=lambda n: -n["posted_at"])
                   if policy.decide(self.settings, n, "notice")[0] == "summary"]
        card = render.summary(alerts, notices, url=self.settings["summary_url"])
        sig = (card["title"], card["message"], len(card["data"]["actions"])) if card else None
        if sig == self._summary and not force:
            return
        self._summary = sig
        if card:
            await self._send(card)
        else:
            await self._clear(TAG_SUMMARY)

    async def _clear(self, tag: str) -> None:
        if tag in self.posted:              # never spend a push clearing what isn't there
            await self._send(render.clear(tag))

    async def _send(self, payload: dict) -> None:
        tag = payload.get("data", {}).get("tag")
        domain, _, service = self.opts[CONF_NOTIFY].partition(".")
        try:
            await self.hass.services.async_call(domain, service, payload, blocking=True)
        except Exception:  # noqa: BLE001 — one failed send must not stop the rest, or the register
            _LOGGER.warning("SB Notify: %s.%s failed for %s", domain, service, tag, exc_info=True)
            return
        if tag:
            if payload.get("message") == render.CLEAR:
                self.posted.discard(tag)
            else:
                self.posted.add(tag)


# ── websocket: the Settings tab ──────────────────────────────────────────────

def _notifier(hass: HomeAssistant) -> Notifier | None:
    return hass.data.get(DOMAIN)


def _settings_reply(n: Notifier) -> dict:
    s = n.settings
    return {
        "settings": {k: v for k, v in s.items() if k != "seen_sources"},
        "sources": n.sources(),
        "channels": {"ring_alert": CH_CRITICAL, "silent_alert": CH_WARNING, "ring_notice": CH_NOTICE_LOUD,
                     "silent_notice": CH_NOTICE, "resolved": CH_RESOLVED, "summary": CH_SUMMARY,
                     "alarm": s["alarm_channel"]},
    }


@websocket_api.websocket_command({vol.Required("type"): f"{DOMAIN}/settings"})
@callback
def ws_get_settings(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict) -> None:
    n = _notifier(hass)
    if n is None:
        connection.send_error(msg["id"], "not_loaded", "SB Notify is not set up")
        return
    connection.send_result(msg["id"], _settings_reply(n))


@websocket_api.websocket_command({vol.Required("type"): f"{DOMAIN}/settings/save", vol.Required("settings"): dict})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_save_settings(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict) -> None:
    n = _notifier(hass)
    if n is None:
        connection.send_error(msg["id"], "not_loaded", "SB Notify is not set up")
        return
    try:
        new = SETTINGS_SCHEMA(msg["settings"])
    except vol.Invalid as err:
        connection.send_error(msg["id"], "invalid", str(err))
        return
    await n.save_settings(new)
    connection.send_result(msg["id"], _settings_reply(n))


async def _register_panel(hass: HomeAssistant) -> None:
    """The sidebar page and its websocket commands. Once per HA run."""
    if hass.data.get(f"{DOMAIN}_panel"):
        return
    hass.data[f"{DOMAIN}_panel"] = True
    websocket_api.async_register_command(hass, ws_get_settings)
    websocket_api.async_register_command(hass, ws_save_settings)
    integration = await async_get_integration(hass, DOMAIN)
    try:
        await hass.http.async_register_static_paths(
            [StaticPathConfig(STATIC_URL, str(Path(__file__).parent / "frontend"), False)])
        await panel_custom.async_register_panel(
            hass, frontend_url_path=PANEL_URL, webcomponent_name="sb-notify-panel", sidebar_title="SB Notify",
            sidebar_icon="mdi:bell-badge-outline", module_url=f"{STATIC_URL}/sb-notify.js?v={integration.version}",
            embed_iframe=False, require_admin=False)
    except Exception:  # noqa: BLE001 — the page is a convenience; the notifications must work without it
        _LOGGER.exception("SB Notify: could not register the sidebar page")


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    await _register_panel(hass)
    notifier = Notifier(hass, entry)
    await notifier.async_load()
    entry.runtime_data = notifier
    hass.data[DOMAIN] = notifier
    for name, schema in SCHEMAS.items():
        hass.services.async_register(DOMAIN, name, notifier.handle, schema=schema)
    hass.services.async_register("notify", DOMAIN, notifier.handle_notify, schema=NOTIFY_SCHEMA)
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    notifier.start()
    entry.async_on_unload(entry.add_update_listener(_reload))
    return True


async def _reload(hass: HomeAssistant, entry: ConfigEntry) -> None:
    await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    notifier: Notifier = entry.runtime_data
    notifier.stop()
    await notifier.store.async_save(notifier._dump())
    for name in SCHEMAS:
        hass.services.async_remove(DOMAIN, name)
    hass.services.async_remove("notify", DOMAIN)
    hass.data.pop(DOMAIN, None)
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)


async def async_remove_entry(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Integration deleted: take the page out of the sidebar too."""
    if hass.data.pop(f"{DOMAIN}_panel", None):
        frontend.async_remove_panel(hass, PANEL_URL)
