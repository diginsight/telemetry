function ConvertFrom-RepositoryMetadataScalar {
    param([string]$Value)

    $trimmed = $Value.Trim()
    if ($trimmed.Length -ge 2 -and
        (($trimmed.StartsWith('"') -and $trimmed.EndsWith('"')) -or
         ($trimmed.StartsWith("'") -and $trimmed.EndsWith("'")))) {
        return $trimmed.Substring(1, $trimmed.Length - 2)
    }
    return $trimmed
}

function Get-RepositoryMetadata {
    param(
        [string]$WorkspaceRoot,
        [string]$StartDirectory = $PSScriptRoot
    )

    if ($WorkspaceRoot) {
        $metadataDirectory = [System.IO.Path]::GetFullPath($WorkspaceRoot)
    }
    else {
        $metadataDirectory = [System.IO.Path]::GetFullPath($StartDirectory)
        while (-not (Test-Path -LiteralPath (Join-Path $metadataDirectory 'authoring-config.yml') -PathType Leaf)) {
            $parent = Split-Path -Parent $metadataDirectory
            if (-not $parent -or $parent -eq $metadataDirectory) {
                throw "Could not find authoring-config.yml above $StartDirectory"
            }
            $metadataDirectory = $parent
        }
    }

    $metadataFile = Join-Path $metadataDirectory 'authoring-config.yml'
    if (-not (Test-Path -LiteralPath $metadataFile -PathType Leaf)) {
        throw "Repository metadata file does not exist: $metadataFile"
    }

    $configuration = @{
        Root = $null
        Roots = @{}
        GuidancePaths = @{}
    }
    $inRepository = $false
    $section = $null
    $listKey = $null
    foreach ($line in [System.IO.File]::ReadAllLines($metadataFile, [System.Text.Encoding]::UTF8)) {
        if (-not $inRepository) {
            if ($line -match '^repository:\s*$') { $inRepository = $true }
            continue
        }
        if ($line -match '^\S') { break }
        if ($line -match '^\s*(#.*)?$') { continue }
        if ($line -match '^  root:\s*(?<value>.+?)\s*$') {
            $configuration.Root = ConvertFrom-RepositoryMetadataScalar $Matches.value
            $section = $null
            $listKey = $null
            continue
        }
        if ($line -match '^  (?<section>roots|guidance_paths):\s*$') {
            $section = $Matches.section
            $listKey = $null
            continue
        }
        $sectionKey = if ($section -eq 'roots') { 'Roots' } else { 'GuidancePaths' }
        if ($line -match '^\s{6}-\s*(?<value>.+?)\s*$') {
            if (-not $section -or -not $listKey) {
                throw "Invalid list entry in repository metadata: $line"
            }
            $values = @($configuration[$sectionKey][$listKey])
            $values += ConvertFrom-RepositoryMetadataScalar $Matches.value
            $configuration[$sectionKey][$listKey] = $values
            continue
        }
        if ($line -match '^    (?<key>[A-Za-z0-9_-]+):\s*(?<value>.*?)\s*$') {
            if (-not $section) { continue }
            $key = $Matches.key
            $value = $Matches.value
            if (-not $value) {
                $configuration[$sectionKey][$key] = @()
                $listKey = $key
            }
            else {
                $configuration[$sectionKey][$key] = ConvertFrom-RepositoryMetadataScalar $value
                $listKey = $null
            }
        }
    }

    if (-not $configuration.Root) {
        throw "$metadataFile must declare repository.root"
    }
    if ([System.IO.Path]::IsPathRooted($configuration.Root) -or
        $configuration.Root -split '[\\/]' -contains '..') {
        throw 'repository.root must stay within the metadata directory'
    }
    $root = [System.IO.Path]::GetFullPath((Join-Path $metadataDirectory $configuration.Root))
    if (-not (Test-Path -LiteralPath (Join-Path $root 'authoring-config.yml') -PathType Leaf)) {
        throw "repository.root does not contain authoring-config.yml: $root"
    }

    foreach ($paths in @($configuration.Roots, $configuration.GuidancePaths)) {
        foreach ($value in $paths.Values) {
            foreach ($path in @($value)) {
                if (-not $path -or [System.IO.Path]::IsPathRooted([string]$path) -or
                    ([string]$path -split '[\\/]' -contains '..')) {
                    throw "Repository metadata contains an invalid repository-relative path: $path"
                }
            }
        }
    }

    return [pscustomobject]@{
        Root = $root
        Roots = $configuration.Roots
        GuidancePaths = $configuration.GuidancePaths
    }
}
