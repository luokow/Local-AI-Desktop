"""Dispatch contract for selected customization acceptance sections.

The real window and private desktop are privileged external boundaries.  These
tests exercise the public ``main`` receipt contract with their replacement
only, including the history/profile options the selected section receives.
"""
import json
from pathlib import Path
import sys
import tempfile
import types
import unittest
from unittest import mock


HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import customization


class _Desktop:
    def CloseDesktop(self):
        pass


class _Client:
    created = []

    def __init__(self, *_args, **kwargs):
        self.kwargs = kwargs
        self.ratios = {}
        self.actions = []
        _Client.created.append(self)

    def start(self, configure=None, **_kwargs):
        self.configure = configure

    def resize(self, *_args, **_kwargs):
        pass

    def click(self, target):
        self.actions.append(target)

    def req(self, action):
        if action != "rects" or self.actions != ["ChatModeItem", "NewSessionButton"]:
            raise AssertionError((action, self.actions))
        return {"bounds": {"NewHomeShortcut": {}}}

    def stop(self):
        pass


class CustomizationSections(unittest.TestCase):
    def setUp(self):
        _Client.created.clear()
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.out = Path(self.temp.name) / "receipt"
        self.desktop = _Desktop()
        self.module = types.SimpleNamespace(
            verify=lambda *_args: {"verified": True},
            seed=lambda _root: None,
            _seed_missing_last_frame=lambda _root: None,
            seed_custom_palette=lambda _root: None,
            prepare_working_hanhua=lambda _root: None,
            NON_DEFAULT_INPUT_FONT_SIZE=17,
        )
        self.patches = [
            mock.patch.object(customization.run, "sha", return_value="abc"),
            mock.patch.object(customization.run, "uuid", types.SimpleNamespace(uuid4=lambda: types.SimpleNamespace(hex="x"))),
            mock.patch.object(customization.run, "svc", types.SimpleNamespace(CreateDesktop=lambda *_: self.desktop)),
            mock.patch.object(customization.run, "con", types.SimpleNamespace(MAXIMUM_ALLOWED=1)),
            mock.patch.object(customization.run, "Client", _Client),
            mock.patch.object(customization, "wait_for_workspace"),
            mock.patch.object(customization, "importlib",
                              types.SimpleNamespace(import_module=mock.Mock(return_value=self.module))),
        ]
        for patch in self.patches:
            patch.start()
            self.addCleanup(patch.stop)

    def test_selected_section_runs_only_that_section_and_marks_partial_receipt(self):
        """A normal selected visual-writing check must not claim a full group pass."""
        customization.main(Path("candidate.exe"), self.out, "visual_writing")

        receipt = json.loads((self.out / "receipt.json").read_text())
        self.assertEqual("SECTION_PASS", receipt["status"])
        self.assertEqual("visual_writing", receipt["section"])
        self.assertEqual({"visual_writing"}, set(receipt["checks"]))
        customization.importlib.import_module.assert_called_once_with("visual_writing")
        self.assertEqual(1, len(_Client.created))
        self.assertFalse(_Client.created[0].kwargs["history"])
        self.assertIsNone(_Client.created[0].configure)

    def test_translation_keeps_the_working_task_and_non_default_input_size(self):
        customization.main(Path("candidate.exe"), self.out, "visual_translation")
        customization.importlib.import_module.assert_called_once_with("visual_translation")
        client, = _Client.created
        self.assertTrue(client.kwargs["history"])
        self.assertEqual({"InputFontSize": 17}, client.ratios)
        self.assertIs(client.configure, self.module.prepare_working_hanhua)

    def test_header_checks_open_home_without_removing_the_history_fixture(self):
        for section in ("artwork_picker", "media_customization"):
            with self.subTest(section=section):
                self.module.verify = lambda client, root: {"actions": list(client.actions)}
                customization.main(Path("candidate.exe"), self.out, section)
                client = _Client.created[-1]
                self.assertTrue(client.kwargs["history"])
                self.assertIs(client.configure, self.module._seed_missing_last_frame
                              if section == "media_customization" else None)
                receipt = json.loads((self.out / "receipt.json").read_text())
                self.assertEqual(["ChatModeItem", "NewSessionButton"], receipt["checks"][section]["actions"])

    def test_unknown_section_never_creates_a_client_or_directory(self):
        with self.assertRaises(ValueError):
            customization.main(Path("candidate.exe"), self.out, "visual_typo")
        self.assertFalse(self.out.exists())
        self.assertEqual([], _Client.created)

    def test_selected_failure_keeps_the_section_specific_diagnostic(self):
        """A failing selected verifier remains a failed partial receipt."""
        self.module.verify = mock.Mock(side_effect=AssertionError("visible writing control missing"))

        with self.assertRaises(SystemExit):
            customization.main(Path("candidate.exe"), self.out, "visual_writing")

        receipt = json.loads((self.out / "receipt.json").read_text())
        self.assertEqual("FAIL", receipt["status"])
        self.assertEqual({"visual_writing"}, set(receipt["checks"]))
        self.assertIn("visible writing control missing", receipt["checks"]["visual_writing"]["failure"])

    def test_no_section_keeps_the_complete_group_contract(self):
        """The legacy entry still visits all fifteen sections and remains a group PASS."""
        with mock.patch.object(customization, "navigation", return_value={"verified": True}):
            customization.main(Path("candidate.exe"), self.out)

        receipt = json.loads((self.out / "receipt.json").read_text())
        self.assertEqual("PASS", receipt["status"])
        self.assertNotIn("section", receipt)
        clients = dict(zip(customization.SECTIONS, _Client.created, strict=True))
        self.assertEqual({"artwork_picker", "media_customization"},
                         {name for name, client in clients.items() if client.actions})
        self.assertEqual({
            "navigation", "reading_scope", "chat_customization", "media_customization",
            "glossary_customization", "workspace_copy", "artwork_picker", "toggle_theme",
            "interface_language", "visual_shortcuts", "visual_writing", "visual_translation",
            "visual_homes", "visual_reading", "visual_video",
        }, set(receipt["checks"]))


if __name__ == "__main__":
    unittest.main()
