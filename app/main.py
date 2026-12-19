"""Web app. M1: the grid, read-only, behind a temporary shared gate until magic links land in M2."""
from __future__ import annotations

import base64
import hmac
import os
from pathlib import Path

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse, PlainTextResponse, RedirectResponse, Response
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import grid
from app.db import get_session
from app.models import Event, Resort

HERE = Path(__file__).parent
app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
app.add_middleware(GZipMiddleware, minimum_size=1000)
app.mount("/static", StaticFiles(directory=HERE / "static"), name="static")
templates = Jinja2Templates(directory=HERE / "templates")

OPEN_PATHS = {"/robots.txt", "/healthz"}


@app.middleware("http")
async def gate_and_noindex(request: Request, call_next):
    # Stopgap until M2: if SITE_USER is set, require HTTP basic auth. Fails closed: with
    # SITE_USER set and SITE_PASSWORD missing, nobody gets in.
    user, pw = os.environ.get("SITE_USER"), os.environ.get("SITE_PASSWORD")
    if user and request.url.path not in OPEN_PATHS:
        if not pw or not _basic_ok(request.headers.get("authorization", ""), user, pw):
            return Response("Sign in required", status_code=401,
                            headers={"WWW-Authenticate": 'Basic realm="weekboard"', "X-Robots-Tag": "noindex, nofollow"})
    response = await call_next(request)
    response.headers["X-Robots-Tag"] = "noindex, nofollow"
    return response


def _basic_ok(header: str, user: str, pw: str) -> bool:
    if not header.lower().startswith("basic "):
        return False
    try:
        u, _, p = base64.b64decode(header[6:]).decode().partition(":")
    except Exception:
        return False
    return hmac.compare_digest(u, user) and hmac.compare_digest(p, pw)


@app.get("/robots.txt", response_class=PlainTextResponse)
def robots():
    return "User-agent: *\nDisallow: /\n"


@app.get("/healthz", response_class=PlainTextResponse)
def healthz():
    return "ok"


@app.get("/")
def home(db: Session = Depends(get_session)):
    resort = db.scalar(select(Resort).order_by(Resort.id))
    if not resort:
        return PlainTextResponse("No resort loaded yet. Run the seed: python -m app.importers.seed seed/")
    return RedirectResponse(f"/r/{resort.slug}", status_code=302)


@app.get("/r/{slug}")
def grid_page(slug: str, request: Request, db: Session = Depends(get_session)):
    resort = db.scalar(select(Resort).where(Resort.slug == slug))
    if not resort:
        raise HTTPException(404)
    ctx = grid.build(db, resort)
    return templates.TemplateResponse(request, "grid.html", ctx)


@app.get("/cell/{cell_id}/events")
def cell_events(cell_id: int, db: Session = Depends(get_session)):
    evs = db.scalars(select(Event).where(Event.unit_week_id == cell_id)
                     .order_by(Event.created_at.desc(), Event.id.desc()).limit(3)).all()
    return JSONResponse([{"date": grid.md(e.created_at.date()), "field": e.field, "new_value": e.new_value,
                          "source": e.source} for e in evs])
