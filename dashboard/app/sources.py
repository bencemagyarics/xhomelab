"""Data sources. Each fetch_* returns plain dicts for the frontend.

Rules for every source:
- Never put a secret, token or full upstream URL into returned data or error
  text (upstream URLs can carry tokens, e.g. the Subsonic API).
- Errors are reduced to a short, generic reason.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import re
import secrets
import time
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import httpx

import config

TIMEOUT = httpx.Timeout(5.0, connect=3.0)
client: httpx.AsyncClient | None = None


def get_client() -> httpx.AsyncClient:
    global client
    if client is None:
        client = httpx.AsyncClient(timeout=TIMEOUT, follow_redirects=False,
                                   headers={"User-Agent": "xhomelab-dashboard"})
    return client


class SourceError(Exception):
    """An error whose message is safe to show on the dashboard."""


def safe_reason(exc: BaseException) -> str:
    if isinstance(exc, SourceError):
        return str(exc)
    if isinstance(exc, httpx.TimeoutException):
        return "timed out"
    if isinstance(exc, httpx.ConnectError):
        return "unreachable"
    if isinstance(exc, httpx.HTTPStatusError):
        code = exc.response.status_code
        if code in (401, 403):
            return f"login rejected ({code})"
        return f"HTTP {code}"
    if isinstance(exc, httpx.HTTPError):
        return "connection error"
    if isinstance(exc, (ValueError, KeyError, TypeError, ET.ParseError)):
        return "unexpected response"
    return "error"


def tz() -> ZoneInfo:
    try:
        return ZoneInfo(config.TIMEZONE)
    except Exception:
        return ZoneInfo("UTC")


# --------------------------------------------------------------------------
# Glances (server health)
# --------------------------------------------------------------------------

_glances_api: str | None = None  # "4" or "3", detected once
_net_prev: dict[str, tuple[float, int, int]] = {}

SKIP_IFACE = re.compile(r"^(lo|docker|br-|veth|tailscale|virbr|wg)")
SKIP_FS = re.compile(r"^(/boot|/snap|/run|/var/snap|/sys|/proc|/dev)")


async def _glances(path: str):
    global _glances_api
    c = get_client()
    versions = [_glances_api] if _glances_api else ["4", "3"]
    last: Exception | None = None
    for v in versions:
        try:
            r = await c.get(f"{config.GLANCES_URL}/api/{v}/{path}")
            r.raise_for_status()
            _glances_api = v
            return r.json()
        except httpx.HTTPStatusError as e:
            last = e
            if e.response.status_code != 404:
                raise
    raise last or SourceError("no Glances API")


def _uptime_seconds(raw) -> int | None:
    if isinstance(raw, (int, float)):
        return int(raw)
    if isinstance(raw, str):
        days = 0
        m = re.match(r"\s*(\d+)\s+days?,\s*(.*)", raw)
        rest = raw
        if m:
            days, rest = int(m.group(1)), m.group(2)
        parts = rest.strip().split(":")
        try:
            h, mi, s = (int(float(p)) for p in (parts + ["0", "0"])[:3])
        except ValueError:
            return None
        return days * 86400 + h * 3600 + mi * 60 + s
    return None


async def fetch_server() -> dict:
    if not config.GLANCES_URL:
        raise SourceError("not configured")
    cpu, mem, load, fs, sensors, uptime, net, ql = await asyncio.gather(
        _glances("cpu"), _glances("mem"), _glances("load"), _glances("fs"),
        _glances("sensors"), _glances("uptime"), _glances("network"),
        _glances("quicklook"), return_exceptions=True)
    for part in (cpu, mem):
        if isinstance(part, Exception):
            raise part

    disks = []
    if isinstance(fs, list):
        for d in fs:
            mnt = d.get("mnt_point", "")
            if SKIP_FS.match(mnt) and mnt != "/":
                continue
            size = d.get("size") or 0
            if size < 1e9:
                continue
            disks.append({
                "name": "System SSD" if mnt == "/" else mnt,
                "mount": mnt,
                "size": size,
                "used": d.get("used") or 0,
                "percent": round(d.get("percent") or 0, 1),
                "fs": d.get("fs_type", ""),
            })
        disks.sort(key=lambda d: (d["mount"] != "/", d["mount"]))

    temp = None
    if isinstance(sensors, list):
        temps = [s for s in sensors if str(s.get("type", "")).startswith("temperature")
                 and isinstance(s.get("value"), (int, float))]
        pref = [s for s in temps if re.search(r"tctl|package|k10temp|cpu", str(s.get("label", "")), re.I)]
        pick = pref or temps
        if pick:
            temp = round(max(s["value"] for s in pick), 1)

    net_rx = net_tx = None
    if isinstance(net, list):
        best = None
        for n in net:
            name = n.get("interface_name", "")
            if SKIP_IFACE.match(name):
                continue
            if "bytes_recv_rate_per_sec" in n:  # Glances 4
                rx, tx = n.get("bytes_recv_rate_per_sec") or 0, n.get("bytes_sent_rate_per_sec") or 0
            else:  # Glances 3: rx/tx bytes since last update
                dt = n.get("time_since_update") or 1
                rx, tx = (n.get("rx") or 0) / dt, (n.get("tx") or 0) / dt
            if best is None or name.startswith(("en", "eth")):
                best = (rx, tx)
                if name.startswith(("en", "eth")):
                    break
        if best:
            net_rx, net_tx = round(best[0]), round(best[1])

    return {
        "cpu": round(cpu.get("total", 0), 1),
        "cpu_name": ql.get("cpu_name") if isinstance(ql, dict) else None,
        "mem": round(mem.get("percent", 0), 1),
        "mem_used": mem.get("used"),
        "mem_total": mem.get("total"),
        "load": [load.get("min1"), load.get("min5"), load.get("min15")] if isinstance(load, dict) else None,
        "cores": load.get("cpucore") if isinstance(load, dict) else None,
        "temp": temp,
        "uptime": _uptime_seconds(uptime) if not isinstance(uptime, Exception) else None,
        "net_rx": net_rx,
        "net_tx": net_tx,
        "disks": disks,
    }


# --------------------------------------------------------------------------
# Home Assistant (lights, vacuum, thermostat) + allow-listed actions
# --------------------------------------------------------------------------

CONTROL_DOMAINS = ("light", "vacuum", "climate")
ENTITY_RE = re.compile(r"^(light|vacuum|climate)\.[a-z0-9_]+$")
VACUUM_CMDS = {"start", "pause", "return_to_base", "locate"}


def _ha_headers() -> dict:
    return {"Authorization": f"Bearer {config.HA_TOKEN}"}


async def _ha_states() -> list[dict]:
    r = await get_client().get(f"{config.HA_URL}/api/states", headers=_ha_headers())
    r.raise_for_status()
    return r.json()


def _name(s: dict) -> str:
    return s.get("attributes", {}).get("friendly_name") or s["entity_id"].split(".", 1)[1].replace("_", " ")


async def fetch_home() -> dict:
    if not (config.HA_URL and config.HA_TOKEN):
        raise SourceError("not configured")
    states = await _ha_states()
    by_id = {s["entity_id"]: s for s in states}
    lights, vacuums, climates = [], [], []
    for s in states:
        eid = s["entity_id"]
        if eid in config.HA_HIDE:
            continue
        domain = eid.split(".", 1)[0]
        a = s.get("attributes", {})
        if domain == "light":
            if a.get("entity_id"):  # a light group; its members are listed anyway
                continue
            modes = a.get("supported_color_modes") or []
            bri = a.get("brightness")
            lights.append({
                "id": eid, "name": _name(s), "on": s["state"] == "on",
                "available": s["state"] not in ("unavailable", "unknown"),
                "brightness": round(bri / 255 * 100) if isinstance(bri, (int, float)) else None,
                "dimmable": any(m != "onoff" for m in modes) if modes else bri is not None,
            })
        elif domain == "vacuum":
            battery = a.get("battery_level")
            if battery is None:
                obj = eid.split(".", 1)[1]
                for cand in (f"sensor.{obj}_battery", f"sensor.{obj}_battery_level"):
                    if cand in by_id:
                        try:
                            battery = round(float(by_id[cand]["state"]))
                        except ValueError:
                            pass
                        break
            vacuums.append({"id": eid, "name": _name(s), "state": s["state"],
                            "status": a.get("status"), "battery": battery,
                            "available": s["state"] not in ("unavailable", "unknown")})
        elif domain == "climate":
            climates.append({
                "id": eid, "name": _name(s), "mode": s["state"],
                "action": a.get("hvac_action"),
                "current": a.get("current_temperature"), "target": a.get("temperature"),
                "min": a.get("min_temp", 5), "max": a.get("max_temp", 30),
                "step": a.get("target_temp_step") or 0.5,
                "available": s["state"] not in ("unavailable", "unknown"),
            })
    lights.sort(key=lambda l: l["name"].lower())
    return {"lights": lights, "vacuums": vacuums, "climates": climates}


async def ha_action(action: dict) -> None:
    """Run one allow-listed Home Assistant action. Raises SourceError when refused."""
    if not (config.HA_URL and config.HA_TOKEN):
        raise SourceError("Home Assistant not configured")
    kind = action.get("kind")
    states = {s["entity_id"]: s for s in await _ha_states()}

    def check(eid, domain):
        if not isinstance(eid, str) or not ENTITY_RE.match(eid) or not eid.startswith(domain + "."):
            raise SourceError("invalid entity")
        if eid not in states or eid in config.HA_HIDE:
            raise SourceError("unknown entity")
        return states[eid]

    if kind == "light_toggle":
        check(action.get("entity"), "light")
        await _ha_call("light", "toggle", {"entity_id": action["entity"]})
    elif kind == "light_brightness":
        check(action.get("entity"), "light")
        pct = action.get("value")
        if not isinstance(pct, (int, float)) or not 1 <= pct <= 100:
            raise SourceError("brightness must be 1-100")
        await _ha_call("light", "turn_on", {"entity_id": action["entity"], "brightness_pct": round(pct)})
    elif kind == "lights_off":
        on = [e for e, s in states.items() if e.startswith("light.") and s["state"] == "on"
              and e not in config.HA_HIDE and not s.get("attributes", {}).get("entity_id")]
        if on:
            await _ha_call("light", "turn_off", {"entity_id": on})
    elif kind == "vacuum":
        check(action.get("entity"), "vacuum")
        cmd = action.get("command")
        if cmd not in VACUUM_CMDS:
            raise SourceError("command not allowed")
        await _ha_call("vacuum", cmd, {"entity_id": action["entity"]})
    elif kind == "climate_target":
        s = check(action.get("entity"), "climate")
        a = s.get("attributes", {})
        t = action.get("value")
        lo, hi = a.get("min_temp", 5), a.get("max_temp", 30)
        if not isinstance(t, (int, float)) or not lo <= t <= hi:
            raise SourceError(f"target must be {lo}-{hi}")
        await _ha_call("climate", "set_temperature", {"entity_id": action["entity"], "temperature": t})
    else:
        raise SourceError("action not allowed")


async def _ha_call(domain: str, service: str, data: dict) -> None:
    r = await get_client().post(f"{config.HA_URL}/api/services/{domain}/{service}",
                                headers=_ha_headers(), json=data)
    r.raise_for_status()


# --------------------------------------------------------------------------
# Pi-hole v6
# --------------------------------------------------------------------------

_pihole_sid: str | None = None


async def _pihole_auth() -> str:
    global _pihole_sid
    r = await get_client().post(f"{config.PIHOLE_URL}/api/auth", json={"password": config.PIHOLE_PASSWORD})
    if r.status_code in (400, 401):
        raise SourceError("login rejected")
    r.raise_for_status()
    sess = r.json().get("session", {})
    if not sess.get("valid"):
        raise SourceError("login rejected")
    _pihole_sid = sess.get("sid") or ""
    return _pihole_sid


async def _pihole_get(path: str):
    sid = _pihole_sid if _pihole_sid is not None else await _pihole_auth()
    for attempt in (0, 1):
        r = await get_client().get(f"{config.PIHOLE_URL}/api/{path}", headers={"X-FTL-SID": sid} if sid else {})
        if r.status_code == 401 and attempt == 0:
            sid = await _pihole_auth()
            continue
        r.raise_for_status()
        return r.json()


async def fetch_pihole() -> dict:
    if not config.PIHOLE_URL:
        raise SourceError("not configured")
    summary, blocking = await asyncio.gather(_pihole_get("stats/summary"), _pihole_get("dns/blocking"),
                                             return_exceptions=True)
    if isinstance(summary, Exception):
        raise summary
    q = summary.get("queries", {})
    return {
        "queries": q.get("total"),
        "blocked": q.get("blocked"),
        "percent": round(q.get("percent_blocked") or 0, 1),
        "cached": q.get("cached"),
        "clients": summary.get("clients", {}).get("active"),
        "domains": summary.get("gravity", {}).get("domains_being_blocked"),
        "gravity_updated": summary.get("gravity", {}).get("last_update"),
        "blocking": blocking.get("blocking") if isinstance(blocking, dict) else None,
    }


# --------------------------------------------------------------------------
# qBittorrent
# --------------------------------------------------------------------------

_qbit_sid: str | None = None  # "" = no login needed (auth bypass for the dashboard's subnet)
DL_STATES = {"downloading", "metaDL", "forcedMetaDL", "forcedDL", "stalledDL", "queuedDL", "checkingDL", "allocating"}
UP_STATES = {"uploading", "stalledUP", "forcedUP", "queuedUP", "checkingUP"}
PAUSED = {"pausedDL", "pausedUP", "stoppedDL", "stoppedUP"}
ERR = {"error", "missingFiles"}


async def _qbit_login() -> None:
    global _qbit_sid
    if not config.QBIT_USER:
        _qbit_sid = ""
        return
    r = await get_client().post(f"{config.QBIT_URL}/api/v2/auth/login",
                                data={"username": config.QBIT_USER, "password": config.QBIT_PASSWORD},
                                headers={"Referer": config.QBIT_URL})
    r.raise_for_status()
    sid = r.cookies.get("SID")
    if not sid:
        raise SourceError("login rejected")
    _qbit_sid = sid


async def _qbit_get(path: str):
    if _qbit_sid is None:
        await _qbit_login()
    for attempt in (0, 1):
        headers = {"Cookie": f"SID={_qbit_sid}"} if _qbit_sid else {}
        r = await get_client().get(f"{config.QBIT_URL}/api/v2/{path}", headers=headers)
        if r.status_code == 403 and attempt == 0:
            await _qbit_login()
            continue
        r.raise_for_status()
        return r.json()


async def fetch_qbit() -> dict:
    if not config.QBIT_URL:
        raise SourceError("not configured")
    info, torrents = await asyncio.gather(_qbit_get("transfer/info"), _qbit_get("torrents/info"))
    counts = {"downloading": 0, "seeding": 0, "paused": 0, "error": 0, "total": len(torrents)}
    active = []
    for t in torrents:
        st = t.get("state", "")
        if st in DL_STATES:
            counts["downloading"] += 1
            active.append({"name": t.get("name", "?"), "progress": round((t.get("progress") or 0) * 100, 1),
                           "speed": t.get("dlspeed") or 0, "eta": t.get("eta"), "size": t.get("size"),
                           "stalled": st in ("stalledDL", "queuedDL", "metaDL")})
        elif st in UP_STATES:
            counts["seeding"] += 1
        elif st in PAUSED:
            counts["paused"] += 1
        elif st in ERR:
            counts["error"] += 1
    active.sort(key=lambda a: (-a["speed"], -a["progress"]))
    return {"down": info.get("dl_info_speed", 0), "up": info.get("up_info_speed", 0),
            "counts": counts, "active": active[:4]}


# --------------------------------------------------------------------------
# Navidrome (Subsonic API)
# --------------------------------------------------------------------------

def _subsonic_params() -> dict:
    salt = secrets.token_hex(6)
    token = hashlib.md5((config.NAVIDROME_PASSWORD + salt).encode()).hexdigest()
    return {"u": config.NAVIDROME_USER, "t": token, "s": salt, "v": "1.16.1",
            "c": "xhomelab-dashboard", "f": "json"}


async def _subsonic(method: str, **params) -> dict:
    r = await get_client().get(f"{config.NAVIDROME_URL}/rest/{method}",
                               params={**_subsonic_params(), **params})
    r.raise_for_status()
    body = r.json().get("subsonic-response", {})
    if body.get("status") != "ok":
        code = body.get("error", {}).get("code")
        raise SourceError("login rejected" if code in (40, 41) else "Navidrome error")
    return body


async def fetch_music() -> dict:
    if not (config.NAVIDROME_URL and config.NAVIDROME_USER):
        raise SourceError("not configured")
    now, scan = await asyncio.gather(_subsonic("getNowPlaying"), _subsonic("getScanStatus"),
                                     return_exceptions=True)
    if isinstance(now, Exception):
        raise now
    entries = now.get("nowPlaying", {}).get("entry", []) or []
    playing = [{
        "title": e.get("title"), "artist": e.get("artist"), "album": e.get("album"),
        "year": e.get("year"), "cover": e.get("coverArt"), "player": e.get("playerName"),
        "minutes_ago": e.get("minutesAgo"), "duration": e.get("duration"),
    } for e in entries]
    songs = scan.get("scanStatus", {}).get("count") if isinstance(scan, dict) else None
    return {"playing": playing, "songs": songs,
            "scanning": scan.get("scanStatus", {}).get("scanning") if isinstance(scan, dict) else None}


COVER_ID = re.compile(r"^[A-Za-z0-9_-]{1,80}$")


async def fetch_cover(cover_id: str) -> tuple[bytes, str]:
    if not COVER_ID.match(cover_id) or not config.NAVIDROME_URL:
        raise SourceError("invalid cover")
    r = await get_client().get(f"{config.NAVIDROME_URL}/rest/getCoverArt",
                               params={**_subsonic_params(), "id": cover_id, "size": "240"})
    r.raise_for_status()
    ctype = r.headers.get("content-type", "")
    if not ctype.startswith("image/"):
        raise SourceError("not an image")
    return r.content, ctype


# --------------------------------------------------------------------------
# Radicale (CalDAV): today's and tomorrow's events
# --------------------------------------------------------------------------

NS = {"d": "DAV:", "c": "urn:ietf:params:xml:ns:caldav", "a": "http://apple.com/ns/ical/"}
_calendars: list[dict] | None = None


def _dav_auth():
    return (config.RADICALE_USER, config.RADICALE_PASSWORD)


async def _discover_calendars() -> list[dict]:
    body = ('<?xml version="1.0"?><d:propfind xmlns:d="DAV:" xmlns:a="http://apple.com/ns/ical/">'
            '<d:prop><d:resourcetype/><d:displayname/><a:calendar-color/></d:prop></d:propfind>')
    r = await get_client().request("PROPFIND", f"{config.RADICALE_URL}/{config.RADICALE_USER}/",
                                   content=body, auth=_dav_auth(),
                                   headers={"Depth": "1", "Content-Type": "application/xml"})
    r.raise_for_status()
    root = ET.fromstring(r.content)
    cals = []
    for resp in root.findall("d:response", NS):
        href = resp.findtext("d:href", namespaces=NS)
        prop = resp.find("d:propstat/d:prop", NS)
        if prop is None or prop.find("d:resourcetype/c:calendar", NS) is None:
            continue
        cals.append({"href": href, "name": prop.findtext("d:displayname", namespaces=NS) or "Calendar",
                     "color": (prop.findtext("a:calendar-color", namespaces=NS) or "")[:7]})
    return cals


def _unfold(text: str) -> list[str]:
    lines: list[str] = []
    for raw in text.replace("\r\n", "\n").split("\n"):
        if raw.startswith((" ", "\t")) and lines:
            lines[-1] += raw[1:]
        else:
            lines.append(raw)
    return lines


def _parse_dt(params: str, value: str, local: ZoneInfo):
    value = value.strip()
    if "VALUE=DATE" in params.upper() or re.fullmatch(r"\d{8}", value):
        return datetime.strptime(value[:8], "%Y%m%d").replace(tzinfo=local), True
    if value.endswith("Z"):
        return datetime.strptime(value, "%Y%m%dT%H%M%SZ").replace(tzinfo=timezone.utc), False
    m = re.search(r"TZID=([^;:]+)", params)
    zone = local
    if m:
        try:
            zone = ZoneInfo(m.group(1).strip('"'))
        except Exception:
            zone = local
    return datetime.strptime(value[:15], "%Y%m%dT%H%M%S").replace(tzinfo=zone), False


def _ical_text(v: str) -> str:
    return v.replace("\\n", " ").replace("\\N", " ").replace("\\,", ",").replace("\\;", ";").replace("\\\\", "\\")


def parse_events(ical: str, local: ZoneInfo) -> list[dict]:
    events, cur = [], None
    for line in _unfold(ical):
        if line == "BEGIN:VEVENT":
            cur = {}
        elif line == "END:VEVENT" and cur is not None:
            if "start" in cur:
                events.append(cur)
            cur = None
        elif cur is not None and ":" in line:
            key, value = line.split(":", 1)
            name, _, params = key.partition(";")
            if name == "SUMMARY":
                cur["title"] = _ical_text(value)[:120]
            elif name in ("DTSTART", "DTEND"):
                dt, all_day = _parse_dt(params, value, local)
                cur["start" if name == "DTSTART" else "end"] = dt
                if name == "DTSTART":
                    cur["all_day"] = all_day
    return events


async def fetch_calendar() -> dict:
    global _calendars
    if not (config.RADICALE_URL and config.RADICALE_USER):
        raise SourceError("not configured")
    local = tz()
    if _calendars is None:
        _calendars = await _discover_calendars()
    today = datetime.now(local).replace(hour=0, minute=0, second=0, microsecond=0)
    start, end = today.astimezone(timezone.utc), (today + timedelta(days=2)).astimezone(timezone.utc)
    fmt = "%Y%m%dT%H%M%SZ"
    query = ('<?xml version="1.0"?><c:calendar-query xmlns:d="DAV:" xmlns:c="urn:ietf:params:xml:ns:caldav">'
             f'<d:prop><c:calendar-data><c:expand start="{start:{fmt}}" end="{end:{fmt}}"/></c:calendar-data></d:prop>'
             '<c:filter><c:comp-filter name="VCALENDAR"><c:comp-filter name="VEVENT">'
             f'<c:time-range start="{start:{fmt}}" end="{end:{fmt}}"/>'
             '</c:comp-filter></c:comp-filter></c:filter></c:calendar-query>')
    events = []
    for cal in _calendars:
        base = config.RADICALE_URL.rstrip("/")
        href = cal["href"] if cal["href"].startswith("/") else "/" + cal["href"]
        r = await get_client().request("REPORT", base + href, content=query, auth=_dav_auth(),
                                       headers={"Depth": "1", "Content-Type": "application/xml"})
        r.raise_for_status()
        root = ET.fromstring(r.content)
        for data in root.iter("{urn:ietf:params:xml:ns:caldav}calendar-data"):
            for ev in parse_events(data.text or "", local):
                s = ev["start"].astimezone(local)
                e = ev.get("end", ev["start"]).astimezone(local)
                if e <= today or s >= today + timedelta(days=2):
                    continue
                events.append({"title": ev.get("title", "(no title)"), "calendar": cal["name"],
                               "color": cal["color"], "all_day": ev.get("all_day", False),
                               "start": s.isoformat(), "end": e.isoformat(),
                               "day": "today" if s.date() <= today.date() else "tomorrow"})
    events.sort(key=lambda e: (e["day"] != "today", not e["all_day"], e["start"]))
    return {"events": events[:12], "calendars": len(_calendars)}


# --------------------------------------------------------------------------
# Weather (Open-Meteo, no key)
# --------------------------------------------------------------------------

def wmo(code: int | None) -> tuple[str, str]:
    """WMO weather code -> (label, icon key)."""
    if code is None:
        return "—", "cloudy"
    table = [
        ((0,), "Clear", "clear"), ((1,), "Mostly clear", "partly"), ((2,), "Partly cloudy", "partly"),
        ((3,), "Overcast", "cloudy"), ((45, 48), "Fog", "fog"),
        ((51, 53, 55, 56, 57), "Drizzle", "drizzle"), ((61, 63, 65, 66, 67, 80, 81, 82), "Rain", "rain"),
        ((71, 73, 75, 77, 85, 86), "Snow", "snow"), ((95, 96, 99), "Thunderstorm", "storm"),
    ]
    for codes, label, icon in table:
        if code in codes:
            return label, icon
    return "—", "cloudy"


async def fetch_weather() -> dict:
    if config.WEATHER_LAT is None or config.WEATHER_LON is None:
        raise SourceError("not configured")
    r = await get_client().get("https://api.open-meteo.com/v1/forecast", params={
        "latitude": config.WEATHER_LAT, "longitude": config.WEATHER_LON,
        "current": "temperature_2m,apparent_temperature,weather_code,wind_speed_10m,relative_humidity_2m,is_day",
        "daily": "weather_code,temperature_2m_max,temperature_2m_min,precipitation_sum,precipitation_probability_max",
        "timezone": config.TIMEZONE, "forecast_days": 6,
    })
    r.raise_for_status()
    j = r.json()
    cur, daily = j.get("current", {}), j.get("daily", {})
    label, icon = wmo(cur.get("weather_code"))
    days = []
    for i, d in enumerate(daily.get("time", [])):
        dl, di = wmo(daily["weather_code"][i])
        days.append({"date": d, "label": dl, "icon": di, "max": daily["temperature_2m_max"][i],
                     "min": daily["temperature_2m_min"][i], "rain": daily["precipitation_sum"][i],
                     "rain_chance": (daily.get("precipitation_probability_max") or [None] * 6)[i]})
    return {"temp": cur.get("temperature_2m"), "feels": cur.get("apparent_temperature"),
            "label": label, "icon": icon, "is_day": cur.get("is_day", 1),
            "wind": cur.get("wind_speed_10m"), "humidity": cur.get("relative_humidity_2m"), "days": days}


# --------------------------------------------------------------------------
# Host status (written by the host script; containers, Tailscale, backup)
# --------------------------------------------------------------------------

def _read_json(name: str):
    path = os.path.join(config.STATE_DIR, name)
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f), os.path.getmtime(path)
    except FileNotFoundError:
        return None, None


async def fetch_host() -> dict:
    host, mtime = _read_json("host.json")
    backup, _ = _read_json("backup.json")
    if host is None and backup is None:
        raise SourceError("host status script not installed")
    host = host or {}
    return {
        "stale": mtime is None or time.time() - mtime > 300,
        "containers": host.get("containers", []),
        "tailscale": host.get("tailscale", []),
        "reboot_required": host.get("reboot_required", False),
        "updates": host.get("updates"),
        "backup": backup,
    }


# --------------------------------------------------------------------------
# Small TTL cache so many open tabs don't hammer the services
# --------------------------------------------------------------------------

class Cached:
    def __init__(self, fn, ttl: float):
        self.fn, self.ttl = fn, ttl
        self.value: dict | None = None
        self.at = 0.0
        self.lock = asyncio.Lock()

    def invalidate(self):
        self.at = 0.0

    async def get(self) -> dict:
        async with self.lock:
            if self.value is not None and time.time() - self.at < self.ttl:
                return self.value
            try:
                data = await self.fn()
                self.value = {"status": "ok", "data": data, "updated": int(time.time())}
            except Exception as exc:  # noqa: BLE001 - every error becomes a safe reason
                reason = safe_reason(exc)
                old = self.value.get("data") if self.value else None
                self.value = {"status": "off" if reason == "not configured" else "error",
                              "error": reason, "data": old,
                              "updated": self.value.get("updated") if self.value else None}
            self.at = time.time()
            return self.value


SOURCES = {
    "server": Cached(fetch_server, 3),
    "home": Cached(fetch_home, 4),
    "pihole": Cached(fetch_pihole, 15),
    "qbit": Cached(fetch_qbit, 4),
    "music": Cached(fetch_music, 8),
    "calendar": Cached(fetch_calendar, 300),
    "weather": Cached(fetch_weather, 900),
    "host": Cached(fetch_host, 20),
}
