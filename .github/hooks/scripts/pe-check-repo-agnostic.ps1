<#
.SYNOPSIS
    PE repository-agnosticism checker — detects repository-specific bindings in generic PE layers.

.DESCRIPTION
    Scans generic PE artifacts for repository, product, host, database, connection string,
    absolute path, and localhost bindings that make the artifact non-portable.

    Repository tokens (own and foreign) and published-documentation hosts are read from the
    repository's authoring-config.yml, block `agnosticism:`. The script holds no repository
    value, so it is identical in every repository that shares it.

    The only allowed escape hatch is a Markdown section headed "Repository bindings".
    Everything from that heading until the next heading of the same or higher level is
    skipped. Explicit repo-agnostic ignore comment pairs and fenced code blocks with
    the info string "text" are also skipped.

.PARAMETER WorkspaceRoot
    Root of the workspace. Defaults to 3 levels up from script location.

.PARAMETER Summary
    Print a human-readable roll-up instead of returning raw violation objects.

.PARAMETER FailOnViolation
    Exit with code 1 when one or more violations are found.

.OUTPUTS
    Array of PSCustomObject with: sourceFile, lineNumber, token, lineText, category
#>
param(
    [string]$WorkspaceRoot,
    [switch]$Summary,
    [switch]$FailOnViolation
)

if (-not $WorkspaceRoot) {
    $WorkspaceRoot = Resolve-Path (Join-Path $PSScriptRoot (Join-Path ".." (Join-Path ".." "..")))
}

# Repository tokens and published-documentation hosts are per-repository facts, so they are read
# from the repository's own metadata file and never stored in this shared script. A copy of the
# script is then identical in every repository, and re-binding it on adoption is a declaration in
# the receiving repository - not an edit to this file that can be forgotten. (Before this, a copy
# kept checking the previous owner's name: it reported zero forever, having checked nothing.)
#
#   authoring-config.yml
#     agnosticism:
#       own_tokens:          ["..."]   this repository's names - an agnostic artifact naming them is unportable
#       foreign_tokens:      ["..."]   sibling repositories' names
#       documentation_hosts: ["..."]   hosts that publish documentation rather than bind infrastructure
function Get-MetadataList {
    param([string[]]$Lines, [string]$Key)
    $inBlock = $false
    for ($i = 0; $i -lt $Lines.Count; $i++) {
        $line = $Lines[$i]
        if ($line -match '^agnosticism:\s*(#.*)?$') { $inBlock = $true; continue }
        if ($inBlock -and $line -match '^\S') { $inBlock = $false }
        if (-not $inBlock) { continue }
        if ($line -match ('^\s+' + [regex]::Escape($Key) + ':\s*(.*)$')) {
            $rest = $Matches[1].Trim()
            if ($rest.StartsWith('[')) {
                foreach ($m in [regex]::Matches($rest, '"([^"]*)"|''([^'']*)''')) {
                    if ($m.Groups[1].Success) { $m.Groups[1].Value } else { $m.Groups[2].Value }
                }
                return
            }
            for ($j = $i + 1; $j -lt $Lines.Count; $j++) {
                $item = $Lines[$j]
                if ($item.Trim() -eq '' -or $item.TrimStart().StartsWith('#')) { continue }
                if ($item -match '^\s+-\s*["'']?(.+?)["'']?\s*$') { $Matches[1]; continue }
                break
            }
            return
        }
    }
}

$metadataPath = Join-Path $WorkspaceRoot 'authoring-config.yml'
$metadataLines = @()
if (Test-Path -LiteralPath $metadataPath) { $metadataLines = @(Get-Content -LiteralPath $metadataPath -Encoding UTF8) }
$ownRepoTokens = @(Get-MetadataList -Lines $metadataLines -Key 'own_tokens' | Where-Object { $_ })
$foreignRepoTokens = @(Get-MetadataList -Lines $metadataLines -Key 'foreign_tokens' | Where-Object { $_ })
$documentationHosts = @(Get-MetadataList -Lines $metadataLines -Key 'documentation_hosts' | Where-Object { $_ })

# A missing declaration is reported, never defaulted: with no own tokens the own-repo category
# checks nothing and still reports zero, which is the failure this category exists to prevent.
$configurationGaps = @()
if ($ownRepoTokens.Count -eq 0) {
    $configurationGaps += "authoring-config.yml declares no agnosticism.own_tokens - the own-repo check would check nothing"
}

