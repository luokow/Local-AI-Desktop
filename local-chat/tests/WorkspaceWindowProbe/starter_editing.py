"""Check shortcut creation, action selection, editor drafts and independent files."""
import argparse
import tempfile
from pathlib import Path
import run
from workspace_details import until
from settings_layout import open_settings, wait_for_settled_bounds
from operations import wait_for_workspace


def open_shortcuts(c):
    open_settings(c)
    c.click('StarterSettingsSectionItem')
    wait_for_settled_bounds(c, 'StarterWorkspacePicker')


def leave_settings(c):
    c.click('CloseSettingsButton')
    until(lambda: 'CloseSettingsButton' not in c.req('rects')['bounds'])


def home_edit(c, key, *, name=None, prompt=None, action=None):
    c.click('StarterOptions_' + key)
    c.click('HomeShortcutEdit_' + key)
    until(lambda: c.info('HomeShortcutName')['enabled'])
    if name is not None:
        c.set_value('HomeShortcutName', name)
    if prompt is not None:
        c.set_value('HomeShortcutPrompt', prompt)
    if action is not None:
        c.popup_select('HomeShortcutAction', action)
    c.req('dialog-choice', 'primary')
    until(lambda: 'HomeShortcutName' not in c.req('rects')['bounds'])
    wait_for_settled_bounds(c, 'StarterModule_' + key)


def verify_interleaved(c, data, receipt):
    # The settings editor survives closing Settings. Changing one field here
    # must not roll back a newer field saved on the landing page.
    path = data / 'starter-modules.json'
    open_shortcuts(c)
    c.set_value('StarterModuleNameSetting', '整理行程')
    leave_settings(c)
    home_edit(c, 'organize', prompt='按日期列出行程。')
    assert run.get(path)['BuiltIns']['organize']['Prompt'] == '按日期列出行程。'
    open_shortcuts(c)
    assert c.req('value', 'StarterModuleNameSetting')['value'] == '整理行程'
    shown = c.req('value', 'StarterModulePromptSetting')['value']
    c.click('SaveStarterModuleButton')
    saved = run.get(path)['BuiltIns']['organize']
    leave_settings(c)
    c.click('StarterModule_organize')
    inserted = c.req('value', 'MessageInput')['value'].strip()
    receipt['mergedShortcut'] = dict(shown=shown, stored=saved, actual=inserted)
    assert saved['Name'] == '整理行程' and shown == saved['Prompt'] == inserted == '按日期列出行程。', receipt['mergedShortcut']
    c.req('set', 'MessageInput', '')


def verify_conflicts(c, data, receipt):
    path = data / 'starter-modules.json'
    for use_saved in (True, False):
        open_shortcuts(c)
        c.set_value('StarterModuleNameSetting', '行程笔记' if use_saved else '合并行程')
        draft = '设置中的第一稿' if use_saved else '设置中的第二稿'
        other = '首页中的第一稿' if use_saved else '首页中的第二稿'
        c.set_value('StarterModulePromptSetting', draft)
        leave_settings(c)
        home_edit(c, 'organize', prompt=other)
        open_shortcuts(c)
        assert c.req('value', 'StarterModulePromptSetting')['value'] == draft
        assert not c.info('SaveStarterModuleButton')['enabled'], 'One click would overwrite a conflicting home edit'
        assert other in c.req('value', 'StarterConflictSummary')['value']
        # Visiting another tab must not silently accept the conflict.
        c.click('GeneralSettingsSectionItem')
        c.click('StarterSettingsSectionItem')
        wait_for_settled_bounds(c, 'StarterWorkspacePicker')
        assert not c.info('SaveStarterModuleButton')['enabled']
        c.click('UseSavedShortcutFields' if use_saved else 'KeepDraftShortcutFields')
        assert c.req('value', 'StarterModulePromptSetting')['value'] == (other if use_saved else draft)
        assert run.get(path)['BuiltIns']['organize']['Prompt'] == other
        c.click('SaveStarterModuleButton')
        saved = run.get(path)['BuiltIns']['organize']
        assert saved['Prompt'] == (other if use_saved else draft)
        assert saved['Name'] == ('行程笔记' if use_saved else '合并行程')
        leave_settings(c)
    receipt['conflictChoices'] = ['saved', 'draft']


