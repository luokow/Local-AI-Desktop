[CmdletBinding()]
param(
    [string]$Python
)

$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)
$baselinePath = Join-Path $root 'docs\winui-ui-baseline.json'
$changeLedgerPath = Join-Path $root 'docs\ui-change-ledger.json'
$appXamlPath = Join-Path $root 'src\QwenLocalChat.WinUI\App.xaml'
$mainWindowXamlPath = Join-Path $root 'src\QwenLocalChat.WinUI\MainWindow.xaml'
$mainPagePath = Join-Path $root 'src\QwenLocalChat.WinUI\MainPage.xaml'
$mainPageSourcePath = Join-Path $root 'src\QwenLocalChat.WinUI\MainPage.xaml.cs'
$transcriptScrollingSourcePath = Join-Path $root 'src\QwenLocalChat.WinUI\MainPage.TranscriptScrolling.cs'
$navigationSourcePath = Join-Path $root 'src\QwenLocalChat.WinUI\MainPage.Navigation.cs'
$mainWindowSourcePath = Join-Path $root 'src\QwenLocalChat.WinUI\MainWindow.xaml.cs'
$appearanceThemePath = Join-Path $root 'src\QwenLocalChat.WinUI\AppearanceTheme.cs'
$videoPanelPath = Join-Path $root 'src\QwenLocalChat.WinUI\VideoGenerationPanel.xaml'
$videoPanelSourcePath = Join-Path $root 'src\QwenLocalChat.WinUI\VideoGenerationPanel.xaml.cs'
$videoReadingLayoutSourcePath = Join-Path $root 'src\QwenLocalChat.WinUI\VideoGenerationPanel.ReadingLayout.cs'
$hanhuaPanelPath = Join-Path $root 'src\QwenLocalChat.WinUI\HanhuaPanel.xaml'
$hanhuaPanelSourcePath = Join-Path $root 'src\QwenLocalChat.WinUI\HanhuaPanel.xaml.cs'
$markdownPresenterPath = Join-Path $root 'src\QwenLocalChat.WinUI\MarkdownPresenter.cs'
$settingsPanelPath = Join-Path $root 'src\QwenLocalChat.WinUI\RuntimeSettingsPanel.xaml'
$settingsPanelSourcePath = Join-Path $root 'src\QwenLocalChat.WinUI\RuntimeSettingsPanel.xaml.cs'
$appearanceSettingsViewPath = Join-Path $root 'src\QwenLocalChat.WinUI\AppearanceSettingsView.xaml'
$appearanceSettingsViewSourcePath = Join-Path $root 'src\QwenLocalChat.WinUI\AppearanceSettingsView.xaml.cs'
$starterSettingsViewPath = Join-Path $root 'src\QwenLocalChat.WinUI\StarterSettingsView.xaml'
$workspaceIntroductionPath = Join-Path $root 'src\QwenLocalChat.WinUI\WorkspaceIntroduction.xaml'
$workspaceIntroductionSourcePath = Join-Path $root 'src\QwenLocalChat.WinUI\WorkspaceIntroduction.xaml.cs'
$workspaceMetricsPath = Join-Path $root 'src\QwenLocalChat.WinUI\WorkspaceLayoutMetrics.cs'
$starterSettingsViewSourcePath = Join-Path $root 'src\QwenLocalChat.WinUI\StarterSettingsView.xaml.cs'
$settingsStorePath = Join-Path $root 'src\QwenLocalChat.Core\SettingsStore.cs'
$readingLayoutPath = Join-Path $root 'src\QwenLocalChat.Core\ReadingLayoutPreferences.cs'
$winuiProjectPath = Join-Path $root 'src\QwenLocalChat.WinUI\QwenLocalChat.WinUI.csproj'

if (-not (Test-Path -LiteralPath $baselinePath)) {
    throw "WinUI UI baseline is missing: $baselinePath"
}
if (-not (Test-Path -LiteralPath $changeLedgerPath)) {
    throw "Existing-product change ledger is missing: $changeLedgerPath"
}

$baseline = Get-Content -Raw -Encoding UTF8 -LiteralPath $baselinePath | ConvertFrom-Json
$changeLedger = Get-Content -Raw -Encoding UTF8 -LiteralPath $changeLedgerPath | ConvertFrom-Json
[xml]$appXaml = Get-Content -Raw -Encoding UTF8 -LiteralPath $appXamlPath
[xml]$mainWindowXaml = Get-Content -Raw -Encoding UTF8 -LiteralPath $mainWindowXamlPath
[xml]$mainPage = Get-Content -Raw -Encoding UTF8 -LiteralPath $mainPagePath
[xml]$videoPanel = Get-Content -Raw -Encoding UTF8 -LiteralPath $videoPanelPath
[xml]$hanhuaPanel = Get-Content -Raw -Encoding UTF8 -LiteralPath $hanhuaPanelPath
[xml]$settingsPanel = Get-Content -Raw -Encoding UTF8 -LiteralPath $settingsPanelPath
$settingsPanelMarkup = Get-Content -Raw -Encoding UTF8 -LiteralPath $settingsPanelPath
[xml]$appearanceSettingsView = Get-Content -Raw -Encoding UTF8 -LiteralPath $appearanceSettingsViewPath
[xml]$starterSettingsView = Get-Content -Raw -Encoding UTF8 -LiteralPath $starterSettingsViewPath
[xml]$workspaceIntroduction = Get-Content -Raw -Encoding UTF8 -LiteralPath $workspaceIntroductionPath
$workspaceIntroductionSource = Get-Content -Raw -Encoding UTF8 -LiteralPath $workspaceIntroductionSourcePath
$workspaceMetricsSource = Get-Content -Raw -Encoding UTF8 -LiteralPath $workspaceMetricsPath
[xml]$winuiProject = Get-Content -Raw -Encoding UTF8 -LiteralPath $winuiProjectPath
$markdownPresenterSource = Get-Content -Raw -Encoding UTF8 -LiteralPath $markdownPresenterPath
$mainPageSource = (Get-Content -Raw -Encoding UTF8 -LiteralPath $mainPageSourcePath) + [Environment]::NewLine +
    (Get-Content -Raw -Encoding UTF8 -LiteralPath (Join-Path $root 'src\QwenLocalChat.WinUI\MainPage.ReadingLayout.cs')) + [Environment]::NewLine +
    (Get-Content -Raw -Encoding UTF8 -LiteralPath $transcriptScrollingSourcePath)
$navigationSource = Get-Content -Raw -Encoding UTF8 -LiteralPath $navigationSourcePath
$mainWindowSource = Get-Content -Raw -Encoding UTF8 -LiteralPath $mainWindowSourcePath
$videoPanelSource = (Get-Content -Raw -Encoding UTF8 -LiteralPath $videoPanelSourcePath) + [Environment]::NewLine +
    (Get-Content -Raw -Encoding UTF8 -LiteralPath $videoReadingLayoutSourcePath)
foreach ($part in @('EditorLayout','PlaybackLayout','StudioLayout')) {
    $videoPanelSource += [Environment]::NewLine + (Get-Content -Raw -Encoding UTF8 -LiteralPath (Join-Path $root "src\QwenLocalChat.WinUI\VideoGenerationPanel.$part.cs"))
}
$hanhuaPanelSource = Get-Content -Raw -Encoding UTF8 -LiteralPath $hanhuaPanelSourcePath
$settingsPanelSource = Get-Content -Raw -Encoding UTF8 -LiteralPath $settingsPanelSourcePath
$appearanceSettingsViewSource = Get-Content -Raw -Encoding UTF8 -LiteralPath $appearanceSettingsViewSourcePath
$starterSettingsViewSource = Get-Content -Raw -Encoding UTF8 -LiteralPath $starterSettingsViewSourcePath
$settingsStoreSource = Get-Content -Raw -Encoding UTF8 -LiteralPath $settingsStorePath
$readingLayoutSource = Get-Content -Raw -Encoding UTF8 -LiteralPath $readingLayoutPath

function New-XamlNamespaceManager([xml]$document) {
    $manager = [System.Xml.XmlNamespaceManager]::new($document.NameTable)
    $manager.AddNamespace('xaml', 'http://schemas.microsoft.com/winfx/2006/xaml/presentation')
    $manager.AddNamespace('x', 'http://schemas.microsoft.com/winfx/2006/xaml')
    $manager.AddNamespace('local', 'using:QwenLocalChat_WinUI')
    $manager.AddNamespace('toolkit', 'using:CommunityToolkit.WinUI.Controls')
    Write-Output -NoEnumerate $manager
}

function Require-Equal($expected, $actual, [string]$message) {
    if ([string]$expected -ne [string]$actual) {
        throw "$message Expected='$expected' Actual='$actual'"
    }
}

function Require-SolidBrushColor([xml]$document, [System.Xml.XmlNamespaceManager]$namespaceManager, [string]$key, [string]$expectedColor) {
    $brush = $document.SelectSingleNode("//xaml:SolidColorBrush[@x:Key='$key']", $namespaceManager)
    if ($null -eq $brush) { throw "Required solid brush is missing: $key" }
    Require-Equal $expectedColor $brush.Color "Solid brush color drifted: $key."
}

function Require-ResourceRedirect([xml]$document, [System.Xml.XmlNamespaceManager]$namespaceManager, [string]$key, [string]$expectedResourceKey) {
    $resource = $document.SelectSingleNode("//xaml:StaticResource[@x:Key='$key']", $namespaceManager)
    if ($null -eq $resource) { throw "Required resource redirect is missing: $key" }
    Require-equal $expectedResourceKey $resource.ResourceKey "Resource redirect drifted: $key."
}

function Forbid-ResourceKey([xml]$document, [System.Xml.XmlNamespaceManager]$namespaceManager, [string]$key) {
    $resource = $document.SelectSingleNode("//xaml:StaticResource[@x:Key='$key']", $namespaceManager)
    if ($null -ne $resource) {
        throw "Forbidden theme resource override is present: $key (use platform default ToggleSwitch hover visuals)."
    }
}

function Test-SelectableMarkdownOwners([string]$source) {
    # The field and factory names are private implementation details.  Keep the
    # contract at the two user-visible owners: the transcript body added to this
    # presenter, and the RichTextBlock returned to each table-cell Border.
    $source = [regex]::Replace($source, '(?m)^\s*//[^\r\n]*', '')
    $selectable = 'new\s+RichTextBlock\s*\{[^{}]*\bIsTextSelectionEnabled\s*=\s*true\b[^{}]*\}'
    $body = '(?s)\b(?<body>\w+)\s*=\s*' + $selectable + '\s*;[^{}]*?\bChildren\s*\.\s*Add\s*\(\s*\k<body>\s*\)'
    if (-not [regex]::IsMatch($source, $body)) { return $false }

    # Stop at the next method. A selectable code block must never stand in for a missing cell.
    foreach ($child in [regex]::Matches($source, '\bChild\s*=\s*(?<factory>\w+)\s*\(')) {
        $name = [regex]::Escape($child.Groups['factory'].Value)
        $factory = [regex]::Match($source, "(?s)\bRichTextBlock\s+$name\s*\([^)]*\)\s*\{(?<impl>.*?)(?=\}\s*(?:private|internal|public|protected|$))")
        if (-not $factory.Success) { continue }
        $impl = $factory.Groups['impl'].Value
        if ($impl -match ('\breturn\s+' + $selectable) -or
            $impl -match ('(?s)\b(?<cell>\w+)\s*=\s*' + $selectable + '.*?\breturn\s+\k<cell>\s*;')) { return $true }
    }
    return $false
}
# end Test-SelectableMarkdownOwners

$appNs = New-XamlNamespaceManager $appXaml
$windowNs = New-XamlNamespaceManager $mainWindowXaml
$pageNs = New-XamlNamespaceManager $mainPage
$videoNs = New-XamlNamespaceManager $videoPanel
$hanhuaNs = New-XamlNamespaceManager $hanhuaPanel
$settingsNs = New-XamlNamespaceManager $settingsPanel
$appearanceSettingsNs = New-XamlNamespaceManager $appearanceSettingsView
$starterSettingsNs = New-XamlNamespaceManager $starterSettingsView
$introductionNs = New-XamlNamespaceManager $workspaceIntroduction

$windowsAppSdk = $winuiProject.Project.ItemGroup.PackageReference |
    Where-Object { $_.Include -eq 'Microsoft.WindowsAppSDK' } |
    Select-Object -First 1
if ($null -eq $windowsAppSdk) { throw 'Microsoft.WindowsAppSDK package reference is missing.' }
Require-Equal '1.8.260508005' $windowsAppSdk.Version 'WinUI runtime servicing baseline drifted.'

$appTitleBar = $mainWindowXaml.SelectSingleNode("//xaml:TitleBar[@x:Name='AppTitleBar']", $windowNs)
$rootFrame = $mainWindowXaml.SelectSingleNode("//xaml:Frame[@x:Name='RootFrame']", $windowNs)
if ($null -eq $appTitleBar -or $null -eq $rootFrame) { throw 'Window chrome must expose its title bar and root frame.' }
$captionMetric = $appXaml.SelectSingleNode("//x:Double[@x:Key='WindowCaptionHeight']", $appNs)
$landingPreferredMetric = $appXaml.SelectSingleNode("//x:Double[@x:Key='WorkspaceLandingColumnPreferredWidth']", $appNs)
$landingMaximumMetric = $appXaml.SelectSingleNode("//x:Double[@x:Key='WorkspaceLandingColumnMaximumWidth']", $appNs)
$landingInsetMetric = $appXaml.SelectSingleNode("//x:Double[@x:Key='WorkspaceLandingWideInset']", $appNs)
$commandMetric = $appXaml.SelectSingleNode("//*[local-name()='GridLength' and @x:Key='WorkspaceCommandAreaHeight']", $appNs)
if ($null -eq $captionMetric -or $null -eq $landingPreferredMetric -or $null -eq $landingMaximumMetric -or $null -eq $landingInsetMetric -or $null -eq $commandMetric) {
    throw 'Shared window caption, responsive landing-column, and command-area metrics are required.'
}
Require-Equal '32' $captionMetric.InnerText 'Shared caption metric drifted.'
Require-Equal '720' $landingPreferredMetric.InnerText 'Preferred landing-column metric drifted.'
$titleRole = $baseline.workspaceVisuals.studioTitle
$studioTitle = $appXaml.SelectSingleNode("//xaml:Style[@x:Key='$($titleRole.style)']", $appNs)
Require-Equal $titleRole.sizeDip $studioTitle.SelectSingleNode("xaml:Setter[@Property='local:ReadingTypography.InterfaceSize']", $appNs).Value 'Studio titles must follow the interface scale.'
Require-Equal $titleRole.weight $studioTitle.SelectSingleNode("xaml:Setter[@Property='FontWeight']", $appNs).Value 'Studio title weight drifted.'
Require-Equal '840' $baseline.workspaceVisuals.landingMaximumDip 'Approved landing maximum changed.'
Require-Equal $baseline.workspaceVisuals.wideInspectorDip $appXaml.SelectSingleNode("//x:Double[@x:Key='WorkspaceWideInspectorWidth']", $appNs).InnerText 'Wide workbench inspector width drifted.'
Require-Equal $baseline.workspaceVisuals.landingMaximumDip $landingMaximumMetric.InnerText 'Maximum landing-column metric drifted.'
Require-Equal '96' $landingInsetMetric.InnerText 'Wide landing side inset metric drifted.'
Require-Equal '64' $commandMetric.InnerText 'Shared command-area metric drifted.'
Require-Equal '2' $appTitleBar.Attributes['Grid.RowSpan'].Value 'The transparent title bar must overlay both shell rows.'
Require-Equal '{StaticResource WindowCaptionHeight}' $appTitleBar.Height 'The title bar must use the shared caption metric.'
Require-Equal '' $appTitleBar.Title 'The custom title bar must not repeat the product wordmark.'
Require-Equal 'Transparent' $appTitleBar.Background 'The title bar must leave the pine rail visible beneath its drag strip.'
if ($null -ne $appTitleBar.SelectSingleNode('xaml:TitleBar.IconSource', $windowNs)) { throw 'The custom title bar must not repeat the application icon.' }
Require-Equal '2' $rootFrame.Attributes['Grid.RowSpan'].Value 'RootFrame must span beneath the title bar so the rail reaches the window top.'

$settingsRoles = $baseline.workspaceVisuals.settings
foreach ($role in @('currentTheme', 'compactPreview', 'profilePicker', 'videoProfile', 'saveFeedback')) {
    $id = $settingsRoles.$role
    if ([string]::IsNullOrWhiteSpace($id)) { throw "Missing settings baseline role: $role" }
    $query = "//*[@x:Name='$id' or @AutomationProperties.AutomationId='$id']"
    $nodes = if ($role -in @('currentTheme', 'compactPreview')) {
        $appearanceSettingsView.SelectNodes($query, $appearanceSettingsNs)
    } else {
        $settingsPanel.SelectNodes($query, $settingsNs)
    }
    Require-Equal 1 @($nodes).Count "Settings role must resolve to one control: $role"
}
$settingsShell = $settingsPanel.SelectSingleNode('/xaml:UserControl/xaml:Grid/xaml:Border', $settingsNs)
if ($null -eq $settingsShell) { throw 'Runtime settings panel shell is missing.' }
if ($settingsShell.HasAttribute('Width')) {
    throw 'Settings page must fill the window. A fixed Width is the old drawer.'
}
Require-Equal 'Stretch' $settingsShell.HorizontalAlignment 'Settings page must stretch across the window.'
$settingsColumn = $settingsPanel.SelectSingleNode("//xaml:Grid[@x:Name='SettingsPageColumn']", $settingsNs)
if ($null -eq $settingsColumn) { throw 'Settings page column is missing.' }
$settingsSafetyHost = $settingsColumn.ParentNode
$settingsSafetyRows = $settingsSafetyHost.SelectNodes('xaml:Grid.RowDefinitions/xaml:RowDefinition', $settingsNs)
if ($settingsSafetyRows.Count -ne 2) { throw 'Settings must reserve a structural caption-safety row before its scrollable content.' }
Require-Equal 'Auto' $settingsSafetyRows[0].Height 'Settings caption-safety row must not treat a Double resource as a GridLength.'
Require-Equal '{StaticResource WindowCaptionHeight}' $settingsSafetyRows[0].MinHeight 'Settings caption-safety row must use the same metric as MainWindow.AppTitleBar.'
Require-Equal '1' $settingsColumn.Attributes['Grid.Row'].Value 'Settings content must start beneath the caption-safety row.'
if ($settingsColumn.HasAttribute('Width') -or $settingsColumn.HorizontalAlignment -eq 'Center') {
    throw 'Settings column must stretch across the page. A fixed or centered column leaves the side bands the page rejected.'
}
Require-Equal 'Stretch' $settingsColumn.HorizontalAlignment 'Settings column must fill the window.'
Require-Equal 'Stretch' $settingsColumn.VerticalAlignment 'Settings column must fill the window height.'
if ($settingsColumn.HasAttribute('Grid.Column')) {
    throw 'Settings column must be the page itself, not a slot inside a spacer host.'
}
$fixedSlot = $settingsPanel.SelectSingleNode("//xaml:ColumnDefinition[@Width='720']", $settingsNs)
if ($null -ne $fixedSlot) { throw 'Settings page must not reserve a 720 center slot.' }
$saveActions = $settingsPanel.SelectNodes("//xaml:Button[@Click='SaveButton_Click']", $settingsNs)
if ($saveActions.Count -ne 1 -or $saveActions[0].GetAttribute('AutomationProperties.AutomationId') -ne 'HeaderSaveSettingsButton' -or
    $saveActions[0].SelectSingleNode("ancestor::xaml:ScrollViewer", $settingsNs)) {
    throw 'Settings needs a single fixed Save action that remains reachable on long pages.'
}
foreach ($actionId in @('ResetSettingsButton', 'SettingsDiscardConfirmBar')) {
    $insideScroll = $settingsPanel.SelectSingleNode("//xaml:ScrollViewer[@x:Name='SettingsContentScrollViewer']//*[@AutomationProperties.AutomationId='$actionId']", $settingsNs)
    if ($null -eq $insideScroll) {
        throw "Settings action '$actionId' must be inside SettingsContentScrollViewer. Coverage is checked on the open window by verify-settings-layout.ps1."
    }
}
$settingsCardStack = $settingsPanel.SelectSingleNode("//xaml:StackPanel[@x:Name='SettingsCardStack']", $settingsNs)
if ($null -eq $settingsCardStack) { throw 'Settings scroll content must be the Gallery card stack.' }
Require-Equal 'Stretch' $settingsCardStack.HorizontalAlignment 'Settings column must fill the central page column.'
$settingsScroll = $settingsPanel.SelectSingleNode("//xaml:ScrollViewer[@x:Name='SettingsContentScrollViewer']", $settingsNs)
if ($null -eq $settingsScroll) { throw 'Settings content scroll owner is missing.' }
$headerStack = $settingsPanel.SelectSingleNode("//xaml:StackPanel[@x:Name='SettingsHeaderStack']", $settingsNs)
if ($null -eq $headerStack) { throw 'Settings header stack is missing.' }
Require-Equal 'Stretch' $headerStack.HorizontalAlignment 'Settings header must match the card column width.'
$settingsPageColumn = $headerStack.ParentNode
Require-Equal '1440' $settingsPageColumn.MaxWidth 'The outer settings host must use the 1440-DIP workspace cap, including its padding.'
Require-Equal '20,24,20,24' $settingsPageColumn.Padding 'Settings keeps 24 DIP below the caption and shares the original inset with the scrollbar.'
Require-Equal '20,0' $headerStack.Margin 'Header must align with the card edges.'
Require-Equal $headerStack.Margin $settingsCardStack.Margin 'Settings cards must leave the same gutter as the header.'
Require-Equal '12' $settingsPageColumn.RowSpacing 'Settings header and content must retain the compact section gap.'
Require-Equal 'Disabled' $settingsScroll.HorizontalScrollMode 'Settings scroll must measure the column with the viewport width.'
$settingsCards = $settingsPanel.SelectNodes('//toolkit:SettingsCard', $settingsNs)
if ($settingsCards.Count -lt 8) { throw 'Settings page must use Gallery SettingsCard rows.' }
foreach ($combo in $settingsPanel.SelectNodes('//xaml:ComboBox', $settingsNs)) {
    if ($combo.HorizontalAlignment -eq 'Stretch') {
        throw "Settings ComboBox '$($combo.Name)' must keep its own width. Gallery does not stretch the dropdown."
    }
}
$startupCard = $settingsPanel.SelectSingleNode("//toolkit:SettingsCard[.//xaml:ComboBox[@x:Name='StartupPageBox']]", $settingsNs)
if ($null -eq $startupCard) { throw 'Startup page combo must sit in a SettingsCard, with the label on the left.' }