# The scan set. This was originally six folders, which left the largest agnostic surface in the
# repository - the context bands - entirely unmeasured: a 242-violation cleanup there moved the
# reported count by one. A guard whose scope is narrower than the rule it enforces reports a zero
# that means only "nothing was looked at".
$scanDirs = @(
    ".copilot/context"
    ".github/agents"
    ".github/prompts"
    ".github/skills"
    ".github/templates"
    ".github/prompt-snippets"
    ".github/instructions"
)

$hostPatterns = @(
    '[a-z0-9-]+\.database\.windows\.net',
    '[a-z0-9-]+\.azurewebsites\.net',
    '[a-z0-9-]+\.blob\.core\.windows\.net'
)

# Hosts that publish documentation rather than bind this repository to infrastructure.
#
# A host pattern above marks an artifact non-portable because the artifact would carry one
# repository's *infrastructure* into another. A published documentation site is the opposite
# case: it resolves identically from every repository, which is exactly why the portability
# rules prescribe a published-site URL when a citation cannot stay relative. Flagging it as a
# host binding penalises the remedy, so a citation to one of these is not a violation.
#
# Add a host ONLY when it serves published documentation. Never add an application,
# database or storage endpoint — those are precisely what the host check exists to catch.
# The hosts are declared per repository in authoring-config.yml (agnosticism.documentation_hosts).
$documentationHostPatterns = @($documentationHosts | ForEach-Object { [regex]::Escape($_) })

$connectionStringFragments = @(
    "Server=",
    "Initial Catalog=",
    "AccountKey=",
    "Password="
)

$violations = [System.Collections.Generic.List[object]]::new()

$foreignRepoTokensSorted       = @($foreignRepoTokens       | Sort-Object -Property Length -Descending)
$ownRepoTokensSorted           = @($ownRepoTokens           | Sort-Object -Property Length -Descending)
$connectionStringFragmentsSorted = @($connectionStringFragments | Sort-Object -Property Length -Descending)

$regexOptions = [System.Text.RegularExpressions.RegexOptions]::IgnoreCase -bor
    [System.Text.RegularExpressions.RegexOptions]::Compiled -bor
    [System.Text.RegularExpressions.RegexOptions]::CultureInvariant
$caseSensitiveRegexOptions = [System.Text.RegularExpressions.RegexOptions]::Compiled -bor
    [System.Text.RegularExpressions.RegexOptions]::CultureInvariant

$foreignRepoRegexes = @($foreignRepoTokensSorted | ForEach-Object {
        [regex]::new("(?<![A-Za-z0-9])$([regex]::Escape($_))(?![A-Za-z0-9])", $regexOptions)
    })
$ownRepoRegexes = @($ownRepoTokensSorted | ForEach-Object {
        [regex]::new("(?<![A-Za-z0-9])$([regex]::Escape($_))(?![A-Za-z0-9])", $regexOptions)
    })
$hostRegexes = @($hostPatterns | ForEach-Object { [regex]::new($_, $regexOptions) })
$documentationHostRegexes = @($documentationHostPatterns | ForEach-Object { [regex]::new($_, $regexOptions) })
$connectionStringRegexes = @($connectionStringFragmentsSorted | ForEach-Object {
        [regex]::new([regex]::Escape($_), $regexOptions)
    })
$absolutePathRegex = [regex]::new('[A-Za-z]:\\', $regexOptions)
$localhostRegex = [regex]::new('localhost:\d+', $regexOptions)
$absolutePathRegexes = @($absolutePathRegex)
$localhostRegexes = @($localhostRegex)
$headingRegex = [regex]::new('^\s{0,3}(#{1,6})\s+(.+?)\s*#*\s*$', $regexOptions)
$ignoreStartRegex = [regex]::new('<!--\s*repo-agnostic:ignore\s*-->', $regexOptions)
$ignoreEndRegex = [regex]::new('<!--\s*/repo-agnostic:ignore\s*-->', $regexOptions)
$fenceRegex = [regex]::new('^\s*(```+|~~~+)\s*(.*)$', $caseSensitiveRegexOptions)

function ConvertTo-RelativePath {
    param([string]$FilePath)

    return $FilePath.Substring($WorkspaceRoot.Length + 1) -replace '\\', '/'
}

function Format-LineText {
    param([string]$Line)

    $lineText = $Line.Trim()
    if ($lineText.Length -gt 120) {
        $lineText = $lineText.Substring(0, 117) + "..."
    }

    return $lineText
}

function Add-Violation {
    param(
        [string]$SourceFile,
        [int]$LineNumber,
        [string]$Token,
        [string]$Line,
        [string]$Category
    )

    $violation = [PSCustomObject]@{
        sourceFile = $SourceFile
        lineNumber = $LineNumber
        token      = $Token
        lineText   = Format-LineText -Line $Line
        category   = $Category
    }

    $script:violations.Add($violation)
}

