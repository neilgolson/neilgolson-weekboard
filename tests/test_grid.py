"""The done-when test for M1: the grid matches the artifact cell for cell, from the database."""
import json
import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.main import app

FIXTURE = json.loads((Path(__file__).parent / "fixtures" / "artifact_grid.json").read_text())


@pytest.fixture
def client(seeded):
    return TestClient(app)


def page(client):
    r = client.get("/r/spicebush")
    assert r.status_code == 200
    return r.text


def test_cells_match_artifact(client):
    html = page(client)
    grid = html[html.index('id="grid"'):html.index('<p class="cap">')]
    cells = re.findall(r'class="c ([^"]*)"', grid)
    assert len(cells) == 1344
    mismatches = [(i, a, b) for i, (a, b) in enumerate(zip(cells, FIXTURE["cells"])) if a != b]
    assert mismatches == []


def test_totals_match_artifact(client):
    html = page(client)
    tots = re.findall(r'<div class="tot">([^<]*)</div>', html)
    expected = [t.replace("held / sale", "held / listed") for t in FIXTURE["totals"]]
    assert tots == expected


def test_masthead_is_computed(client):
    html = page(client)
    assert "15 of the 27 spring weeks we flagged are already rented" in html
    for n, label in (("347", "HOA weeks carried in 2027"), ("343", "HOA weeks still for rent"),
                     ("53", "HOA holds CGL hasn't confirmed")):
        assert f"<b>{n}</b><span>{label}" in html
    assert "16 confirmed by CGL, 2 seen on Airbnb" in html
    assert "Status from CGL Reservations, Dec 9. Listings from the Heritage site, Dec 8." in html


def test_cell_events(client):
    html = page(client)
    cid = re.search(r'data-id="(\d+)"', html).group(1)
    evs = client.get(f"/cell/{cid}/events").json()
    assert 1 <= len(evs) <= 3 and {"date", "field", "new_value", "source"} <= set(evs[0])


def test_noindex_and_robots(client):
    assert client.get("/r/spicebush").headers["x-robots-tag"].startswith("noindex")
    assert "Disallow: /" in client.get("/robots.txt").text


def test_basic_gate(client, monkeypatch):
    monkeypatch.setenv("SITE_USER", "neil")
    monkeypatch.setenv("SITE_PASSWORD", "pw")
    assert client.get("/r/spicebush").status_code == 401
    assert client.get("/r/spicebush", auth=("neil", "pw")).status_code == 200
    assert client.get("/healthz").status_code == 200


def test_gate_fails_closed_without_password(client, monkeypatch):
    monkeypatch.setenv("SITE_USER", "neil")
    monkeypatch.delenv("SITE_PASSWORD", raising=False)
    assert client.get("/r/spicebush", auth=("neil", "")).status_code == 401
