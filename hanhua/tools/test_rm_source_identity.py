"""Exercise the RPG worker at its command-line boundary with synthetic games."""
from contextlib import redirect_stderr, redirect_stdout
import hashlib
from io import StringIO
import json
import os
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import one_click_rm as rm


def hashes(folder):
    return {p.relative_to(folder).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(folder.rglob("*")) if p.is_file()}


class SourceIdentity(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.pack = self.root / "pack"
        self.pack.mkdir()
        config = self.root / "synthetic.json"
        config.write_text(json.dumps(dict(baseUrl="http://127.0.0.1:1", apiKey="", model="synthetic")), "utf8")
        self.enterContext(patch.dict(os.environ, HANHUA_CLOUD_CONFIG=str(config), HANHUA_GLOSSARY=""))
        for name in ("HANHUA_API_SCOPE", "HANHUA_API_BATCH"):
            os.environ.pop(name, None)
        self.enterContext(patch.object(rm, "PACK", self.pack))
        self.enterContext(patch.object(rm.local_qwen, "PROGRESS_JSONL", False))
        self.requests = []

        def reply(_url, _key, _model, texts, **options):
            self.requests.append(list(texts))
            answers = {"旅の朝": "旅途的早晨", "船は出た。": "船出发了。", "船は戻った。": "船回来了。"}
            return [answers[text] for text in texts]

        self.transport = self.enterContext(patch.object(rm.translate_direct, "_call_with_retry", side_effect=reply))

    def game(self, path):
        (path / "data").mkdir(parents=True)
        (path / "data/System.json").write_text('{"gameTitle":"旅の朝"}', "utf8")
        (path / "Game.exe").write_bytes(b"not an executable")
        (path / "ManualTransFile.json").write_bytes(b"{}")
        (path / "winmm.dll").write_bytes(b"original")
        (path / "save").mkdir()
        (path / "save/file1.rmmzsave").write_bytes(b"player save")
        return path

    def task(self, selection, *options, expected=0):
        out, err = StringIO(), StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = rm.main(["--output-root", str(self.pack), "--progress-jsonl", *options, str(selection)])
        self.assertEqual(expected, code, err.getvalue() + out.getvalue())
        events = [json.loads(line) for line in out.getvalue().splitlines() if line.startswith("{")]
        if expected:
            self.assertFalse(any(event["type"] == "done" for event in events))
            self.assertEqual("error", events[-1]["type"], err.getvalue())
            return
        if "--dry-run" not in options:
            self.assertEqual("done", events[-1]["type"])
            return Path(events[-1]["output"])

    def test_unmarked_pack_game_ending_in_cn_is_an_original(self):
        source = self.game(self.pack / "Voyage-cn")
        original = hashes(source)
        dest = self.task(source)
        self.assertEqual(original, hashes(source))
        self.assertNotEqual(source.resolve(), dest.resolve())
        self.assertEqual(self.pack, dest.parent)
        self.assertEqual(str(source), (dest / "来源.txt").read_text("utf8"))
        self.assertEqual(str(source), (self.pack / "work" / dest.name / "source.txt").read_text("utf8"))
        self.assertFalse((dest / "winmm.dll").exists())
        self.assertEqual("旅途的早晨", json.loads((dest / "data/System.json").read_text("utf8"))["gameTitle"])
        self.assertEqual(dest, self.task(source))
        self.assertEqual(dest, self.task(dest))
        self.assertEqual([["旅の朝"]], self.requests)
        self.assertEqual(original, hashes(source))

    def test_edit_during_first_merge_is_not_replaced_by_the_old_snapshot(self):
        source = self.game(self.root / "Voyage")
        dest = self.task(source)
        table = self.pack / "work" / dest.name / "ManualTransFile.json"
        original, copy = hashes(source), hashes(dest)
        merge = rm.merge_old_trans

        def edit_after_read(*args, **kwargs):
            count = merge(*args, **kwargs)
            table.write_text('{"旅の朝":"启航的清晨"}', encoding="utf-8")
            return count

        with patch.object(rm, "merge_old_trans", side_effect=edit_after_read):
            self.task(source, expected=1)
        self.assertEqual("启航的清晨", json.loads(table.read_bytes())["旅の朝"])
        self.assertEqual(copy, hashes(dest))
        self.assertEqual(original, hashes(source))
        self.assertEqual([["旅の朝"]], self.requests)
        self.assertEqual(dest, self.task(source))
        self.assertEqual("启航的清晨", json.loads((dest / "data/System.json").read_bytes())["gameTitle"])
        self.assertEqual([["旅の朝"]], self.requests)

    def test_interrupted_legacy_table_is_preserved_without_another_request(self):
        source = self.game(self.root / "Voyage")
        dest = self.task(source)
        work = self.pack / "work" / dest.name
        (work / "正文复核.json").unlink(missing_ok=True)
        table = work / "ManualTransFile.json"
        for damaged in ('{"旅の朝":', '["旅の朝"]', '{"旅の朝":null}'):
            with self.subTest(damaged=damaged):
                table.write_text(damaged, encoding="utf-8")
                copy = hashes(dest)
                self.task(source, expected=1)
                self.assertEqual(damaged, table.read_text(encoding="utf-8"))
                self.assertEqual(copy, hashes(dest))
                self.assertEqual([["旅の朝"]], self.requests)

    def test_genuine_old_copy_remains_the_output_when_reselected(self):
        source = self.game(self.root / "originals" / "Voyage")
        original = hashes(source)
        dest = self.pack / "Voyage-cn-abc123"
        shutil.copytree(source, dest)
        (dest / "来源.txt").write_text(str(source), "utf8")
        (dest / "save/file1.rmmzsave").write_bytes(b"later save")
        self.assertEqual(dest, self.task(dest))
        self.assertEqual(dest, self.task(source))
        self.assertEqual(b"later save", (dest / "save/file1.rmmzsave").read_bytes())
        self.assertEqual(original, hashes(source))
        self.assertEqual([["旅の朝"]], self.requests)

    def test_same_name_endings_keep_separate_edits_and_owners(self):
        import rm_text_review

        first = self.game(self.pack / "Voyage-cn")
        second = self.game(self.root / "other" / first.name)
        for folder, ending in ((first, "船は出た。"), (second, "船は戻った。")):
            events = [None, {"id": 1, "list": [{"code": 101, "parameters": ["", 0, 0, 2]},
                                               {"code": 401, "parameters": [ending]}]}]
            (folder / "data/CommonEvents.json").write_text(json.dumps(events), "utf8")
        originals = [hashes(p) for p in (first, second)]
        a = self.task(first)
        editor = rm_text_review.load(first, a, self.pack / "work" / a.name)
        editor.set_translation("船は出た。", "船已离港。", lock=True)
        editor.apply()
        untouched = [hashes(p) for p in (a, editor.work)]
        b = self.task(second.parent)
        self.assertNotEqual(a, b)
        self.assertEqual(untouched, [hashes(p) for p in (a, editor.work)])
        self.assertEqual(a, self.task(first))
        self.assertEqual(b, self.task(b))
        for folder, output, line in ((first, a, "船已离港。"), (second, b, "船回来了。")):
            data = json.loads((output / "data/CommonEvents.json").read_text("utf-8-sig"))
            self.assertEqual(line, data[1]["list"][1]["parameters"][0])
            self.assertEqual(str(folder), (output / "来源.txt").read_text("utf8"))
            self.assertEqual(str(folder), (self.pack / "work" / output.name / "source.txt").read_text("utf8"))
        self.assertEqual(2, len(self.requests))
        self.assertCountEqual(["旅の朝", "船は出た。"], self.requests[0])
        self.assertCountEqual(["旅の朝", "船は戻った。"], self.requests[1])
        self.assertEqual(originals, [hashes(p) for p in (first, second)])

    def test_parent_and_executable_resolve_the_same_original_after_copying(self):
        source = self.game(self.pack / "Voyage-CN")
        original = hashes(source)
        stale = self.pack / "work" / source.name / "source.txt"
        stale.parent.mkdir(parents=True)
        stale.write_text(str(source), "utf8")  # An earlier in-place run left this behind.
        self.task(self.pack, "--dry-run")
        self.assertEqual({"work", source.name}, {p.name for p in self.pack.iterdir()})
        dest = self.task(self.pack, "--local", "--textures-only")
        self.assertNotEqual(source, dest)
        self.assertEqual(original, hashes(source))
        self.assertEqual(str(source), (dest / "来源.txt").read_text("utf8"))
        self.assertEqual(dest, self.task(self.pack))
        self.assertEqual(dest, self.task(source / "Game.exe"))
        self.assertEqual(original, hashes(source))
        self.assertEqual([["旅の朝"]], self.requests)
        self.assertEqual({"source.txt"}, {f.name for f in stale.parent.iterdir()})
        self.game(self.pack / "Another")
        self.assertIsNone(rm.find_game_root(self.pack))

    def test_invalid_or_conflicting_in_place_records_stop_before_cleanup(self):
        source = self.game(self.root / "original")
        output = self.game(self.pack / "Voyage-cn")
        work = self.pack / "work" / output.name
        work.mkdir(parents=True)
        for recorded in ("", "relative", output, self.pack, source / "Game.exe", source):
            with self.subTest(recorded=recorded):
                if recorded == source:
                    (work / "source.txt").write_text(str(self.root / "other"), "utf8")
                (output / "来源.txt").write_text(str(recorded), "utf8")
                before = hashes(self.root)
                self.task(output, expected=1)
                self.assertEqual(before, hashes(self.root))
                self.assertEqual([], self.requests)

    def test_pack_at_or_under_original_is_rejected_without_writes(self):
        source = self.game(self.root / "Voyage")
        for folder in (source, source / "translations"):
            with self.subTest(folder=folder):
                self.pack = folder
                before = hashes(source)
                self.task(source, expected=1)
                self.assertEqual(before, hashes(source))
                self.assertFalse((source / "translations").exists())
                self.assertEqual([], self.requests)

    def test_stale_state_does_not_authorize_cleanup_of_a_replacement_directory(self):
        for replacement in ("personal", "other-game", "other-program"):
            with self.subTest(replacement=replacement):
                source = self.game(self.root / "original" / replacement)
                foreign = self.pack / (replacement + "-cn")
                if replacement == "personal":
                    foreign.mkdir()
                    (foreign / "ManualTransFile.json").write_bytes(b"personal file")
                else:
                    self.game(foreign)
                    if replacement == "other-game":
                        (foreign / "data/System.json").write_text('{"gameTitle":"other"}', "utf8")
                    else:
                        (foreign / "Game.exe").write_bytes(b"unrelated program")
                work = self.pack / "work" / foreign.name
                work.mkdir(parents=True)
                (work / "source.txt").write_text(str(source), "utf8")
                before = [hashes(p) for p in (source, foreign, work)]
                dest = self.task(source)
                self.assertNotEqual(dest, foreign)
                self.assertEqual(before, [hashes(p) for p in (source, foreign, work)])
                self.assertEqual(dest, self.task(source))

    def test_separate_old_copy_with_only_legacy_state_keeps_its_save(self):
        source = self.game(self.root / "games" / "Voyage-cn")
        before = hashes(source)
        dest = self.pack / "Voyage-cn"
        shutil.copytree(source, dest)
        (dest / "save/file1.rmmzsave").write_bytes(b"newer")
        legacy = self.pack / "output" / dest.name
        legacy.mkdir(parents=True)
        (legacy / "source.txt").write_text(str(source), "utf8")
        self.assertEqual(dest, self.task(source.parent))
        self.assertEqual(str(source), (dest / "来源.txt").read_text("utf8"))
        self.assertEqual(dest, self.task(dest))
        self.assertEqual(b"newer", (dest / "save/file1.rmmzsave").read_bytes())
        self.assertEqual(before, hashes(source))
        self.assertEqual([["旅の朝"]], self.requests)

    def test_a_reviewed_legacy_copy_is_identifiable_after_the_text_has_changed(self):
        source = self.game(self.root / "games" / "Voyage")
        original = hashes(source)
        dest = self.task(source)
        (dest / "来源.txt").unlink()
        (dest / "save/file1.rmmzsave").write_bytes(b"newer")
        self.assertEqual(dest, self.task(source))
        self.assertEqual(b"newer", (dest / "save/file1.rmmzsave").read_bytes())
        self.assertEqual(original, hashes(source))
        self.assertEqual([["旅の朝"]], self.requests)

        (dest / "来源.txt").unlink()
        (dest / "data/System.json").write_text('{"gameTitle":"manual change"}', "utf8")
        before = hashes(self.root)
        self.task(source, "--textures-only", expected=1)
        self.assertEqual(before, hashes(self.root))
        self.assertEqual([["旅の朝"]], self.requests)

    def test_legacy_table_must_explain_every_difference_before_reuse(self):
        for edited in (False, True):
            with self.subTest(extra_change=edited):
                source = self.game(self.root / "games" / ("Voyage" + str(edited)))
                original = hashes(source)
                dest = self.pack / (source.name + "-cn")
                shutil.copytree(source, dest)
                (dest / "save/file1.rmmzsave").write_bytes(b"newer")
                content = {"gameTitle": "启程之晨"}
                if edited:
                    content["versionId"] = 2
                (dest / "data/System.json").write_text(json.dumps(content), "utf8")
                work = self.pack / "work" / dest.name
                work.mkdir(parents=True)
                (work / "source.txt").write_text(str(source), "utf8")
                (work / "ManualTransFile.json").write_text('{"旅の朝":"启程之晨"}', "utf8")
                before = [hashes(p) for p in (dest, work)]
                output = self.task(source)
                if edited:
                    self.assertNotEqual(dest, output)
                    self.assertEqual(before, [hashes(p) for p in (dest, work)])
                else:
                    self.assertEqual(dest, output)
                    self.assertEqual([], self.requests)
                    self.assertEqual(content, json.loads((dest / "data/System.json").read_text("utf8")))
                    self.assertEqual(b"newer", (dest / "save/file1.rmmzsave").read_bytes())
                self.assertEqual(original, hashes(source))

    def test_existing_output_may_not_write_through_a_shared_json_file(self):
        source = self.game(self.root / "games" / "Voyage")
        dest = self.pack / "Voyage-cn"
        (dest / "data").mkdir(parents=True)
        (dest / "data/System.json").hardlink_to(source / "data/System.json")
        (dest / "来源.txt").write_text(str(source), "utf8")
        (dest / "ManualTransFile.json").write_bytes(b"untouched")
        before = hashes(self.root)
        self.task(source, expected=1)
        self.assertEqual(before, hashes(self.root))
        self.assertEqual([], self.requests)

    def test_existing_games_are_not_available_as_pack_or_work_directories(self):
        source = self.game(self.root / "games" / "Voyage")
        old = self.game(self.pack / "old-cn")
        (old / "来源.txt").write_text(str(source), "utf8")
        self.game(self.pack / "work/Voyage-cn")
        for folder in (old, self.pack):
            with self.subTest(folder=folder):
                self.pack = folder
                before = hashes(self.root)
                self.task(source, expected=1)
                self.assertEqual(before, hashes(self.root))
                self.assertEqual([], self.requests)

    def test_work_container_must_not_be_another_game(self):
        source = self.game(self.root / "games" / "Voyage")
        self.game(self.pack / "work")
        before = hashes(self.root)
        self.task(source, expected=1)
        self.assertEqual(before, hashes(self.root))
        self.assertEqual([], self.requests)

    def test_unowned_truncated_state_and_bad_sibling_do_not_block_a_valid_copy(self):
        name = "L" * 80
        source = self.game(self.root / name)
        good = self.pack / (name + "-cn")
        shutil.copytree(source, good)
        (good / "来源.txt").write_text(str(source), "utf8")
        other = self.game(self.pack / (name + "-cn-elsewhere"))
        (other / "来源.txt").write_text("not an absolute path", "utf8")
        old = self.pack / "work" / name
        old.mkdir(parents=True)
        (old / "ManualTransFile.json").write_bytes(b'{"private":"note"}')
        before = [hashes(p) for p in (source, old, other)]
        self.assertEqual(good, self.task(source))
        self.assertEqual(before, [hashes(p) for p in (source, old, other)])
        self.assertEqual(str(source), (old.parent / good.name / "source.txt").read_text("utf8"))

    def test_recheck_the_output_owner_after_waiting_for_a_reply(self):
        source = self.game(self.root / "games" / "Voyage")
        other = self.game(self.root / "other")
        dest = self.task(source, "--textures-only")
        before = [hashes(p) for p in (source, other, dest / "data")]
        send = self.transport.side_effect

        def replace_owner(*args, **kwargs):
            (dest / "来源.txt").write_text(str(other), "utf8")
            return send(*args, **kwargs)

        self.transport.side_effect = replace_owner
        self.task(source, expected=1)
        self.assertEqual([["旅の朝"]], self.requests)
        self.assertEqual(before, [hashes(p) for p in (source, other, dest / "data")])
        self.assertEqual(str(other), (dest / "来源.txt").read_text("utf8"))
        table = self.pack / "work" / dest.name / "ManualTransFile.json"
        self.assertEqual("旅途的早晨", json.loads(table.read_text("utf8"))["旅の朝"])

    @unittest.skipUnless(os.name == "nt", "Windows directory junctions")
    def test_original_data_can_be_redirected_but_must_not_belong_to_the_output(self):
        import _winapi

        source = self.game(self.root / "games" / "Voyage")
        dest = self.pack / "Voyage-cn"
        dest.mkdir()
        (source / "data").rename(dest / "data")
        _winapi.CreateJunction(str(dest / "data"), str(source / "data"))
        (dest / "来源.txt").write_text(str(source), "utf8")
        before = hashes(self.root)
        self.task(source, expected=1)
        self.assertEqual(before, hashes(self.root))
        self.assertEqual([], self.requests)

        other = self.game(self.root / "games" / "Other")
        data = self.root / "separate-data"
        (other / "data").rename(data)
        _winapi.CreateJunction(str(data), str(other / "data"))
        before = hashes(data)
        self.assertEqual(self.pack / "Other-cn", self.task(other))
        self.assertEqual(before, hashes(data))

    @unittest.skipUnless(os.name == "nt", "Windows directory junctions")
    def test_junctions_cannot_redirect_copy_data_or_work_to_the_original(self):
        import _winapi

        for target in ("output", "data", "work"):
            with self.subTest(target=target):
                source = self.game(self.root / "games" / target)
                dest = self.pack / (target + "-cn")
                work = self.pack / "work" / dest.name
                work.parent.mkdir(exist_ok=True)
                if target == "output":
                    _winapi.CreateJunction(str(source), str(dest))
                    work.mkdir()
                    (work / "source.txt").write_text(str(source), "utf8")
                elif target == "data":
                    dest.mkdir()
                    (dest / "来源.txt").write_text(str(source), "utf8")
                    _winapi.CreateJunction(str(source / "data"), str(dest / "data"))
                else:
                    _winapi.CreateJunction(str(source), str(work))
                before = hashes(source)
                if target == "output":
                    copy = self.task(source)
                    self.assertNotEqual(copy.resolve(), source)
                else:
                    self.task(source, expected=1)
                self.assertEqual(before, hashes(source))
        self.assertEqual([["旅の朝"]], self.requests)


if __name__ == "__main__":
    unittest.main()
