#!/usr/bin/env bash
# Minimal single-command dev start: colocated worker_mode (the default),
# in-memory queue/storage. For the real Termux two-process/Redis
# deployment, use scripts/termux_setup.sh instead.
set -e
cd "$(dirname "$0")/.."
uvicorn apps.api.main:app --host 0.0.0.0 --port 8000 --reload
