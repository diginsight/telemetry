---
title: "Change history — metadata-files.instructions.md"
description: "Per-version change history for metadata-files.instructions.md."
document_id: "47c211f2-6dde-4915-8a9e-51e6f1336729"
document_path: ".github/instructions/metadata-files.instructions.md"
last_updated: "2026-10-26"
---

# Change history — metadata-files.instructions

## v1.3.0 — 2026-10-26

Use the repository-root metadata mirror and require reviewed manifests, serialized journal recovery, explicit fork ancestry, and diagnostic-only Stop behavior; retain stable identity and all earlier history.

## v1.2.1 — 2026-10-26

Declare PowerShell comment metadata and marked-script discovery without widening checks to unrelated legacy encodings.

## v1.2.0 — 2026-10-21

Defined derived companion identity, placement, frontmatter, and audit-history rules.

## v1.1.0 — 2026-10-18

Extended from articles to prompt-engineering artifacts: a tracked document carries no history; prompt-engineering changelogs live under `.copilot/changelogs/` at the artifact's mirrored path, never beside the artifact; the `changelog:` pointer holds the repository-root path; the hidden attribute does not stop a host from loading a file. History is read by people auditing change, never by an agent executing the artifact, so inline history cost tokens on every load; sibling changelogs under `.github/agents/` were loaded as custom agents.
