# DocScanner — Discovery Audit & V2.1 Strategic Review

**Supersedes:** `DOCSCANNER_V2.1_STRATEGIC_REVIEW.md` (Findings 1 and 2 in that document are resolved/updated below)
**Nature of this pass:** this doubles as the Phase 1 discovery audit that was pending — it satisfies the Engineering Audit Protocol's intent for a `CURRENT_PROJECT_MAP` + `ARCHITECTURE_REVIEW` + `BUG_REPORT` in one consolidated pass, appropriate for where the project actually is right now (pre-repo, reconciliation needed before the next artifact is drafted).

---

## 0. Files excluded from this review

Two files in the zip aren't DocScanner artifacts and are excluded from everything below:

- **`Engineering_approach.md`** — a "Personal AI Infrastructure Ecosystem" document (AI provider gateway, model router, workflow automation). Different project, different scope. Notably, if this *were* folded into DocScanner, it would directly contradict the Engineering Charter's explicit non-goals (no `packages/ai`, no `ModelProvider`) — one more reason to keep it out rather than reconcile it in.
- **`code.py`** — a standalone rule-based chatbot script. Unrelated to document scanning.

Everything else in the zip is genuine DocScanner material and is covered below.

---

## 1. Headline finding: the code and the docs describe two different repos

This is the most important thing in this review, so it goes first.

Every governing document — V1 blueprint, V2 blueprint, Build Phase Prompts — specifies the same layout, consistently, across multiple documents written at different times:

```
apps/api/...
apps/worker/processor.py   ← the ONLY module allowed to import packages/engine
packages/engine/...
packages/jobs/...
packages/queue/...
packages/storage/...
```
routes under **`/api/v1/*`**.

The actual code does not use this layout. What's on disk (based on `sys.path.insert` calls in the test files, which reveal the real dev paths) is a two-root split:

```
docscanner_backend/
  app/
    core/        config.py, container.py
    api/v1/routers/   scan.py, jobs.py
    models/      job.py
    repositories/ job_repository.py
    services/    job_service.py
    queue/       base.py, memory_queue.py, redis_queue.py
    storage/     base.py, filesystem_backend.py, s3_backend.py, migrate.py
    worker/      worker.py, sweeper.py
    main.py

docscanner_engine/
  engine/
    scanner_engine.py, models.py, exceptions.py,
    preprocessor.py, detector.py, perspective.py, ocr.py, pdf_generator.py
  smoke_test.py
```
routes are mounted under **`/v1/*`** (no `/api` prefix — see `main.py`: `app.include_router(scan.router)` with `scan.router = APIRouter(prefix="/v1", ...)`).

This isn't a documented evolution — I checked: **`RETRYING` and the `app/` convention appear in neither V1 nor V2.** Someone built against a different mental model than either blueprint, in a separate session, and it was never reconciled. That's consistent with how the zip itself was assembled — flat files with `-1`/`-2` suffixes from repeated downloads, no folder structure preserved — which is exactly what you'd get exporting individual files out of a prior sandbox session rather than a real repo.

**Concrete consequence:** `termux_setup.sh` (in this same zip) runs `uvicorn apps.api.main:app` and `python -m apps.worker.main`, and `frontend-entrypoint.sh` defaults `API_BASE_URL` to `/api/v1`. Neither of those would work against the actual code today — the real module is `app.main:app`, and the real routes live at `/v1/*`. **If you ran the setup script as-is against this code right now, it would fail at the first `uvicorn` invocation.** This is the single highest-priority thing to resolve before anything else — repo creation, V2.1 drafting, or new feature work.

**My recommendation:** restructure the code to match the documented layout, not the reverse. Reasoning:
- The `apps/`+`packages/` split with `apps/worker/processor.py` as sole engine-importer is a real, still-desired property — it's what makes the Phase 7 goal ("apps/api Docker image has zero OpenCV/Tesseract dependency") achievable. The current `app/` monolith already muddies this (see §5 below).
- It's a mechanical move-and-fix-imports operation. The logic, the docstrings, the tests — all of it is good and doesn't need to be rewritten, only relocated.
- The alternative (rewrite every governing doc to match the `app/` convention) is larger-surface-area, higher-risk, and throws away already-written, already-good documentation for no functional gain.

This is exactly the kind of decision your own operating rules say I shouldn't make unilaterally — see the question at the end.

---

## 2. Real inventory — what's actually built, mapped to blueprint intent

