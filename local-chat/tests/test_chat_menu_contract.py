import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

XAML = Path(__file__).parents[1] / 'src/QwenLocalChat.WinUI/MainPage.xaml'
X = '{http://schemas.microsoft.com/winfx/2006/xaml}'
P = '{http://schemas.microsoft.com/winfx/2006/xaml/presentation}'
A = 'AutomationProperties.AutomationId'

class ChatMenuContract(unittest.TestCase):
    def test_reference_and_session_actions_remain_reachable_by_group(self):
        root = ET.parse(XAML).getroot()
        flyout = next(e for e in root.iter(P+'MenuFlyout') if e.get('Opening') == 'ConversationMenu_Opening')
        groups = {e.get(A): e for e in flyout if e.tag == P+'MenuFlyoutSubItem'}
        self.assertTrue({'ChatReferencesGroup', 'ChatWritingGroup', 'ChatSessionGroup', 'ChatVoiceGroup'} <= groups.keys())
        for group, ids in {
            'ChatReferencesGroup': {'ReferenceHistoryButton', 'ChatDocumentLibrary', 'ChatWebReadMenu'},
            'ChatWritingGroup': {'ChatRuleMenuButton', 'MemorySourcesMenu', 'ChatProgressMenuButton'},
            'ChatSessionGroup': {'ChatApiMenu', 'ExportConversationButton', 'ClearConversationButton'},
        }.items():
            self.assertTrue(ids <= {e.get(A) for e in groups[group]}, group)
        self.assertIn('ChatManuscriptMenuButton', {e.get(A) for e in flyout})

if __name__ == '__main__': unittest.main()
