import copy
import unittest

from rm_text_review import TextReview


class LocationWritebackTests(unittest.TestCase):
    def setUp(self):
        self.review = TextReview.__new__(TextReview)

    def put(self, data, loc, source):
        self.review._put_sentinel(data, loc, source, "__S__")

    def test_event_message_choice_scroll_speaker_and_actor(self):
        commands = [
            {"code": 101, "parameters": ["", 0, 0, 2, "話者"]}, {"code": 401, "parameters": ["本文"]},
            {"code": 102, "parameters": [["選択"], 0, 0, 2, 0]}, {"code": 105, "parameters": []},
            {"code": 405, "parameters": ["巻物"]}, {"code": 320, "parameters": [1, "役名"]},
        ]
        base = {"events": [None, {"id": 1, "pages": [{"list": commands}]}]}
        owner = "event:1:page:0"
        cases = [
            ({"kind": "speaker", "owner": owner, "index": 0}, "話者"),
            ({"kind": "message", "owner": owner, "index": 0, "count": 1}, "本文"),
            ({"kind": "choice", "owner": owner, "index": 2, "choice": 0}, "選択"),
            ({"kind": "scroll", "owner": owner, "index": 3, "count": 1}, "巻物"),
            ({"kind": "actor_field", "owner": owner, "index": 5}, "役名"),
        ]
        for loc, source in cases:
            data = copy.deepcopy(base); self.put(data, loc, source)
        bad = copy.deepcopy(base)
        with self.assertRaises(ValueError): self.put(bad, {"kind": "choice", "owner": owner, "index": 2, "choice": 0}, "别的")

    def test_system_terms_messages_and_database_locations(self):
        system = {"gameTitle": "題名", "terms": {"commands": ["命令"], "messages": {"x": "消息"}}}
        self.put(system, {"kind": "system", "field": "gameTitle"}, "題名")
        self.assertEqual(system["gameTitle"], "__S__")
        system = {"terms": {"commands": ["命令"], "messages": {"x": "消息"}}}
        self.put(system, {"kind": "terms", "group": "commands", "index": 0}, "命令")
        self.put(system, {"kind": "termMessage", "key": "x"}, "消息")
        db = [None, {"id": 1, "name": "剣"}]
        self.put(db, {"kind": "db", "id": 1, "field": "name"}, "剣")
        with self.assertRaises(ValueError): self.put(db, {"kind": "db", "id": 1, "field": "name"}, "剣")

    def test_display_event_and_common_event_names(self):
        data = {"displayName": "地図", "events": [None, {"id": 1, "name": "事件"}]}
        self.put(data, {"kind": "displayName"}, "地図")
        self.put(data, {"kind": "eventName", "eventId": 1}, "事件")
        common = [None, {"id": 2, "name": "共通"}]
        self.put(common, {"kind": "ceName", "eventId": 2}, "共通")


if __name__ == "__main__":
    unittest.main()
