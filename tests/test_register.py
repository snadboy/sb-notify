"""Offline checks for register.py, policy.py, render.py and bridge.py.   python3 tests/test_register.py   (or pytest)

The package's __init__ imports Home Assistant, so the pure modules are loaded under a
stand-in package that never runs it.
"""

import importlib
import pathlib
import sys
import types

_pkg = types.ModuleType("sbn")
_pkg.__path__ = [str(pathlib.Path(__file__).resolve().parents[1] / "custom_components" / "sb_notify")]
sys.modules["sbn"] = _pkg
R = importlib.import_module("sbn.register")
V = importlib.import_module("sbn.render")
C = importlib.import_module("sbn.const")
P = importlib.import_module("sbn.policy")
B = importlib.import_module("sbn.bridge")

H = 3600
SETTINGS = {"critical": 4 * H, "warning": 24 * H, "resolved": 15 * 60, "dismiss": 24 * H}
since = lambda t: f"t{int(t)}"  # noqa: E731


def ops(fx, op=None):
    return [f for f in fx if op is None or f["op"] == op]


def shows(fx):
    return [(f["key"], f["loud"]) for f in ops(fx, "show_alert")]


def test_raise_new_notifies_loud_and_fires_event():
    r = R.Register(SETTINGS)
    fx = r.raise_("pkdb:task:tier2", "tier2 failing", 0, severity="critical")
    assert shows(fx) == [("pkdb:task:tier2", True)]
    assert ops(fx, "event")[0]["state"] == "open"


def test_reraise_same_severity_is_silent_and_counts():
    r = R.Register(SETTINGS)
    r.raise_("k", "t", 0)
    fx = r.raise_("k", "t", 60, message="new text")
    assert shows(fx) == [("k", False)]
    a = r.alerts["k"]
    assert a["count"] == 2 and a["message"] == "new text" and a["notify_count"] == 1


def test_reraise_higher_severity_undismisses_and_notifies_loud():
    r = R.Register(SETTINGS)
    r.raise_("k", "t", 0, severity="warning")
    r.dismiss("k", 10)
    fx = r.raise_("k", "t", 20, severity="critical")
    assert shows(fx) == [("k", True)]
    assert r.alerts["k"]["state"] == "open" and r.alerts["k"]["returns_at"] is None


def test_escalate_rings_again_and_undismisses():
    r = R.Register(SETTINGS)
    r.raise_("power:outage", "Power outage", 0, severity="critical", channel="alarm")
    assert shows(r.raise_("power:outage", "Power outage", 5, severity="critical")) == [("power:outage", False)]
    r.dismiss("power:outage", 10)
    fx = r.raise_("power:outage", "Power outage - spreading", 20, severity="critical", escalate=True)
    assert shows(fx) == [("power:outage", True)] and r.alerts["power:outage"]["state"] == "open"
    assert ops(fx, "event")[0]["state"] == "open"


def test_info_never_pushes():
    r = R.Register(SETTINGS)
    assert shows(r.raise_("k", "t", 0, severity="info")) == []
    assert shows(r.tick(10 * 24 * H)) == []
    assert ops(r.resolve("k", 1), "show_resolved") == []


def test_critical_renotifies_every_4h_until_dismissed():
    r = R.Register(SETTINGS)
    r.raise_("k", "t", 0, severity="critical")
    assert shows(r.tick(4 * H - 1)) == []
    assert shows(r.tick(4 * H)) == [("k", True)]
    assert shows(r.tick(8 * H)) == [("k", True)]
    r.dismiss("k", 8 * H + 1)
    assert shows(r.tick(20 * H)) == []


def test_warning_renotifies_once():
    r = R.Register(SETTINGS)
    r.raise_("k", "t", 0)
    assert shows(r.tick(24 * H)) == [("k", True)]
    assert shows(r.tick(48 * H)) == []


def test_dismiss_clears_then_returns_once_after_24h():
    r = R.Register(SETTINGS)
    r.raise_("k", "t", 0, severity="warning")
    fx = r.dismiss("k", 100)
    assert ops(fx, "clear") == [{"op": "clear", "tag": "sbn-a:k"}] and ops(fx, "event")[0]["state"] == "dismissed"
    assert shows(r.raise_("k", "t", 200)) == []        # dismissed: re-raise stays off the phone
    assert r.dismiss("k", 300) == []                   # already dismissed
    assert shows(r.tick(100 + 24 * H - 1)) == []
    assert shows(r.tick(100 + 24 * H)) == [("k", True)]
    assert r.alerts["k"]["state"] == "open"
    assert shows(r.tick(100 + 72 * H)) == []           # warning: back once, no more reminders


