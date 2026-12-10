#!/usr/bin/env bash
# Render start command (also works locally): migrate, seed if empty, serve.
set -euo pipefail
cd "$(dirname "$0")"
export DATASET_DIR="${DATASET_DIR:-$(cd .. && pwd)/dataset/ESTARA_DEMO_DATA}"
python -m alembic upgrade head
python -m app.demo.seed --auto
exec python -m uvicorn app.main:app --host 0.0.0.0 --port "${PORT:-8000}" --proxy-headers --forwarded-allow-ips='*'
