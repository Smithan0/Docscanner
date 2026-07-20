# DocScanner Restructuring Summary

This records what changed in the move from the exported `docscanner_backend/app/`
+ `docscanner_engine/engine/` codebase to the documented `apps/`+`packages/`
layout, per the decision made in `DOCSCANNER_DISCOVERY_AUDIT_AND_V2.1_REVIEW.md`.
Everything below was verified against the actual test suite (30 tests,
all passing) — nothing here is unverified.

---

## 1. Pure relocation (logic unchanged, only moved and re-imported)

| Old | New |
|---|---|
| `engine/scanner_engine.py` | `packages/engine/pipeline.py` |
| `engine/{models,exceptions}.py` | `packages/engine/{models,exceptions}.py` |
| `engine/{preprocessor,detector,perspective,ocr,pdf_generator}.py` | `packages/engine/stages/{preprocessing,boundary_detection,perspective_correction,ocr,pdf_export}.py` |
| `app/models/job.py` | `packages/jobs/models.py` |
| `app/queue/base.py` | `packages/queue/backend.py` |
| `app/queue/{memory_queue,redis_queue}.py` | `packages/queue/{memory_queue,redis_queue}.py` |
| `app/storage/base.py` | `packages/storage/backend.py` |
| `app/storage/{filesystem_backend,s3_backend,migrate}.py` | `packages/storage/{filesystem_store,s3_store,migrate}.py` |
| `app/services/job_service.py` | `apps/api/services/job_service.py` |
| `app/worker/worker.py` | `apps/worker/processor.py` |
| `app/worker/sweeper.py` | `apps/worker/sweeper.py` |
| `app/api/v1/routers/scan.py` | `apps/api/routers/uploads.py` (also renamed the route, see §3) |
| `app/api/v1/routers/jobs.py` | `apps/api/routers/jobs.py` |
| `app/main.py` | `apps/api/main.py` |
| `index.html`, `styles.css` | `frontend/` |
| `frontend-entrypoint.sh` | `scripts/` (unchanged — its `/api/v1` default was already correct) |

## 2. Reconstructed (referenced by existing code, not present in the export)

- **`apps/api/dependencies.py`** — `get_service()` and `get_tenant_id()`. Initial draft assumed a hardcoded tenant constant; corrected once `tests/integration/test_end_to_end.py`'s tenant-isolation assertion (`x-api-key: tenant-beta` must not see a job created under `tenant-alpha`) made it clear `get_tenant_id` reads the `x-api-key` header. Not authentication — no signature verification, just an opaque per-request ownership key, consistent with the charter's auth-deferred-to-Phase-8+ stance.
- **`apps/api/schemas/job.py`** — `JobCreateResponse`, `JobStatusResponse`, `JobResultResponse`. Field names read directly off how each router already constructed its response objects.

## 3. Deliberate changes beyond pure relocation

- **Route prefix `/v1` → `/api/v1`**, matching every governing doc.
- **`POST /v1/scan` renamed to `POST /api/v1/jobs`** — the documented contract (Build Phase Prompts, Phase 3) is a single resource-oriented `/api/v1/jobs` endpoint, not an action-oriented `/scan` verb. `GET /jobs/{id}` and `GET /jobs/{id}/result` are kept as two endpoints (status vs. full result) since the blueprint doesn't forbid the split and it's a reasonable, already-working design.
- **`packages/security` created** (`validation.py`, `sanitization.py`) — did not exist before; validation was inline in the router. Two real fixes came with this:
  - Pixel-dimension checking now happens via a Pillow **header-only** probe *before* any `cv2.imdecode()` call, closing the decompression-bomb gap identified in the audit (previously, the dimension ceiling was checked only *after* a full OpenCV decode, inside the engine). The engine keeps its own internal check too — intentional defense-in-depth, not redundancy, since the engine must stay safely callable on its own.
  - **EXIF stripping is now wired in** (`JobService.create_job` calls `strip_exif` before persisting), which previously didn't exist anywhere in the codebase.
- **Composition root split**: `apps/api/container.py` (engine-free) and `apps/worker/container.py` (builds the engine), sharing backend selection via a new `packages/config/backends.py` factory. This is what makes "apps/api Docker image has zero OpenCV/Tesseract dependency" achievable — see `tests/api/test_engine_boundary.py` for the machine-verified check, and that test's docstring for the one documented, narrow exception (see §5).
- **`packages/config/settings.py` migrated from a hand-rolled frozen dataclass to `pydantic-settings`** — same field names, same env var names, same defaults; a mechanical swap to match the documented tech stack decision.
- **New `worker_mode` setting** (`colocated` default / `standalone`) — resolves a real, concrete contradiction found in the original `termux_setup.sh`: that script instructed running `apps/api` and `apps/worker` as two separate OS processes, which cannot work against the in-memory queue/store backends (each process would get its own separate instance). `colocated` mode preserves the original single-process MVP behavior (and keeps the integration test working unmodified); `standalone` mode is what the fixed `termux_setup.sh` now actually uses, paired with `DOCSCANNER_QUEUE_BACKEND=redis`.
- **`apps/worker/main.py` created** — didn't exist before; `termux_setup.sh` already referenced `python -m apps.worker.main` as if it did.
- **`JobRepository.list_stale()` added** to the abstract interface (+ `InMemoryJobRepository` implementation) so `StaleJobSweeper` no longer reaches into `_lock`/`_store` private internals of a concrete class it wasn't even typed against. This was a real Phase-3-migration blocker flagged in the audit — a Postgres-backed `JobRepository` would have had no equivalent private attributes to break in the same way.
- **`packages/observability/logging.py` added** — a single, idempotent `configure_logging()` call site. Doesn't change any of the existing `logging.getLogger("docscanner.*")` call sites, just gives them one shared, consistent format instead of each entrypoint hand-rolling its own `basicConfig()`.

