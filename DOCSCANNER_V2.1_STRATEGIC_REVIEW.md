# DocScanner Architecture Blueprint V2.1 — Strategic Review

**Role:** Senior Staff Engineer / Lead Architect
**Reviewed against:** Product Vision, Product Spec, Engineering Charter, Engineering Audit Protocol, Build Phase Prompts V1, Blueprint V2 (summary), and the newly uploaded V2.1 Refinement Task
**Objective:** Determine whether — and how — to proceed from "refinement task received" to "repo created, building starts"

---

## Verdict

**Proceed, but two prerequisite gaps should be closed first.** The refinement task itself is well-designed — it's internally consistent with the Engineering Charter, doesn't violate any of the eight "must preserve" principles, and asks for exactly the kind of contract-hardening that's cheap now and expensive to retrofit later. I'm not going to relitigate its premise.

What I will not do is draft `DOCSCANNER_ARCHITECTURE_BLUEPRINT_V2.1.md` in the same turn as this review. Two things need to be settled first, and both change what "V2.1" should actually say.

---

## Finding 1 — The stated source of truth isn't fully in front of me

The refinement task names `DOCSCANNER_ARCHITECTURE_BLUEPRINT_V2.md` as the baseline and says "if any instruction conflicts with it, the blueprint wins." I don't have that file — I have `docscanner-architecture-blueprint-v2-md-summarize.md`, which is a **summary**, and it says so explicitly (it flags its own Section 14 as missing, and several numeric limits as unspecified).

A summary is lossy in exactly the places a refinement task needs precision: the RACI table in Section 5, the full Section 8 security model, the exact wording of Section 2's principles. I can reconstruct a lot of this from `DOCSCANNER_BUILD_PHASE_PROMPTS_V1.md`, which quotes and operationalizes V2 heavily — but "reconstruct from a summary plus a downstream document" is not the same epistemic footing as "read the source."

**This matters concretely:** one of the required V2.1 outputs is "Updated Component Structure — show only changed areas." I can't reliably diff against a document I haven't read in full.

## Finding 2 — This session has no access to the regenerated codebase

Per what's on record from our prior work: `packages/engine` was rebuilt and validated (five-stage pipeline, no-exception `process()` contract), `packages/jobs` is partially complete (five-state lifecycle including `RETRYING`, `WorkerPool`, `StaleJobSweeper`), `packages/storage` has both backends with checksum-verified migration tooling, and the frontend is done. A Phase 1 discovery audit of that disk state was the planned next step, pending your go-ahead.

That audit can't happen in *this* conversation — the container backing this chat starts empty every time, and nothing indicates that rebuilt code was ever pushed somewhere persistent. If it's still sitting in a prior session's environment or on your Termux device, it's real but I can't see it. If it only ever existed inside a Claude sandbox that's since reset, it's gone again, and "create a repo and start building" needs to include re-generating it, not just wrapping it.

This is worth surfacing on its own merits, separate from the refinement task: **building inside an ephemeral tool sandbox without a persistent remote is a structural risk to this project**, independent of any architecture question. It's already cost you Phases 0–4 once.

---

## Finding 3 — The refinement task holds up against the charter

| Must-preserve principle | Does the refinement task honor it? |
|---|---|
| Keep `packages/engine` pure | Yes — none of the five contracts touch engine internals; `ProcessingResult` formalizes an existing boundary, doesn't add one |
| Interfaces before infrastructure | Yes — `OCRProvider` is a structural seam with one concrete implementation (Tesseract), not new infra |
| Avoid premature distributed systems | Yes — nothing here implies Redis/Kafka/event sourcing |
| Avoid premature AI abstractions | Yes — explicitly forbids `packages/ai`, `ModelProvider`, `EmbeddingProvider` |
| Avoid premature auth | Yes — `RequestContext` is tracing-only, explicitly no JWT/roles |
| Prefer incremental migration | Yes — additive contract, not a rewrite |
| Keep MVP realistic | Mostly — see the idempotency caveat below |
| Every abstraction needs a reason | Mostly — see below, one contract is weaker than the others on this test |

---

## Section-by-section evaluation

Applying the charter's own test — *"what breaks today without this?"* — to each required contract.

### 1. ProcessingResult / StageResult / ProcessingError / ProcessingTelemetry — **Accept**
This is the actual seam between four packages that today only *reference* `ProcessingResult` without a formal definition anywhere I have visibility into. Formalizing it isn't new complexity, it's naming something that already has to exist for the engine's no-exception contract to be checkable at all. Once discovery access is restored, this should be extracted from the real engine code, not invented fresh — the field names likely already exist in some form given "per-stage statuses, warnings, errors, and timing" is already a stated pattern.