def verify_removed(c, data, receipt):
    # A draft for a shortcut deleted from Home cannot be attached to the next item.
    open_shortcuts(c)
    c.set_value('StarterModuleNameSetting', '保留为新稿')
    c.set_value('StarterModulePromptSetting', '这份稿子不能挂到下一个模块。')
    leave_settings(c)
    c.click('StarterOptions_organize')
    c.click('HomeShortcutDelete_organize')
    c.req('dialog-choice', 'primary')
    until(lambda: 'StarterModule_organize' not in c.req('rects')['bounds'])
    open_shortcuts(c)
    name = c.req('value', 'StarterModuleNameSetting')['value']
    assert name == '保留为新稿', ('Draft disappeared after home removal', name)
    assert '新模块' in c.req('value', 'StarterModuleDraftStatus')['value']
    c.click('SaveStarterModuleButton')
    saved = run.get(data / 'starter-modules.json')
    assert saved['BuiltIns']['organize']['Removed'] and 'polish' not in saved['BuiltIns']
    assert saved['Custom'][-1]['Name'] == name and saved['Custom'][-1]['Prompt'] == '这份稿子不能挂到下一个模块。'
    receipt['rescued'] = saved['Custom'][-1]['Id']
    leave_settings(c)


def verify_targets(c, data, receipt):
    path = data / 'starter-modules.json'
    open_shortcuts(c)
    for key, name in [('organize', '甲的整理'), ('polish', '乙的润色')]:
        if key == 'polish':
            c.popup_select('StarterModulePicker', key)
        c.set_value('StarterModuleNameSetting', name)
        c.click('SaveStarterModuleButton')
    before = path.read_bytes()
    c.popup_select('StarterBuiltinPicker', 'organize')
    c.click('RestoreStarterModuleButton')
    confirm = 'ConfirmRestoreStarterModuleButton'
    assert confirm in c.req('rects')['bounds']
    c.popup_select('StarterBuiltinPicker', 'polish')
    assert c.req('selected', 'StarterBuiltinPicker')['id'] == 'polish'
    assert confirm not in c.req('rects')['bounds'], 'Old restore still active after changing the target'
    assert path.read_bytes() == before
    c.click('RestoreStarterModuleButton')
    c.click(confirm)
    saved = run.get(path)['BuiltIns']
    assert saved['organize']['Name'] == '甲的整理' and 'polish' not in saved
    receipt['restoreRetargeted'] = True
    c.popup_select('StarterModulePicker', 'organize')
    leave_settings(c)


def verify_confirmations(c, data, receipt):
    open_shortcuts(c)
    c.set_value('StarterModuleNameSetting', '两种不同的操作')
    c.click('SaveStarterModuleButton')
    before = (data / 'starter-modules.json').read_bytes()
    delete = 'ConfirmDeleteStarterModuleButton'
    restore = 'ConfirmRestoreStarterModuleButton'
    c.click('DeleteStarterModuleButton')
    assert delete in c.req('rects')['bounds']
    c.click('RestoreStarterModuleButton')
    bounds = c.req('rects')['bounds']
    assert restore in bounds and delete not in bounds, 'Both destructive confirmations visible'
    c.click('DeleteStarterModuleButton')
    bounds = c.req('rects')['bounds']
    assert delete in bounds and restore not in bounds
    c.click('CancelDeleteStarterModuleButton')
    c.set_value('StarterModuleNameSetting', '未保存修改')
    assert not c.info('DeleteStarterModuleButton')['enabled']
    c.click('DiscardStarterModuleButton')
    assert (data / 'starter-modules.json').read_bytes() == before
    receipt['exclusiveConfirmations'] = True
    leave_settings(c)


