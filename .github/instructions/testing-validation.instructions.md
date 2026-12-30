---
description: Enforces that every runtime/UI change to an application — web, desktop or terminal — is validated on a visible, watchable surface and recorded as a validation-sequence artifact with screenshots
applyTo: '**/*.razor,**/*.razor.cs,**/*.razor.css,**/*.cshtml,**/wwwroot/**,**/*.xaml,**/*.xaml.cs,**/Views/**,**/ViewModels/**,**/Controls/**,**/Styles/**'
version: "3.1.2"
last_updated: "2026-11-04"
domain: "testing-validation"
goal: "Make every runtime/UI change verifiable by a human reviewer who was not present for the run"
rationales:
  - "A change that compiles and launches is not a change that behaves correctly — only an observed run proves behavior"
  - "A hidden surface produces evidence nobody watched, which is indistinguishable from no evidence"
  - "The scope is anchored on UI file shape per application type — web (Razor, `wwwroot`), desktop (XAML) and the UI folder conventions both share — never on a project or folder name, because a name glob is one repository's fact and matches nothing in the next"
  - "Repository values are bound, not stored: a bindings table holding one repository's values carries them into every repository the file is shared with"
---

# Testing & Validation Rules

## Purpose

Every runtime or UI change MUST be proven by an observed run and MUST leave behind a reviewable record. These rules are repository-agnostic; the table at the end says where each repository declares its own values.

## When these rules apply

MUST apply whenever a change alters **runtime behavior or UI** — components, layout, navigation, rendering, startup wiring, endpoints, client interactivity, or styling that changes behavior.

MUST NOT apply to pure documentation edits or to tooling that does not run in the application.

## Rules — running the validation

- ALWAYS rebuild before validating. NEVER pass `--no-build`; a stale build invalidates the entire run.
- ALWAYS launch the application on a **visible surface the user can watch and close** — a foreground window for a desktop application, a visible browser window for a web one, a visible foreground console for a terminal one. NEVER a hidden, embedded, headless or background surface. A headed automation window is acceptable; a headless one is not.
- ALWAYS reproduce each scenario end-to-end and read the **live value** of the element under test from the running surface, so the recorded observation is exact rather than inferred from a screenshot.

## Rules — what to record

For every scenario the artifact MUST carry: precondition, action, expected result, exact observed result, and a screenshot of the validated state.

- Screenshots MUST show the element under test in its validated state.
- Alt text MUST describe what is visible.
- The artifact MUST state what the run did **not** cover.

📖 **Required artifact shape:** `.github/templates/10.10-app-validation/10.40-output-validation-sequence.template.md`

## Rules — where to store

- MUST live in a `_validation/` subfolder **inside the work item's own folder**, beside the issue or use-case it validates. Images in `_validation/images/`.
- MUST be marked `publish: false`. NEVER wire a `_validation/` artifact into site navigation or render configuration.
- MUST NOT be placed in the validator agent's catalog folder — per-issue validation and catalog validation are separate concerns. 📖 Catalog validation: `.github/instructions/validation-artifacts.instructions.md`

## Never do

- NEVER treat compilation or a successful launch as validation of a UI/behavior change — they prove the application starts, not that it behaves. For a web surface the same applies to `Invoke-WebRequest` and `curl`.
- NEVER declare a task complete before the artifact exists with every scenario marked PASS.
- NEVER record an observation you did not watch happen.

## Repository bindings

This file holds no repository values. Each binding resolves in the repository's own known locations (📖 `.copilot/context/STRUCTURE-README.md` § *Where repository-specific material goes*); none may be assumed from another repository.

| Binding | Resolved from |
|---|---|
| Surfaces — each one's kind (web, desktop, terminal), project, and how to reach it (URL, launch profile or command) | the binding root → surface registry |
| Build command | `copilot-instructions.md` § *Tooling* |
| Paths governed beyond the `applyTo` globs | `copilot-instructions.md` § *General Rules* → the *Runtime/UI validation* row |
| Safety constraints when a UI change drives a live target | the binding root → validation mode config, plus any safety envelope `copilot-instructions.md` declares |
| Work-item root | `AGENTS.md` § *Where knowledge lives* |
| Catalog folder (off-limits) | the validation root, same table |

A surface the registry does not list is not validated by guessing its address. If the registry declares no interactive surface, say so and stop.

> **This file governs UI/runtime validation only.** Catalog validation — cases, checks, run evidence — is governed by `validation-artifacts.instructions.md`.
<!--
instruction_metadata:
  document_id: "b67c63d1-c4ee-4ce9-9772-8178a17a7402"
-->
