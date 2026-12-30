---
description: Enforcement rules for validation artifacts — the catalog, progress files and per-run evidence trees that record what the validation machinery specified and what it observed
applyTo: 'tests/validation/**'
version: "1.1.2"
last_updated: "2026-11-04"
domain: "testing-validation"
goal: "Make every validation claim auditable by a reviewer who was not present for the run"
rationales:
  - "A verdict without the command that produced it is an assertion, not evidence — and assertions are exactly what a validation machine exists to replace"
  - "Specifications and results in one file make a case that was never run indistinguishable from a case that passed"
  - "A catalog whose hub counts disagree with its detail files is worse than no hub, because it is trusted"
  - "Run evidence that is publishable will eventually be published, and a working record in the documentation site misleads readers about what the product does"
context_dependencies:
  - ".copilot/context/10.10-app-validation/"
  - "tests/validation/bindings/"
---

# Validation Artifact Rules

## Purpose

Rules for the living artifacts of validation: the test-case **catalog**, the **progress** files, and the per-run **evidence** trees. These rules are repository-agnostic; the table at the end says where each repository declares its local values.

📖 **How to validate**: `.copilot/context/10.10-app-validation/`
📖 **What to validate here**: the binding layer named in the bindings table below

## Scope

MUST apply to every file under the validation root. MUST NOT apply to per-issue `_validation/` folders, which record a single change's runtime check and are governed by `testing-validation.instructions.md`. Per-issue validation and catalog validation are separate concerns and MUST NOT be merged.

## Rules — separation of concerns

- **[C1]** Catalog files hold **specifications** only. Progress files hold **results** only. NEVER record a verdict in a catalog file, and NEVER record a case definition in a progress file.
- **[C1]** Case numbers are stable within their surface. NEVER renumber — a case id appears in run folder names and must stay resolvable.
- Dismissed cases MUST be retained with a timestamp and moved to the end of their surface's table. NEVER delete them; deleting loses the record that the scenario was considered and invites its rediscovery.
- The catalog hub MUST be recalculated on every catalog edit. A hub whose counts disagree with its detail files is a defect.

## Rules — every case is complete

Every case MUST carry, without exception:

- A **Status** — ✅ Active, ⏸️ Disabled, or ❌ Dismissed. No case may be persisted without one.
- An **Expected** value. A case with an empty Expected cannot produce a verdict and is invalid.
- A **Description** naming the scenario or branch under test.
- For pipeline cases, a **Stage** and a **Profile**.

> 🚨 **[C1]** A pipeline case with no declared Profile MUST NOT run. The default is not "both" — an undeclared profile on a fault-injection case is how injection reaches authoritative data.

## Rules — evidence

- **[C1]** Every executed case MUST have its own folder containing `00.00-validation-sequence.md`. NEVER a shared sequence file covering several cases.
- **[C1]** Every step in a sequence MUST carry the command that produced its observation, in a fenced code block, copy-pasteable. A step showing only a result is **INVALID**.
- Where a command was generated rather than typed, the generated file MUST be saved into the case folder and linked. A check nobody can re-run is not evidence.
- Sequence files MUST be authored **before** the commands are run. Retroactive sequences reconstructed from memory are forbidden — they record what the author remembers, not what happened.
- Payload files hold content only. NEVER append a status line to a body file, and NEVER commit a token, connection string or key.

## Rules — verdicts

- Verdicts MUST come from the closed set: `PASS`, `FAIL`, `DIFFERS`, `PENDING`.
- A `DIFFERS` MUST cite an entry in the binding layer's known-acceptable-differences file. **An uncited difference is a `FAIL`.**
- A `PENDING` MUST name the precondition not reached. `PENDING` is a coverage measurement, never a soft pass.
- A run whose verdict is `FAIL` MUST NOT be reported as a partial success.

## Rules — the run report

- Every run folder MUST contain `00.00-run-report.md`.
- The report MUST contain a **"What this run did not cover"** section, and it MUST NOT be empty. A report without it overstates its own result.
- The report MUST state whether the upstream observation was taken independently of the component under validation. Where it was not, the run MUST NOT claim the identities that independence underwrites.
- Every run folder MUST contain `_snapshot/` holding the catalog and progress files as they stood at run time, so a historical run stays readable after the catalog moves on.

## Rules — publication

- **[C1]** Every artifact under the validation root MUST be marked `publish: false`.
- NEVER wire a run folder, catalog or progress file into site navigation or render configuration.
- The validation root is a working record, not documentation. Content a reader needs belongs in the documentation tree, referenced from here.

## Never do

- NEVER record a verdict you did not observe.
- NEVER widen a tolerance to make a failing check pass — that converts a defect into a policy.
- NEVER inject a fault under a profile whose data is not disposable.
- NEVER write to the layers under validation. Validation observes; it does not participate.
- NEVER declare a run complete while an active case has no sequence file.

## Required artifact shapes

📖 Per-case evidence, pipeline: `.github/templates/10.10-app-validation/10.10-output-pipeline-validation-sequence.template.md`
📖 Per-case evidence, interactive: `.github/templates/10.10-app-validation/10.40-output-validation-sequence.template.md`
📖 Per-run roll-up: `.github/templates/10.10-app-validation/10.30-output-validation-run-report.template.md`
📖 Catalog and progress: `.github/templates/10.10-app-validation/10.20-output-validation-catalog.template.md`

## Repository bindings

This file holds no repository values. The layout is the default defined by `.copilot/context/10.10-app-validation/10.10-binding-layer-contract.md`, relative to the **validation root**; a repository that differs declares its roots in `AGENTS.md` § *Where knowledge lives*.

| Binding | Resolved from |
|---|---|
| Validation root | `AGENTS.md` § *Where knowledge lives* (default `tests/validation/`) |
| Catalog hub | `<validation root>/catalog/00.00-catalog-index.md` |
| Progress hub | `<validation root>/progress/00.00-progress-index.md` |
| Run evidence root | `<validation root>/runs/<YYYYMM>/<DD.HH.mm.ss>-<slug>/` |
| Binding layer | the binding root, same table |
| Run driver, independent probes, check scripts | the binding root → data access and validation mode config |
| Per-issue validation (off-limits) | `<work-item root>/**/_validation/` |

<!--
instruction_metadata:
  document_id: "81ef2618-270a-45c6-a85a-a5335eaedd92"
-->
