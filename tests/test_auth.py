from datetime import timedelta

from fastapi.testclient import TestClient
from sqlalchemy import select, update

from app import auth
from app.db import SessionLocal
from app.main import app
from app.models import LoginToken, Org, Resort

from .conftest import sign_in


def client():
    return TestClient(app)


def test_signed_out_redirects_to_login(seeded):
    r = client().get("/r/spicebush", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/login?next=/r/spicebush"
    assert client().get("/cell/1/events").status_code == 401


def test_login_page_is_public(seeded):
    assert client().get("/login").status_code == 200


def test_allowlisted_email_gets_a_link_and_signs_in(make_user, outbox):
    make_user("board@example.com", resort="spicebush", role="board")
    c = sign_in(client(), "Board@Example.com ", outbox)
    r = c.get("/r/spicebush")
    assert r.status_code == 200 and "board@example.com" in r.text
    cookie = [h for h in r.history[0].headers.get_list("set-cookie")] if r.history else []
    assert c.get("/", follow_redirects=False).headers["location"] == "/r/spicebush"


def test_session_cookie_is_httponly(make_user, outbox):
    make_user("c@example.com", resort="spicebush", role="board")
    c = client()
    c.post("/login", data={"email": "c@example.com"})
    path = outbox[-1][1].split("testserver", 1)[1]
    r = c.post(path, follow_redirects=False)
    sc = r.headers["set-cookie"].lower()
    assert "httponly" in sc and "samesite=lax" in sc and "max-age=2592000" in sc


def test_unknown_email_gets_the_same_page_and_no_link(seeded, outbox):
    known_page = client().post("/login", data={"email": "nobody@example.com"})
    assert known_page.status_code == 200 and "Check your email" in known_page.text
    assert outbox == []


def test_same_response_for_known_and_unknown(make_user, outbox):
    make_user("k@example.com", resort="spicebush", role="board")
    a = client().post("/login", data={"email": "k@example.com"}).text
    b = client().post("/login", data={"email": "stranger@example.com"}).text
    assert a == b


def test_link_works_once(make_user, outbox):
    make_user("once@example.com", resort="spicebush", role="board")
    c = client()
    c.post("/login", data={"email": "once@example.com"})
    path = outbox[-1][1].split("testserver", 1)[1]
    assert c.get(path).status_code == 200            # opening the link doesn't spend it
    assert c.post(path, follow_redirects=False).status_code == 303
    assert client().post(path, follow_redirects=False).status_code == 400


def test_link_expires(make_user, outbox):
    make_user("late@example.com", resort="spicebush", role="board")
    c = client()
    c.post("/login", data={"email": "late@example.com"})
    path = outbox[-1][1].split("testserver", 1)[1]
    with SessionLocal.begin() as s:
        s.execute(update(LoginToken).values(expires_at=auth.now() - timedelta(seconds=1)))
    assert c.post(path, follow_redirects=False).status_code == 400


def test_logout_ends_session(make_user, outbox):
    make_user("out@example.com", resort="spicebush", role="board")
    c = sign_in(client(), "out@example.com", outbox)
    cookie = c.cookies.get(auth.COOKIE)
    c.post("/logout")
    c2 = client()
    c2.cookies.set(auth.COOKIE, cookie)
    assert c2.get("/r/spicebush", follow_redirects=False).status_code == 303


def test_rate_limit_per_email(make_user, outbox):
    make_user("rl@example.com", resort="spicebush", role="board")
    for _ in range(auth.MAX_PER_EMAIL + 3):
        client().post("/login", data={"email": "rl@example.com"})
    assert len(outbox) == auth.MAX_PER_EMAIL


def test_rate_limit_per_ip(seeded, outbox):
    for i in range(auth.MAX_PER_IP + 3):
        client().post("/login", data={"email": f"x{i}@example.com"})
    with SessionLocal() as s:
        assert auth.rate_limited(s, "testclient", "fresh@example.com")


def test_access_is_per_resort(make_user, outbox):
    # A second resort this user has no membership in.
    with SessionLocal.begin() as s:
        org = s.scalar(select(Org))
        s.add(Resort(org_id=org.id, name="Other", short_name="Other", slug="other",
                     timezone="America/New_York", checkin_weekday=5))
    try:
        make_user("other@example.com", resort="other", role="manager")
        c = sign_in(client(), "other@example.com", outbox)
        assert c.get("/r/spicebush").status_code == 404
        # Can't read a Spicebush cell's history either.
        assert c.get("/cell/1/events").status_code == 404
        assert c.get("/", follow_redirects=False).headers["location"] == "/r/other"
    finally:
        with SessionLocal.begin() as s:
            from app.cli import remove_user
            remove_user(s, "other@example.com")
            s.delete(s.scalar(select(Resort).where(Resort.slug == "other")))


def test_user_without_resort_sees_no_access(make_user, outbox):
    make_user("lonely@example.com")
    c = sign_in(client(), "lonely@example.com", outbox)
    assert "isn&#39;t set up for any resort" in c.get("/").text or "isn't set up for any resort" in c.get("/").text


def test_removed_user_is_signed_out(make_user, outbox):
    make_user("gone@example.com", resort="spicebush", role="board")
    c = sign_in(client(), "gone@example.com", outbox)
    with SessionLocal.begin() as s:
        from app.cli import remove_user
        remove_user(s, "gone@example.com")
    assert c.get("/r/spicebush", follow_redirects=False).status_code == 303


def test_next_param_cant_redirect_offsite(seeded):
    r = client().get("/login?next=//evil.example.com")
    assert "evil" not in r.text


def test_noindex_on_login(seeded):
    assert client().get("/login").headers["x-robots-tag"].startswith("noindex")
