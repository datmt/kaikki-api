#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "${BASH_SOURCE[0]}")"

uv sync

exec uv run uvicorn app:app --host 0.0.0.0 --port "${PORT:-8000}" --reload
