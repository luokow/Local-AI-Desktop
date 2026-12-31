"""Exercise the shipped WinUI controls against isolated loopback services, never user data."""
import argparse
from contextlib import contextmanager
import hashlib
import json
from pathlib import Path
import sys
import tempfile
import time

from PIL import Image
from image_generation import run, pressed, wait_for_workspace, normal_close, until
from footer_actions import MEDIA_FIXTURE
from workspace_api_fixture import receiver, IMAGE_MODEL, VIDEO_MODEL, HANHUA_MODEL, TASK

TARGETS = dict(image=("ImageDockButton",IMAGE_MODEL),video=("VideoModeItem",VIDEO_MODEL),
               hanhua=("HanhuaModeItem",HANHUA_MODEL))


def arrange(root, packaged=False):
    data = root / "local-chat/data"
    run.put(data / "reading-layout.json", dict(NavigationDock="top", InterfaceMotion=False))
    settings = run.get(data / "settings.json")
    custom=root/"separate-tools"
    custom.mkdir()
    settings.update(hanhua_pack_root=str(custom if packaged else run.HERE.parents[2]/"hanhua"),hanhua_python_exe=sys.executable)
    run.put(data / "settings.json",settings)
    source = root/"sample"/"data/scenario/start.ks"
    source.parent.mkdir(parents=True)
    source.write_bytes(b"\xef\xbb\xbfStart now[p]\r\n@jump storage=next.ks\r\n")
    book = data/"hanhua-sessions.json"
    state = run.get(book)
    state["sessions"][0].update(title="sample",sourcePath=str(root/"sample"))
    run.put(book,state)
    book = data/"video-sessions.json"
    state = run.get(book)
    state["sessions"][0].update(title="A river",draftPrompt="a still camera on the river")
    run.put(book,state)


def dialog(c, action="primary"):
    until(lambda:c.req("dialog-surface","count")["count"] == 1)
    time.sleep(.24)
    r = c.req("dialog-choice",action)
    assert r["result"] == dict(primary="Primary",secondary="Secondary",cancel="None")[action]
    time.sleep(.25)
    return r


def proof(c, out, name):
    c.req("capture-dialog")
    (out/(name+".png")).write_bytes((c.dir/"frame.png").read_bytes())


def editor(c, kind, out, base, events):
    pressed(c,"SettingsButton")
    assert c.req("settings-layout")["selectedTab"] == kind.title()+"SettingsSectionItem"
    c.click(kind.title()+"ApiOpen")
    until(lambda:c.req("dialog-surface","count")["count"] == 1)
    c.set_value("WorkspaceApiName","Test "+kind)
    c.set_value("WorkspaceApiAddress",base+("/api/v1" if kind=="video" else "/v1"))
    assert c.req("fixture-chat-api-key","WorkspaceApiKey","A") is True
    if kind=="image":
        c.click("WorkspaceApiFetch")
        until(lambda:"directory" in events)
        until(lambda:"WorkspaceApiModels" in c.req("interactive-rects")["bounds"])
        c.select("WorkspaceApiModels",IMAGE_MODEL)
        assert c.req("value","WorkspaceApiModel")["value"]==IMAGE_MODEL
    else:
        c.set_value("WorkspaceApiModel",TARGETS[kind][1])
    proof(c,out,kind+"-editor")
    choice=dialog(c)
    assert choice["label"]=="保存并选用",choice
    c.click("CloseSettingsButton")
    until(lambda:"CloseSettingsButton" not in c.req("rects")["bounds"])
    time.sleep(.25)
    c.shot(out/(kind+"-connected.png"))


