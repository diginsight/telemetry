---
title: "10.21-app-documentation-chapters"
description: "Generated index for the 10.21-app-documentation-chapters context category and its routes."
domain: "prompt-engineering"
authoritative_sources:
  - "../STRUCTURE-README.md"
  - "../00.00-core/10.10-capability-map.md"
---

# 10.21-app-documentation-chapters

## Purpose

Chapter workflows, contracts, and page shapes for application documentation. Security (chapter 09) contracts live in 10.22-app-documentation-security.

## Referenced by

- The [guidance structure contract](../STRUCTURE-README.md) defines generated category-index requirements.

## Reading order

### Specialized workflows

- [Home chapter contract](40.01-home-chapter-contract.md)
- [Getting started chapter contract](40.02-getting-started-chapter-contract.md)
- [Architecture chapter contract](40.03-architecture-chapter-contract.md)
- [Use cases chapter contract](40.04-use-cases-chapter-contract.md)
- [Infrastructure chapter contract](40.05-infrastructure-chapter-contract.md)
- [Reference chapter contract](40.06-reference-chapter-contract.md)
- [Other components chapter contract](40.07-other-components-chapter-contract.md)
- [Validation chapter contract](40.08-validation-chapter-contract.md)
- [Devops chapter contract](40.10-devops-chapter-contract.md)
- [Appendix chapter contract](40.11-appendix-chapter-contract.md)

## Routes and other roots

### Prompts

#### Specialized operations

- [Create or update home chapter](../../../.github/prompts/10.21-app-documentation-chapters/40.01-create-or-update-home-chapter.prompt.md) — Review and update the Home chapter against its approved contract, or report why it isn't ready.
- [Create or update getting started chapter](../../../.github/prompts/10.21-app-documentation-chapters/40.02-create-or-update-getting-started-chapter.prompt.md) — Review and update the Getting started chapter against its approved contract, or report why it isn't ready.
- [Create or update architecture chapter](../../../.github/prompts/10.21-app-documentation-chapters/40.03-create-or-update-architecture-chapter.prompt.md) — Review and update the Architecture chapter against its approved contract, or report why it isn't ready.
- [Create or update use cases chapter](../../../.github/prompts/10.21-app-documentation-chapters/40.04-create-or-update-use-cases-chapter.prompt.md) — Review and update the Use cases chapter against its approved contract, or report why it isn't ready.
- [Create or update infrastructure chapter](../../../.github/prompts/10.21-app-documentation-chapters/40.05-create-or-update-infrastructure-chapter.prompt.md) — Review and update the Infrastructure chapter against its approved contract, or report why it isn't ready.
- [Create or update reference chapter](../../../.github/prompts/10.21-app-documentation-chapters/40.06-create-or-update-reference-chapter.prompt.md) — Review and update the Reference chapter against its approved contract, or report why it isn't ready.
- [Create or update other components chapter](../../../.github/prompts/10.21-app-documentation-chapters/40.07-create-or-update-other-components-chapter.prompt.md) — Review and update the Other components chapter against its approved contract, or report why it isn't ready.
- [Create or update validation chapter](../../../.github/prompts/10.21-app-documentation-chapters/40.08-create-or-update-validation-chapter.prompt.md) — Review and update the Validation chapter against its approved contract, or report why it isn't ready.
- [Create or update security chapter](../../../.github/prompts/10.21-app-documentation-chapters/40.09-create-or-update-security-chapter.prompt.md) — Review and update the Security chapter against its approved contract, or report why it isn't ready.
- [Create or update devops chapter](../../../.github/prompts/10.21-app-documentation-chapters/40.10-create-or-update-devops-chapter.prompt.md) — Review and update the DevOps chapter against its approved contract, or report why it isn't ready.
- [Create or update appendix chapter](../../../.github/prompts/10.21-app-documentation-chapters/40.11-create-or-update-appendix-chapter.prompt.md) — Review and update the Appendix chapter against its approved contract, or report why it isn't ready.

### Templates

#### Shared inputs and base shapes

- [Doc architecture page](../../../.github/templates/10.21-app-documentation-chapters/10.20-doc-architecture-page.template.md) — Page format for product overviews, project structures, layers, categories and Security guides with source-backed architecture sections
- [Doc system architecture](../../../.github/templates/10.21-app-documentation-chapters/10.21-doc-system-architecture.template.md) — Page format for system context, component interactions, and cross-cutting authentication structure
- [Doc data architecture](../../../.github/templates/10.21-app-documentation-chapters/10.22-doc-data-architecture.template.md) — Page format for evidenced data entities, ownership, access paths, and lifecycle
- [Doc published contracts](../../../.github/templates/10.21-app-documentation-chapters/10.23-doc-published-contracts.template.md) — Page format for contracts this repository publishes to consumers outside its boundary
- [Doc home](../../../.github/templates/10.21-app-documentation-chapters/10.41-doc-home.template.md) — Page format for a documentation-root Home that orients every reader and maps the documentation.
- [Doc devops pipeline](../../../.github/templates/10.21-app-documentation-chapters/10.60-doc-devops-pipeline.template.md) — Page format for one build, gate or release pipeline in the DevOps chapter — triggers, stages, gates, artifacts and environment progression
- [Doc devops overview](../../../.github/templates/10.21-app-documentation-chapters/10.61-doc-devops-overview.template.md) — Page format for the DevOps overview — delivery map, release routes, page links, and the Getting started build reference
- [Doc devops release](../../../.github/templates/10.21-app-documentation-chapters/10.62-doc-devops-release.template.md) — Page format for release and versioning — branching, versions, approvals, and rollback
- [Doc devops delivery](../../../.github/templates/10.21-app-documentation-chapters/10.63-doc-devops-delivery.template.md) — Page format for one delivery kind — deployment, installed-product release, package publishing, or documentation publication

