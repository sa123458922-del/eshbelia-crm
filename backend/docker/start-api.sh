#!/bin/sh
# API container entrypoint: apply migrations, then serve.
set -eu

echo "Applying database migrations..."
alembic upgrade head

if [ "${API_RELOAD:-false}" = "true" ]; then
  exec uvicorn app.main:app --host 0.0.0.0 --port 8000 --reload --reload-dir app --no-access-log
fi

exec uvicorn app.main:app \
  --host 0.0.0.0 --port 8000 \
  --workers "${API_WORKERS:-2}" \
  --proxy-headers --forwarded-allow-ips="*" \
  --no-access-log
