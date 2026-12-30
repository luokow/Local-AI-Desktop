"""Public workspace actions in an isolated WinUI window, without model loading."""
from pathlib import Path
import argparse, json, tempfile, time
import run
from operations import wait_for_workspace
from image_generation import pressed, until
from window_layout import normal_close
from workspace_copy import read

def check_profile_measurement(log):
    """A failed IndexOf in WinUI can be handled internally, leaving a usable selector."""
    if not log.exists():
        return
    for line in log.read_text(encoding="utf-8-sig").splitlines():
        event = json.loads(line)
        message, stack = event.get("message") or "", event.get("stack") or ""
        if (event.get("type") == "System.InvalidCastException" and "ComboBoxItem" in message
                and "System.String" in message and "IList.IndexOf" in stack and "RuntimeSettingsPanel" in stack):
            raise AssertionError("Settings failed to measure its model selector: " + message)


def inspect(app, out):
    app.resize(1110,780)
    app.click("VideoModeItem")
    video = app.req("rects")["bounds"]
    pressed(app, "WorkspaceModelMenu")
    current = app.info("QuickModel_minimax-h3")
    assert not current["enabled"] and app.info("QuickModel_Settings")["enabled"], current
    app.click("QuickModel_Settings")
    assert app.req("settings-layout")["selectedTab"]=="VideoSettingsSectionItem"
    assert "VideoModelProfileSetting" in app.req("rects")["bounds"]
    app.shot(out/"single-profile.png")
    app.click("CloseSettingsButton")
    app.click("HanhuaModeItem")
    translation = app.req("rects")["bounds"]
    app.click("ImageDockButton")
    app.click("SettingsButton")
    settings = app.req("rects")["bounds"]
    app.click("AppearanceSettingsSectionItem")
    app.req("scroll-into-view","PageTextHeading","center")
    copy = app.req("rects")["bounds"]
    result = {
        "videoExpand": "ExpandHomeVideoPrompt" in video,
        "videoSwitch": {"ComposerModelButton", "WorkspaceModelMenu", "VideoModelSummaryText"} <= video.keys(),
        "translationSwitch": {"ComposerModelButton", "WorkspaceModelMenu", "TextModelSummaryText"} <= translation.keys(),
        "imageModel": "ImageModelProfileSetting" in settings,
        "oneFolderAction": "BeginHanhuaStudio" in translation and "HomeFolderPicker" not in translation and "SourceHint" in translation,
        "imageSettings": {"EditImageDefaults", "EditImageBlankDefaults", "ImageBlankSummary"} <= settings.keys(),
        "buttonText": "PageTextAction" in copy,
        "otherActions": "ImportFirstFrame" in video and "BeginVideoStudio" in video and "HomeImageKind" in translation,
    }
    run.put(out/"entry.json",result)
    assert all(result.values()),result
    app.click("CloseSettingsButton")

