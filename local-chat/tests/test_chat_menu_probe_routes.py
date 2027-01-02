import sys
import unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent / 'WorkspaceWindowProbe'))
from run import Client
from installed_release import InstalledClient

class Fake:
    expose = Client.expose_chat_menu_item
    def __init__(self, visible, expanded=None):
        self.visible, self.expanded, self.calls = set(visible), expanded or {}, []
    def req(self, name):
        assert name == 'interactive-rects'
        return {'bounds': {key: {} for key in self.visible}}
    def expand(self, group):
        self.calls.append(group)
        self.visible.update(self.expanded.get(group, set()))

class Routes(unittest.TestCase):
    def test_installed_export_path_uses_only_visible_actions(self):
        for target in ('ExportConversationButton', 'SaveLatestReplyButton'):
            for grouped in (False, True):
                with self.subTest(target=target, grouped=grouped):
                    group = 'ChatSessionGroup'
                    client = InstalledClient(None, None, None, (None, None))
                    actions = []
                    def request(action, key='', value=None):
                        if action == 'expand':
                            actions.append(key)
                            return
                        self.assertEqual(action, 'interactive-rects')
                        visible = group if grouped and not actions else target
                        return {'bounds': {visible: {}}}
                    client.request = request
                    self.assertEqual(client.expose_chat_menu_item(target), group if grouped else 'direct')
                    self.assertEqual(actions, [group] if grouped else [])

    def test_old_direct_route_does_not_expand(self):
        f = Fake({'ReferenceHistoryButton'})
        self.assertEqual(f.expose('ReferenceHistoryButton'), 'direct')
        self.assertEqual(f.calls, [])
    def test_new_route_expands_the_correct_group(self):
        f = Fake({'ChatReferencesGroup'}, {'ChatReferencesGroup': {'ReferenceHistoryButton'}})
        self.assertEqual(f.expose('ReferenceHistoryButton'), 'ChatReferencesGroup')
        self.assertEqual(f.calls, ['ChatReferencesGroup'])
    def test_missing_target_after_expansion_fails_without_retry(self):
        f = Fake({'ChatReferencesGroup'})
        with self.assertRaisesRegex(AssertionError, 'not exposed'): f.expose('ReferenceHistoryButton')
        self.assertEqual(f.calls, ['ChatReferencesGroup'])
    def test_missing_group_and_target_fails(self):
        with self.assertRaisesRegex(AssertionError, 'Neither direct'): Fake(set()).expose('ReferenceHistoryButton')

if __name__ == '__main__': unittest.main()
