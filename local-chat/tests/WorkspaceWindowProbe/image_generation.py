"""Private WinUI exercise. The subprocess is a protocol fixture, never model inference."""
import argparse
import hashlib
import json
from pathlib import Path
import tempfile
import time
import traceback

from PIL import Image
import win32api
import run
from operations import wait_for_workspace
from window_layout import normal_close


FIXTURE = r'''
import hashlib, json, pathlib, shutil, subprocess, sys
base = pathlib.Path(__file__).parent
assert sys.argv[1] == '--request' and len(sys.argv) == 3
assert sys.flags.ignore_environment and sys.flags.dont_write_bytecode and sys.flags.utf8_mode
request = pathlib.Path(sys.argv[2])
payload = json.loads(request.read_text(encoding='utf-8'))
output = pathlib.Path(payload['output'])
assert request.is_absolute() and output.is_absolute() and output.suffix == '.png'
assert output.parent == base/'local-chat'/'data'/'generated-images'
assert not output.exists()
assert set(payload) == {'prompt','output','width','height','steps','cfg','seed'}
assert isinstance(payload['width'],int) and isinstance(payload['height'],int)
assert isinstance(payload['steps'],int) and isinstance(payload['cfg'],(int,float))
assert payload['width'] > 0 and payload['height'] > 0 and payload['steps'] > 0 and payload['cfg'] > 0
with (base/'received.jsonl').open('a',encoding='utf-8') as log:
    log.write(json.dumps(payload)+'\n')
def emit(kind, **values):
    print(json.dumps(dict(type=kind,**values),ensure_ascii=False),flush=True)
mode = (base/'mode.txt').read_text()
if mode == 'failure':
    emit('error',message='测试用资源不足')
    sys.exit(9)
if mode != 'missing':
    if mode == 'small':
        shutil.copyfile(base/'small.png',output)
    elif (payload['width'],payload['height']) == (896,640):
        shutil.copyfile(base/'wide.png',output)
    else:
        shutil.copyfile(base/'sample.png',output)
if mode == 'truncated':
    output.write_bytes(output.read_bytes()[:-12])
if mode == 'wait':
    child = subprocess.Popen([sys.executable,'-c','import time; time.sleep(25)'])
    (base/'child.txt').write_text(str(child.pid))
    emit('progress',message='正在测试第 2 步')
    child.wait()
adapter = 'turbo4' if payload['steps'] == 4 else ('turbo8' if payload['steps'] == 8 else 'none')
actual_seed = 2147483647 if mode == 'second' else (73425 if payload['seed'] == -1 else payload['seed'])
extra = dict(sha256=hashlib.sha256(output.read_bytes()).hexdigest(),lora=[448,448]) if mode=='second' else {}
emit('done',output=str(output)+('.other.png' if mode=='wrong' else ''),
     width=payload['width'],height=payload['height'],steps=payload['steps'],cfg=payload['cfg'],
     seed=actual_seed,adapter=adapter,elapsed=3.5,**extra)
sys.exit(2 if mode=='exit' else 0)
'''


def until(check, seconds=8):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        value = check()
        if value:
            return value
        time.sleep(.08)
    raise AssertionError(f"Timed out waiting for {check!r}")


def verify_landing_target(client, key, samples):
    """Measure a moving button without pressing it or retrying any activation."""
    start = time.monotonic()
    def stable():
        before = client.req("rects")["bounds"][key]
        x = before["x"] + before["w"] / 2
        y = before["y"] + before["h"] / 2
        hit = client.req("hit-test-point", key, f"{x:.3f},{y:.3f}")
        after = client.req("rects")["bounds"][key]
        samples.append(dict(before=before, after=after, center=[x, y],
                            owned=hit["ownsFirst"], ms=round((time.monotonic() - start) * 1000)))
        # A stationary miss is a defect. Only keep observing while the layout
        # is actually moving, and keep every sample including the first miss.
        if before != after:
            return False
        assert hit["ownsFirst"], (key, samples, hit)
        return True
    until(stable, 3)


def pressed(client, key):
    view = client.req("rects")
    rect = view["bounds"][key]
    x, y = rect["x"]+rect["w"]/2, rect["y"]+rect["h"]/2
    assert 0 <= x < view["width"] and 0 <= y < view["height"], (key, rect)
    point = f"{x:.3f},{y:.3f}"
    hit = client.req("hit-test-point", key, point)
    assert hit["ownsFirst"], (key, hit)
    assert client.req("click-point", value=point)["id"] == key
    time.sleep(.25)


