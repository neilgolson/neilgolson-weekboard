"""Seed importer (spec 6.1).

Loads one resort from three files in a seed folder:

  resort.json                    resort config: names, years, labels, units, meetings
  rental-unit-calendar-2027.csv  observed layer, holders, weeks, tiers, rates
  artifact-cgl-status.csv        confirmed layer (CGL statuses shown in the artifact)

Every cell change writes an event, inside one batch, in one transaction.

    python -m app.importers.seed seed/          # load
    python -m app.importers.seed seed/ --reset  # drop this resort's data and reload
    python -m app.importers.seed seed/ --if-empty  # deploys: load only into an empty database
"""
from __future__ import annotations

import argparse
import csv
import json
from datetime import date, datetime, time, timezone
from pathlib import Path

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.models import (
    Batch, BoardMeeting, Event, Org, Resort, ResortTier, ResortWeek, ResortYear, Unit, UnitWeek,
)

NPU_HOLDER = {"HOA": "hoa", "AR": "hoa_ar", "": "owner"}
CALENDAR_CSV = "rental-unit-calendar-2027.csv"
STATUS_CSV = "artifact-cgl-status.csv"


class SeedError(Exception):
    pass


def _at(d: date) -> datetime:
    """Events from a dated source are stamped at noon UTC on that date."""
    return datetime.combine(d, time(12), tzinfo=timezone.utc)


def load(session: Session, seed_dir: Path | str, reset: bool = False) -> Batch:
    seed_dir = Path(seed_dir)
    cfg = json.loads((seed_dir / "resort.json").read_text())
    rc = cfg["resort"]

    existing = session.scalar(select(Resort).where(Resort.slug == rc["slug"]))
    if existing and not reset:
        raise SeedError(f"Resort '{rc['slug']}' already loaded. Use --reset to reload it.")
    if existing:
        _drop_resort(session, existing)

    org = session.scalar(select(Org).where(Org.name == cfg["org"]["name"]))
    if not org:
        org = Org(name=cfg["org"]["name"])
        session.add(org)
        session.flush()

    resort = Resort(org_id=org.id, name=rc["name"], short_name=rc["short_name"], slug=rc["slug"],
                    timezone=rc["timezone"], checkin_weekday=rc["checkin_weekday"])
    session.add(resort)
    session.flush()

    for y in cfg["years"]:
        session.add(ResortYear(
            resort_id=resort.id, year=y["year"],
            week1_start=date.fromisoformat(y["week1_start"]) if y.get("week1_start") else None,
            hoa_weeks_carried=y.get("hoa_weeks_carried"), dues_forgiven=y.get("dues_forgiven"),
            rental_budget=y.get("rental_budget")))
    fw = cfg.get("flag_window")
    if fw:
        session.flush()
        ry = session.get(ResortYear, (resort.id, fw["year"]))
        ry.flag_first_week, ry.flag_last_week, ry.flag_label = fw["first_week"], fw["last_week"], fw["label"]
    for tier, minimum in cfg.get("tier_minimums", {}).items():
        session.add(ResortTier(resort_id=resort.id, tier=tier, minimum_stay=minimum))
    for d in cfg.get("board_meetings", []):
        session.add(BoardMeeting(resort_id=resort.id, date=date.fromisoformat(d)))

    batch = Batch(resort_id=resort.id, source="seed",
                  description=f"Seed from {CALENDAR_CSV} and {STATUS_CSV}")
    session.add(batch)
    session.flush()

    rows = list(csv.DictReader(open(seed_dir / CALENDAR_CSV, newline="")))
    labels = cfg.get("week_labels", {})
    obs = cfg["observed"]
    observed_at = date.fromisoformat(obs["as_of"])

    units: dict[str, Unit] = {}
    unit_meta = cfg.get("units", {})
    for code in sorted({r["unit"] for r in rows}, key=lambda c: (len(c), c)):
        meta = unit_meta.get(code, {})
        u = Unit(resort_id=resort.id, code=code, sort_order=len(units),
                 airbnb_id=meta.get("airbnb_id"), heritage_id=meta.get("heritage_id"))
        session.add(u)
        units[code] = u

    weeks: dict[tuple[int, int], ResortWeek] = {}
    for r in rows:
        key = (int(r["year"]), int(r["resort_week"]))
        if key in weeks:
            continue
        weeks[key] = ResortWeek(
            resort_id=resort.id, year=key[0], week_number=key[1],
            start_date=date.fromisoformat(r["week_start"]), end_date=date.fromisoformat(r["week_end"]),
            tier=r["tier"] or None, label=labels.get(str(key[0]), {}).get(str(key[1])),
            rate=float(r["week_rate"]) if r["week_rate"] else None,
            rate_source=r.get("rate_source") or None)
        session.add(weeks[key])
    session.flush()

    cells: dict[tuple[str, int, int], UnitWeek] = {}
    pending: list[tuple[UnitWeek, list[tuple[str, str, str, datetime]]]] = []
    for r in rows:
        if r["npu_status"] not in NPU_HOLDER:
            raise SeedError(f"Unknown npu_status {r['npu_status']!r} for unit {r['unit']} week {r['resort_week']}")
        status = r["status"]
        nights = int(r["open_nights"] or 0)
        holder = NPU_HOLDER[r["npu_status"]]
        listed = not status.endswith("_closed")
        cell = UnitWeek(unit_id=units[r["unit"]].id, resort_week_id=weeks[(int(r["year"]), int(r["resort_week"]))].id,
                        holder=holder, listed=listed, open_nights=nights,
                        observed_at=observed_at, observed_source=obs["source"])
        session.add(cell)
        cells[(r["unit"], int(r["year"]), int(r["resort_week"]))] = cell
        when = _at(observed_at)
        pending.append((cell, [("holder", holder, "seed", when),
                               ("listed", str(listed).lower(), "seed", when),
                               ("open_nights", str(nights), "seed", when)]))

    status_rows = list(csv.DictReader(open(seed_dir / STATUS_CSV, newline="")))
    for s in status_rows:
        key = (s["unit"], int(s["year"]), int(s["resort_week"]))
        cell = cells.get(key)
        if cell is None:
            raise SeedError(f"Status row for a cell that isn't on the calendar: {key}")
        as_of = date.fromisoformat(s["as_of"])
        cell.status, cell.status_source, cell.status_as_of = s["status"], s["source"], as_of
        cell.note = s.get("note") or None
        event_source = "cgl_email" if s["source"] == "cgl_email" else "seed"
        events = [("status", s["status"], event_source, _at(as_of))]
        if cell.note:
            events.append(("note", cell.note, event_source, _at(as_of)))
        pending.append((cell, events))

    session.flush()
    n_events = 0
    for cell, events in pending:
        for field, new, source, when in events:
            session.add(Event(unit_week_id=cell.id, field=field, old_value=None, new_value=new,
                              source=source, batch_id=batch.id, created_at=when))
            n_events += 1
    batch.rows_read = len(rows) + len(status_rows)
    batch.rows_changed = len(cells)
    session.flush()
    return batch


