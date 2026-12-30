---
title: "10.10-app-validation"
description: "Generated index for the 10.10-app-validation context category and its routes."
domain: "prompt-engineering"
authoritative_sources:
  - "../STRUCTURE-README.md"
  - "../00.00-core/10.10-capability-map.md"
---

# 10.10-app-validation

## Purpose

Shared application validation for evidence, safety, comparison, and technology-specific testing.

## Referenced by

- The [guidance structure contract](../STRUCTURE-README.md) defines generated category-index requirements.

## Reading order

### Entry points

- [Validation overview](00.10-validation-overview.md)

### Core rules and completion

- [Binding layer contract](10.10-binding-layer-contract.md)
- [Comparison rules](10.20-comparison-rules.md)
- [Conservation rules](10.30-conservation-rules.md)
- [Dotnet testing strategies](10.40-dotnet-testing-strategies.md)
- [Glossary](10.50-glossary.md)
- [Prerequisites and tooling](10.60-prerequisites-and-tooling.md)
- [Ruleset model](10.70-ruleset-model.md)
- [Safety and escalation](10.80-safety-and-escalation.md)
- [Test case management](10.90-test-case-management.md)

### Shared methods

- [Transport binding](20.10-transport-binding.md)
- [Validation patterns](20.30-validation-patterns.md)
- [Validation process](20.40-validation-process.md)

## Routes and other roots

### Agents

#### Visible routes and stages

- [Pipeline run executor](../../../.github/agents/10.10-app-validation/10.30-pipeline-run-executor.agent.md) — Executes a pipeline validation run — resolves the profile, probes the source independently, and records every check with evidenced test sequences

#### Internal workers

- [Internal catalog curator](../../../.github/agents/10.10-app-validation/90.10-internal-catalog-curator.agent.md) — Derives validation test cases from documentation, code, configuration, environments and landed data, and maintains them in the test case catalog
- [Internal evidence verifier](../../../.github/agents/10.10-app-validation/90.20-internal-evidence-verifier.agent.md) — Audits a completed validation run so that every claim it makes is backed by a recorded observation, and no claim exceeds its evidence

### Prompts

#### Route entry points

- [Update validation catalog](../../../.github/prompts/10.10-app-validation/00.10-update-validation-catalog.prompt.md) — Refreshes the validation test case catalog for a named surface, provider group, or the whole repository, by re-running the discovery chain
- [Run validation full](../../../.github/prompts/10.10-app-validation/00.20-run-validation-full.prompt.md) — Executes a full ingestion validation run for a nominated Bronze run identity and profile, from source files through to the served layer
- [Run validation surface](../../../.github/prompts/10.10-app-validation/00.30-run-validation-surface.prompt.md) — Executes validation for a single provider group or a single surface, for fast feedback after a targeted change
- [Investigate validation run evidence](../../../.github/prompts/10.10-app-validation/00.40-investigate-validation-run-evidence.prompt.md) — Audits a completed validation run so that no claim it makes exceeds the evidence it recorded

### Templates

#### Shared inputs and base shapes

- [Output pipeline validation sequence](../../../.github/templates/10.10-app-validation/10.10-output-pipeline-validation-sequence.template.md) — explicit reference
- [Output validation catalog](../../../.github/templates/10.10-app-validation/10.20-output-validation-catalog.template.md) — explicit reference
- [Output validation run report](../../../.github/templates/10.10-app-validation/10.30-output-validation-run-report.template.md) — explicit reference
- [Output validation sequence](../../../.github/templates/10.10-app-validation/10.40-output-validation-sequence.template.md) — explicit reference


## References

- **📖** [Guidance structure contract](../STRUCTURE-README.md)
- **📖** [Capability map](../00.00-core/10.10-capability-map.md)

<!--
context_metadata:
  version: "6.2.4"
  last_updated: "2026-11-19"
  document_id: "f4bdccaa-d714-49b2-95ab-35248c2617ed"
-->
