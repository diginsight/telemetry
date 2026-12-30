---
title: "Change history — plan-execution.instructions.md"
description: "Per-version change history for plan-execution.instructions.md."
document_id: "c5dcff65-8583-4bad-8d56-8efcf40a01ae"
document_path: ".github/instructions/plan-execution.instructions.md"
last_updated: "2026-12-20"
---

# Change history — plan-execution.instructions

## v1.35.0 — 2026-12-20

- Reuse approvals at intake and route variance in both topologies to run health without relaxing limits.

## v1.34.0 — 2026-12-17

- Execution and resumption, standalone or coordinated, now rank ready rows by the shared expiring-inputs rule and release successors only on accepted predecessor receipts. Previously the instruction named no ranking or receipt rule; plans without windows keep the legacy order.
- Compatibility: restatements trimmed to stay within budget — lint joins the `actionable` gate bullet, Session 0 acceptance stays in its role bullet, the run-input policy link is already in the plan contract, and beacon contents are owned by the processing brief.

## v1.33.0 — 2026-12-13

- Session 0 launches, watches, steers, and replans processing sessions and stays active until acceptance and closure; a coordinator-launched chat is not a nested orchestrator. Drop restatements owned elsewhere (checkbox ban in plan marking, processing sessions never asking, planning never authorizing checks).

## v1.32.0 — 2026-12-12

- Route validated plan closure through the documentation-closure skill and dependent-plan dispositions.

## v1.31.0 — 2026-12-11

- Separate coordinated processing duties from Session 0 plan ownership and define the lean standalone path.

## v1.30.0 — 2026-11-25

- Bound session reads and control cadence; clarify recovery triggers and phase-boundary narration.

## v1.29.0 — 2026-11-23

- Route session execution through the shared start template for readiness, recovery, accounting and end reporting.

## v1.28.0 — 2026-11-20

- Link execution tracking for session output manifests and the blocker policy for commit, stage, and push requirements.

## v1.27.0 — 2026-11-10

- Require whole-plan ordering at multi-plan creation, promotion, and dependency changes, including acceptance and closure.

## v1.26.0 — 2026-11-06

- Replace legacy guidance identifiers with current references; add run-health recovery and changed-input retry rules.

## v1.25.0 — 2026-11-04

- Enforce one startup intake, change-scoped continuation, checkpoint ledger lint and pre-intake cost accounting without weakening safety or completion gates.

## v1.24.0 — 2026-11-04

- Made writer-change reports an impact-analysis and replan trigger, not a barrier; require compatible-change reconciliation and row-scoped gates.

## v1.23.0 — 2026-10-28

- Case 2: owner-agreed same-goal divergence extends the plan (05.11); only goal replacement needs a successor.
- Case 1: a model mismatch is asked once before intake and a recorded owner override is honoured; capacity or infrastructure stops are split or relaunched, not retried; the Narrate rule requires plain-language progress at each row or phase boundary.
- Budget bullets now point to 05.18 instead of restating it, so the file ends no larger than before.

## v1.22.0 — 2026-10-26

- Enforced host-setup/message separation and verification of exposed execution settings; pasted prose cannot establish actual routing.

## v1.21.0 — 2026-10-26

- Required cumulative resource monitoring and forecasting at row boundaries.

## v1.20.1 — 2026-10-26

Reconciled portable guidance and dependent consumers; preserved repository facts and execution evidence in their local role owners.

## v1.20.0 — 2026-10-21

- Changed budget boundaries into monitored replan triggers; preserve goal evidence and resumable state instead of stopping solely on estimates.

## v1.19.0 — 2026-10-19

- Added pre-flight and first-line intake, row-gated blocker handling, the completed-session outcome, and the shared blocker-report shape.

## v1.18.0 — 2026-10-19

- Made blocker policy mandatory before intake independently of session read lists, required bounded recovery, and required decision tables on all unresolved exits.
- Aligned intake failure handling with recovery and moved inline history here.

## v1.17.0 — 2026-10-18

- Clarified first-fit degradation, budget-safe rescheduling and isolated-resource concurrency.

## v1.16.0 — 2026-10-16

- Added budget-aware priority, step boundaries and Readiness refusal.

## v1.15.0 — 2026-10-16

- Bounded session execution, routing, progress and cost.

## v1.14.0 — 2026-10-10

- Added executor/intake, dependencies, nesting and ledger rules.
