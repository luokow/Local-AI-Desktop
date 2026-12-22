"""Exercise the approved layout in isolated native windows. Never generate or translate."""
from __future__ import annotations

import argparse
import re
import tempfile
import threading
import time
import traceback
from pathlib import Path

from PIL import Image
import run
import chat_continuity as chat
import operations
import design_parity as design
import landing_continuity as landing
import navigation_motion as motion
from footer_actions import wait_until


def value(client: run.Client, automation_id: str) -> str:
    response = client.req("value", automation_id)
    return str(response.get("value", ""))


def expect(condition: bool, message: str) -> None:
    if not condition:
        raise AssertionError(message)


def shot(client: run.Client, out: Path, record: dict, label: str) -> None:
    image = out / f"{label}.png"
    client.shot(image)
    record["screenshots"].append(image.name)


def selected(client: run.Client, automation_id: str) -> str:
    return str(client.req("selected", automation_id).get("id", ""))


def video_case(client: run.Client, out: Path, record: dict) -> None:
    client.click("VideoModeItem")
    client.resize(1080, 760, allow_offscreen=True)
    bounds = client.req("rects")["bounds"]
    required = (
        "VideoStudioTextMode", "VideoStudioImageMode", "StudioInsertTemplate",
        "VideoStudioLandscape", "VideoStudioDuration5", "VideoStudioDuration15", "StudioExpandPrompt",
        "VideoPreviewTimeline", "VideoPreviewTimelineText",
    )
    expect(all(item in bounds for item in required), "video workbench controls are not all visible")

    # These buttons call production handlers, not a direct field assignment.
    for control, expected in (("VideoStudioTextMode", "Text"), ("VideoStudioImageMode", "FirstFrame"), ("VideoStudioTextMode", "Text")):
        if control == "VideoStudioTextMode" and "VideoConditioningMode" in client.req("rects")["bounds"]:
            client.select("VideoConditioningMode", "Text")
        else:
            client.click(control)
        in_menu = "VideoConditioningMode" not in client.req("rects")["bounds"]
        if in_menu:
            client.click("VideoComposerMoreButton")
        actual = selected(client, "VideoConditioningMode")
        if in_menu:
            client.window_key(27)
            wait_until(client, lambda: "VideoWorkflowsButton" not in client.req("interactive-rects")["bounds"])
        record["steps"].append({"control": control, "conditioning": actual})
        expect(actual == expected, f"{control} did not select {expected}")
    client.click("StudioInsertTemplate")
    expect("ConfirmVideoTemplateButton" in client.req("rects")["bounds"], "template button did not open the real picker")
    client.click("StudioInsertTemplate")
    expect("ConfirmVideoTemplateButton" not in client.req("rects")["bounds"], "template button did not close the picker")
    record["steps"].append({"control": "StudioInsertTemplate", "openedAndClosed": True})

    client.click("VideoStudioLandscape")
    client.click("VideoJobParametersExpander")
    width, height = value(client, "VideoJobWidthSetting"), value(client, "VideoJobHeightSetting")
    record["steps"].append({"control": "VideoStudioLandscape", "width": width, "height": height})
    expect(float(width) > float(height), "landscape button did not apply a landscape job size")
    client.click("CloseVideoJobParametersButton")
    for control, expected in (("VideoStudioDuration5", "5"), ("VideoStudioDuration15", "15")):
        client.click(control)
        client.click("VideoJobParametersExpander")
        duration = value(client, "VideoJobDurationSetting")
        client.click("CloseVideoJobParametersButton")
        metric = value(client, "VideoPreviewMetric")
        timeline = value(client, "VideoPreviewTimelineText")
        record["steps"].append({"control": control, "duration": duration, "previewMetric": metric, "timeline": timeline})
        expect(float(duration) == float(expected) and timeline.endswith(f"0:{int(expected):02d}")
               and "×" in metric and ":" not in metric,
               f"{control} did not update the job and timeline or duplicated the duration")

    # The test hook currently exposes the native Slider RangeValue route. It is
    # deliberately used instead of a generated video; the empty preview must still
    # update its real slider/time label. A physical pointer drag probe is reported
    # separately below when the hook adds it.
    client.set_value("VideoPreviewTimeline", "7.5")
    label = value(client, "VideoPreviewTimelineText")
    record["steps"].append({"timeline": "range-value-to-midpoint", "label": label})
    expect("0:07" in label or "7.5" in label, "timeline did not report the midpoint")
    shot(client, out, record, "video-controls-and-timeline")


