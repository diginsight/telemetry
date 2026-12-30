<#
.SYNOPSIS
    PE YAML frontmatter validation — checks required fields per artifact type.

.DESCRIPTION
    Validates YAML frontmatter in PE artifacts against required field rules:
    - Context files: title and description in top YAML; version and last_updated
      in bottom context_metadata
    - Instruction files: description, applyTo, version, and last_updated in top YAML
    - Agent files: description, agent (mode), and non-empty tools
    - Prompt files: description, agent (mode), and non-empty tools
    - Skill files: description

    Also validates field formats:
    - version: semver pattern (N.N.N)
    - last_updated: ISO date (YYYY-MM-DD)
    - agent: must be 'plan' or 'agent'
    - tools: must be a non-empty array (agents and prompts)

.PARAMETER WorkspaceRoot
    Root of the workspace. Defaults to the root declared in authoring-config.yml.

.OUTPUTS
    Array of PSCustomObject with: file, field, issue, severity

.NOTES
    Version: 1.1.3
    Last updated: 2026-10-10
    Change: Read context tracking fields from bottom context_metadata, validate
            instruction tracking in top YAML, and reject missing or empty tools
            for agents and prompts while preserving existing checks.
#>
param(
    [string]$WorkspaceRoot
)

. (Join-Path $PSScriptRoot 'pe-repository-metadata.ps1')
$repository = Get-RepositoryMetadata -WorkspaceRoot $WorkspaceRoot
$WorkspaceRoot = $repository.Root

$violations = @()

function Get-RepositoryRelativePath {
    param([string]$FilePath, [string]$Root)

    $rootPath = [System.IO.Path]::GetFullPath($Root).TrimEnd(
        [System.IO.Path]::DirectorySeparatorChar,
        [System.IO.Path]::AltDirectorySeparatorChar
    )
    $fullPath = [System.IO.Path]::GetFullPath($FilePath)
    $prefix = $rootPath + [System.IO.Path]::DirectorySeparatorChar
    if (-not $fullPath.StartsWith($prefix, [System.StringComparison]::OrdinalIgnoreCase)) {
        throw "File is outside the configured repository root: $FilePath"
    }
    return $fullPath.Substring($prefix.Length) -replace '\\', '/'
}

function Get-YamlFrontmatter {
    param([string]$FilePath)

    $content = Get-Content -Path $FilePath -TotalCount 40 -Encoding UTF8 -ErrorAction SilentlyContinue
    if (-not $content) { return $null }

    $result = @{}
    $inFrontmatter = $false
    $toolsList = @()
    $inTools = $false

    foreach ($line in $content) {
        if ($line -match '^\s*---\s*$') {
            if ($inFrontmatter) {
                if ($inTools) { $result["tools"] = $toolsList }
                break
            }
            $inFrontmatter = $true
            continue
        }
        if (-not $inFrontmatter) { continue }

        # Tools array (YAML list format) — these are indented under tools:
        if ($inTools) {
            if ($line -match "^\s*-\s+'([^']+)'") {
                $toolsList += $Matches[1]
                continue
            }
            elseif ($line -match '^\s*-\s+"([^"]+)"') {
                $toolsList += $Matches[1]
                continue
            }
            elseif ($line -match '^\s*-\s+(\S+)') {
                $toolsList += $Matches[1]
                continue
            }
            else {
                $inTools = $false
                $result["tools"] = $toolsList
            }
        }

        # Only match top-level (non-indented) key-value pairs
        if ($line -match '^(\w[\w_-]*):\s*(.*)$') {
            $key = $Matches[1]
            $value = $Matches[2].Trim()

            if ($key -eq "tools") {
                # Inline array format: ['tool1', 'tool2']
                if ($value -match "^\[(.*)\]$") {
                    $inner = $Matches[1]
                    $toolsList = @()
                    foreach ($t in ($inner -split ',')) {
                        $t = $t.Trim().Trim("'").Trim('"')
                        if ($t) { $toolsList += $t }
                    }
                    $result["tools"] = $toolsList
                }
                elseif (-not $value -or $value -eq '') {
                    # Multi-line YAML list follows
                    $inTools = $true
                    $toolsList = @()
                }
                else {
                    $result[$key] = $value
                }
            }
            else {
                # Strip quotes
                $value = $value.Trim("'").Trim('"')
                $result[$key] = $value
            }
        }
    }

    if ($inTools) {
        $result["tools"] = $toolsList
    }

    return $result
}