def verify_validation(c, data, receipt):
    open_shortcuts(c)
    name = c.req('value', 'StarterModuleNameSetting')['value']
    c.set_value('StarterModuleNameSetting', '')
    c.click('SaveStarterModuleButton')
    def warning():
        return c.req('value', 'StarterModuleFeedback')['value'] if 'StarterModuleFeedback' in c.req('rects')['bounds'] else ''
    assert '请填写模块名称' in warning()
    c.set_value('StarterModuleNameSetting', name)
    assert not c.info('SaveStarterModuleButton')['enabled']
    c.popup_select('StarterModulePicker', 'polish')
    assert c.req('selected', 'StarterModulePicker')['id'] == 'polish'
    assert not warning(), ('Validation error leaked across modules', warning())
    c.popup_select('StarterModulePicker', 'organize')
    leave_settings(c)
    receipt['validationReset'] = True


def verify_home_validation(c, data, receipt):
    c.click('StarterOptions_organize')
    c.click('HomeShortcutEdit_organize')
    until(lambda: c.info('HomeShortcutName')['enabled'])
    c.set_value('HomeShortcutName', '')
    c.click('PrimaryButton')
    until(lambda: 'HomeShortcutFeedback' in c.req('interactive-rects')['bounds'])
    assert '请填写模块名称' in c.req('value', 'HomeShortcutFeedback')['value']
    c.set_value('HomeShortcutName', '合法的新名称')
    assert 'HomeShortcutFeedback' not in c.req('interactive-rects')['bounds'], 'Corrected home form still shows error'
    c.req('dialog-choice', 'cancel')
    wait_for_settled_bounds(c, 'StarterModule_organize')
    receipt['homeValidationReset'] = True


def verify_media_merge(c, data, receipt):
    # Video and localization have an action picker in addition to text. The
    # same built-in id can execute a different action after an edit on Home.
    outcomes = {}
    for workspace, key, name, action in (
        ('Video', 'video-prompt', '指定单图', 'video-image'),
        ('Hanhua', 'hanhua-game', '只选一张图', 'hanhua-single-image'),
    ):
        c.click(workspace + 'ModeItem')
        if workspace == 'Hanhua':
            # The primary picker already covers the current type. Switch type
            # to expose the original built-in and exercise the same merge.
            wait_for_settled_bounds(c, 'HomeImageKind')
            assert 'StarterModule_hanhua-game' not in c.req('rects')['bounds']
            c.click('HomeImageKind')
        wait_for_settled_bounds(c, 'StarterModule_' + key)
        open_shortcuts(c)
        if c.req('selected', 'StarterWorkspacePicker')['id'] != workspace:
            c.popup_select('StarterWorkspacePicker', workspace)
        assert c.req('selected', 'StarterModulePicker')['id'] == key
        c.set_value('StarterModuleNameSetting', name)
        leave_settings(c)
        home_edit(c, key, action=action)
        file = data / (workspace.lower() + '-starter-modules.json')
        assert run.get(file)['BuiltIns'][key]['Action'] == action
        open_shortcuts(c)
        selected = c.req('selected', 'StarterActionPicker')['id']
        c.click('SaveStarterModuleButton')
        saved = run.get(file)['BuiltIns'][key]
        assert saved['Name'] == name and saved.get('Action') == selected == action, (workspace, saved, selected)
        leave_settings(c)
        c.click('StarterModule_' + key)
        assert run.drive_native_file_picker(c) == 'cancelled'
        wait_for_settled_bounds(c, 'StarterModule_' + key)
        outcomes[workspace] = saved
    receipt['mergedActions'] = outcomes


