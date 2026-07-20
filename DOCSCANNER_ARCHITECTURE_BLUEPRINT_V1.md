# DocScanner — Pre-Implementation Architecture Blueprint

**Status:** Phase 0 planning document. No code exists yet. This is the design that Phase 0 implementation will follow.

**Source documents:** Product Vision, Product Spec, Engineering Charter, Engineering Audit Protocol.

---

## 1. Recommended Initial Architecture

DocScanner is designed from day one as a **pipeline service with logically separated concerns**, not a script. Four concern boundaries, enforced as separate Python packages/modules even before there's any reason to deploy them separately:

```
Frontend (static HTML/CSS/JS)
   ↓ HTTP
API layer (FastAPI) — accepts uploads, creates jobs, returns job status. Never touches image bytes directly.
   ↓ enqueues
Job/Queue layer — tracks job state, hands work to...
   ↓
Worker — the only code that imports the processing engine.
   ↓ calls
Engine (packages/engine) — pure CV/OCR pipeline. No FastAPI, no HTTP, no I/O framework awareness.
   ↓ writes via
Storage abstraction — filesystem now, S3-compatible later.
```

**The one non-negotiable invariant:** `apps/api` never imports `packages/engine`. The API layer's job is to create and track work, not to do it. This is what makes the eventual move to a real worker fleet a config change instead of a rewrite.

**Key architectural decision — process model for Phase 0:**
Rather than jumping straight to "separate API process + separate worker process talking over a broker," which is the textbook production pattern, Phase 0 runs API and worker as **one OS process with two logical modules**, connected by an in-memory async queue. The *module* boundary (api never imports engine) is enforced immediately via code structure and a lint rule. The *process* boundary (api and worker as separate OS processes talking over a durable broker) is introduced in Phase 2, once there's a real reason to pay for it. Standing up two processes and a broker for a single user on a single phone before it's needed is exactly the kind of premature complexity the Engineering Charter tells us to avoid — but the interfaces are written so that separating them later touches only `container.py`, not business logic.

---

## 2. Folder Structure

```
docscanner/
├── apps/
│   ├── api/
│   │   ├── main.py              # FastAPI app, mounts routers + static frontend
│   │   ├── routers/
│   │   │   ├── uploads.py       # POST /jobs (upload + create job)
│   │   │   └── jobs.py          # GET /jobs/{id} (poll status/result)
│   │   ├── schemas/              # pydantic request/response models
│   │   ├── services/             # orchestration: talks to jobs/queue/storage only
│   │   └── dependencies.py       # FastAPI Depends(), pulled from container
│   └── worker/
│       ├── main.py               # entrypoint: pulls jobs, runs pipeline, persists results
│       └── processor.py          # the ONLY module allowed to import packages/engine
├── packages/
│   ├── engine/                   # pure, framework-agnostic CV/OCR pipeline
│   │   ├── pipeline.py           # DocumentScannerEngine.process() — never raises
│   │   ├── stages/
│   │   │   ├── boundary_detection.py
│   │   │   ├── perspective_correction.py
│   │   │   ├── enhancement.py
│   │   │   ├── ocr.py
│   │   │   └── pdf_export.py
│   │   └── models.py             # ProcessingResult, per-stage status/timing
│   ├── jobs/
│   │   ├── models.py             # JobRecord, JobState enum
│   │   ├── store.py              # abstract JobStore
│   │   ├── memory_store.py       # Phase 0
│   │   └── sqlite_store.py       # Phase 2
│   ├── queue/
│   │   ├── backend.py            # abstract QueueBackend
│   │   ├── asyncio_queue.py      # Phase 0 (in-process)
│   │   └── sqlite_queue.py       # Phase 2 (cross-process, durable)
│   ├── storage/
│   │   ├── backend.py            # abstract StorageBackend
│   │   └── filesystem_store.py   # keyed {tenant_id}/{job_id}/artifact from day one
│   └── config/
│       └── settings.py           # pydantic-settings — sole os.environ reader
├── frontend/
│   ├── index.html
│   ├── styles.css
│   └── js/
│       ├── config.js             # injects BASE_URL at runtime
│       ├── api.js                # sole module making fetch() calls
│       ├── poller.js             # adaptive polling with backoff
│       └── app.js
├── container.py                  # composition root — only place concrete backends are chosen
├── tests/
│   ├── engine/                   # synthetic fixtures: success, failure, corrupt, empty
│   ├── jobs/
│   └── fixtures/
├── scripts/
│   ├── start_api.sh              # tmux-friendly launch scripts, Termux-first
│   └── start_worker.sh
├── pyproject.toml
└── README.md
```