#### Construction and specialized outputs

- [Doc getting started build and run](../../../.github/templates/10.21-app-documentation-chapters/20.20-doc-getting-started-build-and-run.template.md) — Page format for one Getting started audience path with purpose, prerequisites, steps, result check and optional developer reference
- [Doc getting started task](../../../.github/templates/10.21-app-documentation-chapters/20.21-doc-getting-started-task.template.md) — Page format for a supporting onboarding task explicitly named by an approved page map
- [Doc glossary](../../../.github/templates/10.21-app-documentation-chapters/20.30-doc-glossary.template.md) — Page format for an evidence-backed glossary with one owner definition per term
- [Doc appendix migration map](../../../.github/templates/10.21-app-documentation-chapters/20.31-doc-appendix-migration-map.template.md) — Page format for an evidence-backed map from predecessor features to current components
- [Doc appendix decision record](../../../.github/templates/10.21-app-documentation-chapters/20.32-doc-appendix-decision-record.template.md) — Page format for one decision reproduced from a published architecture decision record or design document
- [Doc appendix superseded](../../../.github/templates/10.21-app-documentation-chapters/20.33-doc-appendix-superseded.template.md) — Page format for a dated register of retired, superseded, or moved published material
- [Doc appendix dependencies](../../../.github/templates/10.21-app-documentation-chapters/20.34-doc-appendix-dependencies.template.md) — Page format for an evidence-backed inventory of product package and service dependencies
- [Doc infrastructure environment](../../../.github/templates/10.21-app-documentation-chapters/20.40-doc-infrastructure-environment.template.md) — Page format for one environment in the Infrastructure chapter — provisioned resources, topology, configuration surface and provenance
- [Doc infrastructure access](../../../.github/templates/10.21-app-documentation-chapters/20.41-doc-infrastructure-access.template.md) — Page format for access mechanisms and forbidden targets in the Infrastructure chapter
- [Doc reference entry](../../../.github/templates/10.21-app-documentation-chapters/20.70-doc-reference-entry.template.md) — Page format for a reference entry — the precise surface of a type, settings group, persisted entity or key that a caller must match exactly
- [Doc reference overview](../../../.github/templates/10.21-app-documentation-chapters/20.71-doc-reference-overview.template.md) — Page format for the Reference overview, indexed by surface kind and component coverage
- [Doc configuration sources](../../../.github/templates/10.21-app-documentation-chapters/20.72-doc-configuration-sources.template.md) — Page format for configuration sources, precedence, and resolution behavior
- [Doc use case](../../../.github/templates/10.21-app-documentation-chapters/30.60-doc-use-case.template.md) — Page format for a repository use case — an actor, a goal, the observable flow and what proves it works
- [Doc use case overview](../../../.github/templates/10.21-app-documentation-chapters/30.61-doc-use-case-overview.template.md) — Page shape for the Use cases chapter landing, with goals by group and actor plus the actor catalogue
- [Doc validation catalogue](../../../.github/templates/10.21-app-documentation-chapters/30.70-doc-validation-catalogue.template.md) — Page format for the validation case catalogue, using the validation stream's established case fields
- [Doc validation unit](../../../.github/templates/10.21-app-documentation-chapters/30.80-doc-validation-unit.template.md) — Page format for one validation unit — a test suite or verification surface, what it proves, what it does not, and how to run it
- [Doc validation summary](../../../.github/templates/10.21-app-documentation-chapters/30.81-doc-validation-summary.template.md) — Category-level validation outcomes, coverage gaps and links to dated details and current results
- [Doc validation parity](../../../.github/templates/10.21-app-documentation-chapters/30.82-doc-validation-parity.template.md) — Validation comparison with a predecessor, including known differences and comparison context
- [Doc validation run](../../../.github/templates/10.21-app-documentation-chapters/30.83-doc-validation-run.template.md) — Dated validation run summary and results, with per-case sequence links or explicit evidence gaps


## References

- **📖** [Guidance structure contract](../STRUCTURE-README.md)
- **📖** [Capability map](../00.00-core/10.10-capability-map.md)

<!--
context_metadata:
  version: "1.1.0"
  last_updated: "2026-12-11"
  document_id: "c377e527-1eb9-437f-8ef6-c15d222b8e34"
-->
