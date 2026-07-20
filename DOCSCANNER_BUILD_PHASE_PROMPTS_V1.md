# DocScanner Build Phase Prompts — V1

**Purpose:** This document converts `DOCSCANNER_ARCHITECTURE_BLUEPRINT_V2.md` into standalone execution prompts for an AI coding agent. Each phase is self-contained, buildable, and testable before the next begins.

**Source of truth:** `DOCSCANNER_ARCHITECTURE_BLUEPRINT_V2.md`. If any instruction below appears to conflict with it, the blueprint wins and the conflict should be raised, not silently resolved.

---

## Rules For Any Future Coding Agent

Before starting *any* phase below, the agent must:

1. **Inspect existing code before modifying.** Never assume a phase is starting from a clean slate — read what's actually on disk first.
2. **Follow the blueprint as the architectural contract.** Folder structure, component responsibilities, and phase boundaries in Blueprint V2 are not suggestions.
3. **Explain significant architectural decisions** made while implementing — especially any point where the blueprint under-specifies something and a judgment call is required.
4. **Avoid unnecessary dependencies.** If a phase's scope doesn't require a new library, don't add one "while you're in there."
5. **Write tests before claiming completion.** A phase is not done because code was written; it's done because its Validation Requirements pass.
6. **Preserve backward compatibility.** Once `/api/v1` exists, its contract is additive-only.
7. **Stop and request clarification when requirements conflict** — e.g., if a phase's Forbidden Actions and Implementation Scope appear to require the same thing, stop rather than guess.
8. **Never sacrifice architecture quality for speed.** A phase that "works" but violates a stated boundary (e.g., API importing the engine) is not complete — it's a regression.

---

## Phase 0 — Environment Validation and Repository Foundation

### Mission
Establish that the target environment (Termux on Android) can actually run the required native dependencies, and scaffold the repository shape defined in Blueprint V2 Section 4. Nothing above this phase can be trusted if the platform itself can't import OpenCV and Tesseract — this phase exists to fail fast, cheaply, before any pipeline logic is written.

### Context Provided To Claude
- Read the existing repository first. If it's empty, this is the initial scaffold. If a partial structure already exists, inspect it and reconcile rather than overwrite.
- Treat `DOCSCANNER_ARCHITECTURE_BLUEPRINT_V2.md` as the sole architectural source of truth.
- Do not implement business logic in this phase — this is environment and scaffolding only.

### Implementation Scope
- **Folders created:** the full top-level tree from Blueprint V2 Section 4 (`apps/api`, `apps/worker`, `packages/engine`, `packages/security`, `packages/observability`, `packages/jobs`, `packages/queue`, `packages/storage`, `packages/config`, `frontend/`, `tests/`, `scripts/`).
- **Components created:** `packages/config/settings.py` (pydantic-settings, minimal fields only), a near-empty `container.py` stub, `apps/api/main.py` with a single `/health` route, `scripts/start_api.sh` stub.
- **Components modified:** none.
- **Dependencies introduced:** `fastapi`, `uvicorn`, `pydantic-settings`, `opencv-python-headless`, `pytesseract`, `img2pdf` — installed and import-checked only; not yet used by any logic.

### Engineering Instructions
- `packages/config/settings.py` is the only module that reads `os.environ` — establish this pattern now even though there's little to configure yet.
- Sub-packages that belong to later phases (`security`, `observability`, `jobs`, `queue`, `storage`, `engine`) should exist as directories with `__init__.py` only — no logic inside them yet.
- Execute the full Phase 0 Hardware Validation Checklist from Blueprint V2 Section 12 and record actual results, not assumptions.

### Forbidden Actions
- No CV/OCR/PDF pipeline logic.
- No job, queue, or storage logic.
- No authentication.
- No Redis, S3, or Docker.
- Do not skip the hardware checklist or assume a step "will probably pass."

### Validation Requirements
- `import cv2, pytesseract, fastapi, pydantic_settings` succeed in the Termux venv — show the command and its output.
- `tesseract --version` runs successfully.
- `uvicorn apps.api.main:app` boots; `GET /health` returns `200 {"status": "ok"}`.
- Hardware checklist results (peak memory on a representative image, stage-by-stage latency placeholder, available storage) are recorded in the repo, not just stated.

