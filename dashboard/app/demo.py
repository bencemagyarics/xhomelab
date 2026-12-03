"""Demo mode: realistic sample data shaped exactly like the real sources.

Used for development and screenshots (DEMO=1). Actions change the in-memory
state so the controls can be tried without touching anything real.
"""

from __future__ import annotations

import math
import random
import time
from datetime import datetime, timedelta

from sources import tz

_t0 = time.time()
_rng = random.Random(7)

_lights = [
    {"id": "light.living_room_1", "name": "Living room 1", "on": True, "brightness": 72},
    {"id": "light.living_room_2", "name": "Living room 2", "on": True, "brightness": 72},
    {"id": "light.kitchen", "name": "Kitchen", "on": True, "brightness": 100},
    {"id": "light.bedroom", "name": "Bedroom", "on": False, "brightness": 40},
    {"id": "light.hallway", "name": "Hallway", "on": False, "brightness": 60},
    {"id": "light.office", "name": "Office", "on": False, "brightness": 85},
    {"id": "light.bathroom", "name": "Bathroom", "on": False, "brightness": 100},
    {"id": "light.guest_room", "name": "Guest room", "on": False, "brightness": 50},
]
_vacuum = {"id": "vacuum.roborock", "name": "Roborock", "state": "docked", "status": "Charging",
           "battery": 100, "available": True}
_climate = {"id": "climate.thermostat", "name": "Thermostat", "mode": "heat", "action": "heating",
            "current": 21.4, "target": 22.0, "min": 5, "max": 30, "step": 0.5, "available": True}


def _wave(period: float, lo: float, hi: float, noise: float = 0.0) -> float:
    t = time.time() - _t0
    v = lo + (hi - lo) * (0.5 + 0.5 * math.sin(t / period))
    return round(max(0.0, v + _rng.uniform(-noise, noise)), 1)


def server() -> dict:
    gb = 1024 ** 3
    return {
        "cpu": _wave(9, 6, 38, 4), "cpu_name": "AMD PRO A8-8600B R6",
        "mem": _wave(30, 31, 36, 0.4), "mem_used": int(2.4 * gb), "mem_total": int(7.2 * gb),
        "load": [0.42, 0.51, 0.47], "cores": 4, "temp": _wave(14, 44, 52, 0.6),
        "uptime": int(9 * 86400 + 4 * 3600 + (time.time() - _t0)),
        "net_rx": int(_wave(5, 0.2, 3.2, 0.3) * 1e6), "net_tx": int(_wave(7, 0.05, 0.6, 0.05) * 1e6),
        "disks": [{"name": "System SSD", "mount": "/", "size": int(109 * 1e9), "used": int(98 * 1e9),
                   "percent": 95.0, "fs": "ext4"}],
    }


def home() -> dict:
    lights = [{**l, "available": True, "dimmable": True} for l in _lights]
    if _vacuum["state"] == "cleaning":
        _vacuum["battery"] = max(15, _vacuum["battery"] - 1)
    return {"lights": lights, "vacuums": [dict(_vacuum)], "climates": [dict(_climate)]}


def pihole() -> dict:
    minutes = datetime.now(tz()).hour * 60 + datetime.now(tz()).minute
    total = 9000 + minutes * 11
    blocked = int(total * 0.183)
    return {"queries": total, "blocked": blocked, "percent": round(blocked / total * 100, 1), "cached": int(total * 0.41),
            "clients": 14, "domains": 412_380, "gravity_updated": int(time.time()) - 5 * 3600, "blocking": "enabled"}


def qbit() -> dict:
    p = min(99.9, round(((time.time() - _t0) / 6) % 100, 1))
    return {"down": int(_wave(4, 4.1, 11.8, 0.4) * 1e6), "up": int(_wave(6, 0.2, 0.9) * 1e6),
            "counts": {"downloading": 2, "seeding": 6, "paused": 1, "error": 0, "total": 9},
            "active": [
                {"name": "ubuntu-26.10-desktop-amd64.iso", "progress": p, "speed": 8_400_000, "eta": 300,
                 "size": int(6.1e9), "stalled": False},
                {"name": "Big Buck Bunny (2008) 4K", "progress": 37.5, "speed": 0, "eta": 8640000,
                 "size": int(1.2e9), "stalled": True},
            ]}


def music() -> dict:
    return {"playing": [{"title": "Strobe", "artist": "deadmau5", "album": "For Lack of a Better Name",
                         "year": 2009, "cover": None, "player": "Substreamer", "minutes_ago": 0, "duration": 637}],
            "songs": 512, "scanning": False}