@contextmanager
def opened(exe, root, out, fresh, prepare=arrange):
    c = run.Client(exe,root,False,history=fresh)
    c.extra_env.update(LOCAL_AI_USER_ROOT=str(root/"test-user"),PYTHONDONTWRITEBYTECODE="1",
                       LOCAL_AI_HANHUA_WORK_ROOT=str(root/"translation"))
    c.preserve_reading = True
    try:
        packaged=(exe.parent/"Resources"/"hanhua").is_dir()
        c.start(configure=(lambda folder: prepare(folder,packaged)) if fresh else None,preserve_settings=not fresh)
        wait_for_workspace(c)
        c.resize(1120,820)
        yield c
        normal_close(c)
    except Exception:
        try:
            c.shot(out/"unexpected.png")
            if c.req("dialog-surface","count")["count"]:
                proof(c,out,"unexpected-dialog")
        except Exception:
            pass
        raise
    finally:
        if c.process or int(c.desk):
            c.stop()


def active(data,kind):
    doc=run.get(data/(kind+"-sessions.json"))
    if kind=="hanhua":
        return next(s for s in doc["sessions"] if s["Id"]==doc["active_id"])
    return next(s for s in doc["sessions"] if s["id"]==doc["activeId"])


def check_no_plaintext(data):
    for file in data.rglob("*"):
        if file.is_file() and file.suffix in (".bin",".json",".log",".txt"):
            assert b"fixture-only-chat-alpha" not in file.read_bytes(), file.name


def select_for_branch(c, data, kind, scope):
    assert not active(data,kind).get("apiScopeId")
    pressed(c, "WorkspaceModelMenu")
    until(lambda:"QuickWorkspaceApi_0" in c.req("interactive-rects")["bounds"])
    c.click("QuickWorkspaceApi_0")
    until(lambda:active(data,kind).get("apiScopeId")==scope)


