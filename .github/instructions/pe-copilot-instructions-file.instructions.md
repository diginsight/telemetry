---
description: "Govern the portable bootstrap and repository-root instruction ownership without embedding repository facts in shared guidance."
applyTo: '.github/copilot-instructions.md,AGENTS.md'
version: "2.0.2"
last_updated: "2026-11-04"
domain: "prompt-engineering"
context_dependencies:
  - ".copilot/context/"
---

# Repository instruction ownership

## Purpose

Keep the shared bootstrap identical across hosts while preserving each repository's authoritative
facts and user preferences outside portable customization folders.

## Rules

- `.github/copilot-instructions.md` MUST load root `AGENTS.md` before work. It MUST contain only
  portable loading, ownership and governance rules, never product names, stack values or commands.
- Root `AGENTS.md` MUST own repository identity, canonical-rule references, artifact map,
  repository-specific rules, role bindings and user preferences. Preserve facts when moving them;
  do not turn an unknown value into a guessed or permissive default.
- Role readers MUST use root `AGENTS.md`; legacy `.github/copilot-instructions.md` is a fallback
  only when the root file is absent. Missing or ambiguous roles MUST be reported.
- A shared artifact MUST name a role or contract, not one host's binding value.
- MUST update the bootstrap and root rule references after a structural PE change. Keep them
  concise; a loading directive is not evidence that a host loaded or executed it.
- Audit history MUST follow `metadata-files.instructions.md`; local execution outcomes and
  watermarks MUST resolve through their repository-specific role owners.

## References

- [Context structure](../../.copilot/context/STRUCTURE-README.md)
- [Artifact operations contract](../../.copilot/context/09.00-artifact-engineering/00.20-artifact-operations-contract.md)
- [File-type decision guide](../../.copilot/context/09.00-artifact-engineering/10.30-file-type-decision-guide.md)
- [Instruction rules](pe-instruction-files.instructions.md)
<!--
instruction_metadata:
  document_id: "631f36bd-86e3-47d5-b673-173617693b14"
-->
