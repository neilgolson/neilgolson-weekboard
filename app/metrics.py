"""Counts and figures computed from the database. No hard-coded numbers."""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
from datetime import date

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Resort, ResortWeek, ResortYear, Unit, UnitWeek
from app.status import FOR_RENT, Display, display, is_hoa


@dataclass
class Cell:
    id: int
    unit: str
    year: int
    week: int
    holder: str
    status: str | None
    status_source: str | None
    status_as_of: date | None
    open_nights: int | None
    listed: bool | None
    observed_at: date | None
    observed_source: str | None
    note: str | None
    d: Display = field(init=False)

    def __post_init__(self):
        self.d = display(self.holder, self.status, self.open_nights, self.listed)


def load_cells(session: Session, resort: Resort) -> list[Cell]:
    q = (select(UnitWeek, Unit.code, ResortWeek.year, ResortWeek.week_number)
         .join(Unit, UnitWeek.unit_id == Unit.id)
         .join(ResortWeek, UnitWeek.resort_week_id == ResortWeek.id)
         .where(Unit.resort_id == resort.id))
    out = []
    for uw, code, year, wn in session.execute(q):
        out.append(Cell(uw.id, code, year, wn, uw.holder, uw.status, uw.status_source, uw.status_as_of,
                        uw.open_nights, uw.listed, uw.observed_at, uw.observed_source, uw.note))
    return out


def focus_year(session: Session, resort: Resort) -> ResortYear | None:
    """The year the board is working on: the latest one with a week-1 date."""
    return session.scalar(select(ResortYear)
                          .where(ResortYear.resort_id == resort.id, ResortYear.week1_start.is_not(None))
                          .order_by(ResortYear.year.desc()))


def is_hoa_rented(c: Cell) -> bool:
    return c.d.status == "rented" and is_hoa(c.holder)


@dataclass
class YearFigures:
    year: int
    hoa_weeks_carried: int | None
    hoa_on_grid: int
    rented: int
    rented_by_source: Counter
    for_rent_hoa: int
    for_rent_all: int
    unconfirmed: int


def year_figures(cells: list[Cell], ry: ResortYear) -> YearFigures:
    ys = [c for c in cells if c.year == ry.year]
    rented = [c for c in ys if is_hoa_rented(c)]
    return YearFigures(
        year=ry.year,
        hoa_weeks_carried=ry.hoa_weeks_carried,
        hoa_on_grid=sum(1 for c in ys if is_hoa(c.holder)),
        rented=len(rented),
        rented_by_source=Counter(c.status_source for c in rented),
        for_rent_hoa=sum(1 for c in ys if is_hoa(c.holder) and c.d.status in FOR_RENT),
        for_rent_all=sum(1 for c in ys if c.d.status in FOR_RENT),
        unconfirmed=sum(1 for c in ys if c.d.status == "hold_unconfirmed"),
    )


def flagged_window(cells: list[Cell], window: dict) -> tuple[int, int]:
    """HOA weeks in the window the site showed as held, and how many of those are rented."""
    lo, hi = window["first_week"], window["last_week"]
    flagged = [c for c in cells if c.year == window["year"] and lo <= c.week <= hi
               and is_hoa(c.holder) and not c.listed]
    return sum(1 for c in flagged if c.d.status == "rented"), len(flagged)


def check_seed(session: Session, cfg: dict) -> list[str]:
    """Compare the loaded resort against the artifact's own figures. Returns problems."""
    exp = cfg.get("artifact_check")
    if not exp:
        return []
    resort = session.scalar(select(Resort).where(Resort.slug == cfg["resort"]["slug"]))
    cells = load_cells(session, resort)
    ry = session.get(ResortYear, (resort.id, exp["year"]))
    f = year_figures(cells, ry)
    rented, flagged = flagged_window(cells, cfg["flag_window"])
    got = {"flagged_rented": rented, "flagged": flagged, "hoa_rented": f.rented,
           "unit_weeks_for_rent": f.for_rent_all, "unconfirmed_holds": f.unconfirmed,
           "cells": len(cells)}
    return [f"{k}: artifact says {exp[k]}, database has {got[k]}" for k in got if k in exp and exp[k] != got[k]]
