"""Check delayed writes, inaccessible libraries and same-window recovery on a private desktop."""
import argparse
from pathlib import Path
import tempfile
import time
import win32file
import run
from operations import wait_for_workspace
from settings_layout import open_settings, wait_for_settled_bounds
from workspace_details import until


def memory(c, result):
    def fixture(root):
        data = run.get(run.HERE / 'fixtures/history/sessions.json')
        data['activeId'] = 'chat-history'
        run.put(root / 'local-chat/data/sessions.json', data)

    def switch(key):
        c.select('SessionPicker', key)
        until(lambda: c.req('selected', 'SessionPicker')['id'] == key)
        time.sleep(.45)

    def read(tag, expected):
        bounds = c.req('rects')['bounds']
        status = c.req('value', 'ChatWorkspaceStatus')['value'] if 'ChatWorkspaceStatus' in bounds else ''
        result[tag] = dict(id=c.req('selected', 'SessionPicker')['id'], status=status)
        if ('fixture-A' in status) != expected:
            result['errors'].append(tag)

    c.start(fixture)
    wait_for_workspace(c)
    c.resize('maximize', 0)
    a, b = 'chat-history', 'chat-same-title'
    result['clean'] = c.req('queue-sample', 'ok')
    assert result['clean'] == dict(id=a, pending=0), result['clean']
    read('normal', False)
    assert c.req('queue-sample', 'hold') == dict(id=a, pending=1)
    switch(b)
    assert c.req('queue-sample', 'release') == dict(id=b, pending=0)
    read('lateWhileInB', False)
    switch(a)
    read('returnToA', True)
    switch(b)
    read('beforeSuccess', False)
    assert c.req('queue-sample', 'ok') == dict(id=b, pending=0)
    read('successInB', False)
    time.sleep(3)
    read('afterSuccess', False)
    switch(a)
    read('unresolvedA', True)
    open_settings(c)
    c.click('TextSettingsSectionItem')
    wait_for_settled_bounds(c, 'TextImportButton')
    c.click('TextImportButton')
    run.drive_native_file_picker(c)
    until(lambda: c.info('TextImportButton')['enabled'])
    c.click('CloseSettingsButton')
    until(lambda: 'CloseSettingsButton' not in c.req('rects')['bounds'])
    read('warningAfterUnrelatedCancel', True)


def shortcuts(c, result):
    def fixture(root):
        run.put(root / 'local-chat/data/video-starter-modules.json', dict(Version=42, Custom=[], BuiltIns={}))

    def switch(tab, item):
        c.click(tab + 'ModeItem')
        wait_for_settled_bounds(c, 'StarterModule_' + item)

    def pin(item):
        c.click('StarterOptions_' + item)
        key = 'HomeShortcutPin_' + item
        until(lambda: c.info(key)['enabled'])
        c.click(key)
        time.sleep(.2)

    def read(tag, expected=''):
        bounds = c.req('rects')['bounds']
        key = 'HomeShortcutStatus'
        text = c.req('value', key)['value'] if key in bounds else ''
        chat = c.req('value', 'ChatWorkspaceStatus')['value'] if 'ChatWorkspaceStatus' in bounds else ''
        result[tag] = dict(home=text, chat=chat)
        if (expected not in text if expected else bool(text)) or '快捷模块未更新' in chat:
            result['errors'].append(tag)

    c.start(fixture)
    wait_for_workspace(c)
    c.resize('maximize', 0)
    data = c.dir / 'local-chat/data'
    video = data / 'video-starter-modules.json'
    before = video.read_bytes()
    read('cleanChat')
    switch('Video', 'video-prompt')
    read('incompatible', '快捷模块读取失败')
    pin('video-prompt')
    read('failedVideo', '快捷模块未更新')
    assert video.read_bytes() == before
    switch('Chat', 'organize')
    read('returnedChat')
    switch('Hanhua', 'hanhua-image')
    read('cleanHanhua')
    pin('hanhua-image')
    path = data / 'hanhua-starter-modules.json'
    assert run.get(path)['BuiltIns']['hanhua-image']['Pinned']
    pinned = path.read_bytes()
    lock = win32file.CreateFile(str(path), win32file.GENERIC_READ, 0, None, win32file.OPEN_EXISTING, 0, None)
    try:
        pin('hanhua-image')
        read('locked', '快捷模块未更新')
    finally:
        lock.Close()
    assert path.read_bytes() == pinned
    switch('Chat', 'organize')
    read('chatAfterLock')
    switch('Hanhua', 'hanhua-image')
    read('beforeRetry', '快捷模块未更新')
    pin('hanhua-image')
    assert not run.get(path)['BuiltIns'].get('hanhua-image', {}).get('Pinned')
    read('retry')
    switch('Video', 'video-prompt')
    read('independentVideoFailure', '快捷模块未更新')
    switch('Chat', 'organize')
    time.sleep(3)
    read('afterRetry')


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--exe', type=Path, required=True)
    parser.add_argument('--out', type=Path, required=True)
    parser.add_argument('--case', choices=('memory', 'shortcuts'), required=True)
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=False)
    result = dict(status='FAIL', errors=[], case=args.case, sha=run.sha(args.exe))
    with tempfile.TemporaryDirectory(dir=args.out, ignore_cleanup_errors=True) as root:
        client = run.Client(args.exe, Path(root), False)
        client.extra_env = {'LOCAL_AI_USER_ROOT': str(Path(root) / 'test-user')}
        try:
            (memory if args.case == 'memory' else shortcuts)(client, result)
            assert not result['errors'], result['errors']
            result['status'] = 'PASS'
        finally:
            client.stop()
            run.put(args.out / 'receipt.json', result)
