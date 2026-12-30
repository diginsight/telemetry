---
description: Rules for per-document metadata companions that hold audit history outside routinely loaded artifacts
applyTo: '.metadata/**/*.metadata.md'
version: "1.3.0"
last_updated: "2026-10-26"
domain: "article-writing"
context_dependencies:
  - ".copilot/context/"
---

# Metadata companion rules

## Purpose

A metadata companion is the **single source of truth for one document's accumulated audit history**. It stays outside routine instruction, context, prompt, and article loads. This file governs companion identity, location, and entry shape.

## Rules

### Identity and location

- A document with a companion MUST carry one lowercase UUID v4 `document_id` in its tracking metadata. The companion MUST carry the same identifier and the current `document_path`.
- A PowerShell script carries its identifier in trailing `# script_metadata:` comments, never an HTML block. Metadata discovery MUST include marked scripts without treating unrelated legacy-encoded scripts as metadata documents.
- Derive the companion path as `.metadata/` plus the document's repository path with the leading dot of its first folder removed. Replace a final `.md` with `.metadata.md`; append `.metadata.md` to other extensions.
- NEVER store a companion path in the document. Resolve it from `document_id` and the path derivation rule; update `document_path` when the document moves.
- Keep operational fields such as `version`, `last_updated`, state, and execution ledgers in the document. Keep accumulated release and audit history in the companion.

### Companion structure

- Companion frontmatter MUST contain, in order, `title`, `description`, `document_id`, `document_path`, and `last_updated`.
- The body MUST begin with `# Change history — <document stem>`. It MAY contain `## Unreleased`, followed by full-SemVer entries in newest-first order using `## vX.Y.Z — YYYY-MM-DD`.
- Add each material history entry to the companion in the same change as the document update. Bump the document's `version` and `last_updated` where its artifact schema defines them.
- Preserve existing history text byte-for-byte when migrating or updating a companion. Add entries without rewriting earlier entries.

### Companion handling

- Companion files MUST remain under `.metadata/`; NEVER place them beside the source document or in discovery and publication roots.
- Companions are audit records, not reader-facing articles or executable guidance. NEVER wire them into navigation or apply article-structure requirements to them.
- A missing or mismatched companion MUST be reported and repaired from the matching identifier and history. NEVER infer identity from a reused path, overwrite a different identifier, or delete an orphaned history.
- Before bulk relocation, MUST review an exact manifest of identities, source and destination paths, and source/history digests; verify preservation after moving.
- Apply operations MUST revalidate inputs, serialize metadata writers, and retain a durable recovery journal across interruption. A changed input MUST stop its affected mutation without overwriting external edits.
- The Stop hook diagnoses drift; explicit `doc_metadata.py reconcile --apply` repairs unambiguous pairs and recovers exact journal states. MUST retain conflicted journals and verify a stale lock's owner before removing it; NEVER delete recovery state to force success.
- An intentional copy MUST receive a new identity through explicit `new --fork-from <original-identity>` ancestry; MUST preserve the original identity's history.

## Related Instruction Files

| File | Relationship |
|------|--------------|
| `documentation.instructions.md` | Defines article metadata placement and document history |
| `article-writing.instructions.md` | Excludes companions from article voice and structure rules |
| `vision-frontmatter.instructions.md` | Adds vision-specific companion entry requirements |
| `pe-context-files.instructions.md` and the other `pe-*.instructions.md` | Apply the companion contract to prompt-engineering artifacts |

<!--
instruction_metadata:
  document_id: "47c211f2-6dde-4915-8a9e-51e6f1336729"
-->
