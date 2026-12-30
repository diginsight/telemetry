---
title: "10.00-app-development"
description: "Generated index for the 10.00-app-development context category and its routes."
domain: "prompt-engineering"
authoritative_sources:
  - "../STRUCTURE-README.md"
  - "../00.00-core/10.10-capability-map.md"
---

# 10.00-app-development

## Purpose

Application implementation, robustness, and hardening methods.

## Referenced by

- The [guidance structure contract](../STRUCTURE-README.md) defines generated category-index requirements.

## Reading order

### Core rules and completion

- [Hardening invariant catalog](10.10-hardening-invariant-catalog.md)
- [Hardening tiering and routing](10.20-hardening-tiering-and-routing.md)

## Routes and other roots

### Agents

#### Visible routes and stages

- [Robustness manager](../../../.github/agents/10.00-app-development/10.20-robustness-manager.agent.md) — Drives repository robustness scanning end to end — evidence reuse, per-class scanning and emission of an actionable remediation plan file

#### Internal workers

- [Internal robustness analyst](../../../.github/agents/10.00-app-development/90.10-internal-robustness-analyst.agent.md) — Scans one component against one invariant class, promoting only reproducible candidates to findings with derived scope and a proposed remedy

### Prompts

#### Route entry points

- [Investigate dev harden scan](../../../.github/prompts/10.00-app-development/00.10-investigate-dev-harden-scan.prompt.md) — Scan one component against one invariant class and return only findings that satisfy all four promotion requirements
- [Create dev harden plan](../../../.github/prompts/10.00-app-development/00.20-create-dev-harden-plan.prompt.md) — Consolidate robustness findings into a tiered, actionable plan file in this repository's plan format
- [Update diginsight concurrency control](../../../.github/prompts/10.00-app-development/00.30-update-diginsight-concurrency-control.prompt.md) — Review a project or folder and replace unbounded Task.WhenAll and no-concurrency sequential foreach loops with Diginsight.Components IParallelService (ForEachAsync/WhenAllAsync), then declare the concurrency tiers in configuration
- [Update diginsight defaultcredentialprovider credentials](../../../.github/prompts/10.00-app-development/00.40-update-diginsight-defaultcredentialprovider-credentials.prompt.md) — Replace every DefaultAzureCredential construction with a Diginsight DefaultCredentialProvider credential, built from the configuration section that describes the resource the credential authenticates against
- [Update diginsight project logging](../../../.github/prompts/10.00-app-development/00.50-update-diginsight-project-logging.prompt.md) — Review a project or folder and bring Diginsight telemetry up to best-practice: infrastructure wiring, method-level activity instrumentation, and efficient/safe payload capture
- [Update diginsight class logging](../../../.github/prompts/10.00-app-development/00.60-update-diginsight-class-logging.prompt.md) — implements diginsight observability into current class

### Templates

#### Shared inputs and base shapes

- [Finding record](../../../.github/templates/10.00-app-development/10.10-finding-record.template.md) — Output format for one robustness finding — invariant, evidence, what breaks, proposed change, verification and the purpose-derivation guard


## References

- **📖** [Guidance structure contract](../STRUCTURE-README.md)
- **📖** [Capability map](../00.00-core/10.10-capability-map.md)

<!--
context_metadata:
  version: "1.0.4"
  last_updated: "2026-11-19"
  document_id: "8662d9e3-7cfc-41a2-8d1b-215804d83c88"
-->
