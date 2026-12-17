# SB Notify

One door for phone notifications in Home Assistant. Everything lands in **one Android
group**, headed by a silent **summary card** ("1 critical · 2 warnings · 3 notices", up to
five titles, **Open** and **Dismiss warnings** buttons). Per type and per source, the
**Settings** tab decides whether an item gets its own card, a line on the summary card, or
only shows on the sidebar page, and whether it rings. Two kinds of item:

- **Alerts**: something is broken. A register of open problems, keyed by a stable `key`.
  A new problem notifies; raising it again only refreshes its card; critical re-notifies
  until dismissed; a resolved card clears itself. The card has one button, **Dismiss**: it
  takes the card off the phone and stops reminders; the alert stays open (on the sidebar
  page) until resolved, and comes back once after 24 h if still open, or at once if it
  gets worse.
- **Notifications**: household status (laundry, commute, garage). One card per key,
  replaced in place and cleared when its TTL runs out.

## Services

| Service | Fields | Effect |
| --- | --- | --- |
| `sb_notify.raise` | `key`, `title`, `message`, `severity` (critical / warning / info), `url`, `source`, `ttl`, `channel`, `escalate` | Open a problem, or refresh it. Notifies again only if severity goes up, or with `escalate: true` (an outage spreading: rings again, un-dismisses). `info` never pushes. With `ttl`, it resolves itself if not raised again in time. `channel` uses a phone channel of your own instead of the severity's (power outages: `alarm`). |
| `sb_notify.resolve` | `key`, `message` | Card becomes "Resolved: …" and clears itself after 15 min. |
| `sb_notify.dismiss` | `key` | Card leaves the phone, reminders stop; back once after 24 h if still open (option; 0 = never), at once if severity goes up. |
| `sb_notify.notify` | `key`, `title`, `message`, `url`, `ttl` (default 4 h, 0 = until cleared), `loud` | Show or replace a notice. `loud` rings when the notice has its own card, unless its source's Sound says otherwise. |
| `sb_notify.clear` | `key` | Remove a notice. |

Defaults (all changeable in Settings):

| Type | Shows as | Sound | Re-notify (own card) |
| --- | --- | --- | --- |
| critical | own card | ring (`Alerts: critical`, high) | every 4 h until dismissed |
| warning | summary line | silent | once, after 24 h |
| info | page only | silent | never |
| notice | summary line | silent | n/a |

## Settings

The sidebar page's **Settings** tab (admins): by type, by source (the part of a key before
the colon, or an alert's `source`), the timings, the alarm channel's name and where the
summary card opens. Source Sound **Automation decides** keeps what the automation asked for
(`loud`, `channel`). Saving re-sorts what is already on the phone without ringing. The
phone's notify service is the only thing in the integration's options. Websocket commands:
`sb_notify/settings`, `sb_notify/settings/save`.

### `notify.sb_notify`

For senders that can only call a `notify.*` service (SB Watch rules): point them at
`notify.sb_notify` instead of `notify.mobile_app_<phone>`. Each message becomes a notice
(until cleared) keyed `<source>:<tag>`, where the source is `data.source` or else the title
as a slug ("Garage Door Open timeout" → `garage_door_open_timeout`), so each sender can be
set on its own in Settings. `message: clear_notification` with `data.tag` clears it.
`data.clickAction`/`url` become the card's link; `data.priority: high` or `data.loud` asks
for sound (what Settings' "Automation decides" honours).

From outside HA (REST, long-lived token):

```bash
curl -X POST https://<ha>/api/services/sb_notify/raise \
  -H "Authorization: Bearer $HA_TOKEN" -H "Content-Type: application/json" \
  -d '{"key":"pkdb:task:tier2_backfill","title":"PKDB: tier2_backfill failing","severity":"critical","source":"pkdb"}'
```

## Sidebar page

**SB Notify** in the sidebar: open alerts (worst first; dismissed ones dimmed with when they
come back), live notifications with when they clear, and recently resolved alerts. ⋮ on a
row: Dismiss, Mark resolved, Open link / Clear. ⋮ on Alerts: send a test alert or notification.
It needs the **SB UI Kit** integration (a manifest dependency).

## Entities and events

- `sensor.sb_notify_alerts`: number of open alerts; attributes `critical`, `alerts` (worst first) and `recent` (resolved, newest first). The lists are not recorded.
- `sensor.sb_notify_notifications`: number of live notices; attribute `notifications`.
- Event `sb_notify_alert` on every alert transition: `key`, `state` (open / dismissed / resolved), `severity`.

## Phone

Cards use tags `sbn-sum` (summary), `sbn-a:<key>` (alerts) and `sbn-n:<key>` (notices), all
in group `sb-notify`. Channels: `Alerts: critical`, `Alerts`, `Alerts: resolved`,
`Notifications: with sound`, `Notifications`, `Summary`, plus the alarm channel. Android sets a
channel's sound and importance the first time it sees the channel; change them afterwards in
the phone's notification settings for the Home Assistant app.

Upgrading from 0.3.x clears the old status card (`sbn-head`) and cards that now belong on the
summary, and re-posts the rest silently in the new group.
