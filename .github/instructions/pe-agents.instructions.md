---
description: Instructions for creating and updating custom agent files
applyTo: '.github/agents/**/*.agent.md'
version: "1.18.0"
last_updated: "2026-11-19"
domain: "prompt-engineering"
goal: "Ensure agent files have proper structure, tool access, and autonomous execution capabilities for their specialized roles"
scope:
  covers:
    - "Structure, portable tools, model tiers, boundaries, and validation for custom agents"
  excludes:
    - "Prompt-only workflow rules"
boundaries:
  - "MUST keep agent mode, tools, delegation, and model-tier declarations mutually consistent"
rationales:
  - "Agents need detailed technical instructions and tool restrictions to avoid scope overlap"
  - "Consistency across agent files prevents misconfiguration"
context_dependencies:
  - ".copilot/context/"
---

# Custom Agent File Creation & Update Instructions

## Purpose

Custom agents are **specialized assistants for specific roles or implementation tasks** with detailed technical instructions, tool access, and autonomous execution.

**📖 Shared PE rules (auto-applied):** [pe-common.instructions.md](pe-common.instructions.md)

## Severity Index (agent-specific; shared rules in pe-common)

**CRITICAL** — block on failure:
- **[C4]** Handoff targets: every `agent:` in `handoffs:` resolves to existing file
- **[C6]** YAML frontmatter: description, tools, agent (mode) required; multi-agent specialists also require `model_tier`

**HIGH** — fix before use:
- **[H1]** Ask First lists approval-gated operations, not decidable inputs. Missing inputs follow `10.50-run-input-decision-policy.md`; include an inputs-absent scenario expecting output and a decision report. Boundary completeness: ≥3 Always Do, ≥1 Ask First, ≥2 Never Do (YAML `boundaries:` entries count toward these minimums; the collective grounding directive enforces them — additive three-tier entries need not duplicate them)
- **[H9]** Required sections: persona, boundaries, quality checklist
- **[H11]** Single responsibility: one role per agent (researcher OR builder OR validator)

**MEDIUM** — fix when convenient:
- **[M6]** Naming: concise kebab-case role stem; explicit category-qualified name per the structure contract

## Required YAML Frontmatter

```yaml
---
name: "[category] [filename-stem]"  # REQUIRED — exact category, space, stem without .agent.md
description: "One-sentence description of agent's role"  # REQUIRED — <200 chars
agent: plan|agent  # REQUIRED — execution mode
tools: ['read', 'search', 'grep', 'glob']  # REQUIRED; read-only portable example
model_tier: standard  # REQUIRED for a specialist in a multi-agent stream
handoffs: [...]  # OPTIONAL — for orchestration
context_dependencies:  # REQUIRED — folder-level only
  - "09.00-artifact-engineering/"
domain: "prompt-engineering"  # REQUIRED for PE agents
capabilities:  # REQUIRED for PE agents; 3-5 actionable verb phrases
  - "capability description"
goal: "One-sentence purpose statement"  # REQUIRED for PE agents
---
```

## Rules

### Frontmatter

- Every agent MUST declare `name`, `description`, `agent`, and `tools`; every multi-agent specialist MUST also declare `model_tier`.
- MUST follow [agent naming and role bands](../../.copilot/context/STRUCTURE-README.md#names-and-indexes): exact category, one space, and filename stem; visible roles use bands `10`–`80` and internal workers `90`, in the contract's within-band order. Category numbers describe subject/facet, never visibility. Hidden stems start `internal-` and set `user-invocable: false`; visible stems MUST NOT start `internal-`.
- MUST choose visibility from the invocation contract: expose bounded roles with complete user-facing inputs; use `internal-` only when a role requires orchestration-only state or a non-user handoff contract. Specialist or meta scope alone is not a reason to hide an agent. Read-only `plan` agents may be user-invocable.
- MUST omit repeated category abbreviations from role stems. Preserve subjects that distinguish roles within the category; do not infer execution scope from the category name.
- PE agents MUST list context folders, not files, in `context_dependencies`.
- `tools` MUST use `read`, `search`, `edit`, `execute`, `agent`, or `web`. Host ids MAY appear only beside an alias; pair `search` with `grep` and `glob` for Copilot CLI compatibility. Plan mode MUST use only read-only aliases and companions.
- Multi-agent specialists MUST declare their default `model_tier` as `deep`, `standard`, or `light`. Repository bindings MUST resolve it to model class and effort: deep = strongest reasoning/high; standard = general-purpose/medium; light = fast economical/low. Portable agents MUST NOT bind a concrete model id.

Managers MUST set each delegate's repository-bound model and effort explicitly, NEVER rely on session inheritance, use `light` for mechanical work, and reserve maximum effort for steps that require it.

Session-only orchestrators MUST set `disable-model-invocation: true`; their `agents:` list limits outbound delegates, not incoming calls. Hosts may ignore either field, so report manager-type delegates; the count MUST be zero.

### Agent artifact metadata

Every PE agent MUST keep tracking fields only in a bottom `agent_metadata` block:

```html
<!--
agent_metadata:
  version: "1.0.0"
  last_updated: "YYYY-MM-DD"
  document_id: "<uuid-v4>"     # Companion identity; history stays outside the agent
-->
```

### Content and execution

- Researchers using `fetch_webpage` MUST validate findings; local-only agents MUST NOT use it.
- Agent core instructions SHOULD stay under 1,000 tokens and MUST stay under 2,500.
- Agents MUST define Always Do / Ask First / Never Do boundaries.
- The body MUST collectively enforce YAML `boundaries:` with metadata precedence; additive three-tier entries MUST NOT repeat YAML verbatim.
- Multi-step workflows MUST progressively summarize accumulated tool results.

## Quality Checklist

- [ ] Explicit name matches category plus filename stem; visible and internal positions occupy their role bands; required fields, specialist `model_tier`, and visibility match the invocation contract (C6)
- [ ] Agent artifact tracking metadata appears only in bottom `agent_metadata`
- [ ] Tools: portable aliases present, 3–7 entries, mode-aligned; host ids appear only beside an alias (H2, via pe-common)
- [ ] Three-tier boundaries defined (H1)
- [ ] Body carries the collective grounding directive; three-tier entries are additive, none restates a YAML boundary verbatim (H14, via pe-common)
- [ ] Single responsibility: one role per agent (H11)
- [ ] "I don't know" scenarios defined (H4, via pe-common)
- [ ] Tested with real repository tasks

## References

- [VS Code custom agent file reference](https://code.visualstudio.com/docs/agents/reference/custom-agent-file-reference)
- **📖** [PE context](../../.copilot/context/) and [agent template](../../.github/templates/09.00-artifact-engineering/10.10-agent.template.md)
- **📖** [Prompt assembly](../../.copilot/context/00.00-core/10.70-prompt-assembly-architecture.md), [agent patterns](../../.copilot/context/09.00-artifact-engineering/10.50-agent-shared-patterns.md), and [workflow patterns](../../.copilot/context/03.00-decisions/10.10-agent-workflow-patterns.md)
<!--
instruction_metadata:
  document_id: "657791d8-e840-4089-aaae-28402f6c8e28"
-->
