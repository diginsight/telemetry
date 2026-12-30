---
name: work-item-documentation-closure
description: >
  Refreshes work-item analysis and affected repository documentation after issue
  remediation or plan execution. Use when closing an issue, marking a plan done,
  finishing a feature or fix, or checking documentation impact after implementation.
domain: "prompt-engineering"
goal: "Produce verified documentation closure evidence before an implemented issue or plan is declared complete"
scope:
  covers:
    - "Work-item analysis reconciliation"
    - "Repository documentation impact assessment, update, and verification"
    - "Generated-documentation entry-point selection"
    - "Dependent-plan handoff dispositions at producer closure"
  excludes:
    - "Implementation of the feature or fix"
    - "Unrelated documentation cleanup"
boundaries:
  - "MUST use an explicit implementation change set"
  - "MUST assess every documentation-impact dimension"
  - "MUST select one generated-documentation entry point without invoking the other"
  - "MUST NOT return no-impact without evidence"
rationales:
  - "A single closure procedure keeps issue and plan completion behavior consistent"
  - "Peer entry points prevent recursive documentation orchestration"
---

# Work-item documentation closure

## Purpose

Close documentation impact after implementation, before an issue or plan becomes terminal.

## When to use

Use after issue remediation before completion, before a plan becomes `done`, after an agreed change
alters behavior/design, or to check whether implemented work left documentation stale.

Do not use it for documentation-only edits with no implementation or work-item closure.

## Entry-point routing

For the generated-documentation portion of closure, select exactly one route:

- A small unplanned change set with no plan and no Security-template change MAY use `/update-documentation-from-changes` under the default agent.
- Plan-driven, whole-set and Security-template work uses the manager route: `@10.20-app-documentation manager` or the plan's explicitly authorized equivalent.

Never nest routes. Verify alternate capability, scoped authority, writer release and independent review before writes. Record actual routing; a model label grants no authority.

If no generated page is affected (e.g. PE-only changes), neither route applies. The current executor proves product no-impact.

## Workflow

### 1. Hold the terminal transition

Set or keep `documentation_status: pending`. Keep a plan `in-progress`; do not report the work item fully complete.

### 2. Resolve implementation evidence

List issue/plan-owned files only; exclude pre-existing/unrelated changes. Record resulting behavior and commit/range if available; don't substitute the whole worktree when ownership is unclear.

For plans, resolve the current entry via [execution tracking](../../../.copilot/context/04.00-planning/10.70-work-item-execution-tracking.md). Reuse applicable validation evidence with original fingerprints; closure is not another acceptance run.

### 3. Refresh the work-item record

Read the source analysis, the entry analysis page, and affected sibling analyses. Update current state, implemented solution, acceptance evidence, risks, decisions, and any agreed north-star reconciliation. Preserve dated observations and leave recorded request text unchanged. Mark stale current-looking content superseded when it cannot be refreshed.

### 4. Assess repository documentation

Run the nine-dimension assessment and propagation union defined by [the closure contract](../../../.copilot/context/04.00-planning/10.60-work-item-documentation-closure.md).

- For affected pages with `source_sets`/`verification_stamp` (or new pages requiring them), use the selected route. The manager rebuilds missing prerequisites; the default-agent prompt reports `blocked`. Missing evidence never permits direct edits.
- Use @01.00-writing documentation-builder for affected existing non-generated pages; PE-only changes follow their authoring contracts. Unrelated generated pages need no investigation.

Map every affected page as `Skip`, `Extend`, `Update`, or `Create`. Update only mapped pages. A missing landing for changed behavior is `Create` or `blocked`, never `no-impact`.

### 5. Verify

Verify updated pages against current implementation evidence and apply repository-specific documentation gates using [cost-aware validation](../../../.copilot/context/04.00-planning/10.20-adaptive-validation-patterns.md#cost-aware-validation). Check changed claims and links without rerunning unrelated tests. A failed or partial verification remains `blocked`.

### 6. Record closure

Instantiate [the closure record](./templates/documentation-closure.template.md) in the plan or the entry analysis page. For a producer plan, first complete the [dependent-plan handoff](../../../.copilot/context/04.00-planning/10.60-work-item-documentation-closure.md#dependent-plan-handoff) and record each consumer's disposition under closure evidence. Set:

- `documentation_status: updated` when a work-item or product page changed and passed verification;
- `documentation_status: no-impact` only when the work-item record is current or absent and all nine dimensions plus every mapped or propagated page prove no edit is needed;
- `documentation_status: blocked` when evidence, placement, authoring, or verification remains unresolved.

Only `updated` and `no-impact` permit the terminal transition.

### 7. Record run lessons

When a documentation run executed during this work item, append its lessons (what helped, what failed, which guidance was missing or wrong) to the repository's **PE effectiveness log** role, one dated entry per run. No run, no entry. Never create the PE review log here.

### 8. Capture out-of-scope signals

After closure, run [signal capture](../signal-capture/SKILL.md). Do not convert documentation made stale by this implementation into a deferred signal.

## Error recovery

- Unknown ownership → keep `pending`; resolve an explicit file list/range.
- No authorized route → hold dependent pages, name the missing decision and continue independent work.
- Missing prerequisites → manager rebuilds or prompt sets `blocked`; never bypass evidence rules.
- Unreachable evidence → record page/reason, set `blocked`, keep work non-terminal.
- No impact → record all nine outcomes and prove every mapped/propagated page is current.
- Consumer owned by another active coordinator → send the bounded evidence package; record `pending-owner-handoff` with its owner and resume condition.

<!--
skill_metadata:
  version: "1.6.0"
  last_updated: "2026-12-12"
  created: "2026-09-18"
  document_id: "e73070d9-2e68-4290-adee-5ce3e9014fce"
-->
