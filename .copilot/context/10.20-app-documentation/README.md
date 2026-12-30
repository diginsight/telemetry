---
title: "10.20-app-documentation"
description: "Generated index for the 10.20-app-documentation context category and its routes."
domain: "prompt-engineering"
authoritative_sources:
  - "../STRUCTURE-README.md"
  - "../00.00-core/10.10-capability-map.md"
---

# 10.20-app-documentation

## Purpose

Source-backed application documentation for discovery, evidence, authoring, rendering, and verification.

## Referenced by

- The [guidance structure contract](../STRUCTURE-README.md) defines generated category-index requirements.

## Reading order

### Core rules and completion

- [Change impact assessment](10.10-change-impact-assessment.md)
- [Component facets](10.20-component-facets.md)
- [Repository type profiles](10.25-repository-type-profiles.md)
- [Discovery model](10.30-discovery-model.md)
- [Discovery component registry](10.31-discovery-component-registry.md)
- [Discovery grouping and layout](10.32-discovery-grouping-and-layout.md)
- [Documentation authoring criteria](10.40-documentation-authoring-criteria.md)
- [Documentation bindings](10.50-documentation-bindings.md)
- [Documentation structure](10.60-documentation-structure.md)
- [Documentation lifecycle](10.65-documentation-lifecycle.md)
- [Evidence access policy](10.70-evidence-access-policy.md)
- [Evidence acquisition](10.75-evidence-acquisition.md)
- [Evidence dossier schema](10.80-evidence-dossier-schema.md)
- [Logical architecture record model](10.90-logical-architecture-record-model.md)

### Shared methods

- [Navigation labels](20.10-navigation-labels.md)
- [Page set verification](20.20-page-set-verification.md)
- [Documentation coverage measurements](20.25-documentation-coverage-measurements.md)
- [Page shape catalogue](20.30-page-shape-catalogue.md)
- [Physical architecture record model](20.40-physical-architecture-record-model.md)
- [Reader section evidence schema](20.50-reader-section-evidence-schema.md)
- [Renderer contract](20.60-renderer-contract.md)
- [Run model](20.70-run-model.md)
- [Source sets and propagation](30.10-source-sets-and-propagation.md)
- [Source evidence and traceability](30.11-source-evidence-and-traceability.md)
- [Stream contract](30.20-stream-contract.md)
- [Use case record model](30.30-use-case-record-model.md)
- [Verification gates](30.40-verification-gates.md)
- [Criterion check map](30.50-criterion-check-map.md)

## Routes and other roots

### Agents

#### Visible routes and stages

- [Manager](../../../.github/agents/10.20-app-documentation/10.90-manager.agent.md) — Executes plan-driven and whole-set repository documentation through discovery, investigation, authoring and verification

#### Internal workers

- [Internal author](../../../.github/agents/10.20-app-documentation/90.10-internal-author.agent.md) — Writes one repository documentation page or compatible page set from evidence dossiers and bound templates, without investigating
- [Internal code investigator](../../../.github/agents/10.20-app-documentation/90.20-internal-code-investigator.agent.md) — Investigates source code to establish structure, entry points, flows and API surfaces as cited evidence records in a component dossier
- [Internal configuration investigator](../../../.github/agents/10.20-app-documentation/90.30-internal-configuration-investigator.agent.md) — Investigates configuration to establish the options model, settings sources, precedence and secret references as cited evidence records
- [Internal data investigator](../../../.github/agents/10.20-app-documentation/90.40-internal-data-investigator.agent.md) — Investigates persistence to establish stores, schemas, access paths and data lifecycle as cited evidence records in a component dossier
- [Internal devops investigator](../../../.github/agents/10.20-app-documentation/90.50-internal-devops-investigator.agent.md) — Investigates build and delivery to establish pipelines, triggers, stages, gates and environment progression as cited evidence records
- [Internal environment investigator](../../../.github/agents/10.20-app-documentation/90.60-internal-environment-investigator.agent.md) — Investigates environments to establish declared and provisioned infrastructure, topology and per-environment differences as cited evidence records
- [Internal security investigator](../../../.github/agents/10.20-app-documentation/90.70-internal-security-investigator.agent.md) — Investigates component security posture and maps declared reader sections to cited evidence without changing assessment decisions or exposing exploit-actionable detail
- [Internal verifier](../../../.github/agents/10.20-app-documentation/90.80-internal-verifier.agent.md) — Verifies repository documentation gate-first; reports grounded findings without repair

### Prompts

#### Route entry points

