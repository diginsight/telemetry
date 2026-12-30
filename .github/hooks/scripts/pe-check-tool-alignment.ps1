<#
.SYNOPSIS
    PE tool alignment checker — verifies agent and prompt tool portability and mode alignment.

.DESCRIPTION
    Reads agent and prompt files and validates that:
    - Artifacts with `agent: plan` do NOT include write, execute, or delegation tools
    - Artifacts with `agent: agent` include at least one action tool (warning only)
    - Tool count is within 3-7 range
    - Tool declarations containing only host-specific ids produce a portability warning

    Write tools: create_file, replace_string_in_file, multi_replace_string_in_file,
                 run_in_terminal, edit_notebook_file, run_notebook_cell

    Tool-set aliases are recognised case-insensitively. `edit`, `execute`, and `agent`, plus
    namespaced tools under them, require agent mode. An alias grants a tool family, so a
    declaration containing one meets the minimum count by itself; the maximum still applies
    to declared entries (10.50-system-parameters.md -> Agent Boundaries).

.PARAMETER WorkspaceRoot
    Root of the workspace. Defaults to 3 levels up from script location.

.OUTPUTS
    Array of PSCustomObject with: file, artifact, mode, issue, severity

.NOTES
    Version: 1.2.0
    Last updated: 2026-10-10
    Change: Emit ERROR for missing or empty agent/prompt tools declarations before
            portability, mode-alignment, and count checks.
#>
param(
    [string]$WorkspaceRoot
)

if (-not $WorkspaceRoot) {
    $WorkspaceRoot = Resolve-Path (Join-Path $PSScriptRoot (Join-Path ".." (Join-Path ".." "..")))
}

$writeTools = @(
    "create_file"
    "replace_string_in_file"
    "multi_replace_string_in_file"
    "run_in_terminal"
    "edit_notebook_file"
    "run_notebook_cell"
)

# Cross-platform tool-set aliases with their compatible spellings. Platforms ignore tool names they
# do not recognise, so agents increasingly declare these instead of one platform's tool ids.
$actionAliases = @("edit", "multiedit", "write", "notebookedit", "execute", "shell", "bash", "powershell", "agent", "task", "runsubagent")
$portableAliases = @("read", "search", "edit", "execute", "agent", "web")

function Test-AgentModeTool {
    param([string]$Tool)
    if ($Tool -in $writeTools) { return $true }
    # A namespaced tool (`edit/editFiles`) belongs to the family named by its prefix.
    return (($Tool -split '/', 2)[0]) -in $actionAliases
}

$violations = @()

function Get-ModeAndTools {
    param([string]$FilePath)

    $content = Get-Content -Path $FilePath -Encoding UTF8 -ErrorAction SilentlyContinue
    if (-not $content) { return $null }

    $mode = $null
    $tools = @()
    $toolsDeclared = $false
    $inFrontmatter = $false
    $inTools = $false

    foreach ($line in $content) {
        if ($line -match '^\s*---\s*$') {
            if ($inFrontmatter) { break }
            $inFrontmatter = $true
            continue
        }
        if (-not $inFrontmatter) { continue }

        # Tools array handling
        if ($inTools) {
            if ($line -match "^\s*-\s+'([^']+)'") {
                $tools += $Matches[1]
                continue
            }
            elseif ($line -match '^\s*-\s+"([^"]+)"') {
                $tools += $Matches[1]
                continue
            }
            elseif ($line -match '^\s*-\s+(\S+)') {
                $tools += $Matches[1]
                continue
            }
            else {
                $inTools = $false
            }
        }

        if ($line -match '^agent:\s*(\S+)') {
            $mode = $Matches[1].Trim("'").Trim('"')
        }
        elseif ($line -match '^tools:\s*$') {
            $toolsDeclared = $true
            $inTools = $true
        }
        elseif ($line -match "^tools:\s*\[(.*)\]") {
            $toolsDeclared = $true
            $inner = $Matches[1]
            foreach ($t in ($inner -split ',')) {
                $t = $t.Trim().Trim("'").Trim('"')
                if ($t) { $tools += $t }
            }
        }
    }

    return @{ mode = $mode; tools = $tools; toolsDeclared = $toolsDeclared }
}