foreach ($gap in $configurationGaps) {
    Add-Violation -SourceFile 'authoring-config.yml' -LineNumber 0 -Token 'agnosticism' -Line $gap -Category 'configuration'
}

function Test-TokenSpanAvailable {
    param(
        [System.Collections.ArrayList]$OccupiedSpans,
        [int]$Index,
        [int]$Length
    )

    foreach ($span in $OccupiedSpans) {
        $spanStart = $span.Index
        $spanEnd = $span.Index + $span.Length
        $matchEnd = $Index + $Length

        if ($Index -lt $spanEnd -and $matchEnd -gt $spanStart) {
            return $false
        }
    }

    return $true
}

function Add-TokenViolations {
    param(
        [string]$SourceFile,
        [int]$LineNumber,
        [string]$Line,
        [regex[]]$TokenRegexes,
        [string]$Category
    )

    # $TokenRegexes MUST arrive pre-sorted longest-first; the span-overlap test below relies on it so that
    # a longer token claims its span before a shorter token nested inside it can.
    $occupiedSpans = [System.Collections.ArrayList]::new()

    foreach ($regex in $TokenRegexes) {
        $tokenMatches = $regex.Matches($Line)
        foreach ($match in $tokenMatches) {
            if (Test-TokenSpanAvailable -OccupiedSpans $occupiedSpans -Index $match.Index -Length $match.Length) {
                [void]$occupiedSpans.Add([PSCustomObject]@{
                        Index  = $match.Index
                        Length = $match.Length
                    })
                Add-Violation -SourceFile $SourceFile -LineNumber $LineNumber -Token $match.Value -Line $Line -Category $Category
            }
        }
    }
}

function Add-RegexViolations {
    param(
        [string]$SourceFile,
        [int]$LineNumber,
        [string]$Line,
        [regex[]]$Regexes,
        [string]$Category
    )

    foreach ($regex in $Regexes) {
        $patternMatches = $regex.Matches($Line)
        foreach ($match in $patternMatches) {
            Add-Violation -SourceFile $SourceFile -LineNumber $LineNumber -Token $match.Value -Line $Line -Category $Category
        }
    }
}

