---
description: "Shared closure record for analysis and plan documentation-impact evidence"
domain: "prompt-engineering"
goal: "Record enough evidence to prove implementation-caused documentation drift was updated or assessed as no-impact"
scope:
  covers:
    - "Implementation change set, documentation mapping, update, and verification outcomes"
  excludes:
    - "The underlying implementation or full impact analysis"
boundaries:
  - "MUST NOT declare no-impact without nine-dimension and propagation evidence"
rationales:
  - "One record shape keeps issue and plan closure evidence comparable"
---

## 📚 Documentation closure (🟡 todo)

| Evidence | Outcome |
|---|---|
| Implementation change set | [Explicit paths, commit, or range; unrelated changes excluded] |
| Execution reference | [Plan path and execution_id; origin conversation for non-plan work; unavailable reason if needed] |
| Resulting behavior | [What the repository now does differently, or diagnosis-only] |
| Work-item analysis | [Updated paths, already current, absent, or blocked with reason] |
| Impact assessment | [Nine dimensions assessed; link or concise outcome per dimension] |
| Propagation | [Additional pages selected, or none with evidence] |
| Product documentation | [Updated/created/unchanged paths, or blocked with reason] |
| Verification | [Targeted checks and outcomes; reused proof keeps its original locator and source identity] |

<!-- On closure, change the heading suffix to `(✅ done)` and status to
     `updated` or `no-impact`. A blocked or pending result remains `(🟡 todo)`. -->

<!--
template_metadata:
  version: "1.1.0"
  last_updated: "2026-09-26"
  created: "2026-09-18"
  consumers:
    - "work-item-documentation-closure"
    - "10.30-issue.template.md"
    - "plan-execution.instructions.md"
-->
