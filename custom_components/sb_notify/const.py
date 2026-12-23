"""Constants for SB Notify."""

DOMAIN = "sb_notify"

# Severities, quietest first; the index is the rank used to tell "went up".
SEVERITIES = ["info", "warning", "critical"]

# Alert states.
ST_OPEN = "open"
ST_DISMISSED = "dismissed"    # off the phone, still open; may return (dismiss_return_hours)
ST_RESOLVED = "resolved"      # lingers on the phone for `resolved_minutes`, then is removed

# Options (config entry): only the phone. Everything the user tunes lives in the settings
# store and is edited on the sidebar page's Settings tab (0.4.0). The timing keys below are
# read once from old options, to carry a 0.3.0 install's values over.
CONF_NOTIFY = "notify_service"
CONF_CRITICAL_HOURS = "critical_renotify_hours"
CONF_WARNING_HOURS = "warning_renotify_hours"
CONF_RESOLVED_MINUTES = "resolved_minutes"
CONF_DISMISS_HOURS = "dismiss_return_hours"
DEFAULTS = {CONF_NOTIFY: "notify.mobile_app_pixel_snadboy"}

DEFAULT_NOTICE_TTL = 4 * 3600     # a notice with no ttl clears itself after this long
HISTORY_SIZE = 30                 # resolved alerts kept for the sidebar page
# Questions: notices with buttons of their own (0.5.0).
Q_ASKED = "asked"
Q_WAITING = "waiting"             # "remind me": off the phone until asks_at
Q_RUNNING = "running"             # a button was pressed, its actions are under way
MAX_BUTTONS = 3                   # Android shows at most three
DEFAULT_EXPECT_SECONDS = 30       # how long a button's `expect` may take to come true
FAILED_MIN_SECONDS = 1800         # a question whose button failed stays at least this long
REPLY_SECONDS = 60                # "Close it: done." stays this long
WORKING_AFTER_SECONDS = 2         # actions slower than this get a "working" card
SUMMARY_LINES = 5                 # items listed on the summary card before "+N more"

# Android grouping. ONE group for everything SB Notify posts (2026-12-16: the user wants
# one place in the shade): the summary card plus the few items that get a card of their own.
GROUP = "sb-notify"

# Android notification channels. A channel's importance is fixed when the phone first
# sees it, so loud and quiet traffic use different channels, not a flag.
CH_CRITICAL = "Alerts: critical"          # alerts that ring
CH_WARNING = "Alerts"                     # alerts with their own card but silent
CH_RESOLVED = "Alerts: resolved"
CH_NOTICE = "Notifications"               # silent notices with their own card
CH_NOTICE_LOUD = "Notifications: with sound"
CH_SUMMARY = "Summary"                    # the summary card, always silent

TAG_SUMMARY = "sbn-sum"
TAG_HEAD = "sbn-head"             # 0.3.0's status card; cleared on upgrade
TAG_ALERT = "sbn-a:"              # + key
TAG_NOTICE = "sbn-n:"             # + key
TAG_LATE = "sbn-late"             # a button pressed on a question that is already closed

# Phone action ids: "<prefix><key>". The key may itself contain ':' or '|'.
ACTION_DISMISS = "SBN_DISMISS:"
ACTION_DISMISS_WARNINGS = "SBN_DISMISS_WARNINGS"
ACTION_ANSWER = "SBN_ANSWER:"      # + "<token>:<button id>"; the token is new for every question asked
LEGACY_ACTIONS = ("SBN_ACK:", "SBN_SNOOZE:")   # 0.1.0 cards still on a phone: treated as Dismiss

STORE_KEY = f"{DOMAIN}.register"
SETTINGS_KEY = f"{DOMAIN}.settings"
STORE_VERSION = 1
TICK_SECONDS = 30

SIGNAL_UPDATE = f"{DOMAIN}_update"
PANEL_URL = "sb-notify"
STATIC_URL = "/sb_notify_static"
EVENT_ALERT = f"{DOMAIN}_alert"   # fired on every alert transition: key, state, severity
EVENT_ANSWER = f"{DOMAIN}_answer" # fired when a question is answered: key, button, title, result, detail
