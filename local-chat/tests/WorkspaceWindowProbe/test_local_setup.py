"""Offline contract for the four opt-in local checks."""
import unittest
from pathlib import Path
from xml.etree import ElementTree as ET

UI = Path(__file__).resolve().parents[2] / "src/QwenLocalChat.WinUI"
NAME = "{http://schemas.microsoft.com/winfx/2006/xaml}Name"


class LocalSetup(unittest.TestCase):
    def test_all_local_checks_preserve_api_and_paths(self):
        tree = ET.parse(UI / "RuntimeSettingsPanel.xaml")
        for page, api in [("Text", "Chat"), ("Video", "Video"), ("Hanhua", "Hanhua"), ("Image", "Image")]:
            section, = [e for e in tree.iter() if e.get(NAME) == page + "SettingsSection"]
            ids = [e.get("AutomationProperties.AutomationId") for e in section.iter()]
            self.assertEqual(ids.count(api + "ApiOpen"), 1)
            if page == "Text":
                self.assertIn("TextModelPathPickButton", ids)
                self.assertIn("ParallelSlotsSetting", [e.get("AutomationProperties.AutomationId") for e in tree.iter()])
            with self.subTest(page=page):
                self.assertEqual(ids.count(page + "LocalSetup"), 1)
                button = next(e for e in section.iter() if e.get("AutomationProperties.AutomationId") == page + "LocalSetup")
                self.assertEqual(button.get("Click"), "LocalSetup_Click")
                self.assertEqual(button.get("Tag"), page)


if __name__ == "__main__":
    unittest.main()
