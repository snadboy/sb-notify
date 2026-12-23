/* SB Notify — the sidebar page (/sb-notify).
 *
 * Now: three lists, open alerts (worst first; dismissed ones dimmed, with when they come
 * back), live notifications (with when they clear; questions with their buttons) and recently resolved alerts. It reads
 * the attributes of sensor.sb_notify_alerts and sensor.sb_notify_notifications and acts
 * through the sb_notify services.
 *
 * Settings: what shows on the phone (its own card, a line on the summary card, or this page
 * only) and how it sounds, by type and by source, plus the timings. Read and saved with the
 * sb_notify/settings websocket commands (saving needs an admin).
 *
 * Row style: window.SBKit from the SB UI Kit integration (a manifest dependency).
 */
const VERSION = "0.5.0";

const kit = () => (window.SBKit && window.SBKit.api >= 1 ? window.SBKit : null);
let kitPromise = null;
const whenKit = () => kitPromise || (kitPromise = new Promise((resolve) => {
  if (kit()) { resolve(kit()); return; }
  const on = () => { if (kit()) { window.removeEventListener("sb-ui-kit-ready", on); resolve(kit()); } };
  window.addEventListener("sb-ui-kit-ready", on);
  // Same retry as the other SB pages: a page opened while HA restarts can miss the kit.
  setTimeout(() => { if (!kit()) import(`/sb_ui_kit_static/sb-ui-kit.js?v=retry-${Date.now()}`).then(on, () => {}); }, 3000);
  setTimeout(() => resolve(kit()), 15000);
}));

const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const SEV = {
  critical: { ico: "bad", icon: "mdi:alert-octagon" },
  warning: { ico: "warn", icon: "mdi:alert" },
  info: { ico: "idle", icon: "mdi:information-outline" },
};

// "21:52" today, "Nov 2 21:52" otherwise.
const when = (iso) => {
  if (!iso) return "";
  const d = new Date(iso), now = new Date();
  const hm = d.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
  return d.toDateString() === now.toDateString() ? hm : `${d.toLocaleDateString([], { month: "short", day: "numeric" })} ${hm}`;
};
// 17 d · 5 h · 12 min
const span = (from, to) => {
  const m = Math.max(0, Math.round((new Date(to) - new Date(from)) / 60000));
  return m >= 2880 ? `${Math.round(m / 1440)} d` : m >= 120 ? `${Math.round(m / 60)} h` : `${m} min`;
};
const dot = `<span class="sbk-dot"></span>`;
const line = (...parts) => parts.filter(Boolean).join(dot);

