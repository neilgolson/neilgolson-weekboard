import json

import pytest
from sqlalchemy import func, select

from app.importers.seed import SeedError, load
from app.metrics import check_seed, flagged_window, focus_year, load_cells, year_figures
from app.models import Batch, Event, Resort, ResortWeek, Unit, UnitWeek

from .conftest import SEED


def cfg():
    return json.loads((SEED / "resort.json").read_text())


def test_reproduces_artifact_figures(db):
    assert check_seed(db, cfg()) == []


def test_shape(db):
    resort = db.scalar(select(Resort))
    assert db.scalar(select(func.count(Unit.id))) == 24
    assert db.scalar(select(func.count(ResortWeek.id))) == 56
    assert db.scalar(select(func.count(UnitWeek.id))) == 24 * 56
    wk1 = db.scalar(select(ResortWeek).where(ResortWeek.year == 2027, ResortWeek.week_number == 1))
    assert str(wk1.start_date) == "2027-01-08" and wk1.start_date.weekday() == resort.checkin_weekday
    easter = db.scalar(select(ResortWeek).where(ResortWeek.year == 2027, ResortWeek.week_number == 12))
    assert easter.label == "Easter" and easter.tier == "peak"


def test_holder_mapping(db):
    holders = dict(db.execute(select(UnitWeek.holder, func.count()).group_by(UnitWeek.holder)).all())
    assert set(holders) == {"hoa", "hoa_ar", "owner"}
    assert holders["hoa"] + holders["hoa_ar"] == 482  # all 56 weeks


def test_flagged_spring_window(db):
    resort = db.scalar(select(Resort))
    assert flagged_window(load_cells(db, resort), cfg()["flag_window"]) == (15, 27)


def test_year_figures(db):
    resort = db.scalar(select(Resort))
    ry = focus_year(db, resort)
    f = year_figures(load_cells(db, resort), ry)
    assert (ry.year, f.hoa_weeks_carried, f.rented, f.for_rent_hoa, f.unconfirmed) == (2027, 347, 18, 343, 53)
    assert f.rented_by_source == {"cgl_email": 16, "airbnb_calendar": 2}


def test_every_cell_has_events_in_one_batch(db):
    batches = db.scalars(select(Batch)).all()
    assert len(batches) == 1 and batches[0].source == "seed"
    cells_with_events = db.scalar(select(func.count(func.distinct(Event.unit_week_id))))
    assert cells_with_events == 24 * 56
    assert db.scalar(select(func.count()).select_from(Event).where(Event.batch_id != batches[0].id)) == 0
    status_events = db.scalar(select(func.count()).select_from(Event).where(Event.field == "status"))
    assert status_events == 33


def test_confirmed_statuses_use_cgl_source(db):
    rows = db.execute(select(UnitWeek.status_source, func.count()).where(UnitWeek.status.is_not(None))
                      .group_by(UnitWeek.status_source)).all()
    assert dict(rows) == {"cgl_email": 30, "airbnb_calendar": 3}


def test_refuses_to_load_twice(db):
    with pytest.raises(SeedError):
        load(db, SEED)
