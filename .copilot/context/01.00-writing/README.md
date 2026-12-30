---
title: "01.00-writing"
description: "Generated index for the 01.00-writing context category and its routes."
domain: "prompt-engineering"
authoritative_sources:
  - "../STRUCTURE-README.md"
  - "../00.00-core/10.10-capability-map.md"
---

# 01.00-writing

## Purpose

Writing style, article rules, answer clarity, review workflows, and navigation.

## Referenced by

- The [guidance structure contract](../STRUCTURE-README.md) defines generated category-index requirements.

## Reading order

### Core rules and completion

- [Answer clarity](10.10-answer-clarity.md)
- [Article creation workflow](workflows/10.10-article-creation-workflow.md)
- [Article creation rules](10.20-article-creation-rules.md)
- [Review workflow](workflows/10.20-review-workflow.md)
- [Content form validation](10.30-content-form-validation.md)
- [Series planning workflow](workflows/10.30-series-planning-workflow.md)
- [Reference classification](10.40-reference-classification.md)
- [Style guide](10.50-style-guide.md)
- [Validation criteria](10.60-validation-criteria.md)
- [Visual formatting guidelines](10.70-visual-formatting-guidelines.md)

## Routes and other roots

### Agents

#### Visible routes and stages

- [Documentation builder](../../../.github/agents/01.00-writing/10.10-documentation-builder.agent.md) — Construction specialist for creating and updating technical documentation articles based on research reports and domain context

#### Internal workers

- [Internal documentation researcher](../../../.github/agents/01.00-writing/90.10-internal-documentation-researcher.agent.md) — Research specialist for documentation quality analysis, gap detection, and improvement opportunity discovery across article sets
- [Internal documentation validator](../../../.github/agents/01.00-writing/90.20-internal-documentation-validator.agent.md) — Quality assurance specialist for documentation validation across 7 quality dimensions with reference verification and readability scoring

### Prompts

#### Route entry points

- [Create article](../../../.github/prompts/01.00-writing/00.10-create-article.prompt.md) — Design and create new articles with comprehensive research, validation, and proper structure
- [Create technical session analysis](../../../.github/prompts/01.00-writing/00.20-create-technical-session-analysis.prompt.md) — Generate deep, chronological technical session analysis with demos and tangential content in appendices
- [Create technical session summary](../../../.github/prompts/01.00-writing/00.30-create-technical-session-summary.prompt.md) — Generate concise, concept-driven technical session summaries from session notes and transcripts
- [Investigate article](../../../.github/prompts/01.00-writing/00.40-investigate-article.prompt.md) — Review article for content consistency, verify references, identify gaps, discover adjacent topics, and update with current knowledge
- [Investigate article series](../../../.github/prompts/01.00-writing/00.50-investigate-article-series.prompt.md) — Review article series for consistency, redundancy, gaps, and extension opportunities with web research
- [Create documentation](../../../.github/prompts/01.00-writing/00.60-create-documentation.prompt.md) — Orchestrates the complete documentation design and creation workflow for a subject area using the documentation agent triad
- [Investigate documentation](../../../.github/prompts/01.00-writing/00.70-investigate-documentation.prompt.md) — Orchestrates the complete documentation review workflow for a subject area with 7-dimension validation and improvement recommendations

### Templates

#### Shared inputs and base shapes