def test_dismiss_never_returns_when_setting_is_zero():
    r = R.Register({**SETTINGS, "dismiss": 0})
    r.raise_("k", "t", 0, severity="critical")
    r.dismiss("k", 1)
    assert r.alerts["k"]["returns_at"] is None and shows(r.tick(30 * 24 * H)) == []


def test_resolve_while_dismissed_has_no_phone_card():
    r = R.Register(SETTINGS)
    r.raise_("k", "t", 0)
    r.dismiss("k", 1)
    assert ops(r.resolve("k", 2), "show_resolved") == []
    assert ops(r.tick(2 + 15 * 60), "clear") == []     # nothing on the phone to clear
    assert r.history[0]["key"] == "k"


def test_history_keeps_newest_30():
    r = R.Register(SETTINGS)
    for i in range(35):
        r.raise_(f"k{i}", f"t{i}", i)
        r.resolve(f"k{i}", i)
    r.tick(10 * H)
    assert len(r.history) == 30 and r.history[0]["key"] == "k34" and r.alerts == {}


def test_migrates_0_1_0_state():
    old = {"alerts": {"k": {"key": "k", "title": "t", "message": "", "severity": "warning", "url": None,
                            "source": None, "ttl": None, "state": "acked", "first_seen": 0, "last_seen": 0,
                            "count": 1, "notified_at": 0, "notify_count": 1, "snoozed_until": 50,
                            "resolved_at": None, "resolve_message": None}}, "notices": {}}
    r = R.Register(SETTINGS, old)
    a = r.alerts["k"]
    assert a["state"] == "dismissed" and a["returns_at"] == 50 and "snoozed_until" not in a
    assert shows(r.tick(50)) == [("k", True)] and r.history == []


def test_resolve_shows_resolved_then_clears_and_forgets():
    r = R.Register(SETTINGS)
    r.raise_("k", "t", 0)
    fx = r.resolve("k", 50, "fixed")
    assert ops(fx, "show_resolved") and ops(fx, "event")[0]["state"] == "resolved"
    assert r.open_alerts() == []
    assert ops(r.tick(50 + 15 * 60 - 1), "clear") == []
    assert ops(r.tick(50 + 15 * 60), "clear") == [{"op": "clear", "tag": "sbn-a:k"}]
    assert "k" not in r.alerts


def test_raise_after_resolve_is_a_new_incident():
    r = R.Register(SETTINGS)
    r.raise_("k", "t", 0)
    r.raise_("k", "t", 10)
    r.resolve("k", 20)
    fx = r.raise_("k", "t", 30)
    assert shows(fx) == [("k", True)] and r.alerts["k"]["count"] == 1


def test_ttl_resolves_stale_alert():
    r = R.Register(SETTINGS)
    r.raise_("k", "t", 0, ttl=2 * H)
    assert ops(r.tick(2 * H), "event") == []
    fx = r.tick(2 * H + 1)
    assert ops(fx, "event")[0]["state"] == "resolved"


def test_resolve_and_dismiss_unknown_keys_are_noops():
    r = R.Register(SETTINGS)
    assert r.resolve("nope", 0) == [] and r.dismiss("nope", 0) == []


def test_open_alerts_worst_then_oldest():
    r = R.Register(SETTINGS)
    r.raise_("w1", "w1", 0)
    r.raise_("c1", "c1", 5, severity="critical")
    r.raise_("w0", "w0", -5)
    assert [a["key"] for a in r.open_alerts()] == ["c1", "w0", "w1"]


def test_notice_replace_expire_and_clear():
    r = R.Register(SETTINGS)
    assert ops(r.notify("laundry:dryer", "Dryer running", 0, ttl=0), "show_notice")
    assert r.notices["laundry:dryer"]["expires_at"] is None
    r.notify("laundry:dryer", "Dryer done", 100, ttl=2 * H)
    assert r.notices["laundry:dryer"]["title"] == "Dryer done"
    assert ops(r.tick(100 + 2 * H - 1), "clear") == []
    assert ops(r.tick(100 + 2 * H), "clear") == [{"op": "clear", "tag": "sbn-n:laundry:dryer"}]
    assert r.clear("laundry:dryer") == []


def test_notice_default_ttl():
    r = R.Register(SETTINGS)
    r.notify("k", "t", 0)
    assert r.notices["k"]["expires_at"] == C.DEFAULT_NOTICE_TTL