| File (as extracted) | What it actually is | Blueprint V2 intended location | Status |
|---|---|---|---|
| `scanner_engine.py` | `DocumentScannerEngine.process()`, no-exception orchestrator | `packages/engine/pipeline.py` | ✅ built, correct contract |
| `preprocessor.py` | Stage 1: decode + downscale + edge map | `packages/engine/stages/` | ✅ built — see §4 for one real issue |
| `detector.py` | Stage 2: contour-based 4-point detection | `packages/engine/stages/boundary_detection.py` | ✅ built |
| `perspective.py` | Stage 3: warp + adaptive-threshold "scan look" | `packages/engine/stages/perspective_correction.py` | ✅ built |
| `ocr.py` | Stage 4: Tesseract via pytesseract | `packages/engine/stages/ocr.py` | ✅ built, no provider abstraction yet |
| `pdf_generator.py` | Stage 5: img2pdf assembly | `packages/engine/stages/pdf_export.py` | ✅ built |
| `models.py` (engine) | `ProcessingResult`, `StageStatus`, `DetectionResult`, `OCRResult`, `PipelineConfig` | `packages/engine/models.py` | ✅ built — real contract, see §7 |
| `exceptions.py` | `DocScannerError` hierarchy, FATAL vs RECOVERABLE | not named in blueprint | ✅ built, good design |
| `job.py` | `JobRecord`, `JobStatus` (5 states incl. `RETRYING`) | `packages/jobs/models.py` | ✅ built, richer than V2 text |
| `job_repository.py` | Abstract `JobRepository` + `InMemoryJobRepository` | `packages/jobs/store.py` | ✅ built |
| `job_service.py` | Job creation orchestration (storage+repo+queue) | not explicitly named, fits `apps/api/services/` | ✅ built |
| `queue_base.py` (was `base.py`) | Abstract `QueueBackend` | `packages/queue/backend.py` | ✅ built |
| `memory_queue.py` | `InMemoryQueue` | `packages/queue/` | ✅ built |
| `redis_queue.py` | `RedisQueue`, reliable `BRPOPLPUSH` pattern | `packages/queue/redis_queue.py` (Phase 7) | ✅ built, correct pattern |
| `storage_base.py` (was `base-1.py`) | Abstract `StorageBackend`, `ObjectMetadata` | `packages/storage/backend.py` | ✅ built |
| `filesystem_backend.py` | `FilesystemStorage` | `packages/storage/filesystem_store.py` | ✅ built |
| `s3_backend.py` | `S3CompatibleStorage` (boto3) | `packages/storage/s3_store.py` (Phase 7) | ✅ built |
| `migrate.py` | Checksum-verified filesystem→S3 migration tool | not explicitly named | ✅ built, high quality |
| `worker.py` | `Worker`, `WorkerPool`, retry/terminal-failure split | `apps/worker/processor.py` | ✅ built — see §5 for a boundary nuance |
| `sweeper.py` | `StaleJobSweeper` | not explicitly named | ✅ built — see §6 for one coupling issue |
| `container.py` | Composition root | `container.py` per V2 §4 | ✅ built |
| `config.py` | Settings | `packages/config/settings.py` | ⚠️ built, but not pydantic-settings (see §8) |
| `main.py` | FastAPI entrypoint + lifespan-managed worker pool | `apps/api/main.py` | ✅ built — see §5 |
| `scan.py` | `POST /v1/scan` | `apps/api/routers/uploads.py` (`POST /api/v1/jobs`) | ⚠️ built, wrong prefix, validation inlined (§4) |
| `jobs.py` | `GET /v1/jobs/{id}`, `GET /v1/jobs/{id}/result` | `apps/api/routers/jobs.py` | ⚠️ built, wrong prefix |
| `index.html`, `styles.css` | Frontend shell, scanner-beam motif | `frontend/` | ✅ built |
| `termux_setup.sh` | Termux bootstrap script | `scripts/` | ⚠️ references paths that don't match the actual code |
| `frontend-entrypoint.sh` | Docker entrypoint for static frontend | `scripts/` (Phase 7) | ⚠️ defaults to `/api/v1`, actual API is `/v1` |
| `integration_test.py`, `smoke_test.py`, `storage_test.py` | Real tests (TestClient, moto, retry-injection) | `tests/` | ✅ built, substantive |

**Not present in the zip but referenced by code that is present** (imports will fail without them):
- `app/api/v1/deps.py` — defines `get_service`, `get_tenant_id`. Referenced by both `scan.py` and `jobs.py`.
- `app/schemas/job.py` — defines `JobCreateResponse`, `JobStatusResponse`, `JobResultResponse`. Referenced by both routers.

These either exist somewhere you haven't uploaded yet, or need to be (re)written. Worth checking before assuming the API layer is complete — right now it's not runnable as-is.

---

## 3. What's genuinely solid — don't touch this

Calling this out explicitly, because an audit that only lists problems is misleading about where you actually stand:

