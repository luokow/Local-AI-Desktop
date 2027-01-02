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
import operations
import design_parity as design
import landing_continuity as landing
from footer_actions import wait_until

# Each window keeps its original action order. Full runs share the pine
# window across the two sections, and always compare both video preferences.
SECTIONS = ("video", "hanhua", "history", "home", "settings", "large", "chat", "model")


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

    def adjust_visible_draft(stage: str, aspect: str, seconds: str) -> None:
        bounds = client.req("rects")["bounds"]
        required = ("VideoDraftLandscape", "VideoDraftSquare", "VideoDraftPortrait",
                    "VideoDraftDuration5", "VideoDraftDuration10", "VideoDraftDuration15")
        old_row = ("VideoStudioLandscape", "VideoStudioSquare", "VideoStudioPortrait",
                   "VideoStudioDuration5", "VideoStudioDuration10", "VideoStudioDuration15")
        expect("VideoPreviewMetricButton" in bounds,
               f"{stage}: draft dimensions and duration cannot open direct controls")
        expect(not any(control in bounds for control in old_row),
               f"{stage}: duplicated the text-draft quick-settings row")
        metric, displayed_duration = value(client, "VideoPreviewMetric"), value(client, "VideoPreviewDuration")
        expect("×" in metric and displayed_duration.strip(),
               f"{stage}: the directly clickable header does not expose the current draft dimensions and duration")
        client.click("VideoPreviewMetricButton")
        bounds = client.req("interactive-rects")["bounds"]
        expect(all(control in bounds for control in required),
               f"{stage}: dimensions and duration did not open direct controls")
        client.click(aspect)
        client.click(seconds)
        client.req("close-flyout", "VideoPreviewMetricButton")
        frame = client.req("rects")["bounds"].get("VideoCompositionFrame")
        expect(frame is not None and frame["h"] > frame["w"],
               f"{stage}: portrait choice did not update the visible composition frame")
        client.click("VideoJobParametersExpander")
        width, height = value(client, "VideoJobWidthSetting"), value(client, "VideoJobHeightSetting")
        duration = value(client, "VideoJobDurationSetting")
        client.click("CloseVideoJobParametersButton")
        timeline = value(client, "VideoPreviewTimelineText")
        displayed_duration = value(client, "VideoPreviewDuration")
        expect(float(width) < float(height) and float(duration) == 5
               and "5" in displayed_duration and timeline.endswith("0:05"),
               f"{stage}: direct controls did not update the draft parameters and planned timeline")
        record["steps"].append({"stage": stage, "aspect": aspect, "width": width,
                                "height": height, "duration": duration, "timeline": timeline,
                                "displayedDuration": displayed_duration, "compositionFrame": frame})

    client.click("VideoStudioImageMode")
    expect(selected(client, "VideoConditioningMode") == "FirstFrame",
           "image mode did not select the first-frame draft")
    adjust_visible_draft("image-draft", "VideoDraftPortrait", "VideoDraftDuration5")
    if "VideoConditioningMode" in client.req("rects")["bounds"]:
        client.select("VideoConditioningMode", "Text")
    else:
        client.click("VideoStudioTextMode")
    client.click("VideoStudioLandscape")
    client.click("VideoStudioDuration10")
    client.click("StudioInsertTemplate")
    client.click("ConfirmVideoTemplateButton")
    expect("ClearAppliedTemplateButton" in client.req("rects")["bounds"],
           "template was not applied to the current draft")
    adjust_visible_draft("template-draft", "VideoDraftPortrait", "VideoDraftDuration5")
    client.click("ClearAppliedTemplateButton")

    client.click("VideoStudioLandscape")
    client.click("VideoJobParametersExpander")
    width, height = value(client, "VideoJobWidthSetting"), value(client, "VideoJobHeightSetting")
    record["steps"].append({"control": "VideoStudioLandscape", "width": width, "height": height})
    expect(float(width) > float(height), "landscape button did not apply a landscape job size")
    client.click("CloseVideoJobParametersButton")
    for control, expected in (("VideoStudioDuration5", "5"), ("VideoStudioDuration15", "15")):
        client.click(control)
        bounds = client.req("rects")["bounds"]
        expect(control in bounds and "VideoDurationSummaryText" not in bounds,
               f"{control}: redundant duration beside generation settings")
        expect("VideoPreviewMetric" in bounds and "VideoPresetText" not in bounds,
               f"{control}: repeated preview dimensions")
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


