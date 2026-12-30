---
title: Decorated exit criteria fixture
status: actionable
budget:
  sessions: 1
  minutes_per_session: 15
  delegate_runs_per_session: 5
  ai_units_per_session: 200
executor:
  agent: default agent
success_criteria:
  - "SC-output-visible: the output is visible"
execution_history: []
decisions: []
---
## Table of contents

- [Readiness](#readiness)
- [How to run this plan](#how-to-run-this-plan)
- [Exit criteria](#-exit-criteria-todo)
- [Steps](#steps)

## Readiness

Actionable: yes — all checks pass.

| Criterion | Result | Evidence |
|---|---|---|
| Executable | ✅ done | The step is bounded |

## How to run this plan

| Session | Agent | Model · effort · tier | Minutes | AI units | Delegate runs |
|---|---|---|---|---|---|
| 1 | default agent | gpt-6-luna · medium · default | 15 (12) | 200 | 0 |

Paste:

```text
Execute decorated-exit-criteria.plan.md as the default agent, using gpt-6-luna at medium effort and the default context tier.
```

## 🎯 Exit criteria (🟡 todo)

- `SC-output-visible`: The output is visible. (🟡 todo)

## Steps

| Step | Mechanism | Needs | Session | Priority | Estimate | Done when | State |
|---|---|---|---|---|---|---|---|
| run-check | Run the check | none | 1 | high · low risk | 2 min · 20 AIU | The output is visible | 🟡 todo |
