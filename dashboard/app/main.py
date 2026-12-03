"""xhomelab dashboard: one small web app.

GET  /api/state         everything the page shows (cached per source)
POST /api/action        allow-listed smart-home actions
GET  /api/cover/{id}    Navidrome cover art, proxied so the phone never sees a token
GET  /healthz           container health check
"""

from __future__ import annotations

import asyncio
import os
import time
from contextlib import asynccontextmanager
from urllib.parse import urlparse

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles

import config
import demo
import sources

STATIC = os.path.join(os.path.dirname(__file__), "static")


@asynccontextmanager
async def lifespan(_app: FastAPI):
    yield
    if sources.client is not None:
        await sources.client.aclose()


app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)

CSP = ("default-src 'self'; img-src 'self' data:; style-src 'self'; script-src 'self'; "
       "font-src 'self'; connect-src 'self'; manifest-src 'self'; worker-src 'self'; "
       "frame-ancestors 'none'; base-uri 'none'; form-action 'none'")


@app.middleware("http")
async def security_headers(request: Request, call_next):
    response = await call_next(request)
    response.headers["Content-Security-Policy"] = CSP
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["X-Frame-Options"] = "DENY"
    if request.url.path.startswith("/api/"):
        response.headers["Cache-Control"] = "no-store"
    return response


@app.get("/healthz")
async def healthz():
    return {"ok": True}


@app.get("/api/state")
async def state():
    if config.DEMO:
        data = demo.state()
    else:
        keys = list(sources.SOURCES)
        results = await asyncio.gather(*(sources.SOURCES[k].get() for k in keys))
        data = dict(zip(keys, results))
    return {
        "title": config.TITLE,
        "demo": config.DEMO,
        "controls": config.ALLOW_CONTROLS,
        "time": int(time.time()),
        "timezone": config.TIMEZONE,
        "links": {k: v for k, v in config.LINKS.items() if v},
        "sources": data,
    }


def _same_origin(request: Request) -> bool:
    """Reject cross-site requests: a custom header is required, and Origin must match Host."""
    if request.headers.get("x-dashboard") != "1":
        return False
    origin = request.headers.get("origin")
    if origin:
        host = request.headers.get("host", "")
        if urlparse(origin).netloc != host:
            return False
    return True


@app.post("/api/action")
async def action(request: Request):
    if not config.ALLOW_CONTROLS:
        return JSONResponse({"ok": False, "error": "controls are turned off"}, status_code=403)
    if not _same_origin(request):
        return JSONResponse({"ok": False, "error": "forbidden"}, status_code=403)
    if not request.headers.get("content-type", "").startswith("application/json"):
        return JSONResponse({"ok": False, "error": "JSON expected"}, status_code=415)
    try:
        body = await request.json()
    except ValueError:
        return JSONResponse({"ok": False, "error": "bad JSON"}, status_code=400)
    if not isinstance(body, dict):
        return JSONResponse({"ok": False, "error": "bad request"}, status_code=400)
    try:
        if config.DEMO:
            demo.action(body)
        else:
            await sources.ha_action(body)
            sources.SOURCES["home"].invalidate()
    except Exception as exc:  # noqa: BLE001
        return JSONResponse({"ok": False, "error": sources.safe_reason(exc)}, status_code=400)
    return {"ok": True}


@app.get("/api/cover/{cover_id}")
async def cover(cover_id: str):
    if config.DEMO:
        return FileResponse(os.path.join(STATIC, "icons", "navidrome.svg"), media_type="image/svg+xml")
    try:
        content, ctype = await sources.fetch_cover(cover_id)
    except Exception:  # noqa: BLE001
        return Response(status_code=404)
    return Response(content, media_type=ctype, headers={"Cache-Control": "private, max-age=86400"})


@app.get("/")
async def index():
    return FileResponse(os.path.join(STATIC, "index.html"), headers={"Cache-Control": "no-cache"})


@app.get("/sw.js")
async def service_worker():
    return FileResponse(os.path.join(STATIC, "sw.js"), media_type="text/javascript",
                        headers={"Cache-Control": "no-cache"})


app.mount("/static", StaticFiles(directory=STATIC), name="static")