def check_action_routes(c, page, frame, errors):
    bounds = frame["bounds"]
    menu = {}
    for anchor in ("MoreActionsButton", "StudioHomeMore", "HanhuaComposerMoreButton", "HanhuaMoreButton"):
        if anchor not in bounds:
            continue
        c.click(anchor)
        menu.update(c.req("interactive-rects")["bounds"])
        if anchor == "MoreActionsButton":
            for group in ("ChatReferencesGroup", "ChatSessionGroup"):
                if group in c.req("interactive-rects")["bounds"]:
                    c.expand(group)
                    menu.update(c.req("interactive-rects")["bounds"])
                    c.window_key(27)
                    time.sleep(.22)
        c.window_key(27)
        time.sleep(.22)
    errors.extend(design.action_route_errors(page, bounds, menu))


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


def interrupt_new_chat(client, out, home):
    """Leaving a transition midway must restore the editor and its adjacent actions."""
    origin = client.req("rects")["bounds"]["ChatComposerSurface"]
    client.req("click", "NewSessionButton")
    # Exclude time waiting for the command to reach the UI thread. Confirm
    # the actual card is between its two endpoints just before leaving.
    start = time.perf_counter()
    time.sleep(.065)
    # The layout can already have its resting coordinates before composition
    # presents the first moving frame. Leave at the first actual intermediate
    # position, within the original 340 ms deadline. A static card still fails.
    samples = []
    while True:
        middle = client.req("rects")["bounds"]["ChatComposerSurface"]
        elapsed = round((time.perf_counter() - start) * 1000)
        samples.append([elapsed, middle["y"]])
        if elapsed >= 340 or home["y"] + 4 < middle["y"] < origin["y"] - 4:
            break
    client.req("click", "HanhuaModeItem")
    expect("BeginHanhuaStudio" in client.req("rects")["bounds"], "interruption did not leave chat")
    time.sleep(.1)
    client.req("click", "ChatModeItem")
    time.sleep(.55)
    frame = client.req("rects")
    client.shot(out / "chat-interrupted.png")
    run.put(out / "chat-interrupted.json", frame)
    card = frame["bounds"]["ChatComposerSurface"]
    result = dict(leaveMs=elapsed, origin=origin, home=home, middle=middle, returned=card, samples=samples)
    errors = landing.check_pointer_targets(client, frame,
        ["MessageInput", "SendButton", "StarterModule_organize", "BrowseRecentChats"], "returned", result)
    expect(elapsed < 340 and home["y"] + 4 < middle["y"] < origin["y"] - 4, f"missed interruption: {result}")
    expect(not errors and all(abs(card[key] - home[key]) <= 2 for key in ("x","y","w","h")),
           f"interrupted return left a displaced or covered control: {errors}, {result}")
    return result


