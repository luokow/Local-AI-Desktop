"""Independently named controls must be discovered without editing the ledger."""
import unittest
from related_controls import compare, landing_overlap_errors, require_review_scope, require_scope


class RelatedControlTests(unittest.TestCase):
    def test_restored_chat_is_checked_before_the_new_home(self):
        from related_controls import restored_chat_errors
        item = dict(id='chat-draft', original='稿件甲', displayed='稿件甲',
                    details={'h': 222}, newId='new', retained='稿件甲', input='')
        self.assertEqual([], restored_chat_errors(item))
        for change in [dict(newId='chat-draft'), dict(displayed='旁稿'), dict(input='稿件甲'),
                       dict(retained=''), dict(details=None)]:
            with self.subTest(change=change):
                self.assertTrue(restored_chat_errors({**item, **change}))

    def setUp(self):
        self.rows = [dict(id=name, region='rail', x=10, w=170, iconX=28,
                          textX=44, centered=False, label=name) for name in ('Inbox', 'Notes', 'Search')]

    def test_sibling_without_shared_template(self):
        extra = dict(self.rows[0], id='NewDestination', textX=52)
        centered = dict(extra, id='Start', centered=True, textX=80)
        frame = {'home': [*self.rows, centered, extra]}
        groups, errors = compare(frame)
        self.assertIn(extra['id'], groups['home/rail'])
        self.assertIn(centered['id'], groups['home/independent'])
        self.assertTrue(any('NewDestination textX' in error for error in errors))
        extra['textX'] = 44
        self.assertEqual(compare(frame)[1], [])

    def test_padded_group_preserves_alignment_and_still_rejects_an_offset_icon(self):
        padded = [dict(row, id='Mode' + row['id'], groupInset=4, x=14, w=162, iconX=32, textX=48)
                  for row in self.rows]
        frame = {'left': [*self.rows, *padded]}
        self.assertEqual(compare(frame)[1], [])
        padded[0]['iconX'] += 4
        self.assertTrue(any('ModeInbox iconX' in error for error in compare(frame)[1]))

    def test_compact_rail_does_not_hide_mismatched_task_commands(self):
        rows = [dict(row, w=44, label='', textX=None) for row in self.rows]
        action = dict(id='OpenResult', region='footer', label='打开结果', icons=['open'], layers={})
        frames = {'wide': [*self.rows, action], 'stacked': [*rows, dict(action)]}
        groups, errors = compare(frames)
        self.assertEqual(errors, [])
        self.assertEqual(groups['footer/打开结果'], ['wide/OpenResult', 'stacked/OpenResult'])
        frames['stacked'][-1]['icons'] = []
        self.assertTrue(any('footer/打开结果' in error for error in compare(frames)[1]))

    def test_expanded_action_must_stay_on_the_command_row(self):
        close = dict(id="ExpandedEditorCloseButton", region="expanded", label="收起", y=586.667, h=40)
        start = dict(close, id="ExpandedEditorActionButton", label="生成视频", y=634.667)
        case = {"video-expanded": [*self.rows, close, start]}
        self.assertTrue(any("visible command row" in error for error in compare(case)[1]))
        start["y"] = close["y"]
        self.assertEqual(compare(case)[1], [])

    def test_action_in_another_entry(self):
        a = dict(id='Quick', region='composer', label='保存', icons=['check'], layers={'a':1})
        b = dict(a, id='Detail', region='expanded', icons=[])
        separate = dict(b, region='footer', id='Footer')
        frames = {'home':[*self.rows,a,separate], 'home-expanded':[*self.rows,b]}
        self.assertTrue(any('Detail' in error for error in compare(frames)[1]))
        b['icons'] = a['icons']
        self.assertEqual(compare(frames)[1], [])

    def test_image_editor_pair_is_required_and_checks_icon(self):
        from related_controls import evidence_errors
        normal = dict(id='ImageSubmit', region='composer', label='画一张', icons=['draw'],
                      layers={'Sheen': 1, 'Inset': 0})
        expanded = dict(id='ExpandedEditorActionButton', region='expanded', label='画一张',
                        icons=['draw'], layers={'Sheen': 1, 'Inset': 0}, y=200, h=40)
        close = dict(id='ExpandedEditorCloseButton', region='expanded', label='收起',
                     icons=[], layers={}, y=200, h=40)
        frames = {'image': [*self.rows, normal], 'image-expanded': [*self.rows, close, expanded]}
        def errors(sample):
            groups, _ = compare(sample)
            return evidence_errors(dict(frames=sample, groups=groups))
        self.assertFalse(any('image: no matching primary' in e for e in errors(frames)))
        missing = {k: v for k, v in frames.items() if not k.startswith('image')}
        missing['chat'] = self.rows
        self.assertTrue(any('image: no matching primary' in e for e in errors(missing)))
        expanded['icons'] = ['wrong']
        self.assertTrue(any('editor/画一张' in e and 'mismatch' in e for e in errors(frames)))
        expanded['icons'] = ['draw']
        self.assertFalse(any('editor/画一张' in e for e in errors(frames)))
        self.assertTrue(any('image: incomplete or inconsistent button feedback' in e for e in errors(frames)))

    def test_unrelated_command_cannot_stand_in_for_image_submit(self):
        from related_controls import evidence_errors
        other = dict(id='OtherCommand', region='composer', label='画一张', icons=[],
                     layers={'Sheen': 1, 'Inset': 0})
        expanded = dict(id='ExpandedEditorActionButton', region='expanded', label='画一张', icons=[],
                        layers={'Sheen': 1, 'Inset': 0}, y=200, h=40)
        close = dict(id='ExpandedEditorCloseButton', region='expanded', label='收起', icons=[],
                     layers={}, y=200, h=40)
        frames = {'image': [*self.rows, other], 'image-expanded': [*self.rows, close, expanded]}
        groups, _ = compare(frames)
        errors = evidence_errors(dict(frames=frames, groups=groups))
        self.assertTrue(any('image: no matching primary' in e for e in errors))

    def test_image_running_command_is_an_independent_state(self):
        idle = dict(id='ImageSubmit', region='composer', label='画一张', icons=['draw'], layers={'Sheen': 1})
        expanded = dict(id='ExpandedEditorActionButton', region='expanded', label='画一张',
                        icons=['draw'], layers={'Sheen': 1}, y=200, h=40)
        close = dict(id='ExpandedEditorCloseButton', region='expanded', label='收起', icons=[],
                     layers={}, y=200, h=40)
        running = dict(id='ImageSubmit', region='composer', label='返回生成', icons=['return'], layers={})
        frames = {'image': [*self.rows, idle], 'image-expanded': [*self.rows, close, expanded],
                  'image-running': [*self.rows, running]}
        self.assertEqual([], compare(frames)[1])
        # Both controls keep their normal IDs and visual style in this state.
        from related_controls import evidence_errors
        for label in ('返回生成', 'View progress'):
            idle['label'] = expanded['label'] = label
            groups, _ = compare(frames)
            errors = evidence_errors(dict(frames=frames, groups=groups))
            self.assertTrue(any('image: no matching primary' in e for e in errors), label)

    def test_horizontal_navigation_is_grouped_and_misalignment_fails(self):
        horizontal = [dict(id=name, region='rail', x=100 + index * 120, w=120,
                           y=12, h=36, iconX=120 + index * 120, textX=138 + index * 120,
                           centered=True, label=name)
                      for index, name in enumerate(('Chat', 'Video', 'Translate'))]
        groups, errors = compare({'top': horizontal})
        self.assertEqual(groups['top/rail'], ['Chat', 'Video', 'Translate'])
        self.assertEqual(errors, [])
        horizontal[2]['h'] = 42
        self.assertTrue(any('Translate h=' in error for error in compare({'top': horizontal})[1]))

    def test_only_paired_shortcut_option_may_overlap(self):
        module = dict(id='StarterModule_organize', x=80, y=500, w=140, h=42)
        option = dict(id='StarterOptions_organize', x=188, y=505, w=32, h=32)
        other = dict(id='MoreStarterModules', x=232, y=500, w=78, h=42)
        self.assertEqual(landing_overlap_errors([module, option, other]), [])
        option['x'] = 150
        self.assertTrue(any('reserve' in error for error in landing_overlap_errors([module, option, other])))
        option['x'] = 188
        other['x'] = 210
        self.assertTrue(any('MoreStarterModules' in error for error in landing_overlap_errors([module, option, other])))

    def test_foreign_pair_does_not_cover_new_editor(self):
        pair = dict(left="home", right="settings", shared_relations=["colors"], state_owners=["images"])
        change = dict(affected_surfaces=[dict(id="home"), dict(id="storyboard")],
                      paired_surfaces=[pair])
        with self.assertRaisesRegex(ValueError, "storyboard"):
            require_scope(change)
        change["paired_surfaces"].append(dict(pair, left="storyboard", right="video"))
        require_scope(change)

    def test_self_pair_and_blank_claim(self):
        pair = dict(left="edit", right="edit", shared_relations=["paper"], state_owners=["draft"])
        for bad in (pair, dict(pair, right="home", shared_relations=["  "])):
            with self.assertRaises(ValueError):
                require_scope(dict(affected_surfaces=[dict(id="edit")], paired_surfaces=[bad]))

    def test_empty_scope(self):
        for pairs in ([], [{}]):
            with self.assertRaises(ValueError):
                require_scope({'paired_surfaces':pairs})

    def test_review_routes_cannot_disappear_with_their_surface(self):
        ledger = {
            "affected_surfaces": [{"id": "game"}, {"id": "image"}],
            "paired_surfaces": [dict(left="game", right="image",
                                      shared_relations=["theme"], state_owners=["copy"])],
            "review_scope": {"entrypoints": [
                {"entry_id": "route-game", "acceptance_check": "game", "surface_ids": ["game"]},
                {"entry_id": "route-image", "acceptance_check": "image", "surface_ids": ["image"]},
            ]},
        }
        receipt = {"status": "PASS", "checks": {"game": {"rows": 2}, "image": {"capture": "page.png"}}}
        require_review_scope(ledger, ["route-game", "route-image"])
        require_review_scope(ledger, ["route-game", "route-image"], receipt)
        for empty in ({}, {"failure": ""}, {"failure": "window did not open"}):
            with self.assertRaisesRegex(ValueError, "passing receipt check: image"):
                require_review_scope(ledger, ["route-game", "route-image"],
                                     dict(receipt, checks={"game": {"rows": 2}, "image": empty}))
        omitted = dict(ledger, affected_surfaces=[{"id": "game"}], paired_surfaces=[],
                       review_scope={"entrypoints": [ledger["review_scope"]["entrypoints"][0]]})
        with self.assertRaisesRegex(ValueError, "unmapped routes route-image"):
            require_review_scope(omitted, ["route-game", "route-image"], receipt)

    def test_review_routes_cannot_share_one_receipt_check(self):
        ledger = {
            "affected_surfaces": [{"id": "game"}, {"id": "image"}],
            "paired_surfaces": [dict(left="game", right="image",
                                      shared_relations=["theme"], state_owners=["copy"])],
            "review_scope": {"entrypoints": [
                {"entry_id": "route-game", "acceptance_check": "review", "surface_ids": ["game"]},
                {"entry_id": "route-image", "acceptance_check": "review", "surface_ids": ["image"]},
            ]},
        }
        with self.assertRaisesRegex(ValueError, "share receipt checks"):
            require_review_scope(ledger, ["route-game", "route-image"])

    def test_theme_only_change_without_review_routes(self):
        # A theme-only change continues to use require_scope without declaring
        # a review route or spinning up the native review probe.
        ledger = dict(affected_surfaces=[dict(id="theme")], paired_surfaces=[
            dict(left="theme", right="shell", shared_relations=["palette"], state_owners=["selection"])])
        require_scope(ledger)
        require_review_scope(ledger, [])


if __name__ == '__main__':
    unittest.main()

