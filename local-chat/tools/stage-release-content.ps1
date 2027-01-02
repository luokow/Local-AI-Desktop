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
    'hinano_asar_inspect','one_click_electron','one_click_game_text','renpy_text','renpy_compiled','tyrano_text','tyrano_asar',
    'godot_text','godot_catalog','godot_dialogic','godot3_dialogic','godot3_font','godot_binary_scene','godot_pck','wolf_table',
    'unreal_text','unreal_pak','unreal_oodle','unreal_ftext','unreal_iostore','unreal_iostore_fonts','unreal_iostore_version','unreal_font_glyphs','unreal_release',
    'one_click_rm','one_click_unity','rm_embed','game_texture_local','game_texture_files','translate_direct','workspace_api','workspace_api_ledger','workspace_api_positions','api_translation_work','api_reconcile','api_reply_recovery','api_review_proof','unity_api_evidence','context_terms','typeset_ocr_local','unity_auto_play','unity_l10n_tables',
    'unity_manage','rm_text_review','rm_text_window','rm_ui_appearance','rm_choice_review','rm_stock_text',
    'translation_memory','memory_window','character_memory','character_window',
    'actor_names','rm_name_consistency','rm_scene_choice','rm_second_pass','player_request','player_address','player_screen','player_window',
    'game_catalog','game_lore','game_advisor','game_advisor_window','game_assistant','game_probe','game_local_session',
    'rm_version_bridge','rm_version_textures','rm_version_prefill',
    'story_context','story_contrast','story_semantics','story_names','story_review','story_runtime','story_external','story_formats','story_changes','story_window','story_editions','story_edition_window','rm_texture_transfer','rm_version_window',
    'image_text_review','image_text_window','image_proof','image_proof_window','mit_review_local','manga_layout','position_translation',
    'image_regions','region_render','image_region_window','image_style_window','review_quality','quality_window','texture_quality','manga_detail','manga_assist','manga_pass',
    'rm_ui_autoflow','rm_ui_editor','rm_ui_redraw','rm_ui_report','rm_ui_session','rm_ui_style','ui_assets','ui_terms',
    'vision_window','vision_review','vision_service','vision_ocr','vision_unity','vision_sprites',
    'game_ui_review','ui_panel_line','ui_sprite_line','ui_text_layout',
    'unity_managed_strings','unity_nani_community','unity_nani_managed','unity_naninovel','unity_native_font',
    'unity_native_prepare','unity_native_scene','unity_tskt','unity_xuat','qwen_mt_proxy',
    'setup_lg_config','switch_mtool_engine')) {
    Copy-Resource ("hanhua/tools/$name.py")
}
Copy-Resource 'hanhua/tools/memos_lookup.mjs'
$textureProfiles = @(Get-ChildItem -LiteralPath (Join-Path $repo 'hanhua/tools/game_texture_profiles') -File -Filter '*.json')
if ($textureProfiles.Count -eq 0) { throw 'No game texture profiles found for packaging.' }
foreach ($profile in $textureProfiles) {
    Copy-Resource ("hanhua/tools/game_texture_profiles/" + $profile.Name)
}
foreach ($path in @('hanhua/tools/requirements-unity.txt','hanhua/tools/vendor/unity/bruteforce/AutoTranslatorBruteForceFixPlugin.cs',
    'hanhua/tools/vendor/unity/bruteforce/BruteForceFix.csproj','hanhua/tools/vendor/galtransl_dict/GPT字典.txt',
    'hanhua/tools/vendor/repak/repak.exe','hanhua/tools/vendor/repak/LICENSE-APACHE','hanhua/tools/vendor/repak/LICENSE-MIT',
    'hanhua/tools/vendor/retoc/retoc.exe','hanhua/tools/vendor/retoc/LICENSE','hanhua/tools/vendor/retoc/README.md',
    'hanhua/tools/vendor/fonttools/fonttools-4.68.0-py3-none-any.whl',
    'hanhua/tools/vendor/noto-cjk/NotoSansCJKsc-Regular.otf','hanhua/tools/vendor/noto-cjk/LICENSE',
    'scripts/mcp-server.mjs','scripts/chat-memory-context.mjs','scripts/pending-chat-memory.mjs',
    'scripts/chat-user-evidence.mjs','scripts/chat-history-recall.mjs','scripts/history-trace-search.mjs',
    'scripts/model-service.mjs','scripts/codex-model-owner.mjs','package.json','package-lock.json')) { Copy-Resource $path }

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
