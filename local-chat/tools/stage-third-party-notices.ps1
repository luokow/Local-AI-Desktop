[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)]
    [ValidateNotNullOrEmpty()]
    [string]$Destination,

    # Path to the dotnet executable whose self-contained runtime is staged.
    [string]$Dotnet
)

$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest

function Get-PropertyValue {
    param([object]$Object, [string]$Name)

    $property = $Object.PSObject.Properties[$Name]
    if ($null -eq $property) { return $null }
    return $property.Value
}

function Get-SafeFileName {
    param([string]$Value)
    return ($Value -replace '[^A-Za-z0-9._-]', '_')
}

function Copy-IfPresent {
    param([string]$Source, [string]$Target)

    if (Test-Path -LiteralPath $Source -PathType Leaf) {
        Copy-Item -LiteralPath $Source -Destination $Target -Force
        return $true
    }

    return $false
}

function Copy-PackageNoticeFiles {
    param(
        [string]$PackageDirectory,
        [string]$PackageFile,
        [string]$OutputDirectory,
        [string]$Prefix
    )

    $copied = New-Object System.Collections.Generic.List[string]
    $patterns = '^(?i)(license|notice|copying)(\..*)?$'

    if (Test-Path -LiteralPath $PackageDirectory -PathType Container) {
        Get-ChildItem -LiteralPath $PackageDirectory -Recurse -File |
            Where-Object { $_.Name -match $patterns } |
            ForEach-Object {
                $target = Join-Path $OutputDirectory ("{0}-{1}" -f $Prefix, $_.Name)
                Copy-Item -LiteralPath $_.FullName -Destination $target -Force
                $copied.Add((Split-Path -Leaf $target))
            }
    }

    # NuGet may retain only the nupkg; inspect it without executing package content.
    if ($copied.Count -eq 0 -and (Test-Path -LiteralPath $PackageFile -PathType Leaf)) {
        Add-Type -AssemblyName System.IO.Compression.FileSystem
        $archive = [System.IO.Compression.ZipFile]::OpenRead($PackageFile)
        try {
            foreach ($entry in $archive.Entries) {
                $entryName = Split-Path -Leaf $entry.FullName
                if ($entryName -notmatch $patterns) { continue }

                $target = Join-Path $OutputDirectory ("{0}-{1}" -f $Prefix, $entryName)
                [System.IO.Compression.ZipFileExtensions]::ExtractToFile($entry, $target, $true)
                $copied.Add((Split-Path -Leaf $target))
            }
        }
        finally {
            $archive.Dispose()
        }
    }

    return @($copied)
}

$repoRoot = Split-Path -Parent $PSScriptRoot
$destinationRoot = [IO.Path]::GetFullPath($Destination)
if (-not (Test-Path -LiteralPath $destinationRoot -PathType Container)) {
    throw "Publish root does not exist: $destinationRoot"
}

$noticeRoot = Join-Path $destinationRoot 'ThirdPartyNotices'
if (Test-Path -LiteralPath $noticeRoot) {
    Remove-Item -LiteralPath $noticeRoot -Recurse -Force
}
New-Item -ItemType Directory -Path $noticeRoot -Force | Out-Null
$nugetOutput = Join-Path $noticeRoot 'NuGet'
New-Item -ItemType Directory -Path $nugetOutput -Force | Out-Null

$assetFiles = Get-ChildItem -LiteralPath (Join-Path $repoRoot 'src'), (Join-Path $repoRoot 'tests') -Recurse -File -Filter project.assets.json -ErrorAction SilentlyContinue |
    Where-Object { $_.FullName -notmatch '[\\/]diagnostics[\\/]' }
if ($assetFiles.Count -eq 0) {
    throw 'No project.assets.json was found. Restore/build the intended projects before staging notices.'
}

$packages = @{}
foreach ($assetFile in $assetFiles) {
    $assets = Get-Content -LiteralPath $assetFile.FullName -Raw | ConvertFrom-Json
    $packageFolders = @(Get-PropertyValue $assets 'packageFolders' | ForEach-Object { $_.PSObject.Properties.Name })
    $libraries = Get-PropertyValue $assets 'libraries'
    if ($null -eq $libraries) { continue }

    foreach ($libraryProperty in $libraries.PSObject.Properties) {
        $library = $libraryProperty.Value
        if ((Get-PropertyValue $library 'type') -ne 'package') { continue }

        $nameVersion = $libraryProperty.Name
        $separator = $nameVersion.LastIndexOf('/')
        if ($separator -lt 1) { continue }
        $id = $nameVersion.Substring(0, $separator)
        $version = $nameVersion.Substring($separator + 1)
        $relativePath = Get-PropertyValue $library 'path'
        if ([string]::IsNullOrWhiteSpace($relativePath)) { $relativePath = ("{0}/{1}" -f $id.ToLowerInvariant(), $version) }

        $key = "$($id.ToLowerInvariant())/$version"
        if (-not $packages.ContainsKey($key)) {
            $packages[$key] = [pscustomobject]@{
                Id = $id
                Version = $version
                RelativePath = $relativePath
                PackageFolders = $packageFolders
            }
        }
    }
}