def verify_pin_failure(c, data, receipt):
    import win32file
    open_shortcuts(c)
    c.set_value('StarterModuleNameSetting', '先保留这一项')
    c.click('SaveStarterModuleButton')
    path = data / 'starter-modules.json'
    c.set_value('StarterModuleNameSetting', '锁定期间的独立草稿')
    lock = win32file.CreateFile(str(path), win32file.GENERIC_READ, 0, None, win32file.OPEN_EXISTING, 0, None)
    try:
        c.toggle('StarterPinnedSetting')
        assert '无法更新' in c.req('value', 'StarterModuleFeedback')['value']
        pinned = c.toggle_state('StarterPinnedSetting')['isOn']
    finally:
        lock.Close()
    assert not run.get(path)['BuiltIns']['organize']['Pinned']
    assert not pinned, 'Pin toggle reports success although the write failed'
    c.toggle('StarterPinnedSetting')
    assert run.get(path)['BuiltIns']['organize']['Pinned']
    assert c.req('value', 'StarterModuleNameSetting')['value'] == '锁定期间的独立草稿'
    assert '无法更新' not in c.req('value', 'StarterModuleFeedback')['value']
    c.toggle('StarterPinnedSetting')
    c.click('DiscardStarterModuleButton')
    leave_settings(c)
    receipt['pinRetry'] = True