def verify(exe,out,kind):
    out.mkdir(parents=True,exist_ok=True)
    log=dict(case=kind,launched=False)
    def mark(name):
        print(kind, name,flush=True)
        log["stage"]=name
    with tempfile.TemporaryDirectory(prefix="api-workspace-") as folder, receiver() as (base, events, errors, ready):
        root=Path(folder)
        data=root/"local-chat/data"
        log.update(events=events,receiverErrors=errors)
        try:
            with opened(exe,root,out,True) as c:
                log["launched"]=True
                mark("open")
                pressed(c,TARGETS[kind][0])
                mark("editor")
                editor(c,kind,out,base,events)
                assert (data/(kind+"-api.bin")).is_file()
                assert not (data/"chat-api.bin").exists()
                scope=active(data,kind)["ApiScopeId" if kind=="hanhua" else "apiScopeId"]
                assert len(scope)==32
                mark("decline")
                if kind=="image":
                    c.set_value("ImagePrompt","blue paper")
                start=dict(image="ImageSubmit",video="StartVideoButton",hanhua="HanhuaComposerStartButton")[kind]
                pressed(c,start)
                dialog(c,"cancel")
                assert events==(["directory"] if kind=="image" else []) and not errors
                mark("accept")
                pressed(c,start)
                until(lambda:c.req("dialog-surface","count")["count"]==1)
                proof(c,out,kind+"-send")
                dialog(c)
                if kind=="image":
                    until(lambda:active(data,kind)["state"].lower()=="completed")
                    task=active(data,kind)
                    file=data/"generated-images"/(task["id"]+".png")
                    with Image.open(file) as image:
                        assert image.size==(1024,1024) and image.getpixel((32,32))==(66,88,136)
                    assert hashlib.sha256(file.read_bytes()).hexdigest()==task["result"]["sha256"].lower()
                    assert IMAGE_MODEL in task["apiReceipt"]
                    assert events==["directory","image"]
                elif kind=="video":
                    until(lambda:"query" in events,20)
                    mark("stop-waiting")
                    pressed(c,"CancelVideoButton")
                    until(lambda:"CancelVideoButton" not in c.req("rects")["bounds"])
                    task=active(data,kind)
                    assert task["apiPending"]["taskId"]==TASK
                    assert events.count("video")==1 and not errors
                else:
                    mark("translated-copy")
                    original=root/"sample/data/scenario/start.ks"
                    copy=root/"sample-简中/data/scenario/start.ks"
                    until(lambda:copy.is_file() and "现在开始" in copy.read_text(encoding="utf-8-sig"),25)
                    assert original.read_bytes().replace(b"Start now","现在开始".encode())==copy.read_bytes()
                    until(lambda:str(active(data,kind).get("ResultStatus","")).lower()=="succeeded")
                    assert events==["translation"]
                    if (exe.parent/"Resources"/"hanhua").is_dir():
                        assert run.get(data/"settings.json")["hanhua_pack_root"]==str(root/"separate-tools")
                        assert not list((root/"separate-tools").iterdir())
                c.shot(out/(kind+"-result.png"))
                assert not errors
            check_no_plaintext(data)
            mark("reopen")
            ready.set()
            with opened(exe,root,out,False) as c:
                pressed(c,TARGETS[kind][0])
                task=active(data,kind)
                assert task["ApiScopeId" if kind=="hanhua" else "apiScopeId"]==scope
                if kind=="video":
                    assert "查询任务" in c.info("StartVideoButton")["accessibleName"]
                    assert events.count("download")==0
                    mark("query")
                    pressed(c,"StartVideoButton")
                    until(lambda:active(data,kind).get("lastOutputPath"),20)
                    task=active(data,kind)
                    assert not task.get("apiPending")
                    file=Path(task["lastOutputPath"])
                    assert file.read_bytes()==MEDIA_FIXTURE.read_bytes()
                    assert events.count("video")==1 and events.count("query")>=2 and events.count("download")==1
                    assert len(task["versions"])==1 and VIDEO_MODEL in task["versions"][0]["request"]["apiReceipt"]
                    c.shot(out/"clip.png")
                    mark("reuse-api-shot")
                    clip_request=task["versions"][0]["request"]
                    assert clip_request["apiOrigin"]["editor"]["text"]=="a still camera on the river"
                    assert not clip_request.get("origin")
                    c.set_value("VideoPromptInput","different unsent draft")
                    pressed(c,"ReuseVideoVersionButton")
                    until(lambda:c.req("value","VideoPromptInput")["value"]=="a still camera on the river")
                    until(lambda:c.info("ReuseVideoVersionButton")["enabled"] and
                          active(data,kind).get("previousDraft",{}).get("editor",{}).get("text")=="different unsent draft")
                    if "RestoreVideoDraftButton" not in c.req("rects")["bounds"]:
                        pressed(c,"ClipMenuButton")
                    c.click("RestoreVideoDraftButton")
                    until(lambda:c.req("value","VideoPromptInput")["value"]=="different unsent draft")
                    assert events.count("video")==1 and not errors
                    mark("continue-from-clip")
                    pressed(c,"NewSessionButton")
                    until(lambda:"WorkspaceContinueShortcut" in c.req("rects")["bounds"])
                    # A reader can block Windows' atomic replacement even with delete
                    # sharing. Force that failure once and check the original survives.
                    book=data/"video-sessions.json"
                    previous=book.read_bytes()
                    before_ids={row["id"] for row in json.loads(previous)["sessions"]}
                    before_frames=set((data/"video-clips").glob("next-*.png"))
                    with book.open("rb"):
                        pressed(c,"WorkspaceContinueShortcut")
                        until(lambda:"HistoryOpenError" in c.req("rects")["bounds"],20)
                        log["protectedFailure"]=c.req("value","HistoryOpenError")["value"]
                        assert "占用" in log["protectedFailure"] and c.info("WorkspaceContinueShortcut")["enabled"]
                        assert book.read_bytes()==previous
                        assert set((data/"video-clips").glob("next-*.png"))==before_frames
                        assert events.count("video")==1 and events.count("download")==1
                    mark("continue-after-unlock")
                    # Observe the UI first. Polling the file mid-save can itself
                    # manufacture the locked-file failure exercised above.
                    before_id=c.req("selected","VideoSessionPicker")["id"]
                    pressed(c,"WorkspaceContinueShortcut")
                    until(lambda:c.req("selected","VideoSessionPicker")["id"]!=before_id,20)
                    draft=active(data,kind)
                    assert draft.get("firstFramePath")
                    assert {row["id"] for row in run.get(book)["sessions"]}-before_ids=={draft["id"]}
                    assert draft["id"]!=task["id"] and not draft.get("apiScopeId") and not draft.get("lastOutputPath")
                    with Image.open(draft["firstFramePath"]) as frame:
                        frame.load()
                        log["frame"]=frame.size
                        frame.save(out/"closing-frame.png")
                    mark("first-frame-no-receipt")
                    c.set_value("VideoPromptInput","the river turns east")
                    log["localFrame"]=c.req("value","VideoPreviewMetric")["value"]
                    pressed(c,"VideoJobParametersExpander")
                    until(lambda:"CloseVideoJobParametersButton" in c.req("rects")["bounds"])
                    assert c.info("VideoJobStepsSetting")["enabled"]
                    steps=c.req("value","VideoJobStepsSetting")["value"]
                    pressed(c,"CloseVideoJobParametersButton")
                    until(lambda:"CloseVideoJobParametersButton" not in c.req("rects")["bounds"])
                    select_for_branch(c,data,kind,scope)
                    log["planned"]=c.req("value","VideoPreviewMetric")["value"]
                    pressed(c,"VideoJobParametersExpander")
                    until(lambda:"CloseVideoJobParametersButton" in c.req("rects")["bounds"])
                    log["localStepsEnabled"]=c.info("VideoJobStepsSetting")["enabled"]
                    log["cloudHint"]=c.req("value","ParameterPageHint")["value"]
                    random="VideoJobRandomSeedSetting"
                    if c.toggle_state(random)["isOn"]: c.toggle(random)
                    assert "未使用" not in c.info("VideoJobSeedSetting")["accessibleName"]
                    c.set_value("VideoJobSeedSetting","31415")
                    c.toggle(random)
                    until(lambda:"未使用" in c.info("VideoJobSeedSetting")["accessibleName"])
                    assert c.req("value","VideoJobSeedSetting")["value"]=="31415"
                    log["cloudLabels"]=[c.info("VideoJob"+side+"Setting")["accessibleName"] for side in ("Width","Height")]
                    log["cloudFrame"]=c.req("value","VideoAspectSummary")["value"]
                    c.shot(out/"cloud-settings.png")
                    assert "参考" in log["cloudHint"] and "档位" in log["cloudHint"] and all("参考" in label for label in log["cloudLabels"]), "cloud resolution reference"
                    assert "提交" in log["cloudFrame"] and log["planned"] in log["cloudFrame"]
                    pressed(c,"CloseVideoJobParametersButton")
                    until(lambda:"CloseVideoJobParametersButton" not in c.req("rects")["bounds"])
                    pressed(c,start)
                    until(lambda:c.req("dialog-surface","count")["count"]==1)
                    proof(c,out,"frame-confirmation")
                    dialog(c)
                    until(lambda:"first-frame" in events,15)
                    until(lambda:"核对任务" in c.info(start)["accessibleName"])
                    assert not active(data,kind)["apiPending"].get("taskId")
                    assert not errors and events.count("first-frame")==1
                    log["pendingMessage"]=c.req("value","VideoJobStatus")["value"]
                    c.shot(out/"no-id.png")
                else:
                    mark("return-to-local")
                    pressed(c,"SettingsButton")
                    c.click(kind.title()+"ApiOpen")
                    until(lambda:c.req("dialog-surface","count")["count"]==1)
                    assert c.req("value","WorkspaceApiModel")["value"]==TARGETS[kind][1]
                    c.click("WorkspaceApiLocal")
                    until(lambda:c.req("dialog-surface","count")["count"]==0)
                    assert not active(data,kind).get("ApiScopeId" if kind=="hanhua" else "apiScopeId")
                    c.click("CloseSettingsButton")
                    c.shot(out/(kind+"-restored.png"))
                    if kind=="image":
                        mark("continue-from-image")
                        pressed(c,"NewSessionButton")
                        until(lambda:"ImageContinueShortcut" in c.req("rects")["bounds"])
                        pressed(c,"ImageContinueShortcut")
                        canvas=until(lambda:active(data,kind).get("draftPlan",{}).get("canvas"))
                        assert canvas["id"]==task["id"] and canvas["sha256"]==task["result"]["sha256"]
                        log["recent"]=c.info("ResumeRecentChat")["accessibleName"]
                        assert IMAGE_MODEL in log["recent"] and "种子" not in log["recent"]
                        select_for_branch(c,data,kind,scope)
                        c.set_value("ImagePrompt","blue mountains")
                        pressed(c,start)
                        dialog(c)
                        until(lambda:active(data,kind)["state"].lower()=="completed")
                        current=active(data,kind)
                        assert current["id"]!=task["id"] and current["apiScopeId"]==scope
                        assert hashlib.sha256(file.read_bytes()).hexdigest()==task["result"]["sha256"].lower()
                        assert events==["directory","image","edit"]
                        c.shot(out/"continued.png")
            check_no_plaintext(data)
            assert not errors
            if kind=="video":
                mark("check-uncertain-on-reopen")
                sent=list(events)
                with opened(exe,root,out,False) as c:
                    pressed(c,TARGETS[kind][0])
                    until(lambda:"核对任务" in c.info(start)["accessibleName"])
                    log["reopenedMessage"]=c.req("value","VideoJobStatus")["value"]
                    reopened=run.get(book)
                    added=[row["id"] for row in reopened["sessions"] if row["id"] not in before_ids]
                    assert added==[draft["id"]] and reopened["activeId"]==draft["id"]
                    assert next(row for row in reopened["sessions"] if row["id"]==task["id"])["lastOutputPath"]==str(file)
                    log["draftsAddedAfterReopen"]=len(added)
                    assert "任务编号" in log["pendingMessage"] and log["pendingMessage"].count("避免重复")==1, log
                    assert log["pendingMessage"]==log["reopenedMessage"], log
                    assert "480P" in log["planned"] and "16:9" in log["planned"] and not log["localStepsEnabled"], log
                    pressed(c,start)
                    dialog(c,"cancel")
                    assert active(data,kind)["apiPending"] and events==sent
                    pressed(c,start)
                    assert dialog(c)["label"]=="结束跟踪"
                    until(lambda:not active(data,kind).get("apiPending"))
                    pressed(c,"WorkspaceModelMenu")
                    until(lambda:"QuickWorkspaceApi_Local" in c.req("interactive-rects")["bounds"])
                    c.click("QuickWorkspaceApi_Local")
                    until(lambda:not active(data,kind).get("apiScopeId"))
                    log["localRestored"]=c.req("value","VideoPreviewMetric")["value"]
                    assert "×" in log["localFrame"] and log["localFrame"]==log["localRestored"], log
                    pressed(c,"VideoJobParametersExpander")
                    until(lambda:"CloseVideoJobParametersButton" in c.req("rects")["bounds"])
                    assert c.info("VideoJobStepsSetting")["enabled"] and c.req("value","VideoJobStepsSetting")["value"]==steps
                    log["stepsRestored"]=steps
                    assert all("参考" not in c.info("VideoJob"+side+"Setting")["accessibleName"] for side in ("Width","Height"))
                    assert "本机" not in c.req("value","ParameterPageHint")["value"]
                    pressed(c,"CloseVideoJobParametersButton")
                    assert not errors and events==sent and file.read_bytes()==MEDIA_FIXTURE.read_bytes()
                    check_no_plaintext(data)
            mark("PASS")
        finally:
            run.put(out/"receipt.json",log)
            print(log,flush=True)


