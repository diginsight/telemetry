---
title: "09.00-artifact-engineering"
description: "Generated index for the 09.00-artifact-engineering context category and its routes."
domain: "prompt-engineering"
authoritative_sources:
  - "../STRUCTURE-README.md"
  - "../00.00-core/10.10-capability-map.md"
---

# 09.00-artifact-engineering

## Purpose

Building and reviewing artifact types, with quick families and dedicated related categories.

## Referenced by

- The [guidance structure contract](../STRUCTURE-README.md) defines generated category-index requirements.

## Reading order

### Entry points

- [Context structure index](00.10-context-structure-index.md)
- [Artifact operations contract](00.20-artifact-operations-contract.md)
- [Pe workflow entry points](00.30-pe-workflow-entry-points.md)

### Core rules and completion

- [Context engineering principles](10.10-context-engineering-principles.md)
- [Critical rules priority matrix](10.20-critical-rules-priority-matrix.md)
- [File type decision guide](10.30-file-type-decision-guide.md)
- [Artifact lifecycle management](10.40-artifact-lifecycle-management.md)
- [Agent shared patterns](10.50-agent-shared-patterns.md)
- [Production readiness patterns](10.60-production-readiness-patterns.md)

### Shared methods

- [Handoffs pattern](20.10-handoffs-pattern.md)
- [Orchestrator design patterns](20.20-orchestrator-design-patterns.md)
- [Context window and token optimization](20.30-context-window-and-token-optimization.md)
- [Progressive disclosure pattern](20.40-progressive-disclosure-pattern.md)
- [Template authoring patterns](20.50-template-authoring-patterns.md)
- [Validation caching pattern](20.60-validation-caching-pattern.md)
- [Context maintenance guide](30.10-context-maintenance-guide.md)
- [Artifact dependency map](30.20-artifact-dependency-map.md)

### Specialized workflows

- [Pe meta invocation gates](40.10-pe-meta-invocation-gates.md)
- [Pe meta type checklists](40.20-pe-meta-type-checklists.md)
- [Pe meta dimension catalog](40.30-pe-meta-dimension-catalog.md)
- [Pe strategic review criteria](40.40-pe-strategic-review-criteria.md)
- [Eval regression contract](50.10-eval-regression-contract.md)
- [Self update config and state](50.20-self-update-config-and-state.md)

### References

- [Glossary](80.10-glossary.md)
- [Meta review log](80.20-meta-review-log.md)
- [Practical effectiveness log](80.30-practical-effectiveness-log.md)

## Routes and other roots

### Templates

#### Shared inputs and base shapes

- [Agent](../../../.github/templates/09.00-artifact-engineering/10.10-agent.template.md) — Portable scaffold for creating custom agent files
- [Artifact type dispatch](../../../.github/templates/09.00-artifact-engineering/10.20-artifact-type-dispatch.template.md) — Lookup table for PE agents — maps each artifact type to its instruction file, templates, validation rules, quality bar, construction invariants, and applicable dimensions
- [Output adherence matrix](../../../.github/templates/09.00-artifact-engineering/10.30-output-adherence-matrix.template.md) — explicit reference
- [Output agent design phases](../../../.github/templates/09.00-artifact-engineering/10.40-output-agent-design-phases.template.md) — Phase structure for agent design orchestration workflows
- [Output agent validation phases](../../../.github/templates/09.00-artifact-engineering/10.50-output-agent-validation-phases.template.md) — Phase structure for agent create-update validation workflows
- [Output agent validation report](../../../.github/templates/09.00-artifact-engineering/10.60-output-agent-validation-report.template.md) — Structured validation report format for agent file review
- [Output architecture decision](../../../.github/templates/09.00-artifact-engineering/10.70-output-architecture-decision.template.md) — Architecture decision record format for PE design workflows
- [Output builder handoff](../../../.github/templates/09.00-artifact-engineering/10.80-output-builder-handoff.template.md) — Structured builder output format for consistent validator handoff
- [Output dimension report](../../../.github/templates/09.00-artifact-engineering/10.90-output-dimension-report.template.md) — explicit reference

#### Construction and specialized outputs

