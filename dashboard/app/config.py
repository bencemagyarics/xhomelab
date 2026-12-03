"""Settings, read once from environment variables (see .env.example).

Nothing secret has a default. A source whose settings are missing is shown as
"not configured" on the dashboard instead of failing.
"""

import os


def _env(name: str, default: str = "") -> str:
    return os.environ.get(name, default).strip()


def _float(name: str, default: float | None = None) -> float | None:
    raw = _env(name)
    if not raw:
        return default
    try:
        return float(raw)
    except ValueError:
        return default


DEMO = _env("DEMO", "0") in ("1", "true", "yes")
TITLE = _env("DASHBOARD_TITLE", "xhomelab")
TIMEZONE = _env("TZ", "UTC")
STATE_DIR = _env("STATE_DIR", "/state")  # host status JSON, mounted read-only
ALLOW_CONTROLS = _env("ALLOW_CONTROLS", "1") in ("1", "true", "yes")

# Glances REST API (runs on the host)
GLANCES_URL = _env("GLANCES_URL")  # e.g. http://host.docker.internal:61208

# Home Assistant
HA_URL = _env("HA_URL")  # e.g. http://host.docker.internal:8123
HA_TOKEN = _env("HA_TOKEN")
# Optional comma-separated entity ids to hide (e.g. light.some_group)
HA_HIDE = {e.strip() for e in _env("HA_HIDE").split(",") if e.strip()}

# Pi-hole v6
PIHOLE_URL = _env("PIHOLE_URL")  # e.g. http://pihole:80
PIHOLE_PASSWORD = _env("PIHOLE_PASSWORD")  # an app password from Settings > Web interface / API

# qBittorrent Web UI
QBIT_URL = _env("QBIT_URL")  # e.g. http://qbittorrent:8081
QBIT_USER = _env("QBIT_USER")
QBIT_PASSWORD = _env("QBIT_PASSWORD")

# Navidrome (Subsonic API)
NAVIDROME_URL = _env("NAVIDROME_URL")  # e.g. http://navidrome:4533
NAVIDROME_USER = _env("NAVIDROME_USER")
NAVIDROME_PASSWORD = _env("NAVIDROME_PASSWORD")

# Radicale (CalDAV)
RADICALE_URL = _env("RADICALE_URL")  # e.g. http://radicale:5232
RADICALE_USER = _env("RADICALE_USER")
RADICALE_PASSWORD = _env("RADICALE_PASSWORD")

# Weather (Open-Meteo, no key). Location stays on the server.
WEATHER_LAT = _float("WEATHER_LAT")
WEATHER_LON = _float("WEATHER_LON")

# Links shown on the dashboard (tailnet URLs). Optional.
LINKS = {
    key: _env(f"LINK_{key.upper()}")
    for key in ("homeassistant", "pihole", "qbittorrent", "navidrome", "vaultwarden", "glances")
}
