[CmdletBinding()]
param([Parameter(Mandatory)][string]$Destination, [string]$BackendDirectory)
$ErrorActionPreference = 'Stop'
$repo = (Get-Item -LiteralPath $PSScriptRoot).Parent.Parent.FullName
$resources = [IO.Directory]::CreateDirectory((Join-Path $Destination 'Resources')).FullName
$utf8 = [Text.UTF8Encoding]::new($false)
function Copy-Resource([string]$RelativePath) {
    $target = Join-Path $resources $RelativePath
    [IO.Directory]::CreateDirectory([IO.Path]::GetDirectoryName($target)) | Out-Null
    Copy-Item -LiteralPath (Join-Path $repo $RelativePath) -Destination $target -Force
}
function Write-Template([string]$Name, $Value) {
    $target = Join-Path $resources ('runtime\' + $Name)
    [IO.File]::WriteAllText($target, ($Value | ConvertTo-Json -Depth 64) + [Environment]::NewLine, $utf8)
}
Copy-Resource 'LICENSE'
Copy-Resource 'runtime/workflows/minimax-h3-api.json'
$service = Get-Content -Raw -Encoding utf8 (Join-Path $repo 'runtime/model-service.example.json') | ConvertFrom-Json
$service.server_executable = 'Resources/llama/llama-server.exe'
Write-Template 'model-service.example.json' $service
$textProfiles = Get-Content -Raw -Encoding utf8 (Join-Path $repo 'runtime/model-profiles.example.json') | ConvertFrom-Json
foreach ($p in $textProfiles.profiles) { $p.service.server_executable = $service.server_executable }
Write-Template 'model-profiles.example.json' $textProfiles
$video = Get-Content -Raw -Encoding utf8 (Join-Path $repo 'runtime/video-model-profiles.example.json') | ConvertFrom-Json
foreach ($p in $video.profiles) { $p.WorkflowPath = 'Resources/runtime/workflows/minimax-h3-api.json' }
Write-Template 'video-model-profiles.example.json' $video
Write-Template 'video-service.example.json' $video.profiles[0].Service
[IO.File]::WriteAllText((Join-Path $resources 'runtime/config.example.yaml'), '{}' + [Environment]::NewLine, $utf8)

foreach ($name in @('mit_config.json','mit_ocr_extract.json','mit_ocr_retry.json','mit_pre_dict.txt','mit_post_dict.txt')) {
    Copy-Resource ('hanhua/' + $name)
}
foreach ($name in @('bubble_recall_local','cjk_wrap','crop_mit_local','fill_ocr_local','local_qwen','ocr_extract_local',
    'one_click_rm','one_click_unity','rm_embed','translate_direct','typeset_ocr_local','unity_auto_play','unity_l10n_tables',
    'unity_managed_strings','unity_nani_community','unity_nani_managed','unity_naninovel','unity_native_font',
    'unity_native_prepare','unity_native_scene','unity_tskt','unity_xuat','qwen_mt_proxy')) {
    Copy-Resource ("hanhua/tools/$name.py")
}
foreach ($path in @('hanhua/tools/requirements-unity.txt','hanhua/tools/vendor/unity/bruteforce/AutoTranslatorBruteForceFixPlugin.cs',
    'hanhua/tools/vendor/unity/bruteforce/BruteForceFix.csproj','hanhua/tools/vendor/galtransl_dict/GPT字典.txt',
    'scripts/mcp-server.mjs','scripts/model-service.mjs','package.json','package-lock.json')) { Copy-Resource $path }

$options = @{ Destination = (Join-Path $resources 'llama') }
if ($BackendDirectory) { $options.CacheDirectory = $BackendDirectory }
& (Join-Path $PSScriptRoot 'get-release-backend.ps1') @options

# WinUI 3's unpackaged host resolves the application's XAML through the
# product PRI and compiled XBF files.  These are produced by the Release
# publish step; fail staging rather than shipping a host that will crash at
# startup with only framework PRI files present.
foreach ($requiredXamlPayload in @('resources.pri', 'App.xbf', 'MainWindow.xbf')) {
    $payloadPath = Join-Path $Destination $requiredXamlPayload
    if (!(Test-Path -LiteralPath $payloadPath) -or (Get-Item -LiteralPath $payloadPath).Length -eq 0) {
        throw "Release destination is missing its own WinUI XAML payload: $requiredXamlPayload"
    }
}
foreach ($requiredRuntimePayload in @('Microsoft.UI.Xaml\assets', 'zh-CN\Microsoft.ui.xaml.dll.mui')) {
    if (!(Test-Path -LiteralPath (Join-Path $Destination $requiredRuntimePayload))) {
        throw "Release destination is missing WinUI runtime content: $requiredRuntimePayload"
    }
}
