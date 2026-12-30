---
description: Base instructions for all Markdown files—essential structure, formatting, and validation rules. See article-writing.instructions.md for comprehensive writing guidance.
applyTo: '*.md,[0-9]*/**/*.md,_*/**/*.md,docs/**/*.md,src/docs/**/*.md'
version: "1.20.1"
last_updated: "2026-10-20"
domain: "article-writing"
context_dependencies:
  - ".copilot/context/"
  - ".copilot/context/01.00-writing/"
  - ".copilot/context/90.00-learning-hub/"
---

# Documentation Base Instructions

> **This is the base layer** for all Markdown files. It covers essential structure, formatting, metadata, and validation requirements.
>
> 📖 **For comprehensive writing guidance** (voice, tone, Diátaxis patterns, accessibility): See `article-writing.instructions.md`
>
> **Scope:** All Markdown files in content areas (excludes folders starting with `.` like `.github/`, `.copilot/`)

---

## Essential Structure Requirements

Every article MUST include:

| Element | Requirement |
|---------|-------------|
| **Title** | H1 heading, sentence-style capitalization |
| **Table of Contents** | Required for articles > 500 words |
| **Introduction** | What readers will learn, prerequisites |
| **Body** | Clear section headings (H2, H3), logical flow |
| **Conclusion** | Key takeaways, next steps |
| **References** | All sources cited and classified |

---

## Reference Classification

All references MUST include emoji markers indicating source reliability:

| Marker | Type | Examples |
|--------|------|----------|
| 📘 | Official | `*.microsoft.com`, `docs.github.com`, `learn.microsoft.com` |
| 📗 | Verified Community | `github.blog`, `devblogs.microsoft.com`, academic sources |
| 📒 | Community | `medium.com`, `dev.to`, personal blogs, tutorials |
| 📕 | Unverified | Broken links, unknown sources (fix before publishing) |

**Format:**
```markdown
**[Title](url)** 📘 [Official]  
Description (2-4 sentences): what it covers, why valuable, when to use it.
```

📖 **Complete classification rules:** `.copilot/context/01.00-writing/10.40-reference-classification.md`

---

## Dual Metadata System (CRITICAL)

Articles use **two metadata blocks**. Top-field order follows `.copilot/context/00.00-core/10.30-document-metadata-layout.md`.

### Top YAML
**Authors edit renderer metadata; validation prompts MUST NOT.**

```yaml
---
title: "Article title"
description: "Brief summary (120-160 chars)"
draft: false
categories: [topic]
author: "Name"
date: "YYYY-MM-DD"
publish: true
---
```

### Bottom HTML Comment
**Automation maintains validation tracking metadata.**

```html
<!--
validations:
  grammar: {status: "not_run", last_run: null}
  readability: {status: "not_run", last_run: null}
  
article_metadata:
  filename: "article-name.md"
-->
```

**Validation Rules:**

📖 **Complete caching pattern:** `.copilot/context/09.00-artifact-engineering/20.60-validation-caching-pattern.md`

1. Check bottom metadata `last_run` timestamp before validation
2. Skip if `< 7 days` AND content unchanged
3. Update only your validation section in bottom metadata
4. **Never touch top YAML from validation prompts**

📖 **Two-block metadata details:** `.copilot/context/00.00-core/10.40-dual-yaml-metadata.md`

---

## Work-item north-star metadata (CRITICAL)

Persistent **issue analyses** and **implementation plans** MUST carry the north-star contract from `.copilot/context/04.00-planning/10.80-work-item-north-star-contract.md`.

