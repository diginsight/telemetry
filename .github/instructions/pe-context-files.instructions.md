---
description: Instructions for creating and maintaining context files
applyTo: '.copilot/context/**/*.md'
version: "2.2.0"
last_updated: "2026-11-19"
domain: "prompt-engineering"
goal: "Govern creation and maintenance of context files that serve as the single source of truth for principles and conventions"
rationales:
  - "Context files are auto-indexed by semantic search, so structure must be consistent"
  - "Prevents knowledge duplication between context files and other PE artifacts"
context_dependencies:
  - ".copilot/context/"
---

# Context File Creation & Maintenance Instructions

## Purpose

Context files are the single source of truth for principles, patterns, and conventions; semantic search indexes them automatically.

## Severity Index

**CRITICAL** — block on failure:
- **[C3]** Token budget: context files ≤2,500 tokens
- **[C5]** No circular dependencies: deps flow upward only
- **[C6]** YAML frontmatter: title, description, domain; `version`/`last_updated` live in the bottom `context_metadata` block, NOT top frontmatter

**HIGH** — fix before use:
- **[H3]** Single source of truth: no duplicated content across context files
- **[H7]** Narrow scope: one concept domain per file
- **[H8]** Imperative language: MUST/NEVER/SHOULD
- **[H9]** Required sections: Purpose, Referenced by, core content, References
- **[H12]** Cross-reference integrity: all `📖` links resolve
- **[H13]** Full-filename references: `📖` refs MUST use the full filename (e.g., `📖 \`10.50-agent-shared-patterns.md\``), NEVER fragile bare numeric prefixes (e.g., `📖 \`02.04\``).

**MEDIUM** — fix when convenient:
- **[M6]** Naming: `BB.PP-<kebab-topic>.md`
- **[M8]** Metadata companion current: every meaningful change bumps `version` and adds an entry to the file's metadata companion; the file itself carries no history (📖 `metadata-files.instructions.md`)

**📖 Full priority matrix:** see `validation-rules` in `.copilot/context/` (.copilot/context/09.00-artifact-engineering/00.10-context-structure-index.md → Functional Categories)

## Required YAML Frontmatter

```yaml
---
title: "Context File Title"
description: "One-sentence summary"
domain: "prompt-engineering"
---
```

| Field | Required | Purpose |
|-------|----------|---------|
| `title` | ✅ MUST | Human-readable title (matches H1) |
| `description` | ✅ MUST | One-sentence summary for discovery |
| `domain` | ✅ MUST | Single scalar identifying the semantic domain |

> `version`/`last_updated` are **NOT** top-frontmatter fields — they live in the bottom `context_metadata` block (see Bottom Metadata below).

## Bottom Metadata (REQUIRED)

Every context file MUST carry change-prone tracking metadata in a bottom `context_metadata` HTML comment — NOT in top frontmatter. This follows the dual metadata pattern (📖 `10.20-metadata-contracts.md` § Field placement):

```html
<!--
context_metadata:
  version: "1.0.0"
  last_updated: "YYYY-MM-DD"
  created: "YYYY-MM-DD"        # OPTIONAL
  document_id: "<uuid-v4>"     # REQUIRED when a metadata companion exists
-->
```

| Field | Required | Purpose |
|-------|----------|---------|
| `version` | ✅ MUST | PATCH: typos, MINOR: new sections, MAJOR: structural |
| `last_updated` | ✅ MUST | ISO date. Meta-prompts flag >90 days stale; cascade validation compares this against dependents. |

Top frontmatter MUST NOT carry `version` or `last_updated` — a single bottom-block source prevents top/bottom drift.

## Rules

### Core Principles
- Each concept MUST be documented in exactly one file — use cross-references, never duplicate
- Prompts and agents MUST reference via `📖` links, not embed content
- Follow [STRUCTURE-README.md](../../.copilot/context/STRUCTURE-README.md) for categories, roots, names, role bands, capacity, ownership, and indexes; keep category lists generated. [Context-engineering principles](../../.copilot/context/09.00-artifact-engineering/10.10-context-engineering-principles.md) own order within a file

### Required Document Structure
- H1 title → **Purpose** statement → **Referenced by** list → core content → **References**
- NEVER add a `## Version History` section or history table; history lives in the metadata companion under `.metadata/` (📖 `metadata-files.instructions.md`)
- Each file MUST include `domain:` in YAML; add `authoritative_sources:` for traceability

### Content Rules
- Use MUST/NEVER (hard), SHOULD/PREFER (best practice), MAY/CAN (optional)
- Code examples must be complete, from THIS repository, and annotated
- Cross-references: `**📖 Related:** [file.md]&#40;file.md&#41;` for context-to-context; folder refs from agents/prompts

### Maintenance
- **Create** when same content appears in 3+ prompts/agents
- **Update** when best practices evolve, external docs change, or anti-patterns emerge
- **When too large**: Split by topic, extract examples to templates
- Preserve capability-map routes; verify host support for audience/model/loading fields.
- Prefer owner-authorized and repository-maintained sources over incidental search results; record authoritative sources in `authoritative_sources:` and leave conflicts or unsupported claims explicit.
- For additions, renames, moves, splits, and retirements, follow the [context maintenance guide](../../.copilot/context/09.00-artifact-engineering/30.10-context-maintenance-guide.md). Update category and dependency mappings when they change; update the structure index when its navigation owner or entry point changes or an indexed path must follow a rename or move, not for content-only edits.

## Quality Checklist

- [ ] Purpose statement clear and specific
- [ ] `Referenced by` lists actual dependents (H9)
- [ ] No duplicated content from other context files (H3)
- [ ] Token budget ≤2,500 (C3)
- [ ] No `version`/`last_updated` in top frontmatter; both present in bottom `context_metadata` block
- [ ] No inline history; the change has an entry in the metadata companion (M8)
- [ ] Cross-references resolve (H12)
- [ ] References section includes external sources

## References

- [VS Code Copilot Docs](https://code.visualstudio.com/docs/copilot/copilot-customization)
- **📖** [Context maintenance guide](../../.copilot/context/09.00-artifact-engineering/30.10-context-maintenance-guide.md)
- **📖** [File type decision guide](../../.copilot/context/09.00-artifact-engineering/10.30-file-type-decision-guide.md)
- **📖** Token budgets: see `token-optimization` in `.copilot/context/` (.copilot/context/09.00-artifact-engineering/00.10-context-structure-index.md → Functional Categories)

<!--
instruction_metadata:
  document_id: "ce0ad333-31c8-4770-bb29-9b6f368a7a4d"
-->