### Exit Criteria
Folder structure matches Blueprint V2 Section 4 exactly. All native dependencies import successfully on-device. `/health` responds. No business logic exists yet anywhere in the repo.

---

## Phase 1 — Security Boundary + Document Processing Engine

### Mission
Build the two things that must exist before any untrusted input is processed: input validation/sanitization (`packages/security`) and the actual CV/OCR/PDF pipeline (`packages/engine`) — fully decoupled from each other and from any concept of "job" or "HTTP request."

### Context Provided To Claude
- Read `packages/config` and the Phase 0 scaffold before writing anything.
- `packages/engine` and `packages/security` must have zero dependency on each other's internals — they compose only at a future boundary (Phase 3's API layer), not here.
- Do not modify the Phase 0 scaffold except to fill in the directories it already created.

### Implementation Scope
- **Folders affected:** `packages/security/{validation.py, sanitization.py}`, `packages/engine/{pipeline.py, models.py, stages/*}`, `tests/engine/`, `tests/security/`, `tests/fixtures/`.
- **Components created:** `ProcessingResult`/stage-result data models; `DocumentScannerEngine.process()` orchestrator; five stage modules (boundary detection, perspective correction, enhancement, OCR, PDF export); `validation.py` (file-type allowlist, max size, max pixel dimensions); `sanitization.py` (EXIF stripping, filename/path sanitization).
- **Dependencies introduced:** none beyond what Phase 0 already installed.

### Engineering Instructions
- `DocumentScannerEngine.process()` must never raise. Every failure becomes a per-stage status inside `ProcessingResult` — this is a hard contract, not a best-effort goal.
- Contour/boundary detection runs on a downscaled working copy; the perspective warp is applied to the full-resolution original — this is a performance requirement, not an optimization to skip.
- Define stage interfaces (an abstract base or protocol) before writing concrete stage implementations.
- Validation and sanitization must run, and be provably capable of rejecting bad input, before any engine stage is ever invoked — write a test that proves a malformed fixture never reaches `cv2.imread`.
- Build a fixture set covering at minimum: a valid document photo, a corrupt file, an empty file, an oversized file, a file with a mismatched extension, and dimensions designed to exceed the configured limit.

### Forbidden Actions
- No FastAPI, no job/queue/storage code.
- No network calls of any kind (no cloud OCR).
- `packages/security` must not import `packages/engine`, and vice versa.
- No retry logic here — retries are a jobs-layer concern (Phase 2).
- Do not create `packages/ai` or any classification/embedding code.

### Validation Requirements
- `pytest tests/engine tests/security` — all green.
- An explicit test proving validation rejects bad input before the pipeline runs.
- An explicit test proving every fixture case (including corrupt/empty/oversized) returns a structured `ProcessingResult` with no unhandled exception and no process crash.

### Exit Criteria
Engine and security are fully unit-tested in isolation, with zero cross-dependency between them and zero dependency on any HTTP or job concept. Actual pipeline latency/memory numbers are now measurable and compared against the Phase 0 baseline.

---

## Phase 2 — Jobs, Queue, Storage, and Observability Foundation

### Mission
Give the system a concept of "work in progress" — job identity, lifecycle, transition history, where results are stored, and enough logging to see what happened — entirely without an HTTP layer yet.

### Context Provided To Claude
- Read `packages/engine` and `packages/security` from Phase 1 before writing anything — this phase calls them, it does not modify their internals.
- Do not rewrite Phase 1 code without explicit justification tied to a genuine defect, not a style preference.

### Implementation Scope
- **Folders affected:** `packages/jobs/{models.py, store.py, memory_store.py}`, `packages/queue/{backend.py, asyncio_queue.py}`, `packages/storage/{backend.py, filesystem_store.py}`, `packages/observability/logging.py`, `apps/worker/{main.py, processor.py}`, `tests/jobs/`.
- **Components created:** `JobRecord`, `JobState` enum (`QUEUED`, `PROCESSING`, `COMPLETED`, `FAILED`, `RETRYING`), abstract `JobStore` with `record_transition()`/`get_history()`, abstract `QueueBackend`, abstract `StorageBackend`, concrete in-memory/asyncio/filesystem implementations, `logging.py` wrapping job-state transitions and engine stage timing into structured log output.
- **Dependencies introduced:** none — stdlib `logging`, `asyncio`, `pathlib` only.