def exercise(app, out):
    def label(control, expected):
        actual=app.info(control)["label"]
        assert actual == expected, (control, expected, actual)

    def edit(id):
        pressed(app,id)
        until(lambda: "ImageWidth" in app.req("rects")["bounds"] or app.info("ImageWidth")["enabled"])

    def close(choice):
        app.req("dialog-choice",choice)
        time.sleep(.4)

    # Enter through a different workspace before the lazy image workspace has opened.
    app.resize(1110,780)
    app.click("SettingsButton")
    app.click("ImageSettingsSectionItem")
    assert "1024" in read(app,"ImageDefaultsSummary")
    edit("EditImageDefaults")
    app.set_value("ImageWidth","769")
    assert not app.req("dialog-primary-enabled")["enabled"]
    app.set_value("ImageWidth","768")
    app.set_value("ImageSteps","8")
    assert app.req("dialog-primary-enabled")["enabled"]
    close("primary")
    assert "768 × 1024" in read(app,"ImageDefaultsSummary")
    assert "768 × 1024" in read(app,"ImageBlankSummary")
    store = app.dir / "local-chat/data/image-sessions.json"
    first = run.get(store)
    app.req("scroll-into-view", "EditImageBlankDefaults", "center")
    edit("EditImageBlankDefaults")
    shared = app.req("interactive-rects")["bounds"]
    assert not {"ImageRememberSettings", "ImageReuseSeed", "ImageBatchCount"} & shared.keys()
    app.set_value("ImageWidth","896")
    app.set_value("ImageHeight","640")
    close("cancel")
    assert run.get(store) == first
    edit("EditImageBlankDefaults")
    app.set_value("ImageWidth","769")
    assert not app.req("dialog-primary-enabled")["enabled"]
    app.set_value("ImageWidth","896")
    app.set_value("ImageHeight","640")
    app.set_value("ImageSteps","4")
    close("primary")
    second = run.get(store)
    assert second["activeId"] == first["activeId"] and second["sessions"] == first["sessions"]
    assert "768 × 1024" in read(app,"ImageDefaultsSummary") and "8 步" in read(app,"ImageDefaultsSummary")
    assert "896 × 640" in read(app,"ImageBlankSummary") and "4 步" in read(app,"ImageBlankSummary")
    run.put(out/"image-scopes.json", dict(active=second["activeId"], defaults=second["preferences"],
            cancelUnchanged=True, sessionsUnchanged=True, countHidden=True))
    app.shot(out/"settings.png")
    app.click("AppearanceSettingsSectionItem")
    for key,action,entry in (("video","拍摄","写分镜"),("hanhua","翻译","找目录"),("chat","提问",""),("image","画一张","")):
        app.select("PageTextWorkspace",key)
        if entry: app.set_value("PageTextEntry",entry)
        app.set_value("PageTextAction",action)
        app.click("SavePageText")
    app.select("PageTextWorkspace","video")
    app.req("scroll-into-view","PageTextAction","center")
    assert read(app,"PageTextAction")=="拍摄" and read(app,"PageTextEntry")=="写分镜"
    app.shot(out/"buttons.png")
    app.click("CloseSettingsButton")
    label("SendButton","提问")
    app.click("ExpandChatInputButton")
    label("ExpandedEditorActionButton","提问")
    app.click("ExpandedEditorCloseButton")
    app.click("ImageDockButton")
    label("ImageSubmit","画一张")
    assert "768 × 1024" in read(app,"ImageNext")
    edit("ImageParameters")
    assert read(app,"ImageSteps")=="8"
    app.set_value("ImageSteps","9")
    close("cancel")
    app.click("SettingsButton")
    assert app.req("settings-layout")["selectedTab"]=="ImageSettingsSectionItem"
    assert "4 步" in read(app,"ImageBlankSummary")
    assert "8 步" in read(app,"ImageDefaultsSummary")
    edit("EditImageDefaults")
    app.set_value("ImageSteps","4")
    close("cancel")
    assert "8 步" in read(app,"ImageDefaultsSummary")
    app.click("CloseSettingsButton")
    pressed(app,"ExpandImagePrompt")
    label("ExpandedEditorActionButton","画一张")
    app.click("ExpandedEditorCloseButton")
    app.click("HanhuaModeItem")
    label("BeginHanhuaStudio","找目录  →")
    app.click("HomeImageKind")
    assert "图片" in read(app,"SourceHint")
    app.shot(out/"translation.png")
    app.click("HomeGameKind")
    assert "游戏" in read(app,"SourceHint")
    folder=app.dir/"原文"
    folder.mkdir()
    from hanhua_queue import choose_folder
    choose_folder(app,folder)
    label("HanhuaComposerStartButton","翻译")
    app.click("VideoModeItem")
    label("BeginVideoStudio","写分镜  →")
    app.set_value("StudioHomePrompt","海上日出")
    pressed(app,"ExpandHomeVideoPrompt")
    run.wait_value(app,"ExpandedEditorText","海上日出")
    label("ExpandedEditorActionButton","写分镜  →")
    app.set_value("ExpandedEditorText","第二稿，海面上的帆船")
    pressed(app,"ExpandedEditorCloseButton")
    run.wait_value(app,"StudioHomePrompt","第二稿，海面上的帆船")
    app.shot(out/"video.png")
    app.resize(460,710)
    pressed(app,"ExpandHomeVideoPrompt")
    pressed(app,"ExpandedEditorActionButton")
    run.wait_value(app,"VideoPromptInput","第二稿，海面上的帆船")
    app.resize(1110,780)
    label("StartVideoButton","拍摄")
    app.click("StudioExpandPrompt")
    label("ExpandedEditorActionButton","拍摄")
    app.click("ExpandedEditorCloseButton")
    run.put(out/"actions.json",dict(dpi=app.dpi,video="第二稿，海面上的帆船",labels=["提问","拍摄","翻译","画一张"],dimensions=[768,1024],steps=8))


