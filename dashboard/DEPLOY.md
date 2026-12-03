# Deploying the dashboard on xhomelab

This guide is written for **Claude running on the server** (`claude remote-control` over SSH), working together with the owner. Follow it top to bottom and tick each step.

## Ground rules

- **Never print, log, commit or repeat a secret** (tokens, passwords, app passwords). Don't `cat` the `.env` file. Don't paste secrets into chat. The owner types each secret into `.env` with `nano`.
- `.env` is mode `600` and git-ignored. Check with `git status` before every commit that it never shows up.
- The dashboard is **tailnet only**: it publishes on `127.0.0.1:8090` and is exposed through `tailscale serve`. Never publish it on `0.0.0.0` and never use Tailscale Funnel.
- Ask before anything that restarts other services. Nothing in this guide needs to.

## 0. Preconditions

```bash
df -h /
```
The owner has decided to **install even though the SSD is tight** (95 % full on 2026-12-01 because of the Google Takeout zips). The finished image is about 215 MB; the build briefly needs roughly 500 MB more for the base image layers and pip, and step 4 frees the build cache right after. Just tell the owner the free space before and after. Only stop if less than **600 MB** is free, because a full root disk can break Pi-hole, Docker and the backup.

If space is short, these are safe to free without asking (they only remove unused build data):
```bash
docker builder prune -f
docker image prune -f
```
Anything else (Takeout zips, logs, other images) only with the owner's OK.

```bash
docker network ls --format '{{.Name}}' | grep -E '^(pihole|qbittorrent|radicale)_default$'
```
All three networks must exist. If one is missing, remove that network from `docker-compose.yml` and leave the matching URL empty in `.env`.

```bash
docker exec pihole pihole -v
```
The Pi-hole panel needs **Pi-hole v6** (it uses the `/api` with app passwords). On v5, leave `PIHOLE_URL` empty.

## 1. Get the code

Clone into `~/Projects` so the nightly restic backup also covers `.env`, which the backup already includes:

```bash
mkdir -p ~/Projects && cd ~/Projects && git clone https://github.com/bencemagyarics/xhomelab.git && cd xhomelab/dashboard
```

If it's already cloned:
```bash
cd ~/Projects/xhomelab && git pull && cd dashboard
```

## 2. Host status timer + backup hook

These give the dashboard container status, Tailscale devices, pending updates and the last backup result, so the container never needs the Docker or Tailscale socket.

```bash
sudo install -m 755 host/xhomelab-dashboard-status /usr/local/sbin/
sudo install -m 755 host/xhomelab-dashboard-backup-result /usr/local/sbin/
sudo install -m 644 host/xhomelab-dashboard-status.service host/xhomelab-dashboard-status.timer /etc/systemd/system/
sudo install -d -m 755 /var/lib/xhomelab-dashboard
sudo systemctl daemon-reload && sudo systemctl enable --now xhomelab-dashboard-status.timer
sudo systemctl start xhomelab-dashboard-status.service
python3 -m json.tool /var/lib/xhomelab-dashboard/host.json | head -30
```
Check that the containers and the 3 tailnet devices are listed, and that no IP addresses or tailnet names appear.

**Backup hook:** open the backup script in `/usr/local/sbin/` (the one run by `homelab-backup.timer`). Where it already decides the ntfy message, add **one** call to the helper with the matching result:

| Existing outcome | Call |
|---|---|
| ✅ success | `xhomelab-dashboard-backup-result ok "$SNAPSHOT" "$ADDED" "$SECONDS"` |
| ⚠️ warnings (retried errors) | `xhomelab-dashboard-backup-result warning ...` |
| ⚠️ PARTIAL (snapshot saved, forget/prune/check failed) | `xhomelab-dashboard-backup-result partial ...` |
| 🚨 failed | `xhomelab-dashboard-backup-result failed ...` |

Use whatever variables the script already has for the snapshot id and added size. Pass empty strings if there are none. The call must never make the backup itself fail: append `|| true`. Show the owner the diff before saving. Then seed the file **from the most recent real run**, taken from `~/Desktop/Claude/backuperror.md` or `journalctl -u homelab-backup.service`, not from invented values.

## 3. `.env`

