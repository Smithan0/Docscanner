#!/data/data/com.termux/files/usr/bin/bash
# DocScanner — Termux local dev bootstrap
#
# Reality check before you run this: Termux has no Docker daemon (no root,
# no kernel namespace support), so this script runs every service as a
# plain OS process under tmux, not as containers. Dockerization (Phase 7 §3)
# targets CI/staging/prod, not this environment.
#
# Runs apps/api and apps/worker as genuinely separate OS processes, backed
# by Redis (not the in-memory queue/store) — that's what makes process
# separation actually work; two processes sharing an in-memory queue would
# each see an empty queue. See packages/config/settings.py's `worker_mode`
# docstring for the colocated-vs-standalone distinction this script relies on.
set -e

echo "==> Updating Termux packages"
pkg update -y && pkg upgrade -y

echo "==> Installing system dependencies"
# clang/cmake/libjpeg-turbo: build deps some opencv wheels still need on aarch64
# tesseract: OCR engine binary that pytesseract shells out to
# redis: local queue backend, matches prod's Redis without needing a container
pkg install -y python clang cmake libjpeg-turbo tesseract redis tmux git

echo "==> Creating virtual environment"
python -m venv .venv
source .venv/bin/activate

echo "==> Installing Python dependencies"
pip install --upgrade pip
# API deps only need FastAPI/Pydantic/redis-py — kept separate from worker
# deps so a Termux-only API dev loop never needs OpenCV at all.
pip install -r apps/api/requirements.txt

# Worker deps pull in opencv-python-headless + pytesseract. If a prebuilt
# aarch64 wheel isn't available on PyPI/piwheels for your Termux Python
# version, this step will attempt a source build, which is slow on-device.
# If it fails or times out, see the fallback note at the bottom of this file.
pip install -r apps/worker/requirements.txt

echo "==> Starting Redis"
redis-server --daemonize yes

echo "==> Setup complete."
echo ""
echo "Next steps (recommended: run each in its own tmux pane/window)."
echo "This deployment uses standalone worker_mode + Redis, so the API and"
echo "worker are genuinely independent processes sharing state through Redis:"
echo ""
echo "  tmux new -s docscanner"
echo "  # pane 1"
echo "  export DOCSCANNER_WORKER_MODE=standalone"
echo "  export DOCSCANNER_QUEUE_BACKEND=redis"
echo "  source .venv/bin/activate && uvicorn apps.api.main:app --host 0.0.0.0 --port 8000 --reload"
echo "  # pane 2 (ctrl-b c for new window)"
echo "  export DOCSCANNER_WORKER_MODE=standalone"
echo "  export DOCSCANNER_QUEUE_BACKEND=redis"
echo "  source .venv/bin/activate && python -m apps.worker.main"
echo "  # pane 3 — serve the static frontend"
echo "  cd frontend && python -m http.server 8080"
echo ""
echo "API:      http://localhost:8000"
echo "Frontend: http://localhost:8080"
echo ""
echo "Quick single-process alternative (no Redis, no separate worker pane —"
echo "good for a fast local check, NOT how this script deploys by default):"
echo "  uvicorn apps.api.main:app --reload    # worker_mode defaults to colocated"
echo ""
echo "Fallback if opencv-python-headless fails to install on-device:"
echo "  Point STORAGE_BACKEND=filesystem and run the API + Redis locally,"
echo "  but run apps/worker against a remote dev box or a Render/Railway"
echo "  staging worker instead of building OpenCV on your phone's CPU."