def test_dump_roundtrip():
    r = R.Register(SETTINGS)
    r.raise_("k", "t", 0, severity="critical")
    r.notify("n", "t", 0)
    r2 = R.Register(SETTINGS, r.dump())
    assert shows(r2.tick(4 * H)) == [("k", True)]


def test_render_alert_buttons_and_channels():
    r = R.Register(SETTINGS)
    r.raise_("k", "PKDB down", 0, severity="critical", url="https://x/", message="m")
    r.raise_("k", "PKDB down", 9, severity="critical", message="m")
    p = V.alert(r.alerts["k"], loud=True, since=since, channel=C.CH_CRITICAL, importance="high")
    d = p["data"]
    assert d["tag"] == "sbn-a:k" and d["group"] == C.GROUP and d["channel"] == C.CH_CRITICAL
    assert d["alert_once"] is False and d["importance"] == "high"
    assert d["actions"] == [{"action": "SBN_DISMISS:k", "title": "Dismiss"},
                            {"action": "URI", "title": "Open", "uri": "https://x/"}]   # url kept on re-raise
    assert p["message"] == "m\nsince t0 · 2 times"


def test_render_resolved_times_out():
    r = R.Register(SETTINGS)
    r.raise_("k", "t", 0)
    r.resolve("k", 1)
    p = V.resolved(r.alerts["k"], linger_seconds=900)
    assert p["title"] == "Resolved: t" and p["data"]["timeout"] == 900 and p["data"]["tag"] == "sbn-a:k"
    assert p["data"]["channel"] == C.CH_RESOLVED and p["data"]["group"] == C.GROUP


def test_render_notice_timeout_counts_down():
    r = R.Register(SETTINGS)
    r.notify("k", "Dryer done", 0, ttl=7200)
    d = V.notice(r.notices["k"], now=3600, loud=False, channel=C.CH_NOTICE, importance="low")["data"]
    assert d["timeout"] == 3600 and d["group"] == C.GROUP and d["alert_once"] is True
    r.notify("k", "Garage open?", 0, ttl=0, loud=True)
    p = V.notice(r.notices["k"], now=10, loud=True, channel=C.CH_NOTICE_LOUD, importance="default")
    assert "timeout" not in p["data"] and p["data"]["alert_once"] is False
    assert p["message"] == "Garage open?" and "title" not in p          # no body: one line, untitled


def test_render_summary_counts_lines_and_buttons():
    assert V.summary([], [], url="/sb-notify") is None
    r = R.Register(SETTINGS)
    r.raise_("c", "Power outage", 0, severity="critical")
    r.raise_("w1", "wan-pin down", 1)
    r.raise_("w2", "FP300 unavailable", 2)
    for i in range(4):
        r.notify(f"n{i}", f"notice {i}", 10 + i)
    notices = sorted(r.notices.values(), key=lambda n: -n["posted_at"])
    s = V.summary(r.open_alerts(), notices, url="/sb-notify")
    assert s["title"] == "1 critical · 2 warnings · 4 notices"
    assert s["message"].splitlines() == ["Power outage", "wan-pin down", "FP300 unavailable", "notice 3", "notice 2",
                                         "+2 more"]
    d = s["data"]
    assert d["tag"] == "sbn-sum" and d["group"] == C.GROUP and d["channel"] == C.CH_SUMMARY and d["alert_once"]
    assert [a["title"] for a in d["actions"]] == ["Open", "Dismiss warnings"] and d["clickAction"] == "/sb-notify"
    s = V.summary([], notices[:1], url="/x")
    assert s["title"] == "1 notice" and [a["title"] for a in s["data"]["actions"]] == ["Open"]


S0 = P.merged(None)


def test_policy_defaults_by_type():
    crit = {"key": "kuma:storm", "source": "kuma", "severity": "critical"}
    warn = {"key": "kuma-x", "source": "kuma", "severity": "warning"}
    info = {"key": "apt:reboot", "severity": "info"}
    note = {"key": "metra:inbound", "loud": True}
    quiet = {"key": "cents:rem:4", "loud": False}
    assert P.decide(S0, crit, "alert") == ("card", "ring")
    assert P.decide(S0, warn, "alert") == ("summary", "silent")
    assert P.decide(S0, info, "alert") == ("page", "silent")
    assert P.decide(S0, quiet, "notice") == ("summary", "silent")
    assert P.decide(S0, note, "notice") == ("summary", "ring")      # the automation asked; no rule says no


