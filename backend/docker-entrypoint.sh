#!/bin/sh
# Normalises a provider URL (postgres://..., ?sslmode=require) for asyncpg, migrates, optionally seeds the demo, serves.
set -e
if [ -n "$DATABASE_URL" ]; then
  DATABASE_URL=$(printf '%s' "$DATABASE_URL" | sed -e 's#^postgres://#postgresql+asyncpg://#' -e 's#^postgresql://#postgresql+asyncpg://#' -e 's#sslmode=#ssl=#' -e 's#&channel_binding=[a-z]*##' -e 's#channel_binding=[a-z]*&##')
  export DATABASE_URL
fi
python -m alembic upgrade head
# Demo data only on request, only outside production, and with a password YOU provide.
if [ "$DEMO_SEED" = "1" ]; then
  python -m app.cli seed-demo --password-env DEMO_PRINCIPAL_PASSWORD
fi
exec python -m uvicorn app.main:create_app --factory --host 0.0.0.0 --port "${PORT:-8000}"