- [Create or update documentation component registry](../../../.github/prompts/10.20-app-documentation/00.10-create-or-update-documentation-component-registry.prompt.md) — Build or refresh the discovery artifact for a repository — stack profile, capability matrix, component registry, artifact families and layout mode
- [Investigate component evidence](../../../.github/prompts/10.20-app-documentation/00.20-investigate-component-evidence.prompt.md) — Run one elementary investigation — one component and one evidence area — and produce or refresh its dossier
- [Create or update documentation page](../../../.github/prompts/10.20-app-documentation/00.30-create-or-update-documentation-page.prompt.md) — Write one repository documentation page from an existing evidence dossier and the page template bound to its shape
- [Run documentation verification](../../../.github/prompts/10.20-app-documentation/00.40-run-documentation-verification.prompt.md) — Verify generated documentation pages against their evidence using the per-page gates and, at chapter or set scope, the cross-page lenses
- [Update documentation from changes](../../../.github/prompts/10.20-app-documentation/00.50-update-documentation-from-changes.prompt.md) — Map a small unplanned change set to the documentation pages it affects, then refresh only those pages and review the result for cross-page coherence
- [Create or update documentation set](../../../.github/prompts/10.20-app-documentation/00.60-create-or-update-documentation-set.prompt.md) — Generate all repository documentation chapters, including catalogue-backed Security.
- [Create or update class reference](../../../.github/prompts/10.20-app-documentation/00.70-create-or-update-class-reference.prompt.md) — Create or refresh the readable Reference page(s) for one class, API unit or library surface through the documentation manager.

#### Non-callable support

- [Documentation chapter run](../../../.github/prompts/10.20-app-documentation/90.10-documentation-chapter-run.md) — Shared scope resolution, readiness gate, briefing, verification and report for one-chapter documentation runs.

### Templates

#### Shared inputs and base shapes

- [Doc api unit](../../../.github/templates/10.20-app-documentation/10.10-doc-api-unit.template.md) — Page format for one API unit in the Reference chapter — a callable surface with its operations, contracts, authorisation and failure modes
- [Doc artifact family](../../../.github/templates/10.20-app-documentation/10.30-doc-artifact-family.template.md) — Page format for a Tooling or Peripheral artifact family — the single page documenting a set of AI artifacts that are invoked together, separating what they declare from what was observed
- [Doc chapter overview](../../../.github/templates/10.20-app-documentation/10.40-doc-chapter-overview.template.md) — Page format for a section overview — the landing page of a chapter or of a component group within one
- [Doc component minor](../../../.github/templates/10.20-app-documentation/10.50-doc-component-minor.template.md) — Page format for a Tooling or Peripheral component — the compact single page that is the entire documentation of a minor component
- [Doc documentation structure](../../../.github/templates/10.20-app-documentation/10.70-doc-documentation-structure.template.md) — Scaffold for a generated documentation tree — chapter folders, Validation parts, component pivots, and dimensional Security catalogue folders
- [Doc evidence dossier](../../../.github/templates/10.20-app-documentation/10.80-doc-evidence-dossier.template.md) — Output format for an evidence dossier — stable refresh manifest, coverage, evidence, gaps and sensitive-material split
- [Doc external artifact family](../../../.github/templates/10.20-app-documentation/10.90-doc-external-artifact-family.template.md) — Page format for an externally-produced artifact family — a set of artifacts the repository consumes but does not author, separating what the artifact declares from what this repository was observed to do with it

#### Construction and specialized outputs

- [Doc external dependency](../../../.github/templates/10.20-app-documentation/20.10-doc-external-dependency.template.md) — Page format for an external dependency — a system this repository depends on but does not own, recording the interface and the boundary while carrying no fact the other side owns
- [Doc mermaid patterns](../../../.github/templates/10.20-app-documentation/20.50-doc-mermaid-patterns.template.md) — Approved Mermaid diagram shapes for generated documentation pages — system context, container topology, sequence, state and deployment
- [Doc moved page](../../../.github/templates/10.20-app-documentation/20.60-doc-moved-page.template.md) — Chapter-wide moved page preserving an old address with one sentence and one direct link to current content
- [Doc mkdocs site](../../../.github/templates/10.20-app-documentation/30.10-doc-mkdocs-site.template.yml)


## References

- **📖** [Guidance structure contract](../STRUCTURE-README.md)
- **📖** [Capability map](../00.00-core/10.10-capability-map.md)

<!--
context_metadata:
  version: "1.7.0"
  last_updated: "2026-12-17"
  document_id: "4ee7bfdc-e794-4089-9751-1fdd0de048f7"
-->