def verify_video_frames(exe, out, rotate):
    """Read back the bytes the service receives, including colors hidden under transparency."""
    out.mkdir(parents=True, exist_ok=False)
    log = dict(stage="start", frames=[], sha256=run.sha(exe))
    try:
        with tempfile.TemporaryDirectory(prefix="api-frame-") as folder, receiver(frames=log["frames"]) as server:
            root = Path(folder)
            base, events, errors, _ = server
            log.update(events=events, errors=errors)
            picture = root / ("portrait.jpg" if rotate else "hidden.png")

            def prepare(path, packaged):
                arrange(path, packaged)
                exif = Image.Exif()
                exif[270] = "PRIVATE-COMMENT"
                if rotate:
                    # EXIF 6 puts the green band on the right.
                    image = Image.new("RGB",(360,640),(48,96,180))
                    image.paste((25,164,84),(0,0,360,200))
                    exif[274] = 6
                    image.save(picture,quality=98,exif=exif)
                else:
                    image = Image.new("RGBA",(640,360),(255,0,0,0))
                    image.paste((0,0,255,128),(200,0,420,360))
                    image.paste((25,164,84,255),(420,0,640,360))
                    image.save(picture,exif=exif)
                log["original"] = hashlib.sha256(picture.read_bytes()).hexdigest()
                book = path / "local-chat/data/video-sessions.json"
                sessions = run.get(book)
                sessions["sessions"][0].update(conditioningMode="first_frame",automaticMedia=False,firstFramePath=str(picture))
                run.put(book,sessions)

            with opened(exe,root,out,True,prepare) as c:
                pressed(c,"VideoModeItem")
                editor(c,"video",out,base,events)
                toggle, fixed = "VideoJobRandomSeedSetting", "VideoJobSeedSetting"
                pressed(c,"VideoJobParametersExpander")
                until(lambda:"CloseVideoJobParametersButton" in c.req("rects")["bounds"])
                if c.toggle_state(toggle)["isOn"]:
                    c.toggle(toggle)
                c.set_value(fixed,"31415")
                if rotate:
                    c.toggle(toggle)
                until(lambda:c.toggle_state(toggle)["isOn"] == rotate)
                log.update(random=rotate,value=c.req("value",fixed)["value"],label=c.info(fixed)["accessibleName"])
                c.shot(out/"controls.png")
                assert log["value"]=="31415" and ("未使用" in log["label"]) == rotate
                pressed(c,"CloseVideoJobParametersButton")
                until(lambda:"CloseVideoJobParametersButton" not in c.req("rects")["bounds"])
                pressed(c,"StartVideoButton")
                until(lambda:c.req("dialog-surface","count")["count"]==1)
                proof(c,out,"send")
                dialog(c)
                until(lambda:events or errors,15)
                assert not errors and events == ["first-frame"]
                frame, = log["frames"]
                assert frame["seed"] == (-1 if rotate else 31415)
                expected = [[48,96,180],[48,96,180],[25,164,84]] if rotate else [[255,255,255],[127,127,255],[25,164,84]]
                assert all(abs(a-b)<=5 for color,want in zip(frame["colors"],expected) for a,b in zip(color,want))
                until(lambda:"核对任务" in c.info("StartVideoButton")["accessibleName"],14)
                pressed(c,"StartVideoButton")
                assert dialog(c)["label"]=="结束跟踪"
                until(lambda:not active(root/"local-chat/data","video").get("apiPending"))
            log["after"] = hashlib.sha256(picture.read_bytes()).hexdigest()
            assert log["original"] == log["after"] and events == ["first-frame"] and not errors
            log["stage"] = "PASS"
    finally:
        run.put(out/"receipt.json",log)
        print(log,flush=True)


