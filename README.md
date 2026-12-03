# XHOMELAB

A small home server that runs DNS and ad blocking for the whole home network, a smart home, a password manager, contacts and calendars, music streaming, a file share, a torrent client and its own phone dashboard. All of it fits on one second-hand mini PC in a self-built 10" rack.

![XHOMELAB home network diagram](docs/xhomelab-diagram.png)

<sub>Full-resolution image: [`docs/xhomelab-diagram.png`](docs/xhomelab-diagram.png) · interactive version (download and open in a browser): [`docs/diagram.html`](docs/diagram.html)</sub>

---

## At a glance

| | |
|---|---|
| **Machine** | HP EliteDesk 705 G2 Mini: AMD PRO A8-8600B (4 cores), 8 GB RAM, 120 GB SATA SSD |
| **OS** | Ubuntu 26.10 with an XFCE desktop over xrdp |
| **Internet** | GPON fibre, 1 Gbit/s: ONT (bridge), then the ISP's Huawei router, then a D-Link DGS-108G switch, then the server |
| **LAN** | `192.168.100.0/24`, server on `.20` (DHCP reservation) |
| **Workloads** | Docker only: no VMs, no Proxmox |
| **Remote access** | Tailscale. The server is an exit node and a subnet router for the LAN |
| **Open to the internet** | Nothing. No port forwards, no DMZ, UPnP off, no reverse proxy or tunnel |
| **Backups** | restic, encrypted, every night to Google Drive, with push alerts to the phone. **Failing since 2 Dec: the Google account is out of storage** |

## What runs on it

### In Docker

| Service | What it does | How it is reached |
|---|---|---|
| **Pi-hole** | DNS and ad blocking for every device at home and on the tailnet, over IPv4 and IPv6. It also has Czech/Slovak blocklists and local names (`router.lan`, `xhomelab.lan`) | `:53` DNS, `:8080` web UI |
| **Home Assistant** | Smart home: 8 Yeelight ceiling lights and a Roborock vacuum (through the official Xiaomi Home integration), an AVATTO thermostat (through Tuya), and server stats from System Monitor shown in a phone widget | `:8123`, host network |
| **qBittorrent** | Torrent client. Downloads go straight to the Samba share | `:8081` web UI, `:6881` peers |
| **Vaultwarden** | Self-hosted Bitwarden server for passwords | **Tailnet only**: HTTPS through `tailscale serve` on :443 |
| **Radicale** | Contacts and calendars (CardDAV/CalDAV) | **Tailnet only**: HTTPS through `tailscale serve` on :5232 |
| **Navidrome** *(test)* | Music streaming (Subsonic API, Substreamer app on the phone). New albums are sorted into the library automatically with beets every 15 minutes, from a drop folder or qBittorrent's `music` category. It runs on a small test library until the RAID drives are in | **Tailnet only**: HTTPS through `tailscale serve` on :4533 |
| **Dashboard** | Phone-first status page and remote: server health, containers, Tailscale devices, updates, last backup, Pi-hole, qBittorrent, calendar and weather; switches and dims the lights, sets the thermostat and runs the vacuum through Home Assistant. Code in [`dashboard/`](dashboard/) | **Tailnet only**: HTTPS through `tailscale serve` on :8443, installed on the Pixel as an app |

Each compose project gets its own `/24` from a pinned pool (`172.20.0.0/16`), so the container addresses never move.

### On the host

- **Samba**: the `Shared` folder. You must log in (no guest access), and anonymous users can't list shares. It works from the Windows PC and, over Tailscale, from the laptop.
- **Tailscale**: exit node, subnet router for `192.168.100.0/24`, Pi-hole as tailnet DNS, MagicDNS, and Serve for the private apps (Vaultwarden, Radicale, Navidrome, the dashboard).
- **OpenSSH** and **xrdp** for administration.
- **Glances**: a stats API for a desktop widget on the laptop and for the dashboard.
- **Dashboard status timer**: every minute, a small root job writes container states, Tailscale device names and pending updates to a JSON file for the dashboard, so the dashboard never needs the Docker or Tailscale socket.
- **restic + rclone**: the nightly backup job.

## Devices

| Device | Address | Notes |
|---|---|---|
| Router (Huawei HG8245B7N) | `.1` | DHCP, NAT, Wi-Fi |
| **xhomelab** | `.20` | Server and DNS for everyone |
| AVATTO thermostat | `.21` | Wi-Fi, Tuya |
| Roborock vacuum | `.22` | Wi-Fi, Xiaomi Home |
| 8× Yeelight Ceiling Light Pro | `.23` – `.30` | Wi-Fi, Xiaomi Home |
| Laptop (`loq`, Fedora), phone (`pixel`), guests | `.31` and up | Dynamic. They also reach home over Tailscale |

## Dashboard

A phone-first dashboard for the server, installed on the phone as an app. Tailnet only. Screenshots use demo data.

<table>
<tr>
<td><img src="docs/dashboard/phone-server.png" alt="Server: CPU, RAM, SSD and temperature gauges, CPU graph, network" width="200"></td>
<td><img src="docs/dashboard/phone-home.png" alt="Home: light tiles with dimmers, thermostat" width="200"></td>
<td><img src="docs/dashboard/phone-services.png" alt="Services: containers, Pi-hole, qBittorrent" width="200"></td>
<td><img src="docs/dashboard/phone-day.png" alt="Day: weather forecast and calendar" width="200"></td>
</tr>
<tr align="center"><td>Server</td><td>Home</td><td>Services</td><td>Day</td></tr>
</table>

