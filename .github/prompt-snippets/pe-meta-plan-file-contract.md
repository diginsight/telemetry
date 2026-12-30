<!-- Shared by PE meta mutating workflows; load before plan emission and execution. -->
## Plan output contract (every mutating run)

Both modes persist a plan; `plan` stops after emission, `apply` then executes. Reject `--skip plan-emission` with `CF-05` (required-plan omission).

### 1. Path resolution

Resolve the work-item folder through [execution tracking](../../.copilot/context/04.00-planning/10.70-work-item-execution-tracking.md). Name the plan `<NN>-<meaningful-name>.plan.md`, using the next free ordinal. Reuse the current folder only when it is the applicable work-item folder; do not default persistent plans to scratch storage.

`--plan-file <path>` overrides location/identity, subject to placement and collision checks, never baseline trust. Spillover uses `<NN>-<name>-spillover.plan.md` per [iteration budget](pe-meta-iteration-budget.md).

### 2. Required plan content

Load [plan execution](../instructions/plan-execution.instructions.md). Apply [north-star contract](../../.copilot/context/04.00-planning/10.80-work-item-north-star-contract.md) and [metadata layout](../../.copilot/context/00.00-core/10.30-document-metadata-layout.md). Include `domain`, `source_analysis`, `work_item_id`, and `origin_conversation`; set `request` to the verbatim request or `Resolved invocation:`; initialize `execution_history: []` for new plans. Do not add `created` or fields outside the declared family.

Use the work-item template; pass host-role lint before `actionable`. Resolve readiness; open decisions keep `draft`. Map findings to readable ids, anchors/literal edits, scope tags, principle impacts, downstream landings. Include risk/rollback, decisions, discovery, park lot, and exit criteria.

Instantiate the [validation schedule](../../.copilot/context/04.00-planning/10.30-plan-authoring-discipline.md#validation-schedule) and pending [documentation closure](../skills/work-item-documentation-closure/templates/documentation-closure.template.md). Share checks across criteria. Schedule expensive non-prerequisite acceptance at named milestones; never defer safety prerequisites or treat missing proof as passed.

### 3. First-line marker

The `Resolved invocation:` log MUST include `plan-file=<path>`; omission fails reconciliation.

### 4. Execution modes

A baseline is either `--plan-file` or a plan generated earlier in the same conversation.

| Baseline | Research | Mode |
|---|---|---|
| Absent | Runs | Fresh: generate, then execute only in apply mode |
| Present | Runs | Reconcile: refresh evidence, preserve decisions and history |
| Present | Skipped | Trust: preserve decisions; run the drift guard |
| Absent | Skipped | Invalid at `breadth=full` |

### 5. Evidence and reconciliation

Preserve human decisions (including the plan's `decisions` entries), consent, completed items, and execution history. Escalate conflicting evidence; approved divergence updates metadata/body atomically and passes the full applicable gate.

A baseline substitutes for research, never a new audit's dimension proof. Reconcile/trust runs require fresh anchored evidence per [evidence coverage](pe-meta-evidence-coverage.md). Same-scope/dimension reruns retain `shallow-sweep=suspected` until fresh body-level proof resolves it. Within one execution, reuse equivalent scheduled checks explicitly instead of rerunning them on each save.

### 6. Drift and execution tracking

Trust re-hashes target sections outside the plan body; mismatch pauses affected edits. Fresh/reconcile omit this guard only when targets are unchanged since review.

Use one `execution_history` entry per session; append the actual conversation before its first edit or a resumed segment. Bind results to its `execution_id`, close with outcome, time and evidence locators, and never invent identity.

### 7. Persistence

Progress uses status markers and one `execution_history` entry per session. Preserve terminal plans; link follow-up work to a successor.
<!--
snippet_metadata:
  document_id: "7921d363-ef86-4a5b-ad7c-9f5557a35440"
-->
