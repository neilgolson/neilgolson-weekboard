"""Builds the grid page from the database: masthead, figures, grid rows, counts, peak calendar."""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from datetime import date, timedelta
from html import escape

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.metrics import Cell, flagged_window, focus_year, is_hoa_rented, load_cells, year_figures
from app.models import Resort, ResortTier, ResortWeek, Unit
from app.status import FOR_RENT, HOLDER_LABEL, SOURCE_LABEL, STATUS_LABEL, is_hoa

TIER_ORDER = ("event", "peak", "shoulder", "value")
TIER_NAME = {"value": "Value", "shoulder": "Shoulder", "peak": "Peak", "event": "Event"}


def md(d: date) -> str:
    """'Dec 9' (no leading zero)."""
    return f"{d:%b} {d.day}"


def mdy(d: date) -> str:
    return f"{d:%B} {d.day}, {d.year}"


def runs(nums: list[int]) -> list[tuple[int, int]]:
    out: list[list[int]] = []
    for n in sorted(nums):
        if out and n == out[-1][1] + 1:
            out[-1][1] = n
        else:
            out.append([n, n])
    return [(a, b) for a, b in out]


@dataclass
class WeekCol:
    i: int
    week: ResortWeek
    s: str
    e: str
    month: str
    show_month: bool
    yr: bool  # heavy line: focus year week 1


def source_phrase(source: str | None, as_of: date | None) -> str:
    who = SOURCE_LABEL.get(source or "", source or "unknown source")
    return f"{who}, {md(as_of)}" if as_of else who


def cell_tip(c: Cell, wc: WeekCol, unit: Unit) -> str:
    """Hover text: unit, week, dates, holder, status, source and as-of, observed listing and rate."""
    w = wc.week
    lines = [f"{escape(c.unit)} · wk {w.week_number} · {wc.s}–{wc.e}"]
    if w.label:
        lines[0] += f" · {escape(w.label)}"
    status = STATUS_LABEL[c.d.status]
    if c.d.confirmed:
        status += f" · {escape(source_phrase(c.status_source, c.status_as_of))}"
    else:
        status += " · from the public listing, not confirmed by CGL"
    lines.append(status)
    if c.note:
        lines.append(escape(c.note))
    lines.append(f"Holder: {HOLDER_LABEL[c.holder]}")
    if c.open_nights is not None:
        where = SOURCE_LABEL.get(c.observed_source or "", c.observed_source or "site")
        when = f", {md(c.observed_at)}" if c.observed_at else ""
        n = c.open_nights
        lst = "open all 7 nights" if n >= 7 else (f"{n} of 7 nights open" if n else "not open")
        lines.append(f"Listing: {lst} on {escape(where)}{when}")
    if w.rate:
        lines.append(f"Week rate: ${w.rate:,.0f}/night ({escape(w.rate_source or 'source unknown')})")
    if c.open_nights:
        lines.append(f"Click to open on {'Airbnb' if unit.airbnb_id else 'Heritage'}")
    return "<br>".join(lines)


def week_link(unit: Unit, start: date) -> str | None:
    end = start + timedelta(days=7)
    if unit.airbnb_id:
        return f"https://www.airbnb.com/rooms/{unit.airbnb_id}?check_in={start}&check_out={end}&adults=2"
    if unit.heritage_id:
        return f"https://book.heritagevacations.com/listings/{unit.heritage_id}?start={start}&end={end}&numberOfGuests=2"
    return None


def unit_link(unit: Unit) -> str | None:
    if unit.airbnb_id:
        return f"https://www.airbnb.com/rooms/{unit.airbnb_id}"
    if unit.heritage_id:
        return f"https://book.heritagevacations.com/listings/{unit.heritage_id}"
    return None


