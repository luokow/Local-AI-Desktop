"""A lost RPG request predating location fingerprints, after manual writeback."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import api_reconcile as reconcile
from api_reply_recovery import verified_game_locations
import test_rm_upgrade_relay as relay
from workspace_api_ledger import BatchLedger
from workspace_api_positions import Positions, source_version


class LegacyWriteback(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        config = json.dumps(dict(job_id=relay.JOB, scope_id=relay.SCOPE))
        self.enterContext(patch.dict("os.environ", HANHUA_API_BATCH=config, HANHUA_GLOSSARY=""))

    def lost(self, commands, text, table=None, *, also=()):
        self.text = text
        self.game = game = relay.edition(self.root, "island", commands + [relay.cmd(0)], table or {})
        batch = BatchLedger(self.root / "hanhua-api-batches", relay.JOB, relay.SESSION, relay.SCOPE, 2)
        pos = Positions(game.work, relay.JOB, relay.SCOPE, "Japanese", document="ManualTransFile.json",
                        source_version=source_version(game.translations))
        pos.change([text, *also], "unknown")
        batch.reserve()
        old = relay.read(pos.path)
        del old["groups"], old["evidence"]
        relay.put(pos.path, old)
        self.args = game.source, game.dest, game.work, batch.path.parent, relay.JOB, relay.SESSION, relay.SCOPE
        self.ledger, self.positions = batch.path, pos.path
        self.stamp = batch.path.with_suffix(".review")
        return game

    def inspect(self):
        token, rows = reconcile.inspect(*self.args)
        row, = [r for r in rows if r["source"] == self.text]
        return token, row

    def preflight(self):
        game = self.game
        verified_game_locations(game.work, game.source_data, *relay.rm_embed.extract_game(game.source_data), game.dest_data)

    def test_confirm_written_line_with_translated_speaker(self):
        game = self.lost(relay.speech("ユナ", "いいです。"), "いいです。")
        game.set_translation(self.text, "可以。", scope="location")
        game.set_translation("ユナ", "优娜")
        self.assertTrue(self.inspect()[1]["can_keep"])
        relay.reopen(game).apply()
        commands = relay.read(game.dest_data / "Map001.json")["events"][1]["pages"][0]["list"]
        self.assertEqual(("优娜", "可以。"), (commands[0]["parameters"][4], commands[1]["parameters"][0]))
        before = self.ledger.read_bytes(), relay.hashes(game.source), relay.hashes(game.dest)
        token, row = self.inspect()
        self.assertTrue(row["can_keep"], row)
        self.assertEqual(("ユナ", "可以。"), (row["location"]["speaker"], row["translation"]))
        self.assertFalse(row["can_release"] or row["can_manual"] or self.stamp.exists())
        reconcile.decide(*self.args, token, row["id"], "keep_manual")
        self.assertEqual("saved", self.inspect()[1]["status"])
        self.assertEqual(1, relay.read(self.stamp)["unknown"])
        confirmed = self.positions.read_bytes(), self.stamp.read_bytes()
        self.preflight()
        self.assertEqual(confirmed, (self.positions.read_bytes(), self.stamp.read_bytes()))
        self.assertEqual(before, (self.ledger.read_bytes(), relay.hashes(game.source), relay.hashes(game.dest)))

    def test_resume_can_skip_the_written_line_without_confirming_it(self):
        game = self.lost(relay.speech("ユナ", "いいです。"), "いいです。", {"ユナ": "优娜"})
        game.set_translation(self.text, "可以。", scope="location")
        relay.reopen(game).apply()
        before = relay.hashes(self.root)
        self.preflight()
        self.assertEqual(before, relay.hashes(self.root))
        self.assertEqual("unknown", self.inspect()[1]["status"])
        self.assertFalse(self.stamp.exists())

    def test_unchanged_name_before_and_after_body_writeback(self):
        game = self.lost(relay.speech("ユナ", "いいです。"), "いいです。")
        _, row = self.inspect()
        self.assertTrue(row["can_manual"] and row["can_release"])
        self.preflight()
        game.set_translation(self.text, "可以。", scope="location")
        game.apply()
        self.assertTrue(self.inspect()[1]["can_keep"])
        self.preflight()

    def test_name_edited_at_this_command_only(self):
        game = self.lost(relay.speech("ユナ", "いいです。"), "いいです。", {"ユナ": "尤娜"})
        game.set_translation(self.text, "可以。", scope="location")
        game.set_translation("ユナ", "优娜", scope="location")
        relay.reopen(game).apply()
        self.assertTrue(self.inspect()[1]["can_keep"])
        self.preflight()
        relay.reopen(game).set_translation("ユナ", "悠娜", scope="location")
        self.assert_blocked()

    def test_translated_neighbors_keep_their_positions(self):
        scene = (relay.speech("ミナ", "雨ですね。") + relay.speech("ミナ", "待ちますか。")
                 + relay.speech("ミナ", "すぐ着きます。"))
        game = self.lost(scene, "待ちますか。", {"ミナ": "米娜", "雨ですね。": "下雨了。"})
        game.set_translation(self.text, "等一会儿吗？", scope="location")
        game.set_translation("すぐ着きます。", "马上到。", scope="location")
        relay.reopen(game).apply()
        commands = relay.read(game.dest_data / "Map001.json")["events"][1]["pages"][0]["list"]
        self.assertEqual(["下雨了。", "等一会儿吗？", "马上到。"],
                         [c["parameters"][0] for c in commands if c["code"] == 401])
        _, row = self.inspect()
        self.assertTrue(row["can_keep"], row)
        self.assertEqual((2, ["雨ですね。"], ["すぐ着きます。"]),
                         tuple(row["location"][k] for k in ("index", "before", "following")))
        self.preflight()
        relay.reopen(game).set_translation("すぐ着きます。", "这就到。", scope="location")
        self.assert_blocked()

    def test_menu_after_the_line_must_match_each_applied_choice(self):
        scene = relay.speech("ユナ", "いいです。") + relay.route(False)
        game = self.lost(scene, "いいです。", {"ユナ": "优娜", relay.BOAT: "上船", relay.RAIL: "坐火车"})
        game.set_translation(self.text, "可以。", scope="location")
        game.set_translation(relay.RAIL, "搭乘列车", scope="location")
        game.apply()
        actual = relay.read(game.dest_data / "Map001.json")["events"][1]["pages"][0]["list"]
        self.assertEqual(["上船", "搭乘列车"], actual[2]["parameters"][0])
        _, row = self.inspect()
        self.assertTrue(row["can_keep"], row)
        self.preflight()
        relay.reopen(game).set_translation(relay.RAIL, "改乘列车", scope="location")
        self.assert_blocked()

    def test_previous_speaker_is_not_part_of_the_current_speakers_lines(self):
        scene = relay.speech("レン", "先に行って。") + relay.speech("ユナ", "いいです。")
        game = self.lost(scene, "いいです。", {"レン": "莲", "先に行って。": "你先走。", "ユナ": "优娜"})
        game.set_translation(self.text, "可以。", scope="location")
        game.apply()
        _, row = self.inspect()
        self.assertEqual([], row["location"]["before"])
        self.assertTrue(row["can_keep"], row)
        self.preflight()
        game.set_translation("先に行って。", "先走吧。")
        self.assert_blocked()

    def assert_blocked(self):
        before = relay.hashes(self.game.work), relay.hashes(self.game.dest), self.ledger.read_bytes()
        token, row = self.inspect()
        self.assertFalse(row["can_keep"] or row["can_release"] or row["can_manual"], row)
        with self.assertRaises(ValueError):
            reconcile.decide(*self.args, token, row["id"], "keep_manual")
        with self.assertRaises(ValueError):
            self.preflight()
        self.assertEqual(before, (relay.hashes(self.game.work), relay.hashes(self.game.dest), self.ledger.read_bytes()))
        self.assertFalse(self.stamp.exists())

    def test_different_speaker_or_moved_command_even_after_reextraction(self):
        game = self.lost(relay.speech("船長", "いいです。"), "いいです。", {"船長": "船长", "車掌": "船长"})
        game.set_translation(self.text, "可以。")
        game.apply()
        self.assertTrue(self.inspect()[1]["can_keep"])
        path = game.source_data / "Map001.json"
        for scene in (relay.speech("車掌", self.text), [relay.cmd(108, ["shift"]), *relay.speech("船長", self.text)]):
            with self.subTest(scene=scene):
                data = relay.read(path)
                data["events"][1]["pages"][0]["list"] = scene + [relay.cmd(0)]
                relay.put(path, data)
                relay.put(game.locations_path, dict(locations=relay.rm_embed.extract_game(game.source_data)[1]))
                self.assert_blocked()

    def test_move_then_reextract_then_edit_is_not_original_evidence(self):
        game = self.lost(relay.speech("ユナ", "いいです。"), "いいです。")
        scene = game.source_data / "Map001.json"
        data = relay.read(scene)
        data["events"][1]["pages"][0]["list"].insert(0, relay.cmd(108, ["offset"]))
        relay.put(scene, data)
        relay.put(game.locations_path, dict(locations=relay.rm_embed.extract_game(game.source_data)[1]))
        current = relay.reopen(game)
        current.set_translation(self.text, "可以。", scope="location")
        current.set_translation("ユナ", "优娜")
        current.apply()
        self.assert_blocked()
        relay.reopen(current).apply()
        self.assert_blocked()

    def test_split_legacy_decisions_survive_later_group_creation(self):
        from api_reply_recovery import managed_table, UnresolvedTable
        game = self.lost(relay.speech("ユナ", "いいです。"), "いいです。", also=("ユナ",))
        game.set_translation(self.text, "可以。", scope="location")
        game.set_translation("ユナ", "优娜")
        game.apply()

        def confirm(text):
            token, rows = reconcile.inspect(*self.args)
            row, = [r for r in rows if r["source"] == text]
            reconcile.decide(*self.args, token, row["id"], "keep_manual")

        confirm("ユナ")
        self.assertFalse(self.stamp.exists())
        # A resumed worker groups the remaining unknowns and retains the first decision.
        pos = Positions(game.work, relay.JOB, relay.SCOPE, "Japanese", document="ManualTransFile.json",
                        source_version=source_version(game.translations))
        pos.preserve_legacy_attempt(False)
        pos._write()
        confirm(self.text)
        self.assertTrue(self.stamp.exists())
        before = self.ledger.read_bytes(), self.positions.read_bytes()
        config = json.dumps(dict(directory=str(self.ledger.parent), job_id="1" * 12, scope_id=relay.SCOPE))
        with patch.dict("os.environ", HANHUA_API_BATCH=config):
            with managed_table(game.work, game.source, game.dest):
                pass
            amended = relay.reopen(game)
            amended.revert("ユナ")
            with self.assertRaises(UnresolvedTable):
                with managed_table(game.work, game.source, game.dest):
                    self.fail("the first decision no longer has a usable name")
        self.assertEqual(before, (self.ledger.read_bytes(), self.positions.read_bytes()))

    def test_unverified_copy_and_conflicting_new_fingerprint_do_not_inherit_the_edit(self):
        game = self.lost(relay.speech("ユナ", "いいです。"), "いいです。", {"ユナ": "优娜"})
        game.set_translation(self.text, "可以。", scope="location")
        game.apply()
        path = game.dest_data / "Map001.json"
        original, review, positions = path.read_bytes(), game.review_path.read_bytes(), self.positions.read_bytes()
        for change in ("other speaker", "other copy", "missing baseline", "missing origin", "different fingerprint"):
            with self.subTest(change=change):
                path.write_bytes(original)
                game.review_path.write_bytes(review)
                self.positions.write_bytes(positions)
                if change in ("other speaker", "other copy"):
                    data = relay.read(path)
                    commands = data["events"][1]["pages"][0]["list"]
                    if change == "other speaker":
                        commands[0]["parameters"][4] = "莲"
                    else:
                        commands.append(relay.cmd(108, ["not our write"]))
                    relay.put(path, data)
                    if change == "other speaker":
                        relay.reopen(game).refresh_destination_baseline()
                elif change == "different fingerprint":
                    old = relay.read(self.positions)
                    old["evidence"] = {self.inspect()[1]["id"]: "0" * 64}
                    old["groups"] = []
                    relay.put(self.positions, old)
                else:
                    state = relay.read(game.review_path)
                    if change == "missing baseline":
                        del state["dest_hashes"]
                    else:
                        del next(iter(state["overrides"].values()))["example_origin"]
                    relay.put(game.review_path, state)
                self.assert_blocked()