Even though `apps/worker` isn't a separate OS process until Phase 2, it lives in its own directory from Phase 0 — the file layout should look like the target architecture before the deployment does.

---

## 3. Technology Choices

| Concern | Choice | Why |
|---|---|---|
| API framework | **FastAPI** | Native async, pydantic validation built in, auto docs. Slightly heavier import cost than Flask, worth it for "maintainable professional architecture" over raw simplicity. |
| CV | **OpenCV (headless build)** | Standard for contour/boundary detection and perspective warp. **Open risk:** prebuilt `opencv-python-headless` wheels for Termux/aarch64 aren't guaranteed — validate this in Phase 0 before writing any pipeline code, since a missing wheel means either a slow on-device compile or a fallback plan. |
| OCR | **Tesseract via pytesseract** | Free, fully local, no network dependency — matches "run on limited hardware" constraint. Lower accuracy ceiling than cloud OCR APIs; cloud OCR is deferred as a pluggable alternative engine behind the same interface, for the future SaaS phase. |
| PDF export | **img2pdf** | Lightweight image→PDF, no rendering engine overhead. `ocrmypdf` (searchable-text PDFs with embedded OCR layer) is heavier and postponed. |
| Job/Queue persistence (Phase 0) | **In-process asyncio.Queue + dict-backed JobStore** | Zero extra dependencies, zero setup on a phone. Lost on process restart — acceptable for single-device personal use, explicitly documented as a known limitation. |
| Job/Queue persistence (Phase 2) | **SQLite-backed JobStore/Queue** | Built into Python stdlib, gives durability and enables genuinely separate `api`/`worker` OS processes under tmux without needing to install/run Redis on Android. |
| Job/Queue persistence (Phase 3, Zo Computer) | **Redis** | Only introduced once there's a real host that can run it reliably as a service; `BRPOPLPUSH` + stale-job sweeping become relevant once workers are horizontally scaled. |
| Storage (Phase 0–2) | **Filesystem**, key pattern `{tenant_id}/{job_id}/artifact` | Free, works offline. Key pattern chosen now so the schema doesn't change when S3 arrives — Phase 0 just hardcodes a single `tenant_id="local"`. |
| Storage (Phase 3) | **S3-compatible (MinIO/R2/Spaces via boto3)** | Swap-in behind the same `StorageBackend` interface. |
| Config | **pydantic-settings**, sole `os.environ` reader | Prevents config-reading logic from leaking into arbitrary modules. |

---

## 4. Tradeoffs (per Engineering Charter format)

**Decision: single OS process (Phase 0) vs. separate api/worker processes from day one**
- *Benefit of single process:* zero extra infrastructure, works immediately on Termux, still enforces the import boundary via code structure + lint.
- *Limitation:* not a true test of process isolation; a crash in the worker task can, if not carefully isolated, affect the API event loop.
- *Alternative considered:* separate processes + SQLite queue from Phase 0. Rejected for Phase 0 specifically because it adds file-locking/polling complexity before there's a concrete need — deferred to Phase 2.