def hanhua_case(client: run.Client, out: Path, record: dict) -> None:
    client.click("HanhuaModeItem")
    client.resize(1080, 760, allow_offscreen=True)
    for control, selector, expected in (("HanhuaGameSegment", "HanhuaKind", "game"),
                                        ("HanhuaImageSegment", "HanhuaKind", "image"),
                                        ("HanhuaLocalSegment", "HanhuaEngine", "local"),
                                        ("HanhuaCloudSegment", "HanhuaEngine", "aliyun")):
        client.click(control)
        actual = selected(client, selector)
        record["steps"].append({"control": control, "selected": actual})
        expect(actual == expected, f"{control} did not update {selector}")
    client.click("HanhuaGlossaryQuickButton")
    bounds = client.req("rects")["bounds"]
    expect("HanhuaGlossaryText" in bounds and "HanhuaGlossaryClose" in bounds, "glossary editor did not open")
    client.set_value("HanhuaGlossaryText", "主人公 = 主人公")
    expect("主人公" in value(client, "HanhuaGlossaryText"), "glossary edit did not persist in the isolated task")
    client.click("HanhuaGlossaryClose")
    expect("HanhuaGlossaryText" not in client.req("rects")["bounds"], "glossary editor did not collapse")
    # Restore neutral selection before teardown; no translation action is invoked.
    client.click("HanhuaGameSegment")
    client.click("HanhuaLocalSegment")
    shot(client, out, record, "hanhua-segments-and-glossary")


def appearance_case(client: run.Client, out: Path, record: dict) -> None:
    client.click("SettingsButton")
    client.click("AppearanceSettingsSectionItem")
    before = {key: client.toggle_state(key)["isOn"] for key in ("AppearanceArtworkToggle", "AppearanceMotionToggle")}
    for key in before:
        client.toggle(key)
        changed = client.toggle_state(key)["isOn"]
        expect(changed != before[key], f"{key} did not change")
        client.toggle(key)
        expect(client.toggle_state(key)["isOn"] == before[key], f"{key} did not restore")
    record["steps"].append({"roundTrip": before})
    shot(client, out, record, "appearance-toggles")
    client.click("CloseSettingsButton")


story='雨停了，替我写一段江边书店的开场。'
answer='雨是从最后一班渡轮靠岸时停的。书店的玻璃门还蒙着一层水汽，门口那只铜铃，倒先听见了脚步。'
def check_window_input(client, key, record):
    # The first-hit check runs separately. Focus alone cannot prove pointer reachability.
    expect(value(client, key) == "", f"{key}: expected an empty private draft")
    expect(client.focus(key)["id"] == key, f"{key} did not receive focus")
    client.window_text("落雨A")
    run.wait_value(client, key, "落雨A")
    client.window_key(run.con.VK_BACK)
    run.wait_value(client, key, "落雨")
    for text in ("落", ""):
        client.window_key(run.con.VK_BACK)
        run.wait_value(client, key, text)
    record.setdefault("keyboard", {})[key] = "WM_CHAR and backspace, draft cleared"


def prep(root, theme):
    data=root/'local-chat/data'
    for name,names in [('sessions',['江边书店','深夜咖啡馆']),('video-sessions',['雨后木船','旧码头的晨雾']),('hanhua-sessions',['旅店物语','海岸回声'])]:
        path=data/(name+'.json')
        val=run.get(path)
        for s in val['sessions']:
            if s['id'].endswith('-draft'): s.update(draftInput='',title='新会话')
            if s['id'].endswith('-history'): s.update(title=names[0])
            if s['id'].endswith('-same-title'):s.update(title=names[1])
            if s['id']=='chat-history':
                for i,t in enumerate((story,answer)):
                    s['history'][i]['content']=t
                    s['transcript'][i]['text']=t
        run.put(path,val)
    run.put(data/'reading-layout.json',dict(NavigationDock='top',InterfaceMotion=True))
    run.put(data/'appearance.json',dict(PaletteId=theme,ArtworkId=theme,IconId=theme))
def wait_visible(client, control):
    deadline=time.monotonic()+7
    while time.monotonic() < deadline:
        if control in client.req('rects')['bounds']:
            time.sleep(.32)
            return
        time.sleep(.08)
    raise AssertionError(f'{control} absent after action')


