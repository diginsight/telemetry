---
name: test-case-authoring
description: >
  Author manual and catalogued test cases in the repository's standard shapes — the narrative
  TCxx / Initial State / Action / Check form for interactive scenarios, and the catalog table
  form for pipeline surfaces. Use when creating a new test case, rewriting a rough scenario into
  the standard format, or reviewing whether a case is complete, observable and grounded in source.
argument-hint: >
  Provide the surface kind (interactive or pipeline), the feature or surface, initial conditions,
  action or stage boundary, and the expected checks.
---

# Test case authoring

## Outcome

A test case that is **executable without guessing**, **observable**, and **grounded in source** — in whichever of the two shapes its surface kind requires.

## Pick the shape first

| Surface kind | The unit under test | Shape | Lives in |
|---|---|---|---|
| **Interactive** | A request/response operation, a UI flow, an operator procedure | Narrative: `TCxx` / Initial State / Action / Check | A manual test-case document |
| **Pipeline** | A stage-to-stage transformation carrying data between layers | Table row in a per-surface catalog | The validation catalog |

Getting this wrong is the most common failure: a conservation case written as an operator narrative cannot be executed by a run driver, and an interactive scenario squeezed into a catalog row loses the preconditions that make it reproducible.

📖 Surface kinds: `.copilot/context/10.10-app-validation/README.md`

## Mandatory source grounding

> 🚨 **NEVER invent an expected value, a field path, or a precondition.** An invented expectation produces a case that passes against nothing, which is worse than no case because it reports coverage that does not exist.

Before drafting, inspect every source that applies to the surface. The concrete folders are repository-specific and are named in the **Repository bindings** section below.

| Source class | Establishes |
|---|---|
| Documentation | Documented flows, expected behaviour, terminology |
| Application code | Domain rules, branch conditions, terminal operations |
| Configuration and environment | Limits, batch sizes, timeouts, feature switches that change behaviour |
| Schema and data model | What is stored, at what grain, with what constraints |
| Client or operator surface | Visible states an operator can actually observe |

If a source lacks the relevant detail, continue with the others and **state explicitly what could not be confirmed**. Prefer code over documentation when they disagree, and call out the mismatch as a finding.

## Shape A — interactive test case

### Required structure

Use this section order and heading level exactly:

1. `## TCxx - <short scenario title>`
2. `### Initial State`
3. `### Action`
4. `### Check`

### Procedure

1. **Cross-source discovery** — identify the feature path in each applicable source; extract the user action, the system reactions, and the observable checkpoints.

2. **Choose the next id** — continue sequential numbering (`TC05`, `TC06`, …). The title is action-oriented and specific. **Never reuse or renumber an id**: ids appear in run folders and must stay resolvable.

3. **Define initial state** — a table of preconditions, each objectively checkable, each with where to verify it.

   ```markdown
   | What | Where |
   |------|-------|
   | <precondition> | <system/page/tool> |
   ```

4. **Describe the action** — imperative, with concrete values. A numbered list when multi-step.

5. **Define checks** — every expected result maps to a measurable signal. Include `When` only when behaviour is time-based.

   ```markdown
   | What | Where | When |
   |------|-------|------|
   | <expected outcome> | <system/page/tool> | <time condition> |
   ```

6. **Add a dependency note** when execution depends on another case, as a plain line below `### Initial State`:

   ```markdown
   To be executed after TCxx
   ```

### Quick template

```markdown
## TCxx - <Scenario title>

### Initial State

| What | Where |
|------|-------|
| <precondition 1> | <location 1> |

### Action

<single action sentence>

### Check

| What | Where | When |
|------|-------|------|
| <expected result 1> | <location 1> | <time condition 1> |
```

## Shape B — pipeline test case

A pipeline case is a **row**, not a narrative, because a run driver executes it. Every column is mandatory.

```markdown
| # | Status | Type | Category | Stage | Profile | Input | Expected | Description |
|---|--------|------|----------|-------|---------|-------|----------|-------------|
| 1 | ✅ Active | Happy | Conservation | source→landed | Both | A run identity | Σ upstream = Σ landed | Every published record lands |
```

### Column discipline

| Column | Rule |
|---|---|
| **#** | Stable within the surface. NEVER renumber |
| **Status** | ✅ Active · ⏸️ Disabled · ❌ Dismissed. No case may exist without one |
| **Type** | Happy or Unhappy |
| **Category** | From the closed set for pipeline surfaces — Conservation, Split, Queryability, Authority, Grain, Attribution, Idempotence, Schema, Freshness, Failure |
| **Stage** | The boundary the case asserts across, from the surface registry. Cases run in stage order |
| **Profile** | Where the case is meaningful. **An undeclared Profile means the case MUST NOT run** — fault-injection cases are `Mock only` |
| **Input** | What the case is given, usually a run identity or an injected artifact |
| **Expected** | The identity, not a constant, wherever an upstream observation can supply it |
| **Description** | The failure mode this case catches. A case whose failure mode nobody can name is a case nobody will maintain |

### Deriving pipeline cases

For **every declared measure**, derive at least three: a `Conservation` case, a `Split` case where the measure is composite, and a `Queryability` case. That triple is what turns "nothing was lost" into a checkable claim.

Then trace the stage implementation from its entry point to every terminal operation. **Every branch at any depth that discards, substitutes, defaults or routes to a fallback yields a case** — one for the branch taken and one for the branch not taken. Those branches are where silent loss lives.

📖 Full discovery chain: `.copilot/context/10.10-app-validation/10.90-test-case-management.md`
📖 Identities and verdicts: `.copilot/context/10.10-app-validation/10.30-conservation-rules.md`

## Decision points

- **Which shape?** Interactive → Shape A. Pipeline → Shape B.
- **Timing relevant?** Yes → `What | Where | When`. No → `What | Where`.
- **Depends on a prior case?** Yes → add the dependency note.
- **Mutates or injects?** Yes → the case is `Mock only`, or carries an explicit restore step.

## Quality criteria

A test case is complete when all of these pass:

- The shape matches the surface kind
- The id is sequential, stable, and the title is specific
- Preconditions are concrete and verifiable
- The action or stage boundary is executable without guessing missing inputs
- Every expected result is observable and linked to where it is observed
- The Expected value is non-empty and traceable to a source, never invented
- For pipeline cases: Status, Category, Stage and Profile are all present
- Timing is explicit when behaviour is time-based
- No empty tables or placeholder rows remain
- Anything that could not be confirmed from source is stated as unconfirmed

## Repository bindings

This skill holds no repository values. Each binding resolves in the repository's known locations (📖 `.copilot/context/STRUCTURE-README.md` § *Where repository-specific material goes*).

| Binding | Resolved from |
|---|---|
| Documentation source | the documentation root, `AGENTS.md` § *Where knowledge lives* |
| Application code source | the source root, same table |
| Configuration source | the binding root → environments |
| Schema source | the database root, same table — `none` when the repository has no database |
| Which surfaces are interactive and which are pipeline | the binding root → surface registry |
| Interactive and pipeline catalogs | `<validation root>/catalog/<NN>-<group>.md`, one file per surface group |
| Surface and measure registries | the binding root |

## Example invocations

- `/test-case-authoring Add a conservation case for the <measure> measure on the <surface> pipeline surface.`
- `/test-case-authoring Write an interactive case for the <operation> operation of the <surface> surface.`
- `/test-case-authoring Convert this rough scenario into the pipeline catalog row format: ...`
- `/test-case-authoring Review TC07 and list missing checks or ambiguous wording.`