def verify_send(exe, out):
    import chat_continuity as chat
    import model_start_feedback as feedback
    import navigation_motion as motion
    # The request is received only by the existing isolated loopback fixture.
    def configure(directory):
        run.put(directory / "local-chat/data/reading-layout.json",
                dict(BodyFontSize=14, LineSpacingPercent=100, NavigationDock="top", InterfaceMotion=True))
        return [chat.session("A", []), chat.named("B", "上一条", "旧问题", "已有回复")]
    with chat.fixture(exe, configure) as (client, root, doc, req):
        client.resize(1080,760,allow_offscreen=True)
        # Unlike the all-history layout exercise, only one workspace has recents.
        homes, references = {}, {}
        for page in ("Video", "Hanhua", "Chat"):
            client.click(page + "ModeItem")
            controls = client.req("rects")["bounds"]
            target = {"Video":"BeginVideoStudio", "Hanhua":"BeginHanhuaStudio", "Chat":"MessageInput"}[page]
            expect(target in controls, "tab did not switch to " + page)
            homes[page] = controls["ChatComposerSurface" if page == "Chat" else "StudioHomeCard"]
            references[page] = motion.native_frame(client.hwnd)
        expect(max(b["y"] for b in homes.values()) - min(b["y"] for b in homes.values()) <= 2,
               f"mixed history shifted landing cards: {homes}")
        def cycle():
            for page in ("Video","Hanhua","Video","Chat","Hanhua","Chat"):
                client.req("click", page + "ModeItem")
                time.sleep(.083)
        try:
            cycle_frames = motion.capture_home_action(client, out, "cycle", cycle, references)
        except AssertionError as error:
            # Same sampling rule as video. Repeat only a complete, stable
            # sequence whose native capture stalled. Do not retry a UI failure.
            if not str(error).startswith("interrupted tab sampling:"):
                raise
            first = out / "first-cycle"
            first.mkdir()
            for image in out.glob("cycle-*.png"):
                image.replace(first / image.name)
            (first / "sampling.txt").write_text(str(error), encoding="utf-8")
            cycle_frames = motion.capture_home_action(client, out, "cycle", cycle, references)
            cycle_frames["firstCapture"] = str(error)
        client.set_value("MessageInput","雨后\r\n写一个开头")
        time.sleep(.45)
        before=client.req("rects")
        expect("ChatEmptyState" in before["bounds"] and "SessionPicker" not in before["bounds"], "typing opened chat")
        client.shot(out/"chat-draft.png")
        marker = root / "delay-model-health"
        marker.touch()
        try:
            move = motion.capture_home_action(client, out, "chat", lambda: client.req("click", "SendButton"))
            waiting = feedback.wait_starting(client, "聊天")
            bounds = client.req("rects")["bounds"]
            expect(not design.session_header_errors("chat", bounds, expect_notice=True), "first-turn feedback detached")
            waiting["clock"] = feedback.preparation_clock(client, req)
            client.shot(out / "chat-starting.png")
            client.select("SessionPicker", "B")
        finally:
            marker.unlink(missing_ok=True)
        posted=chat.request(req)[-1]["content"]
        expect(client.info("ComposerModelButton")["itemStatus"] in ("聊天模型已启动", "聊天模型已复用"),
               "stale model state after a session switch")
        client.select("SessionPicker","A")
        expect("写一个开头" in posted and "雨后" in posted, "no multiline send")
        wait_visible(client,"SessionPicker")
        client.shot(out/"chat-submitted.png")
        (root/"reply-to-chat").touch()
        chat.committed(doc,lambda s:len(s["history"])==2)
        completed=client.req("rects")
        issues=design.session_header_errors("chat", completed["bounds"], expect_notice=True)
        expect(not issues, f"completion feedback: {issues}")
        completed["notice"] = client.info("ChatWorkspaceStatus")["text"]
        client.shot(out/"chat-completed.png")
        run.put(out/"chat-completed.json", completed)
        expect(completed["notice"].startswith("本轮完成"), f"stale completion: {completed['notice']}")
        client.select("SessionPicker","B")
        wait_visible(client,"ClipReplyButton")
        custom=client.req("transcript-type")
        expect({p["role"] for p in custom["paragraphs"]}=={"question","reply"}, "custom roles missing")
        for p in custom["paragraphs"]:
            expect(not design.type_errors(p["size"],p["line"],role=p["role"],custom=(14,24)),
                   f"custom typography overwritten {p}")
        return dict(typingStayedHome=True,receivedByLoopback=True,committed=True,custom=custom,
                    homes=homes,cycle=cycle_frames,entry=move,waiting=waiting,changedWhileWaiting=True,
                    completion=completed["notice"], interrupted=interrupt_new_chat(client, out, homes["Chat"]))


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


