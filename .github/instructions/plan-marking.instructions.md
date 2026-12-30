---
description: Status marking rules for persistent plan files
applyTo: '**/*.plan.md'
version: "1.15.0"
last_updated: "2026-12-11"
document_id: "d5e1e5b1-7fbf-47b6-b611-13b803459438"
domain: "prompt-engineering"
goal: "Define status markers and their use in plans"
context_dependencies:
  - ".copilot/context/"
---

# Plan Marking Rules

## Purpose

This file governs plan status format. [Plan execution instructions](./plan-execution.instructions.md) govern when and why to mark status.

## Status Markers

| Marker | Suffix | Use |
|---|---|---|
| ✅ | `(✅ done)` | No work remains |
| 🟡 | `(🟡 todo)` | Pending or awaiting conditions |
| 📌 | `(📌 next steps)` | Deferred post-scope follow-up |

This is the complete marker set. Other glyphs, including ❌, ⛔, 🚫, ⚠️ and strikethrough, MUST NEVER mark item state.

## Coordinated execution

For a coordinated plan, Session 0 alone updates plan step statuses, after accepting the processing session's outputs and checks. Processing sessions report progress through their own beacon and MUST NOT edit plan status. Standalone executors apply these marking rules directly. Session ownership is defined in [plan session design](../../.copilot/context/04.00-planning/10.40-plan-session-design.md); beacon and history records are defined in [execution tracking](../../.copilot/context/04.00-planning/10.70-work-item-execution-tracking.md).

### Status in a table column

A **State**, **Status**, **Phase** or Readiness **Result** column MUST start with a marker from the table above. Words such as *Carried* or *Not expressible* describe presence, not status, and take no marker.

### Sessions and blockers

- A session subsection under *How to run* is an action section. When every Steps row of that session is `✅ done`, suffix its heading `(✅ done)` and start its sessions-table State with `✅ done`; otherwise use `🟡 todo`.
- Blockers and open decisions are actionable items wherever they appear: Readiness blockers, Open decisions, blocker reports and analysis blocker tables. Each carries a Status starting with `🟡 todo` while unresolved and `✅ done` once resolved, naming the resolution.

## Closing an Item That Needs No Work

`(✅ done)` means nothing remains outstanding, whether work was implemented, a premise proved false, a condition was already satisfied, or a guarded state cannot occur.

- MUST NOT use a negative glyph or *withdrawn*, *rejected* or *invalid* to mean resolved.
- MUST record non-obvious closure as `closed by verification: <finding>`.
- Deferred work is not done: park it (📖 [plan execution](./plan-execution.instructions.md#park-lot)) or mark `(📌 next steps)`.

## Format Rules

- MUST use suffix-only notation: `Task text. (✅ done)`.
- MUST NOT use `[x]` or `[ ]`; convert every checkbox on first edit.
- MUST NOT use prefix notation or mix prefix and suffix on one line.
- Completed items MUST include a short note when completion is non-obvious; pending items SHOULD include `To do:` and the reason.
- Heading emojis are decorative. MUST NOT prefix headings with ✅, 🟡 or 📌; use neutral emojis.

## Identifier Readability

Plan-local work-item and step ids MUST use an ordinal where order or existing references depend on it, plus a kebab slug naming the object's work. MUST NOT use a bare or bracketed ordinal in a definition or reference. Follow [documentation instructions](./documentation.instructions.md#readable-identifiers) for all other identifier rules.

## Section Classification

Classify before marking:

| Section type | Definition | Suffix rule |
|---|---|---|
| **Action** | Work to perform, including deliverables and stabilization | `(✅ done)` when complete; `(🟡 todo)` when pending |
| **Analysis** | Analytical work whose documented content is the deliverable | `(✅ done)` when written |
| **Proposal** | Design awaiting implementation | `(🟡 todo)` until realized; then `(✅ done)` |

Goal/objective statements, informational tables and non-actionable structural headings get no suffix.

## Item Classification

| Item type | Definition | Rule |
|---|---|---|
| **Actionable** | Work to create, update, add or remove | MUST carry a suffix |
| **Observation** | A factual statement | MUST NOT carry a suffix |
| **Design decision** | A proposal for how something should work | MUST carry a suffix until implemented |

If removing an item means work will not get done, it is actionable; if a fact will not be recorded, it is an observation.

## Consistency Rules

- Section suffixes, contained items and status-bearing paragraphs MUST agree.
- When status changes, update the section and affected items in the same edit.
- Unmarked actionable bullets in plan sections are NOT allowed.
- Plan tables of contents MUST include sections containing work to do.

## Exit Criteria Mapping

- Use `(🟡 todo)` while any condition is pending.
- Use `(✅ done)` only after all conditions are met.
- Use `(📌 next steps)` only for deferred post-exit follow-up, never pending criteria.

## Cross-Document Applicability

Use this suffix notation for discrete executed or pending work in these documents:

| Document type | Units to mark |
|---|---|
| Issue reports | Step headings and action items under Resolution, Remediation or Fix; Verification, Acceptance and Follow-up items |
| Post-mortems / RCA | Step, phase and fix headings under Resolution or Action items; verification items |
| Change narratives | Numbered items describing executed changes |
| Analysis with action sections | Actions under Recommendations, Next actions, Follow-ups or Verification |
| Analysis with blocker or open-decision tables | Each blocker row's Status cell |

In these documents, `- [x]` and `- [ ]` MUST be rewritten as plain bullets with `(✅ done)` or `(🟡 todo)`; the suffix carries status. For executed-work steps outside plans, follow the procedural-step rule in [documentation instructions](./documentation.instructions.md#procedural-step-markers-executed-work-narratives).

Tutorial and how-to procedures describe work for the reader; they MUST NOT carry authoring-status suffixes.
