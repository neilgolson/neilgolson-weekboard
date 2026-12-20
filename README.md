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
- `ADMIN_EMAILS`: comma-separated addresses made admins on every deploy
- `RESEND_API_KEY`: sends the sign-in emails
- `MAIL_FROM`: the sender, such as `Weekboard <board@neilgolson.com>`. The domain must be verified in Resend.
- `BASE_URL` (optional): the address used in sign-in links. Defaults to the address the request came in on.

## Sign-in and access

Magic links by email. Only addresses in the `app_user` table get a link, and everyone sees the same "check your email" page. Links expire in 15 minutes and work once. Opening a link shows a Sign in button rather than signing in straight away, so mail scanners that open links don't spend them. Sessions last 30 days in an httpOnly cookie. Login requests are rate-limited per IP and per address.

Admins see every resort. Everyone else sees only resorts they have a membership in, with the role `manager` or `board`, checked on every request.

Until the admin Users page exists, manage the allowlist from the command line (on Railway: `railway run` or the service shell):

```bash
python -m app.cli add-user someone@example.com --resort spicebush --role board
```

```bash
python -m app.cli remove-user someone@example.com
```

```bash
python -m app.cli list-users
```

Locally, set `EMAIL_MODE=log` to print sign-in links to the server log instead of sending email.
