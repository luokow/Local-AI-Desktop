from __future__ import annotations

import unittest

import rm_name_consistency


class NameConsistencyTests(unittest.TestCase):
    def test_boundaries_counts_name_collision_and_word_like_prefix(self):
        items = {"花ケ丘美波": "花之丘美波", "花ヶ丘美波\n待て。":"花丘美波\n等等。",
                 "花ヶ丘美波\nまだ。":"花丘美波\n还没呢。", "花ヶ丘さんに渡せ。":"交给花丘同学。",
                 "花ケ丘美波が出た。":"花丘美波出现了。", "朝花ケ丘美波が来る。":"朝花丘美波就来。",
                 "花ケ丘美波と花丘美波。":"花丘美波和花丘美波。", "花ケ丘の地図":"花丘的地图",
                 "花ケ丘さんはどこ？":r"\PS[花丘]去哪里了？", "花ケ丘美波\nはい":"我知道\n是的",
                 "花ケ丘美波、分かる？":"我知道，明白吗？"}
        locations = {s:[{"kind":"message"}] for s in items}
        locations["花ケ丘美波"]=[{"kind":"db","file":"Actors.json","field":"name","id":1}]
        changes, warnings = rm_name_consistency.reconcile(items, locations)
        self.assertEqual({"花ヶ丘美波\n待て。", "花ヶ丘美波\nまだ。", "花ヶ丘さんに渡せ。", "花ケ丘美波が出た。"},set(changes))
        self.assertIn("花ケ丘美波\nはい", warnings)
        locations["花ケ丘美波"].append(dict(locations["花ケ丘美波"][0],id=2))
        self.assertFalse(rm_name_consistency.reconcile(items, locations)[0])
        locations["花ケ丘美波"].pop()
        items["花丘美波"] = "花丘美波"
        locations["花丘美波"] = [{"kind":"speaker"}]
        self.assertFalse(rm_name_consistency.reconcile(items, locations)[0])

    def test_reconciles_observed_spelling_only_where_the_source_names_same_person(self) -> None:
        items = {
            "城ヶ崎京子": "城之崎京子",
            "城ケ崎さんに話しかけますか？": "要跟城崎同学搭话吗？",
            "城ヶ崎京子\n来なさい": "城崎京子\n过来。",
            "城ケ崎京子\n帰りなさい": "城崎京子\n回去。",
            "田中は城崎を知っている": "田中认识城崎。",
            "城崎": "同形的别名不该猜。",
        }
        locations = {source: [{"kind": "message"}] for source in items}
        locations["城ヶ崎京子"] = [{"file": "Actors.json", "kind": "db", "field": "name", "id": 4}]
        locations["城ケ崎京子\n帰りなさい"] = [{"kind": "message"}, {"kind": "message"}]

        updates, warnings = rm_name_consistency.reconcile(
            items, locations,
            glossary=[],
        )

        self.assertEqual("要跟城之崎同学搭话吗？", updates["城ケ崎さんに話しかけますか？"])
        self.assertEqual("城之崎京子\n过来。", updates["城ヶ崎京子\n来なさい"])
        self.assertEqual("城之崎京子\n回去。", updates["城ケ崎京子\n帰りなさい"])
        self.assertEqual("田中认识城崎。", items["田中は城崎を知っている"])
        self.assertEqual("同形的别名不该猜。", items["城崎"])
        self.assertEqual(3, len(updates))
        self.assertFalse(warnings)

    def test_preserves_protected_text_controls_and_unrelated_similar_names(self) -> None:
        items = {
            "城ヶ崎京子": "城之崎京子",
            r"\\C[2]城ケ崎さん\\C[0]": r"\\C[2]城崎同学\\C[0]",
            "城ヶ崎さん": "人工确认的城崎同学",
            "山城崎は別人": "山城崎是另一个人",
            "城ケ崎京子\n話す": "城崎京子\n说话。",
        }
        locations = {source: [{"kind": "message"}] for source in items}
        locations["城ヶ崎京子"] = [{"file": "Enemies.json", "kind": "db", "field": "name", "id": 4}]
        locations["城ケ崎京子\n話す"] = [{"kind": "message"}, {"kind": "message"}]

        updates, warnings = rm_name_consistency.reconcile(
            items, locations, protected={"城ヶ崎さん"},
            glossary=[],
        )

        self.assertEqual(r"\\C[2]城之崎同学\\C[0]", updates[r"\\C[2]城ケ崎さん\\C[0]"])
        self.assertEqual("人工确认的城崎同学", items["城ヶ崎さん"])
        self.assertEqual("山城崎是另一个人", items["山城崎は別人"])
        self.assertEqual(2, len(updates))
        self.assertIn("城ヶ崎さん", warnings)

    def test_leaves_conflicting_or_unproven_aliases_for_review(self) -> None:
        items = {
            "城ヶ崎京子": "城之崎京子",
            "城ケ崎さん": "城崎同学",
            "城ヶ崎の話": "城崎的事",
        }
        locations = {source: [{"kind": "message"}] for source in items}

        updates, warnings = rm_name_consistency.reconcile(
            items, locations,
            glossary=[{"source": "城ヶ崎", "target": "城之崎"},
                      {"source": "城ケ崎", "target": "城之嵜"}],
        )

        self.assertEqual("城崎同学", items["城ケ崎さん"])
        self.assertEqual("城崎的事", items["城ヶ崎の話"])
        self.assertEqual({}, updates)
        self.assertIn("城ヶ崎京子", warnings)


if __name__ == "__main__":
    unittest.main()
