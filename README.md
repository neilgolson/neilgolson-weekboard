# Weekboard

Shows a timeshare resort's weeks by unit: who holds each week and what happened to it. The build spec is [SPEC.md](SPEC.md). Phase 1 is one resort. Its name and data live in `/seed`, not in the code.

## Run it locally

Needs Python 3.13 and Postgres.

```bash
python -m venv .venv && .venv/bin/pip install -r requirements-dev.txt
```

```bash
export DATABASE_URL=postgresql://weekboard:weekboard@localhost/weekboard
```

```bash
.venv/bin/alembic upgrade head && .venv/bin/python -m app.importers.seed seed/
```

```bash
.venv/bin/uvicorn app.main:app --reload
```

Then open http://localhost:8000.

Tests run against a separate database, set with `TEST_DATABASE_URL` (default `weekboard_test` on localhost):

```bash
.venv/bin/pytest
```

## Layout

- `app/models.py`: the data model (spec section 4)
- `app/status.py`: how the observed and confirmed layers become one grid color
- `app/metrics.py`: figures and the seed self-check
- `app/grid.py`, `app/templates/grid.html`: the grid page
- `app/importers/seed.py`: the seed loader (spec 6.1)
- `seed/`: source files. `index.html` is the artifact, the visual spec.
- `scripts/extract_artifact.py`: rebuilds the seed CSVs from the artifact's inline data

## Seed data

The original `rental-unit-calendar-2027.csv` wasn't available, so `seed/rental-unit-calendar-2027.csv` and `seed/artifact-cgl-status.csv` were rebuilt from the data inside `seed/index.html` by `scripts/extract_artifact.py`. The calendar CSV uses the spec's column layout plus a `rate_source` column. If you drop in the original CSV, the loader takes it as is.

The loader checks itself against the artifact's figures (`artifact_check` in `seed/resort.json`). If the numbers don't match, the load fails and nothing is written.

## Deploy (Railway)

Railway service settings (set on the service, not in a config file):

- Pre-deploy command: `sh scripts/release.sh`. It migrates, then seeds only if the database is empty.
- Start command: `uvicorn app.main:app --host 0.0.0.0 --port $PORT --proxy-headers --forwarded-allow-ips '*'`
- Healthcheck path: `/healthz`

Variables:

- `DATABASE_URL`: from the Railway Postgres service
- `SITE_USER`, `SITE_PASSWORD`: a temporary shared login until magic links land in M2. With `SITE_USER` set and no password, the site refuses everyone. With neither set, it's open.