$settingsNumbers = $settingsPanel.SelectNodes('//xaml:NumberBox', $settingsNs)
if ($settingsNumbers.Count -eq 0) { throw 'Runtime settings panel must expose NumberBox controls.' }
foreach ($numberBox in $settingsNumbers) {
    Require-Equal 'Inline' $numberBox.SpinButtonPlacementMode "Settings NumberBox '$($numberBox.Name)' must not create a Compact Popup."
    Require-Equal '{StaticResource CompactSettingsNumberBoxStyle}' $numberBox.Style "Settings NumberBox '$($numberBox.Name)' must use the compact width contract."
}
$settingsTextBoxes = $settingsPanel.SelectNodes('//xaml:TextBox', $settingsNs)
foreach ($textBox in $settingsTextBoxes) {
    Require-Equal '{StaticResource CompactSettingsTextBoxStyle}' $textBox.Style "Settings TextBox '$($textBox.Name)' must use the compact width contract."
}
# Identify by XAML type. Explicit validation focus on an invalid text field
# is safe, while focusing any NumberBox (even without a Box suffix) is not.
foreach ($numberBox in $settingsNumbers) {
    $field = $numberBox.GetAttribute('Name', 'http://schemas.microsoft.com/winfx/2006/xaml')
    if ($field -and $settingsPanelSource -match ('\b' + [regex]::Escape($field) + '\s*\.\s*Focus\s*\(')) {
        throw "Opening settings must not programmatically focus a NumberBox ($field) and create transient spin-button UI."
    }
}

$settingsHost = $mainPage.SelectSingleNode("//local:RuntimeSettingsPanel[@x:Name='SettingsPanel']", $pageNs)
if ($null -eq $settingsHost) { throw 'Runtime settings host is missing.' }
Require-Equal '0' $settingsHost.Opacity 'Closed settings must remain loaded and become transparent.'
Require-Equal 'False' $settingsHost.IsHitTestVisible 'Closed settings must not intercept pointer input.'
Require-Equal 'False' $settingsHost.IsEnabled 'Closed settings descendants must release keyboard focus.'
if ($settingsHost.HasAttribute('Visibility')) {
    throw 'Runtime settings must not use Visibility to detach its control tree.'
}
if ($settingsPanelSource -match '(?m)^\s*Visibility\s*=') {
    throw 'Runtime settings panel itself must not detach with Visibility changes.'
}
$settingsScrim = $settingsPanel.SelectSingleNode("//xaml:Rectangle[@x:Name='Scrim']", $settingsNs)
if ($null -ne $settingsScrim) { throw 'Settings page must not keep a scrim. Blank clicks are not a close path.' }
if ($settingsPanelSource -match 'Scrim_Tapped' -or $settingsPanelSource -match 'Scrim\.IsHitTestVisible\s*=\s*true') {
    throw 'Settings page must not close when the blank page is clicked.'
}

function Require-StringList($value, [string]$message) {
    $items = @($value)
    if ($items.Count -eq 0 -or @($items | Where-Object { [string]::IsNullOrWhiteSpace([string]$_) }).Count -gt 0) {
        throw $message
    }
}

Require-Equal '1' $changeLedger.schema_version 'Existing-product change ledger schema drifted.'
Require-StringList $changeLedger.baseline_paths 'Change ledger must name the product baseline.'
Require-StringList $changeLedger.affected_surfaces 'Change ledger must list affected surfaces.'
Require-StringList $changeLedger.acceptance 'Change ledger must map claims to evidence.'

$requiredSurfaceIds = @('shared-shell', 'chat-composer', 'video-composer', 'video-preview', 'settings-drawer', 'exit-overlay', 'model-profiles', 'video-workflow')
$surfaceIds = @($changeLedger.affected_surfaces | ForEach-Object { [string]$_.id })
foreach ($surfaceId in $requiredSurfaceIds) {
    if ($surfaceId -notin $surfaceIds) { throw "Change ledger is missing affected surface: $surfaceId" }
}
foreach ($surface in @($changeLedger.affected_surfaces)) {
    Require-StringList $surface.preserve "Change ledger surface '$($surface.id)' must declare preserved relations."
    Require-StringList $surface.change_kinds "Change ledger surface '$($surface.id)' must classify the change."
}

$requiredEvidenceKinds = @('static', 'functional', 'real-window', 'temporal', 'runtime', 'artifact-identity')
$evidenceKinds = @($changeLedger.acceptance | ForEach-Object { [string]$_.kind })
foreach ($evidenceKind in $requiredEvidenceKinds) {
    if ($evidenceKind -notin $evidenceKinds) { throw "Change ledger is missing acceptance evidence: $evidenceKind" }
}

$saveVideoContract = @($changeLedger.runtime_contracts | Where-Object { $_.integration -eq 'ComfyUI SaveVideo' }) | Select-Object -First 1
if ($null -eq $saveVideoContract) { throw 'Change ledger must retain the ComfyUI SaveVideo runtime contract.' }
foreach ($requiredInput in @('format', 'codec')) {
    if ($requiredInput -notin @($saveVideoContract.required_inputs)) {
        throw "ComfyUI SaveVideo contract is missing required input: $requiredInput"
    }
}
if ($changeLedger.baseline_update.changed -eq $true -and [string]::IsNullOrWhiteSpace([string]$changeLedger.baseline_update.approval_reference)) {
    throw 'A design baseline change requires an explicit user approval reference.'
}
$compactNumberStyle = $appXaml.SelectSingleNode("//xaml:Style[@x:Key='CompactSettingsNumberBoxStyle']", $appNs)
if ($null -eq $compactNumberStyle) { throw 'CompactSettingsNumberBoxStyle must live in application resources so dynamically loaded settings content can resolve it.' }
Require-Equal 'Top' $compactNumberStyle.SelectSingleNode("xaml:Setter[@Property='VerticalAlignment']", $appNs).Value 'Compact settings numbers must top-align inside two-column Auto rows.'
$compactTextStyle = $appXaml.SelectSingleNode("//xaml:Style[@x:Key='CompactSettingsTextBoxStyle']", $appNs)
if ($null -eq $compactTextStyle) { throw 'CompactSettingsTextBoxStyle must live in application resources so dynamically loaded settings content can resolve it.' }
if ($mainPageSource -notmatch 'SettingsButton\.Focus\s*\(') {
    throw 'Settings dismissal must transfer focus back to the main page before hiding interaction.'
}

$bodyStyle = $appXaml.SelectSingleNode("//xaml:Style[@x:Key='$($baseline.typography.transcriptBodyStyle)']", $appNs)
if ($null -eq $bodyStyle) { throw "Transcript body style is missing: $($baseline.typography.transcriptBodyStyle)" }

$fontSize = $bodyStyle.SelectSingleNode("xaml:Setter[@Property='FontSize']", $appNs).Value
$lineHeight = $bodyStyle.SelectSingleNode("xaml:Setter[@Property='LineHeight']", $appNs).Value
$fontFamily = $bodyStyle.SelectSingleNode("xaml:Setter[@Property='FontFamily']", $appNs).Value
Require-Equal $baseline.typography.transcriptBodyFontSize $fontSize 'Transcript body font size drifted.'
Require-Equal $baseline.typography.transcriptBodyLineHeight $lineHeight 'Transcript body line height drifted.'
Require-Equal $baseline.typography.transcriptBodyFontFamily $fontFamily 'Transcript body font family drifted.'

$statusStyle = $appXaml.SelectSingleNode("//xaml:Style[@x:Key='$($baseline.typography.statusTextStyle)']", $appNs)
if ($null -eq $statusStyle) { throw "Status text style is missing: $($baseline.typography.statusTextStyle)" }
$statusFontFamily = $statusStyle.SelectSingleNode("xaml:Setter[@Property='FontFamily']", $appNs).Value
Require-Equal $baseline.typography.statusFontFamily $statusFontFamily 'Status font family drifted.'

$transcript = $mainPage.SelectSingleNode("//xaml:ListView[@x:Name='TranscriptList']", $pageNs)
if ($null -eq $transcript) { throw 'TranscriptList is missing.' }
$chatComposerHost = $mainPage.SelectSingleNode("//local:WorkspaceSurface[@x:Name='ChatComposerHost']", $pageNs)
$chatTranscriptHost = $mainPage.SelectSingleNode("//local:WorkspaceSurface[@x:Name='ChatTranscriptHost']", $pageNs)
if ($null -eq $chatTranscriptHost -or $null -eq $chatComposerHost) { throw 'Chat transcript or composer host is missing.' }
if ($null -ne $chatTranscriptHost.Attributes['MaxWidth'] -or $null -ne $chatComposerHost.Attributes['MaxWidth']) {
    throw 'Chat outer frames must inherit the shared workspace width; readable line length belongs to the named reading columns.'
}
Require-Equal 'Stretch' $chatTranscriptHost.HorizontalAlignment 'Chat transcript surface must continue to fill the shared workspace beyond the reading-column cap.'
foreach ($obsolete in @('UseMemosToggle','SaveLogsToggle','OpenLogsButton','ChatWideReadingItem')) {
    if ($mainPage.SelectSingleNode("//*[@x:Name='$obsolete' or @AutomationProperties.AutomationId='$obsolete']", $pageNs)) {
        throw "This global preference or diagnostic belongs in settings: $obsolete"
    }
}

$markdownPresenter = $transcript.SelectSingleNode(".//local:MarkdownPresenter", $pageNs)
if ($null -eq $markdownPresenter) { throw 'Transcript MarkdownPresenter is missing or is not bound to message text.' }
$markdownBinding = $markdownPresenter.Attributes['Text'].Value
if ($markdownBinding -notin @('{x:Bind Text}', '{x:Bind Text, Mode=OneWay}')) {
    throw "Transcript MarkdownPresenter has an unsupported message binding: $markdownBinding"
}
if (-not (Test-SelectableMarkdownOwners $markdownPresenterSource)) {
    throw 'MarkdownPresenter must keep independently selectable RichTextBlock owners for the transcript body and table cells.'
}
$streamingText = $transcript.SelectSingleNode(".//xaml:TextBlock[@Visibility='{x:Bind StreamingVisibility, Mode=OneWay}']", $pageNs)
if ($null -eq $streamingText -or $streamingText.IsTextSelectionEnabled -ne 'True') {
    throw 'Streaming replies must use one selectable plain-text owner before final Markdown presentation.'
}

$copyButton = $markdownPresenter.SelectSingleNode("parent::xaml:Grid/parent::xaml:Border/following-sibling::local:ChipWrapPanel[@Visibility='{x:Bind CopyVisibility, Mode=OneWay}']/local:MessageCopyButton[@AutomationProperties.AutomationId='{x:Bind CopyAutomationId}']", $pageNs)
if ($null -eq $copyButton) { throw 'Message copy must be available in the action row after the body of the turn.' }
Require-Equal '{x:Bind Text, Mode=OneWay}' $copyButton.CopyText 'Copy must receive the current message, including newly generated text.'
Require-Equal '{x:Bind CopyLabel}' $copyButton.AutomationLabel 'Message copy must expose whether it copies a reply or a question.'
Require-Equal '{StaticResource CopyMessageTextButtonStyle}' $copyButton.Style 'The reply copy label needs an auto-width button.'
Require-Equal ([string][char]0xE8C8) $copyButton.IconGlyph 'The footer copy action must expose the compact copy glyph.'
Require-Equal '{x:Bind CompactCopy}' $copyButton.IconOnly 'Only the question uses an icon-only copy action.'
foreach ($border in $transcript.SelectNodes('.//xaml:Border[@Padding]', $pageNs)) {
    if ($border.Padding -match '(^|,)(36|40|96)(,|$)') {
        throw 'Transcript prose must not retain a persistent copy gutter beside prose or code.'
    }
}
if ($markdownPresenterSource -match 'new GridLength\(40\)|codeCopyGutter') {
    throw 'Markdown code must not reserve a dedicated copy gutter.'
}

$navigationRail = $mainPage.SelectSingleNode("//xaml:Grid[@x:Name='TranscriptNavigationRail']", $pageNs)
if ($null -eq $navigationRail) { throw 'Transcript navigation rail is missing.' }
$latestNavigation = $mainPage.SelectSingleNode("//*[@AutomationProperties.AutomationId='GoToLatestTranscriptButton']", $pageNs)
if ($null -eq $latestNavigation) { throw 'Transcript navigation rail must retain the return-to-latest action.' }
$railActions = $mainPage.SelectSingleNode("//xaml:StackPanel[@x:Name='TranscriptRailActions']", $pageNs)
if ($null -eq $railActions -or $null -eq $railActions.SelectSingleNode("ancestor::xaml:Grid[@x:Name='TranscriptNavigationRail']", $pageNs)) {
    throw 'Hover copy actions must be hosted by the right-side transcript navigation rail.'
}
if ([int]$railActions.GetAttribute('Grid.Row') -le [int]$latestNavigation.GetAttribute('Grid.Row')) {
    throw 'Hover copy actions must stay below the return-to-latest navigation action.'
}
$fixedActionSlots = @($railActions.SelectNodes('xaml:Border', $pageNs))
if ($fixedActionSlots.Count -ne 2) { throw 'The fixed rail must reserve one slot for whole-message copy and one for code copy.' }
foreach ($slot in $fixedActionSlots) {
    Require-Equal '32' $slot.Height 'A fixed rail copy slot must keep its height while its icon is hidden.'
    Require-Equal 'Transparent' $slot.Background 'A fixed rail copy slot must not paint over the reading surface.'
}
$legacyActionLayer = $mainPage.SelectSingleNode("//*[@x:Name='TranscriptMessageActionLayer']", $pageNs)
if ($null -ne $legacyActionLayer) { throw 'Hover copy actions must not remain in a message-edge overlay.' }

$visibleReadingCopy = $mainPage.SelectSingleNode("//*[@AutomationProperties.AutomationId='TranscriptVisibleMessageCopyAction']", $pageNs)
if ($null -eq $visibleReadingCopy) {
    throw 'A long reply needs a whole-message copy action for its body-hover state.'
}
$visibleReadingHost = $visibleReadingCopy.SelectSingleNode('parent::xaml:Border', $pageNs)
Require-Equal 'Transparent' $visibleReadingHost.Background 'The visible reading copy action must not cover prose with an opaque surface.'
if ($null -eq $visibleReadingHost.SelectSingleNode("parent::xaml:StackPanel[@x:Name='TranscriptRailActions']", $pageNs)) {
    throw 'The whole-message hover copy action must be in the fixed rail action slot.'
}
Require-Equal 'Collapsed' $visibleReadingCopy.Visibility 'The body-hover copy action must be absent until the pointer enters its message.'
$visibleCodeCopy = $mainPage.SelectSingleNode("//*[@AutomationProperties.AutomationId='TranscriptVisibleCodeCopyAction']", $pageNs)
if ($null -eq $visibleCodeCopy) {
    throw 'A long code block needs its own body-hover copy action.'
}
if ($null -eq $visibleCodeCopy.SelectSingleNode("ancestor::xaml:StackPanel[@x:Name='TranscriptRailActions']", $pageNs)) {
    throw 'The code hover copy action must be in the fixed rail action slot.'
}
Require-Equal 'Collapsed' $visibleCodeCopy.Visibility 'The code hover copy action must be absent until its code block is under the pointer.'
foreach ($action in @($visibleReadingCopy, $visibleCodeCopy)) {
    Require-Equal '{StaticResource CopyMessageButtonStyle}' $action.Style 'Body-hover copy actions must remain compact icons.'
    Require-Equal 'True' $action.IconOnly 'Body-hover copy actions must not reserve a visible text label.'
    if ([string]::IsNullOrWhiteSpace($action.IconGlyph)) {
        throw 'Body-hover copy actions need a compact glyph.'
    }
}
Require-Equal ([string][char]0xE8C8) $visibleReadingCopy.IconGlyph 'Whole-message body-hover copy must use the copy glyph.'
foreach ($handler in @('TranscriptHost_PointerMoved', 'TranscriptHost_PointerExited', 'RefreshTranscriptHoveredMessageAction')) {
    if ($mainPageSource -notmatch [regex]::Escape($handler)) {
        throw "Message-body copy must route pointer ownership through $handler."
    }
}
if ($mainPageSource -match 'reserved left gutter|actionWidth.*96|CopyMessageTextButtonStyle') {
    throw 'Message-body copy must not retain the permanent text-gutter implementation.'
}
foreach ($railShortcut in @(
    @{ Id = 'ChatModeItem'; Key = 'Number1' },
    @{ Id = 'VideoModeItem'; Key = 'Number2' },
    @{ Id = 'HanhuaModeItem'; Key = 'Number3' },
    @{ Id = 'ImageDockButton'; Key = 'Number4' }
)) {
    $railItem = $mainPage.SelectSingleNode("//*[@AutomationProperties.AutomationId='$($railShortcut.Id)']", $pageNs)
    $accelerator = $railItem.SelectSingleNode('xaml:ListViewItem.KeyboardAccelerators/xaml:KeyboardAccelerator', $pageNs)
    if ($null -eq $accelerator) { throw "Left-rail item $($railShortcut.Id) must own its shortcut hint." }
    Require-Equal $railShortcut.Key $accelerator.Key "Left-rail item $($railShortcut.Id) shortcut key drifted."
}

$readAction = $markdownPresenter.SelectSingleNode("parent::xaml:Grid/parent::xaml:Border/following-sibling::local:ChipWrapPanel[@Visibility='{x:Bind CopyVisibility, Mode=OneWay}']/xaml:Button[@AutomationProperties.AutomationId='AssistantMessageReadAction']", $pageNs)
if ($null -eq $readAction) { throw 'Assistant replies must retain the adjacent full-response reading action.' }
Require-Equal '{x:Bind ReadVisibility, Mode=OneWay}' $readAction.Visibility 'The full-response reading action must belong only to assistant replies.'
Require-Equal '{x:Bind}' $readAction.Tag 'The reading action must stay bound to the response it opens.'

# Glyph-only actions need a pointer description as well as an accessibility name.
# These controls deliberately have no visible label at normal density.
foreach ($action in @(
    @{ Document = $mainPage; Namespace = $pageNs; Id = 'EditUserMessageButton' },
    @{ Document = $mainPage; Namespace = $pageNs; Id = 'ChatInputInfoButton' },
    @{ Document = $videoPanel; Namespace = $videoNs; Id = 'VideoPreviewSizeButton' }
)) {
    $element = $action.Document.SelectSingleNode("//*[@AutomationProperties.AutomationId='$($action.Id)']", $action.Namespace)
    if ($null -eq $element) { throw "Glyph-only action is missing: $($action.Id)" }
    if ([string]::IsNullOrWhiteSpace($element.GetAttribute('AutomationProperties.Name'))) {
        throw "Glyph-only action needs an accessibility name: $($action.Id)"
    }
    if ([string]::IsNullOrWhiteSpace($element.GetAttribute('ToolTipService.ToolTip'))) {
        throw "Glyph-only action needs a hover description: $($action.Id)"
    }
}

$bodyStyleTarget = $bodyStyle.Attributes['TargetType'].Value
Require-Equal 'RichTextBlock' $bodyStyleTarget 'Markdown transcript style must target RichTextBlock.'

$input = $mainPage.SelectSingleNode("//xaml:TextBox[@x:Name='InputBox']", $pageNs)
if ($null -eq $input) { throw 'InputBox is missing.' }
$composerInputStyle = $appXaml.SelectSingleNode("//xaml:Style[@x:Key='ComposerInputTextBoxStyle']", $appNs)
if ($null -eq $composerInputStyle) { throw 'Shared composer input typography is missing.' }
Require-Equal $baseline.typography.inputFontSize $composerInputStyle.SelectSingleNode("xaml:Setter[@Property='FontSize']", $appNs).Value 'Input font size drifted.'
Require-Equal '{StaticResource ComposerInputTextBoxStyle}' $input.Style 'Chat input must use the shared composer typography.'
Require-Equal '{StaticResource WorkspaceComposerBodyMinHeight}' $input.MinHeight 'Chat edit region must share the workspace body minimum.'
Require-Equal $baseline.interaction.chatComposerLayout.inputMaxHeight $input.MaxHeight 'Chat input must keep the approved internal-scroll cap.'

