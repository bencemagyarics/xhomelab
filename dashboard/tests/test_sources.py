"""Source parsers tested against fake upstream APIs (no network).

Run:  cd dashboard && python -m pytest -q tests
"""

import asyncio
import json
import os
import sys

import httpx
import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "app"))

import config  # noqa: E402
import sources  # noqa: E402

CALLS = []


def handler(request: httpx.Request) -> httpx.Response:
    CALLS.append((request.method, request.url.path, dict(request.url.params)))
    p = request.url.path
    # Glances 4
    if p == "/api/4/cpu":
        return httpx.Response(200, json={"total": 12.5})
    if p == "/api/4/mem":
        return httpx.Response(200, json={"percent": 33.3, "used": 2_500_000_000, "total": 7_700_000_000})
    if p == "/api/4/load":
        return httpx.Response(200, json={"min1": 0.4, "min5": 0.5, "min15": 0.6, "cpucore": 4})
    if p == "/api/4/fs":
        return httpx.Response(200, json=[
            {"mnt_point": "/", "size": 109e9, "used": 98e9, "percent": 95.1, "fs_type": "ext4"},
            {"mnt_point": "/boot/efi", "size": 1.1e9, "used": 6e6, "percent": 0.5},
            {"mnt_point": "/mnt/raid", "size": 1e12, "used": 1e11, "percent": 10.0, "fs_type": "btrfs"},
        ])
    if p == "/api/4/sensors":
        return httpx.Response(200, json=[{"label": "k10temp Tctl", "value": 47.0, "type": "temperature_core"},
                                         {"label": "nvme", "value": 39.0, "type": "temperature_core"}])
    if p == "/api/4/uptime":
        return httpx.Response(200, json="9 days, 4:05:06")
    if p == "/api/4/network":
        return httpx.Response(200, json=[{"interface_name": "lo", "bytes_recv_rate_per_sec": 999},
                                         {"interface_name": "docker0", "bytes_recv_rate_per_sec": 5},
                                         {"interface_name": "eno1", "bytes_recv_rate_per_sec": 1200, "bytes_sent_rate_per_sec": 300}])
    if p == "/api/4/quicklook":
        return httpx.Response(200, json={"cpu_name": "AMD PRO A8-8600B R6"})
    # Home Assistant
    if p == "/api/states":
        assert request.headers["authorization"] == "Bearer secret-ha"
        return httpx.Response(200, json=[
            {"entity_id": "light.kitchen", "state": "on", "attributes": {"friendly_name": "Kitchen", "brightness": 128, "supported_color_modes": ["brightness"]}},
            {"entity_id": "light.group", "state": "on", "attributes": {"entity_id": ["light.kitchen"]}},
            {"entity_id": "light.hall", "state": "off", "attributes": {"friendly_name": "Hall", "supported_color_modes": ["onoff"]}},
            {"entity_id": "vacuum.robo", "state": "docked", "attributes": {"friendly_name": "Robo"}},
            {"entity_id": "sensor.robo_battery", "state": "87", "attributes": {}},
            {"entity_id": "climate.thermo", "state": "heat", "attributes": {"current_temperature": 21.5, "temperature": 22, "min_temp": 5, "max_temp": 35, "hvac_action": "heating"}},
        ])
    if p.startswith("/api/services/"):
        return httpx.Response(200, json=[])
    # Pi-hole v6
    if p == "/api/auth":
        body = json.loads(request.content)
        ok = body.get("password") == "app-pass"
        return httpx.Response(200 if ok else 401, json={"session": {"valid": ok, "sid": "SID1" if ok else None}})
    if p == "/api/stats/summary":
        if request.headers.get("x-ftl-sid") != "SID1":
            return httpx.Response(401, json={})
        return httpx.Response(200, json={"queries": {"total": 1000, "blocked": 183, "percent_blocked": 18.3},
                                         "clients": {"active": 9}, "gravity": {"domains_being_blocked": 400000}})
    if p == "/api/dns/blocking":
        return httpx.Response(200, json={"blocking": "enabled"})
    # qBittorrent
    if p == "/api/v2/auth/login":
        return httpx.Response(200, text="Ok.", headers={"set-cookie": "SID=abc; path=/"})
    if p == "/api/v2/transfer/info":
        return httpx.Response(200, json={"dl_info_speed": 1000, "up_info_speed": 50})
    if p == "/api/v2/torrents/info":
        return httpx.Response(200, json=[{"name": "a", "state": "downloading", "progress": 0.5, "dlspeed": 900, "eta": 60},
                                         {"name": "b", "state": "stalledUP"}, {"name": "c", "state": "stoppedDL"}])
    # Navidrome
    if p == "/rest/getNowPlaying":
        assert "t" in request.url.params and "s" in request.url.params and "p" not in request.url.params
        return httpx.Response(200, json={"subsonic-response": {"status": "ok", "nowPlaying": {"entry": [
            {"title": "Strobe", "artist": "deadmau5", "coverArt": "al-1", "playerName": "Substreamer"}]}}})
    if p == "/rest/getScanStatus":
        return httpx.Response(200, json={"subsonic-response": {"status": "ok", "scanStatus": {"count": 512, "scanning": False}}})
    # Radicale
    if request.method == "PROPFIND":
        return httpx.Response(207, text="""<?xml version="1.0"?><multistatus xmlns="DAV:" xmlns:C="urn:ietf:params:xml:ns:caldav">
<response><href>/me/</href><propstat><prop><resourcetype><collection/></resourcetype></prop></propstat></response>
<response><href>/me/cal1/</href><propstat><prop><resourcetype><collection/><C:calendar/></resourcetype><displayname>Home</displayname></prop></propstat></response>
</multistatus>""")
    if request.method == "REPORT":
        from datetime import datetime, timedelta, timezone
        now = datetime.now(timezone.utc).replace(microsecond=0)
        s = (now + timedelta(hours=1)).strftime("%Y%m%dT%H%M%SZ")
        e = (now + timedelta(hours=2)).strftime("%Y%m%dT%H%M%SZ")
        ical = f"BEGIN:VCALENDAR\r\nBEGIN:VEVENT\r\nSUMMARY:Dentist\\, early\r\nDTSTART:{s}\r\nDTEND:{e}\r\nEND:VEVENT\r\nEND:VCALENDAR\r\n"
        return httpx.Response(207, text=f"""<?xml version="1.0"?><multistatus xmlns="DAV:" xmlns:C="urn:ietf:params:xml:ns:caldav">
<response><href>/me/cal1/x.ics</href><propstat><prop><C:calendar-data>{ical}</C:calendar-data></prop></propstat></response></multistatus>""")
    return httpx.Response(404)


