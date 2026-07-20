# DocScanner Architecture Blueprint — V2

**Status:** Phase 0 planning document, revised. No code exists yet.
**Supersedes:** `DOCSCANNER_ARCHITECTURE_BLUEPRINT.md` (V1).
**What changed from V1:** input validation moved earlier (Phase 1, not deferred), lightweight logging added (Phase 2), job state history added (Phase 2), API versioning added (Phase 3), testing categories staggered by phase. AI/event-bus infrastructure was proposed and **rejected as code** — captured as a written principle instead. See Section 14 for the full accept/reject reasoning.

---

## 1. Executive Architecture Overview

DocScanner remains a pipeline service — upload → validate → detect boundary → correct perspective → enhance → OCR → export — built as logically separated modules from day one, deployed as the simplest thing that satisfies each phase's real constraints. V2 does not add a single piece of infrastructure that isn't earning its cost at the phase it appears. Two categories of proposed additions were rejected outright as premature (AI extension package, event bus); the rest were accepted but pulled to the earliest phase where they're cheap, or pushed later where they're not.

---

## 2. Architecture Principles

1. **Engine stays pure.** `packages/engine` never imports anything above it — not jobs, not storage, not API, not (eventually) AI. It receives bytes, returns a `ProcessingResult`, never raises.
2. **Interfaces early, infrastructure later.** Abstract `JobStore`/`QueueBackend`/`StorageBackend` exist from Phase 2; concrete backends (SQLite, Redis, S3) are added only when a phase's constraints require them.
3. **Validate at the edge, not in the engine.** Untrusted input (file type, size, dimensions) is rejected before it reaches CV/OCR code, not handled as an engine failure mode.
4. **No auth, no cloud, no event bus until multiple consumers actually exist.** Single-user, single-process, local-storage discipline holds through Phase 5.
5. **API contracts are additive-only once versioned.** `/api/v1` fields may grow; they don't change shape without a `/v2`.
6. **Every new package must answer: what breaks today without this?** If the answer is "nothing yet," it's a principle in this document, not a folder in the repo.

---

## 3. System Architecture Diagram

```
                         Frontend (static HTML/CSS/JS)
                                    │ HTTP
                                    ▼
                    ┌───────────────────────────────┐
                    │   apps/api  (/api/v1/*)        │
                    │   - validation & sanitization   │◄── packages/security
                    │   - creates job, enqueues       │
                    │   - never imports engine         │
                    └───────────────┬─────────────────┘
                                    │ enqueue
                                    ▼
                    ┌───────────────────────────────┐
                    │   packages/queue (abstract)     │
                    │   Phase 0-1: asyncio.Queue       │
                    │   Phase 2+: SQLite → Redis       │
                    └───────────────┬─────────────────┘
                                    │ dequeue
                                    ▼
                    ┌───────────────────────────────┐
                    │   apps/worker                   │
                    │   only module importing engine  │──log──► packages/observability
                    └───────────────┬─────────────────┘
                                    ▼
                    ┌───────────────────────────────┐
                    │   packages/engine (pure CV/OCR) │
                    └───────────────┬─────────────────┘
                                    ▼
                    ┌───────────────────────────────┐
                    │   packages/storage (abstract)   │
                    │   Phase 0-2: filesystem          │
                    │   Phase 3+: S3-compatible         │
                    └───────────────────────────────┘

packages/jobs tracks state for every box above (QUEUED→PROCESSING→COMPLETED|FAILED),
including a transition history — the audit trail, without a separate event bus.
```

---

## 4. Folder Structure

```
docscanner/
├── apps/
│   ├── api/
│   │   ├── main.py
│   │   ├── routers/
│   │   │   ├── v1/
│   │   │   │   ├── uploads.py       # POST /api/v1/jobs
│   │   │   │   └── jobs.py          # GET  /api/v1/jobs/{id}
│   │   ├── schemas/
│   │   ├── services/
│   │   └── dependencies.py
│   └── worker/
│       ├── main.py
│       └── processor.py             # only module allowed to import packages/engine
├── packages/
│   ├── engine/
│   │   ├── pipeline.py
│   │   ├── stages/
│   │   │   ├── boundary_detection.py
│   │   │   ├── perspective_correction.py
│   │   │   ├── enhancement.py
│   │   │   ├── ocr.py
│   │   │   └── pdf_export.py
│   │   └── models.py
│   ├── security/                     # Phase 1
│   │   ├── validation.py             # file type, size, dimension checks
│   │   └── sanitization.py           # EXIF strip, filename/path sanitization
│   │   # policies.py NOT created yet — no defined shape until auth exists (Phase 8+)
│   ├── observability/                # Phase 2
│   │   └── logging.py                # structured logs at stage/job-state boundaries
│   │   # metrics.py added Phase 7 (Zo Computer — first host worth graphing)
│   │   # tracing.py added Phase 8+ (first point with >1 service)
│   ├── jobs/
│   │   ├── models.py                 # JobRecord, JobState, JobTransition (Phase 2)
│   │   ├── store.py                  # abstract JobStore incl. record_transition()
│   │   ├── memory_store.py           # Phase 0-1
│   │   └── sqlite_store.py           # Phase 2, persists transition history
│   ├── queue/
│   │   ├── backend.py
│   │   ├── asyncio_queue.py          # Phase 0-1
│   │   └── sqlite_queue.py           # Phase 2 (cross-process, durable)
│   ├── storage/
│   │   ├── backend.py
│   │   └── filesystem_store.py       # {tenant_id}/{job_id}/artifact from day one
│   └── config/
│       └── settings.py
│   # packages/ai/ deliberately does not exist yet — see Section 10
├── frontend/
│   ├── index.html
│   ├── styles.css
│   └── js/ (config.js, api.js, poller.js, app.js)
├── container.py
├── tests/
│   ├── engine/                       # Phase 1
│   ├── security/                     # Phase 1
│   ├── jobs/                         # Phase 2
│   ├── api/                          # Phase 3
│   ├── integration/                  # Phase 3
│   ├── performance/                  # Phase 5
│   └── fixtures/
├── scripts/
├── pyproject.toml
└── README.md
```

