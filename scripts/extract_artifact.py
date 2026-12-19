"""Rebuild seed files from the artifact's inline data.

The artifact (seed/index.html) carries the full grid in a `const D = {...}`
script block. This writes:

  seed/rental-unit-calendar-2027.csv   observed layer, one row per unit-week
  seed/artifact-cgl-status.csv         confirmed statuses shown in the artifact

Run only if the original CSV isn't available. If Neil drops the original
rental-unit-calendar-2027.csv into /seed, use that instead.

    python scripts/extract_artifact.py seed/index.html seed/
"""
import csv
import json
import re
import sys
from datetime import date, timedelta
from pathlib import Path

# Artifact override codes -> confirmed status enum, source and as-of date.
OVR = {
    "rented": ("rented", "cgl_email", "2026-12-09"),
    "exch": ("exchange", "cgl_email", "2026-12-09"),
    "maint": ("maintenance", "cgl_email", "2026-12-09"),
    "owner": ("owner_use", "cgl_email", "2026-12-09"),
    "sale": ("for_sale", "cgl_email", "2026-12-09"),
    "up": ("back_up_for_rent", "cgl_email", "2026-12-09"),
    # Heritage-week stays seen on Airbnb calendars, not from CGL.
    "booked": ("rented", "airbnb_calendar", "2026-12-11"),
}


def load_data(html_path):
    text = Path(html_path).read_text(encoding="utf-8")
    m = re.search(r"const D=(\{.*?\});\n", text)
    if not m:
        raise SystemExit("No `const D=` block found in artifact")
    return json.loads(m.group(1))


def main(html_path, out_dir):
    d = load_data(html_path)
    out = Path(out_dir)
    weeks = d["weeks"]
    with open(out / "rental-unit-calendar-2027.csv", "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["unit", "resort_week", "year", "week_start", "week_end", "status",
                    "open_nights", "npu_status", "tier", "week_rate", "rate_source"])
        for u in d["units"]:
            for i, wk in enumerate(weeks):
                status, nights, npu = d["cells"][u][i]
                start = date.fromisoformat(d["wstart"][i])
                w.writerow([u, wk["wn"], wk["yr"], start.isoformat(),
                            (start + timedelta(days=7)).isoformat(), status, nights, npu,
                            wk["tier"], wk.get("rate") or "", wk.get("src") or ""])
    with open(out / "artifact-cgl-status.csv", "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["unit", "year", "resort_week", "status", "source", "as_of", "note"])
        rows = []
        for u, by_i in d["ovr"].items():
            for i, code in by_i.items():
                i = int(i)
                status, source, as_of = OVR[code]
                note = ""
                nights = d.get("bn", {}).get(u, {}).get(str(i))
                if code == "booked":
                    note = f"Heritage week stay, {nights} of 7 nights booked (Airbnb calendar)"
                rows.append([u, weeks[i]["yr"], weeks[i]["wn"], status, source, as_of, note])
        rows.sort(key=lambda r: (r[1], r[2], r[0]))
        w.writerows(rows)
    print("wrote", out / "rental-unit-calendar-2027.csv", "and", out / "artifact-cgl-status.csv")


if __name__ == "__main__":
    main(*sys.argv[1:3])
