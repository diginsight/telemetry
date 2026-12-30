---
name: pipeline-conservation-checks
description: >
  Write runnable conservation checks for a data pipeline — expressing a conservation identity as
  SQL that reports PASS, FAIL, DIFFERS or PENDING, choosing the right tolerance class, scoping to
  a run, filtering by grain, and writing the comment that explains why a constant is what it is.
  Use when adding a check to an acceptance sequence, reviewing an existing check, or diagnosing a
  check that passes when it should not.
argument-hint: >
  Provide the identity to assert (CI-1..CI-10), the stage boundary, the measure or property, and
  the tables involved.
---

# Pipeline conservation checks

## Outcome

A check that **fails when data is lost** and **does not fail for any other reason** — and whose reader, a year later, can tell which of those two it is doing.

## The verdict contract

Every check writes one row into a result table and the file projects a verdict from it. Reuse this shape unchanged so old and new checks stay comparable.

```sql
IF OBJECT_ID('tempdb..#result') IS NOT NULL DROP TABLE #result;
CREATE TABLE #result
(
    seq         int identity(1,1),
    stage       nvarchar(20),
    check_id    nvarchar(60),
    description nvarchar(300),
    expected    nvarchar(60),
    actual      nvarchar(60)
);
```

The projection maps `actual IS NULL` to `PENDING`, `expected = actual` to `PASS`, the `>0` sentinel to `PASS` when non-zero, and anything else to `FAIL`.

| Verdict | Written as | Means |
|---|---|---|
| **PASS** | `expected` equals `actual` | The identity holds |
| **FAIL** | They differ | A defect — not a nuance |
| **DIFFERS** | A documented difference, cited | Known and justified divergence |
| **PENDING** | `actual` left `NULL` | The precondition is not reached |

## The five rules that make a check trustworthy

### 1. PENDING is not optional

Guard every check with the precondition its stage depends on, and insert a row with `actual = NULL` when the stage has not been reached.

```sql
IF @loaded_promote = 1
    INSERT #result (...) SELECT ..., CAST(COUNT(*) AS nvarchar(60)) FROM ...;
ELSE
    INSERT #result (...) VALUES (..., NULL);
```

Omitting the check for an unbuilt stage hides that it is unbuilt. A PENDING count is a coverage measurement, and the file stays usable from the first day of implementation to the last.

### 2. Every sum declares its grain

A pipeline that publishes one event at several grains will over-count any unfiltered sum, sometimes several-fold.

```sql
FROM reporting.fact_usage AS f
INNER JOIN reporting.dim_grain AS g ON g.grain_key = f.grain_key
WHERE g.grain_code = N'scope'
```

An unfiltered sum is not a loose check; it is a wrong one.

### 3. State identities as equalities

`ABS(a - b) > epsilon` — never `a < b`.

"The published value is not less than its source" also passes under the over-count produced by aggregating before de-duplication. That is the other failure direction, and usually the more expensive one, because it inflates a billed figure.

### 4. Only sum additive measures

A windowed distinct count, a rate, an average or a score cannot be summed. Summing one produces a number that is wrong on **both** sides of the identity in the same way, so the check passes while measuring nothing.

For non-additive measures assert **carriage** — the value arrives unchanged at its own grain — not conservation.

### 5. Tolerance belongs to the measure

Read the tolerance class from the registry; never choose an epsilon in the check.

| Class | Rule |
|---|---|
| `exact` | Equal, no tolerance — counts, tokens, identifiers, hashes |
| `decimal` | Within the single repository epsilon — money, fractional quantities, rates |
| `set` | Sets equal, order irrelevant |
| `bounded` | Inside a declared range |

> 🚨 **Widening a tolerance to make a failing check pass converts a defect into a policy.** If a count check seems to need a tolerance, the identity is wrong — most often it is summing across grains, or summing a non-additive measure.

## Writing the comment

A bare constant tells a future reader nothing and invites them to edit it. Every non-obvious expectation carries a comment answering three questions:

1. **What is this asserting?** — the property, in one sentence.
2. **Why this value?** — measured from landed data, derived from the seed, or the expected count of violations.
3. **What breaks if it changes?** — so a reader can tell a regression from a legitimate restatement.

```sql
/*
    Scoped to members the alias map reaches. The unscoped count also includes every dimension's
    sentinels, and counting those as members would make the check pass on a day the real members
    failed to load.
*/
```

### Prefer a constant that fails on restatement

If a source restates a figure, the check **should** fail and a human **should** decide. A silent restatement is exactly the class of defect this machinery exists to catch.

### Prefer a floor to a literal for seed counts

A literal count of seeded members asserts "the seed contains exactly what it contained the day this was written". Every legitimate addition then fails, and readers learn to edit the number rather than investigate. Assert `>0` plus a separate exactness check on the invariant that actually matters — no member missing a family, no alias pointing at a non-existent member.

### Assert a known anomaly deliberately

Where a design intentionally produces an anomaly — a multi-grain inflation, for instance — assert that it is **still present**. If an unfiltered sum ever starts agreeing with a filtered one, rows have gone missing. Comment the inversion, or a later reader will "fix" it.

## Independence

The upstream side of a conservation identity MUST be observed independently of the component under validation.

A control ledger recording how many records a stage imported is written **by that stage**. Comparing the stage's output to its own ledger entry validates nothing about the parse. Where independence cannot be achieved, say so in the check's `description`, so the run report cannot credit the run with a guarantee it did not provide.

## Read-only discipline

- Checks read. They never write to the layers under validation, never change schema, never execute a procedure with side effects.
- Where a check needs external observations, materialise them in **session-scoped temporary tables** — never a persistent table in the layers under validation.
- Temp tables do not survive a session, so a generated prelude and the check that reads it MUST execute in **one** connection. Splitting them yields an empty prelude and a check that passes for the wrong reason.
- Guard for the prelude and fail loudly when it is missing:

```sql
IF OBJECT_ID('tempdb..#source_manifest') IS NULL
BEGIN
    RAISERROR (N'#source_manifest is missing. Run through the run driver so the generated prelude executes in the same session.', 16, 1);
    RETURN;
END;
```

## Check id convention

`{identity-ordinal}{NN}-{slug}` — for example `C201-parsed-equals-landed`, `C402-cache-distinct`. The id names the identity it asserts, so a verdict row is readable without a lookup.

## Quality criteria

- The check has a PENDING branch guarded by its stage precondition
- Every sum filters by grain
- The identity is an equality, not an inequality
- Only additive measures are summed
- Tolerance comes from the measure's class, not from the check
- Every non-obvious constant carries a comment saying why it is what it is
- The upstream observation is independent, or the description says it is not
- The check reads only, and is idempotent
- The check id names its identity

## Repository bindings

This skill holds no repository values. Each binding resolves in the repository's binding root (📖 `.copilot/context/STRUCTURE-README.md` § *Where repository-specific material goes*); a repository with no pipeline surface declares that in its surface registry, and this skill does not apply.

| Binding | Resolved from |
|---|---|
| Check scripts, run driver, independent probes | the binding root → data access and validation mode config |
| Measure registry | the binding root → measure registry |
| Identity bindings | the binding root → conservation bindings |
| Tolerances and the decimal epsilon | the binding root → tolerances |
| Grain dimension | the binding root → conservation bindings |

## Example invocations

- `/pipeline-conservation-checks Add a CI-3 check for the <measure> measure.`
- `/pipeline-conservation-checks Review this check — it passes but I think it should not.`
- `/pipeline-conservation-checks Why would a conservation check pass while data is missing?`