---

## 5. Component Responsibilities

| Component | Responsible for | Explicitly NOT responsible for |
|---|---|---|
| `apps/api` | HTTP contract, request validation, job creation/polling | Running the pipeline, touching image bytes |
| `packages/security` | Rejecting bad input before it costs CPU/memory | Authentication, authorization (Phase 8+) |
| `apps/worker` | Pulling jobs, invoking engine, persisting results | Serving HTTP |
| `packages/engine` | CV/OCR transformation only | Knowing what a "job" or "tenant" is |
| `packages/jobs` | Lifecycle + transition history | Emitting events to external systems |
| `packages/observability` | Making failures/latency visible | Alerting, dashboards (until Phase 7) |
| `packages/storage` | Byte persistence, keyed for future multi-tenancy | Access control |

---

## 6. Technology Decisions

Unchanged from V1 (FastAPI, OpenCV-headless, Tesseract, img2pdf, pydantic-settings), with one addition: Python's stdlib `logging` module for Phase 2 observability — no third-party logging library until Phase 7, when structured/shippable logs actually matter.

---

## 7. New Architectural Boundaries

- **Validation boundary:** all uploads pass through `packages/security/validation.py` before a job is even created. A rejected upload never becomes a job.
- **Observability boundary:** `packages/observability/logging.py` is called *by* `apps/worker` and `packages/jobs`, never imported *by* `packages/engine` — the engine stays instrumentation-agnostic; callers log around it.
- **Event boundary (deferred):** no new boundary yet. `packages/jobs` owns transition history internally; nothing outside it consumes events until Phase 8+.
- **AI boundary (deferred):** no new boundary yet — see Section 10.

---

## 8. Security Model

**Phase 0-5 (MVP, single user, no auth):**
- File type allowlist (jpeg/png/webp for capture; reject everything else)
- Max upload size enforced before decode
- Max pixel dimensions enforced before decode (prevents decompression-bomb style memory spikes on a constrained device)
- EXIF metadata stripped on ingestion
- Filenames never used directly as storage keys — sanitized/UUID-keyed to prevent path traversal

**Explicitly deferred to Phase 8+ (SaaS):**
- Authentication / authorization
- Per-tenant rate limiting
- `packages/security/policies.py` — not created until its shape is known

This is input hygiene, not access control — it belongs in the MVP because it protects the one process you have, not because multi-user security is starting early.

---

## 9. Observability Model

**Phase 2:** `logging.py` wraps job-state transitions and per-stage pipeline timing (data that `ProcessingResult` already produces) into structured log lines — console/file, no aggregation.
**Phase 7 (Zo Computer):** `metrics.py` — basic counters/gauges (jobs processed, failure rate, latency histogram) once there's a persistent host to scrape them from.
**Phase 8+ (SaaS):** `tracing.py` — only once there's more than one service and a request can span processes in a way plain logs can't reconstruct.

---

## 10. AI Extension Strategy

DocScanner's long-term trajectory is Document Scanner → OCR System → Document Intelligence Platform. That trajectory is protected by **Principle 1** (engine stays pure) and **Principle 6** (no package without a today-reason) — not by pre-building `packages/ai/interfaces.py` now.

Reasoning: the concrete shape of a classification/embedding/summarization interface depends on decisions not yet made — which provider, local vs. cloud, sync vs. async inference cost. Writing that interface today means guessing, and guessed abstractions are usually wrong and get rewritten anyway. The cost of waiting is zero, because nothing downstream depends on it yet.

**What's protected instead, starting now:**
- `packages/engine` never gains a dependency on anything document-semantic (tags, categories, embeddings).
- Any future AI/document-intelligence layer is a **consumer** of completed OCR text/job output — it sits beside or above `packages/jobs`, never inside `packages/engine`.
- `packages/ai/` is created no earlier than Phase 8, when there's an actual feature (and provider decision) driving its shape.

