/* xhomelab dashboard frontend. Plain JS, no build step.
   Strict CSP: no inline styles in markup; widths/colours are applied via CSSOM (applyStyles). */
"use strict";

const POLL_MS = 5000;
const HIST = 60;
const $ = (sel, root = document) => root.querySelector(sel);
const $$ = (sel, root = document) => Array.from(root.querySelectorAll(sel));

let last = null;
let cpuHist = [];
let busyUntil = 0;          // pause re-rendering the Home section while the user is touching it
let pendingTarget = null;   // thermostat target being adjusted
let targetTimer = null;
const rendered = {};        // last HTML per container, to skip identical re-renders

/* ---------------- helpers ---------------- */
const esc = (v) => String(v ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const num = (v, d = 0) => (typeof v === "number" && isFinite(v) ? v.toFixed(d) : "—");
const clamp = (v, a, b) => Math.min(b, Math.max(a, v));

function fmtBytes(n, d = 1) {
  if (typeof n !== "number") return "—";
  const u = ["B", "KB", "MB", "GB", "TB"];
  let i = 0;
  while (Math.abs(n) >= 1000 && i < u.length - 1) { n /= 1000; i++; }
  return `${n.toFixed(i === 0 || Math.abs(n) >= 100 ? 0 : d)} ${u[i]}`;
}
const fmtRate = (n) => (typeof n === "number" ? fmtBytes(n) + "/s" : "—");

function fmtDur(sec) {
  if (typeof sec !== "number" || sec < 0 || sec >= 8640000) return "∞";
  const d = Math.floor(sec / 86400), h = Math.floor((sec % 86400) / 3600), m = Math.floor((sec % 3600) / 60);
  if (d) return `${d}d ${h}h`;
  if (h) return `${h}h ${m}m`;
  return `${Math.max(1, m)}m`;
}
function ago(iso) {
  const t = typeof iso === "number" ? iso * 1000 : Date.parse(iso);
  if (!t) return "—";
  const s = Math.round((Date.now() - t) / 1000);
  if (s < 60) return "just now";
  if (s < 3600) return `${Math.round(s / 60)} min ago`;
  if (s < 86400) return `${Math.round(s / 3600)} h ago`;
  return `${Math.round(s / 86400)} d ago`;
}
const hhmm = (d) => d.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", hour12: false });
const level = (pct, warn = 80, bad = 90) => (pct >= bad ? "red" : pct >= warn ? "yellow" : "green");
const COLORS = { green: "#3fb950", yellow: "#e3b341", red: "#f85149", blue: "#58a6ff", purple: "#bc8cff", teal: "#39c5cf" };

function applyStyles(root) {
  $$("[data-w]", root).forEach((e) => { e.style.width = clamp(+e.dataset.w, 0, 100) + "%"; });
  $$("[data-bg]", root).forEach((e) => { e.style.background = e.dataset.bg; });
}
function setHTML(id, html) {
  if (rendered[id] === html) return false;
  const el = document.getElementById(id);
  if (!el) return false;
  el.innerHTML = html;
  rendered[id] = html;
  applyStyles(el);
  return true;
}

/* ---------------- icons ---------------- */
const P = {
  server: '<rect x="3" y="4" width="18" height="7" rx="2"/><rect x="3" y="13" width="18" height="7" rx="2"/><path d="M7 7.5h.01M7 16.5h.01"/>',
  bulb: '<path d="M9 18h6M10 21h4"/><path d="M12 3a6 6 0 0 0-3.5 10.9c.6.5 1 1.2 1 2V16h5v-.1c0-.8.4-1.5 1-2A6 6 0 0 0 12 3z"/>',
  stack: '<path d="M12 3 3 8l9 5 9-5-9-5z"/><path d="m3 13 9 5 9-5"/>',
  note: '<path d="M9 18V5l11-2v13"/><circle cx="6" cy="18" r="3"/><circle cx="17" cy="16" r="3"/>',
  power: '<path d="M12 3v9"/><path d="M6.3 6.3a8 8 0 1 0 11.4 0"/>',
  play: '<path d="M7 4v16l13-8z"/>',
  pause: '<path d="M8 5v14M16 5v14"/>',
  home: '<path d="M3 11 12 4l9 7"/><path d="M5 10v10h14V10"/>',
  locate: '<circle cx="12" cy="12" r="3"/><path d="M12 2v3M12 19v3M2 12h3M19 12h3"/>',
  plus: '<path d="M12 5v14M5 12h14"/>',
  minus: '<path d="M5 12h14"/>',
  down: '<path d="M12 4v15M6 13l6 6 6-6"/>',
  up: '<path d="M12 20V5M6 11l6-6 6 6"/>',
  flame: '<path d="M12 3c1 4 5 5 5 10a5 5 0 0 1-10 0c0-3 2-4 2-7 2 1 3 3 3 5"/>',
  vacuum: '<circle cx="12" cy="12" r="9"/><circle cx="12" cy="12" r="3"/><path d="M12 3v3"/>',
  link: '<path d="M10 14a4 4 0 0 0 5.7 0l3-3a4 4 0 0 0-5.7-5.7l-1 1"/><path d="M14 10a4 4 0 0 0-5.7 0l-3 3a4 4 0 0 0 5.7 5.7l1-1"/>',
};
const icon = (name, cls = "i") => `<svg class="${cls}" viewBox="0 0 24 24" aria-hidden="true">${P[name] || ""}</svg>`;

function wxIcon(kind, day = 1) {
  const sun = '<circle cx="12" cy="12" r="4.2" fill="#e3b341"/><g stroke="#e3b341" stroke-width="1.8" stroke-linecap="round"><path d="M12 2.5v2.2M12 19.3v2.2M2.5 12h2.2M19.3 12h2.2M5.3 5.3l1.5 1.5M17.2 17.2l1.5 1.5M5.3 18.7l1.5-1.5M17.2 6.8l1.5-1.5"/></g>';
  const moon = '<path d="M15.5 3.5a8 8 0 1 0 5 13.3A7 7 0 0 1 15.5 3.5z" fill="#c9d1d9"/>';
  const cloud = (y = 0, c = "#8d9aab") => `<path transform="translate(0 ${y})" d="M7 18h10.5a3.8 3.8 0 0 0 .4-7.6A5.5 5.5 0 0 0 7.4 11 3.5 3.5 0 0 0 7 18z" fill="${c}"/>`;
  const drops = (c) => `<g stroke="${c}" stroke-width="1.8" stroke-linecap="round"><path d="M9 20.5l-.8 2M13 20.5l-.8 2M17 20.5l-.8 2"/></g>`;
  let body;
  switch (kind) {
    case "clear": body = day ? sun : moon; break;
    case "partly": body = `<g transform="translate(-3 -3) scale(.8)">${day ? sun : moon}</g>${cloud(1.5, "#aab4c0")}`; break;
    case "fog": body = '<g stroke="#8d9aab" stroke-width="2" stroke-linecap="round"><path d="M4 9h16M6 13h12M4 17h16"/></g>'; break;
    case "drizzle": body = cloud(-3) + drops("#58a6ff"); break;
    case "rain": body = cloud(-3) + drops("#58a6ff") + '<path d="M11 15.5l-.8 2M15 15.5l-.8 2" stroke="#58a6ff" stroke-width="1.8" stroke-linecap="round"/>'; break;
    case "snow": body = cloud(-3) + '<g fill="#e6edf3"><circle cx="9" cy="20.5" r="1.2"/><circle cx="13" cy="21.5" r="1.2"/><circle cx="17" cy="20.5" r="1.2"/></g>'; break;
    case "storm": body = cloud(-3, "#5d6a7c") + '<path d="M13 14l-3 5h3l-2 4" stroke="#e3b341" stroke-width="1.8" fill="none" stroke-linecap="round" stroke-linejoin="round"/>'; break;
    default: body = cloud();
  }
  return `<svg viewBox="0 0 24 24" aria-hidden="true">${body}</svg>`;
}

function ring(pct, color, value, unit, size = 80, stroke = 8) {
  const r = (size - stroke) / 2, c = 2 * Math.PI * r, len = (clamp(pct || 0, 0, 100) / 100) * c;
  const mid = size / 2;
  return `<svg class="ring" viewBox="0 0 ${size} ${size}" aria-hidden="true">
    <circle class="track" cx="${mid}" cy="${mid}" r="${r}" fill="none" stroke-width="${stroke}"/>
    <circle cx="${mid}" cy="${mid}" r="${r}" fill="none" stroke="${COLORS[color] || color}" stroke-width="${stroke}"
      stroke-linecap="round" stroke-dasharray="${len.toFixed(1)} ${c.toFixed(1)}" transform="rotate(-90 ${mid} ${mid})"/>
    <text class="val" x="${mid}" y="${mid + 1}" text-anchor="middle" dominant-baseline="middle" font-size="${size * 0.22}">${esc(value)}<tspan class="unit" font-size="${size * 0.13}">${esc(unit)}</tspan></text>
  </svg>`;
}

function spark(values, color = "#58a6ff", max = 100) {
  if (values.length < 2) return '<svg viewBox="0 0 300 54"></svg>';
  // stretch over the full width until the history is full, then scroll
  const w = 300, h = 54, step = w / (Math.max(values.length, 2) - 1);
  const pts = values.map((v, i) => [i * step, h - 3 - (clamp(v, 0, max) / max) * (h - 6)]);
  const line = pts.map((p) => p.map((n) => n.toFixed(1)).join(",")).join(" ");
  const area = `M${pts[0][0].toFixed(1)},${h} L${line.replace(/ /g, " L")} L${pts[pts.length - 1][0].toFixed(1)},${h} Z`;
  return `<svg viewBox="0 0 ${w} ${h}" preserveAspectRatio="none" aria-hidden="true">
    <defs><linearGradient id="sg" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="${color}" stop-opacity=".35"/><stop offset="1" stop-color="${color}" stop-opacity="0"/></linearGradient></defs>
    <path d="${area}" fill="url(#sg)"/>
    <polyline points="${line}" fill="none" stroke="${color}" stroke-width="2" vector-effect="non-scaling-stroke" stroke-linejoin="round"/>
  </svg>`;
}

const SVC_ICON = { pihole: "pihole", homeassistant: "homeassistant", qbittorrent: "qbittorrent", vaultwarden: "vaultwarden",
  radicale: "radicale", navidrome: "navidrome", glances: "glances", dashboard: "app", immich: "docker" };
const svcIcon = (name) => {
  const key = Object.keys(SVC_ICON).find((k) => name.toLowerCase().includes(k));
  const file = key ? SVC_ICON[key] : "docker";
  return file === "app" ? "/static/app-icon.svg" : `/static/icons/${file}.svg`;
};

/* placeholder card for a source that is off or failing without data */
function unavailable(title, iconFile, src, wide = false) {
  const reason = src?.status === "off" ? "Not configured yet" : `Unavailable · ${esc(src?.error || "no data")}`;
  return `<div class="card${wide ? " wide" : ""}"><div class="card-head">${iconFile ? `<img src="${iconFile}" alt="">` : ""}
    <div class="grow"><div class="card-title">${esc(title)}</div><div class="card-sub">${reason}</div></div>
    <span class="badge ${src?.status === "off" ? "" : "bad"}">${src?.status === "off" ? "OFF" : "ERROR"}</span></div></div>`;
}
const staleNote = (src) => (src && src.status === "error" && src.data ? `<p class="stale-note">⚠ ${esc(src.error)} · showing data from ${ago(src.updated)}</p>` : "");

/* ---------------- header + chips ---------------- */
function greeting(h) {
  if (h < 5) return "Good night";
  if (h < 12) return "Good morning";
  if (h < 18) return "Good afternoon";
  return "Good evening";
}
function tick() {
  const now = new Date();
  $("#clock").textContent = hhmm(now);
  $("#date").textContent = now.toLocaleDateString(undefined, { weekday: "long", day: "numeric", month: "long" });
  $("#greeting").textContent = greeting(now.getHours());
}

function rootDisk(server) {
  const d = server?.disks || [];
  return d.find((x) => x.mount === "/") || d[0];
}
function containerSummary(host) {
  const c = host?.containers || [];
  const up = c.filter((x) => x.state === "running").length;
  const unhealthy = c.filter((x) => /unhealthy/i.test(x.status || "")).length;
  return { up, total: c.length, unhealthy };
}
const BACKUP = {
  ok: { e: "✅", t: "Backup successful", cls: "ok" },
  warning: { e: "⚠️", t: "Backup with warnings", cls: "warn" },
  partial: { e: "⚠️", t: "Backup partial", cls: "warn" },
  failed: { e: "🚨", t: "Backup failed", cls: "bad" },
};
function backupInfo(b) {
  if (!b) return null;
  const info = BACKUP[b.result] || { e: "❔", t: "Backup: unknown", cls: "warn" };
  const age = (Date.now() - Date.parse(b.time)) / 3600000;
  return { ...info, cls: age > 26 ? "bad" : info.cls, old: age > 26 };
}

function renderTop(S) {
  const server = S.server?.data, host = S.host?.data, home = S.home?.data, ph = S.pihole?.data, wx = S.weather?.data;
  const chips = [];
  const parts = [];
  if (host) {
    const c = containerSummary(host);
    if (c.total) {
      const cls = c.up < c.total ? "bad" : c.unhealthy ? "warn" : "ok";
      chips.push(`<span class="chip ${cls === "ok" ? "" : cls}"><span class="dot ${cls}"></span><span class="k">Services</span> ${c.up}/${c.total}</span>`);
      parts.push(c.up === c.total ? `All <b>${c.total}</b> services running` : `<b>${c.total - c.up}</b> of ${c.total} services down`);
    }
    const b = backupInfo(host.backup);
    if (b) chips.push(`<span class="chip ${b.cls === "ok" ? "" : b.cls}"><span class="dot ${b.cls}"></span><span class="k">Backup</span> ${b.e} ${hhmm(new Date(host.backup.time))}</span>`);
    if (host.reboot_required) chips.push('<span class="chip warn"><span class="dot warn"></span>Reboot needed</span>');
    if (host.updates) chips.push(`<span class="chip"><span class="dot info"></span><span class="k">Updates</span> ${esc(host.updates)}</span>`);
  }
  const d = rootDisk(server);
  if (d) {
    const lv = level(d.percent, 85, 93);
    const cls = lv === "green" ? "ok" : lv === "yellow" ? "warn" : "bad";
    chips.push(`<span class="chip ${cls === "ok" ? "" : cls}"><span class="dot ${cls}"></span><span class="k">SSD</span> ${num(d.percent)}%</span>`);
  }
  if (server) chips.push(`<span class="chip"><span class="dot info"></span><span class="k">CPU</span> ${num(server.cpu)}%</span>`);
  if (ph) chips.push(`<span class="chip"><span class="dot ok"></span><span class="k">Pi-hole</span> ${num(ph.percent, 1)}% blocked</span>`);
  if (home) {
    const on = home.lights.filter((l) => l.on).length;
    chips.push(`<span class="chip"><span class="dot ${on ? "warn" : ""}"></span><span class="k">Lights</span> ${on} on</span>`);
    parts.push(on ? `<b>${on}</b> light${on > 1 ? "s" : ""} on` : "lights off");
  }
  if (wx) chips.push(`<span class="chip">${wxIcon(wx.icon, wx.is_day).replace("<svg", '<svg width="18" height="18"')} ${num(wx.temp)}° <span class="k">${esc(wx.label)}</span></span>`);
  if (last?.demo) chips.unshift('<span class="chip warn"><span class="dot warn"></span>Demo data</span>');
  setHTML("chips", chips.join(""));
  $("#summary").innerHTML = parts.length ? parts.join(" · ") : esc(last?.title || "xhomelab");
}

/* ---------------- server ---------------- */
function renderServer(S) {
  const src = S.server;
  if (!src?.data) { setHTML("server-body", unavailable("Server health", "/static/icons/glances.svg", src, true)); return; }
  const s = src.data;
  cpuHist.push(s.cpu); if (cpuHist.length > HIST) cpuHist.shift();
  const d = rootDisk(s);
  const memPct = s.mem;
  const tempPct = s.temp != null ? (s.temp / 90) * 100 : 0;
  const tempLv = s.temp == null ? "blue" : s.temp >= 80 ? "red" : s.temp >= 68 ? "yellow" : "green";
  const gauge = (label, pct, color, value, unit, sub) =>
    `<div class="gauge">${ring(pct, color, value, unit)}<div class="lbl">${label}</div><div class="lbl2">${sub}</div></div>`;
  const memUsed = s.mem_used ? (s.mem_used / 1073741824).toFixed(1) : null;
  const memTotal = s.mem_total ? (s.mem_total / 1073741824).toFixed(1) : null;
  const disks = (s.disks || []).map((x) => {
    const lv = level(x.percent, 85, 93);
    return `<div class="disk"><div class="disk-row"><span>${esc(x.name)}</span><span class="mono">${fmtBytes(x.used, 0)} / ${fmtBytes(x.size, 0)} · ${num(x.percent)}%</span></div>
      <div class="bar ${lv}"><span data-w="${x.percent}"></span></div></div>`;
  }).join("");
  const host = S.host?.data;
  const html = `
  <div class="card c-blue wide span2">
    ${staleNote(src)}
    <div class="card-head"><img src="/static/icons/ubuntu.svg" alt="">
      <div class="grow"><div class="card-title">${esc(last?.title || "xhomelab")}</div><div class="card-sub">${esc(s.cpu_name || "")}${s.cores ? ` · ${s.cores} cores` : ""}</div></div>
      <span class="badge ok">UP ${fmtDur(s.uptime)}</span></div>
    <div class="gauges">
      ${gauge("CPU", s.cpu, level(s.cpu, 70, 90) === "green" ? "blue" : level(s.cpu, 70, 90), num(s.cpu), "%", s.load ? `load ${num(s.load[0], 2)}` : "")}
      ${gauge("RAM", memPct, level(memPct, 80, 92) === "green" ? "purple" : level(memPct, 80, 92), num(memPct), "%", memUsed ? `${memUsed}/${memTotal} GiB` : "")}
      ${gauge("SSD", d?.percent || 0, level(d?.percent || 0, 85, 93) === "green" ? "teal" : level(d?.percent || 0, 85, 93), num(d?.percent), "%", d ? `${fmtBytes(d.size - d.used, 0)} free` : "")}
      ${gauge("Temp", tempPct, tempLv, num(s.temp), "°", "CPU")}
    </div>
    <div class="spark"><div class="spark-head"><span>CPU · last ${Math.round((cpuHist.length * POLL_MS) / 60000) || 1} min</span><span class="mono">${num(Math.max(...cpuHist))}% peak</span></div>${spark(cpuHist)}</div>
    <div class="stats">
      <div class="stat"><div class="k">${icon("down")} In</div><div class="v">${fmtRate(s.net_rx)}</div></div>
      <div class="stat"><div class="k">${icon("up")} Out</div><div class="v">${fmtRate(s.net_tx)}</div></div>
      <div class="stat"><div class="k">Load 1m</div><div class="v">${s.load ? num(s.load[0], 2) : "—"}<small>${s.load && s.cores ? " / " + s.cores : ""}</small></div></div>
    </div>
  </div>
  <div class="card">
    <div class="card-head"><img src="/static/icons/ssd.svg" alt=""><div class="grow"><div class="card-title">Storage</div><div class="card-sub">${(s.disks || []).length} disk${(s.disks || []).length === 1 ? "" : "s"} · RAID1 coming</div></div></div>
    ${disks || '<p class="empty">No disks reported.</p>'}
    ${host?.reboot_required ? '<p class="stale-note">A reboot is needed to finish updates.</p>' : ""}
  </div>`;
  $("#server-meta").textContent = s.temp != null ? `${num(s.temp)}° · ${num(s.cpu)}% CPU` : "";
  setHTML("server-body", html);
  // the sparkline changes every poll even when nothing else does
}

/* ---------------- home ---------------- */
function renderHome(S) {
  if (Date.now() < busyUntil) return;
  const src = S.home;
  if (!src?.data) { setHTML("home-body", unavailable("Home Assistant", "/static/icons/homeassistant.svg", src, true)); $("#home-meta").textContent = ""; return; }
  const h = src.data, ctl = last?.controls;
  const on = h.lights.filter((l) => l.on).length;
  $("#home-meta").textContent = `${on} of ${h.lights.length} lights on`;
  const lights = h.lights.map((l) => `
    <div class="light${l.on ? " on" : ""}${l.available ? "" : " off-line"}" data-light="${esc(l.id)}" role="button" tabindex="0" aria-pressed="${l.on}">
      <div class="lt-top"><span class="bulb">${icon("bulb")}</span><span class="pct">${!l.available ? "offline" : l.on ? (l.brightness != null ? l.brightness + "%" : "on") : "off"}</span></div>
      <div class="name">${esc(l.name)}</div>
      ${l.dimmable && ctl ? `<input class="dim" type="range" min="1" max="100" value="${l.brightness ?? 100}" aria-label="${esc(l.name)} brightness" data-dim="${esc(l.id)}">` : ""}
    </div>`).join("");
  const climates = h.climates.map((c) => {
    const target = pendingTarget && pendingTarget.id === c.id ? pendingTarget.value : c.target;
    const heating = c.action === "heating";
    return `<div class="card${heating ? " c-green" : ""}" data-climate="${esc(c.id)}" data-step="${c.step}" data-min="${c.min}" data-max="${c.max}" data-target="${target}">
      <div class="card-head"><img src="/static/icons/thermostat.svg" alt=""><div class="grow"><div class="card-title">${esc(c.name)}</div>
        <div class="card-sub">${esc(c.mode)}${c.action ? " · " + esc(c.action) : ""}</div></div>
        ${heating ? `<span class="badge ok">${icon("flame")} HEATING</span>` : `<span class="badge">${esc((c.action || c.mode || "").toUpperCase())}</span>`}</div>
      <div class="thermo">
        <div class="thermo-big">${num(c.current, 1)}<small>°C</small></div>
        <div class="thermo-target">
          ${ctl ? `<button class="btn round" type="button" data-tstep="-1" aria-label="Lower target">${icon("minus")}</button>` : ""}
          <div class="t"><small>Target</small>${num(target, 1)}°</div>
          ${ctl ? `<button class="btn round" type="button" data-tstep="1" aria-label="Raise target">${icon("plus")}</button>` : ""}
        </div>
      </div></div>`;
  }).join("");
  const vacuums = h.vacuums.map((v) => {
    const b = v.battery;
    const cleaning = v.state === "cleaning";
    return `<div class="card${cleaning ? " c-blue" : ""}" data-vacuum="${esc(v.id)}">
      <div class="card-head"><img src="/static/icons/xiaomi.svg" alt=""><div class="grow"><div class="card-title">${esc(v.name)}</div>
        <div class="card-sub">${esc(v.status || v.state)}</div></div>
        <span class="badge ${cleaning ? "info" : v.state === "error" ? "bad" : ""}">${esc((v.state || "").toUpperCase())}</span></div>
      ${b != null ? `<div class="vac-batt"><span class="mono muted">${b}%</span><div class="bar ${b < 20 ? "red" : b < 50 ? "yellow" : "green"}"><span data-w="${b}"></span></div></div>` : ""}
      ${ctl ? `<div class="btn-row">
        <button class="btn${cleaning ? "" : " primary"}" type="button" data-vcmd="${cleaning ? "pause" : "start"}">${icon(cleaning ? "pause" : "play")}${cleaning ? "Pause" : "Clean"}</button>
        <button class="btn" type="button" data-vcmd="return_to_base">${icon("home")}Dock</button>
        <button class="btn ghost" type="button" data-vcmd="locate" aria-label="Locate">${icon("locate")}</button>
      </div>` : ""}</div>`;
  }).join("");
  const html = `
    <div class="card wide span2">
      ${staleNote(src)}
      <div class="card-head"><img src="/static/icons/homeassistant.svg" alt=""><div class="grow"><div class="card-title">Lights</div><div class="card-sub">Tap to switch · slide to dim</div></div>
        ${ctl && on ? `<button class="btn sm" type="button" data-alloff>${icon("power")}All off</button>` : ""}</div>
      <div class="lights">${lights || '<p class="empty">No lights found.</p>'}</div>
    </div>
    ${climates}${vacuums}`;
  setHTML("home-body", html);
}

/* ---------------- services ---------------- */
function renderServices(S) {
  const host = S.host, ph = S.pihole, qb = S.qbit;
  const out = [];
  if (host?.data) {
    const h = host.data, c = containerSummary(h);
    $("#services-meta").textContent = c.total ? `${c.up}/${c.total} running` : "";
    const ctrs = h.containers.map((x) => {
      const ok = x.state === "running", bad = /unhealthy/i.test(x.status || "");
      return `<div class="ctr"><img src="${svcIcon(x.name)}" alt=""><div class="grow"><div class="n">${esc(x.name)}</div><div class="s">${esc(x.status || x.state)}</div></div><span class="dot ${!ok ? "bad" : bad ? "warn" : "ok"}"></span></div>`;
    }).join("");
    out.push(`<div class="card wide span2 c-purple">${h.stale ? '<p class="stale-note">⚠ Host status is more than 5 minutes old (status timer not running?)</p>' : ""}
      <div class="card-head"><img src="/static/icons/docker.svg" alt=""><div class="grow"><div class="card-title">Containers</div><div class="card-sub">Docker on ${esc(last?.title || "xhomelab")}</div></div>
      <span class="badge ${c.up === c.total ? "ok" : "bad"}">${c.up}/${c.total} UP</span></div>
      <div class="containers">${ctrs || '<p class="empty">No containers reported.</p>'}</div></div>`);
  } else out.push(unavailable("Containers", "/static/icons/docker.svg", host, true));

  if (ph?.data) {
    const p = ph.data;
    out.push(`<div class="card">${staleNote(ph)}<div class="card-head"><img src="/static/icons/pihole.svg" alt=""><div class="grow"><div class="card-title">Pi-hole</div><div class="card-sub">DNS + ad blocking · today</div></div>
      <span class="badge ${p.blocking === "enabled" ? "ok" : "bad"}">${p.blocking === "enabled" ? "BLOCKING" : esc((p.blocking || "?").toUpperCase())}</span></div>
      <div class="big-num">${ring(p.percent, "red", num(p.percent, 1), "%", 92, 9)}
        <div class="kv"><span class="k">Queries</span><span class="v">${(p.queries ?? 0).toLocaleString()}</span>
          <span class="k">Blocked</span><span class="v">${(p.blocked ?? 0).toLocaleString()}</span>
          <span class="k">Clients</span><span class="v">${p.clients ?? "—"}</span>
          <span class="k">Blocklist</span><span class="v">${p.domains ? (p.domains / 1000).toFixed(0) + "k" : "—"}</span></div></div></div>`);
  } else out.push(unavailable("Pi-hole", "/static/icons/pihole.svg", ph));

  if (qb?.data) {
    const q = qb.data;
    const tors = q.active.map((t) => `<div class="torrent"><div class="tn"><span>${esc(t.name)}</span><span class="mono">${num(t.progress, 1)}% · ${t.stalled ? "stalled" : fmtRate(t.speed) + " · " + fmtDur(t.eta)}</span></div>
      <div class="bar ${t.stalled ? "yellow" : ""}"><span data-w="${t.progress}"></span></div></div>`).join("");
    out.push(`<div class="card">${staleNote(qb)}<div class="card-head"><img src="/static/icons/qbittorrent.svg" alt=""><div class="grow"><div class="card-title">qBittorrent</div>
      <div class="card-sub">${q.counts.downloading} downloading · ${q.counts.seeding} seeding${q.counts.error ? ` · <span class="muted">${q.counts.error} error</span>` : ""}</div></div></div>
      <div class="speeds"><div class="stat"><div class="k">${icon("down")} Down</div><div class="v">${fmtRate(q.down)}</div></div>
        <div class="stat"><div class="k">${icon("up")} Up</div><div class="v">${fmtRate(q.up)}</div></div></div>
      ${tors || '<p class="empty">Nothing downloading.</p>'}</div>`);
  } else out.push(unavailable("qBittorrent", "/static/icons/qbittorrent.svg", qb));

  if (host?.data) {
    const h = host.data, b = backupInfo(h.backup);
    if (b) {
      const now = new Date(), next = new Date(now);
      next.setHours(3, 30, 0, 0); if (next <= now) next.setDate(next.getDate() + 1);
      out.push(`<div class="card${b.cls === "ok" ? " c-green" : ""}"><div class="card-head"><img src="/static/icons/restic.svg" alt=""><div class="grow"><div class="card-title">Backup</div><div class="card-sub">restic → Google Drive · encrypted</div></div>
        <span class="badge ${b.cls}">${esc((h.backup.result || "?").toUpperCase())}</span></div>
        <div class="backup-res"><span class="emoji">${b.e}</span><div><div class="t">${esc(b.t)}</div><div class="card-sub">${hhmm(new Date(h.backup.time))} · ${ago(h.backup.time)}${h.backup.added ? " · +" + esc(h.backup.added) : ""}</div></div></div>
        ${b.old ? '<p class="stale-note">No backup in the last 26 hours.</p>' : ""}
        <div class="stats"><div class="stat"><div class="k">Next run</div><div class="v">${hhmm(next)}</div></div>
          <div class="stat"><div class="k">Took</div><div class="v">${h.backup.duration ? fmtDur(h.backup.duration) : "—"}</div></div>
          <div class="stat"><div class="k">Snapshot</div><div class="v">${esc((h.backup.snapshot || "—").slice(0, 8))}</div></div></div></div>`);
    } else out.push('<div class="card"><div class="card-head"><img src="/static/icons/restic.svg" alt=""><div class="grow"><div class="card-title">Backup</div><div class="card-sub">No result reported yet</div></div></div></div>');
    const devs = (h.tailscale || []).map((d) => {
      const img = d.self ? "ubuntu" : /android/i.test(d.os || "") ? "android" : "tailscale";
      return `<div class="device"><img src="/static/icons/${img}.svg" alt=""><span class="n">${esc(d.name)}</span>
        <span class="s">${d.online ? (d.self ? "this server" : "online") : d.last_seen ? "seen " + ago(d.last_seen) : "offline"}</span><span class="dot ${d.online ? "ok" : ""}"></span></div>`;
    }).join("");
    const online = (h.tailscale || []).filter((d) => d.online).length;
    out.push(`<div class="card"><div class="card-head"><img src="/static/icons/tailscale.svg" alt=""><div class="grow"><div class="card-title">Tailnet</div><div class="card-sub">${online} of ${(h.tailscale || []).length} devices online</div></div></div>
      <div class="devices">${devs || '<p class="empty">No devices reported.</p>'}</div></div>`);
  }
  setHTML("services-body", out.join(""));
}

/* ---------------- media & day ---------------- */
function renderMedia(S) {
  const mu = S.music, wx = S.weather, cal = S.calendar;
  const out = [];
  if (mu?.data) {
    const m = mu.data, p = m.playing[0];
    const cover = p?.cover ? `<img class="cover" src="/api/cover/${encodeURIComponent(p.cover)}" alt="">` : `<div class="cover ph">${icon("note")}</div>`;
    out.push(`<div class="card c-purple">${staleNote(mu)}<div class="card-head"><img src="/static/icons/navidrome.svg" alt=""><div class="grow"><div class="card-title">Navidrome</div><div class="card-sub">${m.songs != null ? m.songs.toLocaleString() + " songs" : "Music"}${m.scanning ? " · scanning…" : ""}</div></div>
      ${p ? '<span class="badge ok"><span class="eq"><i></i><i></i><i></i></span> PLAYING</span>' : '<span class="badge">IDLE</span>'}</div>
      ${p ? `<div class="np">${cover}<div class="grow"><div class="tt">${esc(p.title)}</div><div class="ar">${esc(p.artist)}${p.album ? " · " + esc(p.album) : ""}</div>
        <div class="pl"><span class="badge info">${esc(p.player || "player")}</span>${p.duration ? `<span class="badge">${fmtDur(p.duration).replace("m", " min")}</span>` : ""}</div></div></div>
        <p class="card-sub">Playback is controlled in ${esc(p.player || "the player app")}. The Subsonic API can't pause or skip another app's playback.</p>`
        : '<p class="empty">Nothing playing right now.</p>'}</div>`);
  } else out.push(unavailable("Navidrome", "/static/icons/navidrome.svg", mu));

  if (wx?.data) {
    const w = wx.data;
    const days = w.days.map((d, i) => {
      const dt = new Date(d.date + "T12:00:00");
      return `<div class="wx-day"><div class="d">${i === 0 ? "Today" : dt.toLocaleDateString(undefined, { weekday: "short" })}</div>${wxIcon(d.icon)}
        <div class="hi">${num(d.max)}°</div><div class="lo">${num(d.min)}°</div><div class="rn">${d.rain >= 0.5 ? num(d.rain, 1) + "mm" : ""}</div></div>`;
    }).join("");
    out.push(`<div class="card">${staleNote(wx)}<div class="wx-now"><span class="wx-ico">${wxIcon(w.icon, w.is_day)}</span>
      <div><div class="temp">${num(w.temp)}°</div></div><div><div class="lab">${esc(w.label)}</div><div class="meta">Feels ${num(w.feels)}° · wind ${num(w.wind)} km/h · ${num(w.humidity)}%</div></div></div>
      <div class="wx-days">${days}</div></div>`);
  } else out.push(unavailable("Weather", null, wx));

  if (cal?.data) {
    const now = Date.now();
    const groups = { today: [], tomorrow: [] };
    cal.data.events.forEach((e) => (groups[e.day] || groups.tomorrow).push(e));
    const evHtml = (e) => {
      const s = new Date(e.start), en = new Date(e.end);
      const cls = e.day === "today" && !e.all_day ? (en < now ? " past" : s <= now ? " now" : "") : "";
      return `<div class="event${cls}"><span class="stripe" data-bg="${esc(/^#[0-9a-fA-F]{6}$/.test(e.color) ? e.color : "#58a6ff")}"></span>
        <span class="time">${e.all_day ? "All day" : hhmm(s) + "–" + hhmm(en)}</span><div class="grow"><div class="what">${esc(e.title)}</div><div class="cal">${esc(e.calendar)}</div></div></div>`;
    };
    const body = ["today", "tomorrow"].map((k) => `<div class="agenda-day">${k === "today" ? "Today" : "Tomorrow"}</div>${groups[k].map(evHtml).join("") || '<p class="empty">Nothing planned.</p>'}`).join("");
    out.push(`<div class="card">${staleNote(cal)}<div class="card-head"><img src="/static/icons/radicale.svg" alt=""><div class="grow"><div class="card-title">Calendar</div><div class="card-sub">Radicale · ${cal.data.calendars} calendar${cal.data.calendars === 1 ? "" : "s"}</div></div></div>${body}</div>`);
  } else out.push(unavailable("Calendar", "/static/icons/radicale.svg", cal));
  setHTML("media-body", out.join(""));
}

function renderFoot() {
  const L = last?.links || {};
  const names = { homeassistant: "Home Assistant", pihole: "Pi-hole", qbittorrent: "qBittorrent", navidrome: "Navidrome", vaultwarden: "Vaultwarden", glances: "Glances" };
  const links = Object.entries(L).filter(([, u]) => /^https?:\/\//.test(u))
    .map(([k, u]) => `<a class="btn sm" href="${esc(u)}" rel="noopener">${icon("link")}${esc(names[k] || k)}</a>`).join("");
  setHTML("foot", `${links ? `<div class="links">${links}</div>` : ""}Updated ${hhmm(new Date())}${last?.demo ? " · demo data" : ""} · tailnet only`);
}

/* ---------------- data loop ---------------- */
async function refresh() {
  try {
    const r = await fetch("/api/state", { cache: "no-store" });
    if (!r.ok) throw new Error("HTTP " + r.status);
    last = await r.json();
    const S = last.sources;
    renderTop(S); renderServer(S); renderHome(S); renderServices(S); renderMedia(S); renderFoot();
  } catch (e) {
    toast("Can't reach the dashboard server", true);
  }
}

let toastTimer = null;
function toast(msg, bad = false) {
  const t = $("#toast");
  t.textContent = msg;
  t.classList.toggle("bad", bad);
  t.classList.add("show");
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => t.classList.remove("show"), 2600);
}

async function act(payload, okMsg) {
  try {
    const r = await fetch("/api/action", {
      method: "POST", headers: { "Content-Type": "application/json", "X-Dashboard": "1" }, body: JSON.stringify(payload),
    });
    const j = await r.json().catch(() => ({}));
    if (!r.ok || !j.ok) throw new Error(j.error || "HTTP " + r.status);
    if (okMsg) toast(okMsg);
  } catch (e) {
    toast("Didn't work: " + e.message, true);
  }
  busyUntil = 0;
  rendered["home-body"] = null;
  setTimeout(refresh, 350);
}

/* ---------------- interaction ---------------- */
function bind() {
  const home = $("#home-body");
  home.addEventListener("click", (ev) => {
    if (ev.target.closest("input")) return;
    const lightEl = ev.target.closest("[data-light]");
    if (lightEl && last?.controls) {
      lightEl.classList.toggle("on");
      lightEl.classList.add("busy");
      busyUntil = Date.now() + 4000;
      act({ kind: "light_toggle", entity: lightEl.dataset.light });
      return;
    }
    if (ev.target.closest("[data-alloff]")) { busyUntil = Date.now() + 4000; act({ kind: "lights_off" }, "All lights off"); return; }
    const v = ev.target.closest("[data-vcmd]");
    if (v) {
      const id = v.closest("[data-vacuum]").dataset.vacuum, cmd = v.dataset.vcmd;
      const msg = { start: "Cleaning started", pause: "Paused", return_to_base: "Going home", locate: "Locating…" }[cmd];
      act({ kind: "vacuum", entity: id, command: cmd }, msg);
      return;
    }
    const t = ev.target.closest("[data-tstep]");
    if (t) {
      const card = t.closest("[data-climate]");
      const step = +card.dataset.step || 0.5, min = +card.dataset.min, max = +card.dataset.max;
      const cur = pendingTarget && pendingTarget.id === card.dataset.climate ? pendingTarget.value : +card.dataset.target;
      const value = clamp(Math.round((cur + step * +t.dataset.tstep) / step) * step, min, max);
      pendingTarget = { id: card.dataset.climate, value };
      $(".thermo-target .t", card).innerHTML = `<small>Target</small>${value.toFixed(1)}°`;
      busyUntil = Date.now() + 5000;
      clearTimeout(targetTimer);
      targetTimer = setTimeout(() => {
        const p = pendingTarget; pendingTarget = null;
        act({ kind: "climate_target", entity: p.id, value: p.value }, `Target ${p.value.toFixed(1)}°`);
      }, 800);
    }
  });
  home.addEventListener("keydown", (ev) => {
    if ((ev.key === "Enter" || ev.key === " ") && ev.target.matches("[data-light]")) { ev.preventDefault(); ev.target.click(); }
  });
  home.addEventListener("input", (ev) => {
    const r = ev.target.closest("[data-dim]");
    if (!r) return;
    busyUntil = Date.now() + 6000;
    $(".pct", r.closest("[data-light]")).textContent = r.value + "%";
  });
  home.addEventListener("change", (ev) => {
    const r = ev.target.closest("[data-dim]");
    if (r) act({ kind: "light_brightness", entity: r.dataset.dim, value: +r.value });
  });
  ["pointerdown", "touchstart"].forEach((t) => home.addEventListener(t, (ev) => { if (ev.target.closest("[data-dim]")) busyUntil = Date.now() + 8000; }, { passive: true }));

  // tab bar
  $$(".tabs [data-go]").forEach((b) => b.addEventListener("click", () => {
    $(`[data-tab="${b.dataset.go}"]`).scrollIntoView({ block: "start" });
  }));
  const io = new IntersectionObserver((entries) => {
    entries.forEach((e) => {
      if (e.isIntersecting) $$(".tabs [data-go]").forEach((b) => b.classList.toggle("active", b.dataset.go === e.target.dataset.tab));
    });
  }, { rootMargin: "-35% 0px -60% 0px" });
  $$("[data-tab]").forEach((s) => io.observe(s));
  $$(".tabs .ti").forEach((s) => { s.innerHTML = icon(s.dataset.icon); });
}

function start() {
  bind();
  tick();
  setInterval(tick, 1000);
  refresh();
  setInterval(() => { if (document.visibilityState === "visible") refresh(); }, POLL_MS);
  document.addEventListener("visibilitychange", () => { if (document.visibilityState === "visible") refresh(); });
  if ("serviceWorker" in navigator) navigator.serviceWorker.register("/sw.js").catch(() => {});
}

document.addEventListener("DOMContentLoaded", start);
