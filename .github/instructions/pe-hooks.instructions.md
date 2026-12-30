---
description: Rules for creating and maintaining agent hook configurations that provide deterministic lifecycle automation
applyTo: '.github/hooks/*.json'
version: "1.6.4"
last_updated: "2026-11-04"
domain: "prompt-engineering"
goal: "Ensure active agent hook configurations provide valid, deterministic, and bounded lifecycle automation"
scope:
  covers:
    - "Active `.github/hooks/*.json` configuration files"
  excludes:
    - "Companion implementations under `.github/hooks/scripts/**`"
    - "Disabled configuration snapshots ending in `.json.disabled`"
boundaries:
  - "MUST apply configuration rules only to active root-level files ending exactly in `.json`"
  - "MUST NOT treat companion scripts or `.json.disabled` snapshots as active hook configurations"
rationales:
  - "Hooks execute code not LLM interpretation, so correctness is non-negotiable"
  - "Invalid JSON silently breaks agent lifecycle events"
context_dependencies:
  - ".copilot/context/"
---

# Agent Hook Rules

## Purpose

Active root-level `*.json` hook configurations provide **deterministic lifecycle automation**—shell commands that run at specific agent events. They execute code, not LLM interpretation. Companion files under `scripts/**` and retained `*.json.disabled` snapshots are outside these configuration rules.

## Severity Index

**CRITICAL** — block on failure:
- **[C6]** Valid JSON: invalid syntax silently breaks automation

**HIGH** — fix before use:
- **[H8]** Imperative language: explicit event-to-action mapping

**MEDIUM** — fix when convenient:
- **[M6]** Naming: active configurations use kebab-case `{purpose}.json`

**📖 Full priority matrix:** see `validation-rules` in `.copilot/context/` (.copilot/context/09.00-artifact-engineering/00.10-context-structure-index.md → Functional Categories)

## Rules

### JSON Structure
- Every active `*.json` configuration MUST use valid JSON syntax
- Every active hook entry MUST use `"type": "command"`
- Every active hook entry MUST include an explicit `"timeout"` of at most 10 seconds
- Active configuration files MUST be placed in `.github/hooks/` root—never in subfolders
- Files under `scripts/**` and files ending in `.json.disabled` MUST be excluded from active-configuration validation

### Lifecycle Events
- MUST use only: `SessionStart`, `UserPromptSubmit`, `PreToolUse`, `PostToolUse`, `SubagentStart`, `SubagentStop`, `PreCompact`, `Stop`
- MUST NOT use hooks for tasks requiring LLM reasoning — use prompts/agents
- MUST NOT run repository audits on `SessionStart` or after every tool call; run them on demand or in a gate
- MUST run turn-end repair once on `Stop` (`agentStop` in camelCase schemas) and limit its scan to paths Git reports as modified or untracked and written since the previous turn-end run, recording that run's start outside the working tree

### Input and Output
- A hook acting on one tool call MUST read the tool and written path from its input and MUST NOT walk the working tree
- A result that must reach the model MUST return `additionalContext` for `SessionStart`, `PostToolUse`, and `SubagentStart`; it MUST NOT return `systemMessage`
- A hook with nothing to tell the model MUST return `{}`

### Matching and Execution
- A single-tool-call hook MUST declare a string `matcher` using Claude tool names for PascalCase events, such as `Edit|Write`
- A payload-driven executable MUST run through `exec`
- A hook that needs only a fast interpreter MUST invoke that interpreter directly
- `matcher` is guaranteed only for pre-tool hooks; a post-tool hook MUST prove matching in a scratch conversation before relying on it

### Runtime Budgets
- A turn-end hook MUST complete within 2 seconds, measured end to end including interpreter start, in a session that loaded the configuration at start
- A per-call hook MUST complete within 100 milliseconds
- Every hook timeout MUST be at most 10 seconds

### Security
- `PreToolUse` deny hooks MUST document security rationale
- MUST NOT weaken security-critical hooks without explicit user approval

### Cross-Platform
- An active configuration MUST provide the applicable OS-specific overrides (`"windows"`, `"linux"`, `"osx"`) when commands differ by platform
- Companion scripts MUST exist at referenced path before activation
- MUST use relative paths from workspace root

**📖 Lifecycle events and JSON schema:** `.copilot/context/09.30-artifact-engineering-reference/80.10-agent-hooks-reference.md`

## Quality Checklist

- [ ] Valid JSON syntax (C6)
- [ ] Every entry has `"type": "command"` and `"timeout"`
- [ ] Events match the 8 supported lifecycle events
- [ ] Repository audits stay out of session-start and per-call triggers
- [ ] Output uses `additionalContext` or `{}` as applicable
- [ ] Matchers, execution mode, and runtime budgets satisfy the rules above
- [ ] Companion scripts exist at referenced paths
- [ ] Security rationale documented for deny hooks
- [ ] Deny hooks have a security-specific deny scenario and allowed-control scenario; do not weaken the policy under test

## References

- **📖** [Guidance structure contract](../../.copilot/context/STRUCTURE-README.md)
- **📖** `.copilot/context/09.30-artifact-engineering-reference/80.10-agent-hooks-reference.md` — Hook schema
- **📖** `.copilot/context/09.30-artifact-engineering-reference/40.10-mcp-server-design-patterns.md` — Hooks vs MCP vs tools
