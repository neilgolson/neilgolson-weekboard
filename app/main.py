"""Web app. Every page needs a signed-in user except the login pages, robots.txt and the health check."""
from __future__ import annotations

import os
from pathlib import Path
from urllib.parse import quote

from fastapi import Depends, FastAPI, Form, HTTPException, Request
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import HTMLResponse, JSONResponse, PlainTextResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import auth, grid
from app.db import get_session
from app.models import Event, Unit, UnitWeek, User

HERE = Path(__file__).parent
app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
app.add_middleware(GZipMiddleware, minimum_size=1000)
app.mount("/static", StaticFiles(directory=HERE / "static"), name="static")
templates = Jinja2Templates(directory=HERE / "templates")


@app.middleware("http")
async def noindex(request: Request, call_next):
    response = await call_next(request)
    response.headers["X-Robots-Tag"] = "noindex, nofollow"
    response.headers["Referrer-Policy"] = "no-referrer"  # keep magic links out of Referer headers
    return response


@app.exception_handler(auth.LoginRequired)
async def to_login(request: Request, exc: auth.LoginRequired):
    if request.url.path.startswith("/cell/"):
        return JSONResponse({"error": "sign in required"}, status_code=401)
    nxt = request.url.path if request.url.path.startswith("/r/") else ""
    return RedirectResponse("/login" + (f"?next={quote(nxt)}" if nxt else ""), status_code=303)


def safe_next(nxt: str | None) -> str:
    return nxt if nxt and nxt.startswith("/r/") and "//" not in nxt else "/"


def base_url(request: Request) -> str:
    return os.environ.get("BASE_URL") or str(request.base_url)


# --- Public ----------------------------------------------------------------

@app.get("/robots.txt", response_class=PlainTextResponse)
def robots():
    return "User-agent: *\nDisallow: /\n"


@app.get("/healthz", response_class=PlainTextResponse)
def healthz():
    return "ok"


@app.get("/login", response_class=HTMLResponse)
def login_form(request: Request, next: str | None = None):
    return templates.TemplateResponse(request, "login.html", {"next": safe_next(next)})


@app.post("/login", response_class=HTMLResponse)
def login_submit(request: Request, email: str = Form(""), next: str = Form("/"),
                 db: Session = Depends(get_session)):
    ip = request.client.host if request.client else None
    auth.request_link(db, email, ip, base_url(request))
    # Same answer for everyone, so the allowlist stays private.
    return templates.TemplateResponse(request, "check_email.html", {})


@app.get("/auth/{token}", response_class=HTMLResponse)
def confirm_link(token: str, request: Request, db: Session = Depends(get_session)):
    # A button, not an instant sign-in: mail scanners that open links would spend the one-time token.
    live = auth.link_is_live(db, token)
    return templates.TemplateResponse(request, "confirm.html", {"token": token, "live": live},
                                       status_code=200 if live else 400)


@app.post("/auth/{token}")
def redeem_link(token: str, request: Request, db: Session = Depends(get_session)):
    session_token = auth.redeem(db, token)
    if session_token is None:
        return templates.TemplateResponse(request, "confirm.html", {"token": token, "live": False}, status_code=400)
    resp = RedirectResponse("/", status_code=303)
    resp.set_cookie(auth.COOKIE, session_token, max_age=int(auth.SESSION_TTL.total_seconds()),
                    httponly=True, secure=request.url.scheme == "https", samesite="lax", path="/")
    return resp


@app.post("/logout")
def logout(request: Request, db: Session = Depends(get_session)):
    auth.end_session(db, request.cookies.get(auth.COOKIE))
    resp = RedirectResponse("/login", status_code=303)
    resp.delete_cookie(auth.COOKIE, path="/")
    return resp


# --- Signed in -------------------------------------------------------------

@app.get("/")
def home(request: Request, user: User = Depends(auth.current_user), db: Session = Depends(get_session)):
    resorts = auth.resorts_for(db, user)
    if not resorts:
        return templates.TemplateResponse(request, "no_access.html", {"user": user})
    return RedirectResponse(f"/r/{resorts[0].slug}", status_code=303)


@app.get("/r/{slug}")
def grid_page(slug: str, request: Request, user: User = Depends(auth.current_user),
              db: Session = Depends(get_session)):
    resort = auth.resort_or_404(db, user, slug)
    ctx = grid.build(db, resort)
    ctx.update(user=user, role=auth.role_in(db, user, resort))
    return templates.TemplateResponse(request, "grid.html", ctx)


@app.get("/cell/{cell_id}/events")
def cell_events(cell_id: int, user: User = Depends(auth.current_user), db: Session = Depends(get_session)):
    resort_id = db.scalar(select(Unit.resort_id).join(UnitWeek, UnitWeek.unit_id == Unit.id)
                          .where(UnitWeek.id == cell_id))
    if resort_id is None or not auth.can_see_resort_id(db, user, resort_id):
        raise HTTPException(404)
    evs = db.scalars(select(Event).where(Event.unit_week_id == cell_id)
                     .order_by(Event.created_at.desc(), Event.id.desc()).limit(3)).all()
    return JSONResponse([{"date": grid.md(e.created_at.date()), "field": e.field, "new_value": e.new_value,
                          "source": e.source} for e in evs])