const STYLE = `
:host { display: block; min-height: 100vh; background: var(--primary-background-color); color: var(--primary-text-color); }
.bar { display: flex; align-items: center; gap: 4px; height: var(--header-height, 56px); padding: 0 12px; box-sizing: border-box; position: sticky; top: 0; z-index: 2;
       background: var(--app-header-background-color, var(--primary-color)); color: var(--app-header-text-color, #fff); border-bottom: 1px solid var(--divider-color); }
.title { font-size: 20px; flex: 1; margin-left: 4px; }
.bar a { color: inherit; font-size: 14px; opacity: .85; text-decoration: none; padding: 6px 10px; border-radius: 14px; }
.bar a:hover { background: rgba(127,127,127,.2); opacity: 1; }
.page { padding: 16px; } .col, .body { max-width: 860px; margin: 0 auto; display: flex; flex-direction: column; gap: 16px; }
.body { width: 100%; }
ha-card { position: relative; }
a.sbk-open { text-decoration: none; }
.sbk-row .sbk-open.nolink { cursor: default; }
.sev { text-transform: capitalize; }
.sev.critical { background: color-mix(in srgb, var(--error-color, #db4437) 18%, transparent); color: var(--error-color, #db4437); }
.sev.warning { background: color-mix(in srgb, var(--warning-color, #ffa600) 20%, transparent); color: var(--warning-color, #ffa600); }
.sev.info { background: color-mix(in srgb, var(--primary-text-color) 8%, transparent); color: var(--secondary-text-color); }
.more { display: block; width: 100%; padding: 12px 16px; border: none; border-top: 1px solid var(--divider-color); background: none;
        color: var(--primary-color); font: inherit; font-size: 14px; text-align: left; cursor: pointer; }
.err { color: var(--error-color); font-size: 13px; padding: 8px 16px; border-top: 1px solid var(--divider-color); }
.ver { color: var(--secondary-text-color); font-size: 12px; margin: 0 4px; }
.tabs { display: flex; gap: 4px; }
.tabs button { min-height: 36px; padding: 0 14px; border: 0; border-radius: 18px; background: none; color: inherit; font: inherit; font-size: 14px; opacity: .8; cursor: pointer; }
.tabs button[aria-pressed=true] { background: rgba(255,255,255,.18); opacity: 1; font-weight: 500; }
.tabs button:focus-visible { outline: 2px solid currentColor; outline-offset: 1px; }
.intro { color: var(--secondary-text-color); font-size: 14px; line-height: 1.5; padding: 0 16px 12px; margin: 0; }
.grid { display: grid; grid-template-columns: minmax(90px, 1fr) minmax(0, 1.2fr) minmax(0, 1.3fr); gap: 8px 12px; align-items: center; padding: 10px 16px; border-top: 1px solid var(--divider-color); }
.grid.h { font-size: 12px; color: var(--secondary-text-color); padding-block: 8px; }
.grid .nm { font-size: 15px; overflow-wrap: anywhere; }
.grid .nm small { display: block; font-size: 12px; color: var(--secondary-text-color); }
select, input.num, input.txt { font: inherit; font-size: 16px; min-height: 40px; padding: 6px 8px; border-radius: 8px; border: 1px solid var(--divider-color); background: var(--card-background-color, #fff); color: var(--primary-text-color); color-scheme: light dark; width: 100%; box-sizing: border-box; }
select option { background: var(--card-background-color, #fff); color: var(--primary-text-color); }
select:focus-visible, input:focus-visible { outline: 2px solid var(--primary-color); outline-offset: 1px; }
.form { display: grid; grid-template-columns: minmax(0, 1fr) minmax(0, 180px); gap: 10px 12px; align-items: center; padding: 10px 16px 16px; border-top: 1px solid var(--divider-color); }
.form label { font-size: 15px; } .form label small { display: block; font-size: 12px; color: var(--secondary-text-color); }
.add { display: flex; gap: 8px; padding: 10px 16px 16px; border-top: 1px solid var(--divider-color); }
.add input { flex: 1; }
.chans { margin: 0; padding: 4px 16px 16px 34px; font-size: 14px; line-height: 1.6; }
.ask { display: flex; flex-wrap: wrap; gap: 8px; padding: 0 16px 12px 60px; }
.chans b { font-weight: 500; }
.save { display: flex; gap: 10px; align-items: center; flex-wrap: wrap; }
.save .ok { color: var(--success-color, #43a047); font-size: 14px; } .save .bad { color: var(--error-color); font-size: 14px; }
.btn.primary { background: var(--primary-color); color: var(--text-primary-color, #fff); border-color: transparent; }
@media (max-width: 560px) { .grid { grid-template-columns: minmax(0, 1fr) minmax(0, 1fr); } .grid .nm { grid-column: 1 / -1; } .grid.h span:first-child { display: none; } .form { grid-template-columns: minmax(0, 1fr); } }
`;
const SHOW_OPTS = [["card", "Own card"], ["summary", "Summary line"], ["page", "Page only"]];
const SOUND_OPTS = [["ring", "Ring"], ["silent", "Silent"], ["alarm", "Alarm channel"]];
const TYPES = [["critical", "Critical", "alerts"], ["warning", "Warning", "alerts"], ["info", "Info", "alerts"], ["notice", "Notice", "household notices"], ["question", "Question", "notices with buttons"]];
const opts = (list, val, first) => (first ? `<option value="">${first}</option>` : "") + list.map(([v, l]) => `<option value="${v}" ${v === val ? "selected" : ""}>${l}</option>`).join("");

