---
name: pe-prompt-engineering-validation
description: >
  Reusable validation patterns for prompt engineering artifacts: 
  use case challenge, role validation, tool alignment verification, 
  workflow reliability testing, boundary actionability checks,
  YAML frontmatter validation, required sections check, and convention compliance.
  Use when creating prompts, validating agents, reviewing tool alignment,
  testing workflow reliability, checking YAML frontmatter, verifying required sections,
  or auditing naming conventions for GitHub Copilot customization files.
domain: "prompt-engineering"
---

# Prompt Engineering Validation Skill

## Purpose

Provide reusable validation workflows for prompt and agent engineering. Eliminates duplication of validation logic across prompt-researcher, agent-researcher, prompt-validator, agent-validator, prompt-builder, and agent-builder agents. Also provides system-level checks for cross-artifact consistency, redundancy, and token budget compliance.

## When to Use

Activate this skill when:
- **Creating prompts/agents**: "Validate requirements for this new prompt"
- **Challenging goals**: "Test this prompt purpose with use cases"
- **Validating roles**: "Check if this role is appropriate for the goal"
- **Checking tool alignment**: "Verify tool/agent mode alignment"
- **Testing workflows**: "Test this workflow for failure modes"
- **Reviewing boundaries**: "Check if boundaries are actionable"
- **Checking redundancy**: "Find duplicated rules across PE artifacts"
- **Cross-artifact consistency**: "Verify rules agree across instructions and context files"
- **Token budget audit**: "Check which PE files exceed their token budget"
- **YAML validation**: "Check if this artifact's YAML frontmatter is valid"
- **Section completeness**: "Verify this file has all required sections"
- **Convention check**: "Verify naming, location, and extension conventions"

Do NOT use this skill for:
- Article content review (use `article-review` skill)
- Full system coherence audit (use `pe-artifact-coherence-check` skill)
- Code review or security auditing
- Context file creation (use the current context-file route in the [capability map](../../../.copilot/context/00.00-core/10.10-capability-map.md))

## Quick Reference

### Validation selection

