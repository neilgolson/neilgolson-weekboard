"""Allowlist management until the admin Users page lands.

    python -m app.cli ensure-admins                      # make every ADMIN_EMAILS address an admin
    python -m app.cli add-user a@b.com --resort spicebush --role board [--name "A B"]
    python -m app.cli add-user a@b.com --admin
    python -m app.cli remove-user a@b.com                # also ends their sessions
    python -m app.cli list-users
"""
from __future__ import annotations

import argparse
import os

from sqlalchemy import delete, select

from app.auth import normalize
from app.db import SessionLocal
from app.models import LoginToken, Membership, Resort, User, UserSession


def ensure_admins(db, emails: list[str]) -> list[str]:
    done = []
    for raw in emails:
        email = normalize(raw)
        if not email:
            continue
        user = db.scalar(select(User).where(User.email == email))
        if user is None:
            db.add(User(email=email, is_admin=True))
        else:
            user.is_admin = True
        done.append(email)
    return done


def add_user(db, email: str, resort_slug: str | None, role: str | None, admin: bool, name: str | None) -> User:
    email = normalize(email)
    user = db.scalar(select(User).where(User.email == email))
    if user is None:
        user = User(email=email, name=name, is_admin=admin)
        db.add(user)
        db.flush()
    else:
        user.is_admin = user.is_admin or admin
        user.name = name or user.name
    if resort_slug:
        resort = db.scalar(select(Resort).where(Resort.slug == resort_slug))
        if resort is None:
            raise SystemExit(f"No resort '{resort_slug}'")
        if role not in ("manager", "board"):
            raise SystemExit("--role must be manager or board")
        m = db.get(Membership, (user.id, resort.id))
        if m:
            m.role = role
        else:
            db.add(Membership(user_id=user.id, resort_id=resort.id, role=role))
    return user


def remove_user(db, email: str) -> bool:
    user = db.scalar(select(User).where(User.email == normalize(email)))
    if user is None:
        return False
    db.execute(delete(UserSession).where(UserSession.user_id == user.id))
    db.execute(delete(LoginToken).where(LoginToken.user_id == user.id))
    db.execute(delete(Membership).where(Membership.user_id == user.id))
    db.delete(user)
    return True


def main() -> None:
    p = argparse.ArgumentParser()
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("ensure-admins")
    a = sub.add_parser("add-user")
    a.add_argument("email")
    a.add_argument("--resort")
    a.add_argument("--role", choices=["manager", "board"])
    a.add_argument("--admin", action="store_true")
    a.add_argument("--name")
    r = sub.add_parser("remove-user")
    r.add_argument("email")
    sub.add_parser("list-users")
    args = p.parse_args()

    with SessionLocal.begin() as db:
        if args.cmd == "ensure-admins":
            emails = [e for e in os.environ.get("ADMIN_EMAILS", "").split(",") if e.strip()]
            print(f"{len(ensure_admins(db, emails))} admin(s) ensured from ADMIN_EMAILS")
        elif args.cmd == "add-user":
            u = add_user(db, args.email, args.resort, args.role, args.admin, args.name)
            print(f"Added {u.email}")
        elif args.cmd == "remove-user":
            print("Removed" if remove_user(db, args.email) else "No such user")
        elif args.cmd == "list-users":
            for u in db.scalars(select(User).order_by(User.email)):
                roles = [f"{slug}:{role}" for slug, role in db.execute(
                    select(Resort.slug, Membership.role).join(Membership, Membership.resort_id == Resort.id)
                    .where(Membership.user_id == u.id))]
                print(u.email, "admin" if u.is_admin else "", " ".join(roles))


if __name__ == "__main__":
    main()
