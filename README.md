# DocScanner

Document scanning and intelligent document processing. See
`DOCSCANNER_ARCHITECTURE_BLUEPRINT_V2.md` for the full architectural
contract and `DOCSCANNER_BUILD_PHASE_PROMPTS_V1.md` for the phase-by-phase
execution guide — those two documents are the source of truth this
codebase is built against.

## Structure

```
apps/
  api/        FastAPI HTTP layer — never imports packages/engine
    routers/      uploads.py (POST /api/v1/jobs), jobs.py (GET .../{id}, .../{id}/result)
    schemas/       pydantic response models
    services/      JobService — the only cross-backend orchestration point
    container.py    api-only composition root (engine-free)
    dependencies.py FastAPI Depends() providers
    main.py         entrypoint; colocated vs standalone worker_mode, see below
  worker/
    processor.py    Worker / WorkerPool — the only modules allowed to import packages/engine
    sweeper.py       StaleJobSweeper
    container.py     worker-only composition root (builds the engine)
    main.py          standalone process entrypoint: `python -m apps.worker.main`
packages/
  engine/        pure CV/OCR/PDF pipeline, no HTTP/queue/DB awareness
  security/      edge validation + sanitization — runs before storage/engine
  jobs/          JobRecord, JobStatus, JobRepository (+ InMemoryJobRepository)
  queue/         QueueBackend (+ InMemoryQueue, RedisQueue)
  storage/       StorageBackend (+ FilesystemStorage, S3CompatibleStorage, migrate.py)
  config/        settings.py (the only os.environ reader) + backends.py (shared factory)
frontend/       static HTML/CSS/JS UI
scripts/        termux_setup.sh, start_api.sh, frontend-entrypoint.sh
tests/          mirrors the structure above, plus tests/integration
```

## Running locally (quick, single process)

```bash
pip install -r requirements-dev.txt
uvicorn apps.api.main:app --reload
```

`worker_mode` defaults to `colocated`: the API process starts the worker
pool and stale-job sweeper as background threads on startup, using the
default in-memory queue/storage. Good for a fast local loop; not how
`scripts/termux_setup.sh` deploys by default (see below).

## Running as two real processes (Termux / anything closer to production)

Requires Redis (a shared, non-memory queue) — the in-memory backends are
process-local and two separate processes would never see each other's
jobs. `scripts/termux_setup.sh` sets this up end-to-end; the short version:

```bash
export DOCSCANNER_WORKER_MODE=standalone
export DOCSCANNER_QUEUE_BACKEND=redis
uvicorn apps.api.main:app &          # pane 1
python -m apps.worker.main &         # pane 2
```

## Tests

```bash
pytest
```

Notable test: `tests/api/test_engine_boundary.py` is the machine-verified
version of "apps/api never imports packages/engine" — see that file's
docstring for exactly what it checks and why `main.py` is handled
differently from the rest of `apps/api`.

## Configuration

All environment variables are read in exactly one place:
`packages/config/settings.py`. See `.env.example` for the full list.

## History

This structure is the result of a discovery audit and restructuring pass
that reconciled a working `app/`-monolith-plus-standalone-`engine/`
codebase against the documented `apps/`+`packages/` architecture — see
`DOCSCANNER_DISCOVERY_AUDIT_AND_V2.1_REVIEW.md` and
`RESTRUCTURING_SUMMARY.md` for the full record of what moved, what was
fixed, and what's still open.