function Get-BottomTrackingMetadata {
    param(
        [string]$FilePath,
        [string]$BlockName
    )

    $content = Get-Content -Path $FilePath -Raw -Encoding UTF8 -ErrorAction SilentlyContinue
    if (-not $content) { return $null }

    $result = @{}
    $escapedBlockName = [regex]::Escape($BlockName)
    $pattern = "(?ms)<!--\s*(?:---\s*)?${escapedBlockName}:\s*(?<body>(?:(?!-->).)*?)(?:\r?\n\s*---)?\s*-->\s*\z"
    $match = [regex]::Match($content, $pattern)
    if (-not $match.Success) { return $result }

    foreach ($line in ($match.Groups["body"].Value -split '\r?\n')) {
        if ($line -match '^\s*(version|last_updated):\s*(.+?)\s*$') {
            $result[$Matches[1]] = $Matches[2].Trim().Trim("'").Trim('"')
        }
    }

    return $result
}

function Test-ArtifactYaml {
    param(
        [string]$FilePath,
        [string]$RelativePath,
        [string]$ArtifactType,
        [string[]]$RequiredFields,
        [hashtable]$FieldValidators,
        [switch]$RequireNonEmptyTools
    )

    $yaml = Get-YamlFrontmatter -FilePath $FilePath
    if (-not $yaml -or $yaml.Count -eq 0) {
        $script:violations += [PSCustomObject]@{
            file     = $RelativePath
            field    = "(frontmatter)"
            issue    = "No YAML frontmatter found"
            severity = "ERROR"
        }
        return
    }

    # Check required fields
    foreach ($field in $RequiredFields) {
        if (-not $yaml.ContainsKey($field) -or -not $yaml[$field]) {
            $script:violations += [PSCustomObject]@{
                file     = $RelativePath
                field    = $field
                issue    = "Required field missing"
                severity = "ERROR"
            }
        }
    }

    if ($RequireNonEmptyTools) {
        if (-not $yaml.ContainsKey("tools")) {
            $script:violations += [PSCustomObject]@{
                file     = $RelativePath
                field    = "tools"
                issue    = "Required field missing"
                severity = "ERROR"
            }
        }
        elseif ($yaml["tools"] -isnot [array] -or $yaml["tools"].Count -eq 0) {
            $script:violations += [PSCustomObject]@{
                file     = $RelativePath
                field    = "tools"
                issue    = "Required tools declaration is empty or is not an array"
                severity = "ERROR"
            }
        }
    }

    # Run field validators
    foreach ($field in $FieldValidators.Keys) {
        if ($yaml.ContainsKey($field) -and $yaml[$field]) {
            $validator = $FieldValidators[$field]
            $result = & $validator $yaml[$field]
            if ($result) {
                $script:violations += [PSCustomObject]@{
                    file     = $RelativePath
                    field    = $field
                    issue    = $result
                    severity = "ERROR"
                }
            }
        }
    }
}

function Test-TrackingMetadata {
    param(
        [string]$FilePath,
        [string]$RelativePath,
        [string]$BlockName
    )

    $metadata = Get-BottomTrackingMetadata -FilePath $FilePath -BlockName $BlockName
    foreach ($field in @("version", "last_updated")) {
        if (-not $metadata -or -not $metadata.ContainsKey($field) -or -not $metadata[$field]) {
            $script:violations += [PSCustomObject]@{
                file     = $RelativePath
                field    = "$BlockName.$field"
                issue    = "Required tracking field missing from bottom $BlockName"
                severity = "ERROR"
            }
            continue
        }

        $validator = if ($field -eq "version") { $versionValidator } else { $dateValidator }
        $result = & $validator $metadata[$field]
        if ($result) {
            $script:violations += [PSCustomObject]@{
                file     = $RelativePath
                field    = "$BlockName.$field"
                issue    = $result
                severity = "ERROR"
            }
        }
    }
}

# --- Validators ---
$versionValidator = {
    param($value)
    if ($value -notmatch '^\d+\.\d+\.\d+$') {
        return "Invalid semver format: '$value' (expected N.N.N)"
    }
}

