---
title: Lanes fixture
status: actionable
budget:
  sessions: 1
  minutes_per_session: 15
  delegate_runs_per_session: 5
  ai_units_per_session: 200
executor:
  agent: default agent
execution_history: []
decisions: []
---
## Table of contents

- [Readiness](#readiness)
- [How to run this plan](#how-to-run-this-plan)
- [Steps](#steps)

## Readiness

Actionable: yes — all checks pass.

| Criterion | Result | Evidence |
|---|---|---|
| Executable | ✅ done | The dependency chain and bounded background step are explicit |

## How to run this plan

| Session | Agent | Model · effort · tier | Minutes | AI units | Delegate runs |
|---|---|---|---|---|---|
| 1 | default agent | gpt-6-luna · medium · default | 15 (12) | 200 | 1 |

Paste:

```text
Execute lanes.plan.md as the default agent, using gpt-6-luna at medium effort and the default context tier.
```

## Steps

| Step | Mechanism | Needs | Session | Priority | Estimate | Done when | State |
|---|---|---|---|---|---|---|---|
| prepare-lane | Prepare the background task | none | 1 | high · low risk | 2 min · 20 AIU | The task is ready to launch | 🟡 todo |
| background-review | delegate · background ~4 min | prepare-lane, ready.plan.md#S1.1-ready-check | 1 | medium · low risk | 3 min · 30 AIU | The review result is integrated | 🟡 todo |
