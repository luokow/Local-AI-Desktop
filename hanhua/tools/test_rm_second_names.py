from __future__ import annotations

import unittest

import rm_name_consistency


def row(index, label, speech, *, branch=None, face="face-a", speaker="npc", status="translated", **extra):
    location = {"file": "Map001.json", "owner": 4, "index": index, "kind": "message"}
    if branch is not None:
        location["branch"] = branch
    location.update(face=face, speaker=speaker)
    result = {
        "id": f"row-{index}", "kind": "message", "status": status, "source": f"ユウコ\n「{speech}」",
        "translation": f"{label}\n“{speech}的中文”", "location": location,
        "contextual": False, "speaker": None, "locked": False, "pinned": False, "global_locked": False,
        "warnings": [], "note": "",
    }
    result.update(extra)
    return result


class SecondPlateTests(unittest.TestCase):
    def test_repairs_real_annotated_rows_across_branches_and_keeps_controls(self):
        rows = [
            row(4, r"\C[2]优子\C[0]", "早上好", branch="a"), row(12, r"\C[2]优子\C[0]", "我来帮你", branch="b"),
            row(23, r"\C[2]优子\C[0]", "明天见", branch="a"), row(31, r"\C[2]悠子\C[0]", "别担心", branch="b"),
        ]
        for item in rows:
            item["source"] = r"\C[2]ユウコ\C[0]" + "\n" + item["source"].split("\n", 1)[1]
        rm_name_consistency.annotate_plates(rows, {})
        self.assertTrue(all(item["status"] == "needs_review" for item in rows))
        changes = rm_name_consistency.second_plates(rows, {}, {"row-31"}, [])
        self.assertEqual({"row-31": r"\C[2]优子\C[0]" + "\n“别担心的中文”"}, changes)

    def test_preserves_locked_terms_collisions_and_insufficient_evidence(self):
        rows = [
            row(4, "优子", "早上好"), row(12, "优子", "我来帮你"),
            row(23, "优子", "明天见"), row(31, "悠子", "别担心"),
        ]
        rm_name_consistency.annotate_plates(rows, {})
        self.assertFalse(rm_name_consistency.second_plates(rows, {}, {"row-31"},
                                                            [{"source": "ユウコ", "target": "优子"}]))
        rows[-1]["locked"] = True
        self.assertFalse(rm_name_consistency.second_plates(rows, {}, {"row-31"}, []))
        rows[-1]["locked"] = False
        rows[2]["translation"] = "悠子\n“明天见的中文”"
        self.assertFalse(rm_name_consistency.second_plates(rows, {}, {"row-31"}, []))
        rows[2]["translation"] = "优子\n“明天见的中文”"
        rows.pop(1)
        self.assertFalse(rm_name_consistency.second_plates(rows, {}, {"row-31"}, []))

    def test_preserves_face_speaker_actor_collision_and_manual_outlier(self):
        rows = [
            row(4, "优子", "早上好"), row(12, "优子", "我来帮你"),
            row(23, "优子", "明天见"), row(31, "悠子", "别担心"),
        ]
        rows[2]["location"]["face"] = "face-b"
        rm_name_consistency.annotate_plates(rows, {})
        self.assertFalse(rm_name_consistency.second_plates(rows, {}, {"row-31"}, []))
        rows[2]["location"]["face"] = "face-a"
        rows[2]["location"]["speaker"] = "other-npc"
        self.assertFalse(rm_name_consistency.second_plates(rows, {}, {"row-31"}, []))
        rows[2]["location"]["speaker"] = "npc"
        rows[-1]["note"] = "人工改译"
        self.assertFalse(rm_name_consistency.second_plates(rows, {}, {"row-31"}, []))
        rows[-1]["note"] = ""
        locations = {"ユウコ": [
            {"kind": "db", "file": "Actors.json", "field": "name", "id": 1},
            {"kind": "db", "file": "Actors.json", "field": "name", "id": 2},
        ]}
        self.assertFalse(rm_name_consistency.second_plates(rows, locations, {"row-31"}, []))

    def test_second_labels_uses_consistent_evidence_for_untranslated_plain_plate(self):
        rows = [row(4, "优子", "早上好"), row(12, "优子", "我来帮你")]
        pending = row(31, "ユウコ", "别担心", status="needs_review")
        pending["translation"] = ""
        rows.append(pending)
        self.assertEqual({"row-31": "优子"},
                         rm_name_consistency.second_labels(rows, {}, {"row-31"}, []))
        pending["source"] = r"\C[2]ユウコ\C[0]\n「别担心」"
        self.assertFalse(rm_name_consistency.second_labels(rows, {}, {"row-31"}, []))


if __name__ == "__main__":
    unittest.main()
