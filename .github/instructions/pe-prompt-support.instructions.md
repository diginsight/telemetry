---
description: Rules for non-callable support documents stored in prompt category folders
applyTo: '.github/prompts/**/90.*.md'
version: "1.0.1"
last_updated: "2026-11-19"
domain: "prompt-engineering"
goal: "Keep prompt-folder support documents non-callable, traceable, and distinct from prompt entries"
context_dependencies:
  - ".copilot/context/"
---

# Prompt support document instructions

## Purpose

Govern non-callable support documents in the `90` group of a prompt category folder.

## Rules

- MUST use a `90.PP-<topic>.md` filename and remain outside the capability map.
- MUST NOT declare prompt fields such as `name`, `agent`, `tools`, `handoffs`, or `argument-hint`.
- MUST provide a title, description, domain, and applicable authoritative sources.
- MUST keep version and last-updated tracking in a bottom `support_metadata` block; use the same `document_id` in its metadata companion.
- MUST link every active consumer to the support document and keep the consumer list accurate.
- MUST preserve existing history byte-for-byte when moving a support document; record each material update in its companion.
- MUST follow the placement and identity rules in the [guidance structure contract](../../.copilot/context/STRUCTURE-README.md).

## References

- **📖** [Guidance structure contract](../../.copilot/context/STRUCTURE-README.md)
- **📖** [Metadata companion rules](metadata-files.instructions.md)

<!--
instruction_metadata:
  document_id: "7627e7a5-aa54-4218-9e7d-ef5ddd386731"
-->
