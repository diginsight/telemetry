---
description: Rules for executor-bound plan execution, budgets and closure
applyTo: '**/*.plan.md'
version: "1.35.0"
last_updated: "2026-12-20"
document_id: "c5dcff65-8583-4bad-8d56-8efcf40a01ae"
domain: "prompt-engineering"
goal: "Govern persistent-plan execution through closure"
scope:
  covers:
    - "Persistent-plan readiness, execution and closure"
  excludes:
    - "Transient agent-internal todo lists"
    - "Plan status-marker format, owned by plan-marking.instructions.md"
boundaries:
  - "MUST preserve plan lifecycle and closure gates"
context_dependencies:
  - ".copilot/context/"
---

# Plan Execution Rules

## Purpose

Govern execution; `plan-marking.instructions.md` owns format.

## Plan Contract

- MUST follow `10.30-plan-authoring-discipline.md`, `10.80-work-item-north-star-contract.md` and `10.50-run-input-decision-policy.md`.
- Apply 📖 `10.40-plan-blocker-prevention-and-resolution.md` before intake and throughout.
- *Verify/confirm/check/assess* MUST have a negative branch or Discovery gate.

## Executor and Dependency Rules

- Declare executor and session setup per [plan authoring](../../.copilot/context/04.00-planning/10.30-plan-authoring-discipline.md); use [session design](../../.copilot/context/04.00-planning/10.40-plan-session-design.md) for placement and ordering. Only the declared executor runs; never nest orchestrators (Session 0-launched chats are sessions). Pasted text doesn't prove routing.
- Delegate declared units only at bound tiers. Verify routing per [execution tracking](../../.copilot/context/04.00-planning/10.70-work-item-execution-tracking.md); hold mismatches, unauthorized `auto` or unbound model/context unless overridden by owner. Reuse scoped decisions; ask once only for missing authority. Never infer unavailable fields.
- Follow the start template and tracking contract; read only named inputs (ranges for large files, never whole registers) and resume from recorded state after compaction. Declare prerequisites and disjoint writes; obey `plan_concurrency_lanes` and whole-plan ordering, including acceptance and closure.
- Account for prior measured, estimated or unavailable AIU before the next-step helper. Apply `session_controls`, reconcile named-path deltas by reread and merge, follow run-health triggers, and never retry unchanged input or delegate metadata discovery.
- Narrate each row's result and next work. Keep Readiness valid; report blockers with the [blocker template](../../.github/templates/03.00-decisions/10.10-plan-blocker-report.template.md). On pause, keep completed marks and reusable proof; give pending rows a reason and resume condition. Safety and approval gates bind; planning never authorizes checks.
- End with cost/variance, done/total, next rows and decisions.

## Session roles

- Session 0 owns coordinator checks, dispatch, steering, replanning, owner questions, acceptance, closure and lifecycle; it alone updates plan state, running the [coordinator loop](../../.copilot/context/04.00-planning/10.45-coordinated-session-loop.md) to closure.
- A processing session follows only its frozen brief and named inputs. It MUST NOT open the plan, do coordinator work, edit plan state, replan, prompt the owner or message a session. It writes assigned outputs and its beacon and continues independent units.
- Delegates do assigned mechanical work, never steering or replanning. [Plan marking](./plan-marking.instructions.md) and execution tracking own status/history formats.

## Standalone execution

- One executor: intake, preflight and overlap once; no board/next-step/handoff loops; read once unless compacted; batch edits at start, checkpoints and end with one history entry; cost, closure and signals once at close.
- Both topologies MUST apply 📖 `10.60-plan-run-health-and-recovery.md` to variance. Preserve proof; never exit solely on forecast misses.

## Readiness and Lifecycle

- Before `actionable`, pass authoring gates and lint. Set `in-progress` after intake and before step 1; reach `done` only after work, acceptance, docs closure and signals pass.
- `draft` MUST NOT contain executed work. `done`/`superseded` are historical; successors own later/replaced work; `superseded` MUST name `superseded_by`. Set `documentation_status` before work; `pending`/`blocked` bars `done`.

## Execution, Reconciliation, and Refresh

- Before execution/resumption, reconcile target drift via [blocker guidance](../../.copilot/context/03.00-decisions/10.40-plan-blocker-prevention-and-resolution.md); reuse proof, retain compatible edits, and gate unsafe rows. Rank ready rows by [expiring inputs](../../.copilot/context/03.00-decisions/10.60-plan-run-health-and-recovery.md#expiring-inputs) in both topologies; release successors only on accepted predecessor receipts. Use [execution tracking](../../.copilot/context/04.00-planning/10.70-work-item-execution-tracking.md) for output manifests and commit evidence; blocker guidance owns commit/stage/push rules.
- Classify unplanned work under the run-input decision policy. Within-contract amendments preserve marks and rerun affected checks; owner-approved same-goal changes extend this plan; ambiguity gates affected rows; goal replacement needs a successor.
- Refresh MUST run `00.30-update-work-item.prompt.md`, revalidate intent first, preserve request/history/completed work and NEVER rewrite `done`.

## Closure

- Apply `plan-marking.instructions.md`. After validation, run `work-item-documentation-closure/SKILL.md`, including dependent-plan dispositions, and record `updated`/evidenced `no-impact`; then run `signal-capture/SKILL.md` and land all signals before `done`.

## References

- **📖** `.copilot/context/04.00-planning/10.30-plan-authoring-discipline.md`
- **📖** `.copilot/context/04.00-planning/10.80-work-item-north-star-contract.md`
- **📖** `.copilot/context/03.00-decisions/10.40-plan-blocker-prevention-and-resolution.md`
- **📖** `.github/templates/03.00-decisions/10.10-plan-blocker-report.template.md`
- **📖** `.github/instructions/plan-marking.instructions.md`
- **📖** `.github/prompts/04.00-planning/00.30-update-work-item.prompt.md`
- **📖** `.github/skills/signal-capture/SKILL.md`
- **📖** `.github/skills/work-item-documentation-closure/SKILL.md`
