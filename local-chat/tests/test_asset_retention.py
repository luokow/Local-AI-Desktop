"""Regression tests for the read-only, post-update asset inventory."""
from pathlib import Path
from tempfile import TemporaryDirectory
import hashlib
import json
import os
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import asset_retention as audit


class AssetTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.closed = "local-ai-ui-20261201"
        self.live = "local-ai-current-20261224"

    def put(self, name, content=b"a" * 65536):
        p = self.root / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(content)
        return p

    def inspect(self):
        return audit.inventory(audit.artwork(self.root, {self.live}), delay=0)

    def screen_group(self):
        self.put(self.closed + "/record.md", b"[issue](checks/a%20b.png)")
        for name in ("final", "a b", "other", "busy"):
            self.put(self.closed + "/checks/" + name + ".png", b"trial-" + name.encode())
        return dict(task=self.closed, record="record.md", reason="resize sweep",
                    keep=["checks/final.png"], extra=["checks/a b.png", "checks/other.png"])

    def test_review_separates_intermediate_shots_from_keys_citations_and_unknown_links(self):
        group = self.screen_group()
        group["extra"].append("checks/busy.png")
        os.link(self.root / self.closed / "checks/busy.png", self.root / "private.png")
        result = audit.screens(self.root, {self.live}, [group])
        self.assertEqual(["other.png"], [Path(r["path"]).name for r in result["review"]])
        self.assertEqual(2, len(result["blocked"]))
        self.assertEqual(len(b"trial-other"), result["candidate_bytes"])
        self.assertEqual(4, len(list((self.root / self.closed / "checks").glob("*.png"))))

    def test_cited_path_is_distinct_from_same_name_in_an_earlier_pass(self):
        group = self.screen_group()
        p = self.put(self.closed + "/checks/old/a b.png")
        group["extra"].append("checks/old/a b.png")
        result = audit.screens(self.root, set(), [group])
        self.assertIn(str(p), {r["path"] for r in result["review"]})
        self.assertEqual([str(self.root / self.closed / "checks/a b.png")], result["blocked"])
        self.put(self.closed + "/record.md", b"keep a b.png")
        self.assertEqual(2, len(audit.screens(self.root, set(), [group])["blocked"]))

    def test_complete_link_set_counts_once_and_one_pinned_name_blocks_both(self):
        group = self.screen_group()
        file = self.root / self.closed / "checks/other.png"
        os.link(file, file.with_name("alias.png"))
        group["extra"].append("checks/alias.png")
        result = audit.screens(self.root, set(), [group])
        self.assertEqual(2, len(result["review"]))
        self.assertEqual(file.stat().st_size, result["candidate_bytes"])
        group["keep"].append(group["extra"].pop())
        self.assertFalse(audit.screens(self.root, set(), [group])["review"])

    def test_another_scene_can_cite_a_shot_and_a_failure_can_be_kept(self):
        group = self.screen_group()
        self.put(self.closed + "/bug.md", b"[control](checks/other.png)")
        self.put(self.closed + "/checks/failed/old.png")
        second = dict(task=self.closed, record="bug.md", reason="reproduced",
                      keep=["checks/failed/old.png"], extra=[])
        result = audit.screens(self.root, set(), [group, second])
        self.assertFalse(result["review"])
        self.assertEqual(2, len(result["blocked"]))

    def test_no_unscoped_retirement_or_loss_of_the_last_key(self):
        group = self.screen_group()
        with self.assertRaises(ValueError):
            audit.screens(self.root, {self.closed}, [group])
        for bad in (dict(keep=[]), dict(extra=group["keep"]), dict(reason=" "),
                    dict(extra=["../outside.png"]), dict(extra=["checks/../other.png"]),
                    dict(extra=["checks/inputs/a.png"]), dict(extra=["src/Assets/test.png"]),
                    dict(extra=["checks/failed/old.png"]), dict(extra=["checks/private/a.png"]),
                    dict(extra=["checks/a.json"]), dict(extra=["checks/other.png"] * 2)):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                audit.screens(self.root, set(), [{**group, **bad}])

    def test_history_and_old_artwork_are_found_without_mutating_evidence(self):
        a = self.put(self.closed + "/checks/a.png")
        b = self.put(self.closed + "/work/local-chat/src/QwenLocalChat.WinUI/Assets/b.png")
        self.put(self.closed + "/checks/same-size.png", b"b" * 65536)
        for name in ("output", "backup", "runtime", "checks/rollback", "checks/wallpaper", "checks/user-data"):
            self.put(self.closed + "/" + name + "/protected.png")
        self.put(self.live + "/checks/current.png")
        self.put("personal/checks/private.png")
        result = self.inspect()
        self.assertEqual(65536, result["redundant_bytes"])
        self.assertEqual({a, b}, {Path(c["path"]) for c in result["groups"][0]["copies"]})
        self.assertFalse(os.path.samefile(a, b))

    def test_hardlinks_are_not_reclaimable(self):
        a = self.put(self.closed + "/checks/a.png")
        os.link(a, a.with_name("link.png"))
        self.assertEqual(0, self.inspect()["redundant_bytes"])
        self.assertEqual(1, self.inspect()["already_shared"])

    def test_next_update_matches_existing_group_without_offering_any_link_for_replacement(self):
        a = self.put(self.closed + "/checks/a.png")
        os.link(a, a.with_name("link.png"))
        b = self.put("local-ai-later-20261216/checks/b.png")
        result = self.inspect()
        self.assertEqual(65536, result["redundant_bytes"])
        self.assertEqual([str(b)], [c["path"] for c in result["groups"][0]["copies"]])
        self.assertEqual(str(a), result["groups"][0]["shared_reference"]["path"])
        os.link(a, self.root / "unreviewed.png")
        self.assertEqual(0, self.inspect()["redundant_bytes"])

    def test_build_directories_are_reported_separately_from_duplicates(self):
        suffix = "/work/local-chat/src/QwenLocalChat.WinUI/obj/test.dll"
        cold = self.put(self.closed + suffix)
        nested = self.put(self.closed + "/video/buildsrc/QwenLocalChat.WinUI/bin/test.dll")
        publish = self.put(self.closed + suffix.replace("/work/", "/publish/"))
        live = self.put("src/QwenLocalChat.WinUI/bin/test.dll")
        self.put(self.live + suffix)
        self.put(self.closed + "/output/bin/installed.dll")
        folders = list(audit.project_build_directories(self.root))
        list(audit.artwork(self.root, {self.live}, folders))
        self.assertCountEqual([str(p.parent) for p in (cold, nested, publish, live)], folders)
        self.assertEqual(0, self.inspect()["redundant_bytes"])

    def test_runtime_requires_exact_names_inventory_and_hashes(self):
        docs = []
        for prefix in ("startup", "longchat"):
            base = "llama-qwen4/" + prefix + "-b12977-r1/bin/"
            exe = self.put(base + "server.exe", b"server")
            self.put(base + "shared.dll", b"lib")
            self.put(base + "different.dll", prefix.encode())
            doc = dict(verified=True, path=str(exe),
                       hashes={f.name: hashlib.sha256(f.read_bytes()).hexdigest() for f in exe.parent.iterdir()})
            docs.append(self.put(prefix + ".json", json.dumps(doc).encode()))
        result = audit.inventory(audit.engines(docs), 0)
        self.assertEqual(3, result["redundant_bytes"])
        self.put(base + "shared.dll", b"bad")
        with self.assertRaisesRegex(ValueError, "incorrect manifest"):
            audit.inventory(audit.engines(docs), 0)
        self.put(base + "extra.dll", b"lib")
        with self.assertRaisesRegex(ValueError, "layout"):
            audit.inventory(audit.engines(docs), 0)


if __name__ == "__main__":
    unittest.main()
