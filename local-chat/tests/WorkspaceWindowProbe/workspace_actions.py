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


def model_destinations(app, out):
    """Press real targets at both sides of the inline/footer transition."""
    from model_quick_switch import open_quick_menu

    def section_id():
        if "CompactSettingsPagePicker" in app.req("rects")["bounds"]:
            return app.req("selected-caption", "CompactSettingsPagePicker")["selected"]
        return app.req("settings-layout")["selectedTab"]

    visits = []
    for width in (812, 470):
        app.resize(width, 780)
        for page, section in (("ChatModeItem", "Text"), ("VideoModeItem", "Video"),
                              ("HanhuaModeItem", "Hanhua"), ("ImageDockButton", "Image")):
            app.click(page)
            until(lambda: "ComposerModelButton" in app.req("rects")["bounds"])
            target = section + "SettingsSectionItem"
            selected = {}
            if section == "Image":
                keys = ("ImageModel", "ImageNext" if width == 812 else "ImageCompactSettings")
                for key in keys:
                    result = app.req("select-readout", key)
                    assert result["enabled"] and result["text"] and result["selected"] == result["text"], (key, result)
                    selected[key] = result["selected"]
            pressed(app, "ComposerModelButton")
            direct = until(section_id)
            assert direct == target, (width, page, target, direct)
            app.click("CloseSettingsButton")
            until(lambda: "WorkspaceModelMenu" in app.req("rects")["bounds"])
            pressed(app, "WorkspaceModelMenu")
            rows = until(lambda: [p["menuItemIds"] for p in app.req("open-tooltips")["popups"]
                                  if p["isOpen"] and p["childType"] == "MenuFlyoutPresenter"])
            assert len(rows) == 1 and rows[0].count("QuickModel_Settings") == 1, (page, rows)
            if section == "Image":
                assert "QuickWorkspaceApi_Settings" in rows[0] and "QuickModel_Action" not in rows[0], rows
            app.click("QuickModel_Settings")
            from_menu = until(section_id)
            assert from_menu == target, (width, page, target, from_menu)
            app.click("CloseSettingsButton")
            until(lambda: "ComposerModelButton" in app.req("rects")["bounds"])
            visit = dict(width=width, page=page, direct=direct, menu=rows[0], fromMenu=from_menu)
            if section == "Image":
                assert open_quick_menu(app, "QuickModel_Settings")["enabled"]
                assert app.info("QuickWorkspaceApi_Settings")["enabled"]
                app.req("close-flyout", "ComposerModelButton")
                visit["contextMenu"] = app.quick_menu_routes[-1]
                visit["selectable"] = selected
            visits.append(visit)
            run.put(out/"model-destinations.json", visits)
    assert "IFlyoutBaseMethods.ShowAt" not in app.diagnostic_tail()


def read_field(app, key):
    """Dialog fields can be in a separate XAML root from the page."""
    try:
        return read(app, key)
    except RuntimeError:
        return None


def press_summary(app, button, label):
    bounds = app.req("rects")["bounds"]
    target = bounds[label]
    point = f'{target["x"] + target["w"] / 2:.3f},{target["y"] + target["h"] / 2:.3f}'
    assert app.req("hit-test-point", button, point)["ownsFirst"], (point, button)
    assert app.req("click-point", value=point)["id"] == button, (point, button)