- [Article](../../../.github/templates/01.00-writing/10.10-article.template.md) — Brief description for SEO and previews
- [Guidance input analysis](../../../.github/templates/01.00-writing/article-review-for-consistency-gaps-and-extensions/10.10-guidance-input-analysis.template.md) — Input analysis guidance for article review workflows
- [Output article review phases](../../../.github/templates/01.00-writing/article-review-for-consistency-gaps-and-extensions/retained-sources/10.10-output-article-review-phases.template.md)
- [Guidance architecture validation](../../../.github/templates/01.00-writing/article-review-series-for-consistency-gaps-and-extensions/10.10-guidance-architecture-validation.template.md) — Architecture validation guidance for series review workflows
- [Guidance architecture validation](../../../.github/templates/01.00-writing/article-review-series-for-consistency-gaps-and-extensions/retained-sources/10.10-guidance-architecture-validation.template.md) — explicit reference
- [Input techsession analysis](../../../.github/templates/01.00-writing/create-technical-session-analysis/10.10-input-techsession-analysis.template.md) — Input collection schema for tech session analysis generation
- [Input techsession summary](../../../.github/templates/01.00-writing/create-technical-session-summary/10.10-input-techsession-summary.template.md) — Input collection schema for tech session summary generation
- [Howto](../../../.github/templates/01.00-writing/10.20-howto.template.md) — Step-by-step guide to [brief description]
- [Guidance research process](../../../.github/templates/01.00-writing/article-review-for-consistency-gaps-and-extensions/10.20-guidance-research-process.template.md) — Research process guidance for article review workflows
- [Guidance discovery and inventory](../../../.github/templates/01.00-writing/article-review-series-for-consistency-gaps-and-extensions/10.20-guidance-discovery-and-inventory.template.md) — Discovery and inventory guidance for series review workflows
- [Output series review phases](../../../.github/templates/01.00-writing/article-review-series-for-consistency-gaps-and-extensions/retained-sources/10.20-output-series-review-phases.template.md)
- [Techsession analysis](../../../.github/templates/01.00-writing/create-technical-session-analysis/10.20-techsession-analysis.template.md) — Deep analysis of [event name] recording
- [Techsession summary](../../../.github/templates/01.00-writing/create-technical-session-summary/10.20-techsession-summary.template.md) — Summary of [event name] recording
- [Issue](../../../.github/templates/01.00-writing/10.30-issue.template.md) — [One-sentence summary of the issue and its impact]
- [Output article review phases](../../../.github/templates/01.00-writing/article-review-for-consistency-gaps-and-extensions/10.30-output-article-review-phases.template.md) — Phase structure for single-article review workflows
- [Guidance research and extensions](../../../.github/templates/01.00-writing/article-review-series-for-consistency-gaps-and-extensions/10.30-guidance-research-and-extensions.template.md) — Research and extensions guidance for series review workflows
- [Output article design phases](../../../.github/templates/01.00-writing/10.40-output-article-design-phases.template.md) — Phase structure for article design orchestration workflows
- [Output series review phases](../../../.github/templates/01.00-writing/article-review-series-for-consistency-gaps-and-extensions/10.40-output-series-review-phases.template.md) — Phase structure for article series review workflows
- [Pattern explanation intro](../../../.github/templates/01.00-writing/10.50-pattern-explanation-intro.template.md) — Introduction scaffold for explanation-type articles
- [Pattern howto intro](../../../.github/templates/01.00-writing/10.60-pattern-howto-intro.template.md) — Introduction scaffold for how-to guide articles
- [Pattern reference intro](../../../.github/templates/01.00-writing/10.70-pattern-reference-intro.template.md) — Introduction scaffold for reference-type articles
- [Pattern tutorial intro](../../../.github/templates/01.00-writing/10.80-pattern-tutorial-intro.template.md) — Introduction scaffold for tutorial-type articles
- [Recording analysis](../../../.github/templates/01.00-writing/10.90-recording-analysis.template.md) — Deep analysis of [event name] recording

#### Construction and specialized outputs

- [Recording summary](../../../.github/templates/01.00-writing/20.10-recording-summary.template.md) — Summary of [event name] recording
- [Signals](../../../.github/templates/01.00-writing/20.20-signals.template.md) — Activities surfaced by the [work item name] conversation that were never in scope for its goals.
- [Techsession analysis](../../../.github/templates/01.00-writing/20.30-techsession-analysis.template.md) — Deep analysis of [event name] recording
- [Techsession summary](../../../.github/templates/01.00-writing/20.40-techsession-summary.template.md) — Summary of [event name] recording
- [Tutorial](../../../.github/templates/01.00-writing/20.50-tutorial.template.md) — Learn [skill or concept] through hands-on practice


## References

- **📖** [Guidance structure contract](../STRUCTURE-README.md)
- **📖** [Capability map](../00.00-core/10.10-capability-map.md)

<!--
context_metadata:
  version: "1.0.5"
  last_updated: "2026-12-13"
  document_id: "180ff5e5-63c7-4816-8ca7-ddd81783cbf5"
-->
