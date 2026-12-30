<#
.SYNOPSIS
    Deterministic guard against mixed (inconsistent) line endings in edited files.

.DESCRIPTION
    Detects -- and optionally repairs -- files that contain BOTH CRLF and LF line
    terminators. Mixed endings are the defect behind Visual Studio's "Inconsistent
    Line Endings" dialog.

    WHY THE DEFECT IS NOT VISIBLE TO GIT
    A repository that stores LF and checks out CRLF (`text=auto` in .gitattributes plus
    core.autocrlf) normalises CRLF to LF before comparing, so a file with a
    few LF lines among CRLF lines still reports as CLEAN. The damage is invisible
    in the content diff, but not to the editor. This script uses `git status` only
    to select changed and untracked files, then checks their decoded strings.

    HOW THE DAMAGE HAPPENS
    An agent or script appends a block whose terminators differ from the file's
    existing ones -- for example inserting an LF-terminated here-string into a file
    checked out as CRLF. The content is correct; only the terminators disagree.

    Repair rewrites terminators ONLY. The byte content between terminators, the
    encoding, and the BOM are all preserved, so `git hash-object` is unchanged and
    a repair can never alter what the repository stores.

.PARAMETER Path
    Files or directories to check in full. Without this parameter, checks the
    modified and untracked paths reported by `git status`.

.PARAMETER SinceMinutes
    Only examine candidate files modified within this many minutes.

.PARAMETER Incremental
    Hook mode for turn-end runs. Without -Path, checks only the Git-changed and
    untracked files written since the previous incremental run started. The run
    start is recorded in the Git directory, so the scan grows with the files
    edited during the turn rather than with the size of the dirty worktree. The
    first run with no record looks back to the session start named by the hook
    payload's transcript, capped at 60 minutes. The record advances only after
    every found file was repaired, so a failed repair is retried next turn.

.PARAMETER Fix
    Normalise mixed files to the repository convention instead of only reporting.

.PARAMETER Eol
    Target terminator when fixing: Crlf (default, the Windows working-copy
    convention under core.autocrlf) or Lf.

.PARAMETER AsHookResponse
    Emit hook I/O protocol JSON on stdout instead of human-readable text.

.EXAMPLE
    # Report mixed endings in Git's changed and untracked files
    .\pe-check-line-endings.ps1

    # Check and repair every file under src
    .\pe-check-line-endings.ps1 -Path src -Fix

    # Hook companion mode
    echo '{}' | .\pe-check-line-endings.ps1 -Fix -Incremental -AsHookResponse

.NOTES
    Version: 1.1.1
    Last updated: 2026-10-11
    Change: Added -Incremental for the turn-end hook. A fresh-session measurement
            showed the full Git-changed scan took 2.1-3.4 s per turn end with 441
            dirty paths, over the 2-second hook budget. The first-run fallback
            accepts both transcriptPath, which the Copilot CLI host sends, and the
            documented transcript_path.
#>
param(
    [string[]]$Path,
    [int]$SinceMinutes = 0,
    [switch]$Incremental,
    [switch]$Fix,
    [ValidateSet('Crlf', 'Lf')]
    [string]$Eol = 'Crlf',
    [switch]$AsHookResponse
)

$ErrorActionPreference = 'Stop'

$hookInput = $null
if ($AsHookResponse) {
    $hookPayload = [Console]::In.ReadToEnd()
    if (-not [string]::IsNullOrWhiteSpace($hookPayload)) {
        try {
            $hookInput = $hookPayload | ConvertFrom-Json
        }
        catch {
            '{}' | Write-Output
            exit 0
        }

        if ($hookInput.stop_hook_active -eq $true) {
            '{}' | Write-Output
            exit 0
        }
    }
}

