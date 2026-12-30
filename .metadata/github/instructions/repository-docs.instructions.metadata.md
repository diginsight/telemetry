---
title: "Change history — repository-docs.instructions.md"
description: "Per-version change history for repository-docs.instructions.md."
document_id: "876ce14d-645f-4a22-acd8-6b29885eb1c6"
document_path: ".github/instructions/repository-docs.instructions.md"
last_updated: "2026-12-17"
---

# Change history — repository-docs.instructions

## v1.16.0 — 2026-12-17

Refer generated-page writers to the scoped gates in `30.40-verification-gates.md` for changed consumers and to final confirmation in `20.20-page-set-verification.md` as the only page acceptance, and state that a gap marks an obligation but never supports a claim. Plans, work items and ordinary articles without `source_sets:` or a `verification_stamp` explicitly get no generated-page gate. Previously the file named only the manager's traceability and coverage gates, leaving writer-side gate scope and acceptance implicit. Compatible: publication, containment, chapter-membership and glossary rules are unchanged, and no gate is added for ordinary Markdown.

## v1.15.0 — 2026-12-11

Clarify structural precedence for generated pages and remove reference entries already named in the rules.

## v1.14.1 — 2026-12-10

Replace the no-renumbering shorthand with the lifecycle's cost assessment; keep the path scope and traceability rules unchanged.

## v1.14.0 — 2026-12-10

Pointed moves, retirement, renumbering, and old-address compatibility to the new lifecycle authority. Old addresses go to the bound redirect register by default, with the moved stub as the fallback, and the Security retired-path exception is unchanged. Page numbering now allows gaps and never renumbers to close one. A page rename is now stated as a move, so its inbound-link migration follows the lifecycle authority.

## v1.13.1 — 2026-11-22

Integrated the peer's documentation improvements from commit `ecd86e0`, preserving the current category layout, repository bindings, stricter existing checks, and prior history.

Peer change rationale:

> Activate the rules for a generated documentation root under `src/docs/` as well as `docs/`, and require the whole-set coverage gate beside the traceability gate before verification or publication. Other rules are unchanged.

## v1.13.0 — 2026-11-13

Activate the rules for a generated documentation root under `src/docs/` as well as `docs/`, and require the whole-set coverage gate beside the traceability gate before verification or publication. Other rules are unchanged.

## v1.12.1 — 2026-11-11

Name the documentation root by role instead of a repository path in the goal, scope and containment rule, so one body serves every repository that adopts it. Only `applyTo` stays repository-bound, because a glob cannot resolve a role; rules, scope and precedence are unchanged.

## v1.12.0 — 2026-11-10

Route Security gap placement and essential limits through the canonical audience contract; permit only reader-safe same-pair derivation, never internal-detail quotation.

## v1.11.3 — 2026-11-09

Repair unresolved documentation guidance and consumer references after category and filename migration; preserve workflow rules, historical identities, and prior history.

Condense the purpose sentence to offset longer canonical references; retain scope, precedence, and all documentation rules.

## v1.11.2 — 2026-11-04

Align application taxonomy, role names, and live consumers; preserve prior identity and history.

## v1.11.1 — 2026-11-04

- Align current development/documentation categories, callable references, and naming policy.

## v1.11.0 — 2026-10-27

Allowed binding-declared requirement companions to be served unlisted and unsearchable while retaining sensitivity restrictions.

## v1.9.1 — 2026-10-14

Clarified shared-baseline precedence, expanded Security glossary coverage, and linked first-use expansions to the authoring source-order rules.

## v1.9.0 — 2026-10-14

Added the universal intent metadata required by the shared contract. Retained the concise moved-page, first-use expansion, and complete Security glossary rules and checklist.