$modeSelector = $mainPage.SelectSingleNode("//xaml:ListView[@x:Name='ModeSelector']", $pageNs)
if ($null -eq $modeSelector) { throw 'Workspace rail must expose ModeSelector as a native ListView.' }
$rail = $mainPage.SelectSingleNode("//xaml:Grid[@x:Name='WorkspaceRail']", $pageNs)
if ($null -eq $rail -or $rail.Background -ne '{StaticResource RailBrush}') { throw 'WorkspaceRail must be bound to the runtime appearance rail brush.' }
Require-SolidBrushColor $appXaml $appNs 'RailBrush' '#183C35'
foreach ($brush in @('RailTextBrush', 'RailSecondaryTextBrush', 'RailSelectedBrush', 'RailDividerBrush', 'RailActionBrush', 'UserMessageBrush', 'VideoGuideBrush', 'HanhuaMarkBrush')) {
    if ($null -eq $appXaml.SelectSingleNode("//xaml:SolidColorBrush[@x:Key='$brush']", $appNs)) {
        throw "Runtime appearance brush is missing: $brush"
    }
}
if (-not (Test-Path -LiteralPath $appearanceThemePath) -or
    (Get-Content -Raw -Encoding utf8 $appearanceThemePath) -notmatch 'static void Apply\(AppearanceColors colors\)') {
    throw 'WinUI appearance engine must expose AppearanceTheme.Apply(AppearanceColors colors).'
}
$railColumn = $mainPage.SelectSingleNode("//xaml:ColumnDefinition[@x:Name='RailColumn']", $pageNs)
if ($null -eq $railColumn -or [int]$railColumn.Width -lt 186 -or [int]$railColumn.Width -gt 200) {
    throw 'Wide WorkspaceRail width must remain within 186–200 DIP.'
}
foreach ($id in @('ChatModeItem', 'VideoModeItem', 'HanhuaModeItem', 'ImageDockButton')) {
    if ($null -eq $modeSelector.SelectSingleNode(".//*[@x:Name='$id']", $pageNs)) { throw "Rail mode item is missing: $id" }
}
$settingsButton = $rail.SelectSingleNode(".//xaml:Button[@x:Name='SettingsButton']", $pageNs)
if ($null -eq $settingsButton -or $settingsButton.ParentNode.Attributes['Grid.Row'].Value -ne '4') {
    throw 'WorkspaceRail must keep SettingsButton as its single bottom settings entry.'
}
if ($null -ne $videoPanel.SelectSingleNode("//*[@AutomationProperties.AutomationId='SettingsButton']", $videoNs) -or
    $null -ne $hanhuaPanel.SelectSingleNode("//*[@AutomationProperties.AutomationId='SettingsButton']", $hanhuaNs)) {
    throw 'Video and hanhua must not duplicate the shared rail settings command.'
}
$recentStrip = $mainPage.SelectSingleNode("//*[@x:Name='RecentChatStrip']", $pageNs)
if ($null -eq $recentStrip) { throw 'All four homes need the same recent history strip.' }
$recentCommands = @{
    ResumeRecentChat = 'ResumeRecentChat_Click'
    SecondRecentChat = 'ResumeRecentChat_Click'
    BrowseRecentChats = 'ShowChatSessions_Click'
    ImageContinueShortcut = 'ImageStoryIdea_Click'
}
foreach ($pair in $recentCommands.GetEnumerator()) {
    $entries = $recentStrip.SelectNodes(".//xaml:Button[@AutomationProperties.AutomationId='$($pair.Key)']", $pageNs)
    if ($entries.Count -ne 1 -or $entries[0].Click -ne $pair.Value) {
        throw "Opening an original, browsing all records and continuing a picture require separate commands: $($pair.Key)"
    }
}
$workspaceColumnWidth = $appXaml.SelectSingleNode("//x:Double[@x:Key='WorkspaceColumnWidth']", $appNs)
if ($null -eq $workspaceColumnWidth) { throw 'WorkspaceColumnWidth is missing.' }
Require-Equal '1440' $workspaceColumnWidth.InnerText 'The shared desktop workspace must retain its confirmed 1440-DIP maximum width.'
$workspaceLayoutHost = $mainPage.SelectSingleNode("//xaml:Grid[@x:Name='WorkspaceLayoutHost']", $pageNs)
if ($null -eq $workspaceLayoutHost) { throw 'The shell must expose one WorkspaceLayoutHost for page content.' }
Require-Equal '{StaticResource WorkspaceColumnWidth}' $workspaceLayoutHost.MaxWidth 'The shared desktop workspace must use WorkspaceColumnWidth.'
Require-Equal 'Stretch' $workspaceLayoutHost.HorizontalAlignment 'The shared desktop workspace must stretch until its common maximum width.'
Require-Equal '24,14,24,16' $workspaceLayoutHost.Margin 'The shared desktop workspace must keep its content margins.'
$pageRows = $mainPage.SelectNodes('/xaml:Page/xaml:Grid/xaml:Grid/xaml:Grid.RowDefinitions/xaml:RowDefinition', $pageNs)
if ($pageRows.Count -ne 6) { throw 'The workspace must reserve an adaptive row for model controls.' }
Require-Equal 'Auto' $pageRows[5].Height 'The model footer must collapse when the picker fits in the composer.'
Require-Equal 'Auto' $pageRows[2].Height 'Composer row must follow the bounded adaptive editor height.'
Require-Equal '0' $pageRows[3].Height 'Chat landing tail row must collapse outside an empty chat.'
Require-Equal '{StaticResource WorkspaceCommandAreaHeight}' $pageRows[4].Height 'Footer budget must use the shared command-area metric.'
if ($null -eq $mainPage.SelectSingleNode("//xaml:RowDefinition[@x:Name='ChatLandingTailRow']", $pageNs)) {
    throw 'ChatLandingTailRow is missing.'
}
$chatComposer = $mainPage.SelectSingleNode("//local:WorkspaceSurface[@x:Name='ChatComposerHost']", $pageNs)
$chatComposerLayout = $baseline.interaction.chatComposerLayout
Require-Equal '{StaticResource ComposerSurfaceStyle}' $chatComposer.Style 'Chat composer must retain the shared composer surface treatment.'
if ($chatComposer.HasAttribute('Padding')) { throw 'Chat composer must inherit ComposerSurfaceStyle padding so all three input cards share one edge rhythm.' }
$chatComposerRows = $chatComposer.SelectNodes('xaml:Grid/xaml:Grid.RowDefinitions/xaml:RowDefinition', $pageNs)
if ($chatComposerRows.Count -ne 2 -or $chatComposerRows[0].Height -ne '*' -or $chatComposerRows[1].Height -ne 'Auto') {
    throw 'Chat must allot manual height to the editor and keep a content-sized action row.'
}
if ($null -ne $chatComposer.SelectSingleNode(".//*[@x:Name='ChatPromptLabel' or @x:Name='ChatComposerHeader' or @x:Name='ChatComposerHintRow']", $pageNs)) {
    throw 'Chat composer must not restore a fixed title, header, or hint row.'
}
$chatInputReadingColumn = $chatComposer.SelectSingleNode(".//xaml:ColumnDefinition[@x:Name='ChatInputReadingColumn']", $pageNs)
if ($null -eq $chatInputReadingColumn) { throw 'Chat composer must retain its named reading column.' }
$chatInputContainer = $input.ParentNode
if ($chatInputContainer.Attributes['Grid.ColumnSpan'].Value -ne '2' -or $chatInputContainer.Attributes['Grid.Row'].Value -ne '0') {
    throw 'Chat input and attachments must live in the first composer row spanning both columns.'
}
$chatAttachments = $chatComposer.SelectSingleNode(".//xaml:GridView[@x:Name='ChatAttachmentsHost']", $pageNs)
if ($null -eq $chatAttachments -or $chatAttachments.SelectSingleNode("ancestor::*[@Grid.Row='0'][@Grid.ColumnSpan='2']", $pageNs) -eq $null) {
    throw 'Chat attachment list must remain with the first-row reading input.'
}
$chatTools = $chatComposer.SelectSingleNode(".//*[@x:Name='$($chatComposerLayout.toolsName)']", $pageNs)
$chatSubmitActions = $chatComposer.SelectSingleNode(".//*[@x:Name='$($chatComposerLayout.submitActionsName)']", $pageNs)
if ($null -eq $chatTools -or $chatTools.Attributes['Grid.Row'].Value -ne '1' -or $null -eq $chatSubmitActions -or $chatSubmitActions.Attributes['Grid.Row'].Value -ne '1' -or $chatSubmitActions.Attributes['Grid.Column'].Value -ne '1') {
    throw 'Chat tools and submit actions must occupy the second row, with submit actions at its right edge.'
}
$chatAttach = $chatTools.SelectSingleNode(".//xaml:Button[@x:Name='AttachChatFileButton']", $pageNs)
$chatExpand = $chatSubmitActions.SelectSingleNode(".//xaml:Button[@x:Name='ExpandChatInputButton']", $pageNs)
$chatInfo = $chatTools.SelectSingleNode(".//xaml:Button[@x:Name='$($chatComposerLayout.infoButtonName)']", $pageNs)
if ($null -eq $chatAttach -or $null -eq $chatExpand -or $null -eq $chatInfo) {
    throw 'Chat composer must retain attachment and information tools plus the right-edge expand action.'
}
if ($null -eq $chatInfo.SelectSingleNode('xaml:Button.Flyout', $pageNs)) { throw 'Chat input information must be available on demand in a Flyout.' }
$chatMeta = $chatInfo.SelectSingleNode(".//xaml:TextBlock[@x:Name='ChatComposerMetaText']", $pageNs)
if ($null -eq $chatMeta) { throw 'Chat input information Flyout must own the context and output metadata.' }
Require-Equal '{StaticResource ComposerMetaTextStyle}' $chatMeta.Style 'Chat metadata must use shared composer summary typography.'
if ($null -eq $chatSubmitActions.SelectSingleNode(".//xaml:Button[@x:Name='ContinueButton']", $pageNs) -or
    $null -eq $chatSubmitActions.SelectSingleNode(".//xaml:Button[@x:Name='SendButton']", $pageNs)) {
    throw 'Chat submit action group must retain continue and send.'
}
if ($null -ne $chatExpand.SelectSingleNode('xaml:Button.Flyout', $pageNs)) { throw 'Chat expanded editor must not use an edge-constrained Flyout.' }
$expandedEditor = $mainPage.SelectSingleNode("//xaml:Grid[@x:Name='ExpandedEditorOverlay']", $pageNs)
if ($null -eq $expandedEditor) { throw 'Chat and video must share an application-owned expanded editor overlay.' }
$expandedEditorBorder = $expandedEditor.SelectSingleNode('xaml:Border', $pageNs)
if ($expandedEditorBorder.HasAttribute('Width')) { throw 'Expanded editor must not keep a fixed width that clips at narrow window sizes.' }
Require-Equal '780' $expandedEditorBorder.MaxWidth 'Expanded editor must retain its confirmed maximum reading width.'
Require-Equal 'Stretch' $expandedEditorBorder.HorizontalAlignment 'Expanded editor must contract with a narrow window while preserving its maximum width.'
Require-Equal '22' $expandedEditorBorder.Margin 'Expanded editor must preserve a narrow-window safety margin.'
Require-Equal 'Stretch' $expandedEditorBorder.VerticalAlignment 'Expanded editor must make use of available height.'
Require-Equal '650' $expandedEditorBorder.MaxHeight 'Keep a readable, bounded prompt and details area.'
$expandedText = $expandedEditor.SelectSingleNode(".//xaml:TextBox[@x:Name='ExpandedEditorText']", $pageNs)
Require-Equal 'Disabled' $expandedText.Attributes['ScrollViewer.HorizontalScrollBarVisibility'].Value 'Expanded editor must never require a bottom horizontal scrollbar.'
$videoHost = $mainPage.SelectSingleNode("//xaml:Grid[@x:Name='VideoModeHost']/local:VideoGenerationPanel[@x:Name='HostedVideo']", $pageNs)
if ($null -eq $videoHost) { throw 'Video mode must remain inside the shared page shell so the mode selector stays reachable.' }
$videoModeHost = $mainPage.SelectSingleNode("//xaml:Grid[@x:Name='VideoModeHost']", $pageNs)
if ($videoModeHost.HasAttribute('Padding')) { throw 'Video mode host must not introduce bottom padding that misaligns the shared footer.' }
$hanhuaHost = $mainPage.SelectSingleNode("//xaml:Grid[@x:Name='HanhuaModeHost']/local:HanhuaPanel[@x:Name='HostedTranslation']", $pageNs)
if ($null -eq $hanhuaHost) { throw 'Hanhua mode must remain inside the shared page shell so the mode selector stays reachable.' }
foreach ($panel in @($videoHost, $hanhuaHost)) {
    Require-Equal 'False' $panel.GetAttribute('Load', 'http://schemas.microsoft.com/winfx/2006/xaml') 'Inactive workspaces must stay deferred until requested.'
}
$hanhuaModeHost = $mainPage.SelectSingleNode("//xaml:Grid[@x:Name='HanhuaModeHost']", $pageNs)
if ($hanhuaModeHost.HasAttribute('Padding')) { throw 'Hanhua mode host must not introduce bottom padding that misaligns the shared footer.' }
if ($mainPageSource -notmatch 'SelectedWorkspace == ChatModeItem') {
    throw 'Chat visibility must key off the selected chat mode item, not merely not-video.'
}
if ($mainPageSource -notmatch 'HanhuaPanel\?\.IsBusy == true' -or $mainPageSource -notmatch 'PrepareForHanhuaGpuAsync') {
    throw 'Main page must arbitrate chat/video against an in-flight hanhua job.'
}

foreach ($automationId in @('VideoPromptInput', 'VideoPresetText', 'VideoDurationSummaryText', 'VideoJobStatus', 'VideoJobProgress', 'StartVideoButton', 'CancelVideoButton', 'OpenVideoOutputButton', 'VideoPreview')) {
    $node = $videoPanel.SelectSingleNode("//*[@AutomationProperties.AutomationId='$automationId']", $videoNs)
    if ($null -eq $node) { throw "Required video control is missing: $automationId" }
}
$videoExpand = $videoPanel.SelectSingleNode("//*[@AutomationProperties.AutomationId='ExpandVideoInputButton']", $videoNs)
if ($null -eq $videoExpand) { throw 'Video composer must expose the shared expand-editor action.' }
if ($null -ne $videoExpand.SelectSingleNode('xaml:Button.Flyout', $videoNs)) { throw 'Video expanded editor must not use an edge-constrained Flyout.' }
$videoStatus = $videoPanel.SelectSingleNode("//*[@AutomationProperties.AutomationId='VideoJobStatus']", $videoNs)
Require-Equal 'TextBlock' $videoStatus.LocalName 'Video status must use the shared display text that remains selectable and copyable.'
Require-Equal '{StaticResource WorkspaceStatusTextStyle}' $videoStatus.Style 'Video status must use the shared selectable display status-text style.'
$videoTaskStatusSurface = $videoPanel.SelectSingleNode("//local:WorkspaceSurface[@x:Name='VideoTaskStatusSurface']", $videoNs)
if ($null -eq $videoTaskStatusSurface -or $videoStatus.SelectSingleNode("ancestor::local:WorkspaceSurface[@x:Name='VideoTaskStatusSurface']", $videoNs) -ne $videoTaskStatusSurface) {
    throw 'Video task status must live in its own main-content status surface.'
}
if ($videoTaskStatusSurface.HasAttribute('Grid.Row') -and $videoTaskStatusSurface.Attributes['Grid.Row'].Value -ne '0') {
    throw 'Video task status must lead the main content region.'
}
Require-Equal '{StaticResource WorkspaceStatusSurfaceStyle}' $videoTaskStatusSurface.Style 'Video status must use the shared workspace status surface.'
$workspaceStatusSurfaceStyle = $appXaml.SelectSingleNode("//xaml:Style[@x:Key='WorkspaceStatusSurfaceStyle']", $appNs)
if ($null -eq $workspaceStatusSurfaceStyle) { throw 'Shared workspace status surface style is missing.' }
Require-Equal '44' $workspaceStatusSurfaceStyle.SelectSingleNode("xaml:Setter[@Property='MinHeight']", $appNs).Value 'All default workspace status bands must keep the shared 44-DIP minimum height.'
$workspaceStatusTextStyle = $appXaml.SelectSingleNode("//xaml:Style[@x:Key='WorkspaceStatusTextStyle']", $appNs)
if ($null -eq $workspaceStatusTextStyle) { throw 'Shared selectable workspace display status-text style is missing.' }
Require-Equal 'Microsoft YaHei UI' $workspaceStatusTextStyle.SelectSingleNode("xaml:Setter[@Property='FontFamily']", $appNs).Value 'Workspace status text must use the product UI font.'
Require-Equal '13' $workspaceStatusTextStyle.SelectSingleNode("xaml:Setter[@Property='local:ReadingTypography.InterfaceSize']", $appNs).Value 'Workspace status text must use the common 13-DIP status size.'
Require-Equal '20' $workspaceStatusTextStyle.SelectSingleNode("xaml:Setter[@Property='LineHeight']", $appNs).Value 'Workspace status text must use the common 20-DIP baseline line height.'
Require-Equal 'Wrap' $workspaceStatusTextStyle.SelectSingleNode("xaml:Setter[@Property='TextWrapping']", $appNs).Value 'Workspace status text must wrap long task summaries.'
Require-Equal '2' $workspaceStatusTextStyle.SelectSingleNode("xaml:Setter[@Property='MaxLines']", $appNs).Value 'Workspace status text must retain the shared two-line cap.'
Require-Equal 'CharacterEllipsis' $workspaceStatusTextStyle.SelectSingleNode("xaml:Setter[@Property='TextTrimming']", $appNs).Value 'Workspace status text must trim beyond its two-line cap.'
Require-Equal 'True' $workspaceStatusTextStyle.SelectSingleNode("xaml:Setter[@Property='IsTextSelectionEnabled']", $appNs).Value 'Workspace status text must remain selectable and copyable.'

$productInterfaceFont = $appXaml.SelectSingleNode("//xaml:FontFamily[@x:Key='ProductInterfaceFontFamily']", $appNs)
if ($null -eq $productInterfaceFont) { throw 'Shared product interface font resource is missing.' }
Require-Equal 'Microsoft YaHei UI' $productInterfaceFont.InnerText 'Shared product interface font must be Microsoft YaHei UI.'
Require-Equal '{StaticResource ProductInterfaceFontFamily}' $mainPage.DocumentElement.GetAttribute('FontFamily') 'Main page must use the shared product interface font.'
$workspaceSessionPickerStyle = $mainPage.SelectSingleNode("//xaml:Style[@x:Key='WorkspaceSessionPickerStyle']", $pageNs)
if ($null -eq $workspaceSessionPickerStyle) { throw 'Shared workspace session picker style is missing.' }
Require-Equal 'ComboBox' $workspaceSessionPickerStyle.TargetType 'Shared workspace session picker style must preserve the native ComboBox.'
Require-Equal '{StaticResource ProductInterfaceFontFamily}' $workspaceSessionPickerStyle.SelectSingleNode("xaml:Setter[@Property='FontFamily']", $pageNs).Value 'Workspace session picker style must use the shared product interface font.'
Require-Equal '16' $workspaceSessionPickerStyle.SelectSingleNode("xaml:Setter[@Property='local:ReadingTypography.InterfaceSize']", $pageNs).Value 'Workspace session picker style must use the shared 16-DIP UI role.'
Require-Equal 'SemiBold' $workspaceSessionPickerStyle.SelectSingleNode("xaml:Setter[@Property='FontWeight']", $pageNs).Value 'Workspace session picker must match the breadcrumb emphasis in its closed state.'
Require-Equal '{StaticResource TextPrimaryBrush}' $workspaceSessionPickerStyle.SelectSingleNode("xaml:Setter[@Property='Foreground']", $pageNs).Value 'Workspace session picker must match the breadcrumb foreground in its closed state.'
Require-Equal 'Center' $workspaceSessionPickerStyle.SelectSingleNode("xaml:Setter[@Property='VerticalAlignment']", $pageNs).Value 'Workspace session picker style must vertically center its native control.'
Require-Equal 'Center' $workspaceSessionPickerStyle.SelectSingleNode("xaml:Setter[@Property='VerticalContentAlignment']", $pageNs).Value 'Workspace session picker style must vertically center its selected text.'
Require-Equal '12,6,0,6' $workspaceSessionPickerStyle.SelectSingleNode("xaml:Setter[@Property='Padding']", $pageNs).Value 'Workspace session picker style must use symmetric vertical padding.'
foreach ($pickerName in @('SessionPicker', 'VideoSessionPicker', 'HanhuaSessionPicker')) {
    $picker = $mainPage.SelectSingleNode("//xaml:ComboBox[@x:Name='$pickerName']", $pageNs)
    if ($null -eq $picker) { throw "Workspace session picker is missing: $pickerName" }
    Require-Equal '{StaticResource WorkspaceSessionPickerStyle}' $picker.Style "Workspace session picker '$pickerName' must use the shared layout style."
}
Require-Equal 'Center' $workspaceStatusTextStyle.SelectSingleNode("xaml:Setter[@Property='VerticalAlignment']", $appNs).Value 'Workspace status text must center on the shared status-band baseline.'
Require-Equal '{StaticResource TextSecondaryBrush}' $workspaceStatusTextStyle.SelectSingleNode("xaml:Setter[@Property='Foreground']", $appNs).Value 'Workspace status text must retain the shared secondary foreground by default.'
if ($null -eq $videoPanel.SelectSingleNode("//*[@AutomationProperties.AutomationId='VideoErrorDetailsButton']", $videoNs)) {
    throw 'Video failures must expose an application-owned full error detail surface.'
}
 $videoJobPercentText = $videoPanel.SelectSingleNode("//*[@AutomationProperties.AutomationId='VideoJobPercentText']", $videoNs)
