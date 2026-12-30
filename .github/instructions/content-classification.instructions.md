---
description: Classification rules for every authored Markdown file — when content must be split into a public document and an internal companion, how the companion is named and located, and the repository-visibility conditional that switches the split off
applyTo: '**/*.md'
version: "1.2.1"
last_updated: "2026-11-11"
domain: "content-classification"
context_dependencies:
  - ".copilot/context/05.00-security/"
---

# Content classification instructions

## Purpose

Ensure that no authored Markdown file discloses sensitive material, and that the detail withheld from a public document is preserved in full in its internal companion rather than lost.

## Scope and precedence

- These rules apply to **every** authored Markdown file, including files in intermediate folders such as `_validation/`, `_analysis/` and `_evidence/`, which are versioned in the public repository.
- `repository-docs.instructions.md` layers additional rules on generated pages and dossiers under the documentation root. Where both apply, both apply; neither relaxes the other.
- These rules govern the **sensitivity split** and do NOT apply when `metadata.yml` declares `repository.visibility: private`. They do not suppress a separate audience split required by a bound page shape.

## Rule 0 — read the repository declaration first

Canonical repository-root `metadata.yml` uses `schema: smartdocs-metadata/v1`; read classification fields only under its `repository` mapping (`repository.visibility`, `repository.internal_peer`, `repository.deliberately_public`). Path bindings, agnosticism tokens, and other authoring-only facts live separately in `authoring-config.yml`; they are not access policy.

- An artifact that creates or updates a document MUST read `metadata.yml` **before writing**.
- When `repository.visibility: private`, skip only the sensitivity split: use real names, with no sensitivity companion or peer sync. Keep any page-shape audience companion required by its contract.
- When the file is absent, or `repository.visibility` is missing or unrecognised, the repository MUST be treated as **`public`**. It MUST NEVER be assumed private.

## Rules — public documents

- A sensitive value MUST NEVER be written into a public document, at any point, including as a placeholder to be removed later.
- A public document MUST name resources by **role** (`the docs app service`). It MUST NEVER use opaque tokens (`RESOURCE_1`) — an unreadable document cannot be reviewed.
- A value listed under `repository.deliberately_public` in `metadata.yml` MUST NOT be aliased.
- A public document MUST NEVER quote content from an internal companion.
- A public document MAY state that a companion exists, what it adds, and its path. Until the rendering application enforces authorization, that pointer MUST be written as a **backticked path, not a Markdown link**.
- The companion pointer MUST be placed in the document's **References section** (or its terminal provenance section). It MUST NEVER occupy a heading, a table-of-contents entry, a section of its own, or any position before the document's substantive content.
- Where several pages have companions, the per-page companion table MUST live in the References section of the **entry-point page only**, never repeated on each page.
- The body MAY carry **at most one short note** about the split, and only where withholding changes how a passage reads — typically that resources are named by role. That note MUST NOT name the peer repository, repeat the companion path, or enumerate companions.
- A public document MUST satisfy **reader independence**: it MUST read as a complete account for a reader with no access to the peer. It MUST NEVER be structured so that such a reader is repeatedly referred to material they cannot obtain.
- When in doubt, the fact MUST be classified sensitive.

## Rules — internal companions

- An internal companion MUST be named for its public sibling with `.internal.md` replacing `.md`.
- It MUST be written at the **same repository-relative path** in the internal peer declared by `metadata.yml`.
- It MUST carry `classification: internal` and `publish: false` in its metadata. Neither is an access control; both are declarations.
- It MUST be **complete**, not a list of redactions: real identifiers, the as-built diagrams, the commands as executed, and the date any state was verified.
- A correction to an earlier internal statement MUST be recorded **as a correction**, never applied silently.
- Non-Markdown internal assets MUST be placed in an `_internal/` folder.

## Rules — ordering and failure

- The internal companion MUST be written **before** its public sibling. A partial failure must never leave internal facts stranded in the public tree.
- Before modifying a document that may already have a companion, the artifact MUST fetch the existing companion from the internal peer.
- A failed fetch MUST abort the task. It MUST NEVER be treated as "no companion exists" and MUST NEVER degrade into writing a new one from scratch.
- Where local and remote companions diverge and neither is an ancestor of the other, the artifact MUST stop and surface the divergence rather than overwrite.

## Rules — captures and intermediate folders

- A screenshot or captured asset MUST be checked for sensitive material **in the image**, including browser address bars, window titles and terminal prompts.
- An image that cannot be made safe MUST be re-captured or cropped. It MUST NEVER be published on the assumption that it will not be read.
- A capture that cannot be made safe MUST be placed in `_internal/`.

## Quality checklist

- [ ] `metadata.yml` read before writing; `repository.visibility` honoured
- [ ] No sensitive value present in any public file, at any revision of this change
- [ ] Resources named by role, readably
- [ ] Internal companion written first, at the path-parallel location, and complete
- [ ] Companion pointer present as a backticked path, **in the References section** — not in a heading, the table of contents, or before the substantive content
- [ ] Public document passes **reader independence**: read straight through by someone with no peer access, it is a complete account
- [ ] Existing companion fetched before modification, or the task aborted
- [ ] Captured images checked for in-image disclosure

## References

- **📖** `.copilot/context/05.00-security/10.10-classification-and-split-model.md` — the model, the taxonomy and the reasoning
- **📖** `.github/prompt-snippets/content-classification-and-split.md` — the procedure to run
- **📖** `.github/instructions/repository-docs.instructions.md` — additional rules for generated pages and dossiers