### Engineering Instructions
- Terminal engine failures go straight to `FAILED`; infrastructure-level failures use `RETRYING` with a bounded retry count. This distinction is cheap (an enum value and a counter) and prevents an entire class of stuck-job bugs — it is not "extra infrastructure."
- `JobStore` must persist a transition history, not just current state — this is the audit trail called for in Blueprint V2, achieved without a pub/sub event bus.
- `StorageBackend` keys artifacts as `{tenant_id}/{job_id}/artifact`, with `tenant_id` hardcoded to a constant for now.
- `apps/worker/processor.py` is the only module in the entire codebase allowed to import `packages/engine`. Enforce this now, even though nothing is calling the worker over HTTP yet.
- `container.py` is updated here for the first time to wire real concrete implementations (memory job store, asyncio queue, filesystem storage) — this is the first genuine use of the composition root.
- Logging calls happen in `apps/worker` and `packages/jobs` around calls to the engine, not inside the engine itself — the engine stays instrumentation-agnostic.

### Forbidden Actions
- No SQLite (Phase 6), no Redis, no S3.
- No FastAPI or HTTP routes yet.
- No `metrics.py` or `tracing.py` — logging only, this phase.
- `packages/jobs` and `packages/queue` must not import `packages/engine` directly.

### Validation Requirements
- `pytest tests/jobs` — all green, including a test that drives a job through `QUEUED → PROCESSING → COMPLETED` and another through `QUEUED → PROCESSING → FAILED`, confirming transition history is recorded and queryable in both cases.
- A test that manually enqueues a job, runs the worker loop once (no HTTP involved), and confirms the engine was invoked, an artifact was written to storage, and the job reached `COMPLETED`.
- Inspect log output for at least one job's complete state history.

### Exit Criteria
A job can be created, processed end-to-end by the worker, and its result retrieved from storage — entirely via test code, with zero HTTP surface. `container.py` wires every Phase-0-appropriate backend. No new third-party dependency was introduced.

---

## Phase 3 — Versioned API Layer

### Mission
Expose the job system built in Phase 2 over HTTP under `/api/v1`, with the API layer structurally forbidden from ever importing the engine.

### Context Provided To Claude
- `apps/worker`, `packages/jobs`, `packages/queue`, and `packages/storage` already exist and are tested. This phase wires HTTP on top of their existing public interfaces — it does not reach into their internals.

### Implementation Scope
- **Folders affected:** `apps/api/{main.py, routers/v1/{uploads.py, jobs.py}, schemas/, services/, dependencies.py}`, `tests/api/`, `tests/integration/`.
- **Components created:** `POST /api/v1/jobs` (runs security validation, creates a job, enqueues it), `GET /api/v1/jobs/{id}` (returns status and, once complete, a result reference), pydantic schemas, `dependencies.py` wiring FastAPI `Depends()` to `container.py`-provided instances.
- **Dependencies introduced:** `python-multipart` (file upload support), if not already present.

### Engineering Instructions
- Write an AST-level or import-linter test asserting that nothing under `apps/api` imports `packages/engine`, directly or transitively. This is the machine-verified version of the boundary, not a documentation note.
- Validation runs inside the upload route/service, before a `JobRecord` is created. A rejected file must never become a job.
- All routes live under `/api/v1` — no unversioned routes.
- Routers stay thin: parse request → call a service function → return response. Orchestration logic lives in `services/`.

### Forbidden Actions
- No import of `packages/engine` or any of its stage modules anywhere under `apps/api`.
- No authentication, no rate limiting.
- No unversioned or `/v2` routes at this stage.
- No router calling `packages/jobs` directly, bypassing the service layer.

### Validation Requirements
- The import-linter/AST boundary test passes, and its output is shown.
- `tests/api`: route-level tests for both endpoints, including a rejected-upload case and a full status-polling sequence through all job states.
- `tests/integration`: one test that uploads a real fixture image over HTTP and polls until `COMPLETED`, confirming the OCR text/PDF artifact is retrievable.

