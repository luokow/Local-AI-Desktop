"""Exercise the public game and image review models, with separate original and output roots."""
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from PIL import Image

import character_memory as cm
import context_terms
import image_text_review
import local_qwen
import review_quality
import rm_embed
import rm_text_review


def put(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False), encoding="utf8")


def scene(index, name, line, face=""):
    return {"id": index, "pages": [{"list": [
        {"code": 101, "parameters": [face, 1, 0, 2, name], "indent": 0},
        {"code": 401, "parameters": [line], "indent": 0},
        {"code": 0, "parameters": [], "indent": 0}]}]}


def page(work, name, text, color):
    for folder in ["typeset_in", "out"]:
        path = work / folder / (name + ".png")
        path.parent.mkdir(parents=True, exist_ok=True)
        Image.new("RGB", (340, 260), color).save(path)
    side = work / "ocr_sidecars" / (name + "_translations.txt")
    side.parent.mkdir(exist_ok=True)
    side.write_text(f"[{name}.png]\n-- 1 --\ncolor: #1\ntext:  {text}\ntrans: \n"
                    "coords: [20,10, 300,10, 300,80, 20,80]\n", "utf8")


class CastTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.enterContext(patch.dict(os.environ, HANHUA_GLOSSARY=""))
        self.src, self.dest, self.work = [self.root / n for n in ("original", "copy", "project")]
        self.line = "私はご主人様を待ちます。"
        self.name = "ミシェル"
        self.actor = [None, {"id": 1, "name": self.name}]
        self.events = [None, scene(1, self.name, self.line), scene(2, self.name, self.line),
                       scene(3, "シズカ", self.line), scene(4, "", "ミシェルさんは来ますか？"),
                       scene(5, "", "ミシェルカは来ますか？")]
        self.mapping = {self.line: "我在等主人。", self.name: "米榭尔", "シズカ": "静香",
                        "ミシェルさんは来ますか？": "米榭尔小姐来吗？", "ミシェルカは来ますか？": "米榭尔卡来吗？"}

    def game(self):
        for folder in [self.src, self.dest]:
            put(folder / "data/System.json", {"gameTitle": "Demo"})
            put(folder / "data/Actors.json", self.actor)
            put(folder / "data/Map001.json", {"events": self.events})
        items, locations = rm_embed.extract_game(self.src / "data")
        put(self.work / "ManualTransFile.json", {k: self.mapping.get(k, "") for k in items})
        put(self.work / "locations.json", {"locations": locations})
        return self.open_game()

    def open_game(self):
        return rm_text_review.TextReview(self.src, self.dest, self.work)

    def album(self, folder="comic"):
        work = self.root / folder
        for name, text, color in [("a", self.line, "white"), ("b", self.line, "gray"),
                                  ("c", "ミシェルさんは来ますか？", "ivory")]:
            page(work, name, text, color)
        put(work / "translations.json", self.mapping)
        return image_text_review.ImageReview(work)

    def person(self, **opts):
        values = dict(source=self.name, target="米歇尔", previous="米榭尔", label="管家", style="说话简洁",
                      forms="私=本人|我\nご主人様=少爷|主人", auto=True)
        return cm.profile(**dict(values, **opts))

    def test_by_character_not_by_sentence_and_reopen_undo(self):
        game = self.game()
        role = self.person()
        b = cm.Book(game)
        self.assertIn(self.name, b.candidates())
        plan = b.preview(role)
        changes = {r["id"]: r["proposal"] for r in plan if r["eligible"]}
        self.assertCountEqual(changes.values(), ["米歇尔"]*3 + ["本人在等少爷。"]*2 + ["米歇尔小姐来吗？"])
        self.assertEqual(len(game.memory_records()), 0)
        b.save(role, changes)
        check = self.open_game()
        check.apply()
        self.assertEqual(check.translations[self.name], "米榭尔")
        self.assertEqual(json.loads((self.dest/"data/Actors.json").read_text("utf8"))[1]["name"], "米歇尔")
        events = json.loads((self.dest/"data/Map001.json").read_text("utf8"))["events"][1:]
        self.assertEqual([e["pages"][0]["list"][1]["parameters"][0] for e in events],
                         ["本人在等少爷。"]*2 + ["我在等主人。", "米歇尔小姐来吗？", "米榭尔卡来吗？"])
        cm.Book(self.open_game()).undo()
        self.assertFalse(cm.Book(self.open_game()).people)
        self.assertFalse(self.open_game().state["overrides"])

    def test_same_name_two_actor_ids_and_two_faces(self):
        self.actor.append({"id": 2, "name": self.name})
        self.events[1] = scene(1, self.name, self.line, "Blue")
        self.events[2] = scene(2, self.name, self.line, "Green")
        game = self.game()
        b, p = cm.Book(game), self.person()
        self.assertFalse(any(r["eligible"] for r in b.preview(p)))
        a = next(r for r in game.rows() if r["file"] == "Actors.json" and r["location"]["id"] == 1)
        p = b.link(p, a["id"], "mention")
        self.assertEqual([r["id"] for r in b.preview(p) if r["eligible"]], [a["id"]])
        b.save(p, [a["id"]])
        b = cm.Book(self.open_game())
        other = self.person(label="医生",target="蜜雪儿")
        self.assertFalse(any(r["eligible"] for r in b.preview(other)))
        with self.assertRaises(ValueError):
            b.link(other, a["id"], "mention")

    def test_game_stale_window_locked_keep_and_task(self):
        game = self.game()
        game.protect_here(next(r["id"] for r in game.rows() if r["source"] == self.line))
        game.keep_here(self.line, location=1)
        old = cm.Book(game)
        with patch.dict(os.environ, HANHUA_GLOSSARY="ミシェル -> 自选\nミシェルさん -> 自选小姐"):
            book = cm.Book(self.open_game())
            self.assertFalse(any(r["eligible"] for r in book.preview(self.person())))
            book.save(self.person())
        with self.assertRaises(ValueError):
            old.save(self.person())
        fresh = self.open_game()
        self.assertEqual(fresh.state["overrides"],game.state["overrides"])
        self.assertTrue(any("译名" in item["kind"] for item in review_quality.inspect_game(fresh)["issues"]))

    def test_character_suggestions_respect_the_effective_speaker_and_scene_term(self):
        game = self.game()
        rule = "#@context " + json.dumps(dict(source=self.line, speaker=self.name, scene="event:1:page:0",
                                            target="我在此等候主人。"))
        decisions, conflicts = context_terms.decisions(rule, game.locations, {self.line}, game.translations)
        self.assertEqual((len(decisions), conflicts), (1, 0))
        game.state["initial_context"] = decisions
        game.save()
        game.apply()
        game = self.open_game()
        role = self.person()
        book = cm.Book(game)
        first, second, other = [r for r in book.preview(role) if r["source"] == self.line]
        self.assertEqual(first["translation"], "我在此等候主人。")
        self.assertFalse(first["eligible"], first["proposal"])
        self.assertEqual(first["reason"], "任务词表优先")
        self.assertTrue(second["eligible"])
        self.assertFalse(other["eligible"])
        before = game.review_path.read_bytes()
        with self.assertRaises(ValueError):
            book.save(role, [first["id"], second["id"]])
        self.assertEqual(game.review_path.read_bytes(), before)
        book.save(role, [second["id"]])
        fresh = self.open_game()
        fresh.apply()
        rows = [r for r in fresh.rows() if r["source"] == self.line]
        self.assertEqual([r["translation"] for r in rows], ["我在此等候主人。", "本人在等少爷。", "我在等主人。"])
        self.assertNotIn("角色称呼待核", rows[0]["warnings"])
        self.assertEqual(cm.Book(fresh).context(first["id"], {}), {})
        self.assertEqual(cm.Book(fresh).undo(), 1)
        self.assertEqual([r["translation"] for r in self.open_game().rows() if r["source"] == self.line],
                         ["我在此等候主人。", "我在等主人。", "我在等主人。"])

    def test_comic_manual_voice_and_another_work_and_stale_edit(self):
        state = self.album()
        a, b, c = state.rows()
        book = cm.Book(state)
        role = book.link(self.person(), a["id"], "voice")
        self.assertEqual({r["id"] for r in book.preview(role) if r["eligible"]}, {a["id"],c["id"]})
        book.save(role, [a["id"]])
        new = image_text_review.ImageReview(state.work)
        self.assertTrue(new.pending(a["file"]))
        self.assertFalse(new.pending(b["file"]))
        self.assertEqual(new.rows()[0]["translation"], "本人在等少爷。")
        self.assertNotIn("character", cm.Book(new).context(b["id"], {}))
        self.assertFalse(cm.Book(self.album("other")).people)
        new.edit(a["id"], "后来另有安排。")
        with self.assertRaises(ValueError):
            cm.Book(new).undo()
        self.assertEqual(new.rows()[0]["translation"], "后来另有安排。")

    def test_context_local_only_and_keeps_task_precedence(self):
        game = self.game()
        cm.Book(game).save(self.person())
        state = self.open_game()
        with patch("translate_direct.translate_mapping") as translate:
            state.run_retry([self.line], engine="local", locations={self.line:1})
            ctx = translate.call_args.kwargs["contexts"][self.line]
            self.assertEqual(ctx["character"]["name"], "米歇尔")
            self.assertIn("少爷", str(ctx))
            state.run_retry([self.line], engine="local", locations={self.line:2})
            self.assertNotIn("character", translate.call_args.kwargs["contexts"][self.line])
            state.run_retry([self.line], engine="mt")
            self.assertNotIn("character", translate.call_args.kwargs["contexts"][self.line])

    def test_comic_changed_inputs_and_persisted_character_on_reorder(self):
        state = self.album()
        row = state.rows()[0]
        b = cm.Book(state)
        p = b.link(self.person(), row["id"], "voice")
        b.save(p)
        for sub, end in [("typeset_in",".png"),("out",".png"),("ocr_sidecars","_translations.txt")]:
            (state.work/sub/("a"+end)).rename(state.work/sub/("z"+end))
        fresh = image_text_review.ImageReview(state.work)
        self.assertEqual(cm.Book(fresh).context(row["id"], {})["character"]["name"], "米歇尔")
        page(state.work, "z", self.line, "olive")
        with self.assertRaises(ValueError):
            cm.Book(fresh).save(p, [row["id"]])
        fresh = image_text_review.ImageReview(state.work)
        # The name on the untouched third page is still a valid mention.
        self.assertFalse(any("character" in cm.Book(fresh).context(r["id"], {})
                             for r in fresh.rows() if r["source"] == self.line))

    def test_role_memory_is_an_explicit_separate_decision(self):
        state = self.album()
        a, b, c = state.rows()
        p = cm.Book(state).link(self.person(), a["id"], "voice")
        cm.Book(state).save(p)
        self.assertFalse(state.memory_records())
        self.assertFalse(state.state["overrides"])
        self.assertFalse(state.similar(a["id"])[0]["eligible"])
        with patch("translate_direct.load_local", return_value=("http://127.0.0.1:18136", "", "local")), \
             patch.object(local_qwen, "translate_chat", return_value=["本人在等少爷。"]) as request:
            state.retry(a["id"])
            self.assertIn("少爷",str(request.call_args.kwargs))
            state.retry(b["id"])
            self.assertNotIn("少爷",str(request.call_args.kwargs))
        cm.Book(state).remove(p["id"])
        self.assertFalse(cm.Book(state).people)
        cm.Book(state).undo()
        self.assertIn(p["id"],cm.Book(state).people)

    def test_whole_honorific_outranks_bare_name_without_assigning_the_voice(self):
        self.mapping["ミシェルさんは来ますか？"] = "米歇尔先生会来吗？"
        game = self.game()
        card = self.person(forms="ミシェルさん=米歇尔小姐|米歇尔先生\n私=本人|我")
        book = cm.Book(game)
        found = next(r for r in book.preview(card) if "さん" in r["source"])
        self.assertEqual(found["proposal"],"米歇尔小姐会来吗？")
        self.assertFalse(found["voice"])
        book.save(card)
        explicit = cm.Book(game).context(found["id"],{})["character"]
        self.assertEqual(explicit,{"terms":{"ミシェルさん":"米歇尔小姐"}})
        with patch.dict(os.environ,HANHUA_GLOSSARY="ミシェルさん=小米"):
            self.assertNotIn("character",cm.Book(game).context(found["id"],{}))

    def test_alias_is_never_extracted_from_a_longer_name_or_another_pronoun(self):
        self.events[1] = scene(1,self.name,"私たちはミシェルカの家にいます。")
        self.mapping["私たちはミシェルカの家にいます。"]="我们在米榭尔卡家。"
        book = cm.Book(self.game())
        p=self.person()
        self.assertFalse(any(r["eligible"] for r in book.preview(p) if "ミシェルカ" in r["source"]))

    def test_unknown_speakers_with_same_line_and_role_retries_are_isolated(self):
        g = self.game()
        p=self.person(auto=False)
        a,b,c=[r for r in g.rows() if r["source"]==self.line]
        book=cm.Book(g)
        p=book.link(p,a["id"],"voice")
        book.save(p)
        assignments=cm.Book(self.open_game()).initial({}, {self.line})
        self.assertEqual(len(assignments[self.line]),1)
        self.assertEqual(len(assignments[self.line][0][1]),1)
        self.assertEqual(assignments[self.line][0][0]["character"]["name"],"米歇尔")
        self.assertNotIn("character",cm.Book(g).context(b["id"],{}))
        with self.assertRaises(ValueError):
            cm.Book(g).link(p,c["id"],"voice")

    def test_manual_card_can_be_linked_even_when_the_line_has_no_name(self):
        st=self.album()
        a,b,c=st.rows()
        book=cm.Book(st)
        p=book.link(self.person(auto=False),a["id"],"voice")
        book.save(p)
        book=cm.Book(st)
        linked=book.link(p,b["id"],"voice")
        unlinked=book.link(linked,a["id"],"clear")
        book.save(unlinked)
        self.assertNotIn("character",cm.Book(st).context(a["id"],{}))
        self.assertIn("character",cm.Book(st).context(b["id"],{}))

    def test_one_sentence_with_two_people_must_not_lock_the_second_old_name(self):
        src = "東雲サクラと上野サクラだ。"
        self.events[1] = scene(1, "", src)
        self.mapping[src] = "是东云樱子和上野樱子。"
        first = self.person(source="東雲サクラ", target="东云樱", previous="东云樱子", forms="")
        second = self.person(source="上野サクラ", target="上野小樱", previous="上野樱子", forms="")
        game = self.game()
        album = self.album()
        page(album.work, "two", src, "pink")
        for state in [game, image_text_review.ImageReview(album.work)]:
            cm.Book(state).save(second)
            b = cm.Book(state)
            r = next(r for r in b.preview(first) if r["source"] == src)
            self.assertEqual(r["proposal"], "是东云樱和上野小樱。")
            b.save(first, [r["id"]])
            self.assertEqual(state.state["overrides"][r["id"]]["translation"], r["proposal"])
            cm.Book(state).undo()
            self.assertNotIn(r["id"], state.state["overrides"])

    def test_one_unresolved_name_blocks_partial_lock_and_later_card_warns(self):
        src = "ミシェルとユイに会う。"
        self.events[1] = scene(1,"",src)
        self.mapping[src] = "去见米榭尔和由依。"
        g = self.game()
        first, second = self.person(), self.person(source="ユイ", target="结衣", previous="", forms="")
        cm.Book(g).save(second)
        b = cm.Book(g)
        r = next(r for r in b.preview(first) if r["source"] == src)
        self.assertFalse(r["eligible"])
        cm.Book(g).undo()
        cm.Book(g).save(first, [r["id"]])
        cm.Book(g).save(second)
        locked = next(r for r in g.rows() if r["source"] == src)
        self.assertTrue(locked["locked"])
        self.assertEqual(locked["translation"], "去见米歇尔和由依。")
        self.assertIn("角色译名待核", locked["warnings"])

    def test_manual_alias_voice_and_nickname_mention_are_separate(self):
        self.events[1] = scene(1, "ミシェル", self.line, "A")
        self.events[2] = scene(2, "ミシェル", self.line, "B")
        other = "みっちゃんはどこ？"
        self.events[4] = scene(4, "シズカ", other)
        self.mapping[other] = "小米在哪？"
        g = self.game()
        b = cm.Book(g)
        p = self.person(source="高木ミシェル", auto=False,
                        forms="@ミシェル=米歇尔|米榭尔\n@みっちゃん=小雪|小米\n私=本人|我")
        a, z, _ = [r for r in g.rows() if r["source"] == self.line]
        c = next(r for r in g.rows() if r["source"] == other)
        p = b.link(p, a["id"], "voice")
        p = b.link(p, c["id"], "mention")
        b.save(p)
        b = cm.Book(self.open_game())
        self.assertEqual(b.context(a["id"], {})["character"]["terms"], {"私":"本人"})
        self.assertNotIn("character", b.context(z["id"], {}))
        self.assertEqual(b.context(c["id"], {})["character"], {"terms":{"みっちゃん":"小雪"}})
        self.assertIn("小雪在哪？", [r["proposal"] for r in b.preview(p)])
        with self.assertRaises(ValueError):
            b.link(p, c["id"], "voice")

    def test_shared_alias_cannot_steal_another_full_name_or_choice(self):
        src = "高木ミシェルと北川ミシェルを呼ぶ。"
        self.events[1] = scene(1, "", src)
        self.mapping[src] = "请高木米榭尔和北川米榭尔来。"
        self.events[1]["pages"][0]["list"].insert(-1, {"code":102, "indent":0,
            "parameters":[["高木ミシェルと話す","帰る"], -1,0,2,0]})
        self.mapping["高木ミシェルと話す"] = "与高木米榭尔交谈"
        g = self.game()
        forms = "@ミシェル=小雪|米榭尔"
        p = self.person(source="高木ミシェル", previous="高木米榭尔", target="高木雪", forms=forms)
        q = self.person(source="北川ミシェル", previous="北川米榭尔", target="北川月", forms=forms)
        cm.Book(g).save(p)
        cm.Book(g).save(q)
        b = cm.Book(g)
        r = next(r for r in g.rows() if r["source"] == src)
        self.assertEqual(b.context(r["id"], {})["character"]["terms"],
                         {"高木ミシェル":"高木雪","北川ミシェル":"北川月"})
        self.assertFalse(any(r["eligible"] for r in b.preview(p) if r["source"] == self.name))
        choice = next(r for r in b.preview(p) if r["kind"] == "choice")
        self.assertEqual(choice["proposal"], "与高木雪交谈")
        b.save(p, [choice["id"]])
        g.apply()
        commands = json.loads((self.dest/"data/Map001.json").read_text("utf8"))["events"][1]["pages"][0]["list"]
        self.assertEqual(commands[-2]["parameters"][0], ["与高木雪交谈", "帰る"])

    def test_removing_full_name_never_transfers_its_suffix_to_someone_else(self):
        self.mapping["山田ツバメです。"] = "我是山田燕。"
        self.mapping["ツバメです。"] = "我是燕。"
        album = self.album()
        page(album.work,"full","山田ツバメです。","orange")
        page(album.work,"short","ツバメです。","green")
        album = image_text_review.ImageReview(album.work)
        full = next(r["id"] for r in album.rows() if r["file"]=="full.png")
        short = next(r["id"] for r in album.rows() if r["file"]=="short.png")
        a = self.person(source="山田ツバメ",target="山田燕",forms="@ツバメ=小燕|燕")
        b = self.person(source="川口ツバメ",target="川口燕",forms="@ツバメ=小玉|燕")
        cm.Book(album).save(a)
        cm.Book(album).save(b)
        cm.Book(album).remove(a["id"])
        book = cm.Book(album)
        self.assertNotIn("character", book.context(full,{}))
        self.assertNotIn("character", book.context(short,{}))
        with self.assertRaises(ValueError):
            book.link(b,full,"mention")
        b = book.link(b,short,"mention")
        book.save(b)
        book = cm.Book(album)
        self.assertEqual(book.context(short,{})["character"]["terms"],{"ツバメ":"小玉"})
        self.assertEqual([r["id"] for r in book.preview(b) if r["eligible"]], [short])

    def test_actor_profile_nickname_and_renaming_event_share_only_confirmed_names(self):
        self.actor[1].update(nickname="みっちゃん", profile="ミシェルの冒険。")
        self.events[1]["pages"][0]["list"].insert(-1, {"code":320,"indent":0,"parameters":[1,self.name]})
        self.mapping.update({"みっちゃん":"小雪","ミシェルの冒険。":"米榭尔的冒险。"})
        game = self.game()
        role = self.person(forms="@みっちゃん=小米|小雪")
        book = cm.Book(game)
        role = book.link(role, next(r["id"] for r in game.rows() if r["source"]=="みっちゃん"), "mention")
        items = [r for r in book.preview(role) if r["eligible"] and
                 (r["kind"] == "actor_field" or r["location"].get("field") in ("nickname", "profile"))]
        self.assertCountEqual([r["proposal"] for r in items],["米歇尔","小米","米歇尔的冒险。"])
        book.save(role,[r["id"] for r in items])
        game.apply()
        actor = json.loads((self.dest/"data/Actors.json").read_text("utf8"))[1]
        self.assertEqual(actor["nickname"], "小米")
        self.assertEqual(actor["name"], "米榭尔")
        commands = json.loads((self.dest/"data/Map001.json").read_text("utf8"))["events"][1]["pages"][0]["list"]
        self.assertEqual(commands[-2]["parameters"], [1,"米歇尔"])

    def test_untrusted_input_and_user_drafts(self):
        with self.assertRaises(ValueError):
            self.person(forms="私=我\n私=本人")
        with self.assertRaises(ValueError):
            self.person(target=r"\V[9]")
        st=self.game()
        g=cm.Book(st)
        p=self.person()
        desired=[r["id"] for r in g.preview(p) if r["eligible"]]
        (self.dest/"data/Actors.json").write_text("[]","utf8")
        with self.assertRaises(ValueError):
            g.save(p,desired)
        self.assertFalse(st.state["overrides"])


if __name__ == "__main__":
    unittest.main()
