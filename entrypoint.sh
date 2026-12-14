#!/bin/sh
set -e

# If /app is empty (e.g. newly mounted empty volume), restore files from template
if [ ! -f /app/pyproject.toml ] && [ ! -f /app/requirements.txt ]; then
    echo "[BACK] No Python project files found in /app, restoring from pre-cloned template..."
    cp -rn /app-template/. /app/ 2>/dev/null || cp -r /app-template/. /app/
fi

# Ensure runtime dependencies from requirements.txt are installed
if [ -f /app/requirements.txt ]; then
    python3 -c "import pymysql, cryptography, httpx" 2>/dev/null || pip install --no-cache-dir -r /app/requirements.txt
fi

# Ensure .env exists in /app if missing
if [ ! -f /app/.env ] && [ -f /app/.env.example ]; then
    echo "[BACK] Initializing .env from .env.example..."
    cp /app/.env.example /app/.env
fi

export HOST=${HOST:-0.0.0.0}
export PORT=${PORT:-8000}
export WATCHFILES_FORCE_POLLING=${WATCHFILES_FORCE_POLLING:-true}

echo "[BACK] Starting backend server with Uvicorn hot reload on ${HOST}:${PORT}..."
exec "$@"
