# Procedure — application UI

**Owning investigator**: `10.20-app-documentation internal-code-investigator`
**Bound by**: `.copilot/context/10.20-app-documentation/10.70-evidence-access-policy.md`

## Precondition

Resolve the capability matrix and source-declared entry point. Distinguish an absent application from one that exists but isn't running. Startup requires the evidence access policy's local preparation envelope; declared launchability isn't observed availability.

## Discover the address and the start method

Resolve from repository evidence only:

| Source | Yields |
|---|---|
| Launch or run profiles | the start command and, for a served application, the local address |
| Entry points | which executables are startable and which are libraries |
| Settings sources | which configuration the local run will bind |
| Deployment descriptors | the hosted address per environment |

Prefer an authorized **local run** over a deployed environment. Inspect startup effects and dependencies first; build only when needed and permitted, without acquisition. Use the approved host/UI tools and a visible surface the user can watch.

If local startup is blocked, try only an already-authorized available surface, otherwise record the cause for a captioned placeholder. Never wait for a Validation run, create credentials, seed data, stub dependencies or change application configuration to force a capture.

## Capture

Before each screenshot, apply the shared [framing, data-validity, freshness, and publication rules](../SKILL.md#asset-and-figure-standards); publish only safe captures classified public.

1. Open the application on its **own visible surface**, undocked and watchable:
   - a **web** application — an independent browser window at the discovered address
   - a **desktop** application — its own window, started from the discovered launch profile
   - a **terminal** application — a visible foreground console
2. Bring the window to the front and let it settle before capturing — an occluded or still-loading window produces a misleading image.
3. Capture the **entry surface** first, then one asset per distinct state the investigation needs.
4. For a flow, capture each step in order and name the assets in that order.

> 🚨 **NEVER capture from a hidden, embedded or headless surface**, whichever kind it is. A capture nobody could have watched is indistinguishable from one that was described rather than taken, which is the substitution this skill exists to prevent.

**A desktop application has no address.** Where the discovery above yields a launch profile rather than a URL, that is the address — do not treat the absent URL as a missing precondition and stop.
5. Where a screen is data-driven, use representative sample data already available in a read-only environment; NEVER seed data for capture.
6. Capture relevant available states now; label empty, sign-in or error states honestly instead of claiming the intended task succeeded.
7. Stop only processes started for this capture, using their recorded process/session handles; leave pre-existing sessions running.

## Report surfaces

An authorized report in a service or Desktop is a web or desktop surface: navigate and capture it without model definitions. Record the page, filters, slicers and drill context in the caption and add `state:` to the `.provenance.yml`. A report capture proves observed report behavior, not model definitions, gateway, capacity or refresh.

## Schema-tool views and rendered diagrams

**Owning investigator for this section**: `10.20-app-documentation internal-data-investigator`.

- Use a schema designer only when it is exposed **and** an authorized applicable schema exists: inspect, filter, arrange and export. NEVER apply edits, generate or run migrations, or publish changes; a live read must sit inside the live-read envelope, without enumerating servers.
- Otherwise render Mermaid from verified definitions, or a small synthetic fixture labeled as a notation test, in an approved local viewer. Capture the embedded view at normal documentation width and 100% scale; add `tool:` (name and version) and `viewport:` to the `.provenance.yml`.
- Syntax success or a screenshot of source text isn't rendering proof. With no usable renderer, record a rendering gap; never send private schema to an online service.

## Read-only boundary

- You MAY navigate, expand, filter and sort.
- You MUST NEVER submit a form that writes, deletes or triggers a job.
- You MUST NEVER sign in with credentials the user has not already established in the session.

## Classify

| Content | Classification |
|---|---|
| Layout, navigation, labels, empty states | public |
| Real user names, addresses, identifiers or records | internal — recapture against sample data |
| A visible token, session identifier or internal host | internal — recapture |

## Stamp and record

Write the sibling `.provenance.yml` with `surface: application-ui`, then add records to `_evidence/{component-id}/code.md`, each citing the asset path in `where` with `kind: capture` and the environment the capture came from.

## On failure

Cannot start, cannot reach, or blocked by authentication → record a gap stating the start method attempted, the address discovered and what blocked it.