if ($null -eq $videoJobPercentText) {
    throw 'Video progress must show a percent next to the bar, not duplicated in the status text.'
}
Require-Equal '{StaticResource WorkspaceStatusTextStyle}' $videoJobPercentText.Style 'Video progress percent must share the status-text baseline typography.'
Require-Equal 'False' $videoJobPercentText.IsTextSelectionEnabled 'Video progress percent must remain a non-selectable label.'
Require-Equal '1' $videoJobPercentText.MaxLines 'Video progress percent must remain a single-line label.'
Require-Equal 'NoWrap' $videoJobPercentText.TextWrapping 'Video progress percent must not consume the status summary width.'
if ($videoPanelSource -notmatch 'VideoErrorPresentation\.Summarize') {
    throw 'Video status must summarize CUDA OOM instead of dumping the backend traceback.'
}
$videoRows = $videoPanel.SelectNodes('/xaml:UserControl/xaml:Grid/xaml:Grid.RowDefinitions/xaml:RowDefinition', $videoNs)
if ($videoRows.Count -ne 5) { throw 'Video mode must reserve a dedicated resize bar and an empty-workspace landing tail.' }
Require-Equal '*' $videoRows[0].Height 'Video preview must occupy the shared content row.'
Require-Equal 'Auto' $videoRows[1].Height 'Video preview/input resize bar must size to the shared accessible resize control.'
Require-Equal 'Auto' $videoRows[2].Height 'Video prompt card must remain compact when collapsed and grow only for this-job parameters.'
Require-Equal '0.65*' $videoRows[3].Height 'Video landing tail must lift the empty workspace composer into the shared responsive composition.'
Require-Equal '{StaticResource WorkspaceCommandAreaHeight}' $videoRows[4].Height 'Video actions must use the shared command-area metric.'
$videoRoot = $videoPanel.SelectSingleNode('/xaml:UserControl/xaml:Grid', $videoNs)
if ($null -ne $videoRoot.Attributes['RowSpacing']) { throw 'Video mode must not add row spacing outside the shared shell budget.' }
$videoPreviewRegion = $videoPanel.SelectSingleNode("//local:WorkspaceSurface[@x:Name='VideoPreviewRegion']", $videoNs)
if ($null -eq $videoPreviewRegion) { throw 'Video preview must expose a named available-size region for aspect-fit layout.' }
Require-Equal 'Stretch' $videoPreviewRegion.HorizontalAlignment 'Video preview surface must fill the shared workspace beyond its media content size.'
$videoContentHost = $videoPanel.SelectSingleNode("//xaml:Grid[@x:Name='VideoContentHost']", $videoNs)
if ($videoContentHost.HasAttribute('MinHeight')) {
    throw 'Video preview protection must cap the composer, not force the star row to push the footer outside a narrow viewport.'
}
$videoPreviewFrame = $videoPanel.SelectSingleNode("//xaml:Border[@x:Name='VideoPreviewFrame']", $videoNs)
if ($null -eq $videoPreviewFrame) { throw 'Video preview must expose a named dynamic aspect-fit frame.' }
$videoPreview = $videoPanel.SelectSingleNode("//xaml:MediaPlayerElement[@x:Name='VideoPreview']", $videoNs)
if ($null -eq $videoPreview) { throw 'VideoPreview media player is missing.' }
Require-Equal 'False' $videoPreview.AreTransportControlsEnabled 'Only the visible playback strip may control the clip.'
if ($null -ne $videoPreview.SelectSingleNode('xaml:MediaPlayerElement.TransportControls', $videoNs) -or
    $videoPanelSource -match 'AreTransportControlsEnabled\s*=\s*(?!false)\w') {
    throw 'Never superimpose another transport over the real controls, including on hover.'
}
$play = $videoPanel.SelectNodes("//xaml:Button[@x:Name='VideoPlayPauseButton' and @Click='VideoPlayPauseButton_Click']", $videoNs)
$seek = $videoPanel.SelectNodes("//xaml:Slider[@x:Name='VideoPreviewTimeline' and @ValueChanged='VideoPreviewTimeline_ValueChanged']", $videoNs)
if ($play.Count -ne 1 -or $seek.Count -ne 1 -or $videoPanelSource -notmatch 'player\.Play\(' -or
    $videoPanelSource -notmatch 'player\.Pause\(' -or
    $videoPanelSource -notmatch 'session\.Position\s*=\s*(?:TimeSpan\.FromSeconds|VideoClipProcessor\.FrameTime)\s*\(') {
    throw 'A single playback strip with a bound play/pause button and live seek control is required.'
}
$videoComposer = $videoPanel.SelectSingleNode("//local:WorkspaceSurface[@x:Name='VideoComposerSurface']", $videoNs)
if ($null -eq $videoPanel.SelectSingleNode("//local:WorkspaceResizeBar[@x:Name='VideoInputResizeBar']", $videoNs)) {
    throw 'Video must use the shared accessible resize bar between preview and composer.'
}
$composerStyle = $appXaml.SelectSingleNode("//xaml:Style[@x:Key='ComposerSurfaceStyle']", $appNs)
$composerAppearance = $baseline.interaction.composerAppearance
Require-SolidBrushColor $appXaml $appNs $composerAppearance.fill $composerAppearance.fillColor
Require-SolidBrushColor $appXaml $appNs $composerAppearance.accent $composerAppearance.accentColor
Require-Equal ("{StaticResource " + $composerAppearance.fill + "}") $composerStyle.SelectSingleNode("xaml:Setter[@Property='Background']", $appNs).Value 'Composer must use the approved shared fill.'
if ($null -ne $appXaml.SelectSingleNode("//xaml:LinearGradientBrush[@x:Key='ComposerEdgeBrush']", $appNs) -or
    $null -ne $composerStyle.SelectSingleNode(".//xaml:ThemeShadow", $appNs)) {
    throw 'Composer must not restore a glow rim or contact shadow.'
}
$composerFocusEdge = $composerStyle.SelectSingleNode(".//xaml:Border[@x:Name='$($composerAppearance.focusPart)']", $appNs)
if ($null -eq $composerFocusEdge -or $composerFocusEdge.IsHitTestVisible -ne 'False') {
    throw 'The shared composer must show a non-interactive focus edge without moving its content.'
}
Require-Equal ("{StaticResource " + $composerAppearance.accent + "}") $composerFocusEdge.BorderBrush 'Composer focus edge must share the approved AccentBrush.'
$primaryActionAppearance = $baseline.interaction.primaryActionAppearance
Require-SolidBrushColor $appXaml $appNs $primaryActionAppearance.fill $primaryActionAppearance.fillColor
Require-SolidBrushColor $appXaml $appNs $primaryActionAppearance.border $primaryActionAppearance.borderColor
Require-SolidBrushColor $appXaml $appNs $primaryActionAppearance.foreground $primaryActionAppearance.foregroundColor
$primaryButtonStyle = $appXaml.SelectSingleNode("//xaml:Style[@x:Key='PrimaryButtonStyle']", $appNs)
if ($null -eq $primaryButtonStyle) { throw 'PrimaryButtonStyle is missing.' }
$workspacePrimary = $appXaml.SelectSingleNode("//xaml:Style[@x:Key='WorkspacePrimaryButtonStyle']", $appNs)
Require-Equal '{StaticResource PrimaryButtonStyle}' $workspacePrimary.BasedOn 'Composer actions must inherit the approved primary colors and metrics.'
Require-Equal '1' $workspacePrimary.SelectNodes('xaml:Setter', $appNs).Count 'Only the workspace action template may vary.'
Require-Equal '{StaticResource WorkspaceActionButtonTemplate}' $workspacePrimary.SelectSingleNode("xaml:Setter[@Property='Template']", $appNs).Value 'Composer actions must share the workspace button states.'
$sessionAppearance = $baseline.interaction.sessionCommands
$sessionCommands = $mainPage.SelectSingleNode("//xaml:Style[@x:Key='$($sessionAppearance.style)']", $pageNs)
Require-Equal '{StaticResource ToolbarButtonStyle}' $sessionCommands.BasedOn 'Session commands use the standard hover, press and disabled feedback.'
Require-Equal ("{StaticResource " + $sessionAppearance.fill + "}") $sessionCommands.SelectSingleNode("xaml:Setter[@Property='Background']", $pageNs).Value 'Secondary session commands share the frosted input material.'
Require-Equal ("{StaticResource " + $sessionAppearance.border + "}") $sessionCommands.SelectSingleNode("xaml:Setter[@Property='BorderBrush']", $pageNs).Value 'Session actions use the composer edge.'
foreach ($key in @('NewSessionButton', 'OpenClipsButton')) {
    $command = $mainPage.SelectSingleNode("//xaml:Button[@x:Name='$key']", $pageNs)
    Require-Equal ("{StaticResource " + $sessionAppearance.style + "}") $command.Style "$key must match other session actions."
    if ($command.HasAttribute('Template') -or $command.HasAttribute('Background')) { throw "$key overrides the shared command face." }
}
Require-Equal ("{StaticResource " + $primaryActionAppearance.fill + "}") $primaryButtonStyle.SelectSingleNode("xaml:Setter[@Property='Background']", $appNs).Value 'Primary action fill must remain bound to the approved neutral brush.'
Require-Equal ("{StaticResource " + $primaryActionAppearance.border + "}") $primaryButtonStyle.SelectSingleNode("xaml:Setter[@Property='BorderBrush']", $appNs).Value 'Primary action border must remain bound to the approved neutral brush.'
Require-Equal ("{StaticResource " + $primaryActionAppearance.foreground + "}") $primaryButtonStyle.SelectSingleNode("xaml:Setter[@Property='Foreground']", $appNs).Value 'Primary action foreground must use the approved dark neutral brush.'
$userTurnSurface = $transcript.SelectSingleNode(".//xaml:Border[@Background='{x:Bind MessageSurfaceBrush}'][@CornerRadius='{x:Bind MessageCornerRadius}'][@Padding='{x:Bind MessagePadding}']", $pageNs)
if ($null -eq $userTurnSurface) {
    throw 'User turns must retain the bound sage message surface, padding, and corner treatment.'
}
if ($transcript.OuterXml -match 'UserAccentVisibility|MessageBorderBrush|TurnMargin') {
    throw 'The sage user surface must be the only user-turn marker; legacy rail, border, and margin markers are forbidden.'
}
if ($null -ne $videoPanel.SelectSingleNode("//*[@x:Name='VideoEmptyAspectGuide']", $videoNs)) {
    throw 'Video idle state must use the shared introduction artwork rather than a separate framing guide.'
}
if ($null -ne $videoPanel.SelectSingleNode("//*[@x:Name='VideoEmptyTitle' or @x:Name='VideoEmptyCaption']", $videoNs)) {
    throw 'Video must not retain a competing per-page empty-preview heading after adopting WorkspaceIntroduction.'
}
Require-Equal '0,10,0,10' $composerStyle.SelectSingleNode("xaml:Setter[@Property='Margin']", $appNs).Value 'Composer inset must keep the confirmed vertical rhythm.'
if ($null -ne $composerStyle.SelectSingleNode("xaml:Setter[@Property='MaxWidth']", $appNs)) {
    throw 'ComposerSurfaceStyle must inherit its desktop width from WorkspaceLayoutHost, not impose another cap.'
}
$workspaceComposerGridStyle = $appXaml.SelectSingleNode("//xaml:Style[@x:Key='WorkspaceComposerGridStyle']", $appNs)
$workspaceComposerHeaderStyle = $appXaml.SelectSingleNode("//xaml:Style[@x:Key='WorkspaceComposerHeaderStyle']", $appNs)
$workspaceComposerBodyMinHeight = $appXaml.SelectSingleNode("//x:Double[@x:Key='WorkspaceComposerBodyMinHeight']", $appNs)
if ($null -eq $workspaceComposerGridStyle -or $null -eq $workspaceComposerHeaderStyle -or $null -eq $workspaceComposerBodyMinHeight) {
    throw 'All three composers must use the shared grid, header, and default body-height resources.'
}
Require-Equal '6' $workspaceComposerGridStyle.SelectSingleNode("xaml:Setter[@Property='RowSpacing']", $appNs).Value 'Composer grid rows must use the shared 6-DIP cadence.'
Require-Equal '12' $workspaceComposerGridStyle.SelectSingleNode("xaml:Setter[@Property='ColumnSpacing']", $appNs).Value 'Composer grid columns must use the shared 12-DIP cadence.'
Require-Equal '32' $workspaceComposerHeaderStyle.SelectSingleNode("xaml:Setter[@Property='MinHeight']", $appNs).Value 'Composer headers must keep the shared 32-DIP minimum.'
Require-Equal $baseline.interaction.chatComposerLayout.inputMinHeight $workspaceComposerBodyMinHeight.InnerText 'All composers must share the approved minimum.'
$workspaceEmptyStateStyle = $appXaml.SelectSingleNode("//xaml:Style[@x:Key='WorkspaceEmptyStateStyle']", $appNs)
$workspaceEmptyTitleStyle = $appXaml.SelectSingleNode("//xaml:Style[@x:Key='WorkspaceEmptyTitleStyle']", $appNs)
$workspaceEmptyDescriptionStyle = $appXaml.SelectSingleNode("//xaml:Style[@x:Key='WorkspaceEmptyDescriptionStyle']", $appNs)
if ($null -eq $workspaceEmptyStateStyle -or $null -eq $workspaceEmptyTitleStyle -or $null -eq $workspaceEmptyDescriptionStyle) {
    throw 'Workspaces must retain shared empty-state container, title, and description styles.'
}
$hanhuaComposer = $hanhuaPanel.SelectSingleNode("//local:WorkspaceSurface[@x:Name='HanhuaComposerHost']", $hanhuaNs)
foreach ($composer in @($chatComposer, $hanhuaComposer)) {
    Require-Equal '{StaticResource ComposerSurfaceStyle}' $composer.Style 'All modes must use the shared composer surface.'
    if ($composer.HasAttribute('Background') -or $composer.HasAttribute('BorderBrush')) {
        throw 'A page-local brush overrides the shared composer depth or focus treatment.'
    }
}
Require-Equal '{StaticResource ComposerSurfaceStyle}' $videoComposer.Style 'Video must retain the shared composer behavior and focus treatment.'
Require-Equal '{StaticResource SurfaceBrush}' $videoComposer.Background 'Video studio controls must use the approved solid settings-card surface.'
Require-Equal '{StaticResource ReadingEdgeBrush}' $videoComposer.BorderBrush 'Video studio controls use the light shared reading edge.'
Require-Equal '1' $videoComposer.BorderThickness 'Video studio controls must retain a single-pixel card boundary.'
Require-Equal '16' $videoComposer.CornerRadius 'Video studio controls must retain the selected rounded-card geometry.'
foreach ($outerFrame in @(
    $mainPage.SelectSingleNode("//local:WorkspaceSurface[@x:Name='ChatTaskStatusSurface']", $pageNs),
    $mainPage.SelectSingleNode("//local:WorkspaceSurface[@x:Name='ChatTranscriptHost']", $pageNs),
    $chatComposer
)) {
    if ($null -ne $outerFrame.Attributes['MaxWidth']) {
        throw 'Chat outer frames must inherit the shared workspace width; readable line length belongs to the named reading columns.'
    }
}
$chatTranscriptReadingColumn = $mainPage.SelectSingleNode("//xaml:ColumnDefinition[@x:Name='ChatTranscriptReadingColumn']", $pageNs)
$chatInputReadingColumn = $mainPage.SelectSingleNode("//xaml:ColumnDefinition[@x:Name='ChatInputReadingColumn']", $pageNs)
if ($null -eq $chatTranscriptReadingColumn -or $null -eq $chatInputReadingColumn -or
    -not $chatTranscriptReadingColumn.HasAttribute('MaxWidth') -or -not $chatInputReadingColumn.HasAttribute('MaxWidth')) {
    throw 'Chat readable line length must be owned by the named transcript and input ColumnDefinitions, not page outer frames.'
}
foreach ($surface in @($chatComposer, $videoComposer, $hanhuaComposer)) {
    if ($null -eq $surface.SelectSingleNode(".//*[@Style='{StaticResource WorkspaceComposerGridStyle}']")) {
        throw 'The composer body and tools must share the same row spacing.'
    }
}
if ($null -ne $videoComposer.SelectSingleNode(".//xaml:TextBlock[@Style='{StaticResource TitleTextStyle}']", $videoNs)) {
    throw 'Video composer must not use page-title typography inside the compact input card.'
}
$videoPreset = $videoPanel.SelectSingleNode("//xaml:TextBlock[@x:Name='VideoPresetText']", $videoNs)
Require-Equal '{StaticResource ComposerMetaTextStyle}' $videoPreset.Style 'Video preset summary must share the chat metadata typography.'
$videoDurationSummary = $videoPanel.SelectSingleNode("//xaml:TextBlock[@x:Name='VideoDurationSummaryText']", $videoNs)
Require-Equal '{StaticResource ComposerMetaTextStyle}' $videoDurationSummary.Style 'Video duration summary must share the compact metadata typography.'
$videoPromptInput = $videoPanel.SelectSingleNode("//xaml:TextBox[@x:Name='VideoPromptInput']", $videoNs)
Require-Equal '{StaticResource ComposerInputTextBoxStyle}' $videoPromptInput.Style 'Video input must use the shared composer typography.'
Require-Equal '{Binding InputFontSize, Source={StaticResource ReadingTypeScale}, Mode=OneWay}' $videoPromptInput.FontSize 'Video input must follow the shared reading input scale.'
Require-Equal '{StaticResource WorkspaceComposerBodyMinHeight}' $videoPromptInput.MinHeight 'Video and chat must share an editable body minimum.'
Require-Equal '188' $videoPromptInput.MaxHeight 'Video input must keep the shared eight-line hard cap.'
$previewSizeGlyph = $videoPanel.SelectSingleNode("//*[@AutomationProperties.AutomationId='VideoPreviewSizeButton']/xaml:FontIcon[@x:Name='VideoPreviewSizeGlyph']", $videoNs)
if ($null -eq $previewSizeGlyph -or $previewSizeGlyph.Glyph -ne [string][char]0xE740) {
    throw 'Video preview must expose the centered full-screen glyph for the original-size action.'
}
if ($videoPanelSource -notmatch 'VideoPreviewSizeGlyph\.Glyph\s*=\s*_previewActualSize\s*\?\s*"\\uE73F"\s*:\s*"\\uE740"') {
    throw 'Video preview must switch between the full-sized E73F and E740 system glyphs, never the narrow E7A5 glyph.'
}
foreach ($fragment in @(
    'public\s+void\s+ApplyReadingLayout\(ReadingLayoutPreferences\s+preferences\)',
    'event\s+Action<double\?>\?\s+ComposerHeightChanged',
    'event\s+Action<bool>\?\s+PreviewActualSizeChanged',
    'VideoInputResizeBar_ResizeBy',
    'VideoPreviewSizeButton_Click',
    'UseNarrowVideoComposer',
    'MaximumPromptHeightForPreview',
    'MinimumVideoPreviewHeight = 88',
    'NarrowAutomaticPromptMaximumHeight = 64'
)) {
    if ($videoPanelSource -notmatch $fragment) { throw "Video reading/layout contract drifted: $fragment" }
}
if ($null -eq $videoComposer.SelectSingleNode(".//*[@x:Name='VideoStudioHeader']", $videoNs)) {
    throw 'Wide video studio must expose its dedicated settings header above the real editor.'
}
$chatIntroduction = $mainPage.SelectSingleNode("//local:WorkspaceIntroduction[@x:Name='ChatIntroduction']", $pageNs)
$videoIntroduction = $videoPanel.SelectSingleNode("//local:WorkspaceIntroduction[@x:Name='VideoIntroduction']", $videoNs)
$hanhuaIntroduction = $hanhuaPanel.SelectSingleNode("//local:WorkspaceIntroduction[@x:Name='HanhuaIntroduction']", $hanhuaNs)
if ($null -eq $chatIntroduction -or $null -eq $videoIntroduction -or $null -eq $hanhuaIntroduction) {
    throw 'Chat, video, and hanhua must use the named shared WorkspaceIntroduction component.'
}
if ($workspaceIntroduction.DocumentElement.HasAttribute('MaxWidth')) {
    throw 'Shared landing introduction must receive its responsive width from the active workspace.'
}
$landingTools = $mainPage.SelectSingleNode("//xaml:StackPanel[@x:Name='LandingTools']", $pageNs)
if ($landingTools.HasAttribute('MaxWidth')) {
    throw 'Chat landing tools must receive their responsive width from the active workspace.'
}
foreach ($source in @($mainPageSource, $videoPanelSource, $hanhuaPanelSource)) {
    if ($source -notmatch 'WorkspaceLayoutMetrics\.LandingColumnWidth\(') {
        throw 'Each empty workspace must use the shared responsive landing-width calculation.'
    }
}
if ($workspaceMetricsSource -notmatch 'LandingColumnPreferredWidth' -or
    $workspaceMetricsSource -notmatch 'LandingColumnMaximumWidth' -or
    $workspaceMetricsSource -notmatch 'WorkspaceLandingWideInset') {
    throw 'Responsive landing width must be defined once by WorkspaceLayoutMetrics.'
}
if ($workspaceIntroductionSource -notmatch 'input\.ActualWidth >= WorkspaceLayoutMetrics\.LandingColumnPreferredWidth \+ 80') {
    throw 'Wide landing composition must reclaim vertical space through the shared introduction.'
}
foreach ($element in @('ChapterTitle','ChapterArtwork','ChapterImage')) {
    if ($null -eq $workspaceIntroduction.SelectSingleNode("//*[@x:Name='$element']", $introductionNs)) { throw "WorkspaceIntroduction must own $element for every workspace." }
}
if ($null -ne $videoIntroduction.SelectSingleNode(".//xaml:Button[@AutomationProperties.AutomationId='StudioVideoParameters']", $videoNs) -or
    $null -ne $hanhuaIntroduction.SelectSingleNode(".//xaml:Button[@AutomationProperties.AutomationId='HanhuaPickFolderSurface' or @AutomationProperties.AutomationId='HanhuaAlternateImageSource']", $hanhuaNs)) {
    throw 'Video preview and hanhua log must not duplicate the input-card parameter or directory entries.'
}
if ($null -eq $videoComposer.SelectSingleNode(".//xaml:Button[@x:Name='VideoJobParametersToggle']", $videoNs) -or
    $null -eq $hanhuaComposer.SelectSingleNode(".//xaml:Button[@x:Name='HanhuaPickFolderSurface']", $hanhuaNs)) {
    throw 'Video parameters and the hanhua directory action must remain available from their input cards.'
}
if ($null -ne $chatIntroduction.SelectSingleNode(".//xaml:Button[@Click='StudioFocusComposer_Click' or @Click='AttachChatFileButton_Click']", $pageNs)) {
    throw 'Empty chat must not duplicate MessageInput with write or attach calls to action.'
}
if ($mainPageSource -notmatch 'bool hasRecent = CompactRail && !PinnedDock && ResumeRecentChat\.Tag is not null' -or
    $mainPageSource -notmatch 'bool showRecent = landing && hasRecent' -or
    $mainPageSource -notmatch 'room < 302 \+ typeScale \|\| room >= 350 \+ typeScale' -or
    $mainPageSource -notmatch 'bool reserveStarters = landing && _shortcuts\.Count > 0' -or
    $mainPageSource -notmatch 'RecentChatStrip\.Visibility = showRecent' -or
    $mainPageSource -notmatch '\.Where\(session => session != active && WorkspaceHistoryPolicy\.HasConversationContent\(session\)\)' -or
    $navigationSource -notmatch 'WorkspaceHistoryPolicy\.MostRecent\(_sessions\.Sessions' -or
    $navigationSource -notmatch 'WorkspaceHistoryPolicy\.HasVideoWork' -or
    $navigationSource -notmatch 'WorkspaceHistoryPolicy\.HasHanhuaWork' -or
    $navigationSource -notmatch 'WorkspaceHistoryPolicy\.MostRecent\(\s*_images!?\.Sessions,\s*HasImageWork\b') {
    throw 'Show recent items only on an empty landing page with real history and no expanded history rail.'
}
if ($mainPageSource -match '新会话已开始。可在顶栏切换或新建会话') {
    throw 'A new chat session must use the visual empty state rather than inserting a synthetic SYSTEM transcript entry.'
}
$videoComposerRows = $videoComposer.SelectNodes('xaml:Grid/xaml:Grid.RowDefinitions/xaml:RowDefinition', $videoNs)
if ($videoComposerRows.Count -ne 4 -or $videoComposerRows[0].Height -ne 'Auto' -or $videoComposerRows[1].Height -ne '*' -or $videoComposerRows[2].Height -ne 'Auto' -or $videoComposerRows[3].Height -ne 'Auto') {
    throw 'Video studio must keep settings, editable body, aspect/duration controls, and execution rows in that order.'
}
$videoStudioHeader = $videoComposer.SelectSingleNode(".//*[@x:Name='VideoStudioHeader']", $videoNs)
$videoQuickSettings = $videoComposer.SelectSingleNode(".//*[@x:Name='VideoStudioQuickSettings']", $videoNs)
$videoActionRow = $videoComposer.SelectSingleNode(".//*[@x:Name='VideoActionRow']", $videoNs)
if ($videoStudioHeader.GetAttribute('Grid.Row') -ne '0' -or $videoQuickSettings.GetAttribute('Grid.Row') -ne '2' -or $videoActionRow.GetAttribute('Grid.Row') -ne '3') {
    throw 'Wide video studio settings, quick choices, and execution must stay in their selected four-row order.'
}
foreach ($automationId in @('VideoStudioTextMode', 'VideoStudioImageMode', 'StudioInsertTemplate', 'VideoStudioLandscape', 'VideoStudioSquare', 'VideoStudioPortrait', 'VideoStudioDuration5', 'VideoStudioDuration10', 'VideoStudioDuration15')) {
    if ($null -eq $videoComposer.SelectSingleNode(".//*[@AutomationProperties.AutomationId='$automationId']", $videoNs)) {
        throw "Video studio direct action is missing: $automationId"
    }
}
if ($null -eq $videoComposer.SelectSingleNode(".//xaml:Border[@x:Name='VideoMediaCard']", $videoNs)) {
    throw 'Video composer must expose a media strip for first-frame / reference modes.'
}
if ($null -eq $videoPanel.SelectSingleNode("//*[@AutomationProperties.AutomationId='VideoConditioningMode']", $videoNs)) {
    throw 'Video composer must expose a selectable conditioning mode control on the title row.'
}
if ($null -eq $videoPanel.SelectSingleNode("//*[@AutomationProperties.AutomationId='VideoPromptTagHint']", $videoNs)) {
    throw 'Video composer must expose a prompt-tag hint for image / reference modes.'
}
if ($videoPanelSource -notmatch 'PromptTagHint' -or $videoPanelSource -notmatch 'PromptPlaceholder') {
    throw 'Video panel must bind mode-specific prompt tag hints and placeholders from Core.'
}
$modeBox = $videoPanel.SelectSingleNode("//xaml:ComboBox[@x:Name='VideoConditioningModeBox']", $videoNs)
if ($null -eq $modeBox) {
    throw 'Conditioning mode ComboBox is missing.'
}
$videoTools = $videoComposer.SelectSingleNode(".//*[@x:Name='VideoComposerTools']", $videoNs)
if ($null -eq $videoTools -or $null -eq $videoTools.SelectSingleNode(".//xaml:ComboBox[@x:Name='VideoConditioningModeBox']", $videoNs)) {
    throw 'Video conditioning mode must remain accessible in the tool row.'
}
$videoJobParametersToggle = $videoTools.SelectSingleNode(".//xaml:Button[@x:Name='VideoJobParametersToggle']", $videoNs)
if ($null -eq $videoJobParametersToggle) { throw 'The tool row must keep its parameter disclosure button.' }
if (-not $videoJobParametersToggle.HasAttribute('Click')) { throw 'Parameter disclosure button must toggle its downward details region.' }
$videoContentHost = $videoPanel.SelectSingleNode("//xaml:Grid[@x:Name='VideoContentHost']", $videoNs)
if ($null -eq $videoContentHost) { throw 'Video must keep a named main content host for status, preview, and parameters.' }
$videoJobParametersDetails = $videoPanel.SelectSingleNode("//xaml:Grid[@x:Name='VideoLayoutRoot']/xaml:Border[@x:Name='VideoJobParametersDetails']", $videoNs)
if ($null -eq $videoJobParametersDetails) { throw 'The parameter pane must be independent of the prompt card.' }
Require-Equal 'Collapsed' $videoJobParametersDetails.Visibility 'This-job parameters must remain closed by default.'
Require-Equal '0' $videoJobParametersDetails.Attributes['Grid.Row'].Value 'The inspector must share the studio content row.'
Require-Equal '1' $videoJobParametersDetails.Attributes['Grid.Column'].Value 'Wide parameters replace the editing column.'
if ($videoPanelSource -notmatch 'Grid.SetColumn\(VideoJobParametersDetails, split \? 1 : 0\)' -or
    $videoPanelSource -match 'drawerExtension' -or $videoJobParametersDetails.HasAttribute('Height')) {
    throw 'The same bounded parameter form must replace the editing column or use the narrow single-column page.'
}
$videoJobParameters = $videoJobParametersDetails.SelectSingleNode("xaml:Grid/xaml:ScrollViewer[@x:Name='VideoJobParametersScroller']/xaml:Grid", $videoNs)
if ($null -eq $videoJobParameters) { throw 'The pane must contain the single scrollable form shared by both widths.' }
Require-Equal '2' $videoJobParameters.SelectNodes('xaml:Grid.ColumnDefinitions/xaml:ColumnDefinition', $videoNs).Count 'The inspector has two columns.'
Require-Equal '6' $videoJobParameters.SelectNodes('xaml:Grid.RowDefinitions/xaml:RowDefinition', $videoNs).Count 'The four parameter rows, presets and reset must share a scrollable area on short windows.'
foreach ($action in @('CloseVideoJobParametersButton', 'ResetVideoJobParametersButton')) {
    if ($null -eq $videoJobParametersDetails.SelectSingleNode(".//xaml:Button[@x:Name='$action']", $videoNs)) {
        throw "Parameter pane action is missing: $action"
    }
}
foreach ($parameterBox in $videoJobParameters.SelectNodes('.//xaml:NumberBox', $videoNs)) {
    Require-Equal '{StaticResource ComposerParameterNumberBoxStyle}' $parameterBox.Style "This-job NumberBox '$($parameterBox.Name)' must stretch inside the composer grid instead of using the fixed settings-drawer width."
}
foreach ($parameterBox in @(
    @{ Name = 'VideoJobWidthBox'; Label = '视频宽度' },
    @{ Name = 'VideoJobHeightBox'; Label = '视频高度' },
    @{ Name = 'VideoJobDurationBox'; Label = '视频时长' },
    @{ Name = 'VideoJobStepsBox'; Label = '视频步数' },
    @{ Name = 'VideoJobSeedBox'; Label = '视频固定种子' },
    @{ Name = 'VideoJobExtremeRealismLoraStrengthBox'; Label = 'LoRA 强度' }
)) {
    $control = $videoJobParameters.SelectSingleNode(".//xaml:NumberBox[@x:Name='$($parameterBox.Name)']", $videoNs)
    if ($null -eq $control) { throw "Video parameter NumberBox is missing: $($parameterBox.Name)" }
    Require-Equal $parameterBox.Label $control.GetAttribute('AutomationProperties.Name') "Video NumberBox label drifted: $($parameterBox.Name)."
}
if ($videoPanelSource.Contains([string][char]0x00B7)) { throw 'Video summary and completion status must not use middle-dot separators.' }
foreach ($runtimeSource in @(
    $mainPageSource
    $settingsPanelSource
    # These partial controls are absent in older maintenance snapshots.
    Get-ChildItem -LiteralPath (Split-Path -Parent $mainPageSourcePath) -Filter '*.cs' -File |
        Where-Object { $_.Name -match '\.(?:[a-zA-Z]*Api(?:Editor|Checks)?|Continuation)\.cs$' } |
        ForEach-Object { Get-Content -Raw -Encoding UTF8 -LiteralPath $_.FullName }
)) {
    if ($runtimeSource.Contains([string][char]0x00B7)) {
        throw 'Runtime UI strings must not use middle-dot separators.'
    }
}
if ($videoPanelSource -match 'VideoPromptInput_PreviewKeyDown' -eq $false -or
    $videoPanelSource -notmatch 'ChatInteractionPolicy\.ResolveEnter' -or
    $videoPanelSource -notmatch 'InputHistoryNavigator') {
    throw 'Video prompt input must reuse chat Enter, Shift+Enter, and history behavior.'
}
if ($mainPageSource -notmatch 'ComposerTextBoxLayout\.Apply\(InputBox, ActualHeight\)' -or
    $videoPanelSource -notmatch 'ComposerTextBoxLayout\.Apply') {
    throw 'Chat and video inputs must share the bounded adaptive height implementation.'
}
$chatTaskStatusSurface = $mainPage.SelectSingleNode("//local:WorkspaceSurface[@x:Name='ChatTaskStatusSurface']", $pageNs)
$chatNotice = $mainPage.SelectSingleNode("//xaml:TextBlock[@x:Name='NoticeText']", $pageNs)
$chatStatusRow = $mainPage.SelectSingleNode("//local:WorkspaceSurface[@x:Name='ChatTaskStatusSurface']/xaml:Grid", $pageNs)
if ($null -eq $chatTaskStatusSurface -or $null -eq $chatStatusRow -or $null -eq $chatNotice -or
    $chatNotice.ParentNode -ne $chatStatusRow -or $chatStatusRow.ParentNode -ne $chatTaskStatusSurface) {
    throw 'Chat notices must own a dedicated status surface above the transcript.'
}
$chatStatusActions = $chatStatusRow.SelectSingleNode("xaml:StackPanel[@Grid.Column='1']", $pageNs)
if ($null -eq $chatStatusActions) { throw 'Chat status actions must sit beside the notice.' }
Require-Equal '{StaticResource WorkspaceStatusActionsStyle}' $chatStatusActions.Style 'Chat must use the shared status-actions layout.'
$chatNoticeAction = $chatStatusActions.SelectSingleNode("xaml:Button[@x:Name='ChatNoticeAction']", $pageNs)
if ($null -eq $chatNoticeAction -or $chatNoticeAction.Visibility -ne 'Collapsed' -or
    $chatNoticeAction.Click -ne 'ChatNoticeAction_Click') { throw 'Chat notice action must be opt-in for the current notice.' }
