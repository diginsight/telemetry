---
title: Draft blockers fixture
status: draft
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
- [Steps](#steps)

## Readiness

Actionable: no — 1 blocker.

| Criterion | Result | Evidence or blocker |
|---|---|---|
| Goal fit | 🟡 blocked | blocker: unresolved-target |

### Readiness blockers

| Blocker | Criterion · check | Why it blocks | Best resolution | Resolver and cost | Gates |
|---|---|---|---|---|---|
| unresolved-target | Goal fit · confirm target | The target is not approved | Ask the owner to confirm it; otherwise defer the work | Owner · 1 decision | All implementation steps |

## Steps

| Step | Mechanism | Needs | Session | Priority | Estimate | Done when | State |
|---|---|---|---|---|---|---|---|
| assess-target | Review target approval | none | 1 | medium · low risk | 1 min · 1 AIU | Target approval is recorded | 🟡 todo |