def build(session: Session, resort: Resort) -> dict:
    ry = focus_year(session, resort)
    weeks = session.scalars(select(ResortWeek).where(ResortWeek.resort_id == resort.id)
                            .order_by(ResortWeek.start_date)).all()
    units = session.scalars(select(Unit).where(Unit.resort_id == resort.id).order_by(Unit.sort_order)).all()
    cells = load_cells(session, resort)
    by_key = {(c.unit, c.year, c.week): c for c in cells}

    cols: list[WeekCol] = []
    last_month = None
    for i, w in enumerate(weeks):
        m = f"{w.start_date:%b}"
        cols.append(WeekCol(i, w, md(w.start_date), md(w.end_date), m, m != last_month,
                            bool(ry and w.year == ry.year and w.week_number == 1)))
        last_month = m
    max_rate = max((float(w.rate) for w in weeks if w.rate), default=0)

    rows = []
    for u in units:
        rcells, held, listed = [], 0, 0
        for wc in cols:
            c = by_key.get((u.code, wc.week.year, wc.week.week_number))
            if c is None:
                rcells.append(None)
                continue
            if is_hoa(c.holder):
                held += 1
                listed += 1 if c.open_nights else 0
            css = c.d.css + (" ar" if c.d.ar_dot else "") + (" yr" if wc.yr else "")
            rcells.append({"css": css, "tip": cell_tip(c, wc, u), "id": c.id,
                           "href": week_link(u, wc.week.start_date) if c.open_nights else None})
        rows.append({"unit": u, "href": unit_link(u), "cells": rcells, "held": held, "listed": listed})

    def per_week(pred):
        counts = []
        for wc in cols:
            counts.append(sum(1 for u in units
                              if (c := by_key.get((u.code, wc.week.year, wc.week.week_number))) and pred(c)))
        return counts

    in_year = [wc.i for wc in cols if ry and wc.week.year == ry.year]
    bottom = []
    for label, kind, pred, note in (
        ("Rented", "b", is_hoa_rented, "HOA weeks rented"),
        ("For rent", "r", lambda c: c.d.status in FOR_RENT, "unit-weeks for rent through Heritage"),
        ("Held", "h", lambda c: c.d.status == "hold_unconfirmed", "HOA holds not yet confirmed"),
    ):
        counts = per_week(pred)
        bottom.append({"label": label, "kind": kind, "note": note, "counts": counts,
                       "total": sum(counts[i] for i in in_year)})

    figs = year_figures(cells, ry) if ry else None
    window = flagged = None
    if ry and ry.flag_first_week:
        window = {"year": ry.year, "first_week": ry.flag_first_week, "last_week": ry.flag_last_week,
                  "label": ry.flag_label}
        flagged = flagged_window(cells, window)

    confirmed_dates = [c.status_as_of for c in cells if c.status_source == "cgl_email" and c.status_as_of]
    observed_dates = [c.observed_at for c in cells if c.observed_at]
    observed_src = next((c.observed_source for c in cells if c.observed_source), None)
    cgl_as_of = max(confirmed_dates) if confirmed_dates else None
    obs_as_of = max(observed_dates) if observed_dates else None

    return {
        "resort": resort, "ry": ry, "cols": cols, "rows": rows, "bottom": bottom,
        "max_rate": max_rate, "figs": figs, "flagged": flagged, "window": window,
        "cgl_as_of": cgl_as_of, "obs_as_of": obs_as_of,
        "obs_source": SOURCE_LABEL.get(observed_src or "", observed_src),
        "tiers": tier_table(session, resort, ry, cols, by_key, units) if ry else [],
        "md": md, "mdy": mdy,
    }


def tier_table(session, resort, ry, cols, by_key, units) -> list[dict]:
    minimums = {t.tier: t.minimum_stay for t in session.scalars(
        select(ResortTier).where(ResortTier.resort_id == resort.id))}
    groups: dict[str, list[WeekCol]] = defaultdict(list)
    for wc in cols:
        if wc.week.year == ry.year and wc.week.tier:
            groups[wc.week.tier].append(wc)
    out = []
    for tier in TIER_ORDER:
        wcs = groups.get(tier)
        if not wcs:
            continue
        spans = runs([wc.week.week_number for wc in wcs])
        by_n = {wc.week.week_number: wc.week for wc in wcs}
        weeks_txt = ", ".join(f"{a}" if a == b else f"{a}–{b}" for a, b in spans)
        dates_txt = "; ".join(f"{md(by_n[a].start_date)}–{md(by_n[b].end_date)}" for a, b in spans)
        rates = [float(wc.week.rate) for wc in wcs if wc.week.rate]
        held = listed = 0
        for wc in wcs:
            for u in units:
                c = by_key.get((u.code, wc.week.year, wc.week.week_number))
                if c and is_hoa(c.holder):
                    held += 1
                    listed += 1 if c.open_nights else 0
        out.append({"tier": tier, "name": TIER_NAME[tier], "weeks": weeks_txt, "dates": dates_txt,
                    "lo": min(rates) if rates else None, "hi": max(rates) if rates else None,
                    "held": held, "listed": listed, "minimum": minimums.get(tier) or ""})
    return out