@pytest.fixture(autouse=True)
def fake(monkeypatch):
    sources.client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    sources._pihole_sid = None
    sources._qbit_sid = None
    sources._calendars = None
    for k, v in {"GLANCES_URL": "http://g", "HA_URL": "http://ha", "HA_TOKEN": "secret-ha",
                 "PIHOLE_URL": "http://ph", "PIHOLE_PASSWORD": "app-pass", "QBIT_URL": "http://qb",
                 "QBIT_USER": "u", "QBIT_PASSWORD": "p", "NAVIDROME_URL": "http://nd", "NAVIDROME_USER": "u",
                 "NAVIDROME_PASSWORD": "pw", "RADICALE_URL": "http://rad", "RADICALE_USER": "me",
                 "RADICALE_PASSWORD": "x", "TIMEZONE": "UTC"}.items():
        monkeypatch.setattr(config, k, v)
    CALLS.clear()
    yield


def run(coro):
    return asyncio.run(coro)


def test_server():
    s = run(sources.fetch_server())
    assert s["cpu"] == 12.5 and s["temp"] == 47.0 and s["net_rx"] == 1200
    assert [d["mount"] for d in s["disks"]] == ["/", "/mnt/raid"]
    assert s["uptime"] == 9 * 86400 + 4 * 3600 + 5 * 60 + 6


def test_home_and_actions():
    h = run(sources.fetch_home())
    assert [l["id"] for l in h["lights"]] == ["light.hall", "light.kitchen"]  # group skipped
    kitchen = h["lights"][1]
    assert kitchen["brightness"] == 50 and kitchen["dimmable"]
    assert h["vacuums"][0]["battery"] == 87
    run(sources.ha_action({"kind": "light_toggle", "entity": "light.kitchen"}))
    assert ("POST", "/api/services/light/toggle", {}) in CALLS


@pytest.mark.parametrize("bad", [
    {"kind": "light_toggle", "entity": "switch.heater"},
    {"kind": "light_toggle", "entity": "light.unknown"},
    {"kind": "vacuum", "entity": "vacuum.robo", "command": "clean_spot_and_set_fire"},
    {"kind": "climate_target", "entity": "climate.thermo", "value": 99},
    {"kind": "light_brightness", "entity": "light.kitchen", "value": 0},
    {"kind": "homeassistant_restart"},
])
def test_refused_actions(bad):
    with pytest.raises(sources.SourceError):
        run(sources.ha_action(bad))
    assert not any(c[1].startswith("/api/services/") for c in CALLS)


def test_pihole():
    p = run(sources.fetch_pihole())
    assert p["percent"] == 18.3 and p["blocking"] == "enabled"


def test_pihole_bad_password(monkeypatch):
    monkeypatch.setattr(config, "PIHOLE_PASSWORD", "wrong")
    with pytest.raises(sources.SourceError):
        run(sources.fetch_pihole())


def test_qbit():
    q = run(sources.fetch_qbit())
    assert q["counts"] == {"downloading": 1, "seeding": 1, "paused": 1, "error": 0, "total": 3}
    assert q["active"][0]["progress"] == 50.0


def test_music_no_password_in_url():
    m = run(sources.fetch_music())
    assert m["playing"][0]["title"] == "Strobe" and m["songs"] == 512
    for _, _, params in CALLS:
        assert "pw" not in params.values()


def test_calendar():
    c = run(sources.fetch_calendar())
    assert c["events"][0]["title"] == "Dentist, early"
    assert c["calendars"] == 1


def test_error_reasons_hide_urls():
    req = httpx.Request("GET", "http://nd/rest/x?t=SECRET")
    err = httpx.HTTPStatusError("boom http://nd/rest/x?t=SECRET", request=req, response=httpx.Response(500, request=req))
    assert "SECRET" not in sources.safe_reason(err)
    assert sources.safe_reason(httpx.ConnectError("x")) == "unreachable"
