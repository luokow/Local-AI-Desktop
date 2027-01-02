"""Check the real settings-to-home transition, attachment feedback and scrolling."""
from pathlib import Path
import argparse
import math
import tempfile
import time
import run
from operations import wait_for_workspace
from settings_layout import wait_for_settled_bounds, open_settings
from settings_paths import model_files, select_file


def until(test):
    deadline = time.monotonic() + 7
    while time.monotonic() < deadline:
        result = test()
        if result:
            return result
        time.sleep(.08)
    raise AssertionError("The expected control or operation did not become ready")


def check_preview_scroll(client, out, result, tag, direction, pinned=True):
    """Measure the preview on every rendered frame, including a controlled stop if needed."""
    evidence = result.setdefault("scrollEvidence", {})[tag] = []
    offset = 'leftY' if pinned else 'siblingY'

    def require(condition, message):
        if not condition:
            result['errors'].append(f"{tag}: {message}")
            raise AssertionError(result['errors'][-1])

    def measure(target):
        state = client.req('sample-scroll', target, 'animated')
        evidence.append(state)
        if len(evidence) == 1:
            run.put(out / (tag + '.json'), state)
        rows = state['samples']
        frames = [s for s in rows if s['stage'] == 'render']
        require(frames and rows[0]['stage'] == 'before' and rows[-1]['stage'] == 'after',
                f"incomplete {target} scroll samples")
        require(abs(rows[-1]['scroll'] - state['requested']) <= 1, f"{target} missed its destination")
        observed = [rows[0], *frames, rows[-1]]
        require(all(type(s.get(offset)) in (int, float) and math.isfinite(s[offset]) for s in observed),
                f"missing or invalid {target} preview geometry ({offset})")
        anchor = evidence[0]['samples'][0][offset]
        peak = max(abs(s[offset] - anchor) for s in observed)
        require(peak <= 1, f"preview moved {peak:.2f} DIP")
        return frames, peak, rows[-1]['rightY']

    frames, peak, finish = measure(direction)
    start = evidence[0]['samples'][0]['rightY']
    travel = abs(finish - start)
    require(travel > 50 and (finish < start if direction == 'down' else finish > start),
            f"wrong scroll direction or distance ({start} to {finish})")
    lo, hi = sorted((start, finish))

    def interior(observed):
        return sum(lo + 2 < s['rightY'] < hi - 2 for s in observed)

    native = interior(frames)
    controlled = 0
    if not native:
        # A native ChangeView can show only the ends. Keep those samples
        # and test an actual rendered interior stop, then restore the end.
        # This checks preview anchoring, not native animation smoothness.
        stop, stop_peak, middle = measure('short')
        back, back_peak, restored = measure(direction)
        require(lo + 2 < middle < hi - 2 and abs(restored - finish) <= 1,
                "controlled scroll did not reach an interior stop and restore the original end")
        controlled = interior(stop + back)
        require(controlled and any(abs(s['rightY'] - middle) <= 1 for s in stop + back),
                "no rendered interior stop")
        peak = max(peak, stop_peak, back_peak)
        frames += stop + back
    result[tag] = dict(samples=len(frames), peak=peak, travel=travel,
                       nativeInterior=native, controlledInterior=controlled)


