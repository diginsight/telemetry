---
status: in-progress
---

## Table of contents

- [How to run this plan](#how-to-run-this-plan)
- [Steps](#steps)

## How to run this plan

| Session | Agent | Model · effort · tier | Starts after | Minutes | AI units | Delegate runs | State |
|---|---|---|---|---:|---:|---:|---|
| 1 | default | `gpt-6-luna` · medium · default | — | 15 | 200 | 0 | 🟡 todo |
| 2 | default | `gpt-6-luna` · medium · default | 1 | 15 | 200 | 0 | ✅ done |

### Session 1 — every row finished

### Session 2 — one row still open (✅ done)

## Steps

| Step | What it does | Mechanism | Needs | Session | Priority | Estimate | Done when | State |
|---|---|---|---|---:|---|---|---|---|
| `finished-step` | Finish the first session | script | none | 1 | high · low risk | 1 min · 12 AIU | The first session is finished | ✅ done |
| `open-step` | Leave the second session open | script | finished-step | 2 | high · low risk | 1 min · 12 AIU | The second session is finished | 🟡 todo |