Require-Equal '{StaticResource ToolbarButtonStyle}' $chatNoticeAction.Style 'Chat notice actions must use a compact button.'
Require-Equal '{StaticResource WorkspaceStatusSurfaceStyle}' $chatTaskStatusSurface.Style 'Chat status must use the shared workspace status surface.'
Require-Equal '{StaticResource WorkspaceStatusSurfaceStyle}' $chatTaskStatusSurface.Style 'Chat must use the shared status height.'
Require-Equal '{StaticResource WorkspaceStatusTextStyle}' $chatNotice.Style 'Chat status must use the same selectable display style as video and hanhua.'
$workspaceStatusActionsStyle = $appXaml.SelectSingleNode("//xaml:Style[@x:Key='WorkspaceStatusActionsStyle']", $appNs)
if ($null -eq $workspaceStatusActionsStyle) { throw 'Shared workspace status-actions style is missing.' }
Require-Equal 'Horizontal' $workspaceStatusActionsStyle.SelectSingleNode("xaml:Setter[@Property='Orientation']", $appNs).Value 'Status actions must share one horizontal layout.'
Require-Equal '8' $workspaceStatusActionsStyle.SelectSingleNode("xaml:Setter[@Property='Spacing']", $appNs).Value 'Status actions must use the shared 8-DIP gap.'
Require-Equal 'Center' $workspaceStatusActionsStyle.SelectSingleNode("xaml:Setter[@Property='VerticalAlignment']", $appNs).Value 'Status actions must share the status-text baseline.'
$videoStatusActions = $videoTaskStatusSurface.SelectSingleNode("xaml:Grid/xaml:StackPanel[@Grid.Column='1']", $videoNs)
if ($null -eq $videoStatusActions) { throw 'Video status actions container is missing.' }
Require-Equal '{StaticResource WorkspaceStatusActionsStyle}' $videoStatusActions.Style 'Video progress and error actions must use the shared status-actions layout.'
if ($mainPageSource -notmatch 'bool chat\s*=\s*SelectedWorkspace == ChatModeItem' -or
    $mainPageSource -notmatch 'bool notice\s*=\s*chat\s*&&' -or
    $mainPageSource -notmatch 'NoticeText\.Visibility\s*=\s*notice\s*\?\s*Visibility\.Visible' -or
    $mainPageSource -notmatch 'ChatTaskStatusSurface\.Visibility\s*=\s*notice\s*\?\s*Visibility\.Visible' -or
    $null -ne $mainPage.SelectSingleNode("//*[@x:Name='ChatHomeModelStatus' or @x:Name='ComposerModelName']", $pageNs)) {
    throw 'Reserve the chat notice for actionable feedback. Model status and name each have one owner.'
}
foreach ($handler in @(
    @{ Name = 'NewVideoSession'; Owner = 'VideoPanel' },
    @{ Name = 'DeleteVideoSessionButton_Click'; Owner = 'VideoPanel' },
    @{ Name = 'VideoSessionPicker_SelectionChanged'; Owner = 'VideoPanel' },
    @{ Name = 'NewHanhuaSession'; Owner = 'HanhuaPanel' },
    @{ Name = 'DeleteHanhuaSessionButton_Click'; Owner = 'HanhuaPanel' },
    @{ Name = 'HanhuaSessionPicker_SelectionChanged'; Owner = 'HanhuaPanel' }
)) {
    $match = [regex]::Match($mainPageSource, "(?ms)^    private\s+(?:async\s+)?void\s+$($handler.Name)\b.*?(?=^    private\s|\z)")
    if (-not $match.Success) { throw "Workspace session handler is missing: $($handler.Name)" }
    if ($match.Value -match '\bSetNotice\s*\(') {
        throw "Workspace session handler '$($handler.Name)' must not write the chat-only NoticeText."
    }
    $ownerFeedback = $match.Value -match "$($handler.Owner)\.Show(?:Workspace|Background)Notice\s*\("
    if (-not $ownerFeedback) {
        throw "Workspace session handler '$($handler.Name)' must send its feedback to $($handler.Owner)."
    }
}
$workspaceNewRoute = [regex]::Match($navigationSource, "(?ms)^    private void NewWorkspaceSession\b.*?(?=^    private\s|\z)")
if (!$workspaceNewRoute.Success -or $workspaceNewRoute.Value -notmatch 'SelectedWorkspace == VideoModeItem' -or
    $workspaceNewRoute.Value -notmatch 'NewVideoSession\s*\(\s*\)' -or
    $workspaceNewRoute.Value -notmatch 'SelectedWorkspace == ImageDockButton' -or
    $workspaceNewRoute.Value -notmatch 'NewImageSession\s*\(\s*\)' -or
    $workspaceNewRoute.Value -notmatch 'SelectedWorkspace == HanhuaModeItem' -or
    $workspaceNewRoute.Value -notmatch 'NewHanhuaSession\s*\(\s*\)') {
    throw 'The single New command must route to the matching workspace session helper.'
}
foreach ($obsolete in @('NewVideoSessionButton', 'NewHanhuaSessionButton', 'NewVideoSessionButton_Click', 'NewHanhuaSessionButton_Click')) {
    if ($mainPage.OuterXml -match $obsolete -or $mainPageSource -match "\b$obsolete\b") {
        throw "Obsolete duplicate workspace New control remains: $obsolete"
    }
}
foreach ($panelContract in @(
    @{ Source = $videoPanelSource; Name = 'VideoGenerationPanel' },
    @{ Source = $hanhuaPanelSource; Name = 'HanhuaPanel' }
)) {
    if ($panelContract.Source -notmatch 'public\s+void\s+ShowWorkspaceNotice\s*\(\s*string\s+message\s*\)') {
        throw "$($panelContract.Name) must expose an explicit per-workspace notice entry point."
    }
}
$latestButton = $mainPage.SelectSingleNode("//xaml:Button[@AutomationProperties.AutomationId='GoToLatestTranscriptButton']", $pageNs)
if ($null -eq $latestButton) { throw 'Readers of older messages need a way to return to the latest message.' }
foreach ($automationId in @('TextImportButton', 'ReleaseTextModelButton', 'VideoImportButton', 'ReleaseVideoModelButton', 'StartupModelSetting', 'StartupPageSetting')) {
    $node = $settingsPanel.SelectSingleNode("//*[@AutomationProperties.AutomationId='$automationId']", $settingsNs)
    if ($null -eq $node) { throw "Required model-card control is missing: $automationId" }
}
foreach ($automationId in @('VideoOutputFormatSetting', 'VideoCodecSetting')) {
    if ($null -eq $settingsPanel.SelectSingleNode("//*[@AutomationProperties.AutomationId='$automationId']", $settingsNs)) {
        throw "Video SaveVideo output setting is missing: $automationId"
    }
}
foreach ($removedId in @('StartTextModelButton', 'StartVideoModelButton')) {
    if ($null -ne $settingsPanel.SelectSingleNode("//*[@AutomationProperties.AutomationId='$removedId']", $settingsNs)) {
        throw "Do not add a duplicate start action in settings: $removedId"
    }
}
foreach ($obsolete in @('StartTextModelPageButton','StartVideoModelPageButton','ModelStartFromComposer')) {
    if ($null -ne $mainPage.SelectSingleNode("//*[@AutomationProperties.AutomationId='$obsolete']", $pageNs)) {
        throw "Use the model context menu instead of duplicating the lifecycle action: $obsolete"
    }
}
foreach ($entry in @('UseMemosSetting','SaveChatLogsSetting','OpenLogsDirectorySetting')) {
    if (-not $settingsPanel.SelectSingleNode("//*[@AutomationProperties.AutomationId='$entry']", $settingsNs)) {
        throw "Missing memory or logging setting: $entry"
    }
}
$settingsExpanderItems = @($settingsPanel.SelectNodes('//toolkit:SettingsExpander/toolkit:SettingsExpander.Items/*', $settingsNs))
foreach ($item in $settingsExpanderItems) {
    if ($item.LocalName -ne 'SettingsCard') {
        throw "SettingsExpander.Items can only contain SettingsCard children; found $($item.LocalName), which would receive the incompatible implicit SettingsCard style when expanded."
    }
}
if ($mainPageSource -notmatch 'CreateSettingsFilePicker\("\.gguf"\)' -or $mainPageSource -notmatch 'Microsoft\.Windows\.Storage\.Pickers\.FileOpenPicker') {
    throw 'Text-model selection must use a native Microsoft.Windows.Storage.Pickers.FileOpenPicker.'
}
if ($mainWindowSource -notmatch 'public\s+WindowId\s+AppWindowId\s*=>\s*_appWindow\.Id' -or
    $mainPageSource -notmatch 'new Microsoft\.Windows\.Storage\.Pickers\.FileOpenPicker\(window\.AppWindowId\)' -or
    $mainPageSource -match 'SettingsPanel\.XamlRoot\.ContentIslandEnvironment\.AppWindowId') {
    throw 'Text-model file selection must use the top-level MainWindow AppWindowId and surface picker failures.'
}
if ($mainPageSource -notmatch 'ApplyStartupModelSelectionAsync' -or
    $mainPageSource -notmatch 'StartupModelSelection\.Video' -or
    $mainPageSource -notmatch 'StartupModelSelection\.None') {
    throw 'Client startup must route the persisted text/video/none selection.'
}
if ($mainPageSource -notmatch 'StartupPageSelection\.Resolve' -or
    $settingsPanelSource -notmatch 'StartupPage\s*=\s*ReadStartupPage\(\)') {
    throw 'Client startup must open the page saved in settings.'
}
if ($mainPageSource -match 'HasInterruptedWork\)\s*\{[^}]*ModeSelector') {
    throw 'Interrupted hanhua or video work must not replace the saved startup page.'
}
if ($settingsPanelSource -notmatch 'StartupPage\s*=\s*preservedVideo\.StartupPage' -or
    $settingsPanelSource -notmatch 'StartupModel\s*=\s*preservedVideo\.StartupModel' -or
    $settingsPanelSource -notmatch 'EnforceTextVideoModelExclusivity\s*=\s*preservedVideo\.EnforceTextVideoModelExclusivity') {
    throw 'Resetting a text module must retain the current General startup and residency draft.'
}
$models = $mainPage.SelectSingleNode("//*[@x:Name='WorkspaceModelFooter']/*[@x:Name='WorkspaceModelsHost']", $pageNs)
if ($null -eq $models -or $null -ne $mainPage.SelectSingleNode("//*[@x:Name='WorkspaceSessionBar']//*[@x:Name='WorkspaceModelsHost']", $pageNs)) {
    throw 'The compact model group belongs below the workspace, outside the session header.'
}
$picker = $models.SelectSingleNode("xaml:Button[@x:Name='ComposerModelButton' and @Click='ComposerModel_Click']", $pageNs)
if ($null -eq $picker -or $null -eq $picker.SelectSingleNode("xaml:Button.ContextFlyout/xaml:MenuFlyout[@Opening='ModelPicker_Opening']", $pageNs)) {
    throw 'The model name must open settings on click and expose a profile context menu.'
}
foreach ($summaryName in @('TextModelSummaryText', 'VideoModelSummaryText', 'ImageModel')) {
    if ($null -eq $picker.SelectSingleNode(".//xaml:TextBlock[@x:Name='$summaryName']", $pageNs)) {
        throw "The model picker must display the selected profile: $summaryName"
    }
}
if ($models.SelectSingleNode(".//*[@x:Name='QwenStatusText' or @x:Name='VideoModelStatusText' or @x:Name='QwenStatusBorder' or @x:Name='VideoStatusBorder']", $pageNs)) {
    throw 'A persistent service label duplicates the model selector. Show its state on hover.'
}
if ($models.SelectNodes(".//xaml:Button", $pageNs).Count -ne 3 -or
    !$models.SelectSingleNode("./xaml:Button[@x:Name='WorkspaceModelLock' and @Click='WorkspaceModelLock_Click' and @Visibility='Collapsed']", $pageNs) -or
    !$models.SelectSingleNode("./xaml:Button[@x:Name='WorkspaceModelMenu' and @Click='WorkspaceModelMenu_Click']", $pageNs) -or
    !$picker.SelectSingleNode(".//xaml:ProgressRing[@x:Name='ComposerModelProgress']", $pageNs) -or
    !$picker.SelectSingleNode(".//*[@x:Name='ModelStatusMark']", $pageNs)) {
    throw 'The model picker must own idle, running and progress feedback in one control.'
}
$videoProgress = $videoPanel.SelectSingleNode("//xaml:ProgressBar[@x:Name='VideoJobProgress']", $videoNs)
Require-Equal 'Collapsed' $videoProgress.Visibility 'Idle video progress must not occupy a visible line.'
$commandSurfaceStyle = $appXaml.SelectSingleNode("//xaml:Style[@x:Key='CommandSurfaceStyle']", $appNs)
if ($null -eq $commandSurfaceStyle) { throw 'Chat, video, and hanhua footers must share CommandSurfaceStyle.' }
if ($null -ne $commandSurfaceStyle.SelectSingleNode("xaml:Setter[@Property='MaxWidth']", $appNs)) {
    throw 'CommandSurfaceStyle must inherit its desktop width from WorkspaceLayoutHost, not impose another cap.'
}
Require-Equal 'Transparent' $commandSurfaceStyle.SelectSingleNode("xaml:Setter[@Property='Background']", $appNs).Value 'Command surface must stay quiet below the primary workspace.'
Require-Equal '0,1,0,0' $commandSurfaceStyle.SelectSingleNode("xaml:Setter[@Property='BorderThickness']", $appNs).Value 'Command surface must use only its upper divider.'
Require-Equal '0' $commandSurfaceStyle.SelectSingleNode("xaml:Setter[@Property='CornerRadius']", $appNs).Value 'Command surface must not add a footer card.'
Require-Equal '4,8' $commandSurfaceStyle.SelectSingleNode("xaml:Setter[@Property='Padding']", $appNs).Value 'Command surface padding must follow the compact 4px-grid rhythm.'
$videoCommandSurface = $videoPanel.SelectSingleNode("//local:WorkspaceSurface[@x:Name='VideoCommandSurface']", $videoNs)
if ($null -eq $videoCommandSurface) { throw 'Video footer must present status and actions as one intentional command surface.' }
Require-Equal '4' $videoCommandSurface.Attributes['Grid.Row'].Value 'Video command surface must follow the landing-tail row and occupy the shared footer row.'
Require-Equal '{StaticResource CommandSurfaceStyle}' $videoCommandSurface.Style 'Video footer must use the shared command surface.'
$chatCommandSurface = $mainPage.SelectSingleNode("//local:WorkspaceSurface[@x:Name='ChatFooterHost']", $pageNs)
if ($null -eq $chatCommandSurface) { throw 'Chat footer must use the same command surface as video and hanhua.' }
Require-Equal '{StaticResource CommandSurfaceStyle}' $chatCommandSurface.Style 'Chat footer must use the shared command surface.'
$hanhuaCommandSurface = $hanhuaPanel.SelectSingleNode("//local:WorkspaceSurface[@x:Name='HanhuaCommandSurface']", $hanhuaNs)
if ($null -eq $hanhuaCommandSurface) { throw 'Hanhua footer must use the same command surface as chat and video.' }
Require-Equal '{StaticResource CommandSurfaceStyle}' $hanhuaCommandSurface.Style 'Hanhua footer must use the shared command surface.'
if ($videoProgress.SelectSingleNode("ancestor::local:WorkspaceSurface[@x:Name='VideoTaskStatusSurface']", $videoNs) -ne $videoTaskStatusSurface) {
    throw 'Busy video progress must remain with the main-content task status.'
}
$cancelVideo = $videoPanel.SelectSingleNode("//xaml:Button[@x:Name='CancelVideoButton']", $videoNs)
Require-Equal 'Collapsed' $cancelVideo.Visibility 'Cancel action must only appear while a video job is active.'
foreach ($buttonName in @('OpenVideoOutputButton', 'CancelVideoButton')) {
    $button = $videoPanel.SelectSingleNode("//xaml:Button[@x:Name='$buttonName']", $videoNs)
    Require-Equal '{StaticResource ToolbarButtonStyle}' $button.Style "Video action '$buttonName' must use the shared compact toolbar sizing."
}
$videoFooterGrid = $videoPanel.SelectSingleNode("//local:WorkspaceSurface[@x:Name='VideoCommandSurface']/xaml:Grid", $videoNs)
Require-Equal '12' $videoFooterGrid.ColumnSpacing 'Video footer must use the shared 12-DIP column separation.'
Require-Equal '6' $videoFooterGrid.SelectSingleNode("xaml:StackPanel[@Grid.Column='0']", $videoNs).Spacing 'Video footer left actions must use the compact 6-DIP spacing.'
$iconStyle = $appXaml.SelectSingleNode("//xaml:Style[@x:Key='ComposerIconButtonStyle']", $appNs)
Require-Equal '{StaticResource QuietToolbarButtonStyle}' $iconStyle.BasedOn 'Composer icons must retain the quiet toolbar appearance.'
$chatMore = $mainPage.SelectSingleNode("//xaml:Button[@x:Name='MoreButton']", $pageNs)
if ($null -eq $chatMore -or $chatMore.Style -ne '{StaticResource ComposerIconButtonStyle}' -or
    $null -eq $chatMore.SelectSingleNode('xaml:Button.Flyout/xaml:MenuFlyout', $pageNs)) {
    throw 'Chat More must remain a reachable quiet overflow action with its command flyout.'
}
if ($null -ne $hanhuaPanel.SelectSingleNode("//*[@AutomationProperties.AutomationId='HanhuaSettingsButton']", $hanhuaNs)) {
    throw 'Hanhua footer must not duplicate the shared rail settings entry.'
}
$startVideo = $videoPanel.SelectSingleNode("//xaml:Button[@x:Name='StartVideoButton']", $videoNs)
Require-Equal '{StaticResource WorkspacePrimaryButtonStyle}' $startVideo.Style 'Generate action must use the same primary style as chat send and hanhua start.'
if ($startVideo.SelectSingleNode("ancestor::local:WorkspaceSurface[@x:Name='VideoCommandSurface']", $videoNs) -eq $videoCommandSurface) {
    throw 'Generate action belongs on the composer body row, beside the prompt.'
}
foreach ($actionName in @('OpenVideoOutputButton', 'CancelVideoButton')) {
    $action = $videoPanel.SelectSingleNode("//xaml:Button[@x:Name='$actionName']", $videoNs)
    if ($action.SelectSingleNode("ancestor::local:WorkspaceSurface[@x:Name='VideoCommandSurface']", $videoNs) -ne $videoCommandSurface) {
        throw "Video action '$actionName' must belong to the unified command surface."
    }
}
function Assert-ComposerPrimary([System.Xml.XmlElement]$button, [string]$label) {
    Require-Equal '{StaticResource WorkspacePrimaryButtonStyle}' $button.Style "$label must use the shared composer primary style."
    $actionSlot = $button
    while ($null -ne $actionSlot -and $actionSlot.GetAttribute('Grid.Column') -ne '1') {
        $actionSlot = $actionSlot.ParentNode
    }
    if ($null -eq $actionSlot) { throw "$label must occupy the composer action column." }
    $expectedAlignment = 'Center'
    Require-Equal $expectedAlignment $actionSlot.VerticalAlignment "$label must keep its approved composer action baseline."
    if ($actionSlot.GetAttribute('Grid.Row') -eq '1') { return }

    # The selected video-studio layout keeps its settings header and editable
    # body above a dedicated third-row action strip; chat and hanhua retain the
    # two-row compact composer.
    $studioActionRow = $actionSlot
    while ($null -ne $studioActionRow -and ($studioActionRow.LocalName -ne 'Grid' -or
        $studioActionRow.GetAttribute('x:Name') -ne 'VideoActionRow' -or
        $studioActionRow.GetAttribute('Grid.Row') -ne '3' -or
        $studioActionRow.GetAttribute('Grid.ColumnSpan') -ne '2')) {
        $studioActionRow = $studioActionRow.ParentNode
    }
    if ($null -ne $studioActionRow) { return }

    $bodyGrid = $actionSlot
    while ($null -ne $bodyGrid -and ($bodyGrid.LocalName -ne 'Grid' -or $bodyGrid.GetAttribute('Grid.Row') -ne '1' -or $bodyGrid.GetAttribute('Grid.ColumnSpan') -ne '2')) {
        $bodyGrid = $bodyGrid.ParentNode
    }
    if ($null -eq $bodyGrid) { throw "$label must belong to the shared composer body row." }
}
Assert-ComposerPrimary $startVideo 'Generate'
$chatSend = $mainPage.SelectSingleNode("//xaml:Button[@x:Name='SendButton']", $pageNs)
Assert-ComposerPrimary $chatSend 'Send'
$hanhuaStart = $hanhuaPanel.SelectSingleNode("//xaml:Button[@x:Name='ComposerStartButton']", $hanhuaNs)
Assert-ComposerPrimary $hanhuaStart 'Hanhua start'
$hanhuaSourceButton = $hanhuaComposer.SelectSingleNode(".//xaml:Button[@x:Name='HanhuaPickFolderSurface' and @Click='PickSourceButton_Click']", $hanhuaNs)
$hanhuaAlternateImageButton = $hanhuaComposer.SelectSingleNode(".//xaml:Button[@x:Name='HanhuaAlternateImageSource' and @Click='PickSourceButton_Click']", $hanhuaNs)
if ($null -eq $hanhuaSourceButton -or $null -eq $hanhuaAlternateImageButton -or
    $null -eq $hanhuaSourceButton.SelectSingleNode(".//xaml:TextBlock[@AutomationProperties.AutomationId='HanhuaSourcePath']", $hanhuaNs) -or
    $null -ne $hanhuaComposer.SelectSingleNode(".//xaml:TextBox[@AutomationProperties.AutomationId='HanhuaSourcePath']", $hanhuaNs)) {
    throw 'The input card must retain the primary source picker, alternate image picker, and path summary without a read-only editor.'
}
foreach ($fragment in @(
    'new FileOpenPicker\(XamlRoot\.ContentIslandEnvironment\.AppWindowId\)',
    'picker\.PickSingleFileAsync\(\)',
    '_pickFolder\(kind == HanhuaKind\.Image',
    'PickStudioSourceAsync\(kind, alternateImageSource: false, forceSingleImage: false\)',
    'PickStudioSourceAsync\(HanhuaKind\.Image, alternateImageSource: true, forceSingleImage: true\)',
    'ReferenceEquals\(sender, HanhuaAlternateImageSource\)'
)) {
    if ($hanhuaPanelSource -notmatch $fragment) {
        throw "Hanhua source selection must keep both single-image and folder routes: $fragment"
    }
}
if ($null -ne $hanhuaStart.SelectSingleNode("ancestor::xaml:ScrollViewer", $hanhuaNs)) {
    throw 'An outer scroller must not cover the directory action and start button.'
}
foreach ($option in @('HanhuaKind','HanhuaEngine')) {
    if ($null -eq $hanhuaComposer.SelectSingleNode(".//xaml:ComboBox[@AutomationProperties.AutomationId='$option']", $hanhuaNs)) {
        throw "Missing translation option $option"
    }
}
if ($videoPanelSource -notmatch 'VideoJobProgress\.Visibility\s*=\s*generating\s*\?\s*Visibility\.Visible\s*:\s*Visibility\.Collapsed' -or
    $videoPanelSource -notmatch 'CancelVideoButton\.Visibility\s*=\s*generating\s*\?\s*Visibility\.Visible\s*:\s*Visibility\.Collapsed') {
    throw 'Busy-only video progress and cancel visibility must be synchronized with generation state.'
}
if ($null -ne $videoPanel.SelectSingleNode("//*[@AutomationProperties.AutomationId='VideoSettingsButton']", $videoNs)) {
    throw 'Video footer must not duplicate the shared rail settings entry.'
}
if ($videoPanelSource -notmatch 'EnsureAvailableAsync' -or $videoPanelSource -notmatch 'CancelAsync') {
    throw 'Video panel must start the verified local service and support exact job cancellation.'
}
if ($videoPanelSource -notmatch 'StopServiceAsync') {
    throw 'Exit-and-stop must stop the configured video service, including a safely identified reused listener.'
}
$handoff = Get-Content -Raw -Encoding UTF8 -LiteralPath (Join-Path $root 'src\QwenLocalChat.WinUI\MainPage.ModelHandoff.cs')
if ($mainPageSource -notmatch 'PrepareForVideoAsync' -or $mainPageSource -notmatch 'PrepareForLocalModelAsync\(Resident\.Video' -or
    $handoff -notmatch 'ReleaseOwnedIdleModelAsync' -or $handoff -notmatch 'TryStopOwnedIdleAsync' -or
    $handoff -match '\.(StopServiceAsync|UnloadReusedAsync)\(' -or $handoff -notmatch 'IsModelLocked') {
    throw 'Model handoff must protect locked and unowned services and confirm idle before release.'
}
$hanhuaRows = $hanhuaPanel.SelectNodes('/xaml:UserControl/xaml:Grid/xaml:Grid.RowDefinitions/xaml:RowDefinition', $hanhuaNs)
if ($hanhuaRows.Count -ne 5) { throw 'Hanhua page must reserve its shared resize bar and empty-workspace landing tail.' }
Require-Equal '*' $hanhuaRows[0].Height 'Hanhua primary log surface must remain the flexible reading row.'
Require-Equal 'Auto' $hanhuaRows[1].Height 'Hanhua resize bar must stay in its own automatic hit row.'
Require-Equal 'Auto' $hanhuaRows[2].Height 'Hanhua composer must remain content-sized under the adjustable log region.'
Require-Equal '0.65*' $hanhuaRows[3].Height 'Hanhua landing tail must lift the empty workspace composer into the shared responsive composition.'
Require-Equal '{StaticResource WorkspaceCommandAreaHeight}' $hanhuaRows[4].Height 'Hanhua command surface must use the shared command-area metric.'
if ($null -eq $hanhuaPanel.SelectSingleNode("//local:WorkspaceResizeBar[@x:Name='HanhuaInputResizeBar']", $hanhuaNs)) {
    throw 'Hanhua must use the shared accessible resize bar between log and composer.'
}
$hanhuaComposerUpdated = $hanhuaPanel.SelectSingleNode("//local:WorkspaceSurface[@x:Name='HanhuaComposerHost']", $hanhuaNs)
Require-Equal '2' $hanhuaComposerUpdated.Attributes['Grid.Row'].Value 'Hanhua composer must follow the dedicated resize-bar row.'
$hanhuaCommandUpdated = $hanhuaPanel.SelectSingleNode("//local:WorkspaceSurface[@x:Name='HanhuaCommandSurface']", $hanhuaNs)
Require-Equal '4' $hanhuaCommandUpdated.Attributes['Grid.Row'].Value 'Hanhua command surface must follow the landing-tail row.'
# Per-page content is separate, but manual height has one owner. Geometry and
# persistence after actual adjustment are checked by the window probe.
foreach ($panelSource in @($videoPanelSource, $hanhuaPanelSource)) {
    if ($panelSource -notmatch 'ComposerHeightChanged' -or
        $panelSource -match '\.(VideoInputRatio|HanhuaInputRatio)\b') {
        throw 'A workspace must delegate manual height changes to the shared owner.'
    }
}
foreach ($panel in @('VideoPanel','HanhuaPanel')) {
    if ($mainPageSource -notmatch "$panel\.ComposerHeightChanged\s*\+=\s*SetSharedComposerHeight") {
        throw "Missing shared composer height subscription for $panel."
    }
}
$hanhuaLayoutBoundsPath = Join-Path $root 'src\QwenLocalChat.Core\HanhuaLayoutBounds.cs'
$hanhuaLayoutBoundsSource = Get-Content -Raw -Encoding UTF8 -LiteralPath $hanhuaLayoutBoundsPath
foreach ($fragment in @('NormalMinimumLogViewportHeight', 'CompactMinimumLogViewportHeight', 'MinimumUsefulDragRange', 'ReadingLayoutPreferences\.MinimumManualInputRatio', 'ReadingLayoutPreferences\.MaximumManualInputRatio')) {
    if ($hanhuaLayoutBoundsSource -notmatch $fragment) { throw "Hanhua Core bounds contract drifted: $fragment" }
}
$buttonStyleKeys = @($appXaml.SelectNodes("//xaml:Style[@x:Key][@TargetType='Button']", $appNs) |
    ForEach-Object { $_.GetAttribute('Key', 'http://schemas.microsoft.com/winfx/2006/xaml') })