def inspect(theme, section=None):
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
            bounds = frame["bounds"]
            if "WorkspaceSessionBar" in bounds:
                which = "video" if "VideoPromptInput" in bounds else "chat" if "MessageInput" in bounds else "hanhua"
                errors.extend(design.session_header_errors(which, bounds))
            pic=out/(theme+'-'+page+'.png')
            c.shot(pic)
            run.put(pic.with_suffix('.json'),frame)
            stats['states'][page]=[Image.open(pic).size,frame['width'],frame['height'],c.dpi]
            report['observed'].append(theme + '.' + page)
            print(theme,page,stats['states'][page],flush=True)
        try:
            t.start()
            c.start(configure)
            operations.wait_for_workspace(c)
            c.resize(1080,760,allow_offscreen=True)
            steps = stats['steps'] = []
            if theme == 'large':
                def check_entry(key):
                    for width in (530, 460, 420, 400):
                        c.resize(width, 814 if width == 530 else 675)
                        label = c.req("entry-label", key)
                        item = dict(label=label, hits={})
                        stats.setdefault("narrowEntries", {}).setdefault(key, {})[str(width)] = item
                        expect(label["text"] and not label["trimmed"] and label["arrowVisible"],
                               f"{key} clipped at UI size 22, width {width}: {label}")
                        bounds = c.req("rects")["bounds"]
                        label_errors = design.continuation_label_errors(bounds)
                        expect(not label_errors, f"{key} at {width}: {label_errors}")
                        controls = ["HomeGameKind", "HomeImageKind"] if key == 'BeginHanhuaStudio' else [
                            "ImportFirstFrame", "VideoHomeParameters", "ExpandHomeVideoPrompt"]
                        for control in [*controls, "StudioHomeMore", key]:
                            rect = bounds[control]
                            # Geometry and centre hits alone missed a clipped right edge in the source selector.
                            hits = [c.req("hit-test-point", control, f"{x:.3f},{rect['y']+rect['h']/2:.3f}")["ownsFirst"]
                                    for x in (rect["x"] + 4, rect["x"] + rect["w"] / 2, rect["x"] + rect["w"] - 4)]
                            item["hits"][control] = hits
                            expect(all(hits), f"{control} clipped at {width}: {hits}")
                        if key == 'BeginHanhuaStudio':
                            for control in controls:
                                option = c.info(control)
                                expect(option["accessibleName"] and option["accessibleName"] == option["tooltip"],
                                       f"{control} lost its full name at {width}")
                    if key == 'BeginHanhuaStudio':
                        # Rebuild the shortcuts at the narrow width. Resizing from wide alone
                        # used to conceal a clipped first shortcut and an unreachable New button.
                        for option in ('HomeImageKind', 'HomeGameKind'):
                            c.click(option)
                            row = c.req("rects")["bounds"]
                            card = row["StudioHomeCard"]
                            row_hits = stats.setdefault('rebuiltShortcuts', {}).setdefault(option, {})
                            expect('NewHomeShortcut' in row and 'MoreStarterModules' in row,
                                   f"Missing shortcut actions after {option}")
                            for name, rect in row.items():
                                if name not in ('NewHomeShortcut', 'MoreStarterModules') and not name.startswith('StarterModule_'):
                                    continue
                                expect(rect["x"] >= card["x"] - 1 and rect["x"] + rect["w"] <= card["x"] + card["w"] + 1,
                                       f"Clipped {name} after {option}: {rect}, card {card}")
                                if name.startswith('StarterModule_'):
                                    continue  # A separate management button owns the right edge.
                                hits = [c.req("hit-test-point", name, f"{x:.3f},{rect['y']+rect['h']/2:.3f}")["ownsFirst"]
                                        for x in (rect["x"] + 4, rect["x"] + rect["w"] / 2, rect["x"] + rect["w"] - 4)]
                                row_hits[name] = hits
                                expect(all(hits), f"{name} unreachable after {option}: {hits}")
                    c.resize(1080, 760, allow_offscreen=True)

                # The medium inspector is narrower than the stacked one. Check both
                # with the same loaded font and real content in the preview.
                c.click('VideoModeItem')
                check_entry('BeginVideoStudio')
                c.click('BeginVideoStudio')
                wait_visible(c, 'StudioInsertTemplate')
                cap('video')
                check_titles('StudioCanvasLabel', 'StudioSettingsLabel')
                errors.extend(design.video_header_errors(frames['video']['bounds']))
                c.resize(536,740,allow_offscreen=True)
                cap('video-compact')
                errors.extend(design.compact_work_errors(frames['video-compact'], 'video'))
                c.set_value('VideoPromptInput', '雨后河面上一艘木船缓慢经过，远景，安静环境声。')
                wait_visible(c, 'VideoShotPreviewButton')
                c.resize(600,640,allow_offscreen=True)
                short = c.req('rects')
                run.put(out/'large-video-short.json', short)
                errors.extend(design.short_composer_errors(short, 'video'))
                expect('雨后河面上一艘木船缓慢经过' not in value(c, 'VideoShotSummary'),
                       'inline shot plan repeats the visible prompt')
                c.resize(1080,760,allow_offscreen=True)
                c.click('HanhuaModeItem')
                check_entry('BeginHanhuaStudio')
                c.click('BeginHanhuaStudio')
                expect(run.drive_native_folder_picker(c, sample_game(root))=='selected', 'large type folder picker')
                wait_visible(c, 'SourceSampleRow0')
                cap('hanhua')
                check_titles('JobLogTitle', 'InspectorTitle')
                c.resize(536,740,allow_offscreen=True)
                cap('hanhua-compact')
                expect('SourceSampleRow0' in frames['hanhua-compact']['bounds'], 'missing first row in compact preview')
                errors.extend(design.compact_work_errors(frames['hanhua-compact'], 'hanhua'))
                c.resize(600,640,allow_offscreen=True)
                short = c.req('rects')
                run.put(out/'large-hanhua-short.json', short)
                errors.extend(design.short_composer_errors(short, 'hanhua'))
                c.resize(390,450,allow_offscreen=True)
                tiny = c.req('rects')
                errors.extend(design.short_composer_errors(tiny, 'hanhua'))
                expect('HanhuaMoreButton' not in tiny['bounds'], 'clipped second menu on a short window')
                expect({'HanhuaKind', 'HanhuaEngine'} <= tiny['bounds'].keys(), 'missing direct task options')
                c.click('HanhuaComposerMoreButton')
                for key in ('HanhuaMoreGlossaryItem', 'HanhuaMoreInfoItem'):
                    expect(c.info(key)['enabled'], f'{key} missing from merged menu')
                c.window_key(27)
            elif theme=='folio':
                for name in ('Chat','Video','Hanhua'):
                    c.click(name+'ModeItem');time.sleep(.25);cap(name.lower())
                    errors.extend(landing.check_pointer_targets(c, frames[name.lower()], landing.HOME_CONTROLS[name.lower()],
                                                        name.lower(), stats))
                    check_action_routes(c, name.lower(), frames[name.lower()], errors)
                for name, frame in frames.items():
                    errors.extend(design.home_errors(frame, name))
                errors.extend(design.compare_homes(frames))
                expect(c.focus('HomeImageKind')['id']=='HomeImageKind', 'cannot focus image type')
                c.window_key(run.con.VK_SPACE)
                wait_until(c, lambda: '图片' in value(c, 'SourceHint'))
                c.click('VideoModeItem')
                c.click('HanhuaModeItem')
                expect('图片' in value(c, 'SourceHint'), 'image kind changed on returning to home')
                expect(c.focus('BeginHanhuaStudio')['id']=='BeginHanhuaStudio', 'folder action cannot receive focus')
                c.window_key(run.con.VK_SPACE)
                expect(run.drive_native_folder_picker(c)=='cancelled','image folder not cancelled')
                time.sleep(.3)
                expect('图片' in value(c, 'SourceHint'), 'image kind changed on cancel')
                stats['folderCancelPreservedKind'] = True
                c.click('ChatModeItem')
                errors.extend(landing.check_pointer_targets(c, c.req('rects'), landing.HOME_CONTROLS['chat'],
                                                    'chat-return', stats))
                check_window_input(c, 'MessageInput', stats)
                c.click('VideoModeItem')
                check_window_input(c, 'StudioHomePrompt', stats)
                c.set_value('StudioHomePrompt', '秋雨落在桥面。')
                c.click('ExpandHomeVideoPrompt')
                expect('秋雨' in value(c, 'ExpandedEditorText'), 'wrong video draft in expanded editor')
                c.set_value('ExpandedEditorText', '秋雨落在桥面。\r\n一只船经过。')
                c.click('ExpandedEditorCloseButton')
                expect('一只船' in value(c, 'StudioHomePrompt'), 'video edits lost on collapse')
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
                import navigation_motion as motion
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
                stats['returnMotion'] = motion.capture_studio_return(c, out, 'video', enabled)
                report['returnMotion'].setdefault('video', []).append(stats['returnMotion'])
            elif theme=='pine' and section != 'history':
                import navigation_motion as motion
                c.click('HanhuaModeItem');cap('home')
                if 'BeginHanhuaStudio' in c.req('rects')['bounds']:
                    c.click('BeginHanhuaStudio')
                    expect(run.drive_native_folder_picker(c)=='cancelled','game picker did not cancel')
                    time.sleep(.29);cap('cancel')
                    folder=sample_game(root)
                    c.click('BeginHanhuaStudio')
                    def choose():
                        expect(run.drive_native_folder_picker(c,folder)=='selected','game folder was not accepted')
                    report['motion']['hanhua'] = motion.capture_home_action(c,out,'hanhua',choose)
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
                check_action_routes(c, 'hanhua', frames['hanhua'], errors)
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
                stats['returnMotion'] = motion.capture_studio_return(c, out, 'hanhua', True)
                report['returnMotion']['hanhua'] = [stats['returnMotion']]
            if theme == 'pine' and section != 'hanhua':
                c.click('ChatModeItem');c.click('BrowseRecentChats');c.click('BrowseChat_chat-history');time.sleep(.3);cap('history')
                errors.extend(design.work_errors('chat', frames['history']['bounds']))
                check_action_routes(c, 'chat', frames['history'], errors)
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
                expect(value(c,'DrawerTitle')=='本对话摘录 · 1 条' and 'ClipsTitle' not in drawer
                       and 'ClipsCountText' not in drawer, 'clip count must share one heading')
                expect(value(c,'OpenClipsText')=='摘录夹', 'the open tray already shows the count')
                expect(drawer['ClipsContent']['x']>=drawer['TranscriptShell']['x']+drawer['TranscriptShell']['w']-1, 'drawer overlaps text')
                c.click('ActivityDrawerRemoveClip')
                expect('ActivityDrawerRemoveClip' not in c.req('rects')['bounds'], 'removed clip remains')
                expect(value(c,'DrawerTitle')=='本对话摘录', 'empty tray kept a stale count')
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



