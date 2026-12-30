---
description: Rules for creating and maintaining template files used by prompts, agents, and skills
applyTo: '.github/**/*template*'
version: "2.3.0"
last_updated: "2026-11-19"
domain: "prompt-engineering"
goal: "Ensure template files define reusable, token-efficient output formats loaded on-demand via references"
rationales:
  - "Templates are loaded on-demand, so they must be self-contained and concise"
  - "Consistency across consumers (prompts, agents, skills) requires standardized structure"
context_dependencies:
  - ".copilot/context/"
  - ".copilot/context/"
---

# Template File Instructions

## Purpose

Template files define reusable output formats, input schemas, and document structures. Loaded on-demand via `📖` references — keeping them token-efficient and consistent across consumers.

Follow the category, root, naming, and ownership contract in [STRUCTURE-README.md](../../.copilot/context/STRUCTURE-README.md); order templates by consuming workflow, never by format.

## Severity Index

**CRITICAL** — block on failure:
- **[C3]** Token budget: templates ≤100 lines

**HIGH** — fix before use:
- **[H8]** Imperative language in agent-consumed templates
- **[H12]** Cross-reference integrity: all `📖` links resolve

**MEDIUM** — fix when convenient:
- **[M1]** Template externalization: split templates >100 lines
- **[M6]** Naming: `BB.PP-<subject>-<output>.template.<ext>` when categorized

**📖 Full priority matrix:** see `validation-rules` in `.copilot/context/` (.copilot/context/09.00-artifact-engineering/00.10-context-structure-index.md → Functional Categories)

## Template Categories

| Prefix | Purpose | Design for |
|--------|---------|------------|
| `output-*` | Report/output formats | **Agent** — parsable structure |
| `input-*` | Input collection schemas | **User** — readable descriptions |
| `guidance-*` | Process guidance | **Agent** — imperative steps |
| `*-structure` | Artifact scaffolds | **Agent** — exact structure |
| `pattern-*` | Content patterns | **User** — readable prose |
| `doc-*` | Repository-derived documentation page structures | **Agent** — exact page shape |

## Rules

### Discovery and overlap
- Before creating or updating a template, search `.github/templates/` and its declared or likely consumers; record the search scope and discovered consumers.
- Compare matching templates by purpose, audience, required fields, and consumers. Prefer extending or clearly differentiating an existing template; do not create an equivalent duplicate or replace a template without checking consumer compatibility.
- If discovery returns no matches, confirm the applicable category and search likely consumer locations. Report searched locations and mark the consumer inventory incomplete when any declared or likely location could not be inspected.

### Audience-aware design (MUST)
- **Agent-consumed**: parsable tables, `[placeholder]` markers, minimal prose
- **User-consumed**: natural language descriptions, examples, clear instructions
- **Both**: parsable structure with inline descriptions

### Content completeness (MUST)
- Input templates MUST include ALL fields the consumer needs
- Output templates MUST include ALL sections downstream consumers expect
- Never assume the consumer has context beyond the template

### Structural rules
- Use `[placeholder]` markers for fields to fill
- Keep templates under 100 lines — split if larger
- Use `.template.<ext>`, normally `.template.md`

### Location

- **Single consumer**: `.github/templates/{category}/{consumer}/`
- **Area-shared**: `.github/templates/{category}/`
- **Skill-bundled**: `.github/skills/{skill-name}/templates/`

Template categories MUST be contract categories, not a second folder taxonomy. Keep category folders
only where they contain templates; do not create placeholder folders.

## Bottom Metadata (REQUIRED)

Every template MUST include a bottom `template_metadata` HTML comment for version tracking and consumer traceability. This follows the **dual metadata pattern** (📖 `02-dual-yaml-metadata.md`):

- **Top YAML** — invariant discovery properties (`description:` and `domain:`). `domain:` is a single scalar identifying the semantic domain the template serves; see `10.20-metadata-contracts.md` § `domain:` field semantics.
- **Bottom HTML comment** — variable tracking properties (`version`, `last_updated`, `consumers`, `changes`)

```html
<!--
---
template_metadata:
  version: "1.0.0"
  last_updated: "YYYY-MM-DD"
  created: "YYYY-MM-DD"
  consumers:
    - "consumer-name"
  changes:
    - "v1.0.0: Initial creation"
---
-->
```

Update `last_updated` and `version` on every modification. Keep `consumers` in sync with actual `📖` references.

`version` MUST encode output shape, and each shape change MUST be recorded in the template's change history:

- **Patch** — no output-shape change: wording, metadata or guidance only
- **Minor** — additive shape change: a new optional section or field
- **Major** — a removed or renamed section or field, or a changed required order

Consumers compare a page's stamped version with the current template only, so they refresh just the stamp on a patch difference and rewrite on a minor or major one.

## Quality Checklist

- [ ] Under 100 lines (C3)
- [ ] Audience-appropriate design (agent vs user)
- [ ] Existing overlap and consumers assessed, or search scope and limitations reported
- [ ] All placeholder fields present for consumer
- [ ] Naming follows category convention (M6)
- [ ] `📖` references resolve (H12)
- [ ] Bottom `template_metadata` block present with `version`, `last_updated`, `consumers`; bump level matches the output-shape change
- [ ] Top YAML includes `description:` and `domain:` fields

## References

- **📖** [Guidance structure contract](../../.copilot/context/STRUCTURE-README.md)
- **📖** [Artifact operations contract](../../.copilot/context/09.00-artifact-engineering/00.20-artifact-operations-contract.md)
- **📖** [.copilot/context/](../../.copilot/context/) — PE context