foreach ($toggle in $hanhuaPanel.SelectNodes('//xaml:ToggleButton', $hanhuaNs)) {
    $style = $toggle.GetAttribute('Style')
    if ($style -match '^\{StaticResource\s+([^}]+)\}$' -and $buttonStyleKeys -contains $Matches[1]) {
        throw "ToggleButton '$($toggle.GetAttribute('x:Name', 'http://schemas.microsoft.com/winfx/2006/xaml'))' must not use Button-only style '$($Matches[1])'."
    }
}
if ($null -eq $hanhuaPanel.SelectSingleNode("//xaml:ComboBox[@x:Name='EngineBox']", $hanhuaNs)) {
    throw 'Hanhua composer must expose the local/cloud engine dropdown.'
}
if ($hanhuaPanelSource -notmatch 'WorkspaceContextChanged' -or
    $mainPageSource -notmatch 'HanhuaPanel\.WorkspaceContextChanged\s*\+=' -or
    $mainPageSource -notmatch 'RefreshHanhuaModelChrome\(') {
    throw 'Cloud game translation must refresh the workspace model chrome instead of presenting a local fill-model action.'
}
$switchSource = Get-Content -Raw -Encoding UTF8 -LiteralPath (Join-Path $root 'src\QwenLocalChat.WinUI\MainPage.ModelSwitch.cs')
$signalSource = Get-Content -Raw -Encoding UTF8 -LiteralPath (Join-Path $root 'src\QwenLocalChat.WinUI\WorkspaceSignals.cs')
if ($switchSource -notmatch 'AppendModelCommands\(menu,' -or
    $mainPageSource -notmatch '(?s)void AppendModelCommands\(.+?if \(!IsCloudGameHanhua\(\)\).+?"QuickModel_Action"' -or
    $mainPageSource -notmatch '(?s)Task RunModelCommandAsync\(.+?if \(IsCloudGameHanhua\(\).+?return;' -or
    $mainPageSource -notmatch '"QuickModel_FreeVideo"' -or $mainPageSource -notmatch '"QuickModel_Settings"' -or
    $signalSource -notmatch 'SetItemStatus\(ComposerModelButton,' -or
    $signalSource -notmatch 'SetToolTip\(ComposerModelButton,') {
    throw 'The current model needs an accessible status, settings, and local-only lifecycle commands. Video memory and server controls are distinct.'
}
if ($null -eq $hanhuaPanel.SelectSingleNode("//xaml:Button[@x:Name='ComposerStartButton']", $hanhuaNs)) {
    throw 'Hanhua composer must keep the single start button next to the folder picker.'
}
if ($null -eq $hanhuaPanel.SelectSingleNode("//xaml:Button[@x:Name='CatchUpHanhuaButton']", $hanhuaNs)) {
    throw 'Hanhua footer must expose a one-click catch-up button for untranslated image pages.'
}
if ($null -eq $hanhuaPanel.SelectSingleNode("//xaml:Border[@x:Name='DuplicateConfirmBar']", $hanhuaNs)) {
    throw 'Hanhua composer must ask continue vs fresh before redoing a finished book.'
}
if ($null -eq $hanhuaPanel.SelectSingleNode("//xaml:Button[@x:Name='DuplicateContinueButton']", $hanhuaNs)) {
    throw 'The duplicate-book prompt must expose continue-last.'
}
if ($null -eq $hanhuaPanel.SelectSingleNode("//xaml:Button[@x:Name='DuplicateFreshButton']", $hanhuaNs)) {
    throw 'The duplicate-book prompt must expose a fresh start.'
}
if ($null -eq $hanhuaPanel.SelectSingleNode("//xaml:Button[@x:Name='DuplicateCancelButton']", $hanhuaNs)) {
    throw 'The duplicate-book prompt must be dismissible.'
}
if ($hanhuaPanelSource -match 'ContentDialog') {
    throw 'Hanhua must not use ContentDialog for the duplicate-book prompt.'
}
if ($hanhuaPanelSource -notmatch 'ShouldPromptInsteadOfFreshStart') {
    throw 'Starting a finished image folder must ask before creating a new work id.'
}
if ($null -ne $hanhuaPanel.SelectSingleNode("//xaml:Button[@x:Name='StartHanhuaButton']", $hanhuaNs)) {
    throw 'Hanhua footer must not repeat the start button already on the composer.'
}
$taskProgressSurface = $hanhuaPanel.SelectSingleNode("//local:WorkspaceSurface[@x:Name='HanhuaTaskProgressSurface']", $hanhuaNs)
if ($null -eq $taskProgressSurface.SelectSingleNode(".//xaml:TextBlock[@x:Name='HanhuaStatusBox']", $hanhuaNs) -or
    $null -eq $taskProgressSurface.SelectSingleNode(".//xaml:Button[@x:Name='HanhuaErrorDetailsButton']", $hanhuaNs)) {
    throw 'Hanhua task state and failure details must share the progress surface.'
}
$hanhuaStatus = $taskProgressSurface.SelectSingleNode(".//xaml:TextBlock[@x:Name='HanhuaStatusBox']", $hanhuaNs)
Require-Equal '{StaticResource WorkspaceStatusTextStyle}' $hanhuaStatus.Style 'Hanhua status must use the same selectable display style as chat and video.'
$hanhuaProgressSummary = $taskProgressSurface.SelectSingleNode(".//xaml:StackPanel[@x:Name='HanhuaProgressSummary']", $hanhuaNs)
if ($null -eq $hanhuaProgressSummary -or
    $null -eq $hanhuaProgressSummary.SelectSingleNode("xaml:Grid[@x:Name='HanhuaProgressLine']", $hanhuaNs) -or
    $null -eq $hanhuaProgressSummary.SelectSingleNode("xaml:TextBlock[@x:Name='HanhuaPhaseTitle']", $hanhuaNs)) {
    throw 'Hanhua stage and known progress must remain in one left-side compact group.'
}
$hanhuaJobPercentText = $hanhuaProgressSummary.SelectSingleNode(".//xaml:TextBlock[@x:Name='HanhuaJobPercentText']", $hanhuaNs)
if ($null -eq $hanhuaJobPercentText) { throw 'Hanhua progress must show a percent next to the bar.' }
Require-Equal '{StaticResource WorkspaceStatusTextStyle}' $hanhuaJobPercentText.Style 'Hanhua progress percent must share the status-text baseline typography.'
Require-Equal 'False' $hanhuaJobPercentText.IsTextSelectionEnabled 'Hanhua progress percent must remain a non-selectable label.'
Require-Equal '1' $hanhuaJobPercentText.MaxLines 'Hanhua progress percent must remain a single-line label.'
Require-Equal 'NoWrap' $hanhuaJobPercentText.TextWrapping 'Hanhua progress percent must not consume the status summary width.'
$hanhuaStatusDetails = $taskProgressSurface.SelectSingleNode(".//xaml:TextBlock[@x:Name='HanhuaStatusDetails']", $hanhuaNs)
if ($null -eq $hanhuaStatusDetails -or $null -eq $taskProgressSurface.SelectSingleNode(".//xaml:Button[@x:Name='HanhuaErrorDetailsButton']", $hanhuaNs)) {
    throw 'Hanhua details and the error-detail copy action must remain in the progress surface.'
}
if ($null -eq $hanhuaPanel.SelectSingleNode("//local:WorkspaceSurface[@x:Name='HanhuaCommandSurface']", $hanhuaNs)) {
    throw 'Hanhua footer must use a unified command surface.'
}
if ($null -eq $hanhuaPanel.SelectSingleNode("//local:WorkspaceIntroduction[@x:Name='HanhuaIntroduction']", $hanhuaNs)) {
    throw 'Hanhua main pane must present the shared task introduction when idle.'
}
if ($hanhuaPanelSource -notmatch 'HanhuaProgressStatus' -or $hanhuaPanelSource -notmatch 'StartElapsedTicker') {
    throw 'Hanhua footer must preserve a one-second elapsed clock.'
}
 $hanhuaComposerHint = $hanhuaPanel.SelectSingleNode("//xaml:TextBlock[@x:Name='HanhuaComposerHint']", $hanhuaNs)
