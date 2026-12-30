---
description: Rules for traceability, chapter membership, and evidence containment in generated docs
applyTo: 'docs/**, src/docs/**'
version: "1.16.0"
last_updated: "2026-12-17"
domain: "application-development"
goal: "Enforce traceable, safe, structurally valid repository documentation."
scope:
  covers:
    - "Generated-page evidence and traceability rules"
    - "Chapter membership, moved-page, and glossary invariants"
    - "Evidence containment under the documentation root"
  excludes:
    - "Page-shape authoring and Security-specific hierarchy owned by linked context"
    - "Plan lifecycle and work-item metadata"
boundaries:
  - "MUST require evidence-backed claims and stop publication on failed gates"
  - "MUST keep private evidence and run-management details out of rendered pages"
context_dependencies:
  - ".copilot/context/10.20-app-documentation/"
---

# Repository documentation instructions

## Purpose

Keep generated pages and evidence traceable and contained.

## Scope and precedence

- `documentation.instructions.md` is the shared Markdown baseline, and `article-writing.instructions.md` supplies voice and mechanics for every page. For generated pages, page contracts and bound templates take structural precedence over Diátaxis article patterns and required article elements. This file adds generated-page rules and overrides no other rule. Generated pages are exempt only from the baseline's Conclusion, References, and bottom validation-metadata rules; stamps and anchors replace the latter two. All other baseline rules apply, including the introduction and TOC above 500 rendered words.
- A lead orientation section is the introduction. Count visible headings, prose, and table cells; exclude frontmatter, comments, code, and collapsed `<details>`.
- Page/chapter rules apply to `source_sets:` or `verification_stamp`; plans, work items and ordinary articles without either get no generated-page gate. Containment applies throughout the documentation root, including `_evidence/`, `_validation/`, and `_analysis/`.
- `content-classification.instructions.md` governs classification; `plan-execution.instructions.md` and `plan-marking.instructions.md` govern plans.

## Rules — generated pages

- Declare role-only `source_sets:` and a `verification_stamp` naming template, version, and evidence; update them with the body. Without a stamp, the page is unverified.
- Put a non-rendered dossier anchor after every factual claim, or mark a gap with `<!-- ^[gap] -->`. Check raw Markdown including table cells. Anchors follow claim punctuation or end a fragment cell; they cannot be visible, standalone, or precede punctuation. Structural headings, TOCs, and link-only cells need none.
- Use `_discovery:{section-key}` and `_inventory:{entry-key}` only for their defined records; decision ids are not evidence. Verbatim catalogue text needs a source locator and dossier anchor.
- The manager and publication build MUST run the Documentation traceability and coverage gates. Findings block verification and publication; interrupted or failed runs stay incomplete. Writers run the scoped gates in `30.40-verification-gates.md` for changed consumers; only final confirmation in `20.20-page-set-verification.md` accepts a page. A gap marks an obligation, never supports a claim.
- Security gap placement follows `20.91-security-audience-contract.md`. Qualify claims by evidence kind; links name subjects.
- Keep run-state ids and management-artifact pointers out of prose. Repository evidence may be named and linked. Preserve and classify each `<!-- human-authored: preserved across regeneration -->` block.
- Expand each abbreviation or code at first use as `Expanded form (CODE)`, including headings, tables, and link text. Follow the allowed expansion-source order and confidence rules in `10.40-documentation-authoring-criteria.md`. A page H1 that repeats the settled title is exempt; expand the code at its first use after the H1.
- Moves, retirement, numbering and compatibility MUST follow `10.65-documentation-lifecycle.md`. Use the bound redirect register; stubs are a fallback for unsupported renderers. Current pages MUST NOT link to old addresses except from an overview's moved-pages table. Security's owner-approved retired paths stay absent: no redirects, tombstones or inbound links (`20.90-security-documentation-structure.md`).
- The Appendix Security glossary MUST define every code and evidenced meaning on every published Security page, including the glossary.

## Rules — chapter membership

- Read chapter identity, label, and icon from `metadata.yml`, not paths. Keep folder `NN.00-` and metadata `order` aligned.
- Prefix non-index pages uniquely per folder with `NN-` from `01`; assess gap closure under the lifecycle. Match the overview Pages or requirement-links table. Overviews list immediate pages/child sections only. Filenames carry order; `00-overview.md` lists the overview first.
- Never rename an existing folder to create a chapter; update its metadata. A page rename is a move.

## Rules — evidence containment

- Mark `_evidence/` and `*.internal.md` `publish: false`; mark companions `classification: internal`. Bindings permit unlisted, unsearchable companions; flags aren't access controls.
- Never quote internal-only content or dossiers; the Security audience contract permits same-pair reader-safe derivation only. References may name its own companion path, not link it or expose another. Stamps name cited dossiers.
- Never publish secrets, personal data, internal hostnames/endpoints, or exploit-actionable detail. Regenerate dossiers through their investigator; never hand-edit them.

## Quality checklist

- [ ] Role-only `source_sets:` and a current stamp match the template, version, and evidence.
- [ ] Claims have adjacent resolving anchors or explicit gaps; labels and codes meet first-use rules.
- [ ] Chapter metadata, page prefixes, index order, moved-page shape, and glossary coverage pass.
- [ ] Evidence is contained; no sensitive or exploit-actionable detail is published.

## References

- **📖** `.copilot/context/10.20-app-documentation/30.10-source-sets-and-propagation.md` — role names, anchor format, stamp contents
- **📖** `.copilot/context/10.20-app-documentation/10.80-evidence-dossier-schema.md` — dossier location, record shape, internal split
- **📖** `.copilot/context/10.20-app-documentation/10.60-documentation-structure.md` — chapters and `metadata.yml` mapping
- **📖** `.copilot/context/10.20-app-documentation/20.30-page-shape-catalogue.md` — page-shape rules
- **📖** `.copilot/context/10.20-app-documentation/30.40-verification-gates.md` and `20.20-page-set-verification.md` — traceability and page-set gates
<!--
instruction_metadata:
  document_id: "876ce14d-645f-4a22-acd8-6b29885eb1c6"
-->