**Decision: SQLite before Redis**
- *Benefit:* durable, zero-install, still Termux-friendly; validates the "swap backend via config" mechanism cheaply.
- *Limitation:* doesn't test multi-worker concurrency or network-based queue semantics — those risks stay unvalidated until Phase 3.
- *Alternative considered:* going straight to Redis on Termux. Technically possible, but running a persistent Redis service on Android adds operational weight disproportionate to a single-user MVP.

**Decision: modular packages vs. a flatter single-app script**
- *Benefit:* every component (engine, jobs, queue, storage) is independently testable and replaceable, matching "design for growth."
- *Limitation:* more upfront files and interfaces than a minimal script needs.
- *Alternative considered:* flat `main.py` with functions. Rejected — the Product Vision explicitly requires the v1 not become "a dead-end prototype," and this project's stated trajectory (Termux → Zo Computer → multi-tenant SaaS) means the abstraction cost is paid back quickly.

---

## 5. MVP Feature Set (Phase 0–1)

- Single-image upload/capture (mobile browser, `capture="environment"`)
- Boundary detection + perspective correction
- Basic enhancement (contrast, denoise)
- OCR text extraction (English, Tesseract)
- Single-page PDF export
- Job status polling: `QUEUED → PROCESSING → COMPLETED | FAILED`
- Filesystem storage, single implicit tenant, no auth

## 6. Postponed (explicitly out of scope until later phases)

- Multi-page batching
- User accounts / multi-tenant auth
- Cloud storage (S3/R2/MinIO)
- Redis-backed queue, `RETRYING` state, stale-job sweeping
- Multi-language OCR
- Searchable-text PDF (embedded OCR layer)
- Semantic search, AI classification, summarization, workflow automation
- Developer API / rate limiting / billing

---

## 7. Implementation Roadmap

| Phase | Scope | Exit criteria |
|---|---|---|
| **0 — Environment validation** | Confirm `tesseract` and `opencv-python-headless` install and import cleanly in the Termux venv. Scaffold folder structure. Stub `container.py` and `settings.py`. | `import cv2, pytesseract` succeeds; empty FastAPI app responds to `/health`. |
| **1 — Engine** | Implement all five pipeline stages against synthetic fixtures (success, failure, corrupt input, empty input). No-exception contract at `process()`. | All fixture cases produce a structured `ProcessingResult`, no unhandled exceptions. |
| **2 — Jobs / Storage / Queue abstractions** | Abstract base classes + Phase-0 in-memory implementations (`asyncio.Queue`, dict `JobStore`, filesystem `StorageBackend`). | Job lifecycle transitions correctly through all states in unit tests. |
| **3 — API layer** | FastAPI routers/schemas/services wired through `container.py`. API layer only ever calls jobs/queue/storage. | Upload → job created → poll → result, all via HTTP, single process. |
| **4 — Frontend** | Static HTML/CSS/JS: `api.js`, `poller.js`, `app.js`, adaptive polling with backoff, `capture="environment"`. | Full upload-to-PDF flow works from an Android browser against the local API. |
| **5 — Device validation** | Run the full flow on-device; measure memory and latency; fix bottlenecks. This is the real Phase-0-through-5 MVP milestone. | Stable end-to-end run on your phone under normal load. |
| **6 — Harden on Termux** | Swap `JobStore`/`Queue` to SQLite-backed implementations; split `api` and `worker` into genuinely separate OS processes under tmux. Still no Docker. | Killing the worker process mid-job doesn't lose the job; API stays responsive. |
| **7 — Zo Computer migration** | Swap SQLite → Redis, filesystem → S3-compatible storage via config only. Dockerize `api` and `worker` as separate images to make the import boundary physically enforced. | Deployed on Zo Computer, same test suite passes unchanged. |
| **8+ — SaaS phase** | Multi-tenant auth, billing, developer API, semantic search, AI features. | Out of scope until Phase 7 is stable. |

Every phase after Phase 2 changes only `container.py` and adds a new backend implementation — the interfaces defined in Phase 2 don't change shape as the system scales.
