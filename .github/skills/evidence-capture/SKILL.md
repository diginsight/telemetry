---
name: evidence-capture
description: >
  Captures provenance-stamped evidence from visible web, desktop, terminal, cloud and CI surfaces for
  documentation. Also records test outputs, target profiles and supplied photos without claiming observation.
  Resolves addresses, checks freshness and uses a separate visible window.
  Use when documenting repository surfaces or physical benches.
domain: "application-development"
---

# Evidence capture

## Purpose

Capture real surfaces for provenance-stamped dossiers. Investigate; never author pages or wait for Validation.

## When to use

- An investigator needs a runtime, portal or explorer fact, or a page needs a real surface rather than a described one
- A previous capture must be checked for drift before reuse

Don't browse aimlessly, verify pages or capture absent surfaces.

## Access boundary

Apply 📖 `.copilot/context/10.20-app-documentation/10.70-evidence-access-policy.md` first: existing grants only, read-only live targets, envelope-bounded reads with provenance recorded before production, explicit preparation for local start, and internal handling of sensitive captures.

## Workflow

1. **Reserve early** — before planning detail, join or request the acquisition key in run state (📖 `10.75-evidence-acquisition.md`). A fresh compatible observation is reused, never recaptured; perishable surfaces go first; never require an owner-supplied image.
2. **Resolve availability and address** — check the capability matrix and source-declared entry points; absent → record absence. Resolve URLs from profiles, descriptors, infrastructure, pipelines or settings; NEVER guess or carry one from another repository.
3. **Check before opening** — confirm launch, a visible tool, save capability, the user's consent and that the target is free; any failure releases the reservation as `unavailable` or `denied`.
4. **Open its own visible window** — headed Playwright for reproducible browser journeys or Computer Use for signed-in/native applications when available; undocked and watchable, NEVER hidden, embedded or headless. Stop at once on user interference or a wrong target.
5. **Capture** — focus the selected object, its context and the relevant state or filter; keep identity, legends and units legible.
6. **Stamp and record** — write the sidecar, add the dossier record and release the reservation to every consumer.
7. **Derive offline** — crops and views come from one approved original and inherit its lineage.

## Procedures

Surfaces the agent opens and captures itself.

| Surface | Procedure | Owning investigator |
|---|---|---|
| API explorer | [references/api-explorer.md](references/api-explorer.md) | `10.20-app-documentation internal-code-investigator` |
| Application UI — web, desktop or terminal | [references/application-ui.md](references/application-ui.md) | `10.20-app-documentation internal-code-investigator` |
| Cloud portal | [references/cloud-portal.md](references/cloud-portal.md) | `10.20-app-documentation internal-environment-investigator` |
| CI portal | [references/ci-portal.md](references/ci-portal.md) | `10.20-app-documentation internal-devops-investigator` |

## Admitted evidence the agent does not capture

- **Test-run artifacts:** cite the output and run; a rerun proves only that rerun.
- **Target profiles:** describe intended configuration, never reachability or outcome.
- **Human-supplied photos:** name the supplier and record the asset as supplied; do not infer what it shows.

An unobservable physical surface is a gap; configuration is not observation.

## Asset and figure standards

- Store the source capture under `<documentation-root>/_evidence/{component-id}/assets/` with a descriptive kebab-case filename and sibling `.provenance.yml`:

```yaml
source: "[what was read]"
environment: "[environment name as this repository names it]"
observed: "[YYYY-MM-DD]"
surface: "[the surface kind — see below]"
witnessed: "[agent | supplied-by:<who>]"
evidence_id: "[acquisition key id]"
parent_digest: "[sha256 of the original; derivatives only]"
evidence: "[observed | declared]"
classification: "[public | internal]"
frame: "[16:9 | 4:3]"
```

- `surface` is open vocabulary: use a procedure's kind or registry `class` (📖 `10.30-discovery-model.md` § *Component classes*). `witnessed` distinguishes observed from supplied evidence; `evidence: declared` marks a [rendered build-generated contract](references/api-explorer.md#declared-capture).
- **Freshness:** a capture is stale after 180 days or a cited source-set, surface, or relevant configuration change; missing provenance is stale. Recheck before reuse.
- **Framing:** default to 16:9 (4:3 for narrow, tall content). Crop distracting chrome below about 20%, never identity, legends or units; avoid unreadable full-page images.
- **Data validity:** reject malformed, test or scan data; NEVER seed or write. Authentic empty/sign-in states may orient if captioned as such; they don't prove completed workflows.
- **Publication:** copy only a fresh, safe public asset to `<documentation-root>/<chapter>/assets/`; keep provenance in `_evidence`. NEVER publish internal or unsafe assets. Reuse a chapter copy by relative path, never duplicate it. Embed a standalone image followed by one italic caption (raw `<figure>` markup is not portable):

```markdown
![Concise description of the visible state, at most 125 characters](./assets/{component}-{surface}-{date}.png)

*[{Object name}]({address}) {short description of the state shown}.*
```

- **Caption:** follow the shared [Figures](../../../.copilot/context/10.20-app-documentation/10.40-documentation-authoring-criteria.md#-figures) rule: link the object at its deepest safe supported address, never invent one; provenance stays in the sidecar.

Fill a slot only with recorded evidence; otherwise record a dated gap for the author's captioned placeholder.

## When capture fails

Blocked/unreachable → record attempts and cause; retain useful partial observations with limits and release the reservation. Missing provenance, a wrong target or user interference never qualifies. NEVER invent a capture or borrow another repository/environment's image.

## References

- **📖** `10.70-evidence-access-policy.md` — access rules, sensitive classification, provenance
- **📖** `10.80-evidence-dossier-schema.md` — record and gap shape
- **📖** `10.30-discovery-model.md` — the capability matrix; `10.75-evidence-acquisition.md` — reservations

<!--
skill_metadata:
  version: "1.1.0"
  last_updated: "2026-12-17"
  document_id: "575f7ee6-23dc-4fda-8e7c-2447f080952d"
-->
