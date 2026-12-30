---
title: "Document audit history"
description: "Find a document's identity-paired audit history and recover interrupted metadata operations without loading history as guidance."
publish: false
---
# Document audit history

This folder holds per-document audit companions, not executable guidance or published articles.
Keep the stable identity and operational metadata in the source document; keep accumulated history
here. Don't add companions to navigation, discovery roots, or routine context loads.

## 🔎 Find a companion

Run from the repository root:

```powershell
python scripts\pe\doc_metadata.py lookup .github\instructions\metadata-files.instructions.md
python scripts\pe\doc_metadata.py check
```

The lookup accepts a source path or its lowercase UUID version 4 identity. It reports the source,
identity, and companion, and fails explicitly for missing or ambiguous pairs.

The mirror removes the leading dot from the source's first directory and replaces the final
`.md` with `.metadata.md` (or appends `.metadata.md` for another extension). For example,
`.github/agents/example.agent.md` maps to `.metadata/github/agents/example.agent.metadata.md`.
Never store that path in the source: identity establishes continuity, while the path is derived.

## 🛠️ Maintain and recover pairs

```powershell
python scripts\pe\doc_metadata.py reconcile --manifest
python scripts\pe\doc_metadata.py reconcile --apply
python scripts\pe\doc_metadata.py new .github\agents\new.agent.md
python scripts\pe\doc_metadata.py new .github\agents\intentional-copy.agent.md --fork-from <original-identity>
```

The Stop hook diagnoses pairing drift without mutating files. Explicit reconciliation repairs
unambiguous pairs under a writer lock, revalidates inputs, and uses durable replacement writes.
Duplicate identities, orphans, occupied targets, and paths outside the repository are never
silently adopted or deleted. Forking is explicit and records ancestry without moving original history.

The helper stores its lock, known-pair catalog, and pending transaction in Git's administrative
directory (`git rev-parse --git-path doc-metadata`), outside guidance. A missing hook doesn't remove
the explicit check or repair path. The catalog detects disappearance of both members only after
the pair has been baselined by an apply operation; it cannot reconstruct unknown deleted history.

After an interruption, run explicit reconciliation again. Recovery proceeds only if every file
matches a recorded transaction state and guarded sources are unchanged. If it reports concurrent
mutation, retain the journal and both histories, resolve the exact reported paths, then retry.
Never delete a journal to force progress. A lock left by a terminated process requires verifying
the recorded process owner has stopped before removing that specific lock.

## 📚 References

- **[Metadata companion rules](../.github/instructions/metadata-files.instructions.md)** 📘
  [Official repository source]—Identity, structure, and preservation requirements.
- **[Metadata helper](../scripts/pe/doc_metadata.py)** 📘 [Official repository source]—Explicit checks,
  lookup, journal recovery, and reviewed-manifest relocation.