- **The engine's no-exception contract is real, not aspirational.** `scanner_engine.py` correctly distinguishes FATAL (returns `success=False` immediately) from RECOVERABLE (degrades, logs a warning, continues) at every stage. This matches the Phase 1 spec exactly.
- **Storage is production-grade for an MVP.** Filesystem and S3-compatible backends share one interface, `migrate.py` does a real checksum-verified copy with round-trip verification (not just a "200 OK" check), and there's even a documented dual-write sketch for zero-downtime migration later.
- **The Redis queue implements the actual reliable pattern**, not a naive `LPUSH`/`BRPOP` — `BRPOPLPUSH` into a processing list, with `ack()` and `requeue_stale()` as the sweeper's hooks. This is correct distributed-systems hygiene.
- **Tests are real, not stubs.** `integration_test.py` drives a live `TestClient` through the full upload→poll→result flow while a real worker pool runs on background threads, and separately exercises the retry/terminal-failure branches with a fault-injecting storage backend. `storage_test.py` uses `moto` for S3, matching what the docs specified.
- **`RETRYING` and richer `JobRecord` fields** (`input_checksum_sha256`, `expires_at`, `storage_backend`, `retry_count`/`max_retries`) are already ahead of what either blueprint document specifies. Good instincts, just undocumented.

---

## 4. Real security-relevant finding: validation happens after decode, and inside the engine

V2's own stated principle: *"Untrusted inputs are validated and sanitized before any decoding or engine work, mitigating memory spikes, decompression-bomb risks."*

What's actually happening:

- `scan.py` checks content-type allowlist, empty-file, and byte-size — inline in the router, not in a separate `packages/security` module. There's no EXIF stripping and no filename/path sanitization anywhere in the zip.
- The pixel-dimension ceiling check lives in `preprocessor.decode()` — **inside the engine** — and critically, it runs **after** `cv2.imdecode()` has already fully decoded the image into memory:

```python
def decode(self, image_bytes: bytes) -> np.ndarray:
    ...
    arr = np.frombuffer(image_bytes, dtype=np.uint8)
    image = cv2.imdecode(arr, cv2.IMREAD_COLOR)   # ← full decode happens here
    ...
    h, w = image.shape[:2]
    if max(h, w) > self.config.max_input_dimension:  # ← rejection happens after
        raise ImageTooLargeError(...)
```

This isn't a crash risk (the exception is caught cleanly upstream), but it is a real gap against the stated principle: a crafted oversized image still pays the full decode memory cost before being rejected. On a resource-constrained Termux device, that's exactly the scenario the principle was written to prevent.

This is precisely what Phase 1's `packages/security` was supposed to close, and it's a genuine, not-yet-closed gap — worth fixing as part of the same pass that resolves the folder-structure question, since the fix (a `validate_before_decode()` step reading only image headers, e.g. via `PIL.Image.open` in verify mode or a raw dimension probe before full decode) belongs in the same edge layer.

---

## 5. API↛engine boundary: a real nuance, not yet a violation

`worker.py` correctly imports `from engine import DocumentScannerEngine` and nothing under `app/api/` does. Good.

But `main.py` (the FastAPI entrypoint) does this in its `lifespan`:

```python
from app.core.container import get_engine, get_job_repository, get_queue, get_storage
...
pool = WorkerPool(..., engine=get_engine(), ...)
```

`container.py` imports the engine directly to build it. Since `main.py` calls `get_engine()` to hand the instance to the colocated `WorkerPool`, **the API process's own module graph transitively includes the engine** — even though no router touches it. The code's own docstring already flags this as a deliberate, temporary MVP choice ("colocating workers inside the API process only works because the backends are process-local... this wiring is what changes at Phase 3"), which is good self-awareness.

The problem is what it means for Phase 7's exit criterion: *"the apps/api Docker image must have no dependency on OpenCV/Tesseract at all."* As currently wired, that's not true — building the API image today would pull in `cv2` and `pytesseract` transitively through `container.py`. This needs one of:
- A split composition root (`api_container.py` that never touches `get_engine`, `worker_container.py` that does), so the two processes have genuinely disjoint import graphs once they separate at Phase 3, or
- Explicitly scoping the AST enforcement test to `apps/api/routers`, `apps/api/services`, `apps/api/schemas` only — accepting that `main.py`'s MVP-only bootstrap wiring is a documented, temporary exception until Phase 3.

I'd lean toward the first option since it costs little now and makes the Phase 7 goal true by construction rather than by carve-out, but this is a real design decision worth your input, not something to decide silently.

---

## 6. Two smaller but concrete code-quality findings

