<#
.SYNOPSIS
    Asserts that every instance-carrying context band declares a reconstruction contract.

.DESCRIPTION
    The bands under .copilot/context/ hold models, not instances. Each model must declare how its
    instances come into existence, so that a repository receiving this layer can rebuild them.

    This gate checks seven things:

      1. Every model band carries a `contract:` frontmatter block.
      2. Each contract declares produces / from / lands_in / derivability / absent.
      3. `derivability` is one of derived | seeded | accreted.
      4. A contract naming `seeded` facts also says what happens when they are absent.
      5. Every `lands_in` entry names a role from the closed vocabulary - not prose.
      6. Every role named resolves to exactly one owner in the always-injected instructions.
      7. Every seeded fact names its resolution class: owner-only, derive-and-record or default-and-record.

    Checks 4, 6 and 7 are the ones that matter.

    Check 4: a seeded fact with no absent-branch is a fact that will resolve to a silent default the
    first time a bootstrap run meets a repository that does not declare it - which is the failure
    this whole layer exists to prevent.

    Check 6: a contract whose output lands "in the documentation root" is only actionable if
    something declares where that is. A role with no owner, or two owners, sends generated output
    somewhere nothing looks for it - and a tree nobody reads reports coverage that nobody has.

    Check 7: a seeded fact with no class leaves a run two bad choices - stop on an input it could
    have decided, or default one it must not.

.PARAMETER WorkspaceRoot
    Repository root. Defaults to the root declared in authoring-config.yml.

.PARAMETER FailOnViolation
    Exit 1 when any band fails.
#>
param(
    [string]$WorkspaceRoot,
    [switch]$FailOnViolation
)

if (-not $WorkspaceRoot) {
    $WorkspaceRoot = $null
}

. (Join-Path $PSScriptRoot 'pe-repository-metadata.ps1')
$repository = Get-RepositoryMetadata -WorkspaceRoot $WorkspaceRoot
$WorkspaceRoot = $repository.Root
$modelBands = @($repository.GuidancePaths.band_contracts)
$required = @('produces', 'from', 'lands_in', 'derivability', 'absent')
$validDerivability = @('derived', 'seeded', 'accreted')

# Closed role vocabulary. A contract may only land its output in one of these.
$validRoles = @('documentation-root', 'binding-root', 'work-item-root')

# Resolve each role to its declared owner in the always-injected instructions.
# The declaration is the "Where knowledge lives" table; a role is owned when it appears there
# exactly once with a value.
$instructions = Join-Path $WorkspaceRoot 'AGENTS.md'
if (-not (Test-Path -LiteralPath $instructions)) {
    $instructions = Join-Path $WorkspaceRoot '.github\copilot-instructions.md'
}
$roleOwners = @{}
if (Test-Path $instructions) {
    $instrTxt = [System.IO.File]::ReadAllText($instructions)
    foreach ($role in $validRoles) {
        # documentation-root -> "Documentation root"; work-item-root -> "Work-item root".
        # The declaration may hyphenate or space any separator, so match either at every position.
        $label = ($role.Split('-') | ForEach-Object { [regex]::Escape($_) }) -join '[- ]'
        $rx = [regex]::new('(?m)^\|\s*\*{0,2}' + $label + '\*{0,2}\s*\|\s*([^|]+?)\s*\|', 'IgnoreCase')
        $ms = $rx.Matches($instrTxt)
        # Trim and drop empties: a declared-but-blank cell is NOT a declaration. Without this an
        # emptied table cell reads as owned, because the capture can match a single space.
        $roleOwners[$role] = @($ms | ForEach-Object { $_.Groups[1].Value.Trim() } | Where-Object { $_ -ne '' })
    }
}