if ($null -eq $hanhuaComposerHint) {
    throw 'Hanhua composer must explain the automatic pipeline and that the toolbar Start button is not required.'
}
if ($hanhuaPanelSource -notmatch 'HanhuaErrorPresentation') {
    throw 'Hanhua failures must use a short Chinese summary like video errors.'
}
if ($null -eq $settingsPanel.SelectSingleNode("//xaml:TextBox[@x:Name='HanhuaPackRootBox']", $settingsNs)) {
    throw 'Hanhua pack path must live in the text-model local-service card.'
}
# Check the shared policy and its three actual callers. The setting is
# intentionally read once. workspace_flow.py checks both switch positions.
if ($handoff -notmatch 'ExclusiveVideo\s*=>\s*_shared\.Settings\.EnforceTextVideoModelExclusivity' -or
    $handoff -notmatch 'Resident\.Chat\s*=>[^\r\n]*ExclusiveVideo' -or
    $handoff -notmatch 'Resident\.Video\s*=>[^\r\n]*ExclusiveVideo' -or
    $handoff -notmatch 'var release\s*=\s*ConflictsFor\(target\)') {
    throw 'Chat and video must honour the user preference for model residency.'
}
foreach ($route in @{ StartTextModelAsync = 'Chat'; PrepareForVideoAsync = 'Video'; RunChatTurnAsync = 'Chat' }.GetEnumerator()) {
    $body = [regex]::Match($mainPageSource, "(?ms)^    private async Task(?:<bool>)?\s+$($route.Key)\(.*?^    \}").Value
    if ($body -notmatch "PrepareForLocalModelAsync\(Resident\.$($route.Value)\b") {
        throw "Model residency policy is missing on $($route.Key)."
    }
}
$closeMethod = [regex]::Match($mainPageSource, 'public\s+Task<AppCloseDecision>\s+RequestCloseDecisionAsync\(\)[\s\S]*?private void CloseStopModelButton_Click').Value
if ([string]::IsNullOrWhiteSpace($closeMethod) -or $closeMethod -match 'await|IsHealthyAsync|IsServiceRunningAsync') {
    throw 'The exit prompt must render immediately without probing model-service health.'
}
$closeStop = $mainPage.SelectSingleNode("//xaml:Button[@x:Name='CloseStopModelButton']", $pageNs)
$closeKeep = $mainPage.SelectSingleNode("//xaml:Button[@x:Name='CloseKeepModelButton']", $pageNs)
$closeCancel = $mainPage.SelectSingleNode("//xaml:Button[@x:Name='CloseCancelButton']", $pageNs)
if ($null -eq $closeStop -or $null -eq $closeKeep -or $null -eq $closeCancel -or $closeStop.HasAttribute('Visibility')) {
    throw 'The inline exit prompt must always expose stop-services, keep-services, and cancel actions.'
}
Require-Equal $baseline.interaction.exitPrompt.primaryAction $closeStop.Content 'The primary exit action must explicitly close model services.'
Require-Equal $baseline.interaction.exitPrompt.secondaryAction $closeKeep.Content 'The secondary exit action must keep model services running.'
Require-Equal $baseline.interaction.exitPrompt.cancelAction $closeCancel.Content 'The exit prompt must retain cancel.'
if ($mainWindowSource -notmatch 'SetNativeCaptionOverlayLayers\(int layerCount\)' -or
    $mainWindowSource -notmatch 'ApplyModalScrim' -or
    $mainWindowSource -notmatch 'titleBar\.ButtonBackgroundColor\s*=\s*Colors\.Transparent' -or
    $mainWindowSource -notmatch 'titleBar\.ButtonHoverBackgroundColor\s*=\s*Tint\(_titleBarAccent\)' -or
    $mainWindowSource -notmatch 'titleBar\.ButtonInactiveBackgroundColor\s*=\s*Colors\.Transparent') {
    throw 'Native caption buttons must let the same XAML background and modal scrim show through in both activation states. Verify live changes with theme_caption.py.'
}
if ($mainPageSource -notmatch 'RefreshNativeCaptionOverlay\(\)' -or
    $mainPageSource -notmatch 'ClosePromptOverlay\.IsHitTestVisible\s*\?\s*1\s*:\s*0' -or
    $mainPageSource -notmatch 'ExpandedEditorOverlay\.IsHitTestVisible\s*\?\s*1\s*:\s*0') {
    throw 'The exit prompt and expanded editor must share the native caption overlay state.'
}
# Workspace actions select a specific output. The profile folder belongs in video settings.
$revealSource = Get-Content -Raw -LiteralPath (Join-Path $root 'src\QwenLocalChat.Core\WindowsFileReveal.cs')
$revealUi = Join-Path $root 'src\QwenLocalChat.WinUI'
$revealRoutes = @{
    'MainPage.Images.cs' = @('path')
    'MainPage.xaml.cs' = @('file.Path')
    'VideoGenerationPanel.xaml.cs' = @('path')
    'HanhuaPanel.xaml.cs' = @('rendered', 'reveal')
    'HanhuaPanel.Game.cs' = @('report')
}
foreach ($source in $revealRoutes.Keys) {
    $code = Get-Content -Raw -LiteralPath (Join-Path $revealUi $source)
    foreach ($target in $revealRoutes[$source]) {
        if (!$code.Contains("ExplorerFileReveal.Show($target)") -or $code.Contains('CreateExplorerSelectStartInfo(')) {
            throw "File action in $source must use first-open selection for $target"
        }
    }
}
$revealWindow = Get-Content -Raw -LiteralPath (Join-Path $revealUi 'ExplorerFileReveal.cs')
if (!$revealWindow.Contains('WindowsFileReveal.CreateExplorerSelectStartInfo(path)') -or
    !$revealWindow.Contains('ExplorerItemsView.TrySelect') -or !(Test-Path (Join-Path $root 'tests\WorkspaceWindowProbe\media_reveal.py'))) {
    throw 'The Explorer selection helper and first-use regression probe are required.'
}
if ($videoPanelSource -match 'Launcher\.LaunchFileAsync') {
    throw 'The video file action must select the current output in Explorer.'
}
foreach ($id in @('OpenVideoOutputDirectorySetting','HanhuaDefaultEngineSetting')) {
    if (-not $settingsPanel.SelectSingleNode("//*[@AutomationProperties.AutomationId='$id']", $settingsNs)) { throw "Missing workspace preference in Settings: $id" }
}
if ($revealSource -notmatch 'CreateExplorerSelectStartInfo' -or $revealSource -notmatch '/select,') {
    throw 'Explorer reveal helper must still support selecting an existing output file with /select.'
}
$openVideoOutput = $videoPanel.SelectSingleNode("//xaml:Button[@x:Name='OpenVideoOutputButton']", $videoNs)
Require-Equal $baseline.interaction.videoOutputReveal.actionLabel $openVideoOutput.Content 'The video output action label must describe file location.'
if ($null -eq $settingsPanel.SelectSingleNode("//*[@AutomationProperties.AutomationId='ModelExclusivitySetting']", $settingsNs)) {
    throw 'Settings must expose the shared text-video model exclusivity switch.'
}
if ($settingsPanelSource -notmatch 'EnforceTextVideoModelExclusivity\s*=\s*ModelExclusivityToggle\.IsOn') {
    throw 'The shared model exclusivity switch must participate in settings save and dirty checks.'
}
foreach ($automationId in @('VideoWidthSetting', 'VideoHeightSetting', 'VideoDurationSetting', 'VideoStepsSetting', 'VideoSeedSetting', 'VideoRandomSeedSetting', 'VideoPromptPhrasesExpander', 'ResetVideoPromptPhrasesButton')) {
    $node = $settingsPanel.SelectSingleNode("//*[@AutomationProperties.AutomationId='$automationId']", $settingsNs)
    if ($null -eq $node) { throw "Required video settings control is missing: $automationId" }
}
foreach ($automationId in @('VideoJobParametersExpander', 'VideoJobWidthSetting', 'VideoJobHeightSetting', 'VideoJobDurationSetting', 'VideoJobStepsSetting', 'VideoJobSeedSetting', 'VideoJobRandomSeedSetting', 'VideoJobExtremeRealismLoraSetting', 'VideoJobExtremeRealismLoraStrengthSetting', 'VideoLoraEdit', 'VideoLoraFiles', 'VideoLoraAlias', 'VideoLoraSave', 'VideoLoraCancel', 'VideoLoraAuto', 'ResetVideoJobParametersButton')) {
    if ($null -eq $videoPanel.SelectSingleNode("//*[@AutomationProperties.AutomationId='$automationId']", $videoNs)) {
        throw "This-job video parameter control is missing: $automationId"
    }
}
if ($videoPanelSource -notmatch 'VideoGenerationOverrides' -or $videoPanelSource -notmatch '\.ApplyTo\(CurrentSettings\)') {
    throw 'Video composer must resolve this-job overrides in memory without writing global settings.'
}
if ($videoPanelSource -match 'SettingsStore' -or $videoPanelSource -match '_settingsStore') {
    throw 'Video composer must not own the persistent settings store; this-job parameters are request-local.'
}
foreach ($automationId in @('VideoProfileDisplayNameSetting', 'VideoProfileFpsSetting', 'VideoProfileAlignmentMultipleSetting', 'VideoProfileAlignmentOffsetSetting', 'VideoProfileMinimumDimensionSetting', 'VideoProfileMaximumDimensionSetting', 'VideoProfileDimensionStepSetting', 'VideoProfileMaximumPixelsSetting', 'VideoProfileMinimumDurationSetting', 'VideoProfileMaximumDurationSetting', 'VideoProfileMinimumStepsSetting', 'VideoProfileMaximumStepsSetting', 'VideoProfileMaxReferenceImagesSetting', 'VideoProfileRefImageSizeSetting', 'VideoProfileMaxReferenceVideosSetting', 'VideoProfileMaxReferenceAudiosSetting', 'VideoProfileTextToVideoSetting', 'VideoProfileFirstFrameSetting', 'VideoProfileFirstLastFrameSetting', 'VideoProfileDefaultModeSetting', 'VideoProfileCfgSetting', 'VideoProfileDenoiseSetting', 'VideoProfileSamplerSetting', 'VideoProfileSchedulerSetting', 'VideoProfileShiftVideoSetting', 'VideoProfileShiftAudioSetting', 'VideoProfileNegativePromptSetting')) {
    if ($null -eq $settingsPanel.SelectSingleNode("//*[@AutomationProperties.AutomationId='$automationId']", $settingsNs)) {
        throw "Editable video profile field is missing: $automationId"
    }
}
if ($settingsPanelSource -notmatch 'EditedVideoProfile' -or $mainPageSource -notmatch '_videoProfileStore\.Save') {
    throw 'Saving settings must include the edited video profile through the catalog store.'
}
$settingsContentScroll = $settingsPanel.SelectSingleNode("//xaml:ScrollViewer[@x:Name='SettingsContentScrollViewer']", $settingsNs)
if ($null -eq $settingsContentScroll) { throw 'Settings content must expose a named scroll owner so each section can reopen at the top.' }
$videoProfileExpander = $settingsPanel.SelectSingleNode("//xaml:Expander[@x:Name='VideoProfileParametersExpander']", $settingsNs)
Require-Equal 'Down' $videoProfileExpander.ExpandDirection 'Video profile parameters must expand downward inside the settings drawer.'
$videoDefaultsIndex = $settingsPanelMarkup.IndexOf('x:Name="VideoWidthBox"'.Replace('\', ''), [StringComparison]::Ordinal)
$videoWorkflowIndex = $settingsPanelMarkup.IndexOf('x:Name="VideoProfileParametersExpander"'.Replace('\', ''), [StringComparison]::Ordinal)
if ($videoDefaultsIndex -lt 0 -or $videoWorkflowIndex -lt 0 -or $videoDefaultsIndex -gt $videoWorkflowIndex) {
    throw 'Video generation defaults must precede the long workflow/profile expander in the rendered settings order.'
}
if ($settingsPanelSource -notmatch 'SettingsContentScrollViewer\.ChangeView' -or
    $videoProfileExpander.IsExpanded -ne 'False' -or
    $settingsPanelSource -match 'VideoProfileParametersExpander\.IsExpanded\s*=\s*kind == SettingsSectionKind\.Video' -or
    $settingsPanelSource -notmatch 'VideoProfileParametersExpander\.IsExpanded\s*=\s*true') {
    throw 'Settings must reopen at the top, keep the profile folded until requested and reveal invalid profile edits.'
}
if ($null -eq $settingsPanel.SelectSingleNode("//*[@x:Name='TextSettingsSection']//*[@x:Name='TextModelPathPickButton']", $settingsNs) -or
    $settingsPanelSource -notmatch 'profile\.Service\.ResolveModelPath\(_projectRoot\)') {
    throw 'The current text model needs its file picker and loader-relative file availability check.'
}
foreach ($automationId in @('TextModelProfileSetting', 'VideoModelProfileSetting', 'ImageModelProfileSetting', 'HanhuaFillProfileSetting', 'HanhuaDefaultKindSetting')) {
    $node = $settingsPanel.SelectSingleNode("//*[@AutomationProperties.AutomationId='$automationId']", $settingsNs)
    if ($null -eq $node) { throw "Each settings mode must expose a native model profile selector: $automationId" }
    Require-Equal 'ComboBox' $node.LocalName "Model profile selector '$automationId' must keep native keyboard and accessibility behavior."
}
if ($null -eq $settingsPanel.SelectSingleNode("//xaml:SelectorBar[@x:Name='SettingsSectionSelector']", $settingsNs)) {
    throw 'Settings drawer must expose text, video, and hanhua model sections.'
}
if ($null -eq $settingsPanel.SelectSingleNode("//xaml:SelectorBarItem[@x:Name='ImageSettingsSectionItem']", $settingsNs) -or
    $null -eq $settingsPanel.SelectSingleNode("//xaml:ComboBoxItem[@Tag='ImageSettingsSectionItem']", $settingsNs) -or
    $null -eq $settingsPanel.SelectSingleNode("//xaml:StackPanel[@x:Name='ImageSettingsSection']//xaml:Button[@x:Name='EditImageDefaults']", $settingsNs)) {
    throw 'Image settings must be reachable in both layouts with an editable parameter entry.'
}
# An editable current draft cannot substitute for the new-blank default, and
# both must identify the model and scope in the settings page itself.
$defaultEditor = $settingsPanel.SelectSingleNode("//*[@x:Name='ImageSettingsSection']//*[@x:Name='ImageDefaultsEditorHost']", $settingsNs)
$defaultSave = $settingsPanel.SelectSingleNode("//xaml:Button[@AutomationProperties.AutomationId='EditImageBlankDefaults']", $settingsNs)
if (!$defaultEditor -or !$defaultSave -or $defaultSave.SelectSingleNode("ancestor::xaml:ScrollViewer", $settingsNs) -or
    !($defaultSave.HasAttribute('Click') -or $defaultSave.HasAttribute('Command'))) {
    throw 'Image defaults require an inline editor and a separate, reachable Save in the header.'
}
foreach ($name in @('VideoHomeParameters', 'VideoCompactParameters', 'ImageParameters', 'ImageCompactParameters')) {
    $action = $mainPage.SelectSingleNode("//xaml:Button[@AutomationProperties.AutomationId='$name']", $pageNs)
    if (!$action -or !($action.HasAttribute('Click') -or $action.HasAttribute('Command')) -or
        !$action.SelectSingleNode(".//xaml:TextBlock[@AutomationProperties.AutomationId]", $pageNs)) {
        throw "Missing actionable generation readout: $name"
    }
}
$scopes = @('ImageSettingsOwner', 'ImageDefaultsSummary', 'EditImageDefaults', 'ImageBlankSummary')
foreach ($key in $scopes) {
    $scopeNode = $settingsPanel.SelectSingleNode("//*[@x:Name='ImageSettingsSection']//*[@AutomationProperties.AutomationId='$key']", $settingsNs)
    if ($null -eq $scopeNode) { throw "Missing current or new-draft image scope: $key" }
    if ($key.StartsWith('Edit') -and ($scopeNode.LocalName -ne 'Button' -or
        -not ($scopeNode.HasAttribute('Click') -or $scopeNode.HasAttribute('Command')))) {
        throw "Missing editable parameter action: $key"
    }
}
$exitPrompt = $mainPage.SelectSingleNode("//*[@x:Name='ClosePromptOverlay']", $pageNs)
if (-not $exitPrompt.GetAttribute('Tapped') -or -not $exitPrompt.GetAttribute('KeyDown')) {
    throw 'The exit prompt must support cancelling by backdrop and Escape.'
}
[xml]$nativeAccents = Get-Content -Raw -Encoding UTF8 -LiteralPath (Join-Path $root 'src\QwenLocalChat.WinUI\NativeAccentControlResources.xaml')
$accentNs = New-XamlNamespaceManager $nativeAccents
$checkedBrush = @{ ToggleButtonBackgroundChecked = 'AccentBrush'; ToggleButtonForegroundChecked = 'PrimaryActionTextBrush' }
foreach ($scheme in @('Light','Dark')) {
    foreach ($key in $checkedBrush.Keys) {
        $part = $nativeAccents.SelectSingleNode("//xaml:ResourceDictionary[@x:Key='$scheme']/*[@x:Key='$key']", $accentNs)
        if ($null -eq $part -or $part.GetAttribute('ResourceKey') -ne $checkedBrush[$key]) {
            throw "Checked button must follow the active palette: $scheme $key"
        }
    }
}
if ($null -ne $nativeAccents.SelectSingleNode("//xaml:ResourceDictionary[@x:Key='HighContrast']/*[starts-with(@x:Key,'ToggleButton')]", $accentNs)) {
    throw 'Keep platform high-contrast ToggleButton resources.'
}
if ($null -eq $settingsPanel.SelectSingleNode("//xaml:SelectorBarItem[@x:Name='AppearanceSettingsSectionItem']", $settingsNs) -or
    $null -eq $settingsPanel.SelectSingleNode("//local:AppearanceSettingsView[@x:Name='AppearanceSettingsSection']", $settingsNs)) {
    throw 'Settings selector must include the independent appearance section.'
}
if ($settingsStoreSource -notmatch 'public const string Appearance = "appearance"' -or
    $settingsPanelSource -notmatch 'SettingsSectionKind\.Appearance' -or
    $settingsPanelSource -notmatch 'AppearanceSettingsSection\.Visibility') {
    throw 'Appearance settings must have a persisted selector kind and its own visibility route.'
}
if ($null -eq $settingsPanel.SelectSingleNode("//xaml:SelectorBarItem[@x:Name='StarterSettingsSectionItem']", $settingsNs) -or
    $null -eq $settingsPanel.SelectSingleNode("//local:StarterSettingsView[@x:Name='StarterSettingsSection']", $settingsNs)) {
    throw 'Settings selector must include the independent starter-module section.'
}
if ($settingsStoreSource -notmatch 'public const string Starter = "starter"' -or
    $settingsPanelSource -notmatch 'SettingsSectionKind\.Starter' -or
    $settingsPanelSource -notmatch 'StarterSettingsSection\.Visibility') {
    throw 'Starter modules must have a persisted selector kind and their own visibility route.'
}
foreach ($automationId in @('StarterWorkspacePicker', 'StarterActionPicker', 'StarterModulePicker', 'NewStarterModuleButton', 'StarterModuleNameSetting', 'StarterModulePromptSetting', 'SaveStarterModuleButton', 'DiscardStarterModuleButton', 'DeleteStarterModuleButton', 'ConfirmDeleteStarterModuleButton', 'CancelDeleteStarterModuleButton', 'StarterBuiltinPicker', 'RestoreStarterModuleButton', 'ConfirmRestoreStarterModuleButton', 'CancelRestoreStarterModuleButton', 'StarterModuleFeedback')) {
    if ($null -eq $starterSettingsView.SelectSingleNode("//*[@AutomationProperties.AutomationId='$automationId']", $starterSettingsNs)) {
        throw "Starter-module control is missing: $automationId"
    }
}
foreach ($fragment in @('StarterController.ItemsFor(_workspace)', 'StarterController.Save(_workspace', 'StarterController.Remove(_workspace', 'StarterController.Restore(_workspace', 'HasDraftChanges')) {
    if ($starterSettingsViewSource -notmatch [regex]::Escape($fragment)) { throw "Starter-module API route is missing: $fragment" }
}
foreach ($automationId in @('AppearanceIconPicker', 'AppearanceImportIconButton', 'AppearanceFollowThemeIconButton', 'AppearanceArtworkPicker', 'AppearanceImportArtworkButton', 'AppearanceNoArtworkButton', 'AppearanceArtworkPlacement', 'AppearanceRailColorPicker', 'AppearanceCanvasColorPicker', 'AppearanceAccentColorPicker', 'AppearanceApplyCustomColorsButton', 'AppearanceNewStyleButton', 'AppearanceStyleName', 'AppearanceStyleRailColor', 'AppearanceStyleCanvasColor', 'AppearanceStyleAccentColor', 'AppearanceStylePlacement', 'AppearanceStyleIconPicker', 'AppearanceStyleArtworkPicker', 'AppearanceSaveStyleButton', 'AppearanceCancelStyleEditorButton', 'AppearanceLibraryExpander', 'AppearanceFeedback')) {
    if ($null -eq $appearanceSettingsView.SelectSingleNode("//*[@AutomationProperties.AutomationId='$automationId']", $appearanceSettingsNs)) {
        throw "Appearance control is missing: $automationId"
    }
}
foreach ($pickerName in @('RailColorPicker', 'CanvasColorPicker', 'AccentColorPicker')) {
    $picker = $appearanceSettingsView.SelectSingleNode("//xaml:ColorPicker[@x:Name='$pickerName']", $appearanceSettingsNs)
    if ($null -eq $picker) { throw "Native appearance color picker is missing: $pickerName" }
    Require-Equal 'True' $picker.IsHexInputVisible "Appearance color picker '$pickerName' must support direct hexadecimal input."
    Require-Equal 'False' $picker.IsAlphaEnabled "Appearance color picker '$pickerName' must keep opaque theme colors."
}
foreach ($fragment in @('AppearanceController.SelectPreset', 'AppearanceController.SelectArtwork', 'AppearanceController.SetPlacement', 'AppearanceController.SetCustomColors', 'AppearanceController.PickLocalArtworkAsync', 'AppearanceController.UpsertCombination', 'AppearanceController.RemoveCombination', 'AppearanceController.RestoreBuiltIn', 'AppearanceController.RemoveArtwork')) {
    if ($appearanceSettingsViewSource -notmatch [regex]::Escape($fragment)) { throw "Appearance settings API route is missing: $fragment" }
}
if ($null -eq $settingsPanel.SelectSingleNode("//xaml:StackPanel[@x:Name='TextSettingsSection']", $settingsNs)) {
    throw 'Settings drawer must isolate text settings in a selectable section.'
}
if ($null -eq $settingsPanel.SelectSingleNode("//xaml:StackPanel[@x:Name='HanhuaSettingsSection']", $settingsNs)) {
    throw 'Settings drawer must isolate hanhua settings in a selectable section.'
}
if ($null -eq $settingsPanel.SelectSingleNode("//xaml:SelectorBarItem[@x:Name='HanhuaSettingsSectionItem']", $settingsNs)) {
    throw 'Settings selector must include a hanhua item.'
}
if ($settingsPanelSource -notmatch 'SettingsSectionSelector_SelectionChanged' -or $settingsPanelSource -notmatch 'VideoSettingsSection\.Visibility' -or $settingsPanelSource -notmatch 'HanhuaSettingsSection\.Visibility') {
    throw 'Settings selector must actually toggle text, video, and hanhua section visibility.'
}
$generalSelector = $settingsPanel.SelectSingleNode("//xaml:SelectorBarItem[@x:Name='GeneralSettingsSectionItem']", $settingsNs)
if ($null -eq $generalSelector) { throw 'Settings selector must include the General item.' }
Require-Equal '通用' $generalSelector.Text 'General settings selector label drifted.'
$generalSection = $settingsPanel.SelectSingleNode("//xaml:StackPanel[@x:Name='GeneralSettingsSection']", $settingsNs)
if ($null -eq $generalSection) { throw 'Settings drawer must isolate General settings.' }
Require-Equal 'Collapsed' $generalSection.Visibility 'General settings must not render under another section.'
if ($settingsStoreSource -notmatch 'public const string General = "general"' -or
    $settingsPanelSource -notmatch 'SettingsSectionKind\.General' -or
    $settingsPanelSource -notmatch 'GeneralSettingsSection\.Visibility') {
    throw 'General settings must have a persisted selector kind and its own visibility route.'
}
foreach ($automationId in @('StartupSettingsExpander', 'StartupPageSetting', 'StartupModelSetting', 'ModelExclusivitySetting',
                             'ShowChatWorkspace', 'ShowVideoWorkspace', 'ShowHanhuaWorkspace', 'WorkspaceRecentCount',
                             'ChatCtrlEnterSetting', 'VideoCtrlEnterSetting')) {
    $matches = @($settingsPanel.SelectNodes("//*[@AutomationProperties.AutomationId='$automationId']", $settingsNs))
    if ($matches.Count -ne 1) { throw "General setting '$automationId' must have exactly one automation control." }
    $owned = @($generalSection.SelectNodes(".//*[@AutomationProperties.AutomationId='$automationId']", $settingsNs))
    if ($owned.Count -ne 1) { throw "General setting '$automationId' must be owned only by GeneralSettingsSection." }
}
if ($settingsPanelSource -notmatch 'CurrentSection == SettingsSectionKind\.General') {
    throw 'General settings must have a distinct reset/save ownership path.'
}
if ($mainPageSource -notmatch 'OpenSettings\(ShowingImages \? SettingsSectionKind\.Image : SettingsSectionKind\.ForWorkspace\(' -or
    $mainPageSource -notmatch 'SelectedWorkspace == HanhuaModeItem') {
    throw 'The shared rail settings button must open the current workspace settings section.'
}
if ($mainPageSource -notmatch 'SelectedWorkspace is null\) OpenSettings\(SettingsSectionKind\.General\)') {
    throw 'When every workspace is hidden, settings must reopen on General rather than a module page.'
}
foreach ($automationId in @('HanhuaPackRootPickButton', 'HanhuaPythonExePickButton', 'HanhuaMitRootPickButton', 'HanhuaFillModelPickButton', 'HanhuaFillModelPathSetting', 'HanhuaCloudConfigPickButton', 'HanhuaCloudConfigSetting')) {
    if ($null -eq $settingsPanel.SelectSingleNode("//*[@AutomationProperties.AutomationId='$automationId']", $settingsNs)) {
        throw "Hanhua settings path picker is missing: $automationId"
    }
}
$engineItems = $hanhuaPanel.SelectNodes("//xaml:ComboBox[@x:Name='EngineBox']/xaml:ComboBoxItem", $hanhuaNs)
$engineTags = @($engineItems | ForEach-Object { $_.GetAttribute('Tag') })
$engineLabels = @($engineItems | ForEach-Object { $_.GetAttribute('Content') })
if ($engineTags -notcontains 'local' -or $engineTags -notcontains 'aliyun') {
    throw 'Hanhua engine selector must keep local and cloud tags.'
}
if ($engineLabels.Count -ne 2) {
    throw 'Hanhua engine selector must expose exactly two generic choices.'
}
foreach ($label in $engineLabels) {
    if ($label -match 'Qwen|Aliyun|aliyun' -or $label.Length -ne 2) {
        throw "Hanhua engine label must stay a short generic name, got: $label"
    }
}
if ($settingsPanelSource -notmatch 'VideoGeneration\s*=\s*\(_original\.VideoGeneration\s*\?\?\s*VideoGenerationSettings\.SafeDefaults\)\s*with' -or
    $settingsPanelSource -notmatch 'Width\s*=\s*Whole\(VideoWidthBox\)') {
    throw 'Saving the video settings draft must apply the editable fields and retain settings outside the drawer.'
}
if ($settingsPanelSource -notmatch 'VideoGeneration\s*=\s*BuildDraft\(\)\.VideoGeneration') {
    throw 'Resetting text settings must preserve the current video draft.'
}
if ($settingsPanelSource -notmatch 'SelectedTextProfileId' -or $settingsPanelSource -notmatch 'SelectedVideoProfileId') {
    throw 'Both profile selections must participate in settings save and dirty checks.'
}
if ($videoPanelSource -notmatch 'ComfyUiWorkflowVideoClient' -or $videoPanelSource -match 'MiniMax H3') {
    throw 'Video UI must use the selected workflow profile and must not hard-code the currently deployed video model name.'
}
if ($videoPanelSource -notmatch 'RestoreActiveSessionPreviewAsync' -or $videoPanelSource -notmatch 'VideoPreviewHistory\.ResolveSessionPreview') {
    throw 'Video UI must restore the bound clip of the active video window, not the newest file in the output folder.'
}
if ($mainPageSource -notmatch 'VideoSessionPicker' -or $navigationSource -notmatch 'NewWorkspaceSession' -or $videoPanelSource -notmatch 'ClearActiveSessionAsync') {
    throw 'Video mode must reuse the shared session chrome: picker, New route, and clear current window.'
}
if ($mainPage.OuterXml -match 'MINIMAX H3') {
    throw 'The mode toolbar must render its video model name from the selected profile.'
}
if ($mainPageSource -notmatch 'TranscriptPresentationPolicy\.AssistantLabel' -or $mainPageSource -match 'AppendTurn\("Qwen"') {
    throw 'New assistant turns must use a generic role label instead of a hard-coded text model name.'
}

# Reading preferences are an independent settings contract, not a fourth model configuration.
# A NumberBox spinner publishes ValueChanged before its old edit text has been replaced.
$readingFontHandler = [regex]::Match($settingsPanelSource, '(?s)private void ReadingFontSize_ValueChanged\(.*?(?=\s+private void )').Value
if ($readingFontHandler -notmatch 'args\.NewValue' -or $readingFontHandler -match 'Whole\(Reading|sender\.Text') {
    throw 'Font changes must use the committed NumberBox event value, including spin-button and accessibility input.'
}
$readingSelector = $settingsPanel.SelectSingleNode("//xaml:SelectorBarItem[@x:Name='ReadingSettingsSectionItem']", $settingsNs)
if ($null -eq $readingSelector) { throw 'Settings selector must include the reading and layout item.' }
Require-Equal '阅读与布局' $readingSelector.Text 'Reading settings selector label drifted.'
$readingSection = $settingsPanel.SelectSingleNode("//xaml:StackPanel[@x:Name='ReadingSettingsSection']", $settingsNs)
if ($null -eq $readingSection) { throw 'Settings drawer must isolate reading and layout settings.' }
Require-Equal 'Collapsed' $readingSection.Visibility 'Reading settings must not render under another section.'
foreach ($setting in @(
    @{ Name = 'ReadingBodyFontSizeBox'; AutomationId = 'ReadingBodyFontSizeSetting'; Minimum = '12'; Maximum = '24' },
    @{ Name = 'ReadingInputFontSizeBox'; AutomationId = 'ReadingInputFontSizeSetting'; Minimum = '12'; Maximum = '24' },
    @{ Name = 'ReadingUiFontSizeBox'; AutomationId = 'ReadingUiFontSizeSetting'; Minimum = '12'; Maximum = '22' }
)) {
    $control = $settingsPanel.SelectSingleNode("//xaml:NumberBox[@x:Name='$($setting.Name)']", $settingsNs)
    if ($null -eq $control) { throw "Reading font setting is missing: $($setting.Name)" }
    Require-Equal $setting.AutomationId $control.GetAttribute('AutomationProperties.AutomationId') "Reading font automation id drifted: $($setting.Name)."
    Require-Equal $setting.Minimum $control.Minimum "Reading font minimum drifted: $($setting.Name)."
    Require-Equal $setting.Maximum $control.Maximum "Reading font maximum drifted: $($setting.Name)."
    Require-Equal 'ReadingFontSize_ValueChanged' $control.ValueChanged "Reading font immediate-change handler drifted: $($setting.Name)."
}
foreach ($numberBox in @($settingsNumbers)) {
    if ([string]::IsNullOrWhiteSpace($numberBox.GetAttribute('AutomationProperties.Name'))) {
        throw "Settings NumberBox needs a field label for spinner hover text: $($numberBox.Name)"
    }
}
foreach ($fragment in @(
    'ConfigureSpinButtonToolTips',
    '"UpSpinButton" or "PopupUpSpinButton" => UiLanguage\.Pick\("增大", "Increase "\)',
    '"DownSpinButton" or "PopupDownSpinButton" => UiLanguage\.Pick\("减小", "Decrease "\)',
    'ToolTipService\.SetToolTip\(button, \$"\{direction\}\{GetFieldLabel\(box\)\}"\)',
    'AutomationProperties\.GetName\(box\)',
    'root is Popup popup && popup\.Child is DependencyObject popupChild'
)) {
    if ((Get-Content -Raw -Encoding UTF8 (Join-Path $root 'src\QwenLocalChat.WinUI\NumberBoxEditDisplay.cs')) -notmatch $fragment) {
        throw "NumberBox spinner hover contract drifted: $fragment"
    }
}
foreach ($button in @(
    @{ Name = 'RestoreAutomaticInputHeightButton'; Click = 'RestoreAutomaticInputHeightButton_Click' },
    @{ Name = 'ResetReadingLayoutButton'; Click = 'ResetReadingLayoutButton_Click' }
)) {
    $control = $settingsPanel.SelectSingleNode("//xaml:Button[@x:Name='$($button.Name)']", $settingsNs)
    if ($null -eq $control) { throw "Reading layout action is missing: $($button.Name)" }
    Require-Equal $button.Click $control.Click "Reading layout action handler drifted: $($button.Name)."
}
if ($settingsPanelSource -notmatch 'public\s+void\s+SetReadingLayout\(ReadingLayoutPreferences\s+preferences\)' -or
    $settingsPanelSource -notmatch 'event\s+Action<ReadingLayoutPreferences>\?\s+ReadingLayoutChanged' -or
    $settingsPanelSource -notmatch 'ReadingSettingsSection\.Visibility' -or
    $settingsPanelSource -notmatch 'ManualInputRatio\s*=\s*null') {
    throw 'Reading settings must expose the independent API, visibility route, and automatic-height restoration.'
}
foreach ($fragment in @(
    'record ReadingLayoutPreferences',
    'class ReadingLayoutStore',
    ('BodyFontSize \{ get; init; \} = ' + $baseline.typography.readingLayout.bodyFontSize.default + ';'),
    ('LineSpacingPercent \{ get; init; \} = ' + $baseline.typography.readingLayout.lineSpacingPercent.default + ';'),
    'InputFontSize \{ get; init; \} = 15',
    'UiFontSize \{ get; init; \} = 14',
    'double\.IsFinite\(ratio\)',
    'NormalizeRatio\(VideoInputRatio\)',
    'NormalizeRatio\(HanhuaInputRatio\)',
    'VideoInputRatio = null',
    'HanhuaInputRatio = null',
    'MinimumManualInputRatio = 0\.15',
    'MaximumManualInputRatio = 0\.75'
)) {
    if ($readingLayoutSource -notmatch $fragment) { throw "Reading layout persistence contract drifted: $fragment" }
}

# Older release snapshots saved inline. Check the writer selected by the layout store.
$layoutWriter = $readingLayoutSource
if ($readingLayoutSource -match 'AtomicTextFile\.Write\(Path,') {
    $layoutWriter = Get-Content -Raw -Encoding UTF8 -LiteralPath (Join-Path $root 'src\QwenLocalChat.Core\AtomicTextFile.cs')
}
if ($layoutWriter -notmatch 'File\.Move\(temporary, Path, overwrite: true\)') {
    throw 'Reading layout must replace the file atomically.'
}

# Keep direct manipulation and keyboard adjustment; expose a single, named one-click reset action.
$dividerPath = Join-Path $root 'src\QwenLocalChat.WinUI\WorkspaceResizeBar.xaml'
[xml]$divider = Get-Content -Raw -Encoding UTF8 -LiteralPath $dividerPath
foreach ($eventName in @('DragDelta', 'KeyDown')) {
    if ($null -eq $divider.SelectSingleNode("//*[local-name()='Thumb'][@$eventName]")) { throw "Missing divider interaction $eventName" }
}
$reset = $divider.SelectSingleNode("//*[local-name()='Button'][@Click='Restore_Click']")
if ($null -eq $reset -or $divider.SelectNodes("//*[local-name()='Button']").Count -ne 1 -or
    $reset.GetAttribute('HorizontalAlignment') -ne 'Right' -or
    $reset.GetAttribute('ToolTipService.ToolTip') -notmatch '恢复自动布局' -or
    $reset.GetAttribute('AutomationProperties.Name') -ne '各页恢复自动布局' -or
    $null -eq $reset.SelectSingleNode("./*[local-name()='FontIcon'][@Glyph]") -or
    $null -ne $divider.SelectSingleNode("//*[local-name()='MenuFlyout']")) {
    throw 'The divider must offer a single right-aligned accessible reset icon with hover help and no menu.'
}
foreach ($setting in @('ReadingLineSpacingSetting','CompactDensitySetting','ChatReadingWidthSetting','WrapCodeSetting','WideSettingsSetting','ResetWorkspaceLayoutButton')) {
    if ($null -eq $readingSection.SelectSingleNode(".//*[@AutomationProperties.AutomationId='$setting']")) { throw "Missing workspace preference $setting" }
}

$toggleHover = $baseline.interaction.toggleHover
Require-Equal 'platform-default' $toggleHover.mode 'ToggleSwitch hover contract must stay on platform defaults while the native crash A/B is open.'
foreach ($forbiddenKey in @($toggleHover.forbiddenResourceKeys)) {
    Forbid-ResourceKey $appXaml $appNs ([string]$forbiddenKey)
}

$layoutSelfTest = Join-Path $root 'tests\verify-settings-layout.ps1'
$layoutOutput = & powershell -NoProfile -ExecutionPolicy Bypass -File $layoutSelfTest -SelfTest 2>&1
if ($LASTEXITCODE -ne 0) { $layoutOutput | Write-Error; throw 'Settings layout self-test failed. The window checks no longer reject the recorded bad page.' }

$workspaceLayoutTest = Join-Path $root 'tests\verify-workspace-layout.ps1'
$workspaceLayoutOutput = & powershell -NoProfile -ExecutionPolicy Bypass -File $workspaceLayoutTest -SelfTest 2>&1
if ($LASTEXITCODE -ne 0) { $workspaceLayoutOutput | Write-Error; throw 'Workspace layout self-test failed.' }

# Every dialog, popup, navigable settings section and named overlay must be in the
# reviewed allow-list.  The inventory is intentionally separate from the layout
# checks because a working three-workspace frame cannot discover a newly added
# dialog that nobody opens during that pass.
$surfaceInventory = Join-Path $root 'tests\verify_ui_surface_inventory.py'
$surfaceManifest = Join-Path $root 'tests\ui-surface-inventory.json'
$surfacePython = $Python
if ([string]::IsNullOrWhiteSpace($surfacePython)) {
    $surfacePython = Join-Path $env:LOCALAPPDATA 'Programs\Python\Python312\python.exe'
    if (-not (Test-Path -LiteralPath $surfacePython)) {
        $fallbackPython = Get-Command python -ErrorAction SilentlyContinue
        if ($null -ne $fallbackPython) { $surfacePython = $fallbackPython.Source }
    }
}
if (-not (Test-Path -LiteralPath $surfacePython)) {
    throw 'No usable Python entry exists for the UI surface inventory.'
}
if (-not (Test-Path -LiteralPath $surfaceInventory) -or -not (Test-Path -LiteralPath $surfaceManifest)) {
    throw 'The UI surface inventory script or manifest is missing.'
}
$maintenance = Join-Path $root 'tools\maintenance_snapshot.py'
$maintenanceResult = & $surfacePython -B $maintenance --tree $root 2>&1
if ($LASTEXITCODE -ne 0) {
    throw "The active maintenance instructions or checks are incomplete or stale. $maintenanceResult"
}
$surfaceOutput = & $surfacePython -B $surfaceInventory --source-root (Join-Path $root 'src\QwenLocalChat.WinUI') --manifest $surfaceManifest --change-ledger $changeLedgerPath 2>&1
if ($LASTEXITCODE -ne 0) {
    $why = ($surfaceOutput -join [Environment]::NewLine | ConvertFrom-Json).errors -join [Environment]::NewLine
    throw "UI surface inventory rejected the change. See docs/workspace-ui-sop.md.$([Environment]::NewLine)$why"
}

[pscustomobject]@{
    Result = 'PASS'
    Baseline = $baselinePath
    ChangeLedger = $changeLedgerPath
    TranscriptBodyStyle = $baseline.typography.transcriptBodyStyle
    TranscriptBodyFontSize = [double]$fontSize
    TranscriptBodyLineHeight = [double]$lineHeight
    InputFontSize = [double]$composerInputStyle.SelectSingleNode("xaml:Setter[@Property='FontSize']", $appNs).Value
    ToggleHoverContract = 'platform-default-no-pointerover-overrides'
    SurfaceInventory = $surfaceManifest
} | ConvertTo-Json