# Binary and generated artefacts are excluded: a line-ending concept does not
# apply to them, and rewriting one would corrupt it.
$excludedExtensions = @(
    '.png', '.jpg', '.jpeg', '.gif', '.ico', '.bmp', '.pdf', '.zip', '.gz', '.7z',
    '.woff', '.woff2', '.ttf', '.eot', '.dll', '.exe', '.pdb', '.snk', '.pfx',
    '.cer', '.cer_0', '.p12', '.bin', '.dat', '.dbmdl', '.jfm', '.ldf', '.mdf',
    '.nupkg', '.vsix', '.ico', '.icns'
)
$excludedDirectories = @('\.git\', '\bin\', '\obj\', '\node_modules\', '\.vs\', '\packages\', '\TestResults\')

function Get-DecodedText {
    param([string]$FilePath)

    try {
        $bytes = [System.IO.File]::ReadAllBytes($FilePath)
    }
    catch {
        return $null
    }

    $preambleLength = 0
    [byte[]]$preamble = @()
    if ($bytes.Length -ge 4 -and
        $bytes[0] -eq 0x00 -and $bytes[1] -eq 0x00 -and $bytes[2] -eq 0xFE -and $bytes[3] -eq 0xFF) {
        $encoding = [System.Text.UTF32Encoding]::new($true, $true, $true)
        $preambleLength = 4
    }
    elseif ($bytes.Length -ge 4 -and
        $bytes[0] -eq 0xFF -and $bytes[1] -eq 0xFE -and $bytes[2] -eq 0x00 -and $bytes[3] -eq 0x00) {
        $encoding = [System.Text.UTF32Encoding]::new($false, $true, $true)
        $preambleLength = 4
    }
    elseif ($bytes.Length -ge 3 -and
        $bytes[0] -eq 0xEF -and $bytes[1] -eq 0xBB -and $bytes[2] -eq 0xBF) {
        $encoding = [System.Text.UTF8Encoding]::new($true, $true)
        $preambleLength = 3
    }
    elseif ($bytes.Length -ge 2 -and $bytes[0] -eq 0xFE -and $bytes[1] -eq 0xFF) {
        $encoding = [System.Text.UnicodeEncoding]::new($true, $true, $true)
        $preambleLength = 2
    }
    elseif ($bytes.Length -ge 2 -and $bytes[0] -eq 0xFF -and $bytes[1] -eq 0xFE) {
        $encoding = [System.Text.UnicodeEncoding]::new($false, $true, $true)
        $preambleLength = 2
    }
    else {
        # BOM-less files are repaired only when strict UTF-8 decoding succeeds.
        # Legacy code pages and other ambiguous encodings are skipped unchanged.
        $encoding = [System.Text.UTF8Encoding]::new($false, $true)
    }

    try {
        $text = $encoding.GetString($bytes, $preambleLength, $bytes.Length - $preambleLength)
    }
    catch {
        return $null
    }

    # Embedded NULs indicate binary or an unsupported BOM-less wide encoding.
    if ($text.IndexOf([char]0) -ge 0) {
        return $null
    }

    if ($preambleLength -gt 0) {
        $preamble = [byte[]]$bytes[0..($preambleLength - 1)]
    }

    [pscustomobject]@{
        Text     = $text
        Encoding = $encoding
        Preamble = $preamble
    }
}

function Test-LineEndings {
    param([string]$FilePath)

    $decoded = Get-DecodedText -FilePath $FilePath
    if ($null -eq $decoded) { return $null }
    $text = $decoded.Text

    $crlf = [int](($text.Length - $text.Replace("`r`n", '').Length) / 2)
    $allLf = $text.Length - $text.Replace("`n", '').Length
    $lf = $allLf - $crlf

    [pscustomobject]@{
        File  = $FilePath
        Crlf  = $crlf
        Lf    = $lf
        Mixed = ($crlf -gt 0 -and $lf -gt 0)
    }
}

function Repair-LineEndings {
    param([string]$FilePath, [string]$Target)

    $decoded = Get-DecodedText -FilePath $FilePath
    if ($null -eq $decoded) { return $false }
    $text = $decoded.Text
    if ($Target -eq 'Crlf') {
        $text = [regex]::Replace($text, "(?<!`r)`n", "`r`n")
    }
    else {
        $text = $text -replace "`r`n", "`n"
    }

    $body = $decoded.Encoding.GetBytes($text)
    [byte[]]$output = New-Object byte[] ($decoded.Preamble.Length + $body.Length)
    if ($decoded.Preamble.Length -gt 0) {
        [System.Array]::Copy($decoded.Preamble, 0, $output, 0, $decoded.Preamble.Length)
    }
    [System.Array]::Copy($body, 0, $output, $decoded.Preamble.Length, $body.Length)
    [System.IO.File]::WriteAllBytes($FilePath, $output)
    return $true
}

# --- resolve the file set -------------------------------------------------------
$workspaceRoot = Split-Path -Parent (Split-Path -Parent (Split-Path -Parent $PSScriptRoot))

if ($Path -and $Path.Count -gt 0) {
    $candidates = foreach ($p in $Path) {
        if (-not (Test-Path -LiteralPath $p)) { continue }
        if (Test-Path -LiteralPath $p -PathType Leaf) {
            Get-Item -LiteralPath $p -Force
        }
        else {
            Get-ChildItem -LiteralPath $p -Recurse -File -Force -ErrorAction SilentlyContinue
        }
    }
}
else {
    function Invoke-Git {
        param([string]$Arguments)

        $startInfo = New-Object System.Diagnostics.ProcessStartInfo
        $startInfo.FileName = 'git'
        $startInfo.Arguments = $Arguments
        $startInfo.WorkingDirectory = $workspaceRoot
        $startInfo.UseShellExecute = $false
        $startInfo.RedirectStandardOutput = $true
        $startInfo.RedirectStandardError = $true
        $startInfo.CreateNoWindow = $true

        $git = New-Object System.Diagnostics.Process
        $git.StartInfo = $startInfo
        $null = $git.Start()
        $output = $git.StandardOutput.ReadToEnd()
        $errorText = $git.StandardError.ReadToEnd()
        $git.WaitForExit()
        if ($git.ExitCode -ne 0) {
            throw "git $Arguments failed: $errorText"
        }
        return $output
    }

    # Captured before listing, so a file written while this run lists or repairs
    # is newer than the record and is checked by the next run.
    $runStartUtc = [DateTime]::UtcNow
    $sinceUtc = [DateTime]::MinValue
    $markerPath = $null
    if ($Incremental) {
        $markerPath = (Invoke-Git 'rev-parse --git-path pe-line-endings.last').Trim()
        if (-not [System.IO.Path]::IsPathRooted($markerPath)) {
            $markerPath = Join-Path $workspaceRoot $markerPath
        }

        $sinceUtc = $runStartUtc.AddMinutes(-60)
        $recorded = $null
        if (Test-Path -LiteralPath $markerPath -PathType Leaf) {
            $recordedText = ([System.IO.File]::ReadAllText($markerPath)).Trim()
            $parsed = [DateTime]::MinValue
            if ([DateTime]::TryParse($recordedText, [System.Globalization.CultureInfo]::InvariantCulture,
                    [System.Globalization.DateTimeStyles]::RoundtripKind, [ref]$parsed)) {
                $recorded = $parsed.ToUniversalTime()
            }
        }

        if ($null -ne $recorded) {
            $sinceUtc = $recorded
        }
        else {
            # The Copilot CLI host sends transcriptPath; the documented schema names transcript_path.
            $transcript = $null
            if ($null -ne $hookInput) {
                $transcript = $hookInput.transcriptPath
                if (-not $transcript) { $transcript = $hookInput.transcript_path }
            }
            if ($transcript -and (Test-Path -LiteralPath $transcript -PathType Leaf)) {
                $sessionStartUtc = (Get-Item -LiteralPath $transcript).CreationTimeUtc
                if ($sessionStartUtc -gt $sinceUtc) { $sinceUtc = $sessionStartUtc }
            }
        }
    }

    $statusOutput = Invoke-Git 'status --porcelain=v1 -z --untracked-files=all'

    $statusEntries = $statusOutput.Split([char[]]@([char]0), [System.StringSplitOptions]::RemoveEmptyEntries)
    $candidates = for ($index = 0; $index -lt $statusEntries.Count; $index++) {
        $entry = $statusEntries[$index]
        if ($entry.Length -lt 4) { continue }

        $status = $entry.Substring(0, 2)
        $relativePath = $entry.Substring(3)
        $candidate = [System.IO.FileInfo]::new((Join-Path $workspaceRoot $relativePath))
        if ($candidate.Exists -and $candidate.LastWriteTimeUtc -ge $sinceUtc) {
            $candidate
        }

        # In porcelain v1 -z output, a rename/copy target is followed by its
        # source path as a separate NUL-delimited field.
        if ($status.Contains('R') -or $status.Contains('C')) { $index++ }
    }
}

if ($SinceMinutes -gt 0) {
    $cutoff = (Get-Date).AddMinutes(-$SinceMinutes)
    $candidates = $candidates | Where-Object { $_.LastWriteTime -ge $cutoff }
}

$findings = foreach ($file in @($candidates | Sort-Object FullName -Unique)) {
    if ($excludedExtensions -contains $file.Extension.ToLowerInvariant()) { continue }
    $skip = $false
    foreach ($dir in $excludedDirectories) { if ($file.FullName -match [regex]::Escape($dir)) { $skip = $true; break } }
    if ($skip) { continue }

    $result = Test-LineEndings -FilePath $file.FullName
    if ($null -ne $result -and $result.Mixed) { $result }
}

$findings = @($findings)

# --- act ------------------------------------------------------------------------
$repaired = 0
$allRepaired = $true
if ($Fix -and $findings.Count -gt 0) {
    foreach ($finding in $findings) {
        try {
            if (Repair-LineEndings -FilePath $finding.File -Target $Eol) { $repaired++ }
            else { $allRepaired = $false }
        }
        catch {
            $allRepaired = $false
            Write-Warning "Could not repair $($finding.File): $_"
        }
    }
}

if ($Incremental -and $Fix -and $markerPath -and $allRepaired) {
    [System.IO.File]::WriteAllText($markerPath, $runStartUtc.ToString('o'))
}

# --- report ---------------------------------------------------------------------
if ($AsHookResponse) {
    @{} | ConvertTo-Json -Compress
    exit 0
}

if ($findings.Count -eq 0) {
    Write-Host "OK - no mixed line endings found." -ForegroundColor Green
    exit 0
}

Write-Host "Mixed line endings found in $($findings.Count) file(s):" -ForegroundColor Yellow
$findings | ForEach-Object {
    Write-Host ("  {0}  (CRLF={1}, LF={2})" -f $_.File, $_.Crlf, $_.Lf)
}

if ($Fix) {
    Write-Host "Repaired $repaired file(s) to $Eol." -ForegroundColor Green
    exit 0
}

Write-Host "Re-run with -Fix to normalise them to $Eol." -ForegroundColor Cyan
exit 1