$fallbackLicenses = @{
    'markdig/1.1.2' = 'Markdig-1.1.2-BSD-2-Clause.txt'
    'pdfpig/0.1.15' = 'PdfPig-0.1.15-Apache-2.0.txt'
}

$index = New-Object System.Collections.Generic.List[object]
foreach ($package in $packages.Values | Sort-Object Id, Version) {
    $packageDirectory = $null
    foreach ($folder in $package.PackageFolders) {
        $candidate = Join-Path $folder ($package.RelativePath -replace '/', [IO.Path]::DirectorySeparatorChar)
        if (Test-Path -LiteralPath $candidate -PathType Container) {
            $packageDirectory = $candidate
            break
        }
    }
    if ($null -eq $packageDirectory) {
        throw "NuGet package is not in a local package folder: $($package.Id) $($package.Version)"
    }

    $nuspec = Get-ChildItem -LiteralPath $packageDirectory -Filter '*.nuspec' -File | Select-Object -First 1
    if ($null -eq $nuspec) { throw "NuGet package has no nuspec: $($package.Id) $($package.Version)" }
    [xml]$nuspecXml = Get-Content -LiteralPath $nuspec.FullName -Raw
    $metadata = $nuspecXml.package.metadata
    $licenseNode = $metadata.SelectSingleNode("*[local-name()='license']")
    $licenseUrlNode = $metadata.SelectSingleNode("*[local-name()='licenseUrl']")
    $licenseExpression = if ($null -ne $licenseNode) { $licenseNode.InnerText } elseif ($null -ne $licenseUrlNode) { $licenseUrlNode.InnerText } else { $null }

    $prefix = "{0}-{1}" -f (Get-SafeFileName $package.Id), (Get-SafeFileName $package.Version)
    Copy-Item -LiteralPath $nuspec.FullName -Destination (Join-Path $nugetOutput "$prefix.nuspec") -Force
    $packageFile = Get-ChildItem -LiteralPath $packageDirectory -Filter '*.nupkg' -File | Select-Object -First 1
    $noticeFiles = @(Copy-PackageNoticeFiles -PackageDirectory $packageDirectory -PackageFile $(if ($packageFile) { $packageFile.FullName } else { '' }) -OutputDirectory $nugetOutput -Prefix $prefix)

    $fallbackFile = $null
    $fallbackKey = "$($package.Id.ToLowerInvariant())/$($package.Version)"
    if ($noticeFiles.Count -eq 0 -and $fallbackLicenses.ContainsKey($fallbackKey)) {
        $fallbackFile = $fallbackLicenses[$fallbackKey]
        $fallbackSource = Join-Path $repoRoot (Join-Path 'installer/licenses' $fallbackFile)
        if (-not (Test-Path -LiteralPath $fallbackSource -PathType Leaf)) { throw "Required fallback license is missing: $fallbackSource" }
        Copy-Item -LiteralPath $fallbackSource -Destination (Join-Path $nugetOutput "$prefix-$fallbackFile") -Force
        $noticeFiles = @("$prefix-$fallbackFile")
    }

    $index.Add([ordered]@{
        id = $package.Id
        version = $package.Version
        license = $licenseExpression
        nuspec = "NuGet/$prefix.nuspec"
        noticeFiles = @($noticeFiles | ForEach-Object { "NuGet/$_" })
        fallbackLicense = $fallbackFile
    })
}

# The local repair mask and the API compositor share Pillow's polygon conventions.
$repairLicense = 'Pillow-12.3.0-MIT-CMU.txt'
if (!(Copy-IfPresent -Source (Join-Path $repoRoot "installer/licenses/$repairLicense") -Target (Join-Path $noticeRoot $repairLicense))) {
    throw "Missing image repair notice: $repairLicense"
}

$dotnetNoticeFiles = @()
if (-not [string]::IsNullOrWhiteSpace($Dotnet)) {
    $dotnetPath = (Resolve-Path -LiteralPath $Dotnet).Path
    $dotnetRoot = Split-Path -Parent $dotnetPath
    $dotnetOutput = Join-Path $noticeRoot 'dotnet-runtime'
    New-Item -ItemType Directory -Path $dotnetOutput -Force | Out-Null
    foreach ($name in @('LICENSE.txt', 'ThirdPartyNotices.txt')) {
        if (Copy-IfPresent -Source (Join-Path $dotnetRoot $name) -Target (Join-Path $dotnetOutput $name)) {
            $dotnetNoticeFiles += "dotnet-runtime/$name"
        }
    }
    if ($dotnetNoticeFiles.Count -eq 0) { throw "No runtime notice files found beside dotnet executable: $dotnetRoot" }
}

[pscustomobject]@{
    generatedUtc = [DateTime]::UtcNow.ToString('o')
    source = 'local project.assets.json, local NuGet package cache, and optional local dotnet runtime'
    packages = $index.ToArray()
    dotnetRuntimeNoticeFiles = @($dotnetNoticeFiles)
    imageRepairNotice = $repairLicense
} | ConvertTo-Json -Depth 6 | Set-Content -LiteralPath (Join-Path $noticeRoot 'index.json') -Encoding utf8

Write-Host "Staged $($index.Count) NuGet package notice records to $noticeRoot"
if ($Dotnet) { Write-Host "Staged $($dotnetNoticeFiles.Count) .NET runtime notice files." }
