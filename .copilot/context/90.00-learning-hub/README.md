---
title: "90.00-learning-hub"
description: "Generated index for the 90.00-learning-hub context category and its routes."
domain: "prompt-engineering"
authoritative_sources:
  - "../STRUCTURE-README.md"
  - "../00.00-core/10.10-capability-map.md"
---

# 90.00-learning-hub

## Purpose

The extracted learning-hub module, including its repository configuration.

## Referenced by

- The [guidance structure contract](../STRUCTURE-README.md) defines generated category-index requirements.

## Reading order

### Core rules and completion

- [Folder organization and navigation](10.10-folder-organization-and-navigation.md)
- [Domain concepts](10.20-domain-concepts.md)
- [Repository configuration](10.40-repository-configuration.md)
- [Sidebar menu rules](10.50-sidebar-menu-rules.md)
- [Source soundness gate](10.60-source-soundness-gate.md)
- [Validation criteria](10.70-validation-criteria.md)
- [Visual formatting guidelines](10.80-visual-formatting-guidelines.md)

### Specialized workflows

- [Observation to integration workflow](40.10-observation-to-integration-workflow.md)

## Routes and other roots

### Agents

#### Visible routes and stages

- [Observation investigator](../../../.github/agents/90.00-learning-hub/10.10-observation-investigator.agent.md) — Single-entry observation investigator for LearnHub: triage, investigate, discuss, and integrate

### Prompts

#### Route entry points

- [Create or update conference session content](../../../.github/prompts/90.00-learning-hub/00.10-create-or-update-conference-session-content.prompt.md) — Ingest a public conference session catalog (e.g. Microsoft Build) into Learning Hub: discover sessions, rank by relevance, download transcripts, generate per-session summaries with branded poster images, and surface them in the live navigation
- [Investigate quarto navigation status](../../../.github/prompts/90.00-learning-hub/00.20-investigate-quarto-navigation-status.prompt.md) — DEPRECATED — the Learning Hub navigation is built at runtime by Learn.Web; there is no _quarto.yml to validate or fix
- [Update learning hub kebab paths](../../../.github/prompts/90.00-learning-hub/00.30-update-learning-hub-kebab-paths.prompt.md) — Enforce ASCII-safe kebab-case naming and repair path references with a validation loop
- [Update learning hub broken links](../../../.github/prompts/90.00-learning-hub/00.40-update-learning-hub-broken-links.prompt.md) — Identifies and fixes broken internal markdown links across the repository by reconciling references with actual file locations
- [Create or update learning hub from observation](../../../.github/prompts/90.00-learning-hub/00.50-create-or-update-learning-hub-from-observation.prompt.md) — Single-entry workflow: investigate a user question, present results, then integrate into LearnHub (autonomous for clear gaps, gated for meta/architecture amendments)


## References

- **📖** [Guidance structure contract](../STRUCTURE-README.md)
- **📖** [Capability map](../00.00-core/10.10-capability-map.md)

<!--
context_metadata:
  version: "1.0.7"
  last_updated: "2026-11-19"
  document_id: "9d249cee-378b-4adb-9613-9c084dfe0e37"
-->
