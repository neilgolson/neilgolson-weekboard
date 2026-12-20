"""Magic-link auth, sessions, rate limits and per-resort access (spec section 7)."""
from __future__ import annotations

import hashlib
import logging
import os
import secrets
from datetime import datetime, timedelta, timezone

import httpx
from fastapi import Depends, HTTPException, Request
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import LoginAttempt, LoginToken, Membership, Resort, User, UserSession

log = logging.getLogger("weekboard.auth")

LINK_TTL = timedelta(minutes=15)
SESSION_TTL = timedelta(days=30)
COOKIE = "wb_session"
# Rate limits per 15 minutes.
RATE_WINDOW = timedelta(minutes=15)
MAX_PER_IP = 10
MAX_PER_EMAIL = 5


def now() -> datetime:
    return datetime.now(timezone.utc)


def digest(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def normalize(email: str) -> str:
    return email.strip().lower()


# --- Requesting a link -----------------------------------------------------

def rate_limited(db: Session, ip: str | None, email: str) -> bool:
    since = now() - RATE_WINDOW
    by_ip = db.scalar(select(func.count()).select_from(LoginAttempt)
                      .where(LoginAttempt.ip == ip, LoginAttempt.created_at > since)) if ip else 0
    by_email = db.scalar(select(func.count()).select_from(LoginAttempt)
                         .where(LoginAttempt.email == email, LoginAttempt.created_at > since))
    return by_ip >= MAX_PER_IP or by_email >= MAX_PER_EMAIL


def request_link(db: Session, email: str, ip: str | None, base_url: str) -> None:
    """Record the attempt and, if the address is allowlisted, send a link.

    Returns nothing either way, so the caller can't reveal who's on the list.
    """
    email = normalize(email)
    if not email or "@" not in email or len(email) > 320:
        return
    if rate_limited(db, ip, email):
        log.warning("login rate limit hit")
        return
    db.add(LoginAttempt(ip=ip, email=email))
    user = db.scalar(select(User).where(User.email == email))
    if user is None:
        db.commit()
        return
    token = secrets.token_urlsafe(32)
    db.add(LoginToken(user_id=user.id, token_hash=digest(token), expires_at=now() + LINK_TTL))
    db.commit()
    send_link(email, f"{base_url.rstrip('/')}/auth/{token}")


def send_link(email: str, link: str) -> None:
    key = os.environ.get("RESEND_API_KEY")
    if not key:
        if os.environ.get("EMAIL_MODE") == "log":
            log.warning("EMAIL_MODE=log: sign-in link for %s: %s", email, link)
        else:
            log.error("RESEND_API_KEY isn't set, so no sign-in email was sent")
        return
    sender = os.environ.get("MAIL_FROM", "Weekboard <onboarding@resend.dev>")
    text = (f"Here's your sign-in link. It works once and expires in 15 minutes.\n\n{link}\n\n"
            "If you didn't ask for it, ignore this email.")
    try:
        r = httpx.post("https://api.resend.com/emails", timeout=10,
                       headers={"Authorization": f"Bearer {key}"},
                       json={"from": sender, "to": [email], "subject": "Your sign-in link", "text": text})
        if r.status_code >= 300:
            log.error("Resend refused the sign-in email: %s %s", r.status_code, r.text[:300])
    except httpx.HTTPError as e:
        log.error("Couldn't reach Resend: %s", e)


# --- Using a link ----------------------------------------------------------

def redeem(db: Session, token: str) -> str | None:
    """Spend a magic link. Returns a new session token, or None if the link is no good."""
    lt = db.scalar(select(LoginToken).where(LoginToken.token_hash == digest(token)).with_for_update())
    if lt is None or lt.used_at is not None or lt.expires_at <= now():
        return None
    lt.used_at = now()
    session_token = secrets.token_urlsafe(32)
    db.add(UserSession(user_id=lt.user_id, token_hash=digest(session_token), expires_at=now() + SESSION_TTL))
    db.commit()
    return session_token


def link_is_live(db: Session, token: str) -> bool:
    lt = db.scalar(select(LoginToken).where(LoginToken.token_hash == digest(token)))
    return bool(lt and lt.used_at is None and lt.expires_at > now())


def end_session(db: Session, session_token: str | None) -> None:
    if not session_token:
        return
    s = db.scalar(select(UserSession).where(UserSession.token_hash == digest(session_token)))
    if s and s.revoked_at is None:
        s.revoked_at = now()
        db.commit()


# --- Who's asking ----------------------------------------------------------

class LoginRequired(Exception):
    pass


def user_for(db: Session, session_token: str | None) -> User | None:
    if not session_token:
        return None
    s = db.scalar(select(UserSession).where(UserSession.token_hash == digest(session_token)))
    if s is None or s.revoked_at is not None or s.expires_at <= now():
        return None
    return db.get(User, s.user_id)


def current_user(request: Request, db: Session = Depends(get_session)) -> User:
    user = user_for(db, request.cookies.get(COOKIE))
    if user is None:
        raise LoginRequired()
    return user


def resorts_for(db: Session, user: User) -> list[Resort]:
    q = select(Resort).order_by(Resort.id)
    if not user.is_admin:
        q = q.join(Membership, Membership.resort_id == Resort.id).where(Membership.user_id == user.id)
    return list(db.scalars(q))


def role_in(db: Session, user: User, resort: Resort) -> str | None:
    if user.is_admin:
        return "admin"
    return db.scalar(select(Membership.role).where(Membership.user_id == user.id,
                                                   Membership.resort_id == resort.id))


def resort_or_404(db: Session, user: User, slug: str) -> Resort:
    """Every resort-scoped request goes through here. No access looks the same as no resort."""
    resort = db.scalar(select(Resort).where(Resort.slug == slug))
    if resort is None or role_in(db, user, resort) is None:
        raise HTTPException(404)
    return resort


def can_see_resort_id(db: Session, user: User, resort_id: int) -> bool:
    if user.is_admin:
        return True
    return db.scalar(select(func.count()).select_from(Membership)
                     .where(Membership.user_id == user.id, Membership.resort_id == resort_id)) > 0