def verify_saved_drafts(exe, directory):
    """Follow the same unsent text through New, Recent and a process restart."""
    from image_generation import pressed, until, wait_for_workspace, draft_detail_bounds
    from window_layout import normal_close
    pages = {
        "chat": ("ChatModeItem", "SessionPicker", "MessageInput", "MessageInput", "ChatEmptyState"),
        "video": ("VideoModeItem", "VideoSessionPicker", "StudioHomePrompt", "VideoPromptInput", "StudioIntroduction"),
        "image": ("ImageDockButton", "ImageHistory", "ImagePrompt", "ImagePrompt", "ImageIntroduction"),
    }
    saved = {}
    with tempfile.TemporaryDirectory(dir=directory) as temp:
        root = Path(temp)
        data = root / "local-chat/data"
        data.mkdir(parents=True)
        run.put(data/"reading-layout.json", dict(NavigationDock="top", UiFontSize=14, InterfaceMotion=False))
        for stage in ("recent", "reopen"):
            client = run.Client(exe, root, False)
            client.extra_env.update(LOCAL_AI_USER_ROOT=str(root/"test-user"), LOCAL_AI_IMAGE_FIXTURE="1")
            client.preserve_reading = True
            bounds = lambda: client.req("rects")["bounds"]
            def press(command):
                until(lambda: command in bounds())
                pressed(client, command)
            try:
                client.start()
                wait_for_workspace(client)
                client.resize(1100, 800)
                for kind, (mode, picker, editor, restored, intro) in pages.items():
                    press(mode)
                    selected = lambda: client.req("selected", picker)["id"]
                    if stage == "recent":
                        value = "新写的" + kind + "稿件，保存但不发送"
                        client.set_value(editor, value)
                        until(lambda: "NewSessionButton" in bounds())
                        assert intro in bounds(), kind
                        state = saved[kind] = dict(id=selected(), value=value)
                        press("NewSessionButton")
                        until(lambda: selected() != state["id"])
                        state["blank"] = selected()
                        assert intro in bounds() and not client.req("value", editor)["value"]
                        press("ResumeRecentChat")
                    state = saved[kind]
                    until(lambda: selected() == state["id"] and picker in bounds())
                    box = bounds()
                    assert intro not in box and "RecentChatStrip" not in box
                    assert client.req("value", restored)["value"] == state["value"], (kind,stage)
                    if kind == "image":
                        draft_detail_bounds(box)
                    heading = {"chat":"ChatDraftHeading", "image":"ImageDraftHeading"}.get(kind)
                    if heading:
                        body = "ChatDraftBodyText" if kind == "chat" else "ImageDraftText"
                        assert "草稿" in client.req("value", heading)["value"]
                        assert client.req("value", body)["value"] == state["value"]
                        if stage == "recent":
                            state["value"] += "，编辑并保留。"
                            client.set_value(editor, state["value"])
                            until(lambda: client.req("value", body)["value"] == state["value"])
                            assert abs(bounds()[heading]["x"] - box[heading]["x"]) <= 2
                    client.shot(directory / f"{kind}-draft-{stage}.png")
                    state[stage] = dict(id=selected(), visible=sorted(box),
                                        new=box["NewSessionButton"], toolbar=box["WorkspaceModeToolbar"])
                normal_close(client)
            finally:
                if client.process or int(client.desk):
                    client.stop()
        assert not (root/"received.jsonl").exists()
        return saved