$dateValidator = {
    param($value)
    if ($value -notmatch '^\d{4}-\d{2}-\d{2}$') {
        return "Invalid date format: '$value' (expected YYYY-MM-DD)"
    }
    try {
        [datetime]::ParseExact($value, "yyyy-MM-dd", $null) | Out-Null
    }
    catch {
        return "Unparseable date: '$value'"
    }
}

$modeValidator = {
    param($value)
    if ($value -notin @("plan", "agent")) {
        return "Invalid agent mode: '$value' (must be 'plan' or 'agent')"
    }
}

# --- Scan context files ---
$contextDir = Join-Path $WorkspaceRoot $repository.Roots.context
$structureIndex = Join-Path $WorkspaceRoot $repository.GuidancePaths.context_structure_index
if (Test-Path $contextDir) {
    Get-ChildItem -Path $contextDir -Filter "*.md" -Recurse | Where-Object {
        -not $_.FullName.Equals($structureIndex, [System.StringComparison]::OrdinalIgnoreCase)
    } | ForEach-Object {
        $rel = Get-RepositoryRelativePath -FilePath $_.FullName -Root $WorkspaceRoot
        Test-ArtifactYaml -FilePath $_.FullName -RelativePath $rel `
            -ArtifactType "context" `
            -RequiredFields @("title", "description") `
            -FieldValidators @{}
        Test-TrackingMetadata -FilePath $_.FullName -RelativePath $rel -BlockName "context_metadata"
    }
}

# --- Scan instruction files ---
$instrDir = Join-Path $WorkspaceRoot $repository.Roots.instructions
if (Test-Path $instrDir) {
    Get-ChildItem -Path $instrDir -Filter "*.instructions.md" | ForEach-Object {
        $rel = Get-RepositoryRelativePath -FilePath $_.FullName -Root $WorkspaceRoot
        Test-ArtifactYaml -FilePath $_.FullName -RelativePath $rel `
            -ArtifactType "instruction" `
            -RequiredFields @("description", "applyTo", "version", "last_updated") `
            -FieldValidators @{
                "version"      = $versionValidator
                "last_updated" = $dateValidator
            }
    }
}

# --- Scan agent files ---
$agentDir = Join-Path $WorkspaceRoot $repository.Roots.agents
if (Test-Path $agentDir) {
    Get-ChildItem -Path $agentDir -Filter "*.agent.md" -Recurse | ForEach-Object {
        $rel = Get-RepositoryRelativePath -FilePath $_.FullName -Root $WorkspaceRoot
        Test-ArtifactYaml -FilePath $_.FullName -RelativePath $rel `
            -ArtifactType "agent" `
            -RequiredFields @("description", "agent") `
            -FieldValidators @{
                "agent" = $modeValidator
            } `
            -RequireNonEmptyTools
    }
}

# --- Scan prompt files ---
$promptDir = Join-Path $WorkspaceRoot $repository.Roots.prompts
if (Test-Path $promptDir) {
    Get-ChildItem -Path $promptDir -Filter "*.prompt.md" -Recurse | Where-Object { $_.FullName -notmatch '[/\\]old[/\\]' } | ForEach-Object {
        $rel = Get-RepositoryRelativePath -FilePath $_.FullName -Root $WorkspaceRoot
        Test-ArtifactYaml -FilePath $_.FullName -RelativePath $rel `
            -ArtifactType "prompt" `
            -RequiredFields @("description", "agent") `
            -FieldValidators @{
                "agent" = $modeValidator
            } `
            -RequireNonEmptyTools
    }
}

# --- Scan skill files ---
$skillDir = Join-Path $WorkspaceRoot $repository.Roots.skills
if (Test-Path $skillDir) {
    Get-ChildItem -Path $skillDir -Filter "SKILL.md" -Recurse | ForEach-Object {
        $rel = Get-RepositoryRelativePath -FilePath $_.FullName -Root $WorkspaceRoot
        Test-ArtifactYaml -FilePath $_.FullName -RelativePath $rel `
            -ArtifactType "skill" `
            -RequiredFields @("description") `
            -FieldValidators @{}
    }
}

return $violations