def draft_detail_bounds(bounds, across=True):
    """Selecting the correct ID alone used to leave the welcome page on screen."""
    required = ("ImageDraftDetails", "ImageDraftHeading", "ImageDraftSummary", "ImageHistory",
                "WorkspaceModeToolbar", "DeleteImageSessionButton", "NewSessionButton", "ImageComposerSurface")
    for key in required:
        assert key in bounds and min(bounds[key]["w"], bounds[key]["h"]) > 0, key
    conflicts = {"ImageIntroduction", "RecentChatStrip", "ImageOpen", "ImageContinueShortcut"} & bounds.keys()
    assert not conflicts, conflicts
    if across:
        right = lambda key: bounds[key]["x"] + bounds[key]["w"]
        assert abs(right("NewSessionButton") - right("WorkspaceModeToolbar")) <= 2, "New at wrong edge"
    return {key: bounds[key] for key in required}


def draft_menu_rows(popups, diagnostics, *, detail=False, has_history=False):
    """Commands on the toolbar must not be repeated in the overflow."""
    if "IFlyoutBaseMethods.ShowAt" in diagnostics:
        raise AssertionError("A native menu failed to open on the first attempt")
    opened = [p for p in popups if p["isOpen"] and p.get("tooltipIsOpen") is not True]
    assert len(opened) == 1 and opened[0]["childType"] == "MenuFlyoutPresenter", opened
    rows = opened[0]["menuItemIds"]
    expected = ["StudioHomeApi", "StudioOpenImage", "HomePromptFields"]
    if not detail:
        expected.extend(("StudioHomeWork", "StudioHomeDelete"))
        if not has_history:
            expected.append("StudioHomeHistory")
    assert sorted(rows) == sorted(expected), rows
    return rows