def verify_target_switch(exe, out, kind):
    """A local draft and its API settings survive an edit, restart and round trip."""
    from workspace_actions import press_summary, read_field
    out.mkdir(parents=True)
    states = {}
    video = kind == "video"
    summary = "VideoHomeNext" if video else "ImageNext"

    def prepare(folder, packaged):
        data = folder / "local-chat/data"
        run.put(data / "reading-layout.json", dict(NavigationDock="top", InterfaceMotion=False))
        if video:
            path = data / "video-sessions.json"
            doc = run.get(path)
            for item in doc["sessions"]:
                item["title"] = "同一片名"
            doc["sessions"][0].update(width=640, height=384, steps=17, durationSeconds=7,
                                      automaticDuration=False, qualityMode="manual")
            run.put(path, doc)

    def snapshot(c, key):
        row = active(data, kind)
        values = [row.get(k) for k in ("width", "height", "durationSeconds", "steps")] if video else (
            row["draftSettings"], row["draftCount"])
        states[key] = dict(summary=read_field(c, summary), active=row["id"],
                           values=values, api=bool(row.get("apiScopeId")))
        run.put(out / "states.json", states)

    def siblings():
        return {row["id"]: [row.get(k) for k in ("width", "height", "durationSeconds", "steps",
                                                 "draftPrompt", "apiScopeId", "inactiveParameters")]
                for row in run.get(data / "video-sessions.json")["sessions"]
                if row["id"] != states["original"]["active"]}

    with tempfile.TemporaryDirectory(prefix="target-switch-") as folder, receiver(
            image_size=(1280, 720)) as (base, events, errors, _):
        root = Path(folder)
        data = root / "local-chat/data"
        with opened(exe, root, out, True, prepare) as c:
            pressed(c, TARGETS[kind][0])
            if not video:
                press_summary(c, "ImageParameters", summary)
                until(lambda: read_field(c, "ImageWidth"))
                c.set_value("ImageWidth", "768")
                c.set_value("ImageSteps", "8")
                c.select("ImageBatchCount", "3")
                dialog(c)
            snapshot(c, "original")
            if video:
                others = siblings()
                assert others and states["original"]["values"] == [640, 384, 7, 17]
            else:
                assert states["original"]["values"][1] == 3
            editor(c, kind, out, base, events)
            snapshot(c, "connected")
            if video:
                press_summary(c, "VideoHomeParameters", summary)
                until(lambda: read_field(c, "VideoHomeWidth"))
                for key, value in (("Width", "1080"), ("Height", "1920"), ("Duration", "30")):
                    c.set_value("VideoHome" + key, value)
            else:
                assert states["connected"]["values"][1] == 1
                press_summary(c, "ImageParameters", summary)
                until(lambda: read_field(c, "ImageWidth"))
                c.set_value("ImageWidth", "1280")
                c.set_value("ImageHeight", "720")
            dialog(c)
            snapshot(c, "cloud")
            assert ("1080P" if video else "1280") in states["cloud"]["summary"]
            scope = active(data, kind)["apiScopeId"]
            pressed(c, "WorkspaceModelMenu")
            until(lambda: "QuickWorkspaceApi_Local" in c.req("interactive-rects")["bounds"])
            c.click("QuickWorkspaceApi_Local")
            until(lambda: not active(data, kind).get("apiScopeId"))
            snapshot(c, "local")
            assert states["local"] == states["original"], states
        with opened(exe, root, out, False) as c:
            pressed(c, TARGETS[kind][0])
            snapshot(c, "reopened")
            assert states["reopened"] == states["original"], states
            select_for_branch(c, data, kind, scope)
            snapshot(c, "again")
            assert states["again"] == states["cloud"], states
            if video:
                assert siblings() == others
            assert events == ([] if video else ["directory"]) and not errors
            if not video:
                c.set_value("ImagePrompt", "blue paper")
                pressed(c, "ImageSubmit")
                until(lambda: c.req("dialog-surface", "count")["count"] == 1)
                assert events == ["directory"]
                dialog(c)
                until(lambda: active(data, kind)["state"].lower() == "completed" or errors)
                assert events == ["directory", "image"] and not errors, (events, errors)
                task = active(data, kind)
                with Image.open(data / "generated-images" / (task["id"] + ".png")) as picture:
                    assert picture.size == (1280, 720)
                    run.put(out / "image-receipt.json", dict(size=list(picture.size), events=events))
        check_no_plaintext(data)