class SbNotifyPanel extends HTMLElement {
  constructor() {
    super();
    this._menu = null;        // "a:<key>" | "n:<key>" | "head" — the open ⋮ menu
    this._allRecent = false;
    this._error = "";
    this._tab = "now";        // "now" | "settings"
    this._cfg = null;         // settings as last loaded or saved
  }
  set hass(h) {
    const prev = this._hass;
    this._hass = h;
    if (!this.shadowRoot) this._build();
    if (this._menuEl) this._menuEl.hass = h;
    const a = this._st("alerts"), n = this._st("notifications");
    if (!prev || a !== this._a || n !== this._n) { this._a = a; this._n = n; this._render(); }
  }
  set narrow(v) { this._narrow = v; if (this._menuEl) this._menuEl.narrow = v; }
  set route(_v) {}
  set panel(_v) {}

  connectedCallback() { this._tick = setInterval(() => this._render(), 60000); }   // keep "in 12 min" honest
  disconnectedCallback() { clearInterval(this._tick); this._unMenu?.(); }

  _st(kind) {
    const s = this._hass?.states || {};
    return s[`sensor.sb_notify_${kind}`] || Object.values(s).find((x) => x.entity_id.startsWith(`sensor.sb_notify_${kind}`));
  }

  _build() {
    const root = this.attachShadow({ mode: "open" });
    root.innerHTML = `<style>${STYLE}</style>
      <div class="bar"><ha-menu-button></ha-menu-button><div class="title">SB Notify</div>
        <div class="tabs" role="group" aria-label="View"><button type="button" data-tab="now" aria-pressed="true">Now</button><button type="button" data-tab="settings" aria-pressed="false">Settings</button></div></div>
      <div class="page"><div class="col"><div class="body"><div class="sbk-wait">Loading…</div></div>
        <div class="ver">SB Notify ${VERSION}</div></div></div>`;
    this._menuEl = root.querySelector("ha-menu-button");
    this._menuEl.narrow = this._narrow;
    root.querySelectorAll("[data-tab]").forEach((b) => b.addEventListener("click", () => this._setTab(b.dataset.tab)));
    whenKit().then((k) => {
      if (k?.sheet) root.adoptedStyleSheets = [...root.adoptedStyleSheets, k.sheet];
      this._render();
    });
  }

