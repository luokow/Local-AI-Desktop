import unittest
from memory_window import source_difference


class DifferenceTests(unittest.TestCase):
    def test_changed_and_identical_sources(self):
        difference = source_difference("三枚持ってる", "二枚持ってる")
        self.assertIn("三", difference)
        self.assertIn("二", difference)
        self.assertIn("原文相同", source_difference("いいよ", "いいよ"))


if __name__ == "__main__":
    unittest.main()