On a computer it spreads into columns: [desktop screenshot](docs/dashboard/desktop.png). Code, security notes and setup guide: [`dashboard/`](dashboard/).

---

## What we've done

The project started as a box running Pi-hole and grew into a documented, locked-down home server. Here is the work so far, in order:

### 1. Took inventory (17 Nov)
We collected everything about the server from the machine itself, using read-only commands: hardware, disks, interfaces, Docker networks, listening ports, firewall rules, Tailscale settings and scheduled jobs. That became the source for this README and the diagram.

### 2. Fixed IPv6 DNS (18 Nov)
The router gives the server out as the DNS server over IPv6 too, but the server's firewall was dropping those queries: 55 queries from 7 devices in one day. Devices quietly fell back to IPv4, so nothing looked broken. A UFW rule now allows port 53 on the LAN interface from the home IPv6 prefix only, so Pi-hole now answers over IPv4 and IPv6.

### 3. Redesigned the IP plan (21–22 Nov)
The goal was a tidy layout: the server on `.20`, all smart-home devices together on `.21`–`.30`, and everything else dynamic from `.31` up. Along the way we found two limits of the router:
- it allows at most **16 DHCP reservations** (the 17th was rejected), so the plan to fill the range with dummy reservations was dropped;
- it **ignores reservations outside the DHCP pool**, so the pool became `.20`–`.254` and every reservation sits inside it.

The result is 11 reservations (server, thermostat, vacuum and 8 lights). After restarting every device, we checked them all against their MAC addresses, and nothing was left on the old addresses.

### 4. Moved the smart home to Home Assistant
The lights and the vacuum are added through the official **Xiaomi Home** integration, and the thermostat through **Tuya**. The built-in **System Monitor** integration tracks disk, RAM, CPU temperature and network traffic, and these stats appear in a widget on the phone's home screen.

### 5. Added private apps the right way
**Vaultwarden** and **Radicale** only listen on `127.0.0.1`. The only way in is through `tailscale serve` with real HTTPS certificates, so they are reachable only from devices on the tailnet and never from the LAN or the internet. Vaultwarden has its admin panel disabled and sign-ups closed. Radicale uses bcrypt passwords and runs in a read-only container with almost every Linux capability dropped.

### 6. Set up reliable backups (22–30 Nov)
**restic** makes encrypted, deduplicated snapshots every night at 03:30 and sends them to Google Drive through rclone. It keeps 7 daily, 4 weekly and 6 monthly snapshots, and every Sunday it checks 10 % of the data. The backup covers the system config, Tailscale state, every container's data (with a consistent Vaultwarden database export and a Pi-hole teleporter export), documents, projects, pictures and the backup scripts themselves.

After every run, a short push notification goes to the phone through ntfy: ✅ success, ⚠️ warnings, 🚨 failure. The full details are written to a Markdown report on the server. The error report was fixed and confirmed working on a real run that ended with warnings.

### 7. Hardened security (29–30 Nov)
- Changed the Pi-hole password, and the Samba and router passwords. All of them are stored in the password manager.
- Hardened Samba: login only, no guest access, no anonymous share listing.
- Checked the firewall: UFW denies incoming traffic by default and only lets in private IPv4 ranges and the tailnet. IPv6 from the internet is blocked entirely.
- Checked the router: no port forwards, no DMZ host, no PCP mappings, and UPnP is **off**. This matters because Docker's IPv4 ports bypass UFW, so a single port forward would expose them. With none in place, **nothing on this server is reachable from the internet**.

### 8. Drew the diagram
The full network on one page: fibre, ONT, router, switch and server; every container with its ports and network; the tailnet and its settings; the smart home; backups; what is exposed (nothing); and the complete IP plan.

### 9. Built a dashboard (3 Dec)
A custom, phone-first dashboard in the same dark style as the diagram, installed on the Pixel as a home-screen app. It shows the server, containers, tailnet, Pi-hole, qBittorrent, the last backup, the calendar and the weather, and controls the lights, thermostat and vacuum. It is tailnet only, keeps every secret in a `.env` on the server, only allows a short list of smart-home actions, and runs in a read-only, non-root container. Details: [`dashboard/README.md`](dashboard/README.md).

Installing it also made backup failures visible: the backup script now logs restic's real error, which showed that the nightly runs since 2 December fail because the Google account's storage is full.

---

## Security model

```
Internet ──✗── router NAT (no forwards, no DMZ, UPnP off)
                 │
                 └── LAN 192.168.100.0/24 ── UFW: private IPv4 + tailnet only
                                               IPv6: tailnet + DNS from the home prefix

Tailnet ──✓── everything on xhomelab + the whole LAN (subnet router)
              Vaultwarden, Radicale, Navidrome, dashboard: tailnet only, HTTPS via tailscale serve
```

## Roadmap

- [ ] **Fix backups**: free space in the Google account (or move the restic repository to a dedicated backup target)
- [ ] **Immich** (to replace Google Photos) on **2× 1 TB Seagate BarraCuda in RAID1 (btrfs)**: two free drives rescued from old PCs. Drive 1 is tested, wiped and ready; drive 2 is still being checked; the powered USB adapter is on its way. The Google Takeout export (2 zips, about 69 GB) is already downloaded on the server, ready for the import with immich-go.
- [ ] **Second backup copy** on a USB disk
- [ ] **Photos off-site**: once Immich runs, photos also go to Proton Drive (rclone sync). The encrypted restic backup to Google Drive stays.

---

<sub>Last updated 3 December 2026.</sub>
