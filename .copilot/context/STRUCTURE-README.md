---
title: "Guidance structure"
description: "Contract for categories, placement, naming, ordering, ownership, and change control across guidance roots."
domain: "prompt-engineering"
---

# Guidance structure

## Purpose

Govern placement, naming, in-folder order, ownership, categories, and changes across guidance roots.
Keep repository facts and execution records in declared repository roles, not portable guidance.

## Referenced by

- [Context](../../.github/instructions/pe-context-files.instructions.md), [template](../../.github/instructions/pe-templates.instructions.md), [prompt](../../.github/instructions/pe-prompts.instructions.md), and [agent](../../.github/instructions/pe-agents.instructions.md) authoring instructions
- Guidance-root category indexes and structure checks

## Artifact-organization north star

Guidance MUST be understandable, well-structured, consistent, efficient, and extensible. Names state
the operation and subject; categorized folders show logical order; every route reaches the same
subject contract without dispatch-only handoffs; and new needs fit registered capabilities without
renumbering existing identities.

This contract owns placement, names, and in-folder order. The
[artifact operations contract](09.00-artifact-engineering/00.20-artifact-operations-contract.md) owns
operation semantics, completion, and escalation; the
[file type decision guide](09.00-artifact-engineering/10.30-file-type-decision-guide.md) owns artifact
responsibilities; [context-engineering principles](09.00-artifact-engineering/10.10-context-engineering-principles.md)
own order within a file.

## Categories and roots

Category numbers express subject and browsing order, never loading priority, authority, or
visibility. A category identity means the same in every root. Use fixed-width `NN.FF-kebab-name`:
`NN` is the subject and `FF` a related facet, compared as zero-padded integer pairs, never decimals.
Layers: `00` core; `01`–`08` shared methods; `09` guidance engineering; `10`–`89` task families;
`90`–`98` imported modules; `99` repository-only material.

Start a subject at `.00` and facets at `.10`, `.20`, and so on. A cohesive sub-facet MAY take a free
unit position, such as `.21`, and MUST keep the family name. A different subject gets another `NN`;
facet suffixes name distinct live capabilities, not retired implementation tiers. Popularity never
moves an identity. If all 100 fractions are taken, organize subordinate topics inside a category
whose root permits it, or obtain an explicit taxonomy decision. Never widen the format, misfile a
facet under another subject, renumber categories, or reuse a number while its former live meaning
remains. An owner-approved scheme migration needs an exact cross-root mapping, reference and
companion updates, and preservation checks.

The generated [capability map](00.00-core/10.10-capability-map.md) is the category and route
inventory; never copy it here. Create a category folder only where it has content: no reserved,
empty, or placeholder folders or files.

| Root | Layout and names | Identity and discovery |
|---|---|---|
| `.copilot/context/` | Category and declared bundle folders; `BB.PP-<topic>.md`; generated `README.md` | Portable contracts, methods, references; no callable name |
| `.github/agents/` | One category level; `BB.PP-<role>.agent.md` | Explicit `name: "<category> <role>"`; session-only orchestrators set `disable-model-invocation: true` |
| `.github/prompts/` | One category level; `BB.PP-<operation>-<subject>.prompt.md`; support `90.PP-<topic>.md` | Stem without prefix is the slash command |
| `.github/skills/` | Flat `<name>/SKILL.md` folders with resources | Name matches folder; description-based discovery |
| `.github/instructions/` | Flat `<subject>[-<facet>].instructions.md` | `applyTo` activation |
| `.github/templates/` | Category folders; `BB.PP-<subject>-<output>.template.<ext>`; loose and skill-owned templates unnumbered until categorized | Output shapes, never policy |
| `.github/prompt-snippets/` | Flat `<topic>.md` | `#file:` references; at least two consumers |
| `.github/hooks/` | Flat `<subject>-<purpose>.json` and `scripts/` | Lifecycle enforcement |
| `.metadata/` | Mirror of source paths; `<source-file>.metadata.md` | Audit history only; never discovery or publication |

`.copilot/` contains only `context/` and `config/`.

## Names and indexes

### Positions and role bands

In a file prefix `BB.PP`, `BB` is a role band and `PP` a reading position within the folder, never a
version, category, dependency, or callable identity. Allocate positions
`10`, `20`, and so on; place a later file in a free gap or append it. `00` MAY hold an existing
band-level entry. When positions run out, apply a reviewed reorder or a meaningful split, never a
placeholder parent. Digits never encode inheritance; state relationships in names and links.

| Root | Bands |
|---|---|
| Context | `00` entry; `10` core rules and completion requirements; `20`–`30` shared methods; `40`–`70` specialized workflows; `80` reference; `90` operational support |
| Agents | `10` visible route and stage roles in forward workflow order; `20`–`80` visible specialists; `90` internal workers |
| Prompts | `00` route entry points; `10` common operations; `20`–`80` specialized operations; `90` non-callable support only |
| Templates | Consuming-workflow order: shared input and base shapes, then construction and specialized outputs, then report and reference shapes; format never decides ownership |
| Flat roots | Keep discovery layout and unnumbered names; improve descriptions, `applyTo`, and body order instead |

Within a band, order by true prerequisites, then workflow order, then breadth at placement, then
name. Links alone are not prerequisites: indexes, examples, reciprocal navigation, and return
handoffs never create ordering cycles. Checks report suspected inversions for reviewed mappings to
resolve; never reorder for frequency drift alone.

