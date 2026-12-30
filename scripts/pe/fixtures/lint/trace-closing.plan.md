---
title: "Trace placement fixture"
description: "Equivalent trace metadata at the end of frontmatter or in the closing block."
status: "in-progress"
goal: "Keep lint output independent of trace placement."
scope:
  covers: [trace metadata]
  excludes: []
boundaries: [MUST preserve existing lint results]
success_criteria: [Top and closing layouts produce the same findings]
domain: prompt-engineering
categories: [plan]
request: ./request.md
source_analysis: ./source.analysis.md
work_item_id: trace-placement-fixture
author: Fixture
date: 2026-10-20
preconditions: []
executor: {}
budget: {}
publish: false















---

# Trace placement fixture

| Step | What it does | Mechanism | Needs | Done when | State | Session | Priority | Estimate |
|---|---|---|---|---|---|---:|---|---|
| `trace-reader` | Reads trace metadata | script | none | Metadata is available | 🟡 todo | 1 | medium · low risk | 2 min · 20 AIU |

<!--
work_item_metadata:
  verified_commit: abcdef0123456789
  verification_fingerprint: fixture-fingerprint
  origin_conversation:
    conversation_id: trace-fixture
    conversation_link: agent-host-session://trace-fixture
  derivation_context:
    ref: ./request.md
    role: request
    kind: source
    unavailable: false
  execution_history:
    - execution_id: trace-fixture-run
      session: 1
      outcome: completed
      evidence: []
-->
