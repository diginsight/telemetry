# Portable repository bootstrap

Before acting, load the repository-root [AGENTS.md](../AGENTS.md). It is the authority for
repository identity, role bindings, tooling, safety envelopes and user preferences. Missing or
ambiguous declarations MUST be surfaced; NEVER import another repository's values or guess them.

Load every instruction file whose `applyTo` matches the task. Resolve portable guidance through
the [context structure](../.copilot/context/STRUCTURE-README.md) and the
[PE index](../.copilot/context/09.00-artifact-engineering/00.10-context-structure-index.md).

Keep `.github/` and `.copilot/context/` guidance repository-agnostic. Repository facts and local
execution results belong at the roles declared in root instructions. Audit companions describe
artifact evolution, not proof of this host's execution results.

For plan creation, standalone execution or Session 0 coordination, load the [execution rules](instructions/plan-execution.instructions.md)
and [adaptive budget policy](../.copilot/context/04.00-planning/10.10-adaptive-execution-budget.md).
Reaching the goal and preserving its rationale outrank resource targets; hard caps, safety and
approval requirements remain binding. No planning instruction grants permission to run tests.

For a coordinated processing session, the frozen brief and its named inputs are the complete task:
do not open the plan or perform coordinator-only work. The processing session produces assigned
outputs and its own beacon; Session 0 owns plan status, history and acceptance.

<!--
copilot_metadata:
  version: "2.1.0"
  last_updated: "2026-12-11"
  document_id: "4c5a0333-081c-4dd1-9edf-cf47757cf04d"
-->
