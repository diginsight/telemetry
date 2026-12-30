---
title: "09.30-artifact-engineering-reference"
description: "Generated index for the 09.30-artifact-engineering-reference context category and its routes."
domain: "prompt-engineering"
authoritative_sources:
  - "../STRUCTURE-README.md"
  - "../00.00-core/10.10-capability-map.md"
---

# 09.30-artifact-engineering-reference

## Purpose

External references and integration guidance for prompt-engineering artifacts.

## Referenced by

- The [guidance structure contract](../STRUCTURE-README.md) defines generated category-index requirements.

## Reading order

### Shared methods

- [Tool composition guide](20.10-tool-composition-guide.md)
- [Model specific optimization](20.20-model-specific-optimization.md)

### Specialized workflows

- [Mcp server design patterns](40.10-mcp-server-design-patterns.md)
- [Copilot spaces patterns](40.20-copilot-spaces-patterns.md)

### References

- [Agent hooks reference](80.10-agent-hooks-reference.md)
- [Copilot sdk integration](80.20-copilot-sdk-integration.md)

## Routes and other roots

### Templates

#### Shared inputs and base shapes

- [Guidance agent examples](../../../.github/templates/09.30-artifact-engineering-reference/10.10-guidance-agent-examples.template.md) — Example patterns and structures for agent file creation
- [Guidance context file](../../../.github/templates/09.30-artifact-engineering-reference/10.20-guidance-context-file.template.md) — Guidance for context file structure and content organization
- [Guidance domain examples](../../../.github/templates/09.30-artifact-engineering-reference/10.30-guidance-domain-examples.template.md) — Domain-specific examples for prompt engineering artifacts
- [Guidance domain profile](../../../.github/templates/09.30-artifact-engineering-reference/10.40-guidance-domain-profile.template.md) — Authoring scaffold for a domain's `domain_profile:` section — the per-domain identity-and-contract (grounding + contract facets) declared once in a `.copilot/context/{domain}/_metadata.yml` and referenced by id from any artifact that declares the domain.
- [Guidance input collection](../../../.github/templates/09.30-artifact-engineering-reference/10.50-guidance-input-collection.template.md) — Input collection guidance for interactive prompt workflows
- [Guidance instruction file](../../../.github/templates/09.30-artifact-engineering-reference/10.60-guidance-instruction-file.template.md) — Guidance for instruction file structure and applyTo patterns
- [Instructions](../../../.github/templates/09.30-artifact-engineering-reference/10.70-instructions.template.md) — Template for creating instruction files (.instructions.md)
- [Promptengineering context structure](../../../.github/templates/09.30-artifact-engineering-reference/10.80-promptengineering-context-structure.template.md) — Structural template for PE context file scaffolding
- [Promptengineering instruction structure](../../../.github/templates/09.30-artifact-engineering-reference/10.90-promptengineering-instruction-structure.template.md) — Structural template for PE instruction file scaffolding

#### Construction and specialized outputs

- [Reference dimension applicability](../../../.github/templates/09.30-artifact-engineering-reference/20.10-reference-dimension-applicability.template.md) — The 35-dimension × 8-artifact-type applicability matrix lifted from 40.30-pe-meta-dimension-catalog.md. Reference table — load only when applicability data is needed.
- [Reference dimension cost gradient](../../../.github/templates/09.30-artifact-engineering-reference/20.20-reference-dimension-cost-gradient.template.md) — Estimated cost per --dim invocation lifted from 40.30-pe-meta-dimension-catalog.md. Reference table — load only when cost estimation is needed.
- [Reference tool catalog](../../../.github/templates/09.30-artifact-engineering-reference/20.30-reference-tool-catalog.template.md) — Copy-safe portable tool declarations, role patterns, and explicitly non-copyable anti-patterns
- [Reference validation examples](../../../.github/templates/09.30-artifact-engineering-reference/20.40-reference-validation-examples.template.md) — Validation example patterns for PE artifact review
- [Reference workflow entry phases](../../../.github/templates/09.30-artifact-engineering-reference/20.50-reference-workflow-entry-phases.template.md) — Phase A (Orchestrator), B (Standalone), C (Validation), D (Direct Agent), and E (Meta-Agents and Meta-Prompts) tables lifted from 00.30-pe-workflow-entry-points.md. Reference tables — load only when the Quick Decision tree directs you to a specific phase.


## References

- **📖** [Guidance structure contract](../STRUCTURE-README.md)
- **📖** [Capability map](../00.00-core/10.10-capability-map.md)

<!--
context_metadata:
  version: "1.0.2"
  last_updated: "2026-11-19"
  document_id: "c3a95616-81ac-44d8-aaa2-5ba655272d78"
-->