def calendar() -> dict:
    local = tz()
    today = datetime.now(local).replace(hour=0, minute=0, second=0, microsecond=0)

    def ev(title, day, h, m, dur, cal="Personal", color="#58a6ff", all_day=False):
        s = today + timedelta(days=day, hours=h, minutes=m)
        return {"title": title, "calendar": cal, "color": color, "all_day": all_day,
                "start": s.isoformat(), "end": (s + timedelta(minutes=dur)).isoformat(),
                "day": "today" if day == 0 else "tomorrow"}

    return {"calendars": 2, "events": [
        ev("Bin day", 0, 0, 0, 1440, "Home", "#3fb950", True),
        ev("Team sync", 0, 9, 30, 45, "Work", "#bc8cff"),
        ev("Pick up the USB dock", 0, 17, 0, 30),
        ev("Football", 0, 19, 0, 90),
        ev("Dentist", 1, 8, 15, 45),
        ev("Dinner with family", 1, 18, 30, 120, "Home", "#3fb950"),
    ]}


def weather() -> dict:
    today = datetime.now(tz()).date()
    icons = [("Partly cloudy", "partly", 6, 1, 0.0), ("Rain", "rain", 7, 3, 4.2), ("Overcast", "cloudy", 5, 2, 0.4),
             ("Snow", "snow", 1, -3, 2.0), ("Clear", "clear", 3, -4, 0.0), ("Mostly clear", "partly", 4, -2, 0.0)]
    days = [{"date": (today + timedelta(days=i)).isoformat(), "label": l, "icon": ic, "max": hi, "min": lo,
             "rain": r, "rain_chance": 70 if r > 1 else 10} for i, (l, ic, hi, lo, r) in enumerate(icons)]
    return {"temp": 4.6, "feels": 1.9, "label": "Partly cloudy", "icon": "partly",
            "is_day": 1 if 7 <= datetime.now(tz()).hour < 17 else 0, "wind": 14.0, "humidity": 81, "days": days}


def host() -> dict:
    now = datetime.now(tz())
    last = now.replace(hour=3, minute=41, second=0, microsecond=0)
    if last > now:
        last -= timedelta(days=1)
    names = [("pihole", "Up 9 days (healthy)"), ("homeassistant", "Up 9 days"), ("qbittorrent", "Up 2 days"),
             ("vaultwarden", "Up 9 days (healthy)"), ("radicale", "Up 9 days (healthy)"),
             ("navidrome", "Up 2 days (healthy)"), ("dashboard", "Up 3 hours (healthy)")]
    return {
        "stale": False,
        "containers": [{"name": n, "state": "running", "status": s} for n, s in names],
        "tailscale": [{"name": "xhomelab", "online": True, "os": "linux", "self": True},
                      {"name": "pixel-10", "online": True, "os": "android"},
                      {"name": "loq", "online": False, "os": "linux",
                       "last_seen": (now - timedelta(hours=3)).isoformat()}],
        "reboot_required": False, "updates": 3,
        "backup": {"time": last.isoformat(), "result": "ok", "duration": 412, "snapshot": "a1b2c3d4",
                   "added": "184 MiB"},
    }


DEMO_SOURCES = {"server": server, "home": home, "pihole": pihole, "qbit": qbit, "music": music,
                "calendar": calendar, "weather": weather, "host": host}


def state() -> dict:
    now = int(time.time())
    return {k: {"status": "ok", "data": fn(), "updated": now} for k, fn in DEMO_SOURCES.items()}


def action(a: dict) -> None:
    from sources import SourceError
    kind = a.get("kind")
    find = lambda eid: next((l for l in _lights if l["id"] == eid), None)  # noqa: E731
    if kind == "light_toggle" and find(a.get("entity")):
        l = find(a["entity"]); l["on"] = not l["on"]
    elif kind == "light_brightness" and find(a.get("entity")):
        v = a.get("value")
        if not isinstance(v, (int, float)) or not 1 <= v <= 100:
            raise SourceError("brightness must be 1-100")
        l = find(a["entity"]); l["on"] = True; l["brightness"] = round(v)
    elif kind == "lights_off":
        for l in _lights:
            l["on"] = False
    elif kind == "vacuum" and a.get("entity") == _vacuum["id"]:
        cmd = a.get("command")
        states = {"start": ("cleaning", "Cleaning"), "pause": ("paused", "Paused"),
                  "return_to_base": ("returning", "Returning to dock"), "locate": (_vacuum["state"], "Locating")}
        if cmd not in states:
            raise SourceError("command not allowed")
        _vacuum["state"], _vacuum["status"] = states[cmd]
    elif kind == "climate_target" and a.get("entity") == _climate["id"]:
        v = a.get("value")
        if not isinstance(v, (int, float)) or not _climate["min"] <= v <= _climate["max"]:
            raise SourceError("target out of range")
        _climate["target"] = v
        _climate["action"] = "heating" if v > _climate["current"] else "idle"
    else:
        raise SourceError("action not allowed")