def verify_send(exe, out):
    # The request is received only by the existing isolated loopback fixture.
    def configure(directory):
        run.put(directory / "local-chat/data/reading-layout.json",
                dict(BodyFontSize=14, LineSpacingPercent=100, NavigationDock="top"))
        return [chat.session("A", []), chat.named("B", "上一条", "旧问题", "已有回复")]
    with chat.fixture(exe, configure) as (client, root, doc, req):
        client.resize(1080,760,allow_offscreen=True)
        client.set_value("MessageInput","雨后\r\n写一个开头")
        time.sleep(.45)
        before=client.req("rects")
        expect("ChatEmptyState" in before["bounds"] and "SessionPicker" not in before["bounds"], "typing opened chat")
        client.shot(out/"chat-draft.png")
        client.click("SendButton")
        posted=chat.request(req)[-1]["content"]
        expect("写一个开头" in posted and "雨后" in posted, "no multiline send")
        wait_visible(client,"SessionPicker")
        client.shot(out/"chat-submitted.png")
        (root/"reply-to-chat").touch()
        chat.committed(doc,lambda s:len(s["history"])>=2)
        client.select("SessionPicker","B")
        wait_visible(client,"ClipReplyButton")
        custom=client.req("transcript-type")
        expect({p["role"] for p in custom["paragraphs"]}=={"question","reply"}, "custom roles missing")
        for p in custom["paragraphs"]:
            expect(not design.type_errors(p["size"],p["line"],role=p["role"],custom=(14,24)),
                   f"custom typography overwritten {p}")
        return dict(typingStayedHome=True,receivedByLoopback=True,committed=True,custom=custom)


def sample_game(root):
    folder=root/'原作'/'旅店物语';folder.mkdir(parents=True)
    data=folder/'www'/'data'
    data.mkdir(parents=True)
    run.put(data/'Map001.json', {'events':[None,{'pages':[{'list':[
        {'code':401,'parameters':['雨が止んだ。']},
        {'code':355,'parameters':['internal_script_code']},
        {'code':401,'parameters':['港まで歩こう。']},
        {'code':405,'parameters':['海辺の旅館']}]}]}]})
    return folder


