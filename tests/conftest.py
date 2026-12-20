import os

import pytest

os.environ["DATABASE_URL"] = os.environ.get(
    "TEST_DATABASE_URL", "postgresql+psycopg://weekboard:weekboard@localhost/weekboard_test")
os.environ.pop("RESEND_API_KEY", None)
os.environ.pop("BASE_URL", None)

from pathlib import Path  # noqa: E402

from app.db import SessionLocal, engine  # noqa: E402
from app.models import Base  # noqa: E402

SEED = Path(__file__).resolve().parent.parent / "seed"


@pytest.fixture(scope="session")
def seeded():
    """Fresh schema with the Spicebush seed loaded once for the session."""
    from app.importers.seed import load
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    with SessionLocal.begin() as s:
        load(s, SEED)
    yield
    Base.metadata.drop_all(engine)


@pytest.fixture
def db(seeded):
    with SessionLocal() as s:
        yield s
        s.rollback()


@pytest.fixture
def outbox(monkeypatch):
    """Captures sign-in links instead of sending email."""
    sent = []
    monkeypatch.setattr("app.auth.send_link", lambda email, link: sent.append((email, link)))
    return sent


def sign_in(client, email, outbox):
    client.post("/login", data={"email": email})
    link = [l for e, l in outbox if e == email.strip().lower()][-1]
    path = link.split("testserver", 1)[1]
    r = client.post(path, follow_redirects=False)
    assert r.status_code == 303, r.text
    return client


@pytest.fixture
def make_user(seeded):
    from sqlalchemy import delete, select

    from app.cli import add_user
    from app.models import LoginAttempt, LoginToken, User, UserSession
    made = []

    def _make(email, resort=None, role=None, admin=False):
        with SessionLocal.begin() as s:
            add_user(s, email, resort, role, admin, None)
        made.append(email)
        return email
    yield _make
    with SessionLocal.begin() as s:
        from app.cli import remove_user
        for e in made:
            remove_user(s, e)
        s.execute(delete(LoginAttempt))
        s.execute(delete(UserSession))
        s.execute(delete(LoginToken))


@pytest.fixture
def admin_client(make_user, outbox):
    from fastapi.testclient import TestClient

    from app.main import app
    make_user("neil@example.com", admin=True)
    return sign_in(TestClient(app), "neil@example.com", outbox)


@pytest.fixture(autouse=True)
def clear_login_attempts(request):
    """Rate-limit counters from one test mustn't throttle the next."""
    if "seeded" in request.fixturenames:
        request.getfixturevalue("seeded")
        from sqlalchemy import delete

        from app.models import LoginAttempt
        with SessionLocal.begin() as s:
            s.execute(delete(LoginAttempt))
    yield
