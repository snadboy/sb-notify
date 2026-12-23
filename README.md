# SB Notify

One door for phone notifications in Home Assistant. Everything lands in **one Android
group**, headed by a silent **summary card** ("1 critical · 2 warnings · 3 notices", up to
five titles, **Open** and **Dismiss warnings** buttons). Per type and per source, the
**Settings** tab decides whether an item gets its own card, a line on the summary card, or
only shows on the sidebar page, and whether it rings. Three kinds of item:

- **Alerts**: something is broken. A register of open problems, keyed by a stable `key`.
  A new problem notifies; raising it again only refreshes its card; critical re-notifies
  until dismissed; a resolved card clears itself. The card has one button, **Dismiss**: it
  takes the card off the phone and stops reminders; the alert stays open (on the sidebar
  page) until resolved, and comes back once after 24 h if still open, or at once if it
  gets worse.
- **Notifications**: household status (laundry, commute, garage). One card per key,
  replaced in place and cleared when its TTL runs out.
- **Questions**: a notification with up to three buttons of your own ("Garage is still
  open: Close it"). SB Notify runs the pressed button's actions, says whether they worked
  and closes the question.

## Services

| Service | Fields | Effect |
| --- | --- | --- |
| `sb_notify.raise` | `key`, `title`, `message`, `severity` (critical / warning / info), `url`, `source`, `ttl`, `channel`, `escalate` | Open a problem, or refresh it. Notifies again only if severity goes up, or with `escalate: true` (an outage spreading: rings again, un-dismisses). `info` never pushes. With `ttl`, it resolves itself if not raised again in time. `channel` uses a phone channel of your own instead of the severity's (power outages: `alarm`). |
| `sb_notify.resolve` | `key`, `message` | Card becomes "Resolved: …" and clears itself after 15 min. |
| `sb_notify.dismiss` | `key` | Card leaves the phone, reminders stop; back once after 24 h if still open (option; 0 = never), at once if severity goes up. |
| `sb_notify.notify` | `key`, `title`, `message`, `url`, `ttl` (default 4 h, 0 = until cleared), `loud` | Show or replace a notice. `loud` rings when the notice has its own card, unless its source's Sound says otherwise. |
| `sb_notify.clear` | `key` | Remove a notice, or close a question unanswered. |
| `sb_notify.ask` | `key`, `title`, `message`, `buttons`, `url`, `ttl` (default 4 h, 0 = until answered), `loud` | Ask something, with buttons. See [Questions](#questions). |
| `sb_notify.answer` | `key`, `button` (title or id) | Press a question's button from HA (the sidebar page does this). |

Defaults (all changeable in Settings):

| Type | Shows as | Sound | Re-notify (own card) |
| --- | --- | --- | --- |
| critical | own card | ring (`Alerts: critical`, high) | every 4 h until dismissed |
| warning | summary line | silent | once, after 24 h |
| info | page only | silent | never |
| notice | summary line | silent | n/a |
| question | own card | ring | n/a |

## Questions

```yaml
- action: sb_notify.ask
  data:
    key: garage:open
    title: Garage is still open
    message: It has been open for 20 minutes.
    buttons:
      - title: Close it
        actions:
          - action: cover.close_cover
            target: {entity_id: cover.garage_door}
        expect: {condition: state, entity_id: cover.garage_door, state: closed}
      - title: In 30 minutes
        remind_after: {minutes: 30}
      - title: Leave it open
```

Everything can also be filled in on the automation editor's form. A button does one of three things:

- **`actions`**: any HA action sequence. With **`expect`** (one or more conditions), SB Notify
  waits up to `expect_within` (default 30 s, at most 15 min) for them to come true and then says "Close it:
  done." Without it, it can only say "sent, with no errors". If the actions fail, stop early or
  `expect` stays false, the question comes back with the reason and its buttons, so you can try again.
- **`remind_after`** (1 minute to 7 days): the question leaves the phone and is asked again later, also across a restart.
- **neither**: just closes the question.

Good to know:

- Call `sb_notify.clear` when the question no longer matters (the garage closed by itself).
  That also cancels a pending reminder.
- Asking again with the same key replaces the question. A button on an old card never answers
  a newer question; it says the question is closed.
- Templates inside `buttons` are worked out when the question is **asked**. For values from the
  moment of the press, call a script, or wrap the template in `{% raw %}…{% endraw %}`.
- Mistakes in a button's actions or conditions fail the `ask` call, not the later press.
- A question always gets its own card, since the summary card has no room for its buttons,
  unless its type or source is set to **Page only**. The page shows the buttons too.
- If HA restarts while a button's actions run, the question comes back saying so.

Every answer also fires the event `sb_notify_answer` (`key`, `button`, `title`, `result`:
done / sent / failed / later / closed, `detail`) with the context of whoever pressed it.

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
- `sensor.sb_notify_notifications`: number of live notices and questions; attribute `notifications` (a question also has `buttons`, `state`, `note`, `asks_at`).
- Event `sb_notify_alert` on every alert transition: `key`, `state` (open / dismissed / resolved), `severity`.
- Event `sb_notify_answer` when a question is answered (see [Questions](#questions)).

## Phone

Cards use tags `sbn-sum` (summary), `sbn-a:<key>` (alerts) and `sbn-n:<key>` (notices), all
in group `sb-notify`. Channels: `Alerts: critical`, `Alerts`, `Alerts: resolved`,
`Notifications: with sound`, `Notifications`, `Summary`, plus the alarm channel. Android sets a
channel's sound and importance the first time it sees the channel; change them afterwards in
the phone's notification settings for the Home Assistant app.

Upgrading from 0.3.x clears the old status card (`sbn-head`) and cards that now belong on the
summary, and re-posts the rest silently in the new group.
