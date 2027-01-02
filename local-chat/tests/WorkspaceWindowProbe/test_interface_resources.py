"""Keep both UI languages complete when controls are added to the WinUI views."""
import re
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path


PROJECT = Path(__file__).resolve().parents[2] / "src/QwenLocalChat.WinUI"
UID = "{http://schemas.microsoft.com/winfx/2006/xaml}Uid"
ATTACHED = {
    "AutomationProperties.Name": "[using:Microsoft.UI.Xaml.Automation]AutomationProperties.Name",
    "ToolTipService.ToolTip": "[using:Microsoft.UI.Xaml.Controls]ToolTipService.ToolTip",
}
HAN = re.compile(r"[\u3400-\u9fff]")


def strings(language):
    tree = ET.parse(PROJECT / "Strings" / language / "Resources.resw")
    return {item.attrib["name"]: item.findtext("value") for item in tree.findall("data")}


class InterfaceResources(unittest.TestCase):
    def test_setup_and_api_checks_identify_their_targets(self):
        for language, api, environment, timing in (
            ("zh-CN", "API", "模型环境", ("保存后", "下次启动")),
            ("en-US", "API", "model environment", ("save", "next launch")),
        ):
            labels = strings(language)
            with self.subTest(language=language):
                self.assertIn(api, labels["ChatApiPreflight.Content"])
                self.assertIn(environment, labels["LocalSetupCheck.Content"])
                for when in timing:
                    self.assertIn(when, labels["RuntimeSettingsPanelStartupSettingsExpander.Description"])

    def test_cloud_translation_json_instructions(self):
        # The picker hides the manual path box, so each hint must stand on its own.
        required = {"JSON", "baseUrl", "apiKey", "model"}
        for language in ("zh-CN", "en-US"):
            resources = strings(language)
            for name in (
                "RuntimeSettingsPanelTextBlockOnlyCloudEnginesReadThisConfiguration.Text",
                "RuntimeSettingsPanelHanhuaCloudConfigBox.PlaceholderText",
            ):
                with self.subTest(language=language, resource=name):
                    fields = set(re.findall(r"[A-Za-z0-9_]+", resources[name]))
                    self.assertFalse(required - fields, f"Missing {sorted(required - fields)}")

    def test_both_languages_cover_the_declared_controls(self):
        chinese, english = strings("zh-CN"), strings("en-US")
        used = set()
        for view in sorted(PROJECT.glob("*.xaml")):
            for element in ET.parse(view).iter():
                for prop, value in element.attrib.items():
                    if not HAN.search(value) or value.startswith("{"):
                        continue
                    # Each language is listed in its own language.
                    if element.get("Tag") == "zh-CN" and prop == "Content" and value == "简体中文":
                        continue
                    self.assertIn(UID, element.attrib, f"{view.name}: {prop}={value!r}")
                    key = element.attrib[UID] + "." + ATTACHED.get(prop, prop)
                    self.assertEqual(chinese.get(key), value, key)
                    self.assertTrue(english.get(key) and not HAN.search(english[key]), key)
                    used.add(key)
        self.assertEqual(used, set(chinese))
        self.assertEqual(used, set(english))


if __name__ == "__main__":
    unittest.main()