def verify_home_parameters(exe, out, seconds):
    """From a blank draft to the consumer, including timings outside the local profile."""
    from workspace_actions import press_summary, read_field
    out.mkdir(parents=True, exist_ok=False)
    received = []
    def prepare(folder, packaged):
        run.put(folder / "local-chat/data/reading-layout.json", dict(NavigationDock="top", InterfaceMotion=False))

    with tempfile.TemporaryDirectory(prefix="api-home-") as folder, receiver(parameters=received) as (base, events, errors, ready):
        root = Path(folder)
        data = root / "local-chat/data"
        with opened(exe, root, out, True, prepare) as c:
            pressed(c, "VideoModeItem")
            editor(c, "video", out, base, events)
            before = active(data, "video")
            assert before["apiScopeId"]
            press_summary(c, "VideoHomeParameters", "VideoHomeNext")
            until(lambda: read_field(c, "VideoHomeWidth"))
            controls = c.req("interactive-rects")["bounds"]
            assert not {"VideoHomeSteps", "VideoHomeLora", "VideoHomeAutoQuality", "VideoHomeAutoDuration"} & controls.keys()
            assert "VideoHomeDuration" in controls
            c.set_value("VideoHomeDuration", "1" if seconds == 2 else "31")
            assert not c.req("dialog-primary-enabled")["enabled"]
            c.set_value("VideoHomeWidth", "1080")
            c.set_value("VideoHomeHeight", "1920")
            c.set_value("VideoHomeDuration", str(seconds))
            c.req("check", "VideoHomeRandom", "toggle")
            c.set_value("VideoHomeSeed", "301")
            assert c.req("dialog-primary-enabled")["enabled"]
            proof(c, out, "api-parameters")
            dialog(c)
            summary = read_field(c, "VideoHomeNext")
            assert "1080P" in summary and "9:16" in summary and f"{seconds} 秒" in summary and "步" not in summary
            assert active(data, "video")["id"] == before["id"] and not events
            c.set_value("StudioHomePrompt", "a still camera on the river")
            pressed(c, "BeginVideoStudio")
            until(lambda: "StartVideoButton" in c.req("rects")["bounds"])
            pressed(c, "VideoJobParametersExpander")
            until(lambda: "CloseVideoJobParametersButton" in c.req("rects")["bounds"])
            assert read_field(c, "VideoJobDurationSetting") == str(seconds)
            assert read_field(c, "VideoJobHeightSetting") == "1920"
            pressed(c, "CloseVideoJobParametersButton")
            until(lambda: "CloseVideoJobParametersButton" not in c.req("rects")["bounds"])
            pressed(c, "StartVideoButton")
            until(lambda: c.req("dialog-surface", "count")["count"] == 1)
            proof(c, out, "api-confirmation")
            assert not events
            dialog(c)
            until(lambda: "query" in events or errors, 15)
            assert not errors and events.count("video") == 1, (events, errors)
            payload, = received
            assert not {"steps", "workflow", "lora", "cfg"} & payload.keys()
            assert payload["resolution"] == "1080P" and payload["ratio"] == "9:16"
            assert payload["duration"] == seconds and payload["seed"] == 301, payload
            pressed(c, "CancelVideoButton")
            until(lambda: "CancelVideoButton" not in c.req("rects")["bounds"])
            assert active(data, "video")["apiPending"]["taskId"] == TASK
            run.put(out / "home-receipt.json", dict(summary=summary, received=received, exactlyOnce=True))
        check_no_plaintext(data)


if __name__=="__main__":
    args=argparse.ArgumentParser()
    args.add_argument("--exe",type=Path,required=True)
    args.add_argument("--out",type=Path,required=True)
    args.add_argument("--case",choices=[*TARGETS,"video-frames","all"],default="all")
    opts=args.parse_args()
    exe = opts.exe.resolve(strict=True)
    for case in [*TARGETS,"video-frames"] if opts.case=="all" else [opts.case]:
        if case=="video-frames":
            for rotate in (False,True):
                verify_video_frames(exe,opts.out/case/("oriented" if rotate else "transparent"),rotate)
        else:
            verify(exe,opts.out/case,case)
            if case in ("video", "image"):
                verify_target_switch(exe, opts.out / case / "target-switch", case)
            if case == "video":
                for seconds in (2, 30):
                    verify_home_parameters(exe, opts.out / case / f"home-{seconds}", seconds)
