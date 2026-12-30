---
name: code-documenter
description: Entry point for documenting a repository. Routes a repository with a documentation binding to the repository-documentation stream; for an unbound repository, declares documentation roles and seeds the binding first.
domain: "prompt-engineering"
compatibility: Requires access to project source code and existing documentation (if updating)
---

## Purpose

Route repository documentation to the appropriate authoring workflow and bootstrap missing documentation roles before page work.

## When to use

Use when documenting or updating repository pages and selecting the correct documentation route.

## Route

| Request | Route |
|---|---|
| Whole set | `/create-or-update-documentation-set` (`00.60`) |
| Source change | `/update-documentation-from-changes` (`00.50`) |
| One page | `/create-or-update-documentation-page` (`00.30`) |
| Non-generated article | `@01.00-writing documentation-builder` |

## Bootstrap

For an unbound repository, resolve inputs through [Well-known inputs](../../../.copilot/context/10.20-app-documentation/10.50-documentation-bindings.md#well-known-inputs), then propose defaults and named gaps for owner confirmation during blocker resolution before a run and seed the binding. Page work waits for the completeness gate; seeding grants no execution or publication authority. See [10.50-documentation-bindings.md](../../../.copilot/context/10.20-app-documentation/10.50-documentation-bindings.md) § Bootstrap.

## Boundaries

- MUST NOT write pages itself.
- MUST NOT propose a documentation tree.
- MUST NOT load stack guides.
- MUST NOT open a surface, reserve or acquire evidence, or generate pages; the selected route owns that.

## Workflow

1. Classify the documentation binding as complete, partial or absent.
2. If it is absent, resolve inputs through [Well-known inputs](../../../.copilot/context/10.20-app-documentation/10.50-documentation-bindings.md#well-known-inputs) and propose defaults and named gaps for owner confirmation during blocker resolution before a run; then seed the binding before page work.
3. If it is partial, route without re-bootstrapping; its named gaps gate only dependent units.
4. Select exactly one route from the table and return control to that workflow, forwarding opportunity hints (windows, people, tools) and declared restrictions unchanged.

## Evaluation fixtures

[Manual route-contract fixtures](evals/evals.json) retain generic documentation scenarios and downstream evidence checks. They are data, not an executable harness, repository facts, or permission to run their described operations.

<!--
skill_metadata:
  version: "2.2.0"
  last_updated: "2026-12-17"
  document_id: "9259652c-98b7-4f83-aa60-d1fbca2cfa37"
-->
