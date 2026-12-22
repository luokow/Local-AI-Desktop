"""Focused RED/GREEN cases for the source-inventory gate."""
from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


SCRIPT = Path(__file__).with_name("verify_ui_surface_inventory.py")
sys.path.insert(0, str(SCRIPT.parent))
import verify_ui_surface_inventory as inventory


class SurfaceInventoryTests(unittest.TestCase):
    def test_native_review_boundaries(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / 'App.xaml').write_text('<Application/>')
            route = root / 'HanhuaPanel.Vision.cs'
            route.write_text('using var process = Process.Start(start);')
            (root / 'Tool.cs').write_text('class Editor : Window { }')
            self.assertTrue(any('ReviewSession' in msg for msg in inventory.style_errors(root, [])))
            route.write_text('using var ui = new ReviewSession(start); using var process = Process.Start(start);')
            self.assertFalse(inventory.style_errors(root, []))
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
