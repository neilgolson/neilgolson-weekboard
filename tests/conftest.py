import os

import pytest

os.environ["DATABASE_URL"] = os.environ.get(
    "TEST_DATABASE_URL", "postgresql+psycopg://weekboard:weekboard@localhost/weekboard_test")
os.environ.pop("SITE_USER", None)
os.environ.pop("SITE_PASSWORD", None)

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