def _drop_resort(session: Session, resort: Resort) -> None:
    unit_ids = select(Unit.id).where(Unit.resort_id == resort.id)
    cell_ids = select(UnitWeek.id).where(UnitWeek.unit_id.in_(unit_ids))
    session.execute(delete(Event).where(Event.unit_week_id.in_(cell_ids)))
    session.execute(delete(UnitWeek).where(UnitWeek.unit_id.in_(unit_ids)))
    session.execute(delete(Batch).where(Batch.resort_id == resort.id))
    session.execute(delete(ResortWeek).where(ResortWeek.resort_id == resort.id))
    session.execute(delete(Unit).where(Unit.resort_id == resort.id))
    session.execute(delete(ResortYear).where(ResortYear.resort_id == resort.id))
    session.execute(delete(BoardMeeting).where(BoardMeeting.resort_id == resort.id))
    session.execute(delete(ResortTier).where(ResortTier.resort_id == resort.id))
    session.delete(resort)
    session.flush()


def main() -> None:
    from app.db import SessionLocal
    from app.metrics import check_seed

    p = argparse.ArgumentParser()
    p.add_argument("seed_dir")
    p.add_argument("--reset", action="store_true")
    p.add_argument("--if-empty", action="store_true", help="do nothing if any resort is loaded (for deploys)")
    a = p.parse_args()
    with SessionLocal.begin() as s:
        if a.if_empty and s.scalar(select(Resort.id).limit(1)):
            print("A resort is already loaded; skipping seed.")
            return
        batch = load(s, a.seed_dir, reset=a.reset)
        problems = check_seed(s, json.loads((Path(a.seed_dir) / "resort.json").read_text()))
        if problems:
            raise SeedError("Seed doesn't reproduce the artifact's figures:\n  " + "\n  ".join(problems))
        print(f"Loaded batch {batch.id}: {batch.rows_read} rows read, {batch.rows_changed} cells")


if __name__ == "__main__":
    main()
