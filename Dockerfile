FROM python:3.12-slim

WORKDIR /app/backend

COPY backend/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY backend/ .
COPY frontend/ /app/frontend/

EXPOSE 8080

# Serve only. Schema migration is deliberately NOT here: on Fly it is the
# `release_command` in fly.toml, so it runs once per deploy in its own machine
# and a failure aborts the rollout rather than leaving one machine migrating
# while another serves. docker-compose does the migrate-then-serve pair in its
# own `command:` for the same reason. Non-SQLite schema is Alembic-managed
# (SCALE.md D1); on SQLite, init_db still handles DDL at startup.
CMD ["python", "-m", "uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8080"]
