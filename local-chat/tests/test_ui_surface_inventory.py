"""Focused RED/GREEN cases for the source-inventory gate."""
from __future__ import annotations

import json
import base64
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


SCRIPT = Path(__file__).with_name("verify_ui_surface_inventory.py")
sys.path.insert(0, str(SCRIPT.parent))
import verify_ui_surface_inventory as inventory


class SurfaceInventoryTests(unittest.TestCase):
    def test_declared_reply_sources_need_an_entry_a_dialog_and_stored_receipts(self) -> None:
        # A change ledger can be newer than the product in a historical snapshot.
        with tempfile.TemporaryDirectory() as temp:
            base = Path(temp)
            root = base / "local-chat/src/QwenLocalChat.WinUI"
            root.mkdir(parents=True)
            ledger = base / "ledger.json"
            ledger.write_text('{"runtime_contracts":[]}', encoding="utf-8")
            self.assertEqual([], inventory.reply_source_errors(root, ledger))
            ledger.write_text(json.dumps({"runtime_contracts": [
                {"integration": "本地聊天记忆与回答依据"}]}), encoding="utf-8")
            self.assertTrue(inventory.reply_source_errors(root, ledger))
            files = {
                "local-chat/src/QwenLocalChat.WinUI/MainPage.xaml": '<Button AutomationProperties.AutomationId = "{x:Bind EvidenceAutomationId}" Click="OpenBasis"/>',
                "local-chat/src/QwenLocalChat.WinUI/Replies.cs": 'void OpenBasis() { Show("AnswerEvidenceBody"); } string EvidenceAutomationId => "AnswerEvidenceButton_" + Id;',
                "local-chat/src/QwenLocalChat.Core/ConversationSessionStore.cs": '[JsonPropertyName("answerEvidence")]',
                "local-chat/src/QwenLocalChat.Core/MemosStdioClient.cs": 'GetProperty("evidence")',
                "scripts/mcp-server.mjs": 'return { evidence: rows };',
            }
            for name, text in files.items():
                (base / name).parent.mkdir(parents=True, exist_ok=True)
                (base / name).write_text(text, encoding="utf-8")
            self.assertEqual([], inventory.reply_source_errors(root, ledger))
            (base / "scripts/mcp-server.mjs").write_text("quotedValue(query, selected.evidence, traces)")
            self.assertTrue(inventory.reply_source_errors(root, ledger))
            (base / "scripts/mcp-server.mjs").write_text(files["scripts/mcp-server.mjs"])
            for name, text in files.items():
                with self.subTest(name=name):
                    (base / name).write_text("", encoding="utf-8")
                    self.assertTrue(inventory.reply_source_errors(root, ledger))
                    (base / name).write_text(text, encoding="utf-8")

    def test_workspace_menu_uses_the_opening_queue(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            src = root / "MainPage.Commands.cs"
            src.write_text('''
                void More_Click(object sender, RoutedEventArgs e) {
                    var menu = new MenuFlyout();
                    menu.Items.Add(new MenuFlyoutItem());
                    menu.ShowAt(anchor);
                }
                void Open() {
                    MenuFlyout options = new();
                    options . ShowAt (button);
                }
                void Other() {
                    owner.ContextFlyout?.ShowAt(owner);
                    var hint = new Flyout();
                    hint.ShowAt(button);
                    // var menu = new MenuFlyout(); menu.ShowAt(button);
                }
            ''', encoding="utf-8")
            problems = inventory.workspace_menu_errors(root)
            self.assertEqual(2, len(problems), problems)
            src.write_text('''
                void More_Click(object sender, RoutedEventArgs e) {
                    QueueWorkspaceMenu(anchor, FillCommands);
                    QueueWorkspaceMenu(anchor, FillCommands);
                }
                void OpenDetails() {
                    var hint = new Flyout();
                    hint.ShowAt(button);
                }
            ''', encoding="utf-8")
            self.assertFalse(inventory.workspace_menu_errors(root))
            entries = [item for item in inventory.discover(root) if item["kind"] == "workspace-menu-call"]
            self.assertEqual(2, len(entries))
            self.assertNotEqual(entries[0]["id"], entries[1]["id"])
            self.assertTrue(all(inventory.group_for(entry) == "popups" for entry in entries))

    def test_inner_button_theme_contract(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            base = Path(folder)
            (base / "App.xaml").write_text("<Application/>", encoding="utf-8")
            (base / "Profile.cs").write_text('''
                var cancel = new Button { Content = Pick("取消", "Cancel") };
                Button remove = new() { Content = new TextBlock { Style = body } };
                var next = new Microsoft.UI.Xaml.Controls.Button() { Content = "Next" };
                // new Button { Content = "ignored" };
                var hot = new Button { Content = "", Background = new SolidColorBrush(Colors.Transparent), Opacity = 0.01 };
                var keep = new Button { Content = title, Style = shared };
                var two = new Button(); two.Style = shared; two.Content = name;
                var wrong = new Button(); wrong.Content = name;
            ''', encoding="utf-8")
            (base / "Tools.xaml").write_text('''<Grid>
                <!-- <Button Content="comment" /> -->
                <Button Content="Missing" />
                <Button Content="Also missing" Background="Transparent" />
                <Button Content="Safe" Style="{StaticResource ToolbarButtonStyle}"/>
                <Button Content="Safe too"><Button.Style><Style BasedOn="{StaticResource ToolbarButtonStyle}"/></Button.Style></Button>
                <Button Background="Transparent"><Grid/></Button>
            </Grid>''', encoding="utf-8")
            issues = inventory.style_errors(base, [])
            self.assertEqual([issue.split(" ", 1)[0] for issue in issues],
                             ["Profile.cs:2", "Profile.cs:3", "Profile.cs:4", "Profile.cs:9", "Tools.xaml:3", "Tools.xaml:4"])

    def test_preview_dismiss_is_an_independently_reviewed_call(self):
        with tempfile.TemporaryDirectory() as folder:
            page = Path(folder) / "Work.cs"
            page.write_text('''
                ContentDialog Preview(ContentDialog preview)
                    => DialogAppearance.AllowPreviewDismiss(preview);
                // DialogAppearance.AllowPreviewDismiss(ignored);
                var example = "DialogAppearance.AllowPreviewDismiss(ignored)";
                await DialogAppearance.AllowPreviewDismiss(second).ShowAsync();
                await DialogAppearance.AllowPreviewDismiss(second).ShowAsync();
                await confirm.ShowAsync();
            ''', encoding="utf-8")
            rows = [f for f in inventory.discover(page.parent) if f["kind"] == "preview-dismiss"]
            self.assertEqual([r["line"] for r in rows], [3, 6, 7])
            self.assertEqual(len({r["id"] for r in rows}), 3)
            self.assertTrue(all(inventory.group_for(r) == "dialogs" for r in rows))

    def test_video_seek_guard_accepts_both_clocks_and_requires_a_position_write(self):
        script = Path(__file__).with_name("verify-winui-ui-baseline.ps1").read_text(encoding="utf-8-sig")
        start = script.index("$play = $videoPanel.SelectNodes(")
        end = script.index("$videoComposer = ", start)
        # The full gate checks the real bindings. Mutate one control at a time here.
        command = r"""
[xml]$videoPanel = '<Grid xmlns="urn:ui" xmlns:x="urn:name">
  <Button x:Name="VideoPlayPauseButton" Click="VideoPlayPauseButton_Click"/>
  <Slider x:Name="VideoPreviewTimeline" ValueChanged="VideoPreviewTimeline_ValueChanged"/>
</Grid>'
$videoNs = [System.Xml.XmlNamespaceManager]::new($videoPanel.NameTable)
$videoNs.AddNamespace("xaml", "urn:ui")
$videoNs.AddNamespace("x", "urn:name")
function Check-Strip($seekAction) {
    $videoPanelSource = "player.Play(); player.Pause(); " + $seekAction
    try {
""" + script[start:end] + r"""
        return "bound"
    } catch { return "missing" }
}
Check-Strip 'session.Position = TimeSpan.FromSeconds(seconds);'
$rounded = 'var position = session.Position = VideoClipProcessor.FrameTime(Math.Max(0, seconds));'
Check-Strip $rounded
Check-Strip 'var position = VideoClipProcessor.FrameTime(seconds);'
Check-Strip 'session.Position = TimeSpan.Zero;'
$videoPanel.DocumentElement.LastChild.RemoveAttribute("ValueChanged")
Check-Strip $rounded
"""
        encoded = base64.b64encode(command.encode("utf-16-le")).decode("ascii")
        result = subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-EncodedCommand", encoded],
                                capture_output=True, check=True, timeout=15)
        self.assertEqual(result.stdout.decode("ascii").splitlines(), ["bound", "bound", "missing", "missing", "missing"])

    def test_markdown_selection_guard_allows_renamed_owners_but_rejects_missing_body_or_cells(self):
        script = Path(__file__).with_name("verify-winui-ui-baseline.ps1").read_text(encoding="utf-8-sig")
        start = script.find("function Test-SelectableMarkdownOwners")
        end = script.find("# end Test-SelectableMarkdownOwners", start)
        self.assertGreaterEqual(start, 0, "baseline must expose the structural Markdown selection guard")
        self.assertGreater(end, start)
        helper = script[start:end]

        selectable = '''
var transcript = new RichTextBlock { IsTextSelectionEnabled = true };
Children.Add(transcript);
var cell = new Border { Child = BuildTableText(value) };
private RichTextBlock BuildTableText(string value) {
    return new RichTextBlock { IsTextSelectionEnabled = true };
}
'''
        body_not_selectable = selectable.replace("var transcript = new RichTextBlock { IsTextSelectionEnabled = true };", "var transcript = new RichTextBlock { TextWrapping = TextWrapping.Wrap };")
        cell_not_selectable = selectable.replace("return new RichTextBlock { IsTextSelectionEnabled = true };", "return new RichTextBlock { TextWrapping = TextWrapping.Wrap };")
        disconnected_factory = selectable.replace("Child = BuildTableText(value)", "Child = OtherTableText(value)")
        for source, expected in ((selectable, "True"), (body_not_selectable, "False"),
                                 (cell_not_selectable, "False"), (disconnected_factory, "False"),
                                 (cell_not_selectable + "private void Code() { var code = new RichTextBlock { IsTextSelectionEnabled = true }; }\n", "False"),
                                 ("var icon = new Border { Child = Icon() };\n" + selectable, "True")):
            command = helper + "\n$source = @'\n" + source + "'@\nTest-SelectableMarkdownOwners $source\n"
            encoded = base64.b64encode(command.encode("utf-16-le")).decode("ascii")
            result = subprocess.run(["powershell.exe", "-NoProfile", "-EncodedCommand", encoded], text=True, capture_output=True, check=False)
            self.assertEqual(0, result.returncode, result.stderr)
            self.assertEqual(expected, result.stdout.strip())

    def add_workspace_navigation(self, root: Path, entries: list[str] | None = None,
                                 probe_entries: list[str] | None = None,
                                 truncate_probe: bool = False) -> None:
        entries = entries or ["ChatModeItem", "VideoModeItem", "HanhuaModeItem", "ImageDockButton"]
        probe_entries = probe_entries or entries
        rows = "".join(f'<ListViewItem x:Name="{item}" />' for item in entries)
        (root / "MainPage.xaml").write_text(
            f'<Page><StackPanel x:Name="RailModes"><Grid x:Name="ModePill">'
            f'<ListView x:Name="ModeSelector">{rows}</ListView></Grid></StackPanel></Page>', encoding="utf-8")
        probe = root.parent.parent / "tests" / "WorkspaceWindowProbe"
        probe.mkdir(parents=True, exist_ok=True)
        tail = "\nWORKSPACE_ITEMS = ITEMS[:3]\n" if truncate_probe else "\n"
        (probe / "workspace_modules.py").write_text(f"ITEMS = {probe_entries!r}{tail}", encoding="utf-8")

    def test_workspace_navigation_requires_manifest_and_matching_probe_entries(self):
        temp, root, manifest = self.fixture()
        self.addCleanup(temp.cleanup)
        project_root = Path(temp.name) / "local-chat" / "src" / "QwenLocalChat.WinUI"
        project_root.mkdir(parents=True)
        (project_root / "App.xaml").write_bytes((root / "App.xaml").read_bytes())
        self.add_workspace_navigation(project_root)
        missing = self.run_gate(project_root, manifest)
        self.assertNotEqual(0, missing.returncode)
        self.assertIn("workspace-navigation", missing.stdout)
        self.accept_after_review(project_root, manifest)
        green = self.run_gate(project_root, manifest)
        self.assertEqual(0, green.returncode, green.stdout)
        self.add_workspace_navigation(project_root,
                                      ["ChatModeItem", "VideoModeItem", "HanhuaModeItem", "ImageDockButton", "FutureModeItem"],
                                      ["ChatModeItem", "VideoModeItem", "HanhuaModeItem", "ImageDockButton"])
        stale = self.run_gate(project_root, manifest)
        self.assertNotEqual(0, stale.returncode)
        self.assertIn("FutureModeItem", stale.stdout)
        self.assertIn("must exactly list", stale.stdout)

    def test_workspace_navigation_rejects_old_external_launcher_and_probe_subset(self):
        temp, root, manifest = self.fixture()
        self.addCleanup(temp.cleanup)
        project_root = Path(temp.name) / "local-chat" / "src" / "QwenLocalChat.WinUI"
        project_root.mkdir(parents=True)
        (project_root / "App.xaml").write_bytes((root / "App.xaml").read_bytes())
        entries = ["ChatModeItem", "VideoModeItem", "HanhuaModeItem", "ImageDockButton"]
        self.add_workspace_navigation(project_root, entries, entries, truncate_probe=True)
        self.accept_after_review(project_root, manifest)
        subset = self.run_gate(project_root, manifest)
        self.assertNotEqual(0, subset.returncode)
        self.assertIn("shorter subset from ITEMS", subset.stdout)
        (project_root / "MainPage.xaml").write_text(
            '<Page><StackPanel x:Name="RailModes"><Grid x:Name="ModePill">'
            '<ListView x:Name="ModeSelector"><ListViewItem x:Name="ChatModeItem" />'
            '<ListViewItem x:Name="VideoModeItem" /><ListViewItem x:Name="HanhuaModeItem" />'
            '</ListView><StackPanel><Button x:Name="ImageDockButton" '
            'AutomationProperties.AcceleratorKey="Ctrl+4" /></StackPanel></Grid></StackPanel></Page>', encoding="utf-8")
        probe = project_root.parent.parent / "tests" / "WorkspaceWindowProbe" / "workspace_modules.py"
        probe.write_text("ITEMS = ['ChatModeItem', 'VideoModeItem', 'HanhuaModeItem']\n", encoding="utf-8")
        external = self.run_gate(project_root, manifest)
        self.assertNotEqual(0, external.returncode)
        self.assertIn("must exactly list", external.stdout)
        self.assertIn("must be a ModeSelector item", external.stdout)

    def test_workspace_navigation_ignores_ordinary_rail_actions_but_requires_mode_selector(self):
        temp, root, manifest = self.fixture()
        self.addCleanup(temp.cleanup)
        project_root = Path(temp.name) / "local-chat" / "src" / "QwenLocalChat.WinUI"
        project_root.mkdir(parents=True)
        (project_root / "App.xaml").write_bytes((root / "App.xaml").read_bytes())
        self.add_workspace_navigation(project_root)
        self.accept_after_review(project_root, manifest)
        (project_root / "MainPage.xaml").write_text(
            '<Page><Button x:Name="SearchDockButton" /><StackPanel x:Name="RailModes">'
            '<Grid x:Name="ModePill"><Button x:Name="ImageDockButton" '
            'AutomationProperties.AcceleratorKey="Ctrl+4" /></Grid></StackPanel>'
            '<Button x:Name="SettingsButton" /></Page>', encoding="utf-8")
        result = self.run_gate(project_root, manifest)
        self.assertNotEqual(0, result.returncode)
        self.assertIn("ModePill must contain ModeSelector", result.stdout)
        self.assertIn("ImageDockButton", result.stdout)
        self.assertNotIn("SearchDockButton", result.stdout)
        self.assertNotIn("SettingsButton", result.stdout)

    def test_native_review_boundaries(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / 'App.xaml').write_text('<Application/>')
            route = root / 'HanhuaPanel.Vision.cs'
            route.write_text('using var process = Process.Start(start);')
            (root / 'Tool.cs').write_text('class Editor : Window { }')
            self.assertTrue(any('ReviewSession' in msg for msg in inventory.style_errors(root, [])))
            route.write_text('using var ui = new ReviewSession(reviewStart); using var process = Process . Start ( reviewStart );')
            self.assertFalse(inventory.style_errors(root, []))
            route.write_text('using var process = Process.Start(reviewStart); using var ui = new ReviewSession(reviewStart);')
            self.assertTrue(any('ReviewSession' in msg for msg in inventory.style_errors(root, [])))
            route.write_text('using var ui = new ReviewSession(reviewStart); using var process = Process.Start(otherStart);')
            self.assertTrue(any('ReviewSession' in msg for msg in inventory.style_errors(root, [])))
            self.assertIn('native-window', [x['kind'] for x in inventory.discover(root)])

    def test_review_receipt_covers_every_discovered_route_even_when_ledger_omits_one(self):
        temp, root, manifest = self.fixture()
        self.addCleanup(temp.cleanup)
        route = root / "HanhuaPanel.Vision.cs"
        route.write_text("using var ui = new ReviewSession(start); using var process = Process.Start(start);")
        (root / "HanhuaPanel.Game.cs").write_text(
            "HanhuaCommand.ReviewGame(settings); HanhuaCommand.ReviewImage(settings);")
        self.accept_after_review(root, manifest)
        findings = inventory.discover(root)
        routes = [item["id"] for item in findings if item["kind"] == "review-entry"]
        self.assertEqual(2, len(routes))
        ledger = manifest.with_name("ledger.json")
        receipt = manifest.with_name("receipt.json")
        ledger.write_text(json.dumps({
            "affected_surfaces": [{"id": "game"}, {"id": "image"}],
            "paired_surfaces": [{"left": "game", "right": "image", "shared_relations": ["theme"], "state_owners": ["copy"]}],
            "review_scope": {"entrypoints": [
                {"entry_id": routes[0], "acceptance_check": "game", "surface_ids": ["game"]},
                {"entry_id": routes[1], "acceptance_check": "image", "surface_ids": ["image"]},
            ]},
        }), encoding="utf-8")
        receipt.write_text(json.dumps({"status": "PASS", "checks": {"game": {"rows": 2}, "image": {"capture": "page.png"}}}), encoding="utf-8")
        self.assertEqual([], inventory.verify(root, manifest, ledger)[1])
        self.assertEqual([], inventory.verify(root, manifest, ledger, receipt)[1])
        broken = json.loads(ledger.read_text(encoding="utf-8"))
        entry = broken["review_scope"]["entrypoints"][1]
        entry["acceptance_check"] = "appearance"
        ledger.write_text(json.dumps(broken), encoding="utf-8")
        self.assertTrue(any("expected image" in e for e in inventory.verify(root, manifest, ledger)[1]))
        broken["affected_surfaces"] = [broken["affected_surfaces"][0]]
        broken["paired_surfaces"] = [{
            "left": "game", "right": "shell",
            "shared_relations": ["theme"], "state_owners": ["selection"],
        }]
        broken["review_scope"]["entrypoints"] = [broken["review_scope"]["entrypoints"][0]]
        ledger.write_text(json.dumps(broken), encoding="utf-8")
        errors = inventory.verify(root, manifest, ledger, receipt)[1]
        self.assertTrue(any("unmapped routes" in error for error in errors), errors)

    def test_new_tool_window_or_review_route_requires_review_but_cli_does_not(self):
        temp, fixture, manifest = self.fixture()
        self.addCleanup(temp.cleanup)
        root = fixture.parent / "local-chat" / "src" / "QwenLocalChat.WinUI"
        root.mkdir(parents=True)
        (root / "App.xaml").write_bytes((fixture / "App.xaml").read_bytes())
        (root / "HanhuaPanel.Vision.cs").write_text(
            "using var ui = new ReviewSession(start); using var process = Process.Start(start);")
        tools = fixture.parent / "hanhua" / "tools" / "panels"
        tools.mkdir(parents=True)
        (tools / "cli.py").write_text("print('tkinter.Tk()')")
        (root / "Lookup.cs").write_text("HanhuaCommand.ReviewImageLocations(settings, work); HanhuaCommand.ReviewWork(settings, output);")
        self.assertEqual(0, self.run_gate(root, manifest).returncode)
        (tools / "new_tool.py").write_text("from tkinter import Toplevel as Child\nwindow = Child(parent)")
        (root / "TaskPanel.cs").write_text("HanhuaCommand.ReviewExtra(settings);")
        failure = self.run_gate(root, manifest)
        self.assertNotEqual(0, failure.returncode)
        self.assertIn("tool-window", failure.stdout)
        self.assertIn("review-entry", failure.stdout)
        self.assertNotIn("cli.py", failure.stdout)

    def run_gate(self, root: Path, manifest: Path) -> subprocess.CompletedProcess[str]:
        return subprocess.run([sys.executable, str(SCRIPT), "--source-root", str(root), "--manifest", str(manifest)], text=True, capture_output=True, check=False)

    def accept_after_review(self, root: Path, manifest: Path) -> None:
        suggestion = manifest.with_name("candidate-review.json")
        pending = subprocess.run([sys.executable, str(SCRIPT), "--source-root", str(root), "--manifest", str(manifest), "--suggest-out", str(suggestion)], text=True, capture_output=True, check=False)
        self.assertNotEqual(0, pending.returncode, pending.stdout)
        self.assertTrue(suggestion.exists())
        manifest.write_text(suggestion.read_text(encoding="utf-8"), encoding="utf-8")

    def fixture(self) -> tuple[tempfile.TemporaryDirectory[str], Path, Path]:
        temp = tempfile.TemporaryDirectory()
        root = Path(temp.name) / "src"
        root.mkdir()
        (root / "App.xaml").write_text('''<Application><Application.Resources>
<Style x:Key="ProductDialogStyle" TargetType="ContentDialog" />
<Style TargetType="ContentDialog" BasedOn="{StaticResource ProductDialogStyle}" />
<Style TargetType="FlyoutPresenter" BasedOn="{StaticResource DefaultFlyoutPresenterStyle}" />
<Style TargetType="MenuFlyoutPresenter" BasedOn="{StaticResource DefaultMenuFlyoutPresenterStyle}" />
</Application.Resources></Application>''', encoding="utf-8")
        (root / "Panel.cs").write_text('class Panel { void Open() { var dialog = new ContentDialog(); } }', encoding="utf-8")
        manifest = Path(temp.name) / "inventory.json"
        manifest.write_text(json.dumps({"schema_version": 1, "groups": [{"id": "dialogs", "owner": "test", "shared_relation": "test", "independent_purpose": "test", "real_window": "test"}, {"id": "popups", "owner": "test", "shared_relation": "test", "independent_purpose": "test", "real_window": "test"}, {"id": "settings-navigation", "owner": "test", "shared_relation": "test", "independent_purpose": "test", "real_window": "test"}, {"id": "shell", "owner": "test", "shared_relation": "test", "independent_purpose": "test", "real_window": "test"}], "surfaces": []}), encoding="utf-8")
        return temp, root, manifest

    def test_rejects_unreviewed_dialog_then_accepts_manifest(self) -> None:
        temp, root, manifest = self.fixture()
        self.addCleanup(temp.cleanup)
        red = self.run_gate(root, manifest)
        self.assertNotEqual(0, red.returncode)
        self.assertIn("unreviewed UI surface", red.stdout)
        self.accept_after_review(root, manifest)
        green = self.run_gate(root, manifest)
        self.assertEqual(0, green.returncode, green.stdout)

    def test_rejects_new_surface_in_an_already_reviewed_file(self) -> None:
        temp, root, manifest = self.fixture()
        self.addCleanup(temp.cleanup)
        self.accept_after_review(root, manifest)
        (root / "Panel.cs").write_text('class Panel { void Open() { var dialog = new ContentDialog(); var menu = new MenuFlyout(); } }', encoding="utf-8")
        result = self.run_gate(root, manifest)
        self.assertNotEqual(0, result.returncode)
        self.assertIn("menu-flyout", result.stdout)

    def test_rejects_an_identical_second_surface_in_the_same_file(self) -> None:
        temp, root, manifest = self.fixture()
        self.addCleanup(temp.cleanup)
        self.accept_after_review(root, manifest)
        (root / "Panel.cs").write_text('class Panel { void Open() { var dialog = new ContentDialog(); var again = new ContentDialog(); } }', encoding="utf-8")
        result = self.run_gate(root, manifest)
        self.assertNotEqual(0, result.returncode)
        self.assertIn("occurrence 2", result.stdout)

    def test_discovers_typed_shortcuts_and_indented_pages(self):
        temp, root, manifest = self.fixture()
        self.addCleanup(temp.cleanup)
        (root / "Extra.cs").write_text("ContentDialog draft = new(); var view = new Controls.Flyout();", encoding="utf-8")
        (root / "Extra.xaml").write_text("    <Page><Popup/></Page>", encoding="utf-8")
        result = self.run_gate(root, manifest)
        self.assertNotEqual(0, result.returncode)
        kinds = {item["kind"] for item in json.loads(result.stdout)["surfaces"] if item["path"].startswith("Extra")}
        self.assertEqual({"content-dialog", "flyout", "page", "xaml-popup"}, kinds)

    def test_rejects_inline_dialog_color(self) -> None:
        temp, root, manifest = self.fixture()
        self.addCleanup(temp.cleanup)
        (root / "Panel.cs").write_text('class Panel { void Open() { var dialog = new ContentDialog { Background = new SolidColorBrush() }; } }', encoding="utf-8")
        self.accept_after_review(root, manifest)
        result = self.run_gate(root, manifest)
        self.assertNotEqual(0, result.returncode)
        self.assertIn("local color", result.stdout)

    def test_rejects_new_xaml_popup_and_arbitrary_settings_section(self) -> None:
        temp, root, manifest = self.fixture()
        self.addCleanup(temp.cleanup)
        (root / "Settings.xaml").write_text('<Page><SelectorBarItem x:Name="NovelSettingsSectionItem" /><StackPanel x:Name="NovelSettingsSection" /><Button.Flyout><Flyout /></Button.Flyout></Page>', encoding="utf-8")
        self.accept_after_review(root, manifest)
        (root / "Settings.xaml").write_text('<Page><SelectorBarItem x:Name="NovelSettingsSectionItem" /><SelectorBarItem x:Name="AnotherSettingsSectionItem" /><StackPanel x:Name="NovelSettingsSection" /><StackPanel x:Name="AnotherSettingsSection" /><Button.Flyout><Flyout /></Button.Flyout><Button.Flyout><Flyout /></Button.Flyout></Page>', encoding="utf-8")
        result = self.run_gate(root, manifest)
        self.assertNotEqual(0, result.returncode)
        self.assertIn("settings-selector", result.stdout)
        self.assertIn("xaml-flyout", result.stdout)

    def test_rejects_a_new_xaml_content_dialog_and_popup(self) -> None:
        temp, root, manifest = self.fixture()
        self.addCleanup(temp.cleanup)
        (root / "Overlay.xaml").write_text('<UserControl><Popup><ContentDialog /></Popup></UserControl>', encoding="utf-8")
        result = self.run_gate(root, manifest)
        self.assertNotEqual(0, result.returncode)
        self.assertIn("xaml-content-dialog", result.stdout)
        self.assertIn("xaml-popup", result.stdout)

    def test_rejects_a_named_embedded_editor_or_confirmation_panel(self) -> None:
        temp, root, manifest = self.fixture()
        self.addCleanup(temp.cleanup)
        (root / "Inline.xaml").write_text('<UserControl><Border x:Name="FutureEditor" /><StackPanel x:Name="DiscardConfirmBar" /></UserControl>', encoding="utf-8")
        result = self.run_gate(root, manifest)
        self.assertNotEqual(0, result.returncode)
        self.assertIn("embedded-editor-confirm", result.stdout)

    def test_ignores_comments_and_literal_examples(self) -> None:
        temp, root, manifest = self.fixture()
        self.addCleanup(temp.cleanup)
        (root / "Examples.cs").write_text('''class Examples {
// new ContentDialog(); new Popup(); ChatDialog();
string sample = "<Flyout /> new MenuFlyout()";
char quote = '\\'';
string interpolation = $"ChatDialog() and new ContentDialog() are only documentation";
}''', encoding="utf-8")
        (root / "Examples.xaml").write_text('<!-- <ContentDialog /><Popup /><Flyout /> -->', encoding="utf-8")
        self.accept_after_review(root, manifest)
        result = self.run_gate(root, manifest)
        self.assertEqual(0, result.returncode, result.stdout)

    def test_studio_dialog_each_route_has_its_own_identity(self):
        with tempfile.TemporaryDirectory() as folder:
            base = Path(folder)
            (base / "View.cs").write_text('''
                private ContentDialog ArtDialog(string key, string title) => new();
                public void Edit() => ArtDialog("Edit", title);
                var picker = new StudioSheet(this, "Picks", title);
                // ArtDialog("Hidden", title);
                var preview = ArtDialog("Preview", title);
            ''', encoding="utf-8")
            routes = [entry["locator"] for entry in inventory.discover(base) if entry["kind"] == "dialog-factory-call"]
            self.assertEqual(set(routes), {'ArtDialog("Edit")', 'ArtDialog("Preview")', 'StudioSheet("Picks")'})

    def test_workspace_confirmations_checked_by_action(self):
        temp, root, manifest = self.fixture()
        self.addCleanup(temp.cleanup)
        source = root / "View.cs"
        source.write_text('''class View {
// WorkspaceConfirmation.AskAsync(this,"Unreachable",title);
public Task<bool> Remove()=> WorkspaceConfirmation.AskAsync(this, "ConfirmDeleteImage", title);
}''', encoding="utf-8")
        self.accept_after_review(root, manifest)
        before = source.read_text(encoding="utf-8")
        source.write_text(before.replace('.AskAsync(this, "', '.AskAsync (\nthis, "'), encoding="utf-8")
        self.assertEqual(0, self.run_gate(root,manifest).returncode)
        source.write_text(before.replace("ConfirmDeleteImage", "ImageApiSend"), encoding="utf-8")
        rejected = self.run_gate(root,manifest)
        self.assertNotEqual(0,rejected.returncode)
        self.assertIn("ImageApiSend", rejected.stdout)
        self.assertNotIn("Unreachable", rejected.stdout)

    def test_rejects_a_new_dialog_factory_call(self) -> None:
        temp, root, manifest = self.fixture()
        self.addCleanup(temp.cleanup)
        (root / "Panel.cs").write_text('class Panel { ContentDialog ChatDialog() => new(); void Open() { ChatDialog(); } }', encoding="utf-8")
        self.accept_after_review(root, manifest)
        (root / "Panel.cs").write_text('class Panel { ContentDialog ChatDialog() => new(); void Open() { ChatDialog(); ChatDialog(); } }', encoding="utf-8")
        result = self.run_gate(root, manifest)
        self.assertNotEqual(0, result.returncode)
        self.assertIn("dialog-factory-call", result.stdout)

    def test_rejects_any_dialog_subclass_without_shared_style(self) -> None:
        temp, root, manifest = self.fixture()
        self.addCleanup(temp.cleanup)
        (root / "FutureDialog.cs").write_text('class FutureDialog : ContentDialog { void Add() { var other = new Button { Style = (Style)Application.Current.Resources["ToolbarButtonStyle"] }; } }', encoding="utf-8")
        self.accept_after_review(root, manifest)
        result = self.run_gate(root, manifest)
        self.assertNotEqual(0, result.returncode)
        self.assertIn("FutureDialog.cs", result.stdout)
        self.assertIn("explicitly select", result.stdout)


if __name__ == "__main__":
    unittest.main()
