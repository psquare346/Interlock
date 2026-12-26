#!/bin/sh
# Render start command: migrate, then serve. A failed migration stops here, so
# the deploy is marked failed and Render keeps the previous version running.
# This is a file because Render does not parse a quoted `sh -c "a && b"`
# dockerCommand: it treats the whole string as one program name (exit 127).
set -e
python -m alembic upgrade head
exec python -m uvicorn app.main:app --host 0.0.0.0 --port "${PORT:-8080}"