### Exit Criteria
The full upload → job → poll → result flow works over real HTTP requests against a running server. The api → engine boundary is enforced by a passing automated test, not just by convention.

---

## Phase 4 — Mobile Frontend

### Mission
Give a person on an Android phone a usable interface to the API built in Phase 3, with zero build tooling.

### Context Provided To Claude
- The frontend talks only to `/api/v1` endpoints. It has no other path to data — no direct filesystem or storage access.

### Implementation Scope
- **Folders affected:** `frontend/{index.html, styles.css, js/{config.js, api.js, poller.js, app.js}}`.
- **Components created:** a `capture="environment"` file input for direct camera launch, a drag-and-drop upload fallback, `api.js` as the sole module making `fetch()` calls, `poller.js` implementing adaptive polling with exponential backoff, `app.js` wiring UI state to the two.
- **Dependencies introduced:** none — plain HTML/CSS/JS, no framework, no bundler.

### Engineering Instructions
- Only `api.js` may call `fetch()`. No other file makes a network request directly.
- Define an explicit backoff schedule for polling — it must not hit the API on a tight fixed interval regardless of job duration.
- The UI must visibly distinguish `QUEUED`/`PROCESSING`/`COMPLETED`/`FAILED` states, not just show a generic spinner.
- API base URL is injected via `config.js`, not hardcoded inline elsewhere.

### Forbidden Actions
- No frontend framework or bundler (no React, no webpack) — this phase is explicitly no-build-step, even if tooling for other frameworks exists elsewhere in the environment.
- No direct storage or filesystem access from the browser.
- No fixed-interval polling without backoff.

### Validation Requirements
- Manual device test: open in Android Chrome, tap upload, confirm the camera launches directly, submit, observe all status transitions in the UI, retrieve the final result.
- Confirm polling backs off correctly under a slow or flaky connection.

### Exit Criteria
A person with only a phone and a browser can complete the entire scan → OCR → PDF flow without touching a terminal.

---

## Phase 5 — End-to-End MVP Validation

### Mission
Prove the system, as built, works reliably on the target device under realistic repeated use. This is a validation gate, not a coding phase.

### Context Provided To Claude
- Nothing new is architected here. Any fix must stay inside the module that owns the defect.

### Implementation Scope
- **Folders affected:** `tests/performance/`; targeted bug fixes within existing module boundaries only. No new packages.

### Engineering Instructions
- Re-run the Phase 0 hardware checklist under realistic load (multiple sequential jobs) and compare against the Phase 0 baseline.
- Any bug fix stays within the module that owns it — e.g., a perspective-correction defect is fixed in `packages/engine/stages/perspective_correction.py`, never patched around at the API layer.
- Document actual end-to-end latency and memory profile for a typical scan on the target device.

### Forbidden Actions
- No new packages or infrastructure — this phase validates, it doesn't build.
- No boundary-blurring shortcuts "to make the demo work."

### Validation Requirements
- `tests/performance` benchmark suite runs and produces real latency/memory numbers.
- A defined number of consecutive real-device scans (e.g., 10) complete successfully without manual intervention.

### Exit Criteria
The system runs stably across repeated real use on the target device. Performance numbers are documented, not assumed. Every module boundary established in Phases 1–4 is intact.

---

## Phase 6 — Termux Production Hardening

### Mission
Introduce durability (SQLite) and genuine process separation — `api` and `worker` as two independent OS processes under tmux — the first real test of the logical-vs-physical boundary distinction, still without Docker.

### Context Provided To Claude
- This phase changes concrete backend implementations only. It must not touch `packages/engine`, `packages/security`, or any business logic in `apps/api`/`apps/worker`.

### Implementation Scope
- **Folders affected:** `packages/jobs/sqlite_store.py`, `packages/queue/sqlite_queue.py`, `scripts/start_api.sh`, `scripts/start_worker.sh`, `container.py` (backend selection only).
- **Dependencies introduced:** none — `sqlite3` is stdlib.