def test_policy_source_overrides():
    s = P.merged({"sources": {"power": {"show": "card", "sound": "alarm"}, "laundry": {"show": "card"},
                              "metra": {"sound": "silent"}}})
    out = {"key": "power:outage", "source": "nut", "severity": "critical"}
    assert P.source_of(out) == "nut"                                  # source field wins over the key
    out = {"key": "power:outage", "severity": "critical", "channel": "alarm"}
    assert P.decide(s, out, "alert") == ("card", "alarm")
    assert P.channel(s, out, "alert", "alarm") == ("alarm", "high")
    assert P.decide(s, {"key": "laundry:dryer", "loud": False}, "notice") == ("card", "silent")  # running
    assert P.decide(s, {"key": "laundry:dryer", "loud": True}, "notice") == ("card", "ring")     # done
    assert P.channel(s, {}, "notice", "ring") == (C.CH_NOTICE_LOUD, "default")
    assert P.decide(s, {"key": "metra:inbound", "loud": True}, "notice") == ("summary", "silent")


def test_policy_caller_channel_without_override():
    a = {"key": "x:y", "severity": "critical", "channel": "alarm"}
    assert P.decide(S0, a, "alert") == ("card", "custom")
    assert P.channel(S0, a, "alert", "custom") == ("alarm", "high")
    assert P.channel(S0, a, "alert", "silent") == (C.CH_WARNING, "low")


def test_policy_merged_keeps_defaults_and_drops_blanks():
    s = P.merged({"types": {"warning": {"show": "card"}}, "sources": {"kuma": {"show": "", "sound": "ring"}},
                  "resolved_minutes": 30})
    assert s["types"]["warning"] == {"show": "card", "sound": "silent"}
    assert s["types"]["critical"] == {"show": "card", "sound": "ring"}
    assert s["sources"] == {"kuma": {"sound": "ring"}} and s["resolved_minutes"] == 30
    assert s["dismiss_return_hours"] == 24.0 and P.merged(None)["sources"] == {}


# ── notify.sb_notify bridge ───────────────────────────────────────────────────

def test_bridge_sb_watch_message_becomes_notice_keyed_by_rule():
    calls = B.translate("17 active: Desk, Hall", "Lights on too long",
                        {"tag": "sb_watch_01ABC", "notification_id": "sb_watch_01ABC",
                         "clickAction": "entityId:light.desk", "url": "entityId:light.desk"}, [])
    assert calls == [("notify", {"key": "lights_on_too_long:sb_watch_01ABC", "title": "Lights on too long",
                                 "message": "17 active: Desk, Hall", "ttl": 0, "loud": False,
                                 "url": "entityId:light.desk"})]
    n = R.Register(SETTINGS)
    n.notify(**{k: v for k, v in calls[0][1].items()}, now=0)
    assert n.notices["lights_on_too_long:sb_watch_01ABC"]["expires_at"] is None      # until cleared
    assert P.source_of(n.notices["lights_on_too_long:sb_watch_01ABC"]) == "lights_on_too_long"


def test_bridge_clear_by_tag_and_rename():
    keys = ["lights_on_too_long:sb_watch_01ABC", "laundry:dryer", "garage:sb_watch_01XYZ"]
    assert B.translate("clear_notification", None, {"tag": "sb_watch_01ABC"}, keys) == [
        ("clear", {"key": "lights_on_too_long:sb_watch_01ABC"})]
    assert B.translate("clear_notification", None, {}, keys) == []
    renamed = B.translate("2 active: x", "Garage door open", {"tag": "sb_watch_01XYZ"}, keys)
    assert renamed[0] == ("clear", {"key": "garage:sb_watch_01XYZ"})
    assert renamed[1][1]["key"] == "garage_door_open:sb_watch_01XYZ"


def test_bridge_failure_alert_is_loud_and_source_override():
    (svc, f), = B.translate("Desk: could not turn off", "Action failed: Desk",
                            {"tag": "sb_watch_01ABC_failed", "priority": "high", "ttl": 0}, [])
    assert svc == "notify" and f["loud"] and f["key"] == "action_failed_desk:sb_watch_01ABC_failed"
    (_, f), = B.translate("hello", None, {"source": "Watch"}, [])
    assert f["key"] == "watch:message" and f["title"] == "hello" and f["message"] == ""


if __name__ == "__main__":
    tests = [(n, f) for n, f in sorted(globals().items()) if n.startswith("test_")]
    for name, fn in tests:
        fn()
        print("ok ", name)
    print(f"{len(tests)} passed")