def video_parameters(app, out):
    app.resize(1110, 780)
    app.click("VideoModeItem")
    book = app.dir / "local-chat/data/video-sessions.json"

    def active():
        data = run.get(book)
        return next(item for item in data["sessions"] if item["id"] == data["activeId"])

    def edit(compact=False):
        button, label = ("VideoCompactParameters", "VideoCompactSettings") if compact else ("VideoHomeParameters", "VideoHomeNext")
        until(lambda: label in app.req("rects")["bounds"])
        press_summary(app, button, label)
        until(lambda: read_field(app, "VideoHomeWidth"))

    def close(choice):
        result = app.req("dialog-choice", choice)
        assert result["result"] == ("Primary" if choice == "primary" else "None")
        until(lambda: read_field(app, "VideoHomeWidth") is None)

    before = read(app, "VideoHomeNext")
    assert "864 × 480" in before and "20 步" in before and "10 秒" in before, before
    app.shot(out / "parameters-video.png")
    edit()
    app.req("capture-dialog")
    (out / "parameters-video-editor.png").write_bytes((app.dir / "frame.png").read_bytes())
    app.set_value("VideoHomeWidth", "865")
    assert not app.req("dialog-primary-enabled")["enabled"]
    close("cancel")
    assert read(app, "VideoHomeNext") == before
    app.resize(470, 735)
    app.shot(out / "parameters-video-compact.png")
    # An editable footer cannot substitute for the sliders in the input card.
    boxes = app.req("interactive-rects")["bounds"]
    first, sliders, action = (boxes[key] for key in ("ImportFirstFrame", "VideoHomeParameters", "BeginVideoStudio"))
    assert min(sliders["w"], sliders["h"]) >= 32, sliders
    assert first["x"] + first["w"] <= sliders["x"] and sliders["x"] + sliders["w"] <= action["x"]
    pressed(app, "VideoHomeParameters")
    until(lambda: read_field(app, "VideoHomeWidth") == "864")
    close("cancel")
    edit(compact=True)
    assert read(app, "VideoHomeWidth") == "864"
    app.req("check", "VideoHomeRandom", "toggle")
    app.set_value("VideoHomeSeed", "317")
    assert app.req("check", "VideoHomeAutoDuration")["isChecked"]
    close("primary")
    seed_only = active()
    assert seed_only["seed"] == 317 and seed_only.get("automaticDuration"), seed_only
    assert all(seed_only.get(k) is None for k in ("width", "height", "steps", "durationSeconds")), seed_only
    assert "317" in read(app, "VideoCompactSettings")
    app.resize(1110, 780)
    edit()
    app.set_value("VideoHomeWidth", "640")
    app.set_value("VideoHomeHeight", "384")
    app.set_value("VideoHomeDuration", "8")
    app.set_value("VideoHomeSteps", "18")
    assert not app.req("check", "VideoHomeAutoDuration")["isChecked"]
    assert not app.req("check", "VideoHomeAutoQuality")["isChecked"]
    assert app.req("dialog-primary-enabled")["enabled"]
    close("primary")
    values = {"width": 640, "height": 384, "durationSeconds": 8, "steps": 18, "seed": 317}
    saved = active()
    assert saved["id"] == seed_only["id"] and all(saved.get(k) == v for k, v in values.items()), saved
    assert saved.get("automaticDuration") is False and not saved.get("randomSeed")
    summary = read(app, "VideoHomeNext")
    assert all(value in summary for value in ("640 × 384", "8 秒", "18 步", "317")), summary
    assert "BeginVideoStudio" in app.req("rects")["bounds"]
    app.shot(out / "parameters-video-applied.png")
    app.click("ImageDockButton")
    app.resize(470, 735)
    app.shot(out / "parameters-image-compact.png")
    assert "\nCFG " in read(app, "ImageCompactSettings")
    assert "ImageParameters" in app.req("interactive-rects")["bounds"]
    press_summary(app, "ImageCompactParameters", "ImageCompactSettings")
    until(lambda: read_field(app, "ImageWidth"))
    assert read(app, "ImageWidth") == "1024"
    app.req("dialog-choice", "cancel")
    until(lambda: read_field(app, "ImageWidth") is None)
    app.resize(1110, 780)
    app.click("SettingsButton")
    app.shot(out / "parameters-image-settings.png")
    assert read(app, "BlankImageWidth") == "1024"
    app.click("CloseSettingsButton")
    app.click("VideoModeItem")
    assert read(app, "VideoHomeNext") == summary
    run.put(out / "video-parameters.json", dict(session=saved["id"], seedOnly=seed_only["seed"], values=values,
            canceled=True, summary=summary, compact=True, noSubmission=True))


def video_restart(app, out):
    previous = run.get(out / "video-parameters.json")
    app.resize(1110, 780)
    app.click("VideoModeItem")
    assert read(app, "VideoHomeNext") == previous["summary"]
    pressed(app, "BeginVideoStudio")
    until(lambda: "VideoJobParametersExpander" in app.req("rects")["bounds"])
    pressed(app, "VideoJobParametersExpander")
    until(lambda: "CloseVideoJobParametersButton" in app.req("rects")["bounds"])
    checked = {}
    for key, field in (("width", "Width"), ("height", "Height"), ("durationSeconds", "Duration"),
                       ("steps", "Steps"), ("seed", "Seed")):
        checked[key] = int(read(app, "VideoJob" + field + "Setting"))
    assert checked == previous["values"], (checked, previous)
    pressed(app, "CloseVideoJobParametersButton")
    run.put(out / "video-reopened.json", checked)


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
        "videoParameters": {"VideoHomeParameters", "VideoHomeNext"} <= video.keys(),
        "imageInline": {"BlankImageWidth", "BlankImageHeight", "BlankImageSteps", "BlankImageCfg", "BlankImageSeed"} <= settings.keys(),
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
    model_destinations(app, out)