- **`sweeper.py` reaches into `InMemoryJobRepository` private internals** (`self.repo._lock`, `self.repo._store`) and its constructor is typed to the concrete class, not the abstract `JobRepository`. Its own docstring acknowledges this is a private, not-generally-useful query. This will break the moment `JobRepository` gets a Postgres implementation (Phase 3) — worth adding a `list_stale(status, older_than)` method to the abstract interface now, while it's cheap, rather than after the sweeper is depended on elsewhere.
- **`config.py` uses a hand-rolled `@dataclass(frozen=True)` with `os.getenv()` field defaults**, not `pydantic-settings` as the tech stack decision in V2 and prior memory specify. Functionally fine — it does correctly centralize all env-reading in one module — but it's a real deviation from the documented stack choice, and the defaults are evaluated once at import time rather than being re-readable, which matters if you ever want test-time overrides without re-importing.

---

## 7. Updated evaluation of the 5 refinement-task contracts — now grounded in real code

This replaces the speculative version from the first review with what's actually there.

**1. `ProcessingResult` — Accept, formalize from the real contract, don't invent a new shape.**
Real code today:
```python
@dataclass
class ProcessingResult:
    success: bool
    corrected_image: Optional[np.ndarray]
    extracted_text: str
    ocr_confidence: float
    pdf_bytes: Optional[bytes]
    stage_statuses: Dict[str, StageStatus] = field(default_factory=dict)
    warnings: List[str] = field(default_factory=list)
    errors: List[str] = field(default_factory=list)
    timings_ms: Dict[str, float] = field(default_factory=dict)
```
This is simpler than the refinement task's proposal — parallel dicts (`stage_statuses`, `timings_ms`) instead of a `List[StageResult]`, and `errors: List[str]` instead of structured `ProcessingError` objects. The task's ask for structured errors is well justified by this: right now `worker.py` does `"; ".join(result.errors)` to build a user-facing message from bare strings — there's no error code, no stage attribution, no recoverable flag to act on programmatically. Formalizing `StageResult`/`ProcessingError` here is real, not speculative, value. `ProcessingTelemetry` should probably just be `timings_ms` renamed/typed rather than a new object — no need to invent structure the code doesn't already imply.

**2. `ArtifactMetadata` — Accept, but note the real tension with the current design.**
`JobRecord` currently hardcodes three artifact ref fields directly (`processed_image_ref`, `output_pdf_ref`, `output_text_ref`) rather than holding a generic list. That's arguably correct MVP-realism — today there are exactly three artifact kinds and no near-term plan for more. Generalizing to `List[ArtifactMetadata]` is the right long-term shape but is a real schema change to `JobRecord`, not just an addition. Worth deciding explicitly whether V2.1 generalizes now or documents this as a deferred Phase-3-or-later migration once a fourth artifact type actually appears (e.g., a thumbnail) — that would keep today's code untouched.

**3. `OCRProvider` — Accept, unchanged from prior recommendation.**
`ocr.py`'s own docstring already says the class exists specifically so *"Tesseract can be swapped for a cloud OCR API later without touching any other stage."* The abstraction was anticipated in the docstring but never actually extracted into a protocol. Low-cost, already-intended — just needs doing.

**4. Job idempotency — Accept, confirmed as a real gap.**
`JobRecord` has `retry_count`/`max_retries` (infra-failure retries) but genuinely no `idempotency_key`, `worker_id`, or split `started_at`/`completed_at` — only `created_at`/`updated_at`, which get overwritten on every transition, losing history. The scoping caveat from the first review still applies: nothing in the frontend generates a stable client-side key yet, so add the schema now, defer strict duplicate-rejection enforcement until a real retrying client exists.

**5. `RequestContext` — Accept, unchanged.** Still cheap, still no auth, still directly useful — `tenant_id` is already threaded through `job_service.py` and `deps.py` (referenced, not present — see §2), so `RequestContext` would formalize a pattern that's already half-built.

---

## 8. Recommended sequencing, updated

```
1. Decide the folder-structure question (§1) — this determines everything else
2. If restructuring toward apps/+packages/: move files, fix imports, fix route
   prefix (/v1 → /api/v1), reconcile termux_setup.sh + frontend-entrypoint.sh
3. Locate or rewrite the two missing files (deps.py, schemas/job.py)
4. Extract packages/security: move validation ahead of decode (§4),
   add EXIF stripping + filename sanitization
5. Resolve the api↛engine composition-root nuance (§5)
6. THEN draft DOCSCANNER_ARCHITECTURE_BLUEPRINT_V2.1.md — now grounded in
   real, reconciled code rather than either the summary or a fresh guess
7. Bootstrap a persistent GitHub repo with the reconciled structure
8. Re-baseline Build Phase Prompts V1 against V2.1 and resume phase execution
```

Steps 1–5 are a reconciliation pass, not new feature work — nothing here requires writing new pipeline logic, just relocating and hardening what already exists.

---

## 9. Open decision

Everything else in this document I'm confident about. This one genuinely needs your call before I touch any code or draft V2.1, since it's the "major rewrite" your own operating rules ask me to check with you on first.