# The seed register is where a seeded fact is actually resolved. Resolved from the binding root
# declared above, so this script holds no repository path of its own.
$seedRegisterTxt = $null
$bindingOwner = @($roleOwners['binding-root'])
if ($bindingOwner.Count -eq 1) {
    $bindingPath = ([regex]::Match($bindingOwner[0], '`([^`]+)`')).Groups[1].Value
    if ($bindingPath) {
        $reg = Join-Path $WorkspaceRoot ($bindingPath -replace '/', '\')
        $regFile = Get-ChildItem $reg -File -Filter '*seed-register*.md' -ErrorAction SilentlyContinue | Select-Object -First 1
        if ($regFile) { $seedRegisterTxt = [System.IO.File]::ReadAllText($regFile.FullName) }
    }
}

$violations = @()
$checked = 0

foreach ($bandPath in $modelBands) {
    $band = Split-Path -Leaf ($bandPath -replace '/', '\')
    $dir = Join-Path $WorkspaceRoot $bandPath
    if (-not (Test-Path $dir)) {
        $violations += [pscustomobject]@{ band = $band; issue = 'band is absent' }
        continue
    }

    $models = @(Get-ChildItem $dir -File -Filter '*-model.md' -ErrorAction SilentlyContinue)
    if ($models.Count -eq 0) {
        $violations += [pscustomobject]@{ band = $band; issue = 'no *-model.md file' }
        continue
    }

    foreach ($m in $models) {
        $checked++
        $txt = [System.IO.File]::ReadAllText($m.FullName)

        $fmMatch = [regex]::Match($txt, '(?s)\A---\r?\n(.*?)\r?\n---')
        if (-not $fmMatch.Success) {
            $violations += [pscustomobject]@{ band = $band; issue = "$($m.Name): no frontmatter" }
            continue
        }
        $fm = $fmMatch.Groups[1].Value

        if ($fm -notmatch '(?m)^contract:') {
            $violations += [pscustomobject]@{ band = $band; issue = "$($m.Name): no contract: block" }
            continue
        }

        foreach ($key in $required) {
            if ($fm -notmatch ('(?m)^\s+' + [regex]::Escape($key) + '\s*:')) {
                $violations += [pscustomobject]@{ band = $band; issue = "$($m.Name): contract missing '$key'" }
            }
        }

        $dm = [regex]::Match($fm, '(?m)^\s+derivability\s*:\s*"?([a-z]+)"?')
        if ($dm.Success -and ($validDerivability -notcontains $dm.Groups[1].Value)) {
            $violations += [pscustomobject]@{ band = $band; issue = "$($m.Name): derivability '$($dm.Groups[1].Value)' not in $($validDerivability -join '|')" }
        }

        # The check that carries the weight.
        if ($fm -match '(?m)^\s+seeded\s*:' -and $fm -notmatch '(?m)^\s+absent\s*:') {
            $violations += [pscustomobject]@{ band = $band; issue = "$($m.Name): declares seeded facts but no 'absent' branch - a seeded fact with no absent-branch resolves to a silent default" }
        }

        # lands_in must name roles from the closed vocabulary, and each must resolve to one owner.
        $roleMatches = [regex]::Matches($fm, '(?m)^\s+-\s+role\s*:\s*"?([a-z-]+)"?')
        if ($roleMatches.Count -eq 0) {
            $violations += [pscustomobject]@{ band = $band; issue = "$($m.Name): lands_in names no role - it must use the closed vocabulary ($($validRoles -join ', ')), not prose" }
        }
        foreach ($rm in $roleMatches) {
            $role = $rm.Groups[1].Value
            if ($validRoles -notcontains $role) {
                $violations += [pscustomobject]@{ band = $band; issue = "$($m.Name): role '$role' is not in the closed vocabulary ($($validRoles -join ', '))" }
                continue
            }
            $owners = @($roleOwners[$role])
            if ($owners.Count -eq 0) {
                $violations += [pscustomobject]@{ band = $band; issue = "$($m.Name): role '$role' has NO owner declared in the root instructions - generated output would land nowhere" }
            }
            elseif ($owners.Count -gt 1) {
                $violations += [pscustomobject]@{ band = $band; issue = "$($m.Name): role '$role' has $($owners.Count) owners declared - ambiguous destination" }
            }
        }

        # Every seeded fact a contract declares must appear in the seed register. A seed nobody
        # resolves is a seed that acquires a default - found by the first bootstrap dry-run, which
        # caught three contracts declaring seeds the register did not carry.
        #
        # Matching is on the entry's readable id, never on its wording: the contract and the register
        # describe the same fact from different angles and will always phrase it differently, so a
        # word-similarity match produces false positives the moment either is edited.
        if ($seedRegisterTxt) {
            # capture only the seeded: block - stop at the next key at the same indent
            $seedBlock = [regex]::Match($fm, '(?ms)^(?<i>\s+)seeded\s*:\s*\r?\n(?<body>(?:\k<i>\s+-\s+[^\r\n]*\r?\n?)+)')
            if ($seedBlock.Success) {
                foreach ($sm in [regex]::Matches($seedBlock.Groups['body'].Value, '(?m)^\s+-\s+"(?<id>[a-z][a-z0-9-]*)\s*:')) {
                    $seedId = $sm.Groups['id'].Value
                    if ($seedRegisterTxt -notmatch ('(?i)' + [regex]::Escape($seedId))) {
                        $violations += [pscustomobject]@{ band = $band; issue = "$($m.Name): seeded fact '$seedId' is not carried by the seed register - it would never be resolved or recorded" }
                    }
                }
                # an entry with no id cannot be cross-checked at all
                foreach ($sm in [regex]::Matches($seedBlock.Groups['body'].Value, '(?m)^\s+-\s+"(?![a-z][a-z0-9-]*\s*:)[^"]*"')) {
                    $violations += [pscustomobject]@{ band = $band; issue = "$($m.Name): a seeded entry has no readable id prefix - it cannot be cross-checked against the seed register" }
                }
            }
        }
        elseif ($fm -match '(?m)^\s+seeded\s*:') {
            # A check that quietly does nothing when its input is missing is worse than no check:
            # it reports success. If a contract declares seeds and the register cannot be resolved,
            # say so rather than skipping.
            $violations += [pscustomobject]@{ band = $band; issue = "$($m.Name): declares seeded facts but the seed register could not be resolved - the cross-check did NOT run" }
        }

        # Check 7: every seeded fact names its resolution class, so a run knows whether to decide
        # and record it or to hold only the operations it gates.
        $classBlock = [regex]::Match($fm, '(?ms)^(?<i>\s+)seeded\s*:\s*\r?\n(?<body>(?:\k<i>\s+-\s+[^\r\n]*\r?\n?)+)')
        if ($classBlock.Success) {
            foreach ($entry in [regex]::Matches($classBlock.Groups['body'].Value, '(?m)^\s+-\s+"[^\r\n]*')) {
                if ($entry.Value -notmatch '^\s+-\s+"[a-z][a-z0-9-]*\s*:\s*\[(owner-only|derive-and-record|default-and-record)(;[^\]]+)?\]') {
                    $violations += [pscustomobject]@{ band = $band; issue = "$($m.Name): a seeded entry names no resolution class (owner-only, derive-and-record or default-and-record) - a run can't tell whether to decide it or hold" }
                }
            }
        }
    }
}

Write-Output 'Context band contract gate'
Write-Output ('Models checked: {0}   Violations: {1}' -f $checked, $violations.Count)
if ($violations.Count -gt 0) {
    Write-Output ''
    foreach ($v in $violations) { Write-Output ('  [{0}] {1}' -f $v.band, $v.issue) }
    if ($FailOnViolation) { exit 1 }
}
else {
    Write-Output 'All model bands declare a complete reconstruction contract.'
}

# script_metadata:
#   document_id: "5ca77eec-4f67-45e8-b754-a280148edfc4"