```bash
cp .env.example .env && chmod 600 .env
```
Fill in the non-secret values yourself (optionally `LINK_*` quick links, e.g. `LINK_NAVIDROME=https://xhomelab.<tailnet>.ts.net:4533`): `TZ=Europe/Bratislava`, the URLs (keep the defaults unless a check below says otherwise), and `WEATHER_LAT` / `WEATHER_LON` rounded to 2 decimals (ask the owner for the town). Then guide the owner to create each credential and type it into `nano .env` themselves:

| Variable | How the owner creates it |
|---|---|
| `HA_TOKEN` | Home Assistant → profile (bottom left) → **Security** → **Long-lived access tokens** → Create, name it `dashboard`. |
| `PIHOLE_PASSWORD` | Pi-hole → Settings → **Web interface / API** → switch to Expert → **Configure app password**. Use the app password, not the login password. |
| `QBIT_USER` / `QBIT_PASSWORD` | The qBittorrent Web UI login. |
| `RADICALE_USER` / `RADICALE_PASSWORD` | The owner's Radicale login (needed to read their calendars). |

Checks that might change a URL:
- qBittorrent's port **inside** its container: `docker exec qbittorrent printenv WEBUI_PORT` (default 8081). Update `QBIT_URL` if it differs.
- Pi-hole's web server inside its container listens on 80 (`PIHOLE_URL=http://pihole:80`).

## 4. Build and start

```bash
docker compose up -d --build
docker builder prune -f
df -h /
docker compose ps
curl -s http://127.0.0.1:8090/healthz
curl -s http://127.0.0.1:8090/api/state | python3 -c "import json,sys; d=json.load(sys.stdin); [print(k, v['status'], v.get('error','')) for k,v in d['sources'].items()]"
```
Every source should say `ok`. Common fixes:

| Shows | Fix |
|---|---|
| `server … unreachable` | UFW must allow the Docker subnet to reach Glances on `61208`. It already allows `172.16.0.0/12`. Check that Glances runs in web server mode: `systemctl status glances`. |
| `home … login rejected (401)` | `HA_TOKEN` wrong or expired. Create a new one. |
| `pihole … login rejected` | Use the **app** password, and make sure it's Pi-hole v6. |
| `qbit … login rejected` | Check the username and password. Too many failed logins make qBittorrent ban the IP for a while. |
| `calendar … HTTP 404` | `RADICALE_USER` must match the first path segment of the calendar URLs. |
| `host … not installed` | Step 2: the timer hasn't run, or `/var/lib/xhomelab-dashboard` is empty. |

## 5. Publish on the tailnet

```bash
sudo tailscale serve status
sudo tailscale serve --bg --https=8443 http://127.0.0.1:8090
sudo tailscale serve status
```
Ports 443 (Vaultwarden), 5232 (Radicale) and 4533 (Navidrome) are already taken. Use 8443, or another free port if `serve status` shows 8443 in use.

On the **Pixel**: open `https://xhomelab.<tailnet>.ts.net:8443` in Chrome, then menu → **Add to home screen → Install**. The dashboard then opens full-screen like an app.

## 6. Test the controls with the owner

On the phone: toggle one light, dim it, press **All off**, change the thermostat target by one step and back, and start the vacuum, then send it to the dock. Each action should show a toast and update within a few seconds.

## 7. Update the inventory

Update `~/Desktop/Claude/SERVER.md` and the `diagram.md` inventory:
- **Docker containers:** add `dashboard`, `xhomelab-dashboard:local`, `127.0.0.1:8090`, network `dashboard_default` (+ pihole/qbittorrent/radicale networks), volume `/var/lib/xhomelab-dashboard:/state:ro`.
- **Compose projects:** add `~/Projects/xhomelab/dashboard`, read-only, non-root, all capabilities dropped.
- **Services and ports:** add `127.0.0.1:8090`, tailnet only via `tailscale serve` HTTPS `:8443`.
- **Tailscale Serve:** add `:8443 → dashboard`.
- **Scheduled jobs:** add `xhomelab-dashboard-status.timer` (every minute), and the backup script now writes `/var/lib/xhomelab-dashboard/backup.json`.

Then the owner can ask the cloud session to update the network diagram.

## Updating later

```bash
cd ~/Projects/xhomelab && git pull && cd dashboard && docker compose up -d --build && docker builder prune -f && docker image prune -f
```

## Removing it

```bash
sudo tailscale serve --https=8443 off
cd ~/Projects/xhomelab/dashboard && docker compose down --rmi local
sudo systemctl disable --now xhomelab-dashboard-status.timer
```
Then remove the backup hook line, and revoke the HA token and the Pi-hole app password.
