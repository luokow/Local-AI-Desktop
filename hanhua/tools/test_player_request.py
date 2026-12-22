"""Public behavior of the conservative player wording parser."""
import unittest

from player_request import parse_request


class PlayerRequestTests(unittest.TestCase):
    def test_parses_one_explicit_current_title_change(self):
        current = "主人，您回来了。"
        cases = (
            ("这个女仆称呼男主的时候，应该叫少爷，不要叫主人。", ("主人", "少爷", False)),
            ("把“主人”改成“少爷”", ("主人", "少爷", False)),
            ("只改这里，主人换成少爷", ("主人", "少爷", True)),
            ("别叫主人了，叫少爷", ("主人", "少爷", False)),
            ("以后她叫他少爷，不要再叫主人", ("主人", "少爷", False)),
            ("把「主人」改为『少爷』", ("主人", "少爷", False)),
        )
        for text, want in cases:
            with self.subTest(text=text):
                self.assertEqual(want, parse_request(text, current))

    def test_keeps_explicit_single_line_limits(self):
        current = "爸爸，您回来了。"
        cases = (
            ("只改这句，把爸爸改成老爸", ("爸爸", "老爸", True)),
            ("把爸爸改成老爸，只限这一次", ("爸爸", "老爸", True)),
            ("只改当前这一句，把爸爸改叫老爸", ("爸爸", "老爸", True)),
            ("不要统一，以后都不要改，把爸爸改成老爸", ("爸爸", "老爸", True)),
        )
        for text, want in cases:
            with self.subTest(text=text):
                self.assertEqual(want, parse_request(text, current))

    def test_refuses_ambiguous_or_non_instructional_wording(self):
        current = "主人，您回来了。"
        cases = (
            ("主人该怎么翻？", current),
            ("把主人改成少爷好吗", current),
            ("引用‘把主人改成少爷’的说法。", current),
            ("不要把主人改成少爷。", current),
            ("把主人改成少爷，再把小姐改成大小姐。", current),
            ("把主人改成少爷，然后别叫小姐。", current),
            ("把主人改成少爷。", "主人，主人，您回来了。"),
            ("主人叫少爷。", current),
            ("“把主人改成少爷”", current),
            ("如果把主人改成少爷。", current),
            ("假设把主人改成少爷。", current),
        )
        for text, translation in cases:
            with self.subTest(text=text, translation=translation):
                with self.assertRaises(ValueError):
                    parse_request(text, translation)


if __name__ == "__main__":
    unittest.main()
