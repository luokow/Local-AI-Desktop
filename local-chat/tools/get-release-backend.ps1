[CmdletBinding()]
param(
    [Parameter(Mandatory)][string]$Destination,
    [string]$CacheDirectory = (Join-Path ([IO.Path]::GetTempPath()) 'LocalAI-build\llama-b13004')
)

$ErrorActionPreference = 'Stop'
$version = 'b13004'
$archive = "llama-$version-bin-win-cpu-x64.zip"
$archiveHash = 'b77d931d78768aa0647e55a594d1fe3edb94f515d57c753e6e7e7c7d85820b94'
$licenseHash = '94f29bbed6a22c35b992c5c6ebf0e7c92f13b836b90f36f461c9cf2f0f1d010d'
$cache = [IO.Directory]::CreateDirectory($CacheDirectory).FullName
$output = [IO.Directory]::CreateDirectory($Destination).FullName

function Get-VerifiedFile([string]$Name, [string]$Url, [string]$ExpectedHash) {
    $file = Join-Path $cache $Name
    if ((Test-Path -LiteralPath $file) -and (Get-FileHash -LiteralPath $file).Hash -eq $ExpectedHash) { return $file }
    $partial = "$file.$([guid]::NewGuid().ToString('N')).tmp"
    try {
        & curl.exe --fail --location --silent --show-error --retry 2 --connect-timeout 20 --max-time 240 --output $partial $Url
        if ($LASTEXITCODE -ne 0 -or (Get-FileHash -LiteralPath $partial).Hash -ne $ExpectedHash) {
            throw "Failed to verify $Name from $Url"
        }
        Move-Item -LiteralPath $partial -Destination $file -Force
        return $file
    } finally {
        if ([IO.File]::Exists($partial)) { [IO.File]::Delete($partial) }
    }
}

$zip = Get-VerifiedFile $archive "https://github.com/ggml-org/llama.cpp/releases/download/$version/$archive" $archiveHash
$license = Get-VerifiedFile 'LICENSE-llama.cpp' "https://raw.githubusercontent.com/ggml-org/llama.cpp/$version/LICENSE" $licenseHash
Add-Type -AssemblyName System.IO.Compression.FileSystem
$reader = [IO.Compression.ZipFile]::OpenRead($zip)
try {
    $required = @('llama-server.exe','llama-server-impl.dll','llama.dll','llama-common.dll','ggml.dll','ggml-base.dll',
        'ggml-cpu-x64.dll','mtmd.dll','libomp.dll','LICENSE-LLVM-OpenMP')
    foreach ($name in $required) {
        if (!$reader.GetEntry($name)) { throw "Official archive missing $name" }
    }
    foreach ($entry in $reader.Entries) {
        if ($entry.FullName -ne $entry.Name) { continue }
        if ($entry.Name -in $required -or $entry.Name -match '^ggml-cpu-[a-z0-9]+\.dll$') {
            [IO.Compression.ZipFileExtensions]::ExtractToFile($entry, (Join-Path $output $entry.Name), $true)
        }
    }
} finally { $reader.Dispose() }
Copy-Item -LiteralPath $license -Destination (Join-Path $output 'LICENSE-llama.cpp') -Force
& (Join-Path $output 'llama-server.exe') --version
if ($LASTEXITCODE -ne 0) { throw 'Bundled llama-server failed its version check.' }
