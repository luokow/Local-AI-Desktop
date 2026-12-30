"""No inference. Real video page, private draft, muted playback, generated versions and file picker."""
import argparse
import hashlib
import json
import shutil
import tempfile
import time
import traceback
import uuid
from pathlib import Path

import win32con
import win32file
import win32service
import pywintypes
import run
from footer_actions import wait_until
from offline_preservation import close_parameters, open_parameters
from settings_layout import wait_for_settled_bounds
from video_clip_edit import paper
from video_versions_real import configure, read_session, state
from video_workflows import pick
from window_layout import normal_close


def digest(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def check_draft_choices(session, text, seed, steps):
    actual = (session['draftPrompt'], session['seed'], session['steps'])
    assert actual == (text, seed, steps), (session['id'], actual, (text, seed, steps))


def check_workflow_video(session, path):
    assert session.get('referenceVideoPaths') == [str(path)], session.get('referenceVideoPaths')
    assert session['conditioningMode'] == 'single_reference_image' and session.get('automaticMedia') is True
    assert not any(session.get(key) for key in ('firstFramePath', 'lastFramePath', 'referenceImagePath',
                                                'referenceImagePaths', 'referenceAudioPaths'))


def exercise(c, args, result):
    out = args.out
    local = c.dir / 'local-chat/data'
    store = local / 'video-sessions.json'
    runtime = local / 'video-job-runtime.json'
    steps = result['steps'] = []
    def setup(root):
        paper(root, args.clips, args.comfy)
        if args.audio:
            doc = run.get(store)
            session = doc['sessions'][0]
            session.update(conditioningMode='single_reference_image', referenceAudioPaths=[str(args.audio)],
                           automaticMedia=False,referenceImagePaths=[],referenceVideoPaths=[])
            run.put(store,doc)
        if args.english:
            (local / 'ui-language.txt').write_text('en-US', encoding='utf8')
            run.put(local / 'appearance.json', dict(PaletteId='orbit', ArtworkId='orbit'))
    def value(key):
        return state(c, key)
    def current():
        # The product atomically replaces this file on each draft or version change.
        # Let the writer rename it while a probe reads the prior snapshot.
        for _ in range(10):
            try:
                handle = win32file.CreateFile(str(store), win32con.GENERIC_READ,
                    win32con.FILE_SHARE_READ | win32con.FILE_SHARE_WRITE | win32con.FILE_SHARE_DELETE,
                    None, win32con.OPEN_EXISTING, 0, None)
                try:
                    doc = json.loads(win32file.ReadFile(handle,win32file.GetFileSize(handle))[1])
                finally:
                    handle.Close()
                return next(s for s in doc['sessions'] if s['id']==doc['activeId'])
            except pywintypes.error as ex:
                if ex.winerror not in (2, 5, 32): raise
                time.sleep(.04)
        raise AssertionError('No readable session snapshot')
    def play():
        wait_until(c, lambda: 'VideoPreview' in c.req('rects')['bounds'], seconds=16)
        for _ in range(10):
            item = c.req('playback', 'VideoPreview')
            assert item.get('muted'), item
            if item['advanced'] and item['naturalVideoWidth'] > 0:
                return item
            time.sleep(.35)
        raise AssertionError(item)
    def desc(text, action=None):
        c.set_value('VideoPromptInput', text)
        wait_until(c, lambda: value('VideoPromptInput') == text)
        time.sleep(.65)
        plan = c.req('video-plan')
        steps.append(dict(input=text, plan=plan))
        if action:
            assert plan['primary'] == action, plan
        assert not runtime.exists()
        return plan
    def invoke(action):
        assert c.req('video-plan')['primary'] == action
        t = time.monotonic()
        c.click('StartVideoButton')
        steps[-1]['buttonSeconds'] = round(time.monotonic() - t, 3)
        return t
    c.start(configure=setup)
    c.resize(825, 760) if args.english else c.resize(1130, 860)
    c.click('VideoModeItem')
    result['opening'] = play()
    c.edit_video_draft()
    draft = '暂存的日落镜头'
    assert value('VideoPromptInput') == draft
    initial = current()
    first, second = initial['versions']
    def select(clip):
        if current()['selectedVersionId'] != clip['id']:
            c.select('VideoVersionPicker', clip['id'])
            wait_until(c, lambda: current()['selectedVersionId'] == clip['id'])
            play()
            c.edit_video_draft()
    def choose_workflow_media(path, cancel_first=False):
        if 'VideoWorkflowsButton' not in c.req('rects')['bounds']:
            c.click('VideoComposerMoreButton')
            wait_until(c, lambda: 'VideoWorkflowsButton' in c.req('interactive-rects')['bounds'])
        c.click('VideoWorkflowsButton')
        wait_for_settled_bounds(c, 'WorkflowAddMedia')
        if cancel_first:
            before = current()
            c.click('WorkflowAddMedia')
            assert run.drive_native_file_picker(c) == 'cancelled'
            wait_for_settled_bounds(c, 'WorkflowAddMedia')
            assert current() == before
        pick(c, 'WorkflowAddMedia', path)
        wait_until(c, lambda: value('WorkflowNotice').startswith('Media matched' if args.english else '已根据素材选择拍法'))
        c.click('WorkflowClose')
        wait_until(c, lambda: 'WorkflowClose' not in c.req('rects')['bounds'])
    save = 'Save copy' if args.english else '另存新版'
    mute = 'mute' if args.english else '这版静音'
    gen = 'Generate video' if args.english else '生成视频'
    if args.baseline:
        desc(mute)
        steps[-1]['savedDraft'] = current()['draftPrompt']
        desc('做个五秒的短片，纸船向左漂，固定机位。')
        steps[-1]['savedDuration'] = current()['durationSeconds']
        assert not runtime.exists()
        normal_close(c)
        return
    if args.lock:
        # Simulate a temporary reader that does not share delete/rename rights.
        # Release it without another keypress. Only the latest draft may survive.
        newest = '河边的风筝缓缓上升'
        with store.open('rb'):
            desc('湖边的风筝', gen)
            desc(newest, gen)
            time.sleep(.25)
            result['locked']=dict(saved=current()['draftPrompt'],status=value('VideoJobStatus'))
            assert current()['draftPrompt']==draft
        time.sleep(2.5)
        result['released']=dict(saved=current()['draftPrompt'],status=value('VideoJobStatus'))
        assert current()['draftPrompt']==newest and not runtime.exists(),result['released']
        normal_close(c)
        c.start(preserve_settings=True, configure=lambda home: configure(home,args.comfy))
        c.click('VideoModeItem')
        c.edit_video_draft()
        wait_until(c,lambda:value('VideoPromptInput')==newest)
        assert current()['versions']==[first,second]
        result['reopened']=True
        normal_close(c)
        return
    def export(words, label):
        desc(words, save)
        if label == 'silent':
            c.shot(out / 'request.png')
            c.click('VideoShotPreviewButton')
            wait_until(c, lambda: c.req('video-plan').get('expandedAction') == save)
            steps[-1]['expanded'] = c.req('video-plan')
            c.click('ExpandedEditorCloseButton')
        assert current()['draftPrompt'] == draft, current()['draftPrompt']
        count = len(current()['versions'])
        start = invoke(save)
        try:
            wait_until(c, lambda: len(current()['versions']) > count, seconds=30)
        except AssertionError:
            steps[-1].update(status=value('VideoJobStatus'),lastError=current().get('lastError'),
                            planAfterClick=c.req('video-plan'),draftAfterClick=value('VideoPromptInput'))
            c.shot(out/'edit-error.png')
            raise
        steps[-1]['readySeconds'] = round(time.monotonic() - start, 3)
        s = current()
        assert s['draftPrompt'] == value('VideoPromptInput') == draft
        assert s['versions'][:2] == [first, second]
        clip = s['versions'][-1]
        assert clip['edit']['parentId'] == first['id'] and not clip.get('request')
        assert clip['outputSha256'] == digest(clip['outputPath'])
        assert not runtime.exists()
        steps[-1].update(edit=clip['edit'], playback=play())
        shutil.copyfile(clip['outputPath'], out / (label+'.mp4'))
        return clip
    if args.audio:
        if not args.audio.is_file():
            raise FileNotFoundError(args.audio)
        desc('replace the background music' if args.english else '换个背景音乐', 'Review' if args.english else '查看说明')
        assert not runtime.exists()
        soundtrack = export('replace all audio' if args.english else '替换全部原声', 'replaced')
        assert soundtrack['edit']['hasAudio'] and Path(soundtrack['edit']['changes']['replacementAudioPath'])==args.audio
        select(first)
        combo = export('slow down, stabilize the video' if args.english else '人物挺好的，就是走得太快了，镜头也不要晃。', 'combined')
        assert combo['edit']['changes']['speed']==.8 and combo['edit']['changes']['stabilize']
        assert combo['edit']['durationSeconds']>6 and combo['edit']['hasAudio']
        assert not runtime.exists() and current()['referenceAudioPaths']==[str(args.audio)]
        # The permanent track above stays selected. A track chosen only to replace
        # the current take's sound must not replace a different draft selection.
        select(first)
        reference = Path(second['outputPath']).resolve()
        choose_workflow_media(reference)
        check_workflow_video(current(), reference)
        replace = 'replace all audio' if args.english else '这版替换全部原声'
        for execute in (False, True):
            desc(replace, 'Review' if args.english else '查看说明')
            choose_workflow_media(args.audio)
            wait_until(c, lambda: c.req('video-plan')['primary'] == save)
            check_workflow_video(current(), reference)
            if execute:
                copy = export(replace, 'temporary-track')
                assert Path(copy['edit']['changes']['replacementAudioPath']) == args.audio.resolve()
            else:
                select(second)
                wait_until(c, lambda: value('VideoPromptInput') == draft)
                select(first)
            check_workflow_video(current(), reference)
        normal_close(c)
        check_workflow_video(current(), reference)
        return
    silent = export(mute, 'silent')
    assert not silent['edit']['hasAudio']
    if args.english:
        select(first)
        draft = 'The new draft shows seabirds over a cliff.'
        desc(draft, gen)
        wait_until(c, lambda: current()['draftPrompt'] == draft)
        cut = export('Keep the first 2 seconds', 'cut')
        assert abs(cut['edit']['durationSeconds'] - 2) < .08
        normal_close(c)
        return
    select(first)
    desc('保留水声，去掉配乐', '查看说明')
    invoke('查看说明')
    assert '保留原声' in value('VideoJobStatus') and len(current()['versions']) == 3 and not runtime.exists()
    c.shot(out / 'mixed.png')
    cut = export('只保留前三秒', 'cut')
    assert abs(cut['edit']['durationSeconds'] - 3) < .08 and cut['edit']['hasAudio']
    select(first)
    slow = export('慢一点', 'slow')
    assert slow['edit']['durationSeconds'] > 6 and slow['edit']['hasAudio']
    select(first)
    c.req('video-pause-at', 'VideoPreview', '2.5')
    desc('从这里接着拍，小船靠岸', '准备接拍')
    invoke('准备接拍')
    wait_until(c, lambda: bool(current().get('draftContinuation')), seconds=22)
    s = current()
    steps[-1].update(frame=s['draftContinuation'], newText=s['draftPrompt'])
    assert s['draftSourceId'] == first['id'] and abs(s['draftContinuation']['frameSeconds'] - 2.5) < .05
    assert '小船靠岸' in s['draftPrompt'] and s['previousDraft']['editor']['text'] == draft
    c.shot(out / 'continue.png')
    c.click_clip_action('RestoreVideoDraftButton')
    wait_until(c, lambda: value('VideoPromptInput') == draft)
    desc('把向右漂改成向左漂', '准备重拍')
    invoke('准备重拍')
    wait_until(c, lambda: '向左漂' in value('VideoPromptInput'), seconds=18)
    s = current()
    assert s['draftSourceId'] == first['id'] and s['previousDraft']['editor']['text'] == draft
    assert '向右漂' not in s['draftPrompt'] and s['seed'] == first['request']['settings']['seed']
    steps[-1].update(revised=c.req('video-plan'), seed=s['seed'])
    c.click_clip_action('RestoreVideoDraftButton')
    wait_until(c, lambda: value('VideoPromptInput') == draft)
    select(second)
    desc('还是上一个版本好', '回到上版')
    invoke('回到上版')
    wait_until(c, lambda: current().get('draftSourceId') == first['id'], seconds=20)
    assert current()['selectedVersionId'] == first['id']
    c.click_clip_action('RestoreVideoDraftButton')
    wait_until(c, lambda: value('VideoPromptInput') == draft)
    desc('这版静音', save)
    select(second)
    wait_until(c, lambda: value('VideoPromptInput') == draft)
    desc('雨滴落在平静的湖面，镜头固定。', gen)
    desc('水彩动画，一只纸船慢慢向右漂，镜头固定，全片静音。', gen)
    for sentence in ['把白色猫咪改成橘猫，坐在窗边', '手持镜头防抖后跟拍跑者，夜景霓虹',
                     '用回上一版的蓝紫配色，拍一只猫', '保留前 3 秒的雨声，随后城市亮起来']:
        desc(sentence, gen)
    desc('清晨山湖', gen)
    # Switching takes or exporting first would restore the editor and mask a stale save.
    for command, seed, count in ((None, 149, 14), ('只保留前一秒并静音', 4321, 17)):
        if command:
            desc(command, save)
        open_parameters(c)
        c.set_value('VideoJobSeedSetting', str(seed))
        c.set_value('VideoJobStepsSetting', str(count))
        assert (value('VideoJobSeedSetting'), value('VideoJobStepsSetting')) == (str(seed), str(count))
        session = current()
        steps[-1]['savedChoices'] = [session['draftPrompt'], session['seed'], session['steps']]
        check_draft_choices(session, '清晨山湖', seed, count)
        close_parameters(c)
    if current()['conditioningMode'] not in ('first_frame', 'first_last_frame'):
        c.popup_select('VideoConditioningMode', 'FirstFrame')
        wait_until(c, lambda: current()['conditioningMode'] == 'first_frame')
    if not current().get('firstFramePath'):
        pick(c, 'PickFirstFrameButton', args.image)
        wait_until(c, lambda: current().get('firstFramePath') == str(args.image.resolve()))
    wait_until(c, lambda: 'ClearFirstFrameButton' in c.req('rects')['bounds'])
    c.click('ClearFirstFrameButton')
    assert not current().get('firstFramePath')
    assert value('VideoPromptInput') == '只保留前一秒并静音'
    assert not runtime.exists()
    assert all(digest(v['outputPath']) == v['outputSha256'] for v in current()['versions'])
    normal_close(c)
    c.start(configure=lambda root: configure(root,args.comfy), preserve_settings=True)
    c.click('VideoModeItem')
    c.edit_video_draft()
    assert value('VideoPromptInput') == '清晨山湖'
    check_draft_choices(current(), '清晨山湖', 4321, 17)
    assert not current().get('firstFramePath')
    assert len(current()['versions']) == 5
    result['reopened'] = play()
    desc('只保留前一秒并静音', save)
    before = current()
    picked = Path(first['outputPath']).resolve()
    choose_workflow_media(picked, cancel_first=True)
    check_workflow_video(current(), picked)
    assert value('VideoPromptInput') == '只保留前一秒并静音'
    check_draft_choices(current(), '清晨山湖', 4321, 17)
    assert current()['versions'] == before['versions'] and not runtime.exists()
    normal_close(c)
    check_workflow_video(current(), picked)
    check_draft_choices(current(), '清晨山湖', 4321, 17)


def creation(c, args, result):
    store = c.dir / 'local-chat/data/video-sessions.json'
    c.start(configure=lambda home: configure(home,args.comfy))
    c.resize(1020, 820)
    c.click('VideoModeItem')
    c.set_value('VideoPromptInput','做个五秒的短片，画里的小船向右漂，第二秒开始下雨，镜头固定。')
    c.click('VideoWorkflowsButton')
    pick(c, 'WorkflowAddMedia', args.image)
    wait_until(c, lambda: store.exists() and read_session(store).get('automaticMedia'), seconds=15)
    c.click('WorkflowClose')
    time.sleep(2)
    s=read_session(store)
    result['create']=dict(plan=c.req('video-plan'),duration=s['durationSeconds'],dimensions=[s['width'],s['height']],steps=s['steps'])
    c.click('VideoShotPreviewButton')
    c.click('ExpandedShotDetailButton')
    result['expanded']=c.req('video-plan')
    c.shot(args.out/'create.png')
    assert result['expanded']['actual'] == result['create']['plan']['assembled']
    c.click('ExpandedEditorCloseButton')
    if not args.baseline:
        assert s['durationSeconds']==5 and s['width']==s['height']==512 and s['steps']==10, result
        assert '第二秒' in result['expanded']['actual'] and '256×256' in result['expanded']['files']
        c.set_value('VideoPromptInput','拍个5秒的竖屏视频，船向右漂。')
        wait_until(c,lambda: read_session(store)['height']>read_session(store)['width'])
        result['portrait']=c.req('video-plan')
        c.set_value('VideoPromptInput','做一个30秒的视频，小船驶向对岸')
        time.sleep(.6)
        result['limit']=c.req('video-plan')
        assert '30' in result['limit']['preview'] and '15' in result['limit']['preview']
        c.set_value('VideoPromptInput','第2秒开始下雨，镜头固定。')
        time.sleep(.65)
        assert read_session(store)['durationSeconds']==10
        if 'VideoJobDurationSetting' not in c.req('rects')['bounds']:
            c.click('VideoJobParametersExpander')
        c.set_value('VideoJobDurationSetting', '8')
        # Check before editing the prompt. The next change can mask a stale NumberBox.Text.
        wait_until(c,lambda: read_session(store)['durationSeconds']==8)
        assert c.req('value','VideoDurationSummaryText')['value'].startswith('8 ')
        assert c.req('value','VideoPreviewTimelineText')['value'].endswith('0:08')
        c.click('VideoJobParametersExpander')
        c.set_value('VideoPromptInput','生成5秒短片，落日的余晖。')
        time.sleep(.8)
        result['manual']=c.req('video-plan')
        assert read_session(store)['durationSeconds']==8
        c.set_value('VideoPromptInput','这版静音')
        wait_until(c,lambda: c.req('video-plan')['primary']=='查看说明')
        result['missingTake']=c.req('video-plan')
        assert '选择要修改的成片' in result['missingTake']['preview']
        c.click('StartVideoButton')
        assert not (store.parent/'video-job-runtime.json').exists()
        c.set_value('VideoPromptInput','做个5秒的短片，正方形画幅，写实。固定机位，正面半身近景，一位三十岁的短发女士身穿蓝衬衫，站在阳光下的浅色墙前，正脸始终完整居中，眼睛看着镜头，缓慢露出微笑。只有轻微的环境声，无配乐。')
        wait_until(c,lambda:'短发女士' in (c.req('video-plan')['preview'] or ''))
        result['longPlan']=c.req('video-plan')
        assert 'Director notes' not in result['longPlan']['preview'] and '微笑' in result['longPlan']['assembled']
    assert not (store.parent/'video-job-runtime.json').exists()
    normal_close(c)


def portrait(c, args, result):
    store = c.dir / 'local-chat/data/video-sessions.json'
    c.start(configure=lambda home: configure(home,args.comfy))
    c.resize(1060,845)
    c.click('VideoModeItem')
    c.set_value('VideoPromptInput','让她在海边散步，风吹动头发，有点电影感。')
    c.click('VideoWorkflowsButton')
    pick(c,'WorkflowAddMedia',args.image)
    wait_until(c,lambda: store.exists() and read_session(store).get('automaticMedia'),seconds=16)
    c.click('WorkflowClose')
    time.sleep(3)
    c.click('VideoShotPreviewButton')
    c.click('ExpandedShotDetailButton')
    result['portrait']=c.req('video-plan')
    c.shot(args.out/'portrait.png')
    assert '可能有' in result['portrait']['files'] and '张脸' in result['portrait']['files']
    assert all(term in result['portrait']['actual'] for term in ['面部特征','服装','海浪','风吹动头发'])
    c.click('ExpandedEditorCloseButton')
    c.set_value('VideoPromptInput','让她换装，镜头快速推进。')
    time.sleep(.8)
    result['costume']=c.req('video-plan')
    assert '沿用照片' not in result['costume']['assembled']
    assert not (store.parent/'video-job-runtime.json').exists()
    normal_close(c)


def main(args):
    args.out.mkdir(parents=True, exist_ok=False)
    name='VideoNatural-'+uuid.uuid4().hex[:12]
    desk=win32service.CreateDesktop(name,0,win32con.MAXIMUM_ALLOWED,None)
    result=dict(exe=str(args.exe),ui=digest(args.exe.with_suffix('.dll')),core=digest(args.exe.parent/'QwenLocalChat.Core.dll'))
    try:
        with tempfile.TemporaryDirectory(prefix='natural-',ignore_cleanup_errors=True) as tmp:
            c=run.Client(args.exe,Path(tmp),False,desktop=(name,desk))
            try:
                (portrait if args.portrait else creation if args.creation else exercise)(c,args,result)
            finally:
                c.stop()
        result['status']='PASS'
    except Exception:
        result['status']='FAIL'
        result['trace']=traceback.format_exc()
        raise
    finally:
        desk.CloseDesktop()
        run.put(args.out/'receipt.json',result)


if __name__=='__main__':
    p=argparse.ArgumentParser()
    for field in ('exe','out','comfy','clips','image'):
        p.add_argument('--'+field,type=Path,required=True)
    p.add_argument('--audio',type=Path)
    for field in ('baseline','english','creation','portrait','lock'):
        p.add_argument('--'+field,action='store_true')
    main(p.parse_args())
