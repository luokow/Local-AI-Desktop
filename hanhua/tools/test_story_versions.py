"""Confirmed notes, forgotten examples, later edits and face identity at upgrade time."""
from pathlib import Path
import json
import os
import shutil
from unittest.mock import patch
import unittest

import rm_text_review as rr
from test_story_review import Fixture,speech


class Versions(Fixture):
    def test_reopen_dialogue_with_an_embedded_line_break_or_separate_lines(self):
        from test_rm_upgrade_relay import edition, reopen
        from test_story_review import cmd
        from review_quality import _block

        source, manual = "待って。\nここです。", "请留步。\n在这里。"
        for count in (1, 2):
            with self.subTest(count=count):
                commands = speech("ミナ", source)
                if count == 1:
                    commands[1:] = [cmd(401, [source])]
                game = edition(self.src.parent, f"break-{count}", commands + [cmd(0)], {source: "请等。\n是这里。"})
                original = (game.source_data / "Map001.json").read_bytes()
                game.set_translation(source, manual, scope="location", location=0)
                game.apply()
                output = json.loads((game.dest_data / "Map001.json").read_bytes())
                written = output["events"][1]["pages"][0]["list"]
                self.assertEqual(manual, "\n".join(_block(written, 0)[1]))
                row, = [r for r in reopen(game).rows() if r["source"] == source]
                self.assertEqual((manual, True, count), (row["translation"], row["locked"], row["location"]["count"]))
                self.assertEqual(original, (game.source_data / "Map001.json").read_bytes())

    def test_damaged_old_position_does_not_break_comparison_of_other_lines(self):
        import rm_version_window as vw
        from test_rm_upgrade_relay import edition, hashes, route, SHARED, LOCKED, OLD, BEFORE

        root = self.src.parent
        old = edition(root, "old", route(False), OLD)
        old.set_translation(SHARED, LOCKED, scope="location", location=1)
        old.set_translation(BEFORE, "这就出发。", scope="location", location=0)
        old.apply()
        new = edition(root, "new", route(False), OLD)
        record = json.loads(old.review_path.read_bytes())
        edit = next(item for item in record["overrides"].values() if item["source"] == SHARED)
        for damage in ("slot", "origin"):
            with self.subTest(damage=damage):
                if damage == "slot":
                    edit["evidence"]["index"] = []
                else:
                    edit.update(evidence=old._location_evidence(old._locations(SHARED)[1]), example_origin="unknown")
                    edit.pop("dialogue_context")
                self.put(old.review_path, record)
                before = hashes(root)
                records, stamp = vw.preview(new, old.work)
                groups = {s: g for g, s, _ in records}
                self.assertEqual(("review", "safe"), (groups[SHARED], groups[BEFORE]))
                with self.assertRaises(ValueError):
                    new.accept_inheritance(old.work, [SHARED], expected=stamp)
                self.assertEqual(before, hashes(root))

    def test_damaged_slot_does_not_hide_another_edit_proven_by_the_old_copy(self):
        import rm_version_window as vw
        from test_rm_upgrade_relay import edition, hashes, reopen, route, SHARED, LOCKED, OLD, BEFORE

        root = self.src.parent
        old = edition(root, "old", route(False), OLD)
        old.set_translation(SHARED, LOCKED, scope="location", location=1)
        old.set_translation(BEFORE, "这就出发。", scope="location", location=0)
        old.apply()
        record = json.loads(old.review_path.read_bytes())
        for edit in record["overrides"].values():
            edit.pop("dialogue_context")
            edit.pop("example_origin")
            if edit["source"] == SHARED:
                edit["evidence"]["index"] = []
        self.put(old.review_path, record)
        new = edition(root, "new", route(False), OLD)
        before = hashes(root)
        records, stamp = vw.preview(new, old.work)
        groups = {s: g for g, s, _ in records}
        self.assertEqual(("review", "safe"), (groups[SHARED], groups[BEFORE]))
        with self.assertRaises(ValueError):
            new.accept_inheritance(old.work, [SHARED, BEFORE], expected=stamp)
        self.assertEqual(before, hashes(root))
        new.accept_inheritance(old.work, [BEFORE], expected=stamp)
        reopen(new).apply()
        commands = json.loads((new.dest_data / "Map001.json").read_bytes())["events"][1]["pages"][0]["list"]
        self.assertEqual(["这就出发。", OLD[SHARED], OLD[BEFORE], OLD[SHARED]],
                         [commands[i]["parameters"][0] for i in (4, 6, 15, 17)])
        self.assertEqual([(True, "这就出发。"), (False, OLD[BEFORE])],
                         [(r["locked"], r["translation"]) for r in reopen(new).rows() if r["source"] == BEFORE])

    @staticmethod
    def _save_route_characters(old):
        import character_memory as cm
        from test_rm_upgrade_relay import OLD, SHARED
        book = cm.Book(old)
        rows = [r for r in old.rows() if r["source"] == SHARED]
        old.state["characters"] = {
            key: dict(id=key, source=r["speaker"], target=OLD[r["speaker"]], style="", forms="", auto=False,
                      label="", previous="", voices=[book.anchors[r["id"]]], mentions=[])
            for key, r in zip(("boat", "rail"), rows)
        }
        old.save()

    def test_changed_branch_loses_only_the_unverified_character_anchor(self):
        import rm_version_window as vw
        from test_rm_upgrade_relay import edition, hashes, reopen, route, SHARED, LOCKED, OLD

        root = self.src.parent
        old = edition(root, "old", route(False, target=11), OLD)
        old.set_translation(SHARED, LOCKED, scope="location", location=0)
        self._save_route_characters(old)
        old.apply()
        new = edition(root, "new", route(False, target=33), OLD)
        shutil.copyfile(new.source_data / "Map001.json", old.source_data / "Map001.json")
        before = hashes(root)
        records, stamp = vw.preview(new, old.work)
        self.assertEqual({"boat": "character_review", "rail": "characters"},
                         {key: group for group, key, _ in records if key in ("boat", "rail")})
        with self.assertRaises(ValueError):
            new.accept_inheritance(old.work, [], character_ids=["boat"], expected=stamp)
        self.assertEqual(before, hashes(root))
        new.accept_inheritance(old.work, [], character_ids=["rail"], expected=stamp)
        self.assertEqual(["rail"], list(reopen(new).state["characters"]))

    def test_saved_branch_can_follow_a_unique_move_after_the_original_is_replaced(self):
        import rm_version_window as vw
        from test_rm_upgrade_relay import edition, hashes, reopen, route, SHARED, LOCKED, OLD, NEW_BASE

        def scene(moved):
            commands = route(moved)
            for command in commands:
                if command["code"] == 101:
                    command["parameters"][0] = "Station"
            return commands

        root = self.src.parent
        old = edition(root, "old", scene(False), OLD)
        old.set_translation(SHARED, LOCKED, scope="location", location=1)
        old.apply()
        original = next(iter(old.state["overrides"].values()))["dialogue_context"]
        new = edition(root, "new", scene(True), {SHARED: NEW_BASE})
        # The original directory now contains the updated map. Both old offsets
        # point into different commands, but the actual branch is unchanged.
        shutil.copyfile(new.source_data / "Map001.json", old.source_data / "Map001.json")
        prior = hashes(old.work), hashes(old.source), hashes(old.dest)
        records, stamp = vw.preview(new, old.work)
        self.assertEqual(["moved"], [g for g, s, _ in records if s == SHARED])
        new.accept_inheritance(old.work, [SHARED], expected=stamp)
        new = reopen(new)
        self.assertEqual(original, next(iter(new.state["overrides"].values()))["dialogue_context"])
        self.assertEqual([(NEW_BASE, False), (LOCKED, True)],
                         [(r["translation"], r["locked"]) for r in new.rows() if r["source"] == SHARED])
        new.apply()
        commands = json.loads((new.dest_data / "Map001.json").read_bytes())["events"][1]["pages"][0]["list"]
        self.assertEqual([NEW_BASE, LOCKED], [c["parameters"][0] for c in commands
                                               if c["code"] == 401 and c["parameters"][0] in (NEW_BASE, LOCKED)])
        self.assertEqual(prior, (hashes(old.work), hashes(old.source), hashes(old.dest)))

    def test_stale_neighbor_cannot_veto_a_verified_move_or_supply_a_voice_anchor(self):
        from test_rm_upgrade_relay import CAPTAIN, CONDUCTOR
        for speaker, same_voice in ((CONDUCTOR, False), (CAPTAIN, False), (CONDUCTOR, True)):
            with self.subTest(portrait=speaker, same_voice=same_voice):
                self._check_mixed_portraits(speaker, same_voice)

    def _check_mixed_portraits(self, speaker, same_voice):
        import rm_version_window as vw
        from test_rm_upgrade_relay import edition, hashes, reopen, route, SHARED, LOCKED, OLD, NEW_BASE

        def scene(moved):
            commands = route(moved)
            for c in commands:
                if c["code"] == 101 and c["parameters"][4] == speaker:
                    c["parameters"][0] = "Station"
                if same_voice and c["code"] == 101:
                    c["parameters"][4] = speaker
            return commands

        root = self.src.parent / f"{speaker}-{same_voice}"
        old = edition(root, "old", scene(False), OLD)
        old.set_translation(SHARED, LOCKED, scope="location", location=1)
        self._save_route_characters(old)
        old.apply()
        new = edition(root, "new", scene(True), {SHARED: NEW_BASE})
        path = vw.source_work(old.dest)
        self.assertEqual({"boat", "rail"}, set(new.inheritance_candidates(path)["characters"]))
        shutil.copyfile(new.source_data / "Map001.json", old.source_data / "Map001.json")
        rerouted = scene(True)
        [c for c in rerouted if c["code"] == 201][1]["parameters"][1] = 55
        other = edition(root, "other", rerouted, {SHARED: NEW_BASE})
        self.assertIn(SHARED, other.inheritance_candidates(path)["review"])
        before = hashes(root)
        records, stamp = vw.preview(new, path)
        groups = {s: g for g, s, _ in records}
        self.assertEqual("moved", groups[SHARED])
        self.assertEqual(("character_review", "character_review"), (groups["boat"], groups["rail"]))
        with self.assertRaises(ValueError):
            new.accept_inheritance(path, [SHARED], character_ids=["boat"], expected=stamp)
        self.assertEqual(before, hashes(root))
        prior = hashes(old.work), hashes(old.source), hashes(old.dest)
        new.accept_inheritance(path, [SHARED], expected=stamp)
        new = reopen(new)
        self.assertEqual([(NEW_BASE, False), (LOCKED, True)],
                         [(r["translation"], r["locked"]) for r in new.rows() if r["source"] == SHARED])
        new.apply()
        commands = json.loads((new.dest_data / "Map001.json").read_bytes())["events"][1]["pages"][0]["list"]
        self.assertEqual([NEW_BASE, LOCKED], [commands[i]["parameters"][0] for i in (7, 18)])
        self.assertEqual([11, 12], [c["parameters"][1] for c in commands if c["code"] == 201])
        self.assertEqual(prior, (hashes(old.work), hashes(old.source), hashes(old.dest)))

    def test_another_message_at_the_same_portrait_cannot_prove_a_character_anchor(self):
        import rm_version_window as vw
        from test_rm_upgrade_relay import edition, hashes, reopen, CAPTAIN, CONDUCTOR, SHARED, LOCKED, OLD
        from test_story_review import cmd

        root = self.src.parent
        scene = [*speech(CAPTAIN, SHARED), cmd(108), *speech(CONDUCTOR, SHARED, face="Station"), cmd(0)]
        old = edition(root, "old", scene, OLD)
        old.set_translation(SHARED, LOCKED, scope="location", location=1)
        self._save_route_characters(old)
        old.apply()
        new = edition(root, "new", scene, OLD)
        for game in (old, new):
            path = game.source_data / "Map001.json"
            raw = path.read_bytes()
            for index, col in ((3, 4), (4, 0)):
                with self.subTest(game=game.source.name, command=index):
                    data = json.loads(raw)
                    data["events"][1]["pages"][0]["list"][index]["parameters"][col] = "別人"
                    self.put(path, data)
                    before = hashes(root)
                    current = reopen(new)
                    records, stamp = vw.preview(current, old.work)
                    groups = {s: g for g, s, _ in records}
                    self.assertEqual(("characters", "character_review"), (groups["boat"], groups["rail"]))
                    if game is new:
                        self.assertEqual("review", groups[SHARED])
                    with self.assertRaises(ValueError):
                        current.accept_inheritance(old.work, [], character_ids=["rail"], expected=stamp)
                    self.assertEqual(before, hashes(root))
            path.write_bytes(raw)

    def test_removing_a_hand_edited_line_does_not_move_it_to_its_unedited_twin(self):
        import rm_version_window as vw
        from test_rm_upgrade_relay import edition, hashes, reopen
        from test_story_review import cmd

        text = "いいです。"
        def scene(line):
            return speech("ユナ", "ここで待つ？") + speech("ユナ", line) + speech("ユナ", "そろそろ行こう。")

        root = self.src.parent
        tail = [cmd(108, ["second"])] + scene(text) + [cmd(0)]
        old = edition(root, "old", scene(text) + tail, {text: "好。"})
        old.set_translation(text, "我在这里等。", scope="location", location=0)
        old.apply()
        new = edition(root, "new", scene("もう行こう。") + tail, {text: "行。"})
        new.apply()
        before = hashes(root)
        records, token = vw.preview(new, old.work)
        self.assertEqual(["review"], [g for g, s, _ in records if s == text])
        with self.assertRaises(ValueError):
            new.accept_inheritance(old.work, [text], expected=token)
        self.assertEqual(before, hashes(root))
        self.assertEqual(["行。"], [r["translation"] for r in reopen(new).rows() if r["source"] == text])

    def test_replaced_original_cannot_reassign_a_saved_branch_to_the_same_new_target(self):
        import rm_version_window as vw
        from test_rm_upgrade_relay import edition, hashes, route, SHARED, LOCKED, OLD, NEW_BASE

        root = self.src.parent
        original = route(False)
        [c for c in original if c["code"] == 201][1]["parameters"][1] = 8
        old = edition(root, "old", original, OLD)
        old.set_translation(SHARED, LOCKED, scope="location", location=1)
        old.apply()
        for moved in (False, True):
            with self.subTest(moved=moved):
                new = edition(root, f"new-{moved}", route(moved), {SHARED: NEW_BASE})
                new.apply()
                # Both live maps now send the second speaker to 12. The hand edit was for 8.
                path = old.source_data / "Map001.json"
                data = json.loads(path.read_bytes())
                data["events"][1]["pages"][0]["list"] = route(False)
                self.put(path, data)
                before = hashes(root)
                records, stamp = vw.preview(new, vw.source_work(old.dest))
                self.assertEqual(["review"], [g for g, s, _ in records if s == SHARED])
                with self.assertRaises(ValueError):
                    new.accept_inheritance(old.work, [SHARED], expected=stamp)
                self.assertEqual(before, hashes(root))

    def test_legacy_transfer_needs_the_original_version_or_its_verified_copy(self):
        import rm_version_window as vw
        from test_rm_upgrade_relay import edition, hashes, route, SHARED, LOCKED, OLD, NEW_BASE

        root = self.src.parent
        old = edition(root, "old", route(False), OLD)
        old.set_translation(SHARED, LOCKED, scope="location", location=1)
        old.apply()
        record = json.loads(old.review_path.read_bytes())
        edit, = record["overrides"].values()
        edit.pop("dialogue_context")
        self.put(old.review_path, record)
        new = edition(root, "new", route(True), {SHARED: NEW_BASE})
        copy = old.dest_data / "Map001.json"
        prior = copy.read_bytes()
        copy.write_bytes(prior + b" ")
        # The original version was recorded and still matches.
        self.assertIn(SHARED, new.inheritance_candidates(old.work)["moved"])
        edit.pop("example_origin")
        self.put(old.review_path, record)
        copy.write_bytes(prior)
        records, stamp = vw.preview(new, old.work)
        self.assertEqual(["moved"], [g for g, s, _ in records if s == SHARED])
        # A verified backup at preview time is insufficient after an outside edit.
        copy.write_bytes(prior + b" ")
        before = hashes(root)
        with self.assertRaises(ValueError):
            new.accept_inheritance(old.work, [SHARED], expected=stamp)
        self.assertEqual(before, hashes(root))
        for case in ("external", "unrecorded", "rerouted"):
            with self.subTest(case=case):
                if case == "unrecorded":
                    copy.write_bytes(prior)
                    self.put(old.review_path, dict(record, dest_hashes={}))
                if case == "rerouted":
                    self.put(old.review_path, record)
                    path = old.source_data / "Map001.json"
                    data = json.loads(path.read_bytes())
                    [c for c in data["events"][1]["pages"][0]["list"] if c["code"] == 201][1]["parameters"][1] = 33
                    self.put(path, data)
                    new = edition(root, "rerouted", data["events"][1]["pages"][0]["list"], {SHARED: NEW_BASE})
                before = hashes(root)
                records, stamp = vw.preview(new, old.work)
                self.assertEqual(["review"], [g for g, s, _ in records if s == SHARED])
                with self.assertRaises(ValueError):
                    new.accept_inheritance(old.work, [SHARED], expected=stamp)
                self.assertEqual(before, hashes(root))

    def test_reextracted_twins_must_agree_on_speaker_and_original_not_just_chinese(self):
        import rm_embed
        import rm_version_window as vw
        from test_rm_upgrade_relay import edition, hashes, reopen
        from test_story_review import cmd

        text, other, manual = "いいです。", "分かった。", "我在这里等。"

        def scene(order):
            commands = []
            for letter in order:
                commands.extend(speech("リコ" if letter == "B" else "ユナ", other if letter == "C" else text))
                commands.append(cmd(108, ["note"]))
            return commands + [cmd(0)]

        for original, changed in (("AAB", "BAA"), ("BAA", "AAB"), ("AAC", "CAA"),
                                  ("CAA", "AAC"), ("AAB", "AAB"), ("AAA", "AAA")):
            for legacy in (False, True):
                with self.subTest(original=original, changed=changed, legacy=legacy):
                    base = self.src.parent / f"{original}-{changed}-{legacy}"
                    table = {text: "好。", other: "好。", "リコ": "莉可", "ユナ": "优娜"}
                    old = edition(base, "old", scene(original), table)
                    old.set_translation(text, manual, scope="location", location=int(original[0] != "C"))
                    old.apply()
                    if legacy:
                        state = json.loads(old.review_path.read_bytes())
                        edit, = state["overrides"].values()
                        edit.pop("dialogue_context")
                        edit.pop("example_origin")
                        self.put(old.review_path, state)
                    file = old.source_data / "Map001.json"
                    data = json.loads(file.read_bytes())
                    data["events"][1]["pages"][0]["list"] = scene(changed)
                    self.put(file, data)
                    _, locations = rm_embed.extract_game(old.source_data)
                    self.put(old.locations_path, dict(locations=locations))
                    new = edition(base, "new", scene(changed), table)
                    before = hashes(base)
                    current = reopen(old)
                    records, stamp = vw.preview(new, old.work)
                    groups = [g for g, s, _ in records if s == text]
                    if changed == original:
                        self.assertEqual(["safe"], groups)
                        current.apply()
                        data = json.loads((old.dest_data / file.name).read_bytes())
                        self.assertEqual(["好。", manual, "好。"], [c["parameters"][0] for c in
                                         data["events"][1]["pages"][0]["list"] if c["code"] == 401])
                        continue
                    self.assertEqual(["review"], groups)
                    self.assertFalse(current.state["overrides"])
                    self.assertEqual([manual], [e["translation"] for e in current.state["unmatched"].values()])
                    with self.assertRaises(ValueError):
                        new.accept_inheritance(old.work, [text], expected=stamp)
                    with self.assertRaises(ValueError):
                        current.apply()
                    self.assertEqual(before, hashes(base))

    def test_editor_draft_is_not_proof_of_the_names_or_words_already_in_a_legacy_copy(self):
        import rm_embed
        from test_rm_upgrade_relay import edition, hashes, reopen
        from test_story_review import cmd
        text, name = "いいです。", "ユナ"
        scene = [*speech(name, text), cmd(108), *speech(name, text), cmd(0)]
        for mode in ("name", "twice", "line", "undo", "applied", "moved"):
            with self.subTest(mode=mode):
                old = edition(self.src.parent, mode, scene, {name: "优娜", text: "好。"})
                old.keep_here(text)
                if mode == "undo":
                    old.set_translation(name, "尤娜", scope="location", location=1)
                old.apply()
                record = json.loads(old.review_path.read_bytes())
                edit = next(e for e in record["overrides"].values() if e["source"] == text)
                for field in ("dialogue_context", "dialogue_revision"):
                    edit.pop(field)
                self.put(old.review_path, record)
                before = hashes(old.work)
                old = reopen(old)
                self.assertEqual(before, hashes(old.work))
                if mode == "undo":
                    old.revert(name, scope="location", location=1)
                elif mode == "line":
                    old.set_translation(text, "在这里等。", scope="location", location=1)
                else:
                    old.set_translation(name, "尤娜", scope="location", location=1)
                    if mode == "twice":
                        old.set_translation(name, "由娜", scope="location", location=1)
                    if mode == "applied":
                        old.apply()
                if mode == "moved":
                    path = old.source_data / "Map001.json"
                    data = json.loads(path.read_bytes())
                    data["events"][1]["pages"][0]["list"] = [*speech("リコ", text), cmd(108), *scene]
                    self.put(path, data)
                    _, locations = rm_embed.extract_game(old.source_data)
                    self.put(old.locations_path, dict(locations=locations))
                    before = hashes(old.dest)
                    with self.assertRaises(ValueError):
                        reopen(old).apply()
                    self.assertEqual(before, hashes(old.dest))
                    continue
                reopen(old).apply()
                lines = json.loads((old.dest_data / "Map001.json").read_bytes())["events"][1]["pages"][0]["list"]
                self.assertEqual([text, "在这里等。" if mode == "line" else "好。"],
                                 [c["parameters"][0] for c in lines if c["code"] == 401])
                label = {"line": "优娜", "undo": "优娜", "twice": "由娜"}.get(mode, "尤娜")
                self.assertEqual(["优娜", label], [c["parameters"][4] for c in lines if c["code"] == 101])

    def test_pending_legacy_name_before_upgrade_can_use_its_original_map(self):
        import rm_embed
        from test_rm_upgrade_relay import edition, hashes, reopen
        from test_story_review import cmd
        text, name = "いいです。", "ユナ"
        scene = [*speech(name, text), cmd(108), *speech(name, text), cmd(0)]
        table = {text: "好。", name: "优娜"}
        for mode in ("original", "translated", "undo", "changed", "no-proof"):
            with self.subTest(mode=mode):
                old = edition(self.src.parent, mode, scene, table)
                if mode in ("translated", "no-proof"):
                    rm_embed.inject_game(old.dest_data, table)
                    old.refresh_destination_baseline()
                old.keep_here(text)
                if mode in ("undo", "no-proof"):
                    old.set_translation(name, "尤娜", scope="location", location=1)
                old.apply()
                if mode in ("undo", "no-proof"):
                    old.revert(name, scope="location", location=1)
                else:
                    old.set_translation(name, "尤娜", scope="location", location=1)
                record = json.loads(old.review_path.read_bytes())
                for edit in record["overrides"].values():
                    edit.pop("dialogue_context", None)
                    edit.pop("dialogue_revision", None)
                record.pop("legacy_dialogue_revisions", None)
                self.put(old.review_path, record)
                if mode == "changed":
                    path = old.source_data / "Map001.json"
                    data = json.loads(path.read_bytes())
                    data["events"][1]["pages"][0]["list"] = [*speech("リコ", text), cmd(108), *scene]
                    self.put(path, data)
                    _, locations = rm_embed.extract_game(old.source_data)
                    self.put(old.locations_path, dict(locations=locations))
                before = hashes(old.dest)
                current = reopen(old)
                if mode in ("changed", "no-proof"):
                    with self.assertRaises(ValueError):
                        current.apply()
                    self.assertEqual(before, hashes(old.dest))
                    continue
                current.apply()
                data = json.loads((current.dest_data / "Map001.json").read_bytes())
                lines = data["events"][1]["pages"][0]["list"]
                self.assertEqual(["优娜", "优娜" if mode == "undo" else "尤娜"],
                                 [c["parameters"][4] for c in lines if c["code"] == 101])
                self.assertEqual([text, "好。"], [c["parameters"][0] for c in lines if c["code"] == 401])

    def test_keep_one_twin_revert_the_other_and_reopen_before_writing(self):
        from test_story_review import cmd
        text = "いいです。"
        scene = [*speech("ユナ", text), cmd(108), *speech("ユナ", text)]
        game = self.game([scene], {text: "好。"})
        game.keep_here(text, location=0)
        game.set_translation(text, "我等你。", scope="location", location=1)
        game.apply()
        game.revert(text, scope="location", location=1)
        current = rr.load(self.src, self.dest, self.work)
        current.apply()
        data = json.loads((game.dest_data / "Map001.json").read_bytes())
        self.assertEqual([text, "好。"], [c["parameters"][0] for c in
                         data["events"][1]["pages"][0]["list"] if c["code"] == 401])

    def test_prior_copy_uses_the_actual_character_term_before_a_renumbered_twin(self):
        import rm_embed
        import position_translation
        from test_story_review import cmd
        text, intro = "いいです。", "この先は気を付けて。"
        scene = [*speech("ユナ", intro), cmd(108), *speech("ユナ", text), cmd(108), *speech("ユナ", text)]
        old = self.game([scene], {text: "好。", intro: "往前小心。"})
        key = position_translation.game_key(intro, old.locations[intro][0])
        old.state["initial_context"] = {key: dict(base="往前小心。", translation="前头慢点。", origin="context_term")}
        old.save()
        old.set_translation(text, "我在这里等。", scope="location", location=1)
        old.apply()
        record = json.loads(old.review_path.read_bytes())
        edit, = record["overrides"].values()
        edit.pop("dialogue_context")
        self.put(old.review_path, record)
        self.put(old.source_data / "Map000.json", dict(events=[None, dict(id=1, pages=[
            dict(list=speech("レン", text) + [cmd(0)])])]))
        _, locations = rm_embed.extract_game(old.source_data)
        self.put(old.locations_path, dict(locations=locations))
        current = rr.load(self.src, self.dest, self.work)
        current.apply()
        data = json.loads((current.dest_data / "Map001.json").read_bytes())
        self.assertEqual(["前头慢点。", "好。", "我在这里等。"], [c["parameters"][0] for c in
                         data["events"][1]["pages"][0]["list"] if c["code"] == 401])

    def test_reconfirming_an_older_extraction_can_recover_only_the_proven_portrait(self):
        import rm_version_window as vw
        from test_rm_upgrade_relay import edition, hashes, reopen, OLD, LOCKED, SHARED, NEW_BASE, route, CONDUCTOR
        from test_story_review import cmd

        def scene(face, shift=0):
            commands = route(False)
            for c in commands:
                if c["code"] == 101 and c["parameters"][4] == CONDUCTOR:
                    c["parameters"][0] = face
            commands[3:3] = [cmd(108, ["note"], 1) for _ in range(shift)]
            return commands

        root = self.src.parent
        old = edition(root, "old", scene("Station"), OLD)
        data = json.loads(old.locations_path.read_bytes())
        for rows in data["locations"].values():
            for loc in rows:
                loc.pop("face", None)
        self.put(old.locations_path, data)
        old = reopen(old)
        old.set_translation(SHARED, LOCKED, scope="location", location=1)
        old.apply()
        originals = hashes(old.work), hashes(old.source), hashes(old.dest)
        for face, shift, expected in (("Other", 0, "review"), ("", 2, "review"),
                                      ("Station", 0, "safe"), ("Station", 2, "moved")):
            with self.subTest(face=face, shift=shift):
                new = edition(root, f"new-{face}-{shift}", scene(face, shift), {SHARED: NEW_BASE})
                before = hashes(root)
                records, stamp = vw.preview(new, old.work)
                self.assertEqual([expected], [g for g, s, _ in records if s == SHARED])
                if expected == "review":
                    with self.assertRaises(ValueError):
                        new.accept_inheritance(old.work, [SHARED], expected=stamp)
                    self.assertEqual(before, hashes(root))
                    continue
                new.accept_inheritance(old.work, [SHARED], expected=stamp)
                reopen(new).apply()
                output = json.loads((new.dest_data / "Map001.json").read_bytes())
                lines = output["events"][1]["pages"][0]["list"]
                self.assertEqual([NEW_BASE, LOCKED], [lines[i + shift]["parameters"][0] for i in (6, 17)])
                self.assertEqual(originals, (hashes(old.work), hashes(old.source), hashes(old.dest)))

    def test_old_empty_portrait_does_not_borrow_the_face_now_at_its_offset(self):
        import rm_version_window as vw
        from test_rm_upgrade_relay import edition, hashes, reopen, route, SHARED, LOCKED, OLD, NEW_BASE, CAPTAIN, BEFORE
        from test_story_review import cmd

        def scene(added):
            commands = route(False)
            for i, c in enumerate(commands):
                if c["code"] == 101 and (c["parameters"][4] == CAPTAIN or commands[i + 1]["parameters"][0] == BEFORE):
                    c["parameters"][0] = "Station"
            commands[3:3] = [cmd(108, ["note"], 1) for _ in range(added)]
            return commands

        for added in (1, 2):
            with self.subTest(added=added):
                root = self.src.parent / f"shift-{added}"
                old = edition(root, "old", scene(0), OLD)
                old.set_translation(SHARED, LOCKED, scope="location", location=1)
                old.apply()
                new = edition(root, "new", scene(added), {SHARED: NEW_BASE})
                shutil.copyfile(new.source_data / "Map001.json", old.source_data / "Map001.json")
                before = hashes(root)
                records, stamp = vw.preview(new, old.work)
                self.assertEqual(["moved"], [g for g, s, _ in records if s == SHARED])
                self.assertEqual(before, hashes(root))
                new.accept_inheritance(old.work, [SHARED], expected=stamp)
                reopen(new).apply()
                data = json.loads((new.dest_data / "Map001.json").read_bytes())
                lines = data["events"][1]["pages"][0]["list"]
                self.assertEqual([NEW_BASE, LOCKED], [lines[i + added]["parameters"][0] for i in (6, 17)])

    def test_reextract_cannot_reassign_the_second_edit_to_a_twin_at_its_old_offset(self):
        import rm_embed
        import rm_version_window as vw
        from test_rm_upgrade_relay import edition, hashes, reopen
        from test_story_review import cmd

        text, manual = "いいです。", "我在这里等。"
        root = self.src.parent
        scene = [*speech("ユナ", text), cmd(108, ["note"]), *speech("ユナ", text), cmd(0)]
        old = edition(root, "old", scene, {text: "好。"})
        old.set_translation(text, manual, scope="location", location=1)
        old.apply()
        original = old.review_path.read_bytes()
        src = old.source_data / "Map001.json"
        data = json.loads(src.read_bytes())
        scene[2]["parameters"][0] = "edited"
        intro = [cmd(108, [str(i)]) for i in range(3)]
        changes = {"note": scene, "offset": intro + scene,
                   "heading": speech("ユナ", "出発だ。") + [cmd(108, ["new"])] + scene,
                   "added": scene[:3] + scene, "removed": intro + scene[:2] + [cmd(0)]}
        for legacy in (True, False):
            record = json.loads(original)
            if legacy:
                edit, = record["overrides"].values()
                edit.pop("dialogue_context")
                edit.pop("example_origin")
            self.put(old.review_path, record)
            for case, commands in changes.items():
                with self.subTest(legacy=legacy, case=case):
                    data["events"][1]["pages"][0]["list"] = commands
                    self.put(src, data)
                    _, locations = rm_embed.extract_game(old.source_data)
                    self.put(old.locations_path, dict(locations=locations))
                    new = edition(root, f"new-{legacy}-{case}", commands, {text: "可以。"})
                    before = hashes(root)
                    current = reopen(old)
                    records, token = vw.preview(new, old.work)
                    if case == "note":
                        self.assertEqual(["safe"], [g for g, s, _ in records if s == text])
                        self.assertEqual([("好。", False), (manual, True)],
                                         [(r["translation"], r["locked"]) for r in current.rows() if r["source"] == text])
                        continue
                    self.assertIn(3, [r["index"] for r in locations[text]])
                    self.assertEqual(["review"], [g for g, s, _ in records if s == text])
                    self.assertFalse(current.state["overrides"])
                    self.assertEqual([manual], [e["translation"] for e in current.state["unmatched"].values()])
                    with self.assertRaises(ValueError):
                        new.accept_inheritance(old.work, [text], expected=token)
                    with self.assertRaises(ValueError):
                        current.apply()
                    self.assertEqual(before, hashes(root))

    def test_an_earlier_map_renumbers_the_edit_but_the_paginated_copy_still_proves_it(self):
        import rm_embed
        from test_story_review import cmd

        text, intro = "いいです。", "この先は気を付けて。"
        scene = [*speech("ユナ", intro), cmd(108), *speech("ユナ", text), cmd(108), *speech("ユナ", text)]
        old = self.game([scene], {text: "好。", intro: "务必\n留心\n前方\n别\n摔倒。"})
        old.set_translation(text, "我在这里等。", scope="location", location=1)
        old.apply()
        self.put(old.source_data / "Map000.json", dict(events=[None, dict(id=1, pages=[
            dict(list=speech("レン", text) + [cmd(0)])])]))
        _, locations = rm_embed.extract_game(old.source_data)
        self.put(old.locations_path, dict(locations=locations))
        rr.load(self.src, self.dest, self.work).apply()
        again = rr.load(self.src, self.dest, self.work)
        self.assertEqual([False, False, True], [r["locked"] for r in again.rows() if r["source"] == text])
        commands = json.loads((again.dest_data / "Map001.json").read_bytes())["events"][1]["pages"][0]["list"]
        self.assertEqual(["好。", "我在这里等。"], [c["parameters"][0] for c in commands if c["code"] == 401][-2:])

    def test_legacy_first_branch_ignores_notes_and_the_next_choice_label(self):
        from test_story_review import cmd

        text = "いいです。"
        seq = [cmd(102, [["はい", "いいえ"], -1, 0, 2, 0]), cmd(402, [0, "はい"]),
               cmd(108, ["old"], 1), cmd(408, ["more"], 1), *speech("レン", text, 1, "Child"),
               cmd(201, [0, 11, 1, 2, 2, 0], 1), cmd(0, [], 1),
               cmd(402, [1, "いいえ"]), *speech("ユナ", text, 1, "Shop"), cmd(0, [], 1), cmd(404)]
        state = self.game([seq], {text: "好。"})
        state.set_translation(text, "我去。", scope="location")
        state.apply()
        record = json.loads(state.review_path.read_bytes())
        edit, = record["overrides"].values()
        edit.pop("dialogue_context")
        edit.pop("example_origin")
        self.put(state.review_path, record)
        src = state.source_data / "Map001.json"
        dst = state.dest_data / "Map001.json"
        original, generated = src.read_bytes(), dst.read_bytes()
        for index in (2, 3, 8):
            with self.subTest(command=seq[index]["code"]):
                self.put(state.review_path, record)
                dst.write_bytes(generated)
                data = json.loads(original)
                commands = data["events"][1]["pages"][0]["list"]
                if index == 8:
                    commands[0]["parameters"][0][1] = commands[index]["parameters"][1] = "明日"
                else:
                    commands[index]["parameters"][0] = "edited"
                self.put(src, data)
                current = rr.load(self.src, self.dest, self.work)
                self.assertEqual(["我去。", "好。"], [r["translation"] for r in current.rows() if r["source"] == text])
                current.check_dialogue_edits()
                current.apply()
                result = json.loads(dst.read_bytes())["events"][1]["pages"][0]["list"]
                self.assertEqual(["我去。", "好。"], [c["parameters"][0] for c in result if c["code"] == 401])
                self.assertEqual(commands[index], result[index])
                reopened = rr.load(self.src, self.dest, self.work)
                self.assertEqual([True, False], [r["locked"] for r in reopened.rows() if r["source"] == text])

    def test_legacy_hand_edit_survives_wrapping_and_sibling_changes_only(self):
        from test_story_review import cmd
        text = "いいです。"
        long_text = "ここから北へ進んでください。"
        seq = [cmd(102, [["はい", "いいえ"], -1, 0, 2, 0]),
               cmd(402, [0, "はい"]), *speech("レン", long_text, 1, face="Child"),
               cmd(201, [0, 11, 1, 2, 2, 0], 1), cmd(0, [], 1),
               cmd(402, [1, "いいえ"]), *speech("ユナ", text, 1, face="Shop"),
               cmd(201, [0, 8, 1, 2, 2, 0], 1), cmd(0, [], 1), cmd(404)]
        state = self.game([seq], {text: "行。", long_text: "如果\n从这里\n出发\n请向北\n走。"})
        state.set_translation(text, "不用了。", scope="location")
        state.apply()
        src, dst = state.source_data / "Map001.json", state.dest_data / "Map001.json"
        raw, prior = src.read_bytes(), dst.read_bytes()
        self.assertEqual(3, sum(c["code"] == 101 for c in json.loads(prior)["events"][1]["pages"][0]["list"]))
        loc = json.loads(state.locations_path.read_bytes())
        loc["locations"][text][0].pop("face")
        self.put(state.locations_path, loc)
        record = json.loads(state.review_path.read_bytes())
        edit, = record["overrides"].values()
        edit.pop("dialogue_context", None)
        edit.pop("example_origin", None)
        self.put(state.review_path, record)
        for index, slot, replacement in [(9, 1, 12), (7, 0, "Other"), (7, 4, "")]:
            with self.subTest(index=index, slot=slot):
                current = json.loads(raw)
                current["events"][1]["pages"][0]["list"][index]["parameters"][slot] = replacement
                self.put(src, current)
                with self.assertRaises(ValueError):
                    rr.load(self.src, self.dest, self.work).apply()
                self.assertEqual(prior, dst.read_bytes())
        current = json.loads(raw)
        current["events"][1]["pages"][0]["list"][4]["parameters"][1] = 19
        self.put(src, current)
        reopened = rr.load(self.src, self.dest, self.work)
        reopened.apply()
        result = json.loads(dst.read_bytes())["events"][1]["pages"][0]["list"]
        self.assertEqual([19, 8], [c["parameters"][1] for c in result if c["code"] == 201])
        self.assertEqual("不用了。", [c["parameters"][0] for c in result if c["code"] == 401][-1])

    def test_new_extraction_after_name_change_needs_a_fresh_decision(self):
        import rm_embed
        text = "いいです。"
        state = self.game([speech("レン", text), speech("ユナ", text)], {text: "行。"})
        state.set_translation(text, "不用了。", scope="location", location=1)
        state.apply()
        src, dst = state.source_data / "Map001.json", state.dest_data / "Map001.json"
        raw, prior = json.loads(src.read_bytes()), dst.read_bytes()
        raw["events"][2]["pages"][0]["list"][0]["parameters"][4] = "レン"
        self.put(src, raw)
        _, locations = rm_embed.extract_game(state.source_data)
        self.put(state.locations_path, dict(locations=locations))
        reopened = rr.load(self.src, self.dest, self.work)
        self.assertFalse(reopened.state["overrides"])
        with self.assertRaises(ValueError):
            reopened.apply()
        self.assertEqual(prior, dst.read_bytes())
        reopened.set_translation(text, "可以。", scope="location", location=1)
        rr.load(self.src, self.dest, self.work).apply()
        result = json.loads(dst.read_bytes())["events"]
        self.assertEqual(["行。", "可以。"], [e["pages"][0]["list"][1]["parameters"][0] for e in result[1:]])
        accepted = rr.load(self.src, self.dest, self.work)
        accepted.revert(text, scope="location", location=1)
        rr.load(self.src, self.dest, self.work).apply()
        result = json.loads(dst.read_bytes())["events"]
        self.assertEqual(["行。", "行。"], [e["pages"][0]["list"][1]["parameters"][0] for e in result[1:]])

    def test_reopened_hand_edit_cannot_move_with_a_replaced_speaker_face_or_branch(self):
        from test_story_review import cmd
        text = "いいです。"
        def scene(name, face, destination):
            return [cmd(102, [["はい","いいえ"], -1,0,2,0]), cmd(402, [0,"はい"]),
                    cmd(201, [0,destination,1,2,2,0], 1), *speech(name, text, 1, face=face),
                    cmd(0, [], 1), cmd(402, [1,"いいえ"]), cmd(0, [], 1), cmd(404)]
        state = self.game([scene("レン", "Child", 11), scene("ユナ", "Shop", 8),
                           scene("", "", 15)], {text:"行。"})
        state.set_translation(text, "不用了。", scope="location", location=1)
        state.set_translation(text, "好吧。", scope="location", location=2)
        state.apply()
        src = state.source_data / "Map001.json"
        copy = state.dest_data / "Map001.json"
        raw, prior = src.read_bytes(), copy.read_bytes()
        def load():
            return rr.load(self.src, self.dest, self.work)
        for who, name, face, destination in [(2, "", "Shop", 8), (2, "ユナ", "Child", 8),
                                              (2, "ユナ", "Shop", 12), (3, "レン", "", 15),
                                              (3, "", "Child", 15)]:
            with self.subTest(who=who, name=name, face=face, destination=destination):
                data = json.loads(raw)
                data["events"][who]["pages"][0]["list"] = scene(name, face, destination) + [cmd(0)]
                self.put(src, data)
                before = src.read_bytes(), state.review_path.read_bytes()
                backups = set((self.work / "正文复核备份").iterdir())
                with self.assertRaises(ValueError):
                    load().apply()
                self.assertEqual(before, (src.read_bytes(), state.review_path.read_bytes()))
                self.assertEqual(backups, set((self.work / "正文复核备份").iterdir()))
                self.assertEqual(prior, copy.read_bytes())
        # Editing a different event should not detach either override.
        data = json.loads(raw)
        data["events"][1]["pages"][0]["list"][2]["parameters"][1] = 19
        self.put(src, data)
        load().apply()
        events = json.loads(copy.read_bytes())["events"]
        self.assertEqual(["行。","不用了。","好吧。"],
                         [e["pages"][0]["list"][4]["parameters"][0] for e in events[1:]])

    def test_one_save_choice_cannot_replace_the_menu_choice_with_an_old_machine_default(self):
        import rm_version_window as vw
        cur,old=self.both()
        source="はい"
        self.put(old.translation_path,{**old.translations,source:"是"})
        old=rr.load(old.source,old.dest,old.work)
        old.set_translation(source,"存档",scope="location",location=0)
        records,stamp=vw.preview(cur,old.work)
        row,=[entry for group,key,entry in records if key==source]
        self.assertIn("单处",row[2])
        cur.accept_inheritance(old.work,[source],expected=stamp)
        cur=rr.load(self.src,self.dest,self.work)
        self.assertEqual(["存档","打开菜单"],[r["translation"] for r in cur.rows() if r["source"]==source])
        self.assertEqual("打开菜单",cur.translations[source])
        self.assertNotIn(source,cur.state["global_previous"])
        self.assertIn(source,cur.inheritance_candidates(old.work)["protected"])
        cur.apply()
        events=json.loads((cur.dest_data/"Map001.json").read_text("utf-8-sig"))["events"]
        for idx,value in [(3,"存档"),(4,"打开菜单")]:
            seq=events[idx]["pages"][0]["list"]
            self.assertEqual([value],[c["parameters"][0][0] for c in seq if c["code"]==102])
            # 102 contains the shown labels. The branch index, metadata and
            # commands following it (402 → 352 / 351) must stay byte-equivalent.
            original=json.loads((cur.source_data/"Map001.json").read_text("utf-8-sig"))["events"]
            branches=lambda cmds:cmds[next(i for i,c in enumerate(cmds) if c["code"]==402):]
            self.assertEqual(branches(original[idx]["pages"][0]["list"]),branches(seq))
            self.assertEqual(352 if idx==3 else 351,branches(seq)[1]["code"])
        cur.undo_inheritance()
        cur.apply()
        self.assertEqual(["打开菜单"]*2,[r["translation"] for r in cur.rows() if r["source"]==source])

    def test_the_default_list_separates_unconfirmed_and_automatic_text_from_human_choices(self):
        import rm_version_window as vw
        cur,old=self.both()
        first,second="北へ進んでください。","この店は安くない。"
        old.set_translation(first,"请往北走。",scope="location")
        auto=next(iter(old.state["overrides"].values()))
        auto.update(automatic=True,remember=False)
        old.save()
        old.set_translation(second,"这里不便宜。")
        records,stamp=vw.preview(cur,old.work)
        self.assertEqual([second],[s for group,s,_ in records if group in vw.CANDIDATES])
        self.assertTrue(any(group=="common" and s=="はい" for group,s,_ in records))
        self.assertTrue(any(group=="review" and s==first for group,s,_ in records))
        with self.assertRaises(ValueError):
            cur.accept_inheritance(old.work,[first],expected=stamp)
        cur.accept_inheritance(old.work,[second],expected=stamp)
        self.assertEqual("这里不便宜。",cur.translations[second])
        self.assertIn(second,cur.state["global_locks"])

    def test_local_and_explicit_global_scope_are_both_visible(self):
        import rm_version_window as vw
        cur,old=self.both()
        old.set_translation("はい","同意")
        old.set_translation("はい","存档",scope="location")
        records,stamp=vw.preview(cur,old.work)
        value,=[row[2] for group,s,row in records if s=="はい"]
        self.assertIn("同意",value)
        self.assertIn("存档",value)
        cur.accept_inheritance(old.work,["はい"],expected=stamp)
        self.assertEqual(["存档","同意"],[r["translation"] for r in cur.rows() if r["source"]=="はい"])

    def test_partial_or_duplicate_old_local_evidence_is_not_an_applicable_batch(self):
        cur,old=self.both()
        old.set_translation("はい","存档",scope="location",location=0)
        old.set_translation("はい","菜单",scope="location",location=1)
        rows=list(old.state["overrides"].values())
        for evidence in (dict(rows[1]["evidence"],index=994),rows[0]["evidence"]):
            rows[1]["evidence"]=evidence
            old.save()
            self.assertIn("はい",cur.inheritance_candidates(old.work)["review"])
            with self.assertRaises(ValueError):cur.accept_inheritance(old.work,["はい"])
            self.assertEqual({},cur.state["overrides"])

    def test_interrupted_text_transfer_restores_pair_but_preserves_foreign_write(self):
        import rm_version_bridge as bridge
        import story_changes as sc
        cur,old=self.both()
        src="この店は安くない。"
        old.set_translation(src,"这里不便宜。")
        before=cur.translation_path.read_bytes()
        actual=sc._put
        def crash(path,data,expected):
            if path==cur.review_path:raise KeyboardInterrupt()
            actual(path,data,expected)
        with patch.object(sc,"_put",side_effect=crash),self.assertRaises(KeyboardInterrupt):
            cur.accept_inheritance(old.work,[src])
        self.assertNotEqual(before,cur.translation_path.read_bytes())
        self.assertTrue((cur.work/bridge.PENDING).exists())
        cur=rr.load(cur.source,cur.dest,cur.work)
        self.assertEqual(before,cur.translation_path.read_bytes())
        with patch.object(sc,"_put",side_effect=crash),self.assertRaises(KeyboardInterrupt):
            cur.accept_inheritance(old.work,[src])
        cur.translation_path.write_text('{"手工":"不要覆盖"}',"utf8")
        with self.assertRaisesRegex(ValueError,"新修改"):rr.load(cur.source,cur.dest,cur.work)
        self.assertEqual('{"手工":"不要覆盖"}',cur.translation_path.read_text("utf8"))

    def both(self,face=""):
        if face:
            current=self.game([speech("ユナ","右を見て。",face=face)+speech("ユナ","ここだよ。",face=face)],
                              {"右を見て。":"看右边。","ここだよ。":"这边呀。"})
        else:
            current=self.base()
        root=self.src.parent
        src=root/"older"
        dest=self.dest.parent/"older-cn"
        work=dest.parent/"work"/dest.name
        shutil.copytree(self.src,src)
        shutil.copytree(self.dest,dest)
        shutil.copytree(self.work,work)
        (work/"source.txt").write_text(str(src),"utf8")
        (dest/"来源.txt").write_text(str(src),"utf8")
        record=json.loads((work/"正文复核.json").read_text("utf8"))
        record.update(source=str(src),dest=str(dest))
        self.put(work/"正文复核.json",record)
        return current,rr.load(src,dest,work)

    def test_manual_sample_and_opt_out_follow_the_confirmed_move(self):
        cur,old=self.both()
        first,second="北へ進んでください。","この店は安くない。"
        old.set_translation(first,"请向北方前进。",scope="location",note="说话人是向导")
        old.set_translation(second,"这家店并不便宜。")
        old.forget_example(next(r["id"] for r in old.rows() if r["source"]==second))
        cur.accept_inheritance(old.work,[first,second])
        cur=rr.load(self.src,self.dest,self.work)
        self.assertEqual([first],[r["source"] for r in cur.memory_records()])
        self.assertEqual("说话人是向导",cur.memory_records()[0]["note"])
        self.assertIn(second,cur.state["forgotten_global"])
        cur.undo_inheritance()
        self.assertFalse(cur.memory_records())
        self.assertNotIn(second,cur.state.get("forgotten_global",[]))

    def test_later_unrelated_edits_survive_undo_and_related_edits_block_undo(self):
        cur,old=self.both()
        src="北へ進んでください。"
        old.set_translation(src,"请往北走。",scope="location")
        cur.accept_inheritance(old.work,[src])
        cur.set_translation("この店は安くない。","这儿不便宜。",scope="location")
        cur.set_translation("セーブしますか？","确定存档吗？")
        cur.undo_inheritance()
        cur=rr.load(self.src,self.dest,self.work)
        self.assertEqual([r["translation"] for r in cur.rows() if r["source"]=="この店は安くない。"],["这儿不便宜。"])
        self.assertIn("セーブしますか？",cur.state["global_locks"])
        cur.accept_inheritance(old.work,[src])
        cur.set_translation(src,"改过的方向。",scope="location")
        with self.assertRaisesRegex(ValueError,"后续|另行|新修改"):
            cur.undo_inheritance()
        self.assertEqual([r["translation"] for r in cur.rows() if r["source"]==src],["改过的方向。"])

    def test_changed_previous_record_cannot_be_accepted_from_cached_list(self):
        import rm_version_window as vw
        cur,old=self.both()
        src="北へ進んでください。"
        _,stamp=vw.preview(cur,old.work)
        old.set_translation(src,"地名改了。",scope="location")
        with self.assertRaisesRegex(ValueError,"变化|重新"):
            cur.accept_inheritance(old.work,[src],expected=stamp)
        self.assertNotIn(src,cur.state["global_previous"])
        _,stamp=vw.preview(cur,old.work)
        cur.accept_inheritance(old.work,[src],expected=stamp)
        self.assertNotIn(src,cur.state["global_previous"])
        self.assertEqual(["地名改了。"],[v["translation"] for v in cur.state["overrides"].values() if v["source"]==src])

    def test_user_glossary_overrides_legacy_translation(self):
        cur,old=self.both()
        src="北へ進んでください。"
        old.set_translation(src,"向北前进。",scope="location")
        with patch.dict(os.environ,HANHUA_GLOSSARY="北=北侧"):
            self.assertNotIn(src,cur.inheritance_candidates(old.work)["safe"])
            with self.assertRaises(ValueError):cur.accept_inheritance(old.work,[src])
        self.assertNotIn(src,cur.state["global_previous"])

    def test_face_changes_prevent_manual_reuse_and_same_face_preserves_anchors(self):
        import character_memory as cm
        cur,old=self.both("ActorOld")
        src="右を見て。"
        row=next(r for r in old.rows() if r["source"]==src)
        stamp=cm.Book(old).anchors[row["id"]]
        old.state["characters"]={"u":dict(id="u",source="ユナ",target="尤娜",style="郑重",forms="",auto=False,
                                            label="",previous="",voices=[stamp],mentions=[])}
        old.save()
        self.assertIn("u",cur.inheritance_candidates(old.work)["characters"])
        before=json.loads((old.work/"locations.json").read_text("utf8"))
        before["locations"][src][0].pop("face")
        self.put(old.work/"locations.json",before)
        plan=cur.inheritance_candidates(old.work)
        self.assertIn("u",plan["characters"])
        self.assertIn(src,plan["safe"])
        self.assertNotIn("face",json.loads((old.work/"locations.json").read_text("utf8"))["locations"][src][0])
        before["locations"][src][0]["face"]=["Other",2]
        self.put(old.work/"locations.json",before)
        plan=cur.inheritance_candidates(old.work)
        self.assertNotIn(src,plan["safe"])
        self.assertNotIn("u",plan["characters"])

    def test_older_extraction_without_portraits_uses_live_original_in_prefill(self):
        from rm_version_prefill import prefill
        cur,old=self.both("ActorA")
        src="右を見て。"
        loc=json.loads(old.locations_path.read_text("utf8"))
        loc["locations"][src][0].pop("face")
        self.put(old.locations_path,loc)
        cur.translations[src]=""
        prefill(cur,old.work,[])
        self.assertEqual(cur.translations[src],"看右边。")
        doc=json.loads((old.source_data/"Map001.json").read_text("utf8"))
        doc["events"][1]["pages"][0]["list"][0]["parameters"][0]="Other"
        self.put(old.source_data/"Map001.json",doc)
        cur.translations[src]=""
        prefill(cur,old.work,[])
        self.assertFalse(cur.translations[src])
        self.assertNotIn(src,cur.inheritance_candidates(old.work)["safe"])

    def test_character_cards_from_another_project_do_not_follow_a_same_id(self):
        cur,old=self.both()
        old.state["characters"]={"any":dict(id="any",source="ユナ",target="另一个人",voices=[],mentions=[])}
        old.save()
        self.put(old.source_data/"System.json",dict(gameTitle="別の世界"))
        plan=cur.inheritance_candidates(old.work)
        self.assertFalse(plan["characters"])
        self.assertIn("any",plan["character_review"])


if __name__=="__main__":
    unittest.main()