The workflows below are a check catalog, not twelve mandatory passes after every edit. MUST apply [cost-aware validation](../../../.copilot/context/04.00-planning/10.20-adaptive-validation-patterns.md#cost-aware-validation): select the changed claims and dependencies, perform cheap structural checks first, and batch semantic checks at the relevant checkpoint. Reuse equivalent proof explicitly; preserve full-audit and independent-verifier obligations.

For a persistent plan, also check its [validation schedule](../../../.copilot/context/04.00-planning/10.30-plan-authoring-discipline.md#validation-schedule), [conversation linkage](../../../.copilot/context/04.00-planning/10.70-work-item-execution-tracking.md), and compact, non-contradictory intent. Planning validation does not authorize running application tests.

```
1. Complexity Assessment → determines depth
2. Use Case Challenge → discovers gaps (3/5/7 scenarios)
3. Role Validation → authority + expertise + specificity
4. Tool Alignment → mode matches tool capabilities
5. Workflow Reliability → failure mode analysis
6. Boundary Actionability → testable by AI
7. Artifact Redundancy → single-source-of-truth compliance
8. Cross-Artifact Consistency → rules agree across layers
9. Token Budget Audit → files within size limits
10. YAML Frontmatter Validation → required fields per artifact type
11. Required Sections Check → type-specific section completeness
12. Convention Compliance → naming, location, extension rules
```

### Complexity → Depth Mapping

| Complexity | Indicators | Use Cases | Validation |
|------------|------------|-----------|------------|
| **Simple** | 1-2 objectives, standard role, obvious tools | 3 | Quick |
| **Moderate** | 3+ objectives, domain expertise needed | 5 | Standard |
| **Complex** | Multiple interpretations, novel workflow, >7 tools | 7 | Deep |

### Tool Alignment Rules

**📖 Canonical source:** `.copilot/context/09.30-artifact-engineering-reference/20.10-tool-composition-guide.md` — full allowed/forbidden tool lists per mode, tool categories, composition patterns.

**Alignment formula** (quick check):
- `plan` + write tools = **CRITICAL violation** (BLOCK)
- `agent` + no write tools = **WARNING** (should this be `plan`?)
- Tool count outside 3–7 = **WARNING** (>7 = tool clash risk)

**📖 Full verification checklist:** [tool-alignment.template.md](./templates/tool-alignment.template.md)

### Tool Count Budget

| Range | Status | Action |
|-------|--------|--------|
| 1-2 | ⚠️ Sparse | Verify task is truly simple |
| 3-7 | ✅ Optimal | Proceed |
| 8+ | ❌ Tool clash | MUST decompose into agents |

**📖 Tool count range and decomposition rules:** `10.50-system-parameters.md` → Agent Boundaries

## Detailed Workflows

### Workflow 1: Use Case Challenge

Use [use case challenge template](./templates/use-case-challenge.template.md) to test goals.

**Process:**
1. Generate N use cases (3/5/7 based on complexity)
2. For each scenario, test: Does goal clearly indicate what to do?
3. Record gaps: ambiguities, missing tools, scope boundary questions
4. Refine goal to address discovered gaps
5. Present critical gaps to user for clarification

**Gap Severity Classification:**

| Severity | Impact | Action |
|----------|--------|--------|
| CRITICAL | Multiple valid interpretations, different tool needs | BLOCK — ask user |
| HIGH | Affects scope or major workflow phases | ASK — present options |
| MEDIUM | Minor edge case handling | PROPOSE — suggest default |
| LOW | Cosmetic or optional enhancement | DEFER — note for later |

### Workflow 2: Role Validation

Use [role validation template](./templates/role-validation.template.md) to verify roles.

**Three Tests:**
1. **Authority**: Can this role make necessary judgments?
2. **Expertise**: Does role imply required knowledge?
3. **Specificity**: Is role concrete or generic?

**Common Role Anti-Patterns:**/
- "Helpful assistant" → Too generic, lacks authority signal
- "Expert in everything" → Overscoped, unfocused
- "Code reviewer" for documentation tasks → Wrong domain

### Workflow 3: Tool Alignment Verification

Use [tool alignment template](./templates/tool-alignment.template.md) for systematic checks.

**📖 Write tools list and full alignment rules:** `.copilot/context/09.30-artifact-engineering-reference/20.10-tool-composition-guide.md`

### Workflow 4: Workflow Reliability Testing

**For each proposed phase, ask:** "What could go wrong?"

**Common failure modes:**
- Input validation missing (malformed files, wrong format)
- Scale handling absent (large files, many results)
- Error recovery missing (tool failures, network issues)
- Missing dependency discovery (external refs, imports)
- Cache/skip logic absent (repeat validations)
- Inputs-absent scenarios must expect evidence-based output and the run-decisions report per `10.50-run-input-decision-policy.md`, holding only owner-only dependent operations.
- Check the shared [scope, evidence, and recovery contract](../../../.copilot/context/09.00-artifact-engineering/00.20-artifact-operations-contract.md#scope-evidence-and-recovery): failed operations remain unresolved, retries are bounded, and dependent work is not reported complete without proof.

### Workflow 5: Boundary Actionability

**Test each boundary:** Can AI unambiguously determine compliance?

**Vague → Actionable transformation:**

| Vague | Actionable |
|-------|------------|
| "Be thorough" | "Check all 5 criteria: X, Y, Z, A, B" |
| "Be careful" | "NEVER modify files without reading first" |
| "Handle errors" | "When a check fails, record the failed operation and leave dependent checks unresolved" |

Ask First MUST list approval-gated operations, not decidable audience or taxonomy inputs; classify those with `10.50-run-input-decision-policy.md`.

**Minimum boundary counts:** See `10.50-system-parameters.md` for canonical thresholds (Always Do, Ask First, Never Do minimums).

### Workflow 6: Artifact Redundancy Check

Detect content duplicated across artifact layers that violates single-source-of-truth.

**Process:**
1. Identify the canonical source for the rule being checked (always a context file)
2. Search instruction files, agents, and prompts for inline copies of that content
3. Flag any embedding >5 lines that exists in a context file
4. Treat an overlap as intentional only when distinct scopes or perspectives are documented and materially differ; require a clear canonical owner, or leave the finding unresolved.
5. Calculate estimated token waste (duplicated lines × 6 tokens/line)
6. After a fix, rerun only affected checks and record observed evidence; do not clear a finding based on an expected result.

**Key rules and their canonical sources:**

| Rule | Canonical Source | Search For |
|---|---|---|
| Tool alignment | `20.10-tool-composition-guide.md` | "plan.*read-only", "write tools" |
| Template-first | `10.10-context-engineering-principles.md` | ">10 lines", "externalize" |
| Three-tier boundaries | `10.50-system-parameters.md` | "Always Do.*Ask First.*Never Do" |
| Reliability checksum | `20.10-handoffs-pattern.md` | "Goal Preservation", "Scope Boundaries" |
| Token budgets | `10.50-system-parameters.md` | Budget tables, line count thresholds |

**Output format:**
```markdown
| Duplicated Content | Canonical Source | Found In | Lines Duplicated | Tokens Wasted |
|---|---|---|---|---|
| [description] | `[file]` | `[file]` | [N] | ~[N] |
```

### Workflow 7: Cross-Artifact Consistency Check

Verify rules agree across artifact layers (context → instructions → agents → prompts).

**Process:**
1. Pick a rule from context files (e.g., "tool count must be 3–7")
2. Check if instruction files state the same threshold
3. Check if agents enforce the same threshold in their boundaries
4. Check if prompts reference the correct threshold
5. Flag any disagreements with both file paths and line numbers
6. Apply [compact intent](../../../.copilot/context/03.00-decisions/10.20-metadata-contracts.md#compact-intent-without-loss-of-meaning): each clause has one owner; criteria cannot introduce excluded work or violate a boundary.

An empty search or validator result is not proof of absence. Verify the searched scope and representative matches; keep inaccessible files and unresolved coverage gaps open.

**Common consistency checks:**

| Check | Context Rule | Verify In |
|---|---|---|
| Tool count range | "3–7" in `01.04-tool-composition-guide` | All agent boundaries, PE-validation skill |
| Inline threshold | ">10 lines" in `01.01-context-engineering-principles` | `pe-prompts.instructions.md`, `pe-agents.instructions.md` |
| Boundary minimums | ≥3/≥1/≥2 in `01.06-system-parameters` | All agents (Always, Ask, Never minimums) |
| Validation caching | "7 days" in `04.01-validation-caching-pattern` | Validation prompts (grammar, readability, etc.) |

**Contradiction severity:**

| Type | Severity | Example |
|---|---|---|
| Different thresholds | HIGH | Context says "3–7 tools", agent says "3–5 tools" |
| Opposite rules | CRITICAL | Context says "MUST", agent says "MAY" |
| Missing rule | MEDIUM | Context defines rule, agent doesn't mention it |
| Stronger than source | LOW | Agent says "NEVER" where context says "SHOULD NOT" |

### Workflow 8: Token Budget Audit

Verify PE artifacts stay within their token budget guidelines.

**Process:**
1. Count lines in each target file
2. Estimate tokens: lines × 6 (average)
3. Compare against budgets from `10.50-system-parameters.md`
4. Report files that exceed WARNING or CRITICAL thresholds

**📖 Budget thresholds (per-type limits, warning/critical levels):** `10.50-system-parameters.md` → Token Budgets

**Output format:**
```markdown
| File | Type | Lines | Est. Tokens | Budget | Status |
|---|---|---|---|---|---|
| `[path]` | [type] | [N] | ~[N] | [N] | ✅/⚠️/❌ |
```

## Templates

- **[Use Case Challenge](./templates/use-case-challenge.template.md)** — Structured format for testing goals with scenarios
- **[Role Validation](./templates/role-validation.template.md)** — Authority/expertise/specificity test checklist
- **[Tool Alignment](./templates/tool-alignment.template.md)** — Tool/agent mode verification with write-tool detection

---

### Workflow 10: YAML Frontmatter Validation

Validate that an artifact's YAML frontmatter contains all required fields for its type.

**Process:**
1. Read the target file's YAML frontmatter block
2. Determine artifact type from file path and extension
   Use [the canonical metadata contract](../../../.copilot/context/03.00-decisions/10.20-metadata-contracts.md) for field placement; tracking fields belong in the type's bottom block, not a duplicate top declaration.
3. Check required fields against the type-specific table below
4. Flag missing or malformed fields

**Required YAML fields by artifact type:**

| Field | `.prompt.md` | `.agent.md` | `.instructions.md` | `SKILL.md` | Context `.md` |
|---|:---:|:---:|:---:|:---:|:---:|
| `name` | ✅ | ✅ | — | ✅ | — |
| `description` | ✅ | ✅ | ✅ | ✅ | ✅ |
| `agent` | ✅ | ✅ | — | — | — |
| `tools` | ✅ | ✅ | — | — | — |
| `model` | optional | optional | — | — | — |
| `applyTo` | — | — | ✅ | — | — |
| `title` | — | — | — | — | ✅ |
| `version` | bottom block | bottom block | bottom block | if tracked | bottom block |
| `last_updated` | bottom block | bottom block | bottom block | if tracked | bottom block |
| `handoffs` | if multi-agent | if has workflow | — | — | — |

**Severity:** Missing required field = HIGH. Malformed YAML = CRITICAL.

### Workflow 11: Required Sections Check

Verify an artifact has all required body sections for its type.

**Process:**
1. Read the target file
2. Determine artifact type from file path
3. Scan for required section headings per the type table below
4. Flag missing sections

**Required sections by artifact type:**

| Section | Prompts | Agents | Instructions | Skills | Context files |
|---|:---:|:---:|:---:|:---:|:---:|
| Role/Purpose | ✅ | ✅ | ✅ | ✅ | ✅ |
| Boundaries (Always/Ask/Never) | ✅ | ✅ | — | — | — |
| Process/Workflow | ✅ | ✅ | — | ✅ | — |
| Referenced by | — | — | — | — | ✅ |
| References | — | — | ✅ | — | ✅ |
| When to Use | — | — | — | ✅ | — |

**No inline history:** use the derived metadata companion (📖 `metadata-files.instructions.md`).

**Boundary completeness:** When boundaries are required, verify minimums: ≥ 3 Always Do, ≥ 1 Ask First, ≥ 2 Never Do (see `10.50-system-parameters.md`).

**Severity:** Missing required section = HIGH. Missing boundaries = HIGH.

### Workflow 12: Convention Compliance

Verify naming, location, and extension conventions.

**Process:**
1. Check filename against naming rules for its type
2. Verify file is in the correct directory
3. Verify correct file extension
4. Check for kebab-case compliance

Use the [guidance structure contract](../../../.copilot/context/STRUCTURE-README.md) for each type's location, extension, category, role band, and identity. Use the [artifact operations contract](../../../.copilot/context/09.00-artifact-engineering/00.20-artifact-operations-contract.md) for registered operation names and behavior. Report violations only against those owners.

**Severity:** Wrong extension = CRITICAL. Wrong location = HIGH. Naming violation = MEDIUM.

---

## Common Issues

### Issue: Use Case Challenge Reveals Too Many Gaps

**Symptom**: 4+ CRITICAL gaps after use case testing  
**Solution**: Goal is too broad. Decompose into multiple prompts/agents. Use orchestrator pattern.

### Issue: Role Fails Authority Test

**Symptom**: Role can't make required judgments  
**Solution**: Add domain qualifier. "Grammar reviewer" → "English grammar and style reviewer with technical writing expertise"

### Issue: Tool Count Exceeds 7

**Symptom**: Phase mapping identifies 8+ tools  
**Solution**: Decompose into orchestrator + specialist agents. Each agent gets 3-5 tools.

### Issue: Plan Mode Needs Write Tools

**Symptom**: Validation finds `plan` agent with `create_file`  
**Solution**: Either change to `agent` mode or remove write tools and restructure workflow.

## Dimension Mapping

> **Disambiguation.** The `D#` codes in the table below refer to this SKILL's OWN local dimension list (a 27-dimension validation framework for prompt/agent quality). They do NOT correspond to the catalog at `.copilot/context/09.00-artifact-engineering/40.30-pe-meta-dimension-catalog.md`, whose `D#-readable-id` codes (e.g. `D6-consistency`, `D26-model-routing`) have different semantics. The catalog's `--dim` flag does NOT accept this SKILL's identifiers.

| Workflow | Dimensions Covered (SKILL-local) |
|---|---|
| Use Case Challenge | `D1-goal-clarity`, `D2-scope-precision` |
| Role Validation | `D5-role-appropriateness` |
| Tool Alignment | `D6-tool-alignment`, `D7-mode-correctness` |
| Workflow Reliability | `D10-failure-recovery`, `D11-phase-completeness` |
| Boundary Actionability | `D8-boundary-quality`, `D9-boundary-completeness` |
| Artifact Redundancy | `D20-non-redundancy`, `D21-single-source-of-truth` |
| Cross-Artifact Consistency | `D22-rule-consistency`, `D23-layer-agreement` |
| Token Budget Audit | `D15-token-budget-compliance` |
| YAML Frontmatter | `D12-structural-completeness` |
| Required Sections | `D13-section-completeness` |
| Convention Compliance | `D14-naming-convention`, `D16-location-correctness` |

These SKILL-local identifiers are documentation handles only. For catalog-level checks, resolve the registered investigation route from the [capability map](../../../.copilot/context/00.00-core/10.10-capability-map.md) and supply a catalog ID from the dimension catalog (for example, `D6-consistency` or `D11-actionability`).

## Resources

- **📖 Complete validation examples:** `.copilot/context/04.00-planning/10.20-adaptive-validation-patterns.md`
- **📖 Guidance structure:** `.copilot/context/STRUCTURE-README.md`
- **📖 Artifact operations:** `.copilot/context/09.00-artifact-engineering/00.20-artifact-operations-contract.md`
- **📖 Tool composition patterns:** `.copilot/context/09.30-artifact-engineering-reference/20.10-tool-composition-guide.md`
- **📖 Context engineering principles:** `.copilot/context/09.00-artifact-engineering/10.10-context-engineering-principles.md`
- **📖 Dimension catalog (35 dimensions, canonical `D#-readable-id`):** `.copilot/context/09.00-artifact-engineering/40.30-pe-meta-dimension-catalog.md`
- **📖 Type-specific checklists:** `.copilot/context/09.00-artifact-engineering/40.20-pe-meta-type-checklists.md`
- **📖 Artifact dependency map:** see `dependency-tracking` in `.copilot/context/` (.copilot/context/09.00-artifact-engineering/00.10-context-structure-index.md → Functional Categories)
- **📖 Full system coherence audit:** `.github/skills/pe-artifact-coherence-check/SKILL.md`

<!--
skill_metadata:
  version: "1.3.7"
  last_updated: "2026-11-19"
  document_id: "4fd54207-6517-4b19-be78-e5cd58ec24a0"
-->