- Every independently actionable document MUST declare top-frontmatter `goal`, `scope.covers`, `scope.excludes`, `boundaries`, and `success_criteria`; `rationales` is optional and limited to non-obvious constraints.
- MUST apply the compact-intent discipline in `10.20-metadata-contracts.md`: one owner per clause, editing thresholds, and cross-field contradiction checks.
- MUST apply `10.70-work-item-execution-tracking.md` for `work_item_id`, folder/title alignment, the request record (NEVER discard, rewrite, or paraphrase recorded request text), attachment storage under `asset/`, `overview.md`/`.analysis.md`/`.plan.md` page names, origin conversation, and plan execution history; unavailable host identity MUST be explicit, not invented.
- MUST record the derivation inputs in `10.80-work-item-north-star-contract.md` § Derivation record in top frontmatter: `request:`, `decisions` entries for every agreed decision that passes its decision test, `derivation_context` for inputs other than linked repository files, and `verified_commit` with `last_verified_at`; NEVER store a regeneration prompt.
- Missing fields, placeholders, or decision-bearing guesses MUST block use until resolved from evidence or by the user.
- The entry analysis page MUST carry the full contract. A supporting page MAY use `north_star:` pointing to that page only when it makes no independent decision and contains no executable action.
- An analysis MUST separate `analysis_status`, `remediation_status`, and `last_verified_at`; plan lifecycle remains in `status`.
- Analyses and plans MUST carry `documentation_status: pending | updated | no-impact | blocked`. Before terminal completion, run `.github/skills/work-item-documentation-closure/SKILL.md`; only `updated` or evidenced `no-impact` is terminal. 📖 `.copilot/context/04.00-planning/10.60-work-item-documentation-closure.md`
- The metadata is authoritative; body prose MUST NOT restate it. Motivation, evidence, risks, assumptions, open decisions, and steps belong in the body.
- Before using an existing analysis or plan, MUST compare its contract with the current implementation and proposed change, identify ambiguity or divergence, and assess change risk.
- An agreed divergence MUST update the affected metadata and body atomically, add a `decisions` entry whose `impact` names the changed fields, and re-run the applicable readiness gate.
- A completed plan is historical and MUST NOT be rewritten to match later implementation evolution; create a linked successor instead. A request to bring any analysis or plan up to date with the current repository MUST run `.github/prompts/04.00-planning/00.30-update-work-item.prompt.md`, which revalidates the north star before re-evaluating the body.

---

## File Encoding (CRITICAL)

All Markdown files and PE artifacts **MUST** be saved as **UTF-8** (with or without BOM).

- **NEVER** use CP1252 (Windows-1252) encoding or CP1252-based conversions — they silently destroy emoji characters (✅, 🚫, ⚠️, 📘, 📗, 📒, 📕, etc.)
- **NEVER** use `[System.Text.Encoding]::GetEncoding(1252)` or equivalent CP1252 conversions when processing Markdown files — multi-byte UTF-8 sequences (especially 4-byte emoji) are irreversibly replaced with `?`
- When reading/writing files programmatically, always specify UTF-8 encoding explicitly
- When fixing encoding issues, use string-level replacement maps rather than encoding round-trips through CP1252

---

## Readable Identifiers (CRITICAL)

**RULE:** Any identifier a document **invents** for cross-reference MUST carry its meaning in the identifier itself. A bare ordinal or opaque prefix code that forces the reader to look up a legend is forbidden.

Applies to every identifier authored in Markdown — rules, principles, decisions, gaps, workstreams, parked items, dimensions, options, risks, findings, evidence items, exit criteria, **work items, phases and steps in plans and todo lists** (`P2.1`, `WS-3`), and the **units of work, escalations, amendments, corrections, notes and dependencies an agent creates while running** — lanes, batches, blockers — including in its run state.

| ❌ Opaque | ✅ Readable |
|---|---|
| `R1`, `R2` | `R1-write-once-one-grain`, `R2-emit-finest-grain` |
| `D1`, `G9` | `D1-parity-authority`, `G9-tier-misdelegation` |
| `WS-A`, `PL-1` | `WS-A-parameter-surface`, `PL-1-vision-matrix` |
| `C4`, `A0.3`, `Phase B` | `C4-validation-rules-band`, `A0.3-apply-deletions`, `Phase B — remove-foreign-content` |
| `P2.1`, `P9.3` | `P2.1-write-prune-procedure`, `P9.3-rename-ledger-objects` |
| `[A1]`, `[L2]`, `[B5]` | `[A1-widen-age-admission]`, `[L2-size-work-budget]`, `[B5-dry-run-gate]` |
| `R-L4` | `external-knowledge` |
| `L1`–`L8`, `L9b`, `B2` (run lanes, blocker) | "the eight investigation lanes", `remaining-chapters-lane`, `fan-out-smoke-test` |

**Form:** kebab-case, either `<slug>` or `<ordinal>-<slug>`. Keep the ordinal where ordering or existing cross-references depend on it; drop it where it carries no information — units that run side by side have no order, so they take no ordinal: `sdk-runtime-lane`, not `L3a`.

**The ordinal is never a short form.** Once an id is `<ordinal>-<slug>`, its ordinal alone is a bare code: every reference uses the full id. NEVER refer to a set of invented ids by a range (`L1–L8`, `A1–A12`) or to a member by a letter variant (`L9b`) — name the set by what it is ("the twelve run amendments") or list the full ids.

