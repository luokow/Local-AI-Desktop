"""Answer actions follow the persisted turn even during ListView recycling."""
from pathlib import Path
from unittest import TestCase, mock
import memory_receipts as probe


class AnswerButtonTests(TestCase):
    def setUp(self):
        self.session = dict(activeId="Here", sessions=[
            dict(id="Other", history=[dict(role="assistant", turnId="sibling")]),
            dict(id="Here", history=[dict(role="assistant", turnId="previous"),
                                     dict(role="assistant", turnId="latest")])])
        patcher = mock.patch.object(probe.run, "get", return_value=self.session)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.client = mock.Mock(dir=Path("private"))

    def bounds(self, latest=None):
        visible = dict(TranscriptList=dict(x=145, y=214, w=870, h=365),
                       AnswerEvidenceButton_previous=dict(x=538, y=2030, w=32, h=32))
        if latest is not None:
            visible["AnswerEvidenceButton_latest"] = dict(x=538, y=latest, w=32, h=32)
        return dict(bounds=visible)

    def test_old_row_exists_before_the_newest_row_is_materialized(self):
        self.client.req.side_effect = [self.bounds(), {}, self.bounds(527)]
        self.assertEqual("AnswerEvidenceButton_latest",
                         probe._last_answer_control(self.client, "AnswerEvidenceButton"))
        self.client.req.assert_any_call("scroll-transcript-bottom")

    def test_visible_current_row_does_not_need_scrolling(self):
        self.client.req.return_value = self.bounds(452)
        self.assertEqual("AnswerEvidenceButton_latest",
                         probe._last_answer_control(self.client, "AnswerEvidenceButton"))
        self.client.req.assert_called_once_with("rects")

    def test_missing_current_button_cannot_pass_using_a_different_answer(self):
        self.client.req.return_value = self.bounds()
        with mock.patch.object(probe.time, "monotonic", side_effect=[0, 7]):
            with self.assertRaisesRegex(AssertionError, "AnswerEvidenceButton_latest"):
                probe._last_answer_control(self.client, "AnswerEvidenceButton")