def verify(exe, out, root, results):
    data = root / "local-chat/data"
    expected = '  水彩画，海边的灯塔 & "晚风" --request 另一份.json  '
    chat = "这是独立的聊天草稿"
    (root / "generate.py").write_text(FIXTURE, encoding="utf-8")
    Image.new("RGB", (1024, 1024), "#1f8b76").save(root / "sample.png")
    Image.new("RGB", (896, 640), "#6a4b9d").save(root / "wide.png")
    Image.new("RGB", (512, 512), "#1f8b76").save(root / "small.png")

    def client_for_fixture():
        client = run.Client(exe, root, False)
        client.extra_env.update(LOCAL_AI_USER_ROOT=str(root / "test-user"), LOCAL_AI_IMAGE_FIXTURE="1")
        return client

    def history():
        return run.get(data / "image-sessions.json")

    def active():
        state = history()
        return next(s for s in state["sessions"] if s["id"] == state["activeId"])

    def received():
        if not (root / "received.jsonl").exists(): return []
        return [json.loads(line) for line in (root / "received.jsonl").read_text(encoding="utf-8").splitlines()]

    def text(key):
        return client.req("value", key)["value"]

    def generate(mode, prompt=expected, settings=None):
        (root / "mode.txt").write_text(mode, encoding="utf-8")
        client.set_value("ImagePrompt", prompt)
        assert client.info("ImageSubmit")["enabled"]
        pressed(client, "ImageSubmit")
        if mode == "wait":
            until(lambda: "第 2 步" in text("ImageStatus"))
        else:
            until(lambda: active()["state"] != "Running")
        row = active()
        assert row["prompt"] == prompt == received()[-1]["prompt"], row
        assert Path(received()[-1]["output"]).stem == row["id"]
        if settings:
            assert received()[-1] == {
                "prompt": prompt, "output": received()[-1]["output"], **settings}, received()[-1]
            assert row["settings"] == settings, row
            actual_seed = 2147483647 if mode == "second" else (73425 if settings["seed"] == -1 else settings["seed"])
            assert row["result"]["seed"] == actual_seed, row
        return row

    def original(row, seed, size=(1024, 1024), color=(31, 139, 118)):
        until(lambda: "ImageOpen" in client.req("rects")["bounds"])
        path = data / "generated-images" / (row["id"] + ".png")
        assert Path(client.info("ImageOpen")["tooltip"]) == path
        assert f"种子 {seed}" in text("ImageStatus")
        assert client.req("selected", "ImageHistory")["id"] == row["id"]
        with Image.open(path) as image:
            assert image.size == size
        assert row["result"]["sha256"] == hashlib.sha256(path.read_bytes()).hexdigest()
        if size == (1024, 1024):
            assert path.read_bytes() == (root / "sample.png").read_bytes()
        else:
            with Image.open(path) as image:
                assert image.convert("RGB").getpixel((0, 0)) == color
        return path

    parameter_fields = ("ImageWidth", "ImageHeight", "ImageSteps", "ImageCfg", "ImageSeed")

    def parameter_values():
        return {key.removeprefix("Image").lower(): (float if key == "ImageCfg" else int)(text(key)) for key in parameter_fields}

    def parameter_dialog(label):
        client.click("ImageParameters")
        def opened():
            try:
                return bool(client.req("value", "ImageWidth")["value"])
            except RuntimeError:
                return False
        until(opened)
        client.req("capture-dialog")
        (out / (label + ".png")).write_bytes((root / "frame.png").read_bytes())
        assert client.info("ImageParameters")["control"] == "Button"
        assert client.info("ImageRandom")["control"] == "CheckBox"
        return parameter_values()

    def set_parameters(width, height, steps, cfg, seed, random=False):
        for key, value in (("ImageWidth", width), ("ImageHeight", height), ("ImageSteps", steps),
                           ("ImageCfg", cfg), ("ImageSeed", seed)):
            client.set_value(key, str(value))
        if client.req("check", "ImageRandom")["isChecked"] != random:
            client.req("check", "ImageRandom", "toggle")
        assert client.info("ImageSeed")["enabled"] is (not random)
        values = parameter_values()
        assert values == dict(width=width, height=height, steps=steps, cfg=cfg, seed=seed), values
        return values

    def apply_parameters(expected):
        assert not client.req("check", "ImageRememberSettings")["isChecked"]
        assert client.req("check", "ImageRememberSettings", "toggle")["isChecked"]
        assert client.req("dialog-primary-enabled")["enabled"]
        assert client.req("dialog-choice", "primary")["result"] == "Primary"
        def closed():
            try:
                client.req("value", "ImageWidth")
            except RuntimeError:
                return True
            return False
        until(closed)
        assert history()["preferences"] == expected

    client = client_for_fixture()
    try:
        client.start()
        wait_for_workspace(client)
        client.resize(1110, 780)
        results["dpi"] = client.dpi
        client.set_value("MessageInput", chat)
        client.shot(out / "dock.png")
        assert "Ctrl+4" in client.info("ImageDockButton")["tooltip"]
        pressed(client, "ImageDockButton")
        client.shot(out / "workspace.png")
        rail = client.req("workspace-press", "", "read")
        results["workspace"] = dict(selected=rail["selected"], modules=[r["id"] for r in rail["bounds"]])
        assert rail["selected"] == "ImageDockButton", ("workspace selection", rail["selected"])
        for key in ("SearchDockButton", "TasksDockButton", "ChatModeItem", "ImageHomeMore"):
            rect = client.req("rects")["bounds"][key]
            point = "{:.3f},{:.3f}".format(rect["x"]+rect["w"]/2, rect["y"]+rect["h"]/2)
            assert client.req("hit-test-point", key, point)["ownsFirst"], ("covered workspace command", key)
        assert not client.info("ImageSubmit")["enabled"]
        assert text("ImageModel") == "Qwen Image 2.1"
        model_details = "Qwen Image 2.1 · ChatR Omni v0.2 Q4_K_M + 4 步 Turbo LoRA"
        assert client.info("ImageModel")["tooltip"] == model_details
        assert model_details in client.info("ImageParameters")["tooltip"]
        dock_bounds = client.req("rects")["bounds"]
        for key in ("ImageParameters", "ImageSubmit"):
            assert key in dock_bounds and client.info(key)["control"] == "Button", (key, dock_bounds)
        parameters, submit = (dock_bounds[key] for key in ("ImageParameters", "ImageSubmit"))
        assert parameters["x"] + parameters["w"] <= submit["x"] and abs(parameters["y"] + parameters["h"]/2 - submit["y"] - submit["h"]/2) <= 2, dock_bounds
        # Use a real shortcut, edit it, switch directly across workspaces, then remove only that draft.
        pressed(client, "StarterModule_image-anime")
        assert "动漫" in text("ImagePrompt") and not received()
        pressed(client, "ExpandImagePrompt")
        client.set_value("ExpandedEditorText", "单独保留的生图草稿")
        pressed(client, "ExpandedEditorCloseButton")
        assert text("ImagePrompt") == "单独保留的生图草稿" and not received()
        pressed(client, "ChatModeItem")
        assert text("MessageInput") == chat
        pressed(client, "ImageDockButton")
        assert text("ImagePrompt") == "单独保留的生图草稿"
        draft_id = active()["id"]
        # The generic client.click helper can silently fall back to More.
        # Require a directly hit-testable New control on a populated draft.
        pressed(client, "NewSessionButton")
        assert active()["id"] != draft_id and text("ImagePrompt") == "" and not received()
        blank_id = active()["id"]
        # An unsent draft still owns its home menu. Verify its first opening
        # and cancel on that exact sibling before reopening the saved record.
        client.set_value("ImagePrompt", "临时输入")
        history_visible = "BrowseRecentChats" in client.req("rects")["bounds"]
        pressed(client, "ImageHomeMore")
        results["draftHomeRows"] = draft_menu_rows(client.req("open-tooltips")["popups"], client.diagnostic_tail(),
                                                     has_history=history_visible)
        client.click("StudioHomeDelete")
        assert client.req("dialog-choice", "cancel")["result"] == "None"
        assert active()["id"] == blank_id and text("ImagePrompt") == "临时输入" and not received()
        client.set_value("ImagePrompt", "")
        client.select("ImageHistory", draft_id)
        assert text("ImagePrompt") == "单独保留的生图草稿"
        results["draftDetail"] = draft_detail_bounds(client.req("rects")["bounds"])
        assert text("ImageDraftText") == text("ImagePrompt")
        def draft_state():
            state = history()
            return {s["id"]: (s["state"], s["draft"]) for s in state["sessions"]}

        results["draftBefore"] = draft_state()
        assert results["draftBefore"] == {blank_id: ("Draft", ""), draft_id: ("Draft", "单独保留的生图草稿")}
        menus = results["draftMenus"] = []
        for choice, expected_result in (("cancel", "None"), ("primary", "Primary")):
            assert active()["id"] == draft_id and text("ImagePrompt") == "单独保留的生图草稿"
            assert not any(p["isOpen"] and p["childType"] == "MenuFlyoutPresenter"
                           for p in client.req("open-tooltips")["popups"])
            pressed(client, "ImageHomeMore")
            rows = draft_menu_rows(client.req("open-tooltips")["popups"], client.diagnostic_tail(), detail=True)
            assert "HistoryOpenError" not in client.req("rects")["bounds"]
            client.window_key(run.con.VK_ESCAPE)
            until(lambda: not any(p["isOpen"] and p["childType"] == "MenuFlyoutPresenter"
                                  for p in client.req("open-tooltips")["popups"]))
            pressed(client, "DeleteImageSessionButton")
            assert client.req("dialog-choice", choice)["result"] == expected_result
            assert not received()
            menus.append(dict(action=choice, owner=draft_id, rows=rows, result=expected_result))
        try:
            until(lambda: len(history()["sessions"]) == 1)
        finally:
            results["draftAfter"] = draft_state()
            results["draftSelected"] = active()["id"]
            results["draftPrompt"] = text("ImagePrompt")
        assert results["draftAfter"] == {blank_id: ("Draft", "")}
        assert active()["id"] == blank_id and text("ImagePrompt") == "" and not received()
        results["workspace"]["draftDelete"] = True
        defaults = parameter_dialog("parameters-default")
        assert client.req("check", "ImageRandom")["isChecked"]
        assert not client.info("ImageSeed")["enabled"]
        assert "4" in text("ImageParameterHint") and "8" in text("ImageParameterHint")
        client.set_value("ImageWidth", "0")
        assert not client.req("dialog-primary-enabled")["enabled"]
        client.set_value("ImageWidth", str(defaults["width"]))
        client.set_value("ImageCfg", "0")
        assert not client.req("dialog-primary-enabled")["enabled"]
        client.set_value("ImageCfg", str(defaults["cfg"]))
        set_parameters(896, 640, 8, 1, 0, random=False)
        assert client.req("dialog-choice", "cancel")["result"] == "None"
        parameter_dialog("parameters-cancel")
        assert parameter_values() == defaults and client.req("check", "ImageRandom")["isChecked"], parameter_values()
        client.resize(620, 640)
        parameter_dialog("parameters-narrow")
        assert client.req("dialog-choice", "cancel")["result"] == "None"
        client.resize(1110, 780)
        parameter_dialog("parameters-after-narrow")
        set_parameters(896, 640, 8, 1, 0, random=False)
        client.click("ImageResetDefaults")
        assert parameter_values() == defaults and client.req("check", "ImageRandom")["isChecked"], parameter_values()
        set_parameters(896, 640, 8, 1, 0, random=False)
        custom = dict(width=896, height=640, steps=8, cfg=1, seed=0)
        apply_parameters(custom)
        first = generate("success", settings=custom)
        assert first["state"] == "Completed", (first, text("ImageStatus"))
        first_path = original(first, 0, size=(896, 640), color=(106, 75, 157))
        client.shot(out / "preview.png")
        # Old packages defer to the system viewer. Never launch a user application in this probe.
        assert "ImageOriginalScroll".encode("utf-16-le") in (exe.parent/"QwenLocalChat.WinUI.dll").read_bytes(), "No private original view"
        pressed(client, "ImageOpen")
        time.sleep(.5)
        client.req("capture-dialog")
        (out/"original.png").write_bytes((root/"frame.png").read_bytes())
        with Image.open(out/"original.png") as frame:
            assert sum(n for n,color in frame.convert("RGB").getcolors(frame.width*frame.height) if color==(106,75,157))>16000
        choice=client.req("dialog-choice","cancel")
        assert "原图" in choice["title"] and "896 × 640" in choice["title"] and choice["label"]=="返回"
        results["originalView"]=choice
        from overlay_theme import check_dialog_surface
        pressed(client, "ImageOpen")
        results["originalBackdrop"] = check_dialog_surface(client, preview=True)
        assert original(first,0,size=(896, 640),color=(106, 75, 157))==first_path and text("ImagePrompt")==expected
        results["first"] = first
        parameter_dialog("parameters-random")
        set_parameters(1024, 1024, 4, 1, 0, random=True)
        random_settings = dict(width=1024, height=1024, steps=4, cfg=1, seed=-1)
        apply_parameters(random_settings)
        random_row = generate("success", "随机种子原图", settings=random_settings)
        original(random_row, 73425)
        parameter_dialog("parameters-reuse-seed")
        assert client.info("ImageReuseSeed")["enabled"]
        client.click("ImageReuseSeed")
        assert not client.req("check", "ImageRandom")["isChecked"] and parameter_values()["seed"] == 73425
        assert client.req("dialog-choice", "cancel")["result"] == "None"
        parameter_dialog("parameters-non-turbo")
        non_turbo = set_parameters(1024, 1024, 6, 2.5, 17, random=False)
        apply_parameters(non_turbo)
        non_turbo_result = generate("success", settings=non_turbo)
        assert non_turbo_result["id"] != first["id"]
        original(non_turbo_result, 17)
        # Leave a blank with different parameters before editing the defaults from history.
        pressed(client, "NewSessionButton")
        parked = active()
        assert not parked["draft"] and parked["draftSettings"] == non_turbo
        client.select("ImageHistory", non_turbo_result["id"])
        pressed(client, "SettingsButton")
        assert client.req("settings-layout")["selectedTab"] == "ImageSettingsSectionItem"
        client.req("scroll-into-view", "EditImageDefaults", "center")
        client.click("EditImageDefaults")
        time.sleep(.35)
        client.req("capture-dialog")
        (out / "parameters-max-seed.png").write_bytes((root / "frame.png").read_bytes())
        set_parameters(1024, 1024, 4, 1, 0, random=True)
        max_seed_settings = dict(width=1024, height=1024, steps=4, cfg=1, seed=-1)
        assert client.req("check", "ImageRememberSettings", "toggle")["isChecked"]
        assert client.req("dialog-choice", "primary")["result"] == "Primary"
        until(lambda: history()["preferences"] == max_seed_settings)
        client.click("CloseSettingsButton")
        pressed(client, "NewSessionButton")
        assert active()["id"] != parked["id"] and active()["draftSettings"] == max_seed_settings
        assert next(x for x in history()["sessions"] if x["id"] == parked["id"])["draftSettings"] == non_turbo
        second = generate("second", settings=max_seed_settings)
        results["newDraft"] = dict(retained=non_turbo, submitted=second["settings"])
        assert second["id"] != first["id"]
        assert original(second, 2147483647) != first_path
        client.req("select", "ImageHistory", first["id"])
        original(first, 0, size=(896, 640), color=(106, 75, 157))
        results["sameTitle"] = second
        pressed(client, "NewSessionButton")
        assert history()["preferences"] == max_seed_settings and active()["draftSettings"] == max_seed_settings, history()
        running = generate("wait", "取消用例")
        assert client.info("ImagePrompt")["readOnly"] and client.info("ImageSubmit")["label"] == "取消生成"
        child = win32api.OpenProcess(run.con.SYNCHRONIZE, False, int((root/"child.txt").read_text()))
        assert child, "test child was not running"
        try:
            assert not client.info("DeleteImageSessionButton")["enabled"]
            pressed(client, "NewSessionButton")
            assert active()["id"] != running["id"] and text("ImagePrompt") == ""
            waiting_draft = active()["id"]
            client.set_value("ImagePrompt", "等待期间保留的草稿")
            pressed(client, "ExpandImagePrompt")
            assert client.info("ExpandedEditorActionButton")["label"] == "返回生成"
            assert text("ExpandedEditorHint").startswith("Ctrl+Enter 返回生成")
            assert client.info("ExpandedEditorActionButton")["enabled"]
            pressed(client, "ExpandedEditorActionButton")
            assert text("ImagePrompt") == "取消用例" and active()["id"] == running["id"]
            assert len(received()) == 5
            client.select("ImageHistory", waiting_draft)
            assert text("ImagePrompt") == "等待期间保留的草稿"
            pressed(client, "ReturnRunningButton")
            assert text("ImagePrompt") == "取消用例" and active()["id"] == running["id"]
            # A home-to-running animation can still move the composer after
            # the history ID changes. Keep the original hit and activation checks.
            samples = results["backAfterReturn"] = []
            def returned():
                rect = client.req("rects")["bounds"].get("ImageBack")
                samples.append(rect)
                if not rect or len(samples) < 2 or samples[-2] != rect:
                    return False
                center = f"{rect['x'] + rect['w']/2:.3f},{rect['y'] + rect['h']/2:.3f}"
                return client.req("hit-test-point", "ImageBack", center)["ownsFirst"]
            until(returned, 3)
            pressed(client, "ImageBack")
            assert text("MessageInput") == chat
            client.click("VideoModeItem")
            client.click("HanhuaModeItem")
            client.click("ChatModeItem")
            assert text("MessageInput") == chat
            client.click("TasksDockButton")
            client.click("ActivityItem_image_" + running["id"])
            assert text("ImagePrompt") == "取消用例" and "第 2 步" in text("ImageStatus")
            pressed(client, "ImageSubmit")
            until(lambda: active()["state"] == "Cancelled")
            assert run.event.WaitForSingleObject(child, 3000) == 0
        finally:
            child.Close()
        assert len(received()) == 5 and not client.info("ImagePrompt")["readOnly"]
        until(lambda: "未确认" in text("ImageStatus"))
        results["cancel"] = dict(status=text("ImageStatus"), childExited=True, calls=len(received()))
        pressed(client, "NewSessionButton")
        assert text("ImagePrompt") == ""
        verify_landing_target(client, "ExpandImagePrompt", results.setdefault("afterNewTarget", []))
        pressed(client, "ExpandImagePrompt")
        assert client.info("ExpandedEditorActionButton")["label"] == "生成图片"
        assert text("ExpandedEditorHint").startswith("Ctrl+Enter 生成图片")
        assert not client.info("ExpandedEditorActionButton")["enabled"]
        client.set_value("ExpandedEditorText", "展开后生成")
        assert client.info("ExpandedEditorActionButton")["enabled"]
        (root / "mode.txt").write_text("success", encoding="utf-8")
        pressed(client, "ExpandedEditorActionButton")
        until(lambda: active()["state"] != "Running")
        assert active()["prompt"] == "展开后生成" and len(received()) == 6
        for mode, reason in (("failure", "测试用资源不足"), ("wrong", "不符"), ("exit", "异常退出"),
                             ("missing", "完整"), ("small", "完整"), ("truncated", "完整")):
            row = generate(mode, "异常 " + mode)
            assert row["state"] == "Failed" and reason in text("ImageStatus"), (row, text("ImageStatus"))
            assert text("ImagePrompt") == "异常 " + mode and client.info("ImageSubmit")["enabled"]
            if mode not in ("wrong", "exit"):
                assert "ImageOpen" not in client.req("rects")["bounds"]
            results[mode] = row["error"]
        pressed(client, "ImageBack")
        client.click("SearchDockButton")
        client.set_value("ActivityDrawerSearch", "另一份.json")
        client.click("ActivitySearch_image_" + first["id"] + "_session")
        original(first, 0, size=(896, 640), color=(106, 75, 157))
        # Search changes the selection immediately. The backing JSON is saved on
        # leaving the studio, applying parameters or closing the window.
        assert "896 × 640" in text("ImageNext") and "8 步" in text("ImageNext")
        assert text("ImagePrompt") == expected
        pressed(client, "ExpandImagePrompt")
        client.set_value("ExpandedEditorText", "下一张图的草稿")
        normal_close(client)
        assert active()["draft"] == "下一张图的草稿" and active()["prompt"] == expected, active()
        assert active()["id"] == first["id"] and active()["settings"] == active()["draftSettings"] == custom, active()
    finally:
        if client.process or int(client.desk):
            client.stop()

    run.put(data / "appearance.json", dict(PaletteId="folio", ArtworkId="folio"))
    run.put(data / "reading-layout.json", dict(NavigationDock="left", CompactDensity=True, UiFontSize=18))
    client = client_for_fixture()
    client.preserve_reading = True
    try:
        client.start(preserve_settings=True)
        wait_for_workspace(client)
        client.resize(620, 640)
        pressed(client, "ImageDockButton")
        original(first, 0, size=(896, 640), color=(106, 75, 157))
        assert text("ImagePrompt") == "下一张图的草稿" and active()["prompt"] == expected, (text("ImagePrompt"), active())
        assert history()["preferences"] == max_seed_settings and active()["settings"] == custom, history()
        parameter_dialog("parameters-restored-first")
        assert parameter_values() == custom and not client.req("check", "ImageRandom")["isChecked"], parameter_values()
        assert client.req("dialog-choice", "cancel")["result"] == "None"
        assert text("ImageOriginalPrompt").endswith(expected)
        client.shot(out / "restored.png")
        first_path.rename(root / "moved.png")
        Image.new("RGB", (896, 640), "#503785").save(first_path)
        pressed(client, "ImageBack")
        client.click("TasksDockButton")
        client.click("ActivityItem_image_" + first["id"])
        until(lambda: "替换" in text("ImageStatus"))
        assert "ImageOpen" not in client.req("rects")["bounds"]
        results["replaced"] = text("ImageStatus")
        first_path.unlink()
        pressed(client, "ImageBack")
        pressed(client, "ImageDockButton")
        until(lambda: "移走" in text("ImageStatus"))
        assert "ImageOpen" not in client.req("rects")["bounds"]
        results["reopen"] = dict(id=first["id"], draft=text("ImagePrompt"), missing=text("ImageStatus"))
        pending = generate("wait", "关闭窗口时中断")
        normal_close(client)
        assert active()["state"] == "Cancelled" and active()["id"] == pending["id"]
        assert not list((data / "generated-images").glob("*.request.json"))
        results["shutdown"] = active()
        results["requests"] = len(received())
        assert results["requests"] == 13
    finally:
        if client.process or int(client.desk):
            client.stop()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--exe", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    exe = args.exe.resolve(strict=True)
    out = args.out.resolve()
    out.mkdir(parents=True, exist_ok=False)
    dll = (exe.parent / "QwenLocalChat.WinUI.dll").read_bytes()
    if "LOCAL_AI_IMAGE_FIXTURE".encode("utf-16-le") not in dll:
        raise RuntimeError("The requested executable has no isolated image fixture support")
    results = dict(exe=str(exe), dllSha256=hashlib.sha256(dll).hexdigest(), inference=False, passed=False)
    try:
        with tempfile.TemporaryDirectory(prefix="生图 测试 ", dir=out) as folder:
            verify(exe, out, Path(folder), results)
        results["passed"] = True
    except Exception:
        results["error"] = traceback.format_exc()
        raise
    finally:
        run.put(out / "receipt.json", results)
