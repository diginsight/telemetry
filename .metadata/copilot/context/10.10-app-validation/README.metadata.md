---
title: "Change history — README.md"
description: "Per-version change history for README.md."
document_id: "f4bdccaa-d714-49b2-95ab-35248c2617ed"
document_path: ".copilot/context/10.10-app-validation/README.md"
last_updated: "2026-11-05"
---

# Change history — README

## v6.2.3 — 2026-11-05

Regenerated the category index from current registered artifact names and links.

## v6.2.2 — 2026-11-04

Align application taxonomy, role names, and live consumers; preserve prior identity and history.

## v6.2.1 — 2026-11-04

Regenerate fractional subject/facet navigation from the current live inventory.

## v6.2.0 — 2026-11-01

Replaced the legacy validation overview with a generated category index; canonical surface and mode definitions remain in their topic owners.

## v6.1.0 — 2026-09-28

Legacy tracking and change records preserved from the previous validation index:

```yaml
version: 6.1
created: 2026-01-27
updated: 2026-09-28
purpose: Reusable structure for validation strategies across interactive and pipeline surfaces
status: active
changes:
  - v6.1: A repository that overrides the default validation root now declares it as the Validation root and Binding root roles under Where knowledge lives. The previous pointer named a `Repository bindings` heading that no repository has, so it resolved nowhere.
  - v6.0: Added the surface-kind abstraction (interactive / pipeline) and declared mode orthogonal to it. Added 07.00-conservation-rules for pipeline surfaces. Replaced the named companion folders with the generic three-layer table. Added the no-repository-names rule enforced by pe-check-repo-agnostic.ps1.
  - v5.0: Consolidated 03 (discovery) + 06 (lifecycle) + 07 (catalog updates) into 02.00-test-case-management. Merged progress update rules from 07 into 03.00-validation-process. Renumbered 08 (safety) to 06. Reduced from 10 to 8 files.
  - v4.0: Complete restructuring — sequential numbering by workflow stage.
  - v3.0: Refactored to be project-independent.
```