foreach ($scanDir in $scanDirs) {
    $fullPath = Join-Path $WorkspaceRoot $scanDir

    if (-not (Test-Path $fullPath)) { continue }

    $mdFiles = Get-ChildItem -Path $fullPath -Filter "*.md" -File -Recurse | Where-Object {
        $_.Name -notlike "*.changelog.md"
    }

    foreach ($file in $mdFiles) {
        $lines = @(Get-Content -Path $file.FullName -Encoding UTF8 -ErrorAction SilentlyContinue)
        if (-not $lines) { continue }

        $sourceRelative = ConvertTo-RelativePath -FilePath $file.FullName
        $inRepositoryBindings = $false
        $repositoryBindingsLevel = $null
        $inTextFence = $false
        $textFenceMarker = $null
        $inIgnorePair = $false

        for ($i = 0; $i -lt $lines.Count; $i++) {
            $line = $lines[$i]
            $lineNumber = $i + 1

            $headingMatch = $null
            if ($line.Contains("#")) {
                $headingMatch = $headingRegex.Match($line)
            }
            if ($inRepositoryBindings) {
                if ($headingMatch -and $headingMatch.Success -and $headingMatch.Groups[1].Value.Length -le $repositoryBindingsLevel) {
                    $inRepositoryBindings = $false
                    $repositoryBindingsLevel = $null
                }
                else {
                    continue
                }
            }

            if ($headingMatch -and $headingMatch.Success) {
                $headingText = $headingMatch.Groups[2].Value.Trim()
                if ($headingText -match '^(?i:Repository bindings)$') {
                    $inRepositoryBindings = $true
                    $repositoryBindingsLevel = $headingMatch.Groups[1].Value.Length
                    continue
                }
            }

            $hasIgnoreMarker = $line.IndexOf("repo-agnostic:ignore", [System.StringComparison]::OrdinalIgnoreCase) -ge 0

            if ($inIgnorePair) {
                if ($hasIgnoreMarker -and $ignoreEndRegex.IsMatch($line)) {
                    $inIgnorePair = $false
                }
                continue
            }

            if ($hasIgnoreMarker -and $ignoreStartRegex.IsMatch($line)) {
                if (-not $ignoreEndRegex.IsMatch($line)) {
                    $inIgnorePair = $true
                }
                continue
            }

            if ($inTextFence) {
                if ($line.Trim() -eq $textFenceMarker) {
                    $inTextFence = $false
                    $textFenceMarker = $null
                }
                continue
            }

            $fenceMatch = $null
            if ($line.Contains('```') -or $line.Contains("~~~")) {
                $fenceMatch = $fenceRegex.Match($line)
            }
            if ($fenceMatch.Success) {
                $infoString = $fenceMatch.Groups[2].Value.Trim()
                if ($infoString -eq "text") {
                    $inTextFence = $true
                    $textFenceMarker = $fenceMatch.Groups[1].Value
                    continue
                }
            }

            # The literal schema identifier is portable. Still check other names on the same line.
            $tokenLine = $line.Replace('`schema: smartdocs-metadata/v1`', '')
            $hasForeignToken = $false
            foreach ($needle in $foreignRepoTokens) {
                if ($line.IndexOf($needle, [System.StringComparison]::OrdinalIgnoreCase) -ge 0) {
                    $hasForeignToken = $true
                    break
                }
            }
            if ($hasForeignToken) {
                Add-TokenViolations -SourceFile $sourceRelative -LineNumber $lineNumber -Line $tokenLine -TokenRegexes $foreignRepoRegexes -Category "foreign-repo"
            }

            $hasOwnRepoToken = $false
            foreach ($needle in $ownRepoTokens) {
                if ($line.IndexOf($needle, [System.StringComparison]::OrdinalIgnoreCase) -ge 0) {
                    $hasOwnRepoToken = $true
                    break
                }
            }
            if ($hasOwnRepoToken) {
                Add-TokenViolations -SourceFile $sourceRelative -LineNumber $lineNumber -Line $tokenLine -TokenRegexes $ownRepoRegexes -Category "own-repo"
            }

            if ($line.IndexOf(".database.windows.net", [System.StringComparison]::OrdinalIgnoreCase) -ge 0 -or
                $line.IndexOf(".azurewebsites.net", [System.StringComparison]::OrdinalIgnoreCase) -ge 0 -or
                $line.IndexOf(".blob.core.windows.net", [System.StringComparison]::OrdinalIgnoreCase) -ge 0) {
                # Mask published-documentation hosts before matching, so a line carrying both a
                # doc citation and a real endpoint still reports the endpoint.
                $hostScanLine = $line
                foreach ($docRegex in $documentationHostRegexes) {
                    $hostScanLine = $docRegex.Replace($hostScanLine, "")
                }
                Add-RegexViolations -SourceFile $sourceRelative -LineNumber $lineNumber -Line $hostScanLine -Regexes $hostRegexes -Category "host"
            }

            $hasConnectionStringFragment = $false
            foreach ($needle in $connectionStringFragments) {
                if ($line.IndexOf($needle, [System.StringComparison]::OrdinalIgnoreCase) -ge 0) {
                    $hasConnectionStringFragment = $true
                    break
                }
            }
            if ($hasConnectionStringFragment) {
                Add-RegexViolations -SourceFile $sourceRelative -LineNumber $lineNumber -Line $line -Regexes $connectionStringRegexes -Category "connection-string"
            }

            if ($line.Contains(":\")) {
                Add-RegexViolations -SourceFile $sourceRelative -LineNumber $lineNumber -Line $line -Regexes $absolutePathRegexes -Category "absolute-path"
            }
            if ($line.IndexOf("localhost:", [System.StringComparison]::OrdinalIgnoreCase) -ge 0) {
                Add-RegexViolations -SourceFile $sourceRelative -LineNumber $lineNumber -Line $line -Regexes $localhostRegexes -Category "localhost"
            }
        }
    }
}

if ($Summary) {
    Write-Output "PE repository-agnosticism report"
    Write-Output "Total violations: $($violations.Count)"
    Write-Output ""
    Write-Output "Violations by category:"
    $violations.ToArray() |
        Group-Object category |
        Sort-Object Name |
        ForEach-Object { Write-Output ("  {0}: {1}" -f $_.Name, $_.Count) }
    Write-Output ""
    Write-Output "Violations by file:"
    $violations.ToArray() |
        Group-Object sourceFile |
        Sort-Object @{ Expression = "Count"; Descending = $true }, Name |
        ForEach-Object { Write-Output ("  {0}: {1}" -f $_.Name, $_.Count) }

    if ($FailOnViolation -and $violations.Count -gt 0) {
        exit 1
    }

    return
}

if ($FailOnViolation -and $violations.Count -gt 0) {
    $violations.ToArray()
    exit 1
}

return $violations.ToArray()