### Engineering Instructions
- The SQLite-backed `JobStore` must satisfy the exact same interface (including transition history) established in Phase 2.
- `api` and `worker` run as two separate OS processes (e.g., separate tmux panes), communicating only through the SQLite-backed queue/store — no shared in-memory state between them.
- Switching to these backends must be a config change in `container.py` alone. If it requires touching business logic anywhere, that's a boundary violation to flag and fix, not work around.

### Forbidden Actions
- No Redis, no Docker.
- No changes to `packages/engine`, `packages/security`, or the `/api/v1` contract.

### Validation Requirements
- Kill the worker process mid-job and confirm: the job doesn't silently vanish, the API stays responsive, and the job either completes on worker restart or reaches `FAILED` cleanly per the retry policy.
- The full Phase 3 and Phase 5 test suites pass unchanged against the new backends.

### Exit Criteria
`api` and `worker` are independently startable and independently killable OS processes. Killing one doesn't corrupt job state. Every prior test still passes with zero business-logic changes.

---

## Phase 7 — Zo Computer Migration

### Mission
Move the system to a real host: SQLite → Redis, filesystem → S3-compatible storage, and physical enforcement of the api ↛ engine boundary via separate Docker images. Business logic does not change — only infrastructure adapters and deployment packaging.

### Context Provided To Claude
- This is an infrastructure migration. `packages/engine`, `packages/security`, and the `/api/v1` contract must not change.

### Implementation Scope
- **Folders affected:** `packages/jobs/redis_store.py`, `packages/queue/redis_queue.py` (reliable-queue `BRPOPLPUSH` pattern), `packages/storage/s3_store.py` (boto3, S3-compatible), `packages/observability/metrics.py`, Dockerfiles for `apps/api` and `apps/worker` as separate images, `container.py` updates.
- **Dependencies introduced:** `redis`, `boto3`; `fakeredis` and `moto` for testing without live infrastructure.

### Engineering Instructions
- Every new backend must satisfy the exact abstract interface defined in Phase 2. If it doesn't fit cleanly, that's a signal the interface was under-specified — raise it explicitly rather than working around it silently.
- The `apps/api` Docker image must have no dependency on OpenCV/Tesseract at all — this is where the import-linter-enforced boundary becomes an actual image-level guarantee.
- Stale-job sweeping (jobs stuck in `PROCESSING` past a timeout) becomes relevant now that multiple workers can exist — implement it inside `packages/jobs`, not ad hoc inside `apps/worker`.

### Forbidden Actions
- No changes to `packages/engine`, `packages/security`, or API schemas/contracts.
- No authentication yet (Phase 8+).
- No `tracing.py` yet — `metrics.py` only, this phase.

### Validation Requirements
- The full existing test suite (engine, security, jobs, api, integration) passes unchanged against the new backends, using `fakeredis`/`moto` in CI.
- Deployment to Zo Computer, followed by the same end-to-end validation used in Phase 5.
- Inspection of the built `apps/api` image confirming no OpenCV/Tesseract dependency is present.

### Exit Criteria
Deployed and running on Zo Computer. The identical test suite is green. The api/worker boundary is enforced at the image level, not only the import level.

---

## Phase 8+ — Future SaaS Evolution (stubs only — not for execution)

These are placeholders to be expanded into full prompts only when each phase is actually reached. Do not implement any of the following now.

- **Authentication & Multi-Tenancy** — introduce real per-tenant identity, replacing the hardcoded `tenant_id`; `packages/security/policies.py` is created here, not before.
- **Billing** — usage metering and billing integration, built on top of the job/tenant model above.
- **AI Document Intelligence** — `packages/ai/` is created here for the first time, as a consumer of completed OCR output, never as a dependency of `packages/engine`.
- **Semantic Search** — depends on the AI extension boundary above; not defined further until that phase is reached.
- **Automation Workflows** — this is the first point where a real event-driven model (beyond the Phase 2 transition history) may be justified, because multiple independent consumers finally exist.

---

## How This Document Is Used

Each phase above is handed to a coding agent as a standalone prompt, in order. A phase should not begin until the previous phase's Exit Criteria are verifiably true — "verifiably" meaning the Validation Requirements were actually run, not assumed.