def verify(c, root, out, receipt):
    data = root / 'local-chat/data'
    files = [data / name for name in ['starter-modules.json', 'video-starter-modules.json', 'hanhua-starter-modules.json']]
    def visible(key):
        return key in c.req('rects')['bounds']

    def value(key):
        return c.req('value',key)['value']

    def choose(key, tag):
        c.popup_select(key,tag)
        until(lambda: c.req('selected',key)['id']==tag)

    def stored_builtin(path, identifier):
        return run.get(path).get('BuiltIns', {}).get(identifier)

    def home_chat_order():
        present = c.req('rects')['bounds']
        found = [(box['x'], identifier) for identifier in ('organize', 'polish', 'compare')
                 if (box := present.get('StarterModule_' + identifier))]
        assert len(found) == 3, present.keys()
        return [identifier for _, identifier in sorted(found)]

    c.start()
    wait_for_workspace(c)
    c.resize('maximize',0)
    open_settings(c)
    c.click('StarterSettingsSectionItem')
    wait_for_settled_bounds(c,'StarterWorkspacePicker')

    # A restore confirmation belongs to the state which opened it.  Editing a
    # different module while it is open must invalidate that pending action,
    # rather than redirecting the later Save to the restored module.
    c.set_value('StarterModuleNameSetting','恢复保护的续写')
    c.click('SaveStarterModuleButton')
    choose('StarterModulePicker','polish')
    choose('StarterBuiltinPicker','organize')
    c.click('RestoreStarterModuleButton')
    assert visible('ConfirmRestoreStarterModuleButton')
    c.set_value('StarterModuleNameSetting','只给润色的新标题')
    c.set_value('StarterModulePromptSetting','只给润色的提示词')
    until(lambda: not visible('ConfirmRestoreStarterModuleButton'))
    assert c.req('selected','StarterModulePicker')['id'] == 'polish'
    c.click('SaveStarterModuleButton')
    assert stored_builtin(files[0], 'organize')['Name'] == '恢复保护的续写'
    assert stored_builtin(files[0], 'polish')['Name'] == '只给润色的新标题'
    assert stored_builtin(files[0], 'polish')['Prompt'] == '只给润色的提示词'

    # The ordinary, unchanged confirmation must still restore its intended
    # built-in module.  The inverse order (edit before asking) must remain
    # blocked rather than silently dropping the draft.
    choose('StarterBuiltinPicker','organize')
    c.click('RestoreStarterModuleButton')
    assert visible('ConfirmRestoreStarterModuleButton')
    c.click('ConfirmRestoreStarterModuleButton')
    until(lambda: c.req('selected','StarterModulePicker')['id'] == 'organize')
    assert stored_builtin(files[0], 'organize') is None
    choose('StarterModulePicker','polish')
    c.set_value('StarterModuleNameSetting','编辑优先的润色')
    choose('StarterBuiltinPicker','organize')
    c.click('RestoreStarterModuleButton')
    assert not visible('ConfirmRestoreStarterModuleButton')
    assert '未保存' in value('StarterModuleSelectionFeedback')
    c.click('DiscardStarterModuleButton')

    # Confirmation cancellation and a manually restored value must leave the
    # editor in a usable saved state, not retain a stale warning.
    c.click('DeleteStarterModuleButton')
    assert visible('CancelDeleteStarterModuleButton')
    c.click('CancelDeleteStarterModuleButton')
    until(lambda: not visible('CancelDeleteStarterModuleButton'))
    assert '请确认' not in value('StarterModuleFeedback')
    name = value('StarterModuleNameSetting')
    c.set_value('StarterModuleNameSetting', name + '备用')
    c.click('NewStarterModuleButton')
    assert '未保存' in value('StarterModuleSelectionFeedback')
    c.set_value('StarterModuleNameSetting', name)
    until(lambda: not c.info('SaveStarterModuleButton')['enabled'])
    assert not c.info('DiscardStarterModuleButton')['enabled']
    assert not visible('StarterModuleSelectionFeedback')
    choose('StarterModulePicker','compare')

    # Boundary arrows are unavailable when the row cannot move inside its
    # visible pin group; a normal unpinned move changes the actual x-order on
    # the home page (rather than an order reconstructed from expected ids).
    choose('StarterModulePicker','organize')
    assert not c.info('MoveStarterModuleUpButton')['enabled']
    c.toggle('StarterPinnedSetting')
    assert c.toggle_state('StarterPinnedSetting')['isOn']
    assert not c.info('MoveStarterModuleDownButton')['enabled']
    c.toggle('StarterPinnedSetting')
    assert not c.toggle_state('StarterPinnedSetting')['isOn']
    choose('StarterModulePicker','compare')
    assert c.info('MoveStarterModuleUpButton')['enabled']
    c.click('MoveStarterModuleUpButton')
    c.click('CloseSettingsButton')
    until(lambda: not visible('CloseSettingsButton'))
    assert home_chat_order() == ['organize', 'compare', 'polish']
    c.click('StarterModule_polish')
    assert '只给润色的提示词' in value('MessageInput')
    c.req('set', 'MessageInput', '')
    open_settings(c)
    c.click('StarterSettingsSectionItem')
    wait_for_settled_bounds(c,'StarterWorkspacePicker')
    chat_after_editor = files[0].read_bytes()

    choose('StarterWorkspacePicker','Video')
    assert visible('StarterActionPicker')

    # The same stale-confirmation sequence must not turn the text shortcut
    # into an image shortcut.  Disk readback protects both edited ids and the
    # action which the welcome-page button will dispatch.
    c.set_value('StarterModuleNameSetting','已改文生')
    c.click('SaveStarterModuleButton')
    choose('StarterModulePicker','video-image')
    choose('StarterBuiltinPicker','video-prompt')
    c.click('RestoreStarterModuleButton')
    assert visible('ConfirmRestoreStarterModuleButton')
    c.set_value('StarterModuleNameSetting','图生-独立草稿')
    until(lambda: not visible('ConfirmRestoreStarterModuleButton'))
    c.click('SaveStarterModuleButton')
    # Built-ins only persist an override when the action differs from the catalog.
    assert stored_builtin(files[1], 'video-prompt')['Name'] == '已改文生'
    assert stored_builtin(files[1], 'video-prompt').get('Action', 'video-prompt') == 'video-prompt'
    assert stored_builtin(files[1], 'video-image')['Name'] == '图生-独立草稿'
    assert stored_builtin(files[1], 'video-image').get('Action', 'video-image') == 'video-image'

    c.click('NewStarterModuleButton')
    c.set_value('StarterModuleNameSetting','自定义镜头 ')
    c.set_value('StarterModulePromptSetting','林间小路，保持固定机位。')
    choose('StarterActionPicker','video-frames')
    c.popup_select('StarterWorkspacePicker','Hanhua')
    assert c.req('selected','StarterWorkspacePicker')['id']=='Video'
    assert value('StarterModulePromptSetting')=='林间小路，保持固定机位。'
    assert '未保存' in value('StarterModuleSelectionFeedback')
    c.click('SaveStarterModuleButton')
    until(lambda: files[1].exists())
    c.toggle('StarterPinnedSetting')
    until(lambda: run.get(files[1])['Custom'][-1]['Pinned'])
    video = run.get(files[1])['Custom'][-1]
    assert video['Action']=='video-frames' and video['Prompt']=='林间小路，保持固定机位。'
    assert video['Name'] == '自定义镜头'
    assert value('StarterModuleNameSetting') == '自定义镜头'
    assert not c.info('SaveStarterModuleButton')['enabled']
    saved = files[1].read_bytes()
    choose('StarterWorkspacePicker','Hanhua')
    assert not visible('StarterModulePromptSetting') and visible('StarterActionPicker')
    c.click('NewStarterModuleButton')
    c.set_value('StarterModuleNameSetting','翻译封面')
    choose('StarterActionPicker','hanhua-single-image')
    c.click('SaveStarterModuleButton')
    until(lambda: files[2].exists())
    item = run.get(files[2])['Custom'][0]
    assert item['Action']=='hanhua-single-image' and not item['Prompt']
    c.shot(out/'settings.png')
    c.click('CloseSettingsButton')
    until(lambda: not visible('CloseSettingsButton'))
    c.click('HanhuaModeItem')
    key='StarterModule_'+item['Id']
    until(lambda: visible(key))
    c.click(key)
    assert run.drive_native_file_picker(c)=='cancelled'
    wait_for_settled_bounds(c,key)
    c.click('StarterOptions_'+item['Id'])
    copy = 'HomeShortcutCopy_'+item['Id']
    until(lambda: c.info(copy)['enabled'])
    c.click(copy)
    until(lambda: c.info('HomeShortcutName')['enabled'])
    assert c.req('selected','HomeShortcutAction')['id']==item['Action']
    c.set_value('HomeShortcutName','另一张封面')
    c.req('dialog-choice','primary')
    until(lambda: len(run.get(files[2])['Custom'])==2)
    assert run.get(files[2])['Custom'][1]['Action']==item['Action']
    c.click('VideoModeItem')
    # The stock image route is owned by the welcome card.  A saved built-in
    # edit can carry a prompt, so it must remain a separate shortcut.
    until(lambda: visible('StarterModule_video-image'))
    c.click('StarterModule_video-image')
    assert run.drive_native_file_picker(c)=='cancelled'
    wait_for_settled_bounds(c, 'StarterModule_video-image')
    key = 'StarterModule_'+video['Id']
    until(lambda: visible(key))
    c.shot(out/'video.png')
    c.set_value('StudioHomePrompt','手写草稿')
    c.click(key)
    assert run.drive_native_file_picker(c)=='cancelled'
    run.wait_value(c,'StudioHomePrompt','手写草稿')
    assert files[1].read_bytes()==saved
    assert files[0].read_bytes()==chat_after_editor
    # Wait for the native picker's owner to finish cancelling before the next click.
    wait_for_settled_bounds(c, 'StarterModule_video-prompt')
    c.click('StarterModule_video-prompt')
    try:
        until(lambda: visible('VideoPromptInput') and visible('StartVideoButton'))
    except AssertionError:
        c.shot(out/'unexpected-video.png')
        receipt['unexpected'] = list(c.req('rects')['bounds'])
        raise
    assert not visible('StudioHomeCard') and not visible('CancelVideoButton')
    receipt.update(homeTextDraft=True, chatPrompt=True, video=video,translation=item,protectedDraft=True,copy=True,
                   restoreLifecycle=True,feedbackLifecycle=True,homeCoordinateOrder=True)


