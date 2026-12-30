---
title: "04.00-planning"
description: "Generated index for the 04.00-planning context category and its routes."
domain: "prompt-engineering"
authoritative_sources:
  - "../STRUCTURE-README.md"
  - "../00.00-core/10.10-capability-map.md"
---

# 04.00-planning

## Purpose

Analysis and plan contracts, work-item identity, execution tracking, and adaptive validation.

## Referenced by

- The [guidance structure contract](../STRUCTURE-README.md) defines generated category-index requirements.

## Reading order

### Core rules and completion

- [Adaptive execution budget](10.10-adaptive-execution-budget.md)
- [Adaptive validation patterns](10.20-adaptive-validation-patterns.md)
- [Plan authoring discipline](10.30-plan-authoring-discipline.md)
- [Plan session design](10.40-plan-session-design.md)
- [Coordinated session loop](10.45-coordinated-session-loop.md)
- [System parameters](10.50-system-parameters.md)
- [Work item documentation closure](10.60-work-item-documentation-closure.md)
- [Work item execution tracking](10.70-work-item-execution-tracking.md)
- [Work item north star contract](10.80-work-item-north-star-contract.md)
- [Request trace and goal fit](10.85-request-trace-and-goal-fit.md)

### Specialized workflows

- [Migration scale gate](40.10-migration-scale-gate.md)

## Routes and other roots

### Agents

#### Visible routes and stages

- [Task researcher](../../../.github/agents/04.00-planning/10.10-task-researcher.agent.md) — Task research specialist for comprehensive project analysis - Brought to you by microsoft/edge-ai
- [Task planner](../../../.github/agents/04.00-planning/10.20-task-planner.agent.md) — Create actionable implementation plans from verified evidence with targeted, cost-bounded validation

### Prompts

#### Route entry points

- [Investigate work item](../../../.github/prompts/04.00-planning/00.10-investigate-work-item.prompt.md) — Create or reconcile an issue analysis and close its implementation-caused documentation impact
- [Create work item plan](../../../.github/prompts/04.00-planning/00.20-create-work-item-plan.prompt.md) — Create a clear, cost-bounded, actionable plan from a work-item analysis.
- [Update work item](../../../.github/prompts/04.00-planning/00.30-update-work-item.prompt.md) — Bring an existing plan or analysis back into alignment with the current repository: revalidate its north star first, then re-evaluate its items

### Templates

#### Shared inputs and base shapes

- [Plan session start message](../../../.github/templates/04.00-planning/10.10-plan-session-start-message.template.md) — Session entry message with mandatory blocker recovery and decision-ready reporting on early exits.
- [Work item plan](../../../.github/templates/04.00-planning/10.20-work-item-plan.template.md) — [One-sentence summary of the plan and its impact]


## References

- **📖** [Guidance structure contract](../STRUCTURE-README.md)
- **📖** [Capability map](../00.00-core/10.10-capability-map.md)

<!--
context_metadata:
  version: "1.0.7"
  last_updated: "2026-12-13"
  document_id: "73a2b846-53fe-4871-8d34-baf23a475294"
-->