<mark>Brackets do not exempt an identifier.</mark> `[A1]` is an invented cross-reference id wearing punctuation, not a status marker, and it fails this rule exactly as `A1` does. The bracketed form is called out because it *looks* like notation rather than a name, which is precisely why it slips past review — the reader still has to scroll back to a legend to learn what `[A1]` is.

**Also required:** expand the meaning on first use in each document and link its definition. A readable identifier reduces lookups — it does not replace the definition.

**Why a single-letter prefix fails twice.** It is unreadable, and it *collides*: independent documents in one work item each start at `A`, so the same code names different things a few files apart, and a cross-document reference silently resolves to the wrong item. A slug makes the collision impossible to write.

<mark>Invented ids are scoped to the document or work item that invented them.</mark> Two plans may each have a `[B3]`, and every signals page numbers its own from `SIG-1`, so the same ordinal means different things in different files. Two consequences: the slug is what makes a reference unambiguous across files, and **a rename MUST be scoped to the owning document** — a repository-wide replace of `SIG-3` or `[B3]` silently relabels unrelated items elsewhere.

### Exempt — identifiers that mirror an external source

An identifier the document did **not** invent MUST be reproduced verbatim and MUST NOT be "made readable":

- **Data values** — enum members and column values (`T0`–`T5` in `normalization_tier`, status codes)
- **Code identifiers** — class, procedure and table names (`S1ImportGithub`, `silver.s4_conform`)
- **Provider / source field names** — `totals_by_cli`, `BilledCost`
- **Externally-defined ids** — standard clause numbers, vision-canonical `P-1`…`P-4`, CVE ids

The test: **did this document invent the code, or is it quoting one?** Invented → readable. Quoted → verbatim. Renaming a quoted identifier breaks the link to its source.

#### Exempt from renaming is NOT exempt from explaining

A quoted identifier is the **most** opaque kind the reader meets, because the document cannot make it readable and the reader has no legend for it anywhere on the page. Three obligations therefore attach to every quoted identifier:

- MUST be reproduced at its **full source form**, never shortened to the ordinal — `A02-credit-identity`, never `A02`; `CI-3-measure-conservation`, never `CI-3`. Truncating a readable source id manufactures an opaque one, which this rule exists to prevent.
- MUST carry a **plain-language gloss on first use in each document**, saying what it asserts or means — not merely where it is defined. "See `010-acceptance-github.sql`" is a location, not a gloss.
- MUST NOT appear **unglossed in a heading**. Either gloss it in the heading, or state the plain-language finding there and name the code in the body.

A heading such as *"A02 passes vacuously"* is a defect twice over: it names a code the reader cannot resolve, and asserts a conclusion they cannot evaluate. *"The four-way credit identity passes because two of its four surfaces are gone"* states the same finding and needs no lookup.

### Per-family conventions

The rule above is the floor. These files fix the specific form for their document family:

| Document family | Authority |
|---|---|
| Plan files (`*.plan.md`) | `plan-marking.instructions.md` § Identifier Readability |
| Use-case documents | `use-case-documents.instructions.md` (`D#-readable-id`) |
| Vision documents | `vision-frontmatter.instructions.md` (pure kebab, no prefix codes) |

---

## Essential Formatting Standards

| Element | Rule |
|---------|------|
| **Headings** | Sentence-style capitalization (never Title Case); H2 headings MUST start with a relevant emoji (e.g., `## 🎯 Core concepts`) |
| **Code blocks** | Always specify language identifier |
| **Inline code** | Use `backticks` for code, filenames, commands |
| **Emphasis** | **Bold** for emphasis, *italic* for definitions, <mark>mark</mark> for key concepts |
| **Links** | Descriptive text (never "click here") |
| **Images** | Always include alt text |

### Plan status markers (`*plan.md`)

All plan marking rules (status notation, section/item classification, consistency enforcement) are defined in a dedicated instruction file auto-loaded for plan files:

📖 **Full rules:** `.github/instructions/plan-marking.instructions.md` (applyTo: `**/*.plan.md`)

**Quick reference:** Use suffix-only notation — `(✅ done)`, `(🟡 todo)`, `(📌 next steps)`. Never use checkbox syntax `[x]`. Mark both section headings and list items. Classify sections as Action/Analysis/Proposal before marking.

### Procedural step markers (executed-work narratives)

