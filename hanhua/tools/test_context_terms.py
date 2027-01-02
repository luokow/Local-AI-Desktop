import json
import unittest

import context_terms
import local_qwen
import position_translation


def rule(**values):
    return "#@context " + json.dumps(values, ensure_ascii=False)


class ContextTermTests(unittest.TestCase):
    def test_scoped_term_reaches_game_copy_without_editing_original(self):
        import test_rm_text_review
        import rm_text_review
        fixture = test_rm_text_review.TextReviewTests("test_status_lists_identity_translation_and_context")
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        state = rm_text_review.load(fixture.source, fixture.dest, fixture.work)
        source = "いいです。"
        glossary = rule(source=source, target="不要了。", speaker="案内人")
        decisions, conflict = context_terms.decisions(glossary, state.locations, {source}, state.translations)
        self.assertEqual(0, conflict)
        state.state.setdefault("initial_context", {}).update(decisions)
        state.save()
        state.apply()
        original = json.loads((fixture.source / "data/Map001.json").read_text(encoding="utf8"))
        translated = json.loads((fixture.dest / "data/Map001.json").read_text(encoding="utf8"))
        self.assertEqual("いいです。", original["events"][1]["pages"][0]["list"][1]["parameters"][0])
        self.assertEqual("不要了。", translated["events"][1]["pages"][0]["list"][1]["parameters"][0])

    def test_two_roles_same_source_reach_separate_game_positions(self):
        import test_rm_text_review
        import rm_text_review
        import rm_embed
        fixture = test_rm_text_review.TextReviewTests("test_status_lists_identity_translation_and_context")
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        for game in (fixture.source, fixture.dest):
            path = game / "data/Map001.json"
            data = json.loads(path.read_text(encoding="utf8"))
            page = data["events"][1]["pages"][0]["list"]
            page.extend([{"code":101,"indent":0,"parameters":["",0,0,2,"別人"]},
                         {"code":401,"indent":0,"parameters":["いいです。"]}])
            path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf8")
        _, locations = rm_embed.extract_game(fixture.source / "data")
        (fixture.work / "locations.json").write_text(json.dumps({"locations":locations}, ensure_ascii=False), encoding="utf8")
        state = rm_text_review.load(fixture.source, fixture.dest, fixture.work)
        glossary = "\n".join([rule(source="いいです。", target="可以。", speaker="案内人"),
                               rule(source="いいです。", target="不用。", speaker="別人")])
        decisions, conflict = context_terms.decisions(glossary, state.locations, {"いいです。"}, state.translations)
        self.assertEqual((2, 0), (len(decisions), conflict))
        state.state.setdefault("initial_context", {}).update(decisions)
        state.save()
        state.apply()
        data = json.loads((fixture.dest / "data/Map001.json").read_text(encoding="utf8"))
        page = data["events"][1]["pages"][0]["list"]
        self.assertEqual("可以。", page[1]["parameters"][0])
        self.assertEqual("不用。", page[4]["parameters"][0])

    def test_same_text_different_speakers_and_protected(self):
        source = "光"
        a = {"file":"Map001.json", "kind":"message", "owner":"event:1", "index":0, "speaker":"A"}
        b = {"file":"Map001.json", "kind":"message", "owner":"event:2", "index":0, "speaker":"B"}
        glossary = "\n".join([rule(source=source, target="小光", speaker="A"),
                               rule(source=source, target="光线", speaker="B")])
        result, conflicts = context_terms.decisions(glossary, {source:[a,b]}, {source}, {source:"光"})
        self.assertEqual(0, conflicts)
        self.assertEqual("小光", result[position_translation.game_key(source,a)]["translation"])
        self.assertEqual("光线", result[position_translation.game_key(source,b)]["translation"])
        self.assertEqual({}, context_terms.decisions(glossary, {source:[a,b]}, {source}, {source:"手改"}, {source})[0])
        payload = local_qwen.chat_payload("sakura", [source], "system", glossary=glossary)
        self.assertNotIn("小光", json.dumps(payload, ensure_ascii=False))
        self.assertEqual([], local_qwen.glossary_terms(glossary))

    def test_conflict_keep_and_control_preservation(self):
        loc = {"file":"Map001.json", "kind":"message", "speaker":"A"}
        source = "光\\V[1]"
        bad = rule(source=source, target="小光", speaker="A")
        result, conflict = context_terms.decisions(bad, {source:[loc]}, {source}, {source:"光\\V[1]"})
        self.assertEqual({}, result)
        self.assertEqual(1, conflict)
        keep = rule(source=source, target="", speaker="A", keep=True)
        result, _ = context_terms.decisions(keep, {source:[loc]}, {source}, {source:"译\\V[1]"})
        self.assertEqual(source, result[position_translation.game_key(source,loc)]["translation"])
        glossary = "\n".join([rule(source="光", target="甲", speaker="A"), rule(source="光", target="乙", speaker="A")])
        result, conflict = context_terms.decisions(glossary, {"光":[loc]}, {"光"}, {"光":"译"})
        self.assertEqual(({}, 1), (result, conflict))
