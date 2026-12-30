# Procedure — API explorer

**Owning investigator**: `10.20-app-documentation internal-code-investigator`
**Bound by**: `.copilot/context/10.20-app-documentation/10.70-evidence-access-policy.md`

## Precondition

The capability matrix in `the documentation root/_evidence/_discovery.md` records an **API explorer** surface as present. If it does not, record the absence and STOP.

A source-declared local explorer need not already be running. Use the [application procedure's local preparation](application-ui.md#discover-the-address-and-the-start-method) under the access policy, then return here; stop only the process this capture started. Never enable a disabled explorer or wait for Validation.

## Discover the address

Resolve the explorer URL from repository evidence only:

| Source | Yields |
|---|---|
| Launch or run profiles | the local base address and launch path |
| Deployment descriptors | the hosted base address per environment |
| Pipeline definitions, deployment scripts and templates | the environments deployed to and their base addresses |
| Environment dossiers (`_evidence/{component-id}/environment.md` and its `.internal.md`) | provisioned environments and their hostnames |
| Composition root | whether the explorer is registered, and under which route |
| Settings and overrides | whether it is enabled in this environment |

NEVER guess a conventional explorer path. NEVER reuse an address from another repository. Prefer an available lower (non-production) environment.

If the explorer is registered but disabled in every reachable environment, record a gap — do NOT enable it.

## Capture

Before each screenshot, apply the shared [framing, data-validity, freshness, and publication rules](../SKILL.md#asset-and-figure-standards); publish only safe captures classified public.

1. Open an **independent, undocked, visible** browser window at the discovered address.
2. Wait for the operation list to finish rendering before capturing.
3. Capture the **operation index** — the full list of operation groups and operations.
4. For each API unit (controller), expand its operation group and capture it; this fills the `api-explorer` capture slot on that unit's API-unit page, recording environment and date in the slot.
5. For each operation the investigation needs, expand it and capture its request and response shapes.
6. Where the explorer exposes the raw description document, capture it as text rather than as an image — text is diffable and a screenshot is not.

## Read-only boundary

- You MAY execute an explicitly permitted read-only operation ONLY in a lower environment; idempotency alone doesn't make a write safe.
- You MUST NEVER execute an operation with side effects, in any environment.
- You MUST NEVER submit real credentials, tokens or personal data into a try-it form.

## Classify

| Content | Classification |
|---|---|
| Operation names, shapes, status codes | public |
| A live host, tenant identifier or internal route | internal |
| An authorisation header, key or token visible in the UI | internal — and re-capture without it |

Recapture rather than redact in an image editor. An edited screenshot is no longer evidence.

## Stamp and record

Write the sibling `.provenance.yml` with `surface: api-explorer`, then add records to `_evidence/{component-id}/code.md` — one per operation established, each citing the asset path in `where` and `kind: capture`.

## Declared capture

When no approved running explorer is reachable, the build or an existing test fixture may still generate the API description without starting a host or changing source. Under the access policy's local preparation envelope, render that document in a visible explorer with browser network access disabled. The result is a **declared capture**: it shows declared operations and shapes, never deployed availability, authorization or responses.

- **Provenance:** `evidence: declared`; `environment` names the generator and states that no host served it; `source` and `revision` identify the generator.
- **Caption:** `*{Subject}, declared contract rendered from [{generator}]({address}) on {YYYY-MM-DD}; not a deployed surface.*` Link a documented hosted explorer in a separate sentence, never as the capture's source.
- **Lifetime:** recapture when the contract source changes; an approved running capture replaces it. It fills only the slot whose content it shows and never closes a deployed-behavior gap.

## On failure

Unreachable, unauthenticated or disabled → record a gap in `code.md` stating the address discovered, what was attempted and what blocked it. When no environment is reachable, each affected slot keeps a dated `capture-gap` marker unless a [declared capture](#declared-capture) fills it — NEVER a fabricated or borrowed capture.
