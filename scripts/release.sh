#!/bin/sh
# Runs before each Railway deploy: migrate, then seed only if the database is empty.
set -e
python -m alembic upgrade head
python -m app.importers.seed seed/ --if-empty
python -m app.cli ensure-admins