- [Output guidance validation phases](../../../.github/templates/09.00-artifact-engineering/20.10-output-guidance-validation-phases.template.md) — Phase structure for prompt guidance validation workflows
- [Output meta researcher report](../../../.github/templates/09.00-artifact-engineering/20.20-output-meta-researcher-report.template.md) — Structured report format for meta-researcher analysis output
- [Output meta validator reports](../../../.github/templates/09.00-artifact-engineering/20.30-output-meta-validator-reports.template.md) — Report formats for meta-validator — design validation, implementation validation, ecosystem audit, dimension-based review, and adherence matrix
- [Output pe management report](../../../.github/templates/09.00-artifact-engineering/20.40-output-pe-management-report.template.md) — PE management report format for meta-update orchestration
- [Output prompt review report](../../../.github/templates/09.00-artifact-engineering/20.50-output-prompt-review-report.template.md) — Structured review report format for prompt and agent review
- [Output prompt validation phases](../../../.github/templates/09.00-artifact-engineering/20.60-output-prompt-validation-phases.template.md) — Phase structure for prompt create-update validation workflows
- [Output prompt validator report](../../../.github/templates/09.00-artifact-engineering/20.70-output-prompt-validator-report.template.md) — Structured validation report format for prompt file review
- [Output researcher report](../../../.github/templates/09.00-artifact-engineering/20.80-output-researcher-report.template.md) — Structured research report format for researcher agent output
- [Output validator fixes](../../../.github/templates/09.00-artifact-engineering/20.90-output-validator-fixes.template.md) — Fix report format for validator-to-builder feedback loop
- [Pe meta research digest](../../../.github/templates/09.00-artifact-engineering/30.10-pe-meta-research-digest.template.md) — Output template for 09.90-artifact-engineering-meta internal-researcher when derived breadth=incremental — change digest since per-source last_review_timestamp.
- [Pe meta research snapshot](../../../.github/templates/09.00-artifact-engineering/30.20-pe-meta-research-snapshot.template.md) — Output template for 09.90-artifact-engineering-meta internal-researcher when derived breadth=full — current-state snapshot of monitored sources catalog and PE structural inventory.
- [Pe meta research window digest](../../../.github/templates/09.00-artifact-engineering/30.30-pe-meta-research-window-digest.template.md) — Output template for 09.90-artifact-engineering-meta internal-researcher when derived breadth=bounded-delta — change digest within explicit --start/--end window.
- [Prompt analysis only](../../../.github/templates/09.00-artifact-engineering/30.40-prompt-analysis-only.template.md) — One-sentence description of analysis task
- [Prompt implementation](../../../.github/templates/09.00-artifact-engineering/30.50-prompt-implementation.template.md) — One-sentence description of implementation task
- [Prompt multi agent orchestration](../../../.github/templates/09.00-artifact-engineering/30.60-prompt-multi-agent-orchestration.template.md) — One-sentence description of orchestration task
- [Prompt pe meta per type](../../../.github/templates/09.00-artifact-engineering/30.70-prompt-pe-meta-per-type.template.md) — Skeleton for pe-meta-{type}-{review|create-update} prompts — routes every per-type entry path through the assess/evidence-coverage technique module so a direct per-type call reaches the same evidence depth as the /pe-meta-review orchestrator
- [Prompt simple validation](../../../.github/templates/09.00-artifact-engineering/30.80-prompt-simple-validation.template.md) — One-sentence description of validation task
- [Prompt](../../../.github/templates/09.00-artifact-engineering/30.90-prompt.template.md) — One-sentence description of what this prompt does
- [Skill](../../../.github/templates/09.00-artifact-engineering/40.10-skill.template.md) — Template for creating SKILL.md files with progressive disclosure
- [Workflow design diagrams](../../../.github/templates/09.00-artifact-engineering/40.20-workflow-design-diagrams.template.md) — Mermaid diagram patterns for design orchestration workflows
- [Workflow review diagrams](../../../.github/templates/09.00-artifact-engineering/40.30-workflow-review-diagrams.template.md) — Mermaid diagram patterns for review validation workflows


## References

- **📖** [Guidance structure contract](../STRUCTURE-README.md)
- **📖** [Capability map](../00.00-core/10.10-capability-map.md)

<!--
context_metadata:
  version: "1.0.3"
  last_updated: "2026-11-19"
  document_id: "9e31c31d-000f-493d-9d5c-d84209605868"
-->
