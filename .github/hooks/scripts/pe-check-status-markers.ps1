<#
.SYNOPSIS
    Detects Markdown checkbox syntax where repository status suffixes are required.

.DESCRIPTION
    Plan files never use checkbox status. Work-item analyses and issue records use
    suffix markers in executed-work sections, such as `(✅ done)` and `(🟡 todo)`.
    Reader-facing tutorials and procedures remain outside this check.

    Work-item records are recognised by the `.analysis.md` suffix or by location under the
    repository's work-item root. That root is a repository fact, so it is read from the
    "Where knowledge lives" table in .github/copilot-instructions.md rather than held here.

.PARAMETER Path
    Files or directories to check. Defaults to the workspace root.

.PARAMETER SinceMinutes
    Only examine files modified within this many minutes.

.PARAMETER AsHookResponse
    Emit hook protocol JSON instead of human-readable findings.
#>
param(
    [string[]]$Path,
    [int]$SinceMinutes = 0,
    [switch]$AsHookResponse
)

$ErrorActionPreference = 'Stop'

$workspaceRoot = Split-Path -Parent (Split-Path -Parent (Split-Path -Parent $PSScriptRoot))
if (-not $Path -or $Path.Count -eq 0) {
    $Path = @($workspaceRoot)
}

# Keep the declared work-item root's literal prefix, up to its first placeholder:
# `src/docs/90.00-issues/<YYYYMM>/<work-item>/` -> `src/docs/90.00-issues/`.
$workItemRoot = $null
$instructionsPath = Join-Path $workspaceRoot 'AGENTS.md'
if (-not (Test-Path -LiteralPath $instructionsPath)) {
    $instructionsPath = Join-Path $workspaceRoot '.github\copilot-instructions.md'
}
if (Test-Path -LiteralPath $instructionsPath) {
    $declaration = [regex]::Match(
        [System.IO.File]::ReadAllText($instructionsPath),
        '(?mi)^\|\s*\*{0,2}Work[- ]item root\*{0,2}\s*\|\s*`([^`<]+)')
    if ($declaration.Success) {
        $workItemRoot = (Join-Path $workspaceRoot $declaration.Groups[1].Value.Trim()).Replace('\', '/').TrimEnd('/') + '/'
    }
}
if (-not $workItemRoot -and -not $AsHookResponse) {
    Write-Warning 'No work-item root is declared under "Where knowledge lives"; only *.analysis.md and *.plan.md files are checked.'
}

$candidates = foreach ($itemPath in $Path) {
    if (-not (Test-Path -LiteralPath $itemPath)) { continue }
    if (Test-Path -LiteralPath $itemPath -PathType Leaf) {
        Get-Item -LiteralPath $itemPath
    }
    else {
        Get-ChildItem -LiteralPath $itemPath -Recurse -File -Filter '*.md' -ErrorAction SilentlyContinue
    }
}

if ($SinceMinutes -gt 0) {
    $cutoff = (Get-Date).AddMinutes(-$SinceMinutes)
    $candidates = $candidates | Where-Object { $_.LastWriteTime -ge $cutoff }
}

$executedSectionPattern =
    '(?i)\b(verification|acceptance criteria|resolution|remediation|implementation|fix|follow-up|next actions|recommendations|sign-off)\b'
$checkboxPattern = '^\s*[-*]\s+\[(?: |x|X)\]\s+\S'
$findings = @()

foreach ($file in @($candidates | Sort-Object FullName -Unique)) {
    $normalizedPath = $file.FullName.Replace('\', '/')
    $isPlan = $file.Name.EndsWith('.plan.md', [System.StringComparison]::OrdinalIgnoreCase)
    $isWorkItem = $file.Name.EndsWith('.analysis.md', [System.StringComparison]::OrdinalIgnoreCase) -or
        ($workItemRoot -and $normalizedPath.StartsWith($workItemRoot, [System.StringComparison]::OrdinalIgnoreCase))

    if (-not $isPlan -and -not $isWorkItem) { continue }

    $lines = Get-Content -LiteralPath $file.FullName -Encoding UTF8
    $inFence = $false
    $statusSectionLevel = 0

    for ($index = 0; $index -lt $lines.Count; $index++) {
        $line = $lines[$index]

        if ($line -match '^\s*(```|~~~)') {
            $inFence = -not $inFence
            continue
        }
        if ($inFence) { continue }

        if ($line -match '^(#{1,6})\s+(.+)$') {
            $level = $matches[1].Length
            $heading = $matches[2]
            if ($heading -match $executedSectionPattern) {
                $statusSectionLevel = $level
            }
            elseif ($statusSectionLevel -gt 0 -and $level -le $statusSectionLevel) {
                $statusSectionLevel = 0
            }
        }

        if ($line -match $checkboxPattern -and ($isPlan -or $statusSectionLevel -gt 0)) {
            $findings += [pscustomobject]@{
                file = $file.FullName
                line = $index + 1
                issue = 'Checkbox status is forbidden here; use suffix notation such as (✅ done) or (🟡 todo).'
            }
        }
    }
}

if ($AsHookResponse) {
    $null = [Console]::In.ReadToEnd()
    $response = @{}
    if ($findings.Count -gt 0) {
        $examples = ($findings | Select-Object -First 8 | ForEach-Object {
            "$($_.file):$($_.line)"
        }) -join ', '
        $response.systemMessage =
            "STATUS MARKERS: found $($findings.Count) forbidden Markdown checkbox(es): $examples. " +
            'Replace completed items with `(✅ done)`, pending/in-progress items with `(🟡 todo)`, ' +
            'and deferred follow-ups with `(📌 next steps)`.'
    }
    $response | ConvertTo-Json -Compress
    exit 0
}

$findings