  _setTab(tab) {
    this._tab = tab;
    this.shadowRoot.querySelectorAll("[data-tab]").forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.tab === tab)));
    this._built = false;
    this._render();
  }

  _render() {
    const root = this.shadowRoot, k = kit();
    if (!root || !this._hass) return;
    const body = root.querySelector(".body");
    if (!k) { body.innerHTML = `<div class="sbk-wait">Waiting for SB UI Kit…</div>`; return; }
    if (this._tab === "settings") {         // drawn once per visit: live updates must not wipe a half-edited form
      if (!this._built) { this._built = true; this._loadSettings(body); }
      return;
    }
    const a = this._a, n = this._n;
    if (!a) { body.innerHTML = `<ha-card><div class="sbk-empty">The SB Notify sensors are not there. Is the integration set up?</div></ha-card>`; return; }
    const alerts = a.attributes.alerts || [], recent = a.attributes.recent || [], notes = n?.attributes.notifications || [];
    const openN = alerts.filter((x) => x.state === "open").length, crit = alerts.filter((x) => x.severity === "critical").length;
    const counts = alerts.length ? [`${alerts.length} open`, crit ? `${crit} critical` : "", alerts.length - openN ? `${alerts.length - openN} dismissed` : ""].filter(Boolean).join(" · ") : "";
    const menu = (id, items) => this._menu === id ? k.menu("Actions", items) : "";
    const kb = (id, label) => `<button class="sbk-kb ${this._menu === id ? "on" : ""}" data-menu="${esc(id)}" aria-label="${esc(label)}" aria-expanded="${this._menu === id}">${k.kbIcon}</button>`;
    const open = (url, inner) => url ? `<a class="sbk-open" href="${esc(url)}" target="_blank" rel="noopener">${inner}</a>` : `<div class="sbk-open nolink">${inner}</div>`;

    const alertRow = (x) => {
      const s = SEV[x.severity] || SEV.warning, dismissed = x.state === "dismissed", id = `a:${x.key}`;
      const third = dismissed
        ? `<div class="sbk-m">Dismissed${x.severity === "info" ? "" : ` · ${x.returns_at ? `back ${when(x.returns_at)} if still open` : "back only if it gets worse"}`}</div>`
        : x.message ? `<div class="sbk-m ${x.severity === "critical" ? "bad" : x.severity === "warning" ? "warn" : ""}">${esc(x.message)}</div>` : "";
      const msg = dismissed && x.message ? `<div class="sbk-m">${esc(x.message)}</div>` : "";
      return `<div class="sbk-row ${dismissed ? "off" : ""}">${open(x.url, `
          <div class="sbk-ico ${s.ico}"><ha-icon icon="${s.icon}"></ha-icon></div>
          <div class="sbk-txt"><div class="sbk-t">${esc(x.title)}</div>
            <div class="sbk-s"><span class="sbk-chip sev ${esc(x.severity)}">${esc(x.severity)}</span>${dot}${line(esc(x.source || ""), `since ${when(x.first_seen)}`, x.count > 1 ? `${x.count.toLocaleString()} times` : "")}</div>
            ${third}${msg}</div>`)}
        ${kb(id, `Actions for ${x.title}`)}
        ${menu(id, [
          ...(dismissed ? [] : [{ act: `dismiss|${x.key}`, icon: "mdi:bell-off-outline", label: "Dismiss" }]),
          { act: `resolve|${x.key}`, icon: "mdi:check-circle-outline", label: "Mark resolved" },
          ...(x.url ? [{ act: `url|${x.url}`, icon: "mdi:open-in-new", label: "Open link" }] : []),
        ])}</div>`;
    };
    const noteRow = (x) => {
      const id = `n:${x.key}`;
      return `<div class="sbk-row dense">${open(x.url, `
          <div class="sbk-ico idle sm"><ha-icon icon="mdi:bell-outline"></ha-icon></div>
          <div class="sbk-txt"><div class="sbk-t">${esc(x.title)}</div>
            <div class="sbk-s">${line(x.message ? esc(x.message) : "", `posted ${when(x.posted_at)}`,
              x.state === "running" ? `${esc(x.pressed)}: working on it…` : x.asks_at ? `asks again ${when(x.asks_at)}` : x.expires_at ? `clears ${when(x.expires_at)}` : x.buttons ? "until answered" : "until cleared")}</div>
            ${x.note ? `<div class="sbk-m warn">${esc(x.note)}</div>` : ""}</div>`)}
        ${kb(id, `Actions for ${x.title}`)}
        ${menu(id, [{ act: `clear|${x.key}`, icon: "mdi:close-circle-outline", label: "Clear" },
                    ...(x.url ? [{ act: `url|${x.url}`, icon: "mdi:open-in-new", label: "Open link" }] : [])])}</div>
        ${x.buttons && x.state !== "running" ? `<div class="ask">${x.buttons.map((b) => `<button class="sbk-btn" type="button" data-key="${esc(x.key)}" data-answer="${esc(b.id)}">${esc(b.title)}</button>`).join("")}</div>` : ""}`;
    };
    const recentRow = (x) => `<div class="sbk-row dense"><div class="sbk-open nolink">
        <div class="sbk-ico run sm"><ha-icon icon="mdi:check"></ha-icon></div>
        <div class="sbk-txt"><div class="sbk-t">${esc(x.title)}</div>
          <div class="sbk-s"><span class="sbk-chip sev ${esc(x.severity)}">${esc(x.severity)}</span>${dot}${line(esc(x.source || ""), `resolved ${when(x.resolved_at)}`, `open ${span(x.first_seen, x.resolved_at)}`, x.resolve_message ? esc(x.resolve_message) : "")}</div></div></div></div>`;
    const shown = this._allRecent ? recent : recent.slice(0, 5);

    body.innerHTML = `
      <ha-card>
        <div class="sbk-hwrap"><div class="sbk-head"><h2>Alerts</h2><span class="sbk-count">${counts}</span>${kb("head", "More")}</div>
          ${menu("head", [{ act: "test|alert", icon: "mdi:alert-outline", label: "Send a test alert" },
                          { act: "test|notice", icon: "mdi:bell-outline", label: "Send a test notification" }])}</div>
        ${alerts.length ? alerts.map(alertRow).join("") : `<div class="sbk-empty">Nothing is open.</div>`}
        ${this._error ? `<div class="err">${esc(this._error)}</div>` : ""}
      </ha-card>
      <ha-card>
        <div class="sbk-head"><h2>Notifications</h2><span class="sbk-count">${notes.length || ""}</span></div>
        ${notes.length ? notes.map(noteRow).join("") : `<div class="sbk-empty">None on the phone.</div>`}
      </ha-card>
      ${recent.length ? `<ha-card>
        <div class="sbk-head"><h2>Recently resolved</h2><span class="sbk-count">${recent.length}</span></div>
        ${shown.map(recentRow).join("")}
        ${recent.length > 5 ? `<button class="more">${this._allRecent ? "Show fewer" : `Show all ${recent.length}`}</button>` : ""}
      </ha-card>` : ""}`;

    body.querySelectorAll("[data-menu]").forEach((b) => b.addEventListener("click", (e) => {
      e.preventDefault(); e.stopPropagation();
      this._setMenu(this._menu === b.dataset.menu ? null : b.dataset.menu);
    }));
    body.querySelectorAll(".sbk-menu button").forEach((b) => b.addEventListener("click", () => this._act(b.dataset.act)));
    body.querySelectorAll("[data-answer]").forEach((b) => b.addEventListener("click", () => { b.disabled = true; this._call("answer", { key: b.dataset.key, button: b.dataset.answer }); }));
    body.querySelector(".more")?.addEventListener("click", () => { this._allRecent = !this._allRecent; this._render(); });
  }

  async _loadSettings(body) {
    body.innerHTML = `<div class="sbk-wait">Loading settings…</div>`;
    try {
      this._cfg = await this._hass.callWS({ type: "sb_notify/settings" });
      this._drawSettings(body, "");
    } catch (e) {
      body.innerHTML = `<ha-card><div class="sbk-empty">Could not load the settings: ${esc(e?.message || e)}</div></ha-card>`;
    }
  }

  _drawSettings(body, status) {
    const c = this._cfg, s = c.settings, ch = c.channels;
    const srcs = [...new Set([...(c.sources || []), ...Object.keys(s.sources || {}), ...(this._extra || [])])].sort();
    const typeRow = ([t, name, sub]) => `<div class="grid"><div class="nm">${name}<small>${sub}</small></div>
        <select data-type="${t}" data-f="show" aria-label="${name}: shows as">${opts(t === "question" ? SHOW_OPTS.filter(([v]) => v !== "summary") : SHOW_OPTS, s.types[t]?.show)}</select>
        <select data-type="${t}" data-f="sound" aria-label="${name}: sound">${opts(SOUND_OPTS, s.types[t]?.sound)}</select></div>`;
    const srcRow = (src) => { const o = (s.sources || {})[src] || {};
      return `<div class="grid"><div class="nm">${esc(src)}</div>
        <select data-src="${esc(src)}" data-f="show" aria-label="${esc(src)}: shows as">${opts(SHOW_OPTS, o.show, "By type")}</select>
        <select data-src="${esc(src)}" data-f="sound" aria-label="${esc(src)}: sound">${opts(SOUND_OPTS, o.sound, "Automation decides")}</select></div>`; };
    const num = (id, label, sub, v, step) => `<label for="${id}">${label}<small>${sub}</small></label><input class="num" id="${id}" type="number" min="0" step="${step}" value="${esc(v)}">`;
    body.innerHTML = `
      <ha-card>
        <div class="sbk-head"><h2>By type</h2></div>
        <p class="intro">What happens to each kind of alert or notice. <b>Own card</b>: its own notification. <b>Summary line</b>: a line on the one summary card, which is always silent. <b>Page only</b>: just on this page. A notice's sound applies only when it has its own card. A <b>question</b> needs its own card for its buttons, so a source set to Summary line still gets one for its questions.</p>
        <div class="grid h"><span>Type</span><span>Shows as</span><span>Sound</span></div>
        ${TYPES.map(typeRow).join("")}
      </ha-card>
      <ha-card>
        <div class="sbk-head"><h2>By source</h2></div>
        <p class="intro">Exceptions for one source, which is the part of a key before the colon (laundry, metra, cents) or an alert's source (kuma, matter, power). <b>Automation decides</b> keeps the sound the automation asks for: laundry rings when it finishes but not when it starts.</p>
        <div class="grid h"><span>Source</span><span>Shows as</span><span>Sound</span></div>
        ${srcs.length ? srcs.map(srcRow).join("") : `<div class="sbk-empty">No sources yet; they appear here the first time they send something.</div>`}
        <div class="add"><input class="txt" id="newsrc" placeholder="Add a source, e.g. garage" aria-label="New source name"><button class="sbk-btn" id="addsrc" type="button">Add</button></div>
      </ha-card>
      <ha-card>
        <div class="sbk-head"><h2>Timing</h2></div>
        <div class="form">
          ${num("crit", "Critical rings again every", "hours, until dismissed (own cards)", s.critical_renotify_hours, 0.25)}
          ${num("warn", "Warning shown once more after", "hours (own cards)", s.warning_renotify_hours, 1)}
          ${num("res", "Resolved cards stay for", "minutes", s.resolved_minutes, 1)}
          ${num("back", "Dismissed alerts come back after", "hours if still open; 0 = only if worse", s.dismiss_return_hours, 1)}
          <label for="alarm">Alarm channel name<small>the phone channel used for "Alarm channel"</small></label><input class="txt" id="alarm" value="${esc(s.alarm_channel)}">
          <label for="url">Summary card opens<small>a dashboard path or a full link</small></label><input class="txt" id="url" value="${esc(s.summary_url)}">
        </div>
      </ha-card>
      <ha-card>
        <div class="sbk-head"><h2>Sounds on the phone</h2></div>
        <p class="intro">SB Notify picks a channel; the phone decides what each channel sounds like. Change tone, vibration or Do Not Disturb under Settings → Apps → Home Assistant → Notifications. The channels:</p>
        <ul class="chans">
          <li><b>${esc(ch.ring_alert)}</b>: alerts that ring (pop-up and sound)</li>
          <li><b>${esc(ch.silent_alert)}</b>: alerts with their own card, silent</li>
          <li><b>${esc(ch.ring_notice)}</b>: notices that ring (sound, no pop-up)</li>
          <li><b>${esc(ch.silent_notice)}</b>: notices with their own card, silent</li>
          <li><b>${esc(ch.summary)}</b>: the summary card · <b>${esc(ch.resolved)}</b>: Resolved cards</li>
          <li><b>${esc(ch.alarm)}</b>: "Alarm channel" (your own)</li>
        </ul>
        <p class="intro">The phone itself is set in the integration's <a href="/config/integrations/integration/sb_notify">Configure</a>.</p>
      </ha-card>
      <div class="save"><button class="sbk-btn btn primary" id="save" type="button">Save</button><button class="sbk-btn" id="revert" type="button">Revert</button><span class="${status.startsWith("Saved") ? "ok" : "bad"}" id="status">${esc(status)}</span></div>`;
    body.querySelector("#addsrc").addEventListener("click", () => {
      const v = body.querySelector("#newsrc").value.trim().toLowerCase();
      if (v) { this._extra = [...(this._extra || []), v]; this._drawSettings(body, ""); }
    });
    body.querySelector("#revert").addEventListener("click", () => { this._extra = []; this._drawSettings(body, ""); });
    body.querySelector("#save").addEventListener("click", () => this._saveSettings(body));
  }

  async _saveSettings(body) {
    const q = (sel) => body.querySelector(sel);
    const types = {}, sources = {};
    body.querySelectorAll("select[data-type]").forEach((el) => { (types[el.dataset.type] ||= {})[el.dataset.f] = el.value; });
    body.querySelectorAll("select[data-src]").forEach((el) => { if (el.value) (sources[el.dataset.src] ||= {})[el.dataset.f] = el.value; });
    const settings = {
      types, sources,
      critical_renotify_hours: Number(q("#crit").value), warning_renotify_hours: Number(q("#warn").value),
      resolved_minutes: Number(q("#res").value), dismiss_return_hours: Number(q("#back").value),
      alarm_channel: q("#alarm").value.trim() || "alarm", summary_url: q("#url").value.trim() || "/sb-notify",
    };
    q("#save").disabled = true;
    try {
      this._cfg = await this._hass.callWS({ type: "sb_notify/settings/save", settings });
      this._extra = [];
      this._drawSettings(body, `Saved ${new Date().toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })}.`);
    } catch (e) {
      q("#save").disabled = false;
      q("#status").className = "bad";
      q("#status").textContent = `Not saved: ${e?.message || e}`;
    }
  }

  _setMenu(id) {
    this._unMenu?.();
    this._menu = id;
    if (id) { const off = kit().away(() => this._setMenu(null)); this._unMenu = () => { off(); this._unMenu = null; }; }
    this._render();
  }

  async _act(act) {
    const i = act.indexOf("|"), verb = act.slice(0, i), arg = act.slice(i + 1);
    this._setMenu(null);
    if (verb === "url") { window.open(arg, "_blank", "noopener"); return; }
    const call = {
      dismiss: ["dismiss", { key: arg }],
      resolve: ["resolve", { key: arg, message: "Marked resolved on the SB Notify page" }],
      clear: ["clear", { key: arg }],
      test: arg === "alert"
        ? ["raise", { key: "test:page", title: "TEST: alert from the SB Notify page", message: "Dismiss it, or mark it resolved on the page.", severity: "warning", source: "test" }]
        : ["notify", { key: "test:page", title: "TEST: notification from the SB Notify page", ttl: { minutes: 10 } }],
    }[verb];
    if (call) await this._call(...call);
  }

  async _call(...call) {
    try { this._error = ""; await this._hass.callService("sb_notify", call[0], call[1]); }
    catch (e) { this._error = `Could not ${call[0]}: ${e?.message || e}`; this._render(); }
  }
}

// Same re-definition guard as the other SB pages: HA can swap window.customElements for a
// scoped registry after this module ran, losing the definition.
const ensureDefined = () => {
  if (customElements.get("sb-notify-panel")) return;
  try { customElements.define("sb-notify-panel", class extends SbNotifyPanel {}); } catch (e) { /* defined meanwhile */ }
};
ensureDefined();
setInterval(ensureDefined, 2000);
window.addEventListener("location-changed", ensureDefined);
console.info(`%c SB-NOTIFY %c v${VERSION} `, "background:#37474f;color:#fff", "background:#90a4ae;color:#000");