def exercise(app, out):
    def label(control, expected, arrow=False):
        info = app.info(control)
        assert info["label"] == expected, (control, expected, info)
        if control in ("BeginHanhuaStudio", "BeginVideoStudio", "ImageSubmit"):
            assert info["accessibleName"] == expected, info
        if control in ("BeginVideoStudio", "BeginHanhuaStudio") or arrow:
            rendered = app.req("entry-label", control)
            assert rendered["arrowVisible"] and not rendered["trimmed"] and rendered["text"] == expected, rendered

    def edit(id):
        app.req("scroll-into-view", id, "center")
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
    assert "EditImageDefaults" in app.req("interactive-rects")["bounds"]
    edit("EditImageDefaults")
    app.set_value("ImageWidth","769")
    assert not app.req("dialog-primary-enabled")["enabled"]
    app.set_value("ImageWidth","768")
    app.set_value("ImageSteps","8")
    assert app.req("dialog-primary-enabled")["enabled"]
    assert not app.req("check", "ImageRememberSettings")["isChecked"]
    close("primary")
    assert "768 × 1024" in read(app,"ImageDefaultsSummary")
    assert "1024 × 1024" in read(app,"ImageBlankSummary")  # Current edits do not change defaults without opt-in.
    store = app.dir / "local-chat/data/image-sessions.json"
    first = run.get(store)
    visible = app.req("rects")["bounds"]
    assert not {"ImageRememberSettings", "ImageReuseSeed", "ImageBatchCount", "BlankImageBatchCount"} & visible.keys()
    assert not app.info("EditImageBlankDefaults")["enabled"]
    app.set_value("BlankImageWidth", "896")
    app.set_value("BlankImageHeight", "640")
    app.click("VideoSettingsSectionItem")
    app.click("ImageSettingsSectionItem")
    assert read(app, "BlankImageWidth") == "896"
    app.click("CloseSettingsButton")
    assert app.info("KeepEditingSettingsButton")["enabled"]
    app.click("KeepEditingSettingsButton")
    app.req("scroll-into-view", "BlankImageUndo", "center")
    pressed(app, "BlankImageUndo")
    assert read(app, "BlankImageWidth") == "1024" and run.get(store) == first
    app.set_value("BlankImageWidth", "769")
    assert not app.info("EditImageBlankDefaults")["enabled"]
    app.set_value("BlankImageWidth", "896")
    app.set_value("BlankImageHeight", "640")
    app.set_value("BlankImageSteps", "4")
    app.set_value("BlankImageCfg", "1.25")
    app.req("check", "BlankImageRandom", "toggle")
    app.set_value("BlankImageSeed", "502")
    assert app.info("EditImageBlankDefaults")["enabled"]
    pressed(app, "EditImageBlankDefaults")
    until(lambda: not app.info("EditImageBlankDefaults")["enabled"])
    second = run.get(store)
    assert second["activeId"] == first["activeId"] and second["sessions"] == first["sessions"]
    assert second["preferences"]["cfg"] == 1.25 and second["preferences"]["seed"] == 502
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
    value = app.req("rects")["bounds"]["ImageNext"]
    point = f'{value["x"] + value["w"]/2:.3f},{value["y"] + value["h"]/2:.3f}'
    assert app.req("hit-test-point", "ImageParameters", point)["ownsFirst"]
    assert app.req("click-point", value=point)["id"] == "ImageParameters"
    until(lambda: "ImageWidth" in app.req("rects")["bounds"] or app.info("ImageWidth")["enabled"])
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
    label("BeginHanhuaStudio","找目录")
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
    label("BeginVideoStudio","写分镜")
    app.set_value("StudioHomePrompt","海上日出")
    pressed(app,"ExpandHomeVideoPrompt")
    run.wait_value(app,"ExpandedEditorText","海上日出")
    label("ExpandedEditorActionButton","写分镜", arrow=True)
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
    new = next(s for s in saved["sessions"] if s["id"] == saved["activeId"])
    assert new["draftCount"] == 1 and new["draftSettings"] == first["defaults"]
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
        for check in (inspect,video_parameters,video_restart,exercise,reopen):
            folder = root / "initial" if check == inspect else root / "video" if check in (video_parameters, video_restart) else root
            app=run.Client(args.exe,folder,False)
            app.extra_env={"LOCAL_AI_USER_ROOT":str(app.dir/"test-user")}
            try:
                app.start(preserve_settings=check in (video_restart, reopen))
                wait_for_workspace(app)
                check(app,args.out)
                normal_close(app)
                check_profile_measurement(app.dir/"initialization-exceptions.jsonl")
            finally:
                if app.process or int(app.desk): app.stop()
        print("PASS workspace actions")

if __name__ == "__main__":
    main()