def check(c, out, result, mode):
    def fixture(root):
        model_files(root)
        run.put(root / 'local-chat/data/appearance.json', dict(PaletteId='folio', ArtworkId='folio'))

    def visible(key):
        return key in c.req('rects')['bounds']

    def notice():
        return c.req('value', 'ChatWorkspaceStatus')['value'] if visible('ChatWorkspaceStatus') else ''

    def page(section, item):
        open_settings(c)
        c.click(section + 'SettingsSectionItem')
        wait_for_settled_bounds(c, item)

    def expect(condition, description):
        if not condition:
            result['errors'].append(description)

    def movement(tag, direction, pinned=True):
        check_preview_scroll(c, out, result, tag, direction, pinned)

    c.start(fixture)
    wait_for_workspace(c)
    c.resize('maximize', 0)
    if mode in ('all','appearance'):
        page('Appearance', 'CurrentAppearancePreview')
        c.shot(out / 'appearance.png')
        rows = c.req('inspect-rows')
        result['rows'] = rows
        embedded = {'AppearanceStyleManagerExpander','AppearanceLibraryExpander',
                    'AppearanceIconLibraryExpander','WorkspaceArtworkBackgroundExpander','HomePageTextExpander'}
        assert embedded.issubset({r['id'] for r in rows})
        for r in rows:
            if r['id'] in embedded:
                expect(r['groupLine'] > 0 and (r['headerLine'] == 0 or r['headerColor'] == '#00000000'),
                       r['id'] + ' still has an inner frame')
            elif r['id'] == 'AppearanceCustomColorsExpander':
                assert r['headerLine'] > 0 and r['headerColor'] != '#00000000'
        movement('chat-down','down')
        movement('chat-up','up')
        c.expand('AppearanceLibraryExpander')
        wait_for_settled_bounds(c, 'AppearanceLibraryExpander')
        gallery = next(x for x in c.req('inspect-rows') if x['id']=='AppearanceLibraryExpander')
        assert gallery['expanded']
        expect(gallery['headerLine'] == 0 or gallery['headerColor']=='#00000000','expanded gallery border')
        c.expand('WorkspaceArtworkBackgroundExpander')
        for kind, name in [('video','视频预览'),('hanhua','汉化预览')]:
            c.req('scroll-into-view','WorkspaceArtworkWorkspacePicker','center')
            wait_for_settled_bounds(c,'WorkspaceArtworkWorkspacePicker')
            c.popup_select('WorkspaceArtworkWorkspacePicker',kind)
            wait_for_settled_bounds(c,'CurrentAppearancePreview')
            assert c.req('value','PreviewCaption')['value'].startswith(name)
            movement(kind+'-up','up')
            movement(kind+'-down','down')
        c.resize('restore',0)
        c.resize(800,732)
        wait_for_settled_bounds(c,'CurrentAppearancePreview')
        movement('stacked-up','up',False)
        c.resize('maximize',0)
        page('Text','TextImportButton')
        assert not visible('CurrentAppearancePreview')
        c.click('CloseSettingsButton')
        until(lambda: not visible('CloseSettingsButton'))
    if mode in ('all','feedback'):
        result['labels'] = [c.info(n+'ModeItem')['accessibleName'] for n in ('Chat','Video','Hanhua')]
        expect(result['labels']==['对话','视频','汉化'], 'workspace labels')
        c.req('set','MessageInput','保留草稿，不发送')
        for tab, button, select in [('Video','VideoImportButton',False),('Text','TextImportButton',False),
                                    ('Text','TextImportButton',True)]:
            page(tab,button)
            c.click(button)
            if select:
                file = c.dir / 'sample-local.gguf'
                file.touch()
                select_file(c,file)
            else:
                run.drive_native_file_picker(c)
            until(lambda: c.info(button)['enabled'])
            local = c.req('value',tab+'ModelOperationStatus')['value']
            assert ('已添加到草稿' if select else '未选择' if tab=='Text' else '已取消') in local, local
            c.click('CloseSettingsButton')
            if select:
                until(lambda: visible('DiscardSettingsButton') and c.info('DiscardSettingsButton')['enabled'])
                c.click('DiscardSettingsButton')
            until(lambda: not visible('CloseSettingsButton'))
            run.wait_value(c,'MessageInput','保留草稿，不发送')
            key = tab + ('Select' if select else 'Cancel')
            result[key] = dict(local=local,returned=notice())
            expect('正在打开' not in result[key]['returned'], key+' leaked picker status')
        c.req('set','MessageInput','')
        c.shot(out/'after-picker.png')
        for name in ('sample1.txt','sample2.txt'):
            (c.dir/name).write_text('测试附件',encoding='utf8')
        c.click('AttachChatFileButton')
        select_file(c, c.dir/'sample1.txt')
        until(lambda: visible('ReselectChatAttachment_0'))
        c.click('ReselectChatAttachment_0')
        select_file(c, c.dir/'sample2.txt')
        until(lambda: '已重新选择' in notice())
        wait_for_settled_bounds(c,'RemoveChatAttachment_0')
        assert 'sample2.txt' in c.info('RemoveChatAttachment_0')['accessibleName']
        c.click('RemoveChatAttachment_0')
        until(lambda: not visible('RemoveChatAttachment_0'))
        result['removed'] = notice()
        expect('已重新选择' not in result['removed'], 'attachment confirmation after removal')
    assert not result['errors'], result['errors']


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--exe',type=Path,required=True)
    parser.add_argument('--out',type=Path,required=True)
    parser.add_argument('--case',choices=['feedback','appearance','all'],default='all')
    args = parser.parse_args()
    args.out.mkdir(parents=True,exist_ok=False)
    report = dict(status='FAIL',errors=[],sha=run.sha(args.exe),case=args.case)
    with tempfile.TemporaryDirectory(dir=args.out, ignore_cleanup_errors=True) as root:
        client = run.Client(args.exe,Path(root),False)
        try:
            check(client,args.out,report,args.case)
            report['status']='PASS'
        finally:
            client.stop()
            run.put(args.out/'receipt.json',report)
