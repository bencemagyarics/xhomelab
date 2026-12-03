# xhomelab dashboard

A small, phone-first dashboard for the xhomelab server: server health, smart home controls, service stats, and the day ahead, all on one dark screen in the style of the network diagram.

It is a single FastAPI app with a plain HTML/CSS/JS front end (no build step). It installs on the phone as a PWA.

<p>
<img src="../docs/dashboard/phone-server.png" alt="Server section" width="180">
<img src="../docs/dashboard/phone-home.png" alt="Home section" width="180">
<img src="../docs/dashboard/phone-services.png" alt="Services section" width="180">
<img src="../docs/dashboard/phone-day.png" alt="Day section" width="180">
</p>

<sub>Demo data. Desktop layout: [`docs/dashboard/desktop.png`](../docs/dashboard/desktop.png).</sub>

## What it shows

| Section | Contents | Source |
|---|---|---|
| **Server** | CPU (with a 5-minute sparkline), RAM, SSD and RAID usage, temperature, load, network, uptime, pending updates, reboot needed | Glances API, host status timer |
| **Home** | Lights (toggle, dim, all off), robot vacuum (start, pause, dock, locate, battery), thermostat (current temperature, target up/down in Home Assistant's step) | Home Assistant |
| **Services** | Container status, Pi-hole (queries, blocked %, clients), qBittorrent (speeds, active downloads), Tailscale devices online, last backup result; quick links in the footer | Pi-hole v6 API, qBittorrent API, host status timer |
| **Day** | Weather with a 6-day forecast, today's and tomorrow's calendar events | Open-Meteo, Radicale (CalDAV) |

Navidrome appears as a container in **Services** (running / healthy), plus an optional quick link. There is no now-playing card: the Subsonic API can't control playback in another app, so it was left out.

Each source is optional. If a URL or credential is missing, its card shows "not configured", and the rest of the page keeps working.

## Architecture

```
Pixel (PWA) ──tailnet──▶ tailscale serve :8443 ──▶ 127.0.0.1:8090  dashboard container
                                                        │
          Glances, Home Assistant ◀── host.docker.internal
          pihole, qbittorrent, radicale ◀── their Docker networks
          /var/lib/xhomelab-dashboard (read-only) ◀── host status timer (root, every minute)
```

- The browser polls `/api/state` every 5 seconds while the page is visible. The server caches each source with its own TTL (from 3 s for CPU up to 15 min for weather), so the upstream services are not hammered.
- Container status, Tailscale devices, pending updates and the last backup come from a JSON file written by a small root systemd timer on the host. The container **never** gets the Docker socket or Tailscale socket.

## Security

- **Tailnet only.** The container listens on `127.0.0.1:8090`; only `tailscale serve` exposes it. No ports on the LAN, no Funnel.
- **Secrets stay on the server** in `.env` (mode 600, git-ignored). The browser never sees a token or password.
- **Allow-listed controls.** The only actions are light toggle/brightness/all off, vacuum start/pause/dock/locate and thermostat target. Each one is checked against Home Assistant's current entities and limits before it is sent. Nothing else in Home Assistant can be called.
- POST requests need a JSON body, the `X-Dashboard: 1` header and a matching `Origin`, which blocks cross-site requests.
- Error messages are sanitized so upstream URLs and tokens never reach the page.
- Strict Content-Security-Policy (no inline scripts or styles, no third-party hosts). Fonts and icons are self-hosted.
- The container is read-only, runs as an unprivileged user (uid 10001), drops all capabilities, has `no-new-privileges`, and is limited to 160 MB RAM and 100 processes.

## Try the demo

Demo mode uses built-in sample data; the controls change it in memory.

```bash
cd dashboard && python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
```

```bash
cd dashboard/app && DEMO=1 ../.venv/bin/uvicorn main:app --port 8090
```

Then open http://127.0.0.1:8090.

## Tests

```bash
cd dashboard && .venv/bin/pip install pytest && .venv/bin/python -m pytest -q tests
```

The tests run every source parser against fake versions of the upstream APIs (no network), and check that disallowed actions are refused and that no secrets appear in URLs or error messages.

## Deploy

See [DEPLOY.md](DEPLOY.md). It is written as a step-by-step guide for Claude running on the server together with the owner.

## Files

```
app/main.py          routes, security headers, CSP
app/sources.py       one fetcher per service + Home Assistant actions
app/demo.py          sample data for DEMO=1
app/config.py        settings from environment variables
app/static/          page, styles, script, PWA manifest, service worker, fonts, icons
host/                status script + systemd timer, backup result helper
.env.example         every setting, no secrets
```

Fonts: Fira Sans and Fira Code, SIL Open Font License (see `app/static/fonts/OFL.txt`).