def reopen(app,out):
    app.resize(1110,780)
    assert app.info("SendButton")["label"]=="提问"
    app.click("ImageDockButton")
    assert app.info("ImageSubmit")["label"]=="画一张"
    assert "768 × 1024" in read(app,"ImageNext")
    before = app.req("new-command")
    assert before["present"] and before["IsEnabled"] and before["name"] == "新建生图", before
    app.click("SettingsButton")
    assert "8 步" in read(app,"ImageDefaultsSummary")
    assert "896 × 640" in read(app,"ImageBlankSummary")
    app.click("CloseSettingsButton")
    after = app.req("new-command")
    assert after["present"] and after["IsEnabled"] and after["name"] == before["name"], after
    pressed(app,"NewSessionButton")
    until(lambda: "896 × 640" in read(app,"ImageNext"))
    assert "NewSessionButton" not in app.req("rects")["bounds"]
    run.put(out/"draft-command.json",dict(before=before, returned=after, emptyHidden=True))
    saved = run.get(app.dir / "local-chat/data/image-sessions.json")
    first = run.get(out/"image-scopes.json")
    assert first["active"] != saved["activeId"]
    assert next(s for s in saved["sessions"] if s["id"] == saved["activeId"])["draftCount"] == 1
    assert next(s for s in saved["sessions"] if s["id"] == first["active"])["draftSettings"]["width"] == 768
    app.click("SettingsButton")
    app.click("AppearanceSettingsSectionItem")
    app.select("PageTextWorkspace","image")
    app.set_value("PageTextAction","")
    app.click("SavePageText")
    app.click("CloseSettingsButton")
    assert app.info("ImageSubmit")["label"]=="生成图片"
    app.click("ChatModeItem")
    assert app.info("SendButton")["label"]=="提问"
    run.put(out/"reopen.json",dict(restart=True,reset="生成图片",chat="提问"))


def main():
    p=argparse.ArgumentParser()
    p.add_argument("--exe",type=Path,required=True)
    p.add_argument("--out",type=Path,required=True)
    args=p.parse_args()
    args.out.mkdir(exist_ok=False,parents=True)
    with tempfile.TemporaryDirectory(dir=args.out) as temp:
        root=Path(temp)
        for check in (inspect,exercise,reopen):
            app=run.Client(args.exe,root if check!=inspect else root/"initial",False)
            app.extra_env={"LOCAL_AI_USER_ROOT":str(app.dir/"test-user")}
            try:
                app.start(preserve_settings=check==reopen)
                wait_for_workspace(app)
                check(app,args.out)
                normal_close(app)
                check_profile_measurement(app.dir/"initialization-exceptions.jsonl")
            finally:
                if app.process or int(app.desk): app.stop()
        print("PASS workspace actions")

if __name__ == "__main__":
    main()
