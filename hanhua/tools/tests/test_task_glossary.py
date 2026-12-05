"""Regression checks for the per-task Hanhua glossary request contract.

Run with the installed Python 3.12 executable.  All transport is replaced with
an in-process recorder, so this never contacts a model or reads user projects.
"""

from __future__ import annotations

import os
import sys
import unittest
from pathlib import Path
from unittest.mock import patch


TOOLS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TOOLS))
import translate_direct  # noqa: E402
import fill_ocr_local  # noqa: E402
import one_click_unity  # noqa: E402


class TaskGlossaryTests(unittest.TestCase):
    def setUp(self):
        self.payloads = []
        self.original_post = translate_direct.local_qwen.post_chat
        translate_direct.local_qwen.post_chat = self._record_post

    def tearDown(self):
        translate_direct.local_qwen.post_chat = self.original_post

    def _record_post(self, url, payload, key, **kwargs):
        self.payloads.append(payload)
        return {"choices": [{"message": {"content": '["译文"]'}}]}

    def test_two_projects_do_not_share_glossaries(self):
        translate_direct.call("http://local", "key", "local", ["勇者"], engine="local", glossary="勇者 = 英雄")
        translate_direct.call("http://local", "key", "local", ["王"], engine="local", glossary="王 = 国王")
        systems = [payload["messages"][0]["content"] for payload in self.payloads]
        self.assertIn("勇者 = 英雄", systems[0])
        self.assertIn("王 = 国王", systems[1])
        self.assertNotIn("王 = 国王", systems[0])

    def test_cloud_with_glossary_uses_official_terms_payload(self):
        translate_direct.call("http://cloud", "key", "qwen-mt-plus", ["アリス"], engine="mt", glossary="アリス = 爱丽丝")
        payload = self.payloads[0]
        self.assertEqual([message["role"] for message in payload["messages"]], ["user"])
        self.assertEqual(payload["translation_options"]["terms"], [{"source": "アリス", "target": "爱丽丝"}])
        self.assertNotIn("system", str(payload))

    def test_old_task_without_glossary_keeps_mt_path(self):
        translate_direct.call("http://cloud", "key", "qwen-mt-plus", ["旧任务"], engine="mt")
        self.assertNotIn("terms", self.payloads[0]["translation_options"])

    def test_environment_glossary_reaches_mapping_request(self):
        original = os.environ.get("HANHUA_GLOSSARY")
        try:
            os.environ["HANHUA_GLOSSARY"] = "剣 = 圣剑"
            data = {"剣": ""}
            path = Path(self.id().replace(".", "_") + ".json")
            # Avoid model probing and file writes while calling the real mapping loop.
            original_load = translate_direct.load_local
            original_probe = translate_direct.local_qwen.probe
            try:
                translate_direct.load_local = lambda: ("http://local", "key", "local")
                translate_direct.local_qwen.probe = lambda: (True, "test")
                translate_direct.translate_mapping(data, path, engine="local")
            finally:
                translate_direct.load_local = original_load
                translate_direct.local_qwen.probe = original_probe
                path.unlink(missing_ok=True)
            self.assertIn("剣 = 圣剑", self.payloads[-1]["messages"][0]["content"])
        finally:
            if original is None:
                os.environ.pop("HANHUA_GLOSSARY", None)
            else:
                os.environ["HANHUA_GLOSSARY"] = original

    def test_image_galtransl_merges_task_terms_after_generated_terms(self):
        captured = {}

        def fake_texts(batch, **kwargs):
            captured["glossary"] = kwargs["glossary"]
            return ["勇者"] * len(batch)

        previous = os.environ.get("HANHUA_GLOSSARY")
        try:
            os.environ["HANHUA_GLOSSARY"] = "勇者 = 英雄"
            with (
                patch.object(translate_direct.local_qwen, "fill_local_model", return_value="sakura-galtransl-7b-v3-7"),
                patch.object(translate_direct.local_qwen, "probe", return_value=(True, "test")),
                patch.object(translate_direct.local_qwen, "translate_texts", side_effect=fake_texts),
            ):
                output = Path(self.id().replace(".", "_") + ".json")
                try:
                    fill_ocr_local.translate_mapping({"勇者": ""}, output, engine="local")
                finally:
                    output.unlink(missing_ok=True)
            self.assertIn("勇者 = 英雄", captured["glossary"])
        finally:
            if previous is None:
                os.environ.pop("HANHUA_GLOSSARY", None)
            else:
                os.environ["HANHUA_GLOSSARY"] = previous

    def test_unity_english_and_dialogue_share_task_terms(self):
        previous = os.environ.get("HANHUA_GLOSSARY")
        try:
            os.environ["HANHUA_GLOSSARY"] = "Alice = 爱丽丝"
            self.assertIn("Alice = 爱丽丝", one_click_unity.task_glossary("Hero = 勇者"))
        finally:
            if previous is None:
                os.environ.pop("HANHUA_GLOSSARY", None)
            else:
                os.environ["HANHUA_GLOSSARY"] = previous


if __name__ == "__main__":
    unittest.main()