## 4. Real bug found and fixed via testing

**`RedisQueue.dequeue()`'s timeout handling.** The original code did
`timeout=int(timeout or 0) or None` — any fractional timeout below 1.0
truncates to `int(0)`, and `0 or None` evaluates to `None`, which tells
Redis's `BRPOPLPUSH` to block forever. `settings.worker_dequeue_timeout_seconds`
defaults to `1.0` (safe by luck), but any sub-second value — including the
`0.1` this restructuring's own test suite reasonably tried to use to keep
tests fast — would hang indefinitely. Fixed to pass the float through
directly (Redis 6.0+ and redis-py both support fractional timeouts).
Caught because `tests/jobs/test_redis_queue.py` is new: the original
codebase shipped this module with zero test coverage (its own docstring
said as much).

## 5. One judgment call, explicitly flagged rather than silently resolved

`apps/api/main.py`'s lifespan contains a settings-gated import of
`apps.worker` (and therefore `packages.engine`) for the MVP "colocated"
convenience — the one place in `apps/api` that references the engine at
all. `tests/api/test_engine_boundary.py` enforces a strict, unconditional
AST scan over every other file under `apps/api`, and checks `main.py`
separately: importing it without running its lifespan must not load
cv2/pytesseract/packages.engine into the process (verified in a
subprocess, confirmed passing). The alternative — never letting `main.py`
reference `apps.worker` at all — would mean the single-process MVP
convenience (and the existing integration test's `TestClient` pattern)
couldn't work without a separate bootstrap process, which seemed like a
worse trade for Phase 1/2. Worth revisiting if this reasoning doesn't
hold up under scrutiny.

## 6. Naming decision NOT taken

Blueprint V2 calls the jobs abstraction `JobStore`, with an additional
transition-history contract (`record_transition()`/`get_history()`) that
isn't implemented anywhere in the actual code. This restructuring kept
the existing class name `JobRepository` and did **not** add
transition-history tracking — that's new functionality beyond a
relocation pass, not something covered by "restructure to match the
docs." Flagged here as a real, separate gap for the next round of work
(alongside the V2.1 refinement work already queued).

## 7. Gaps this pass does NOT close (found during the work, deliberately not fixed)

- **Frontend JS is missing entirely.** `index.html` references `api.js`,
  `poller.js`, `app.js`, `config.js` — none were in the original export.
  Not reconstructed here: unlike `dependencies.py`/`schemas/job.py`, there's
  no router code to read the intended behavior off of, so writing these
  would be speculation about polling intervals, backoff schedule, and DOM
  structure rather than reconstruction from evidence.
- **HEIC support is currently broken, silently.** `image/heic` is in
  `ALLOWED_CONTENT_TYPES` (carried over from the original `scan.py`), but
  plain Pillow can't decode HEIC without the optional `pillow-heif` plugin,
  and OpenCV can't either. A real iPhone HEIC upload would currently fail
  validation with a "could not identify image format" error, not a clean
  "unsupported format" message. Fixing this means either adding a new
  dependency (`pillow-heif`) or removing HEIC from the allowlist — both are
  judgment calls outside a pure restructuring pass's scope.
- **`packages/storage/backend.py`'s `get_url()` returns `None` for
  FilesystemStorage** — `JobResultResponse.result_url` is therefore a raw
  storage key today, not a fetchable URL, for the default backend. Works
  as documented, just worth knowing before wiring a real frontend against it.
- **No CI configuration.** Tests run locally; nothing runs them
  automatically yet.

## 8. Verification

```
$ pytest
30 passed in ~7s
```

Covers: engine no-exception contract (happy path, detection fallback,
corrupt/empty input), edge validation (including the cv2.imdecode-must-not-
be-called proof for both corrupt files and oversized dimensions), EXIF
stripping, filename sanitization, filesystem + S3 (moto) storage parity,
the checksum-verified migration tool, in-memory job repository + the new
`list_stale()`, the sweeper's requeue and permanent-failure paths, Redis
queue (fakeredis) including the timeout bug fix, the full HTTP
upload→poll→result flow with tenant isolation, worker infra-failure retry,
worker terminal-failure (no retry), and the api↛engine boundary.