def inspect(theme):
    folder=out/'probe'
    folder.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=folder) as d:
        root=Path(d)
        c=run.Client(app,root,False,True)
        stats={'theme':theme,'samples':{},'states':{},'source':str(app),'sha':run.sha(app)}
        stats['screenshots']=[]
        active=True
        def monitor():
            while active:
                w=run.gui.GetForegroundWindow()
                if w and c.process and run.proc.GetWindowThreadProcessId(w)[1]==run.proc.GetProcessId(c.process):stats['unexpectedForeground']=True
                time.sleep(.025)
        t=threading.Thread(target=monitor,daemon=True)
        frames = {}
        def configure(path):
            prep(path, 'folio' if theme == 'large' else theme)
            if theme == 'large':
                data = path/'local-chat/data'
                run.put(data/'reading-layout.json', dict(NavigationDock='top', UiFontSize=22, ManualInputRatio=.264))
                (data/'ui-language.txt').write_text('en-US', encoding='utf-8')

        def check_titles(left, right):
            titles = [c.req('header-baselines', key) for key in (left, right)]
            stats.setdefault('studioTitles', {})[left] = titles
            errors.extend(design.studio_title_errors(*titles, ui_size=22 if theme == 'large' else 14))

        def cap(page):
            frame=c.req('rects')
            frames[page] = frame
            pic=out/(theme+'-'+page+'.png')
            c.shot(pic)
            run.put(pic.with_suffix('.json'),frame)
            stats['states'][page]=[Image.open(pic).size,frame['width'],frame['height'],c.dpi]
            print(theme,page,stats['states'][page],flush=True)
        try:
            t.start()
            c.start(configure)
            operations.wait_for_workspace(c)
            c.resize(1080,760,allow_offscreen=True)
            steps = stats['steps'] = []
            if theme == 'large':
                # The medium inspector is narrower than the stacked one. Check both
                # with the same loaded font and real content in the preview.
                c.click('VideoModeItem')
                c.click('BeginVideoStudio')
                wait_visible(c, 'StudioInsertTemplate')
                cap('video')
                check_titles('StudioCanvasLabel', 'StudioSettingsLabel')
                errors.extend(design.video_header_errors(frames['video']['bounds']))
                c.resize(536,740,allow_offscreen=True)
                cap('video-compact')
                errors.extend(design.compact_work_errors(frames['video-compact'], 'video'))
                c.resize(1080,760,allow_offscreen=True)
                c.click('HanhuaModeItem')
                c.click('BeginHanhuaStudio')
                expect(run.drive_native_folder_picker(c, sample_game(root))=='selected', 'large type folder picker')
                wait_visible(c, 'SourceSampleRow0')
                cap('hanhua')
                check_titles('JobLogTitle', 'InspectorTitle')
                c.resize(536,740,allow_offscreen=True)
                cap('hanhua-compact')
                expect('SourceSampleRow0' in frames['hanhua-compact']['bounds'], 'missing first row in compact preview')
                errors.extend(design.compact_work_errors(frames['hanhua-compact'], 'hanhua'))
            elif theme=='folio':
                for name in ('Chat','Video','Hanhua'):
                    c.click(name+'ModeItem');time.sleep(.25);cap(name.lower())
                    errors.extend(landing.check_pointer_targets(c, frames[name.lower()], landing.HOME_CONTROLS[name.lower()],
                                                        name.lower(), stats))
                for name, frame in frames.items():
                    errors.extend(design.home_errors(frame, name))
                errors.extend(design.compare_homes(frames))
                expect(c.focus('HomeImageKind')['id']=='HomeImageKind', 'cannot focus image type')
                c.window_key(run.con.VK_SPACE)
                wait_until(c, lambda: '漫画' in value(c, 'SourceHint'))
                c.click('VideoModeItem')
                c.click('HanhuaModeItem')
                expect('漫画' in value(c, 'SourceHint'), 'image kind changed on returning to home')
                expect(c.focus('HomeFolderPicker')['id']=='HomeFolderPicker', 'folder hint cannot receive focus')
                c.window_key(run.con.VK_SPACE)
                expect(run.drive_native_folder_picker(c)=='cancelled','image folder not cancelled')
                time.sleep(.3)
                expect('漫画' in value(c, 'SourceHint'), 'image kind changed on cancel')
                stats['folderCancelPreservedKind'] = True
                c.click('ChatModeItem')
                errors.extend(landing.check_pointer_targets(c, c.req('rects'), landing.HOME_CONTROLS['chat'],
                                                    'chat-return', stats))
                check_window_input(c, 'MessageInput', stats)
                c.click('VideoModeItem')
                check_window_input(c, 'StudioHomePrompt', stats)
                c.set_value('StudioHomePrompt', '秋雨落在桥面。\r\n一只船经过。')
                time.sleep(.4)
                cap('typed')
                errors.extend(design.home_errors(frames['typed'], 'video'))
                c.click('ImportFirstFrame')
                expect(run.drive_native_file_picker(c)=='cancelled','image picker not cancelled')
                time.sleep(.3)
                expect('一只船' in value(c, 'StudioHomePrompt'), 'lost prompt after cancelled picker')
                c.click('ImportFirstFrame')
                expect(run.drive_native_file_picker(c, (out/'folio-chat.png').resolve())=='selected','frame picker failed')
                wait_visible(c,'VideoPromptInput')
                cap('imported')
                expect('一只船' in value(c, 'VideoPromptInput') and selected(c,'VideoConditioningMode')=='FirstFrame',
                       'real file import did not preserve prompt and set first frame')
                c.click('ChatModeItem')
                c.click('VideoModeItem')
                expect('VideoPromptInput' in c.req('rects')['bounds'], 'return did not reopen draft')
            elif theme in ('cinema','disabled'):
                c.click('VideoModeItem');cap('home')
                enabled = theme=='cinema'
                if not enabled:
                    c.click('SettingsButton')
                    c.click('AppearanceSettingsSectionItem')
                    if c.toggle_state('AppearanceMotionToggle')['isOn']:
                        c.toggle('AppearanceMotionToggle')
                    expect(not c.toggle_state('AppearanceMotionToggle')['isOn'], 'motion remained enabled')
                    c.click('CloseSettingsButton')
                stats['motion']=motion.capture_video_studio_transition(c, out, motion_enabled=enabled)
                # A busy UI thread can block the native capture itself. Retain the
                # complete first attempt, then resample once from a fresh draft.
                # Never retry a broken action, a missing animation or a wrong endpoint.
                initial=stats['motion']
                if initial['endedInStudio'] and not initial['errors']:
                    try:
                        motion._frames(initial)
                    except AssertionError as error:
                        if not str(error).startswith(('sampling gap ', 'capture is too short or sparse')):
                            # Keep this a hard failure, then exercise the editor too.
                            errors.append(f'{theme}: {error}')
                        else:
                            stats['firstCapture']=dict(initial, samplingError=str(error))
                            first=out/'first-capture'
                            first.mkdir(exist_ok=True)
                            for image in out.glob(f'video-studio-{enabled}-*.png'):
                                image.replace(first/image.name)
                            c.click('NewSessionButton')
                            time.sleep(.35)
                            stats['motion']=motion.capture_video_studio_transition(c, out, motion_enabled=enabled)
                report['motion'][str(enabled)] = stats['motion']
                cap('video')
                check_titles('StudioCanvasLabel', 'StudioSettingsLabel')
                errors.extend(landing._work_errors(frames['video'],'video'))
                errors.extend(design.work_errors('video', frames['video']['bounds']))
                if enabled:
                    for ratio in ('video','Portrait','Square','Landscape'):
                        if ratio!='video':
                            c.click('VideoStudio'+ratio)
                            cap(ratio.lower())
                        metric=value(c,'VideoPreviewMetric')
                        match=re.search(r'(\d+)\s*×\s*(\d+)',metric)
                        if not match:
                            errors.append(f'{ratio}: missing initial preview dimensions {metric}')
                            continue
                        w,h=map(int,match.groups())
                        box=frames[ratio.lower()]['bounds'].get('VideoCompositionFrame')
                        errors.extend(design.aspect_errors(box,w/h))
                        steps.append(dict(shape=ratio,metric=metric,frame=box))
                    video_case(c,out,stats)
                    c.resize(536,740,allow_offscreen=True)
                    cap('video-compact')
                    errors.extend(design.compact_work_errors(frames['video-compact'],'video'))
                    compact_metric=value(c,'VideoPreviewMetric')
                    expect('×' in compact_metric, 'first compact preview has no dimensions')
                    c.click('VideoStudioPortrait')
                    c.click('VideoStudioDuration5')
                    expect('0:05' in value(c,'VideoPreviewTimelineText'), 'compact 5 second control not bound')
                    c.click('VideoStudioDuration15')
                    expect('0:15' in value(c,'VideoPreviewTimelineText'), 'compact 15 second control not bound')
                    cap('portrait-compact')
                    errors.extend(design.compact_work_errors(frames['portrait-compact'],'video'))
                    first, last=(frames[key]['bounds']['VideoPreviewCaption'] for key in ('video-compact','portrait-compact'))
                    expect(abs(first['h'] - last['h'])<=1 and abs(first['y']-last['y'])<=1,
                           'compact preview title moved after changing the ratio')
                    portrait=frames['portrait-compact']['bounds']['VideoCompositionFrame']
                    expect(portrait['h']>portrait['w'], 'compact preview did not rotate')
                    c.resize(1080,760,allow_offscreen=True)
                    expect('0:15' in value(c,'VideoPreviewTimelineText'), 'lost duration on resize')
            elif theme=='pine':
                c.click('HanhuaModeItem');cap('home')
                if 'BeginHanhuaStudio' in c.req('rects')['bounds']:
                    c.click('BeginHanhuaStudio')
                    expect(run.drive_native_folder_picker(c)=='cancelled','game picker did not cancel')
                    time.sleep(.29);cap('cancel')
                    folder=sample_game(root)
                    c.click('BeginHanhuaStudio')
                    expect(run.drive_native_folder_picker(c,folder)=='selected','game folder was not accepted')
                    wait_visible(c,'SourceSampleRow0')
                    expect(value(c,'SourceSampleRow0')=='雨が止んだ。' and value(c,'SourceSampleRow1')=='港まで歩こう。',
                           'native preview missed dialogue or showed script')
                    time.sleep(.58)
                cap('hanhua')
                check_titles('JobLogTitle', 'InspectorTitle')
                for page in ('home','cancel'):
                    errors.extend(design.home_errors(frames[page],'hanhua'))
                errors.extend(landing._work_errors(frames['hanhua'],'hanhua'))
                errors.extend(design.work_errors('hanhua',frames['hanhua']['bounds']))
                expect('旅店物语' in value(c,'HanhuaSourcePath'), 'source path lost after picker')
                hanhua_case(c,out,stats)
                c.resize(536,740,allow_offscreen=True)
                cap('hanhua-compact')
                errors.extend(design.compact_work_errors(frames['hanhua-compact'],'hanhua'))
                c.click('HanhuaGlossaryQuickButton')
                wait_visible(c,'HanhuaGlossaryText')
                expect('主人公' in value(c,'HanhuaGlossaryText'), 'compact glossary lost its value')
                c.click('HanhuaGlossaryClose')
                c.resize(1080,760,allow_offscreen=True)
                c.click('ChatModeItem');c.click('BrowseRecentChats');c.click('BrowseChat_chat-history');time.sleep(.3);cap('history')
                errors.extend(design.work_errors('chat', frames['history']['bounds']))
                errors.extend(landing.check_pointer_targets(c, frames['history'], ('MessageInput', 'SendButton'),
                                                    'chat-history', stats))
                typ=c.req('transcript-type')
                run.put(out/'typography.json',typ)
                expect({p['role'] for p in typ['paragraphs']}=={'question','reply'}, 'missing native question or reply')
                for p in typ['paragraphs']:
                    errors.extend(design.type_errors(p['size'],p['line'],role=p['role']))
                    if p['role']=='reply':
                        expect('SimSun' in p['family'], 'reply lost Ming typeface')
                required = ('EditUserMessageButton','UserMessageCopyAction','QuoteAssistantMessage',
                            'ClipReplyButton','AssistantMessageCopyAction','SendReplyToVideo')
                expect(all(k in frames['history']['bounds'] for k in required),'missing message actions')
                c.click('ClipReplyButton');time.sleep(.22);cap('clip')
                drawer=frames['clip']['bounds']
                expect(drawer['ClipsContent']['x']>=drawer['TranscriptShell']['x']+drawer['TranscriptShell']['w']-1, 'drawer overlaps text')
                c.click('ActivityDrawerRemoveClip')
                expect('ActivityDrawerRemoveClip' not in c.req('rects')['bounds'], 'removed clip remains')
                c.click('ClipReplyButton')
                wait_visible(c,'ActivityDrawerRestoreClip')
                c.click('ActivityDrawerRestoreClip')
                expect('铜铃' in value(c,'MessageInput'), 'clip did not restore the original reply to draft')
            elif theme=='orbit':
                c.click('SettingsButton');c.click('AppearanceSettingsSectionItem');time.sleep(.47);cap('settings')
                errors.extend(design.work_errors('settings',frames['settings']['bounds']))
                b = frames['settings']['bounds']
                errors.extend(design.disclosure_errors(b.get('AppearanceThemePicker'), b.get('AppearanceMoreThemesExpander')))
                c.click('CloseSettingsButton')
                appearance_case(c,out,stats)
        finally:
            active=False
            t.join()
            c.stop()
            run.put(out/(theme+'.json'),stats)
            # Bind the observed targets and the separate input results to the
            # signed-off receipt, including the return path and old session.
            if 'pointerTargets' in stats:
                report.setdefault('pointerTargets', {}).update(stats['pointerTargets'])
            if theme == 'folio':
                report['keyboard'] = stats.get('keyboard', {})
                report['folderCancelPreservedKind'] = stats.get('folderCancelPreservedKind', False)
            if stats.get('unexpectedForeground'):
                errors.append(f'{theme}: captured foreground')



if __name__ == '__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('--exe', type=Path, required=True)
    parser.add_argument('--out', type=Path, required=True)
    args=parser.parse_args()
    out=args.out.resolve()
    app=args.exe.resolve(strict=True)
    out.mkdir(parents=True,exist_ok=False)
    errors=[]
    report={'status':'RUNNING','exe':str(app),'sha':run.sha(app),'motion':{},'errors':errors}
    run.put(out/'receipt.json',report)
    for theme in ('cinema','disabled','pine','folio','orbit','large'):
        try:
            inspect(theme)
        except Exception:
            errors.append(f'{theme}: {traceback.format_exc()}')
            print(errors[-1], flush=True)
        run.put(out/'receipt.json',report)
    try:
        report["chat"]=verify_send(app, out)
    except Exception:
        errors.append(f"chat: {traceback.format_exc()}")
    errors.extend(motion.assess_video_studio_motion_pair(report['motion'].get('True'),report['motion'].get('False')))
    report['status']='FAIL' if errors else 'PASS'
    run.put(out/'receipt.json',report)
    print(report['status'], errors,flush=True)
    raise SystemExit(int(bool(errors)))