function Test-ArtifactTools {
    param(
        [System.IO.FileInfo]$File,
        [string]$RelativePath,
        [string]$ArtifactType
    )

    $data = Get-ModeAndTools -FilePath $File.FullName

    if (-not $data -or -not $data.toolsDeclared) {
        $script:violations += [PSCustomObject]@{
            file     = $RelativePath
            artifact = $ArtifactType
            mode     = if ($data) { $data.mode } else { $null }
            issue    = "Missing tools declaration"
            severity = "ERROR"
        }
        return
    }

    $mode = $data.mode
    $tools = $data.tools

    if ($tools.Count -eq 0) {
        $script:violations += [PSCustomObject]@{
            file     = $RelativePath
            artifact = $ArtifactType
            mode     = $mode
            issue    = "Tools declaration is empty"
            severity = "ERROR"
        }
        return
    }

    if (-not $mode) { return }

    # A portable declaration includes at least one cross-host alias. Host-specific ids such as
    # grep/glob may accompany an alias, but a host-only declaration can resolve to no tools elsewhere.
    if ($tools.Count -gt 0) {
        $declaresPortableAlias = @($tools | Where-Object {
                $_ -notmatch '/' -and $_.ToLowerInvariant() -in $portableAliases
            }).Count -gt 0
        if (-not $declaresPortableAlias) {
            $script:violations += [PSCustomObject]@{
                file     = $RelativePath
                artifact = $ArtifactType
                mode     = $mode
                issue    = "Tool declaration uses only host-specific ids; add a cross-host alias (read, search, edit, execute, agent, or web)"
                severity = "WARN"
            }
        }
    }

    # Check: plan mode must not write, execute, or delegate.
    if ($mode -eq "plan") {
        $foundActionTools = $tools | Where-Object { Test-AgentModeTool $_ }
        if ($foundActionTools) {
            $script:violations += [PSCustomObject]@{
                file     = $RelativePath
                artifact = $ArtifactType
                mode     = $mode
                issue    = "Plan-mode $ArtifactType has agent-mode tool(s): $($foundActionTools -join ', ')"
                severity = "ERROR"
            }
        }
    }

    # Check: agent mode should have at least one write, execute, or delegation tool (warning).
    if ($mode -eq "agent") {
        $foundActionTools = $tools | Where-Object { Test-AgentModeTool $_ }
        if (-not $foundActionTools -or $foundActionTools.Count -eq 0) {
            $script:violations += [PSCustomObject]@{
                file     = $RelativePath
                artifact = $ArtifactType
                mode     = $mode
                issue    = "Agent-mode $ArtifactType has no write, execute, or delegation tools — consider using plan mode instead"
                severity = "WARN"
            }
        }
    }

    # Check: tool count within 3-7 range
    if ($tools.Count -gt 0) {
        $declaresAlias = @($tools | Where-Object {
                $_ -notmatch '/' -and $_.ToLowerInvariant() -in $portableAliases
            }).Count -gt 0
        if ($tools.Count -lt 3 -and -not $declaresAlias) {
            $script:violations += [PSCustomObject]@{
                file     = $RelativePath
                artifact = $ArtifactType
                mode     = $mode
                issue    = "Tool count ($($tools.Count)) below minimum of 3"
                severity = "WARN"
            }
        }
        elseif ($tools.Count -gt 7) {
            $script:violations += [PSCustomObject]@{
                file     = $RelativePath
                artifact = $ArtifactType
                mode     = $mode
                issue    = "Tool count ($($tools.Count)) exceeds maximum of 7"
                severity = "ERROR"
            }
        }
    }
}

$scanSets = @(
    @{ Directory = ".github/agents"; Filter = "*.agent.md"; Type = "agent" }
    @{ Directory = ".github/prompts"; Filter = "*.prompt.md"; Type = "prompt" }
)

foreach ($scanSet in $scanSets) {
    $artifactDir = Join-Path $WorkspaceRoot $scanSet.Directory
    if (-not (Test-Path $artifactDir)) { continue }

    Get-ChildItem -Path $artifactDir -Filter $scanSet.Filter -Recurse |
        Where-Object { $_.FullName -notmatch '[/\\]old[/\\]' } |
        ForEach-Object {
            $relativePath = $scanSet.Directory + "/" + ($_.FullName.Substring($artifactDir.Length + 1) -replace '\\', '/')
            Test-ArtifactTools -File $_ -RelativePath $relativePath -ArtifactType $scanSet.Type
        }
}

return $violations