def verify_recovery(c, root, out, receipt):
    data = root / 'local-chat/data'
    chat = data / 'starter-modules.json'
    video = data / 'video-starter-modules.json'
    image = data / 'image-starter-modules.json'
    hanhua = data / 'hanhua-starter-modules.json'
    custom = 'custom-0123456789abcdef0123456789abcdef'

    def damaged(_):
        for path in (chat, video, image, hanhua):
            path.write_bytes(b'{"Version":1,"BuiltIns":{},"Custom":[],"note":"\xff"}')

    c.start(damaged)
    wait_for_workspace(c)
    c.resize('maximize', 0)
    open_shortcuts(c)
    assert c.req('value', 'StarterModuleNameSetting')['value'] == '续写小说'
    c.set_value('StarterModuleNameSetting', '手改续写')
    c.set_value('StarterModulePromptSetting', '保留我的草稿')
    leave_settings(c)
    c.click('StarterOptions_organize')
    c.click('HomeShortcutDelete_organize')
    until(lambda: c.info('PrimaryButton')['enabled'])
    run.put(chat, dict(Version=1, BuiltIns={'organize': {'Prompt': '甲的整理稿'}},
                       Custom=[dict(Id=custom, Name='续写小说', Prompt='乙的自选内容')]))
    before = chat.read_bytes()
    c.req('dialog-choice', 'primary')
    until(lambda: 'PrimaryButton' not in c.req('rects')['bounds'])
    assert chat.read_bytes() == before, 'Confirmation deleted a different recovered shortcut'
    until(lambda: c.info('StarterModule_organize')['accessibleName'] == '整理笔记')

    open_shortcuts(c)
    assert '新模块' in c.req('value', 'StarterModuleDraftStatus')['value']
    assert c.req('value', 'StarterModuleNameSetting')['value'] == '手改续写'
    assert c.req('value', 'StarterModulePromptSetting')['value'] == '保留我的草稿'
    assert not c.info('DeleteStarterModuleButton')['enabled']
    c.click('SaveStarterModuleButton')
    saved = run.get(chat)
    assert saved['BuiltIns']['organize']['Prompt'] == '甲的整理稿'
    assert [(item['Name'], item['Prompt']) for item in saved['Custom']] == [
        ('续写小说', '乙的自选内容'), ('手改续写', '保留我的草稿')]
    assert saved['Custom'][0]['Id'] == custom and saved['Custom'][1]['Id'] != custom

    # An unchanged video label can hide a different action. The temporary
    # picker would restore it without first asking to overwrite the edits.
    c.popup_select('StarterWorkspacePicker', 'Video')
    assert c.req('selected', 'StarterBuiltinPicker')['id'] == 'video-prompt'
    run.put(video, dict(Version=1, BuiltIns={'video-prompt': {'Action': 'video-frames'}}, Custom=[]))
    original = video.read_bytes()
    c.click('RestoreStarterModuleButton')
    assert video.read_bytes() == original
    assert 'ConfirmRestoreStarterModuleButton' not in c.req('rects')['bounds']
    assert c.req('selected', 'StarterBuiltinPicker').get('id') is None
    c.popup_select('StarterModulePicker', 'video-prompt')
    assert c.req('selected', 'StarterActionPicker')['id'] == 'video-frames'
    c.popup_select('StarterBuiltinPicker', 'video-prompt')
    c.click('RestoreStarterModuleButton')
    assert 'ConfirmRestoreStarterModuleButton' in c.req('rects')['bounds']
    c.click('CancelRestoreStarterModuleButton')

    # A pin on an unchanged shortcut must keep both the selection and draft.
    c.popup_select('StarterWorkspacePicker', 'Image')
    c.set_value('StarterModuleNameSetting', '肖像手稿')
    run.put(image, dict(Version=1, BuiltIns={'image-anime': {'Prompt': '独立提示词'}}, Custom=[]))
    c.toggle('StarterPinnedSetting')
    assert c.req('selected', 'StarterModulePicker')['id'] == 'image-portrait'
    assert c.toggle_state('StarterPinnedSetting')['isOn']
    assert c.req('value', 'StarterModuleNameSetting')['value'] == '肖像手稿'
    pinned = run.get(image)['BuiltIns']
    assert pinned['image-portrait']['Pinned'] and pinned['image-anime']['Prompt'] == '独立提示词'
    c.click('DiscardStarterModuleButton')
    leave_settings(c)

    # The dialog survives a failed save. It must not retry the old ID against
    # the now-refreshed controller, even after the user changes the text again.
    c.click('HanhuaModeItem')
    wait_for_settled_bounds(c, 'StarterOptions_hanhua-single-image')
    c.click('StarterOptions_hanhua-single-image')
    c.click('HomeShortcutEdit_hanhua-single-image')
    until(lambda: c.info('HomeShortcutName')['enabled'])
    c.set_value('HomeShortcutName', '单图备稿')
    run.put(hanhua, dict(Version=1, BuiltIns={'hanhua-single-image': {'Name': '自选单图'}}, Custom=[]))
    before = hanhua.read_bytes()
    c.click('PrimaryButton')
    until(lambda: 'HomeShortcutFeedback' in c.req('interactive-rects')['bounds'])
    assert c.req('value', 'HomeShortcutName')['value'] == '单图备稿'
    c.set_value('HomeShortcutName', '继续修改')
    assert not c.req('dialog-primary-enabled')['enabled'] and hanhua.read_bytes() == before
    c.req('dialog-choice', 'cancel')
    assert c.info('StarterModule_hanhua-single-image')['accessibleName'] == '自选单图'
    c.stop()
    reopened = run.Client(c.exe, root, False)
    reopened.extra_env = c.extra_env
    try:
        reopened.start(preserve_settings=True)
        wait_for_workspace(reopened)
        reopened.resize('maximize', 0)
        open_shortcuts(reopened)
        for key, prompt in [('organize', '甲的整理稿'), (custom, '乙的自选内容'),
                            (saved['Custom'][1]['Id'], '保留我的草稿')]:
            reopened.popup_select('StarterModulePicker', key)
            assert reopened.req('value', 'StarterModulePromptSetting')['value'] == prompt
    finally:
        reopened.stop()
    assert video.read_bytes() == original and run.get(chat) == saved
    receipt['recoveredShortcuts'] = dict(legacy='organize', custom=custom, draft=saved['Custom'][1]['Id'])


