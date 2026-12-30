---
description: Instructions for creating and updating effective prompt files
applyTo: '.github/prompts/**/*.prompt.md'
version: "1.7.7"
last_updated: "2026-11-19"
domain: "prompt-engineering"
goal: "Guide creation of reusable, plan-level workflow prompt files that define what should be done and how"
scope:
  covers:
    - "Prompt frontmatter, portable tools, workflow gates, scope enforcement, and validation"
  excludes:
    - "Agent-only role and boundary-section design"
boundaries:
  - "MUST keep prompt mode, tools, scope, and workflow mutually consistent"
rationales:
  - "Prompts inject into USER prompt (not system), requiring a different authoring approach from agents"
  - "Consistent structure ensures prompts are discoverable as slash commands"
context_dependencies:
  - ".copilot/context/"
---

# Prompt File Creation Instructions

## Purpose

Prompt files are **reusable, plan-level workflows** for common development tasks. They inject into the USER prompt (not system prompt) and define WHAT should be done and HOW.

**📖 Shared PE rules (auto-applied):** [pe-common.instructions.md](pe-common.instructions.md)
**📖 Non-callable prompt-folder resources:** [pe-prompt-support.instructions.md](pe-prompt-support.instructions.md)
**📖 Prompt-folder role bands and names:** [guidance structure contract](../../.copilot/context/STRUCTURE-README.md#names-and-indexes)

## Severity Index (prompt-specific; shared rules in pe-common)

**CRITICAL** — block on failure:
- **[C4]** Handoff targets: every `agent:` in `handoffs:` resolves to existing file
- **[C6]** Metadata placement: top YAML requires name, description, agent mode, tools, goal, scope, boundaries, and **domain**, and MUST NOT contain `version` or `last_updated`; bottom `prompt_metadata` requires both tracking fields
- **[C7]** Top YAML never modified: validation prompts MUST NOT touch article YAML

**HIGH** — fix before use:
- **[H9]** Required sections: purpose, workflow steps (including scope enforcement step), output format

**MEDIUM** — fix when convenient:
- **[M3]** Context rot prevention: multi-phase prompts use summarization
- **[M5]** Validation caching: check `last_run` < 7 days before re-validating
- **[M6]** Naming: `[task-name].prompt.md` kebab-case
- **[M10]** Gate checks: phase transitions have completion + goal alignment check

**📖 Full priority matrix:** see `validation-rules` in `.copilot/context/` (.copilot/context/09.00-artifact-engineering/00.10-context-structure-index.md → Functional Categories)

## Required YAML Frontmatter

```yaml
---
name: prompt-file-name
description: "One-sentence description"
agent: plan  # or: agent
domain: "prompt-engineering"
goal: "One-sentence outcome"
scope:
  covers: ["The workflow this prompt performs"]
  excludes: ["Adjacent workflows"]
boundaries:
  - "MUST stay within the declared scope"
tools:
  - read
  - search
  - grep  # Copilot CLI companion for search
  - glob  # Copilot CLI companion for search
---
```

**📖 Prompt assembly architecture:** [10.70-prompt-assembly-architecture.md](../../.copilot/context/00.00-core/10.70-prompt-assembly-architecture.md)
**📖 Model-specific optimization:** [20.20-model-specific-optimization.md](../../.copilot/context/09.30-artifact-engineering-reference/20.20-model-specific-optimization.md)

## Rules

- MUST use specialized templates from `.github/templates/`: validation, implementation, orchestration, analysis
- MUST reference context files via `📖`; MUST NOT embed shared principles
- Prompt top frontmatter MUST NOT contain `version` or `last_updated`; both fields MUST appear only in the bottom `prompt_metadata` block
- MUST declare cross-host tool aliases (`read`, `search`, `edit`, `execute`, `agent`, `web`) and narrow them to the essential families
- Host-specific tool ids MUST appear only beside an alias; plan-mode prompts MUST use only read-only aliases and companions
- MUST start with a template, test execution on real content, and iterate boundaries
- Ask First MUST list only approval-gated operations; missing inputs follow 05.17 — decide and record, or gate only dependent work

**Route selection:** Resolve current prompt authoring and investigation routes from the [capability map](../../.copilot/context/00.00-core/10.10-capability-map.md) and apply the [artifact operations contract](../../.copilot/context/09.00-artifact-engineering/00.20-artifact-operations-contract.md). A prompt MUST NOT require a researcher→builder→validator handoff solely to make routes consistent.

### Prompt Tracking Metadata

```html
<!--
prompt_metadata:
  version: "1.0.0"
  last_updated: "YYYY-MM-DD"
-->
```

## Quality Checklist

- [ ] Top YAML contains name, description, agent mode, tools, goal, scope, boundaries, and domain, with no `version` or `last_updated` (C6)
- [ ] Bottom `prompt_metadata` contains SemVer `version` and ISO-date `last_updated` (C6)
- [ ] Handoff targets resolve to existing agents (C4)
- [ ] Purpose and workflow steps defined (H9)
- [ ] Ask First lists operations, not inputs; an inputs-absent test scenario expects output and a run-decisions report (05.17)
- [ ] Multi-phase prompts use summarization (M3)
- [ ] Tool declarations use aliases and match agent mode; host ids appear only beside an alias (C1, via pe-common)
- [ ] Tested on real repository content

## References

- [VS Code: Copilot Customization](https://code.visualstudio.com/docs/copilot/copilot-customization)
- **📖** [Prompt support document instructions](pe-prompt-support.instructions.md)
- **📖** [.copilot/context/](../../.copilot/context/) — All PE context
- **📖** [Guidance structure contract](../../.copilot/context/STRUCTURE-README.md)
- **📖** [Artifact operations contract](../../.copilot/context/09.00-artifact-engineering/00.20-artifact-operations-contract.md)
- **📖** `.github/templates/09.00-artifact-engineering/` — Prompt templates
<!--
instruction_metadata:
  document_id: "b3bf9299-2ea2-430d-9c3b-f9ffcc206f64"
-->