Context bands set navigation priority: `00`–`10` essential, `20`–`70` supporting, `80`–`90`
optional. Priority orders reading; it never permits skipping a required reference. Callable route
priority stays in the capability register; internal visibility never makes a worker optional.
Support documents MUST NOT declare slash-command identities or tools; active consumers MUST link
them, and the capability map excludes them.

### Sequences, migration, and capacity

A declared external sequence keeps an outside numbering, such as chapter numbers, as positions:
chapter `11` stays `11` in its band. The structure register stores its root, band, source authority,
exact members, and justified gaps; checks compare members with that authority, never with the
filename itself.

The register stores each category's purpose once and, per root, `order_scheme`, review date,
sequences, and order exceptions. `legacy` means not yet migrated, never exempt from existing checks;
`role-bands` means its exact mapping passed validation. Band rules gate only migrated roots; links,
registration, uniqueness, and capacity apply to every root.

A category root holds at most 30 files, counted recursively, including bundle resources and
excluding generated indexes. Above that, split a cohesive facet into a free fraction of the same
subject; never hide files in bundles to avoid a split. Register each bundle or narrower module layout
explicitly; it keeps local resource names and ownership and never changes the root namespace.

Generate each context category `README.md` with purpose and reading order first, then routes and
other roots with concise labels and one-line loading triggers. Generate inventories and catalog
entries from artifact metadata, the capability register, and curated `catalog:` fields; shorten
repetition before adding index files. Never hand-edit generated output.

### Callable and display identities

Agents MUST declare `name: "<category> <role>"` from their immediate category and stem without its
prefix; never rely on host defaults. Names are unique across folders; filenames are link addresses,
not invocation aliases. Handoffs and allow-lists use the entire name, quoted in shell arguments.
Role stems don't repeat the category or its abbreviation (`builder`, not `ae-con-builder`) but keep
job-distinguishing subjects such as `agent-builder` or `code-investigator`.

Hidden workers keep `internal-` at the start of the stem, after the category in the declared name,
use band `90`, and set `user-invocable: false`. Make an agent user-invocable when its description and
inputs let a user request a bounded task directly, including read-only `plan` agents; use `internal-`
only when invocation depends on orchestration state or a handoff contract. The handoff graph, not
position, is the dependency authority. Moving an agent to another category changes its identity and
requires owner ratification, consumer updates, and a catalog note. Installed or user agents outside
these roots are not renamed.

Classify by purpose, not output format. `app` means application: services, desktop and web clients,
command-line tools, plugins, and data-processing applications. `10.00-app-development` owns
implementation, `10.10-app-validation` shared validation, and `10.20-app-documentation`
source-backed documentation. `11.00-app-migration` owns modernization and preservation decisions;
`11.10-app-migration-validation` adds parity obligations, never a duplicate engine. The
[validation ownership contract](10.10-app-validation/00.10-validation-overview.md) separates surface
kind from expectation source; comparison needs no migration. Documentation and artifact-engineering
validation stay with their subjects; shared investigators serve streams through references.

Flat-root names are self-contained; a skill name cannot use the spaced agent format. Prompts name
actions, skills capabilities, context topics, and templates output shapes. Add no universal short
prefix; `doc-` templates keep their convention. Relocation keeps slash-command and skill identities
unless a mapping explicitly renames them. A requested naming correction replaces callable identities
in a separate step from relocation, updating declared names, filenames, handoffs, allow-lists, slash
commands, active-plan executors, and catalogs together; preserve document ids and historical
observations; refresh host discovery before use.

Host- or specification-fixed names (`AGENTS.md`, `README.md`, `STRUCTURE-README.md`,
`copilot-instructions.md`, `SKILL.md`, and skill folders) and flat-root files, including loose
templates until categorized, take no prefix. Categorized files carry one from creation; later
reorders use the journaled move tool.

## Ownership and change control

Each normative rule has one owner; consumers link to it instead of restating it. Foundations never
depend on task domains or imported modules, and exceptions must not grow. Every live artifact MUST
appear in the declared structure register, and each capability route MUST have one
capability-register owner.

Admit a new artifact or rule in this order:

1. Reuse an existing owner and artifact before adding another.
2. Select subject, facet, root, and that root's band.
3. Use a declared sequence; otherwise take a free gap or append after prerequisites.
4. State relationships in names and links, never in digits.
5. Count the root recursively; above capacity, split a cohesive facet.
6. Register category, owner capability, audience, purpose, loading trigger, ordering state, size budget, and replaced material; regenerate indexes.
7. Check names, references, capacity, and compatibility. A rename also needs a reviewed, hashed manifest and writer reconciliation.

Temporary analysis and run products stay in their declared work-item or evidence role; they never
become portable guidance or published content.

Consolidate, split, or remove content in place first, using clause maps to prove disposition.
Relocate only after content is stable and its digest is recorded; move its metadata companion with
it. Change identity fields in a separate step. Keep always-loaded guidance, category indexes, and
individual artifacts within their budgets unless the reason is recorded.

## References

- [Artifact-engineering category index](09.00-artifact-engineering/README.md)
- [Generated capability map](00.00-core/10.10-capability-map.md)

<!--
context_metadata:
  version: "3.6.0"
  last_updated: "2026-11-19"
  document_id: "00221e7a-91ee-4c42-a816-79e0a9ee0db6"
-->