---

## 11. Testing Strategy

| Test category | Introduced | Why then |
|---|---|---|
| `tests/engine` | Phase 1 | Pipeline exists, needs fixture-based validation (success/failure/corrupt/empty) |
| `tests/security` | Phase 1 | Validation logic exists at the same time as the engine it protects |
| `tests/jobs` | Phase 2 | Job lifecycle + transition history exist |
| `tests/api` | Phase 3 | API layer exists |
| `tests/integration` | Phase 3 | First point where a full upload→result flow can run end-to-end |
| `tests/performance` | Phase 5 | First point where there's a real device to benchmark against — testing performance before Phase 5 tests nothing real |

---

## 12. Revised Implementation Roadmap

| Phase | Scope | New in V2 | Exit criteria |
|---|---|---|---|
| **0** | Environment validation, scaffolding | Explicit hardware checklist (below) | `import cv2, pytesseract` succeed; `/health` responds |
| **1** | Engine + input validation | `packages/security` (validation, sanitization); `tests/engine`, `tests/security` | Fixtures pass; malformed/oversized uploads rejected before reaching engine |
| **2** | Jobs/Storage/Queue abstractions | Transition history in `JobStore`; `packages/observability/logging.py` | Job lifecycle logged and queryable; state history persisted |
| **3** | API layer | `/api/v1` prefix; `tests/api`, `tests/integration` | Upload→job→poll→result over HTTP, versioned routes |
| **4** | Frontend | — | Full flow works from Android browser |
| **5** | Device validation | `tests/performance` | Stable on-device run; latency/memory baselined |
| **6** | Harden on Termux | — | SQLite-backed jobs/queue; real separate api/worker processes under tmux |
| **7** | Zo Computer migration | `packages/observability/metrics.py` | Redis + S3-compatible storage swapped via config; Dockerized; same test suite passes |
| **8+** | SaaS phase | `packages/security/policies.py`, `packages/observability/tracing.py`, `packages/ai/` | Multi-tenant auth, AI features, distributed tracing — only once a real feature demands each |

**Phase 0 Hardware Validation Checklist:**
- [ ] `pkg install tesseract` succeeds on Termux; `tesseract --version` runs
- [ ] `pip install opencv-python-headless --break-system-packages` succeeds on aarch64 (no source build fallback needed — flag immediately if it does)
- [ ] `import cv2, pytesseract` succeeds in the venv
- [ ] Process a representative large image (e.g., 12MP phone photo) and observe peak RSS memory
- [ ] Time a full pipeline dry-run stage-by-stage to establish a latency baseline
- [ ] Confirm available on-device storage is sufficient for expected local job volume

---

## 13. Scaling Strategy

- **Worker scaling:** stateless worker reading from a shared queue — Phase 6 already proves single-process assumptions don't leak, so adding worker replicas at Phase 7+ is a deployment change, not a code change.
- **Storage scaling:** `{tenant_id}/{job_id}/artifact` keying means introducing real multi-tenancy later is a filtering rule, not a schema migration.
- **API scaling:** stateless API (no in-memory session state) means horizontal replicas behind a load balancer are possible from Phase 7 onward without redesign.
- **Data layer scaling:** SQLite → Redis/Postgres swap is isolated to `packages/jobs` and `packages/queue` concrete implementations; nothing above `container.py` changes.

---

## 14. Tradeoff Decisions (accept/modify/reject, with reasoning)

| Proposal | Decision | Benefit | Limitation | Alternative considered |
|---|---|---|---|---|
| Full observability package now | **Modified — logging only, Phase 2** | Failures/latency become debuggable immediately | No metrics/tracing yet — acceptable, no dashboard exists to consume them | Full three-file package now — rejected, nothing consumes metrics/traces yet |
| Security boundary | **Accepted, moved to Phase 1** | Protects the one process/device you have from crashes and resource exhaustion | Doesn't cover auth — deliberately, since none exists | Deferring entirely to SaaS phase — rejected, this isn't an access-control concern |
| AI extension package | **Rejected as code** | Avoids guessing an interface for undecided provider/model choices | Trajectory protection relies on discipline (Principle 1), not enforced code | Building `packages/ai/interfaces.py` now — rejected as speculative generality |
| Domain event bus | **Modified — transition history, not pub/sub** | Audit trail exists for free inside the already-planned `JobStore` | Not a real event bus — no external subscribers possible yet | Full pub/sub now — rejected, no second consumer exists to justify it |
| API versioning | **Accepted, Phase 3** | Zero cost, avoids a breaking migration later | None meaningful at this scale | Deferring to SaaS phase — rejected, cost of doing it now is negligible |
| Testing expansion | **Accepted, staggered by phase** | Each category is validated by real code, not aspirational | Slightly more phases to track | Adding all categories at Phase 0 — rejected, nothing to test yet in most of them |