### 2. ArtifactMetadata — **Accept, with one open design decision**
Storage already has checksums (per the migration tooling) — this contract mostly formalizes what's partially built rather than adding new machinery. The one real decision the task doesn't resolve: **does `ArtifactMetadata` live in `packages/storage` or `packages/jobs`?** Content-type/checksum/storage-key are storage concerns; but "per-job metadata tracks infrastructure decisions" is already an established jobs-layer pattern. I'd lean `packages/storage` owns the type, `packages/jobs` references it by ID inside `JobRecord` — but this is a judgment call worth your explicit sign-off, not something to silently decide inside V2.1.

### 3. OCRProvider — **Accept**
Interface-first design for a single-implementation component is already house style (abstract `JobStore` before `MemoryJobStore`/`RedisJobStore`, abstract `QueueBackend`, abstract `StorageBackend`). This is the same move applied to OCR. It costs a protocol definition and zero runtime dependencies — it doesn't fail the "premature complexity" test because it isn't infrastructure, it's a type boundary.

### 4. Job idempotency — **Accept, but scope the enforcement**
Adding the fields (`idempotency_key`, `attempt_count`, `worker_id`, `started_at`, `completed_at`, `last_error`) to `JobRecord` is cheap and should happen now — schema debt is expensive to fix after Phase 6 (SQLite) and Phase 7 (Redis) backends exist. But the *behavior* — "duplicate submission returns existing job" — only matters once a client actually resends requests with a stable key. The Phase 4 frontend (plain JS, adaptive polling) doesn't currently generate or persist idempotency keys across retries. Recommendation: define the contract and the dedup semantics in V2.1 now, but don't treat "reject duplicates" as something Phase 3's API has to enforce on day one — flag it as activated once a real retry-capable client exists. This keeps the MVP realistic per the charter rather than building enforcement logic with no caller.

### 5. RequestContext — **Accept**
Cheap, tracing-only, directly useful for the structured logging that Phase 2 already does around job-state transitions. No objections.

### 6. Additional improvements — mixed
- **Config boundary** — already satisfied. `pydantic-settings` as sole `os.environ` reader is an established pattern. No action needed beyond restating it in V2.1.
- **Error contract** — `ProcessingError(code, stage, message, recoverable)` overlaps with the `errors` field already proposed inside `ProcessingResult`. These should be the *same* type, not two parallel error shapes — consolidate rather than let both exist.
- **Contract versioning** — worth a light touch: a `schema_version` field on `JobRecord` and `ArtifactMetadata` specifically, since both get serialized to SQLite (Phase 6) and Redis (Phase 7). Cheap insurance, low cost, real future payoff — accept.
- **Architecture enforcement** — an AST-level `api ↛ engine` test already exists. The task's suggestion (`engine ↛ storage`, `security ↛ engine`) is the same pattern extended, not a new mechanism. Accept — this is exactly the kind of "machine-verified, not convention" move the charter already committed to.

---

## What this changes versus the summarized V2

Two concrete drifts worth naming so V2.1 doesn't get drafted against a stale baseline:

- **Job states:** the V2 summary's data table lists 4 job states (`QUEUED, PROCESSING, COMPLETED, FAILED`). The actual build already ships 5, with `RETRYING` added in Phase 2 as "a cheap correctness measure." V2.1 should encode the built reality, not the summary's count.
- **Artifact checksums:** the summary doesn't mention checksums at all under the storage model. The actual `packages/storage` already has checksum-verified migration tooling. `ArtifactMetadata` should formalize what's partially there, not propose it as if from zero.

This is a second reason discovery access matters — the summary is not just incomplete, it's already slightly behind what you've built.

---

## Recommended sequencing to "create a repo and start building"

```
1. Resolve Finding 1 (source doc) and Finding 2 (code access) — see questions below
2. Draft DOCSCANNER_ARCHITECTURE_BLUEPRINT_V2.1.md
      — grounded in real code where accessible, flagged assumptions where not
3. Bootstrap a PERSISTENT repo (GitHub — reachable from this environment,
   so I can scaffold, commit, and push directly instead of building in a
   sandbox that resets)
      — folder structure per V2.1 Section 4
      — README, .gitignore, initial commit
4. Re-baseline Build Phase Prompts V1 against V2.1
      — mainly Phase 1 (engine/security) and Phase 2 (jobs) sections,
        since that's where ProcessingResult/JobRecord/ArtifactMetadata live
      — this should be a small diff, not a rewrite of the phase document
5. Resume phase-by-phase execution against the updated prompts
```

Step 3 is the one I'd push hardest on regardless of how you answer the questions below: whatever we build next should land somewhere that survives a sandbox reset. Everything downstream of that — the elite-engineering-leverage version of this project — depends on the artifacts actually persisting.

---

## Open decisions

I've made the calls I'm confident about above. Two things genuinely need your input before I draft V2.1 or touch a repo.