def verify_round_trips(c, root, out, receipt):
    data = root / 'local-chat/data'
    c.start(lambda folder: run.put(folder / 'local-chat/data/appearance.json',
                                  dict(PaletteId='folio', ArtworkId='folio')))
    wait_for_workspace(c)
    c.resize('maximize', 0)
    verify_interleaved(c, data, receipt)
    c.resize(940, 740)
    verify_conflicts(c, data, receipt)
    verify_targets(c, data, receipt)
    verify_confirmations(c, data, receipt)
    verify_validation(c, data, receipt)
    verify_home_validation(c, data, receipt)
    verify_pin_failure(c, data, receipt)
    verify_removed(c, data, receipt)


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('--exe',type=Path,required=True)
    parser.add_argument('--out',type=Path,required=True)
    args=parser.parse_args()
    args.out.mkdir(exist_ok=False,parents=True)
    result=dict(status='FAIL',sha=run.sha(args.exe))
    try:
        for sequence in (verify, verify_round_trips, verify_recovery):
            with tempfile.TemporaryDirectory(dir=args.out, ignore_cleanup_errors=True) as folder:
                root = Path(folder)
                client = run.Client(args.exe, root, False)
                client.extra_env = {'LOCAL_AI_USER_ROOT': str(root / 'test-user')}
                try:
                    sequence(client, root, args.out, result)
                finally:
                    client.stop()
        result['status'] = 'PASS'
    finally:
        run.put(args.out/'receipt.json', result)