def main(exe, directory, section=None):
    global app, out, errors, report
    out = directory.resolve()
    app = exe.resolve(strict=True)
    out.mkdir(parents=True, exist_ok=False)
    errors = []
    report = dict(status="RUNNING", exe=str(app), sha=run.sha(app), motion={}, returnMotion={},
                  observed=[], errors=errors)
    if section:
        report["section"] = section
    run.put(out/"receipt.json", report)
    selected = (section,) if section else SECTIONS
    themes = {"video": ("cinema", "disabled"), "hanhua": ("pine",), "history": ("pine",),
              "home": ("folio",), "settings": ("orbit",), "large": ("large",)}
    for theme in dict.fromkeys(t for key in selected for t in themes.get(key, ())):
        try:
            inspect(theme, section)
        except Exception:
            errors.append(f"{theme}: {traceback.format_exc()}")
            print(errors[-1], flush=True)
        run.put(out/"receipt.json", report)
    try:
        if "history" in selected:
            report["savedDrafts"] = verify_saved_drafts(app, out)
        if "chat" in selected:
            report["chat"] = verify_send(app, out)
        if "model" in selected:
            import model_start_feedback as feedback
            report["modelStart"] = feedback.check(app, out/"model-start")
        if "video" in selected:
            import navigation_motion as motion
            errors.extend(motion.assess_video_studio_motion_pair(report["motion"].get("True"),
                                                                report["motion"].get("False")))
    except Exception:
        errors.append(traceback.format_exc())
    report["status"] = "FAIL" if errors else "SECTION_PASS" if section else "PASS"
    run.put(out/"receipt.json", report)
    print(report["status"], errors, flush=True)
    return int(bool(errors))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--exe", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--section", choices=SECTIONS)
    args = parser.parse_args()
    raise SystemExit(main(args.exe, args.out, args.section))
