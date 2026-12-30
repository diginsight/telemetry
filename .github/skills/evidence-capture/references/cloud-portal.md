# Procedure — cloud portal

**Owning investigator**: `10.20-app-documentation internal-environment-investigator`
**Bound by**: `.copilot/context/10.20-app-documentation/10.70-evidence-access-policy.md`

## Precondition

Resolve the cloud surface from discovery and current repository entry points. Confirm the live-read
envelope names the environment, resource kind, data class and read-only operation before reading.
Use existing grants; the envelope never supplies credentials or bypasses host consent. Unknown,
blocked or unauthenticated is a gap, not absence. Record absence only when evidence establishes it.

## Prefer the definition over the portal

Read the infrastructure definition **first**. The portal establishes what is actually provisioned; the definition establishes what is intended. A difference between them is itself a finding worth recording.

Visit the portal only for facts the definition cannot establish: what exists right now, what tier it runs at, and what is configured outside the definition.

## Production-read provenance

Read production only when it is named in the approved live-read envelope. Before reading, record:

```
Source:      [the portal, named generically]
Environment: [production, named as the repository names it]
Reason:      [the fact and why no lower environment can establish it]
Operation:   read-only — [what will be opened]
Observed:    [timestamp]
```

This is a provenance record, not a per-read approval request. A production read outside the
envelope is a gap; record it and continue without reading.

## Capture

Before each screenshot, apply the shared [framing, data-validity, freshness, and publication rules](../SKILL.md#asset-and-figure-standards); publish only safe captures classified public.

1. Open an **independent, undocked, visible** browser window.
2. Capture the **resource inventory** inside the approved scope. Read individual resources only when the envelope covers them and documentation needs them.
3. Capture configuration blades as text where the portal offers a text or template view — text is diffable.
4. Capture scaling, networking and identity settings only where a documentation page or an invariant class needs them.

## Read-only boundary

- You MUST NEVER create, modify, delete, restart, scale, redeploy or rotate anything.
- You MUST NEVER open a secret store's secret value, even when the grant allows it. Record that the reference exists; never the value.
- You MUST NEVER download a certificate, key or connection string.

## Classify for the bound audience

| Content | Classification |
|---|---|
| A logical resource role and its tier | public |
| Resource and resource-group names | follow explicit repository name visibility; otherwise internal |
| Subscription, tenant or account identifiers | internal |
| Hostnames, private endpoints, management URLs | internal |
| Connection strings, keys, certificate material | internal — and never captured at all |

A portal header or breadcrumb often carries forbidden detail. Frame or crop it out while keeping
permitted resource names legible. Never mask names that the binding admits or alter content pixels.
An access-controlled site alone doesn't authorize disclosure; use the access policy and binding.

## Stamp and record

Write sibling provenance with `surface: cloud-portal` and the classification actually established.
Add safe records to `_evidence/{component-id}/environment.md`; sensitive records and assets follow
the internal route. Record date, environment and source; never copy an authentication URL or label
a sign-in screen as resource inventory.

## On failure

No grant, no reachable environment, or a read outside the envelope → record a gap stating what was sought, which environment was attempted and what blocked it.
