#!/usr/bin/env bash
set -euo pipefail

# The App Service deployment package retains the repository's directory layout.
cd "$(dirname "${BASH_SOURCE[0]}")/../../backend"
: "${OPTIVARYN_ALLOWED_HOSTS:?Set the exact App Service hostname}"
: "${OPTIVARYN_ALLOWED_ORIGINS:?Set the exact HTTPS origin}"
: "${OPTIVARYN_DATA_DIR:?Set a dedicated SQLite-compatible runtime directory}"
: "${OPTIVARYN_MODELS_DIR:?Set a dedicated model directory}"

python -m scripts.download_model
exec python -m uvicorn app.main:app --host 0.0.0.0 --port "${PORT:-8000}" \
  --workers 1 --no-server-header --no-access-log --no-proxy-headers
