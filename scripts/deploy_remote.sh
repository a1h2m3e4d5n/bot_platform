#!/bin/sh
set -eu

COMPOSE="docker compose --env-file .env -f docker-compose.production.yml"
NEW_BACKEND="${BACKEND_IMAGE:?BACKEND_IMAGE is required}"
NEW_FRONTEND="${FRONTEND_IMAGE:?FRONTEND_IMAGE is required}"

if [ ! -f .env ]; then
  echo "Production .env file is missing. Create it from .env.example first." >&2
  exit 1
fi

get_env() {
  key="$1"
  sed -n "s/^${key}=//p" .env | tail -n 1
}

set_env() {
  key="$1"
  value="$2"
  if grep -q "^${key}=" .env; then
    sed -i "s|^${key}=.*|${key}=${value}|" .env
  else
    printf '%s=%s\n' "$key" "$value" >> .env
  fi
}

OLD_BACKEND="$(get_env BACKEND_IMAGE || true)"
OLD_FRONTEND="$(get_env FRONTEND_IMAGE || true)"
case "$OLD_BACKEND" in *your-github-user*|CHANGE_ME*|"") OLD_BACKEND="" ;; esac
case "$OLD_FRONTEND" in *your-github-user*|CHANGE_ME*|"") OLD_FRONTEND="" ;; esac

rollback() {
  echo "Deployment failed. Attempting to restore the previous application images..." >&2
  if [ -n "$OLD_BACKEND" ] && [ -n "$OLD_FRONTEND" ]; then
    set_env BACKEND_IMAGE "$OLD_BACKEND"
    set_env FRONTEND_IMAGE "$OLD_FRONTEND"
    $COMPOSE pull || true
    $COMPOSE up -d --remove-orphans || true
    echo "Previous image references restored. Check service logs and database compatibility." >&2
  else
    cp .env.before-deploy .env
    echo "No previous release exists. Restored the original .env file." >&2
  fi
  rm -f .env.before-deploy
}

echo "Saving the previous image references..."
cp .env .env.before-deploy
set_env BACKEND_IMAGE "$NEW_BACKEND"
set_env FRONTEND_IMAGE "$NEW_FRONTEND"

echo "Pulling new images..."
if ! $COMPOSE pull; then
  rollback
  exit 1
fi

echo "Starting new release..."
if ! $COMPOSE up -d --remove-orphans; then
  rollback
  exit 1
fi

echo "Waiting for application health..."
healthy=0
for attempt in $(seq 1 30); do
  if $COMPOSE exec -T backend python -c "import urllib.request; urllib.request.urlopen(urllib.request.Request('http://127.0.0.1:8000/health/', headers={'X-Forwarded-Proto': 'https'}), timeout=4)" \
    && $COMPOSE exec -T frontend wget -q --spider http://127.0.0.1/; then
    healthy=1
    break
  fi
  sleep 5
done

if [ "$healthy" -eq 1 ]; then
  rm -f .env.before-deploy
  echo "Deployment succeeded and health checks passed."
  exit 0
fi

rollback
exit 1