Status-suffix marking is NOT limited to `*plan*` files. It also applies to any Markdown document that narrates **discrete units of executed or pending work performed by the author/agent** — typically the Resolution, Remediation, Implementation, Fix, **Verification**, **Acceptance**, or **Follow-up** sections of issue reports, post-mortems, change narratives, and analysis documents.

**Trigger patterns (MUST be marked):**

- Numbered or named **step headings** under Resolution-type sections: `### Step 1 — …`, `### Step 2 — …`, `### Phase N — …`, `### Fix N — …`
- **Any list (numbered OR bulleted)** in the same sections whose items describe an action taken or pending
- **Verification checklists, acceptance checklists, completion checklists, sign-off lists** — regardless of list style
- Section names that match (case-insensitive) any of: `Verification`, `Acceptance criteria`, `Resolution`, `Remediation`, `Implementation`, `Fix`, `Follow-up`, `Next actions`, `Recommendations`, `Sign-off`

**Format:** Same suffix notation as `plan-marking.instructions.md` — `(✅ done)`, `(🟡 todo)`, `(📌 next steps)`. Append to the heading text or list item text.

**These three are the complete marker set.** ❌, ⛔, 🚫 and strikethrough MUST NEVER mark status. An item needing no further work is `(✅ done)` — including when verification shows its premise was false or its condition was already satisfied; note how it closed. "Nothing remains outstanding" is the test, not "we changed something". 📖 `plan-marking.instructions.md` § Closing an Item That Needs No Work.

**Checkbox syntax is FORBIDDEN in any executed-work section** — `- [x]` and `- [ ]` items MUST be rewritten as plain bullets with a status suffix. This applies even when the section is titled "checklist". The Markdown checkbox feature is a reader-interaction widget; it does not encode authoritative status and conflicts with the suffix-only contract.

**Examples (correct):**

```markdown
### Step 1 — Confirm the rule exists in the instruction file (✅ done)
### Step 2 — Apply the cap to v15 (✅ done)
### Step 3 — Add lint enforcement (🟡 todo)

### Verification checklist

- Schema authority file updated to v1.3.0. (✅ done)
- Body principle headings carry priority lines. (🟡 todo)
- Downstream sweep for renamed IDs. (🟡 todo)
```

**Anti-patterns (MUST be rewritten):**

```markdown
<!-- WRONG — checkbox syntax forbidden in executed-work sections -->
- [x] Schema authority file updated.
- [ ] Body priority lines added.

<!-- WRONG — bare bullet with no status suffix -->
- Schema authority file updated.
- Body priority lines added.
```

**Quick conversion recipe (on first edit of any matching section):**

1. Replace every `- [x] …` with `- … (✅ done)`.
2. Replace every `- [ ] …` with `- … (🟡 todo)`.
3. If the bullet describes a deferred follow-up (post-exit), use `(📌 next steps)` instead.

**Exception — instructional content authored FOR THE READER:** Tutorial steps, how-to procedures, and getting-started guides describe work the *reader* will do, not work the author has done. These MUST NOT carry status suffixes (checkbox syntax is acceptable there as a reader-interaction widget).

**Disambiguator:** Is the item describing work YOU (author/agent) did/will do, or work the READER will do? Only the former is markable with status suffixes; only the latter may use `[ ]` checkboxes.

---

## Content Validation Checklist

Before considering an article complete:

- [ ] Run `00.40-investigate-article.prompt.md` for single articles (covers grammar, readability, structure, facts, gaps, references in 7 phases)
- [ ] Run `00.50-investigate-article-series.prompt.md` for article series (consistency, terminology, cross-references)
- [ ] Verify all links are working
- [ ] Check that code examples are tested

🔧 **Validation prompts:** `.github/prompts/01.00-writing/`
📖 **Quality thresholds:** `.copilot/context/01.00-writing/10.60-validation-criteria.md`

---

## Related Instruction Files

| File | Purpose | When to Use |
|------|---------|-------------|
| `article-writing.instructions.md` | Comprehensive writing guidance | Creating/editing articles |
| `pe-prompts.instructions.md` | Prompt file creation | Creating `.prompt.md` files |
| `pe-agents.instructions.md` | Agent file creation | Creating `.agent.md` files |
| `pe-context-files.instructions.md` | Context file creation | Creating context documentation |
| `pe-skills.instructions.md` | Skill file creation | Creating `SKILL.md` files |
<!--
instruction_metadata:
  document_id: "0fc4b278-04ca-49c3-b927-6ca3ed2394ba"
-->
