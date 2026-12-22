"""MZ runtime text, as distinct from editor metadata and string lookup keys."""
import copy
import json
import tempfile
import unittest
from pathlib import Path

import rm_embed
import rm_text_review
import review_quality


def command(code, *args):
    return {"code": code, "indent": 0, "parameters": list(args)}


def picture(text, plugin="TextPictureEX", action="set"):
    return command(357, plugin, action, "文字の設定", {"text": text, "file": text, "fontSize": "28"})


class PluginTextTests(unittest.TestCase):
    def test_visible_halfwidth_kana_preserves_original_key_and_skips_control_only_strings(self):
        source = "\\PS[9]\nｼｬﾜｰ：\\v[203]/10"
        commands = [picture(source), picture(r"\F[標準]\I[2]"), picture("……。"), picture(r"\V[3]")]
        items, locations = {}, {}
        rm_embed.extract_event_list(commands, items, locations, "CommonEvents.json", "common:2")
        self.assertEqual([source], list(items))
        dst = "\\PS[9]\n淋浴：\\v[203]/10"
        expected = copy.deepcopy(commands)
        expected[0]["parameters"][3]["text"] = dst
        self.assertEqual(expected, rm_embed.inject_event_list(commands, {source: dst}))

    def test_runtime_arguments_only_including_repeated_values_and_multiline(self):
        name = "\\PS[2]\n\\c[21]主人公の名前\\C[0]を決めてください。"
        other = "新しい名前"
        commands = [
            picture(name), command(657, "text = " + name), picture(other, "TextPicture"),
            picture(other, "DTextPicture", "dText"), picture(other, "DTextPicture", "dTextSetting"),
            picture(other, "ImageLookup"), picture(other, "TextPicture", "select"),
            command(357, "TextPicture", "set", other, {"Text": other, "text": [other]}),
            command(357, "TextPicture", "set", other, json.dumps({"text": other})),
            command(357, "Buttons", "setImageChoices", other, {"text": other, "choices": {other: "a.png"}}),
            command(357, "TextPicture", "set", other), command(355, other), command(231, 1, other),
            command(357, [], "set", other, {"text": other}), picture(r"\PS[2]\I[7]"),
        ]
        expected = copy.deepcopy(commands)
        items, locations = {}, {}
        rm_embed.extract_event_list(commands, items, locations, "Map007.json", "event:1:page:0")
        self.assertEqual(set(items), {name, other})
        self.assertEqual([2, 3], [loc["index"] for loc in locations[other]])
        self.assertEqual("plugin_text", locations[name][0]["kind"])
        translated = "\\PS[2]\n请确定\\c[21]主角的名字\\C[0]。"
        receipt = rm_embed.InjectionReceipt()
        output = rm_embed.inject_event_list(commands, {name: translated, other: "新名字", "文字の設定": "摘要"}, receipt)
        self.assertEqual(commands, expected)
        for i, text in ((0, translated), (2, "新名字"), (3, "新名字")):
            expected[i]["parameters"][3]["text"] = text
        self.assertEqual(output, expected)
        self.assertEqual(3, receipt.locations)
        self.assertEqual({name, other}, receipt.keys)

    def test_plugin_controls_are_ordered_and_not_silently_deleted(self):
        for code in (r"\PS[7]", r"\OL[9]", r"\CR", r"\FR", r"\OC", r"\F[B]", r"\OW[6]",
                     r"\OC[#FFFFFF]", r"\ITEM[1]", r"\WEAPON[2]", r"\ARMOR[3]", r"\SKILL[4]", r"\STATE[5]"):
            with self.subTest(code=code):
                source = code + r"値段\V[3]"
                self.assertFalse(rm_text_review.writable(source, r"价格\V[3]"))
                self.assertFalse(rm_text_review.writable(source, r"价格\V[3]" + code))
                self.assertTrue(rm_text_review.writable(source, code + r"价格\V[3]"))


class PictureReviewTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        self.src, self.dst, self.work = root/"source", root/"copy", root/"work"
        self.work.mkdir()
        self.label = "ここを調べる"
        commands = [picture(self.label), command(657, self.label), command(101, "", 0, 0, 2, ""),
                    command(401, self.label), picture(self.label, "TextPicture")]
        self.files = {
            "System.json": {},
            "Map001.json": {"events": [None, {"id": 1, "pages": [{"list": commands}]}]},
            "CommonEvents.json": [None, {"id": 1, "list": [picture(self.label, "DTextPicture", "dText")]}],
            "Troops.json": [None, {"id": 1, "pages": [{"list": [picture(self.label), command(355, self.label)]}]}],
        }
        for root in self.src, self.dst:
            (root/"data").mkdir(parents=True)
            for filename, data in self.files.items():
                rm_embed.dump_json(root/"data"/filename, data)
        rm_embed.dump_json(self.work/"ManualTransFile.json", {self.label: "调查这里"})

    def load(self):
        return rm_text_review.load(self.src, self.dst, self.work)

    def test_troop_database_injector_accepts_an_ordinary_mapping(self):
        path = self.dst/"data/Troops.json"
        rm_embed.inject_db_array(path, ("name",), {self.label: "战斗调查"})
        self.assertEqual([self.label]*4 + ["战斗调查"], self.readback())

    def reextract(self):
        items, locations = rm_embed.extract_game(self.src/"data")
        self.assertEqual(set(items), {self.label})
        rm_embed.dump_json(self.work/"locations.json", {"locations": locations})
        return self.load()

    def readback(self):
        data = self.dst/"data"
        commands = rm_embed.load_json(data/"Map001.json")["events"][1]["pages"][0]["list"]
        common = rm_embed.load_json(data/"CommonEvents.json")[1]["list"]
        battle = rm_embed.load_json(data/"Troops.json")[1]["pages"][0]["list"]
        self.assertEqual(commands[1], command(657, self.label))
        self.assertEqual(battle[1], command(355, self.label))
        return [commands[3]["parameters"][0], *(c["parameters"][3]["text"]
                for c in (commands[0], commands[4], common[0], battle[0]))]

    def test_old_index_cannot_silently_write_unlisted_pictures_on_review(self):
        old = {"file": "Map001.json", "owner": "event:1:page:0", "index": 2, "kind": "message",
               "count": 1, "speaker": "", "before": [], "after": [], "following": []}
        rm_embed.dump_json(self.work/"locations.json", {"locations": {self.label: [old]}})
        state = self.load()
        state.set_translation(self.label, "查查这儿", scope="location")
        self.assertEqual(1, state.apply()["changed_locations"])
        self.assertEqual(["查查这儿"] + [self.label]*4, self.readback())
        state = self.reextract()
        self.assertEqual("message", state.rows()[0]["kind"])
        self.assertEqual(5, state.apply()["changed_locations"])
        self.assertEqual(["查查这儿"] + ["调查这里"]*4, self.readback())

    def test_location_edits_keep_reopen_revert_and_read_back_across_events(self):
        state = self.reextract()
        self.assertEqual(5, len(state.rows()))
        state.set_translation(self.label, "查看脚下", scope="location", location=1)
        state.keep_here(self.label, location=2)
        state.set_translation(self.label, "检查道具", scope="location", location=4)
        state = self.load()
        self.assertEqual({"changed_keys": 1, "changed_locations": 4}, state.apply())
        self.assertEqual(["调查这里", "查看脚下", self.label, "调查这里", "检查道具"], self.readback())
        state = self.load()
        report = review_quality.inspect_game(state)
        self.assertEqual((5, 4), (report["verified"], report["translated_positions"]))
        for index in (1, 2, 4):
            state.revert(self.label, scope="location", location=index)
        self.assertEqual(5, self.load().apply()["changed_locations"])
        self.assertEqual(["调查这里"]*5, self.readback())
        for filename, data in self.files.items():
            self.assertEqual(data, rm_embed.load_json(self.src/"data"/filename))

    def test_stale_command_cannot_receive_an_edit_and_extra_parameter_changes_break_alignment(self):
        state = self.reextract()
        state.set_translation(self.label, "查一下", scope="location", location=1)
        cmd = self.files["Map001.json"]["events"][1]["pages"][0]["list"][0]
        cmd["parameters"][3]["fontSize"] = "30"
        rm_embed.dump_json(self.dst/"data/Map001.json", self.files["Map001.json"])
        self.assertGreater(review_quality.inspect_game(state)["counts"].get("位置待核", 0), 0)
        rm_embed.dump_json(self.src/"data/Map001.json", self.files["Map001.json"])
        cmd["parameters"][0] = "TextPicture"
        rm_embed.dump_json(self.src/"data/Map001.json", self.files["Map001.json"])
        state.refresh_destination_baseline()
        with self.assertRaisesRegex(ValueError, "插件"):
            self.load().apply()
        self.assertEqual([self.label]*5, self.readback())
