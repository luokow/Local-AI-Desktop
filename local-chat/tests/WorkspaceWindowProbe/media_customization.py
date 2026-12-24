"""Private desktop acceptance for video presets and workspace-specific artwork."""
import time
from pathlib import Path
import run
from operations import wait_for_workspace


def _assert_artwork(client, *, backdrop=None, opacity=None, header=None):
    state = client.req("artwork-state")
    if backdrop is not None:
        assert backdrop in (state.get("backdrop") or ""), state
    if header is not None:
        assert header in (state.get("header") or ""), state
    if opacity is not None:
        assert abs(float(state.get("opacity")) - opacity) < .001, state
    return state


def _wait_for_saved_preset(path, name, width, height, seconds=4):
    """Wait for the dialog's asynchronous save continuation before editing again."""
    deadline = time.monotonic() + seconds
    last = None
    while time.monotonic() < deadline:
        try:
            last = run.get(path)
            preset = next((item for item in last if item.get("Name") == name), None)
            overrides = preset.get("Overrides", {}) if preset else {}
            if (overrides.get("Width"), overrides.get("Height")) == (width, height):
                return preset, last
        except (OSError, ValueError):
            pass
        time.sleep(.06)
    raise AssertionError(
        f"video preset {name!r} did not save {width}x{height}; last payload={last!r}")


def _wait_for_attachment_limit(path, value, seconds=4):
    deadline = time.monotonic() + seconds
    last = None
    while time.monotonic() < deadline:
        try:
            last = run.get(path)
            if last["chat_attachments"]["max_chars_per_file"] == value:
                return
        except (OSError, KeyError, ValueError):
            pass
        time.sleep(.06)
    raise AssertionError(f"attachment limit did not save {value}; last settings={last!r}")


def _ensure_job_parameters_open(client):
    if "VideoJobWidthSetting" not in client.req("rects")["bounds"]:
        client.click("VideoJobParametersExpander")
    assert "VideoJobWidthSetting" in client.req("rects")["bounds"], "video parameters did not open"


def _video_guidance_state(client):
    bounds = client.req("rects")["bounds"]
    return {
        # The status TextBlock deliberately stays collapsed until there is
        # feedback to show.  A missing automation element therefore means
        # "no message", rather than a failed validation request.
        "status": client.req("value", "VideoJobStatus")["value"] if "VideoJobStatus" in bounds else "",
        "parametersOpen": "VideoJobWidthSetting" in bounds,
        "focus": client.req("focused"),
    }


def _frame_guidance(client, target, message):
    # Invoke can return before the dispatcher delivers the click. A disabled
    # submit with no guidance is a real wait on media inspection, not success.
    deadline = time.monotonic() + 3
    while True:
        state = _video_guidance_state(client)
        if state["parametersOpen"] or (state["focus"]["id"] == target and state["status"] == message):
            return state
        if not client.info("StartVideoButton")["enabled"] or time.monotonic() >= deadline:
            raise AssertionError(f"Missing frame guidance for {target}: {state}")
        time.sleep(.06)


def _seed_missing_last_frame(root):
    data = Path(root) / "local-chat" / "data"
    sessions_path = data / "video-sessions.json"
    sessions = run.get(sessions_path)
    active = next(session for session in sessions["sessions"] if session["id"] == sessions["activeId"])
    first_frame = Path(__file__).resolve().parents[2] / "src/QwenLocalChat.WinUI/Assets/AppIconMark.png"
    assert first_frame.is_file(), first_frame
    active.update({
        "draftPrompt": "验收首帧到尾帧的镜头过渡。",
        "conditioningMode": "first_last_frame",
        "firstFramePath": str(first_frame),
        "lastFramePath": "",
    })
    run.put(sessions_path, sessions)


def verify_validation_guidance(client, root):
    # This begins with a valid first frame and an empty last frame.  No picker or
    # model service runs, so the click can only exercise client-side validation.
    state = _video_guidance_state(client)
    assert not state["parametersOpen"], state
    client.click("StartVideoButton")
    missing_last = _frame_guidance(client, "PickLastFrameButton", "请选择尾帧图片。")
    assert missing_last["status"] == "请选择尾帧图片。", missing_last
    assert not missing_last["parametersOpen"], missing_last
    assert missing_last["focus"]["id"] == "PickLastFrameButton", missing_last
    assert missing_last["focus"]["accessibleName"] == "选择尾帧图片", missing_last

    # With both frames missing, one instruction should lead to the first picker.
    client.click("ClearFirstFrameButton")
    client.click("StartVideoButton")
    missing_both = _frame_guidance(client, "PickFirstFrameButton", "请选择首帧和尾帧图片。")
    assert missing_both["status"] == "请选择首帧和尾帧图片。", missing_both
    assert not missing_both["parametersOpen"], missing_both
    assert missing_both["focus"]["id"] == "PickFirstFrameButton", missing_both
    assert missing_both["focus"]["accessibleName"] == "选择首帧图片", missing_both

    # Parameter problems still expose their own controls even when a media problem
    # is also present. This is the contrasting case for the collapsed-panel rule.
    _ensure_job_parameters_open(client)
    # 257 remains in the native control's allowed range but violates this
    # profile's 32-pixel dimension increment.
    client.set_value("VideoJobWidthSetting", "257")
    client.click("CloseVideoJobParametersButton")
    assert not _video_guidance_state(client)["parametersOpen"]
    client.click("StartVideoButton")
    invalid_parameter = _video_guidance_state(client)
    assert invalid_parameter["parametersOpen"], invalid_parameter
    return {
        "missingLastFrame": missing_last,
        "missingBothFrames": missing_both,
        "invalidParameter": invalid_parameter,
    }


def verify(client, root):
    data = Path(root) / "local-chat" / "data"
    appearance = data / "appearance.json"
    client.click("SettingsButton")
    client.click("AppearanceSettingsSectionItem")
    client.expand("WorkspaceArtworkBackgroundExpander")
    client.select("WorkspaceArtworkWorkspacePicker", "video")
    client.select("WorkspaceArtworkPicker", "cinema")
    client.click("WorkspaceArtworkPlacementBackground")
    client.set_value("WorkspaceArtworkOpacity", "32")
    client.click("ApplyWorkspaceArtwork")
    saved = run.get(appearance)
    video = saved["WorkspaceArtworkOverrides"]["video"]
    assert video["ArtworkId"] == "cinema" and video["Placement"] == "background"
    assert abs(video["Opacity"] - .32) < .001
    client.select("WorkspaceArtworkWorkspacePicker", "chat")
    client.select("WorkspaceArtworkPicker", "folio")
    client.click("WorkspaceArtworkPlacementHeader")
    client.click("ApplyWorkspaceArtwork")
    saved = run.get(appearance)
    assert saved["WorkspaceArtworkOverrides"]["chat"]["ArtworkId"] == "folio"
    assert saved["WorkspaceArtworkOverrides"]["video"]["ArtworkId"] == "cinema"
    client.click("CloseSettingsButton")
    client.click("VideoModeItem")
    video_artwork = _assert_artwork(client, backdrop="ConversationCinema.png", opacity=.32)
    client.click("ChatModeItem")
    chat_artwork = _assert_artwork(client, header="ConversationFolio.png")
    assert chat_artwork["backdrop"] is None, chat_artwork
    client.click("VideoModeItem")
    validation_guidance = verify_validation_guidance(client, root)
    _ensure_job_parameters_open(client)
    client.set_value("VideoJobWidthSetting", "480")
    client.set_value("VideoJobHeightSetting", "864")
    if client.toggle_state("VideoJobRandomSeedSetting")["isOn"]:
        client.toggle("VideoJobRandomSeedSetting")
    client.set_value("VideoJobSeedSetting", "31415")
    if not client.toggle_state("VideoJobExtremeRealismLoraSetting")["isOn"]:
        client.toggle("VideoJobExtremeRealismLoraSetting")
    client.set_value("VideoJobExtremeRealismLoraStrengthSetting", "0.65")
    client.click("SaveVideoGenerationPresetButton")
    client.set_value("VideoGenerationPresetName", "验收竖屏")
    client.req("dialog-choice", "primary")
    preset_path = data / "video-generation-presets.json"
    saved_preset, presets = _wait_for_saved_preset(preset_path, "验收竖屏", 480, 864)
    assert saved_preset["Overrides"]["Seed"] == 31415 and not saved_preset["Overrides"]["RandomSeed"]
    assert saved_preset["Overrides"]["LoraEnabled"] and abs(saved_preset["Overrides"]["LoraStrength"] - .65) < .001
    # Duplicate names must neither silently replace an existing preset nor create a second entry.
    client.click("SaveVideoGenerationPresetButton")
    client.set_value("VideoGenerationPresetName", "  验收竖屏  ")
    controls = client.req("capture-overlay", "ContentDialog")["actions"]
    assert not next(a for a in controls if a["id"] == "PrimaryButton")["enabled"], controls
    client.set_value("VideoGenerationPresetName", "另一个预设")
    controls = client.req("capture-overlay", "ContentDialog")["actions"]
    assert next(a for a in controls if a["id"] == "PrimaryButton")["enabled"], controls
    client.req("dialog-choice", "cancel")
    assert run.get(preset_path) == presets
    client.set_value("VideoJobSeedSetting", "42")
    client.toggle("VideoJobExtremeRealismLoraSetting")
    client.set_value("VideoJobWidthSetting", "640")
    client.set_value("VideoJobHeightSetting", "480")
    preset_id = saved_preset["Id"]
    client.select("VideoGenerationPresetPicker", preset_id)
    assert str(client.req("value", "VideoJobWidthSetting")["value"]) == "480"
    assert str(client.req("value", "VideoJobHeightSetting")["value"]) == "864"
    assert client.req("value", "VideoJobSeedSetting")["value"] == "31415"
    assert client.toggle_state("VideoJobExtremeRealismLoraSetting")["isOn"]
    assert abs(float(client.req("value", "VideoJobExtremeRealismLoraStrengthSetting")["value"]) - .65) < .001
    assert any(item["Name"] == "验收竖屏" for item in presets)
    client.click("SettingsButton")
    client.click("TextSettingsSectionItem")
    client.req("scroll-into-view", "ChatAttachMaxCharsSetting", "center")
    client.set_value("ChatAttachMaxCharsSetting", "15001")
    client.click("HeaderSaveSettingsButton")
    _wait_for_attachment_limit(data / "settings.json", 15001)
    client.click("VideoModeItem")
    _ensure_job_parameters_open(client)
    assert str(client.req("value", "VideoJobWidthSetting")["value"]) == "480", "saving attachment limits reset this video window"
    assert str(client.req("value", "VideoJobHeightSetting")["value"]) == "864", "saving attachment limits reset this video window"
    sessions = run.get(data / "video-sessions.json")
    original_id = sessions["activeId"]
    client.click("NewSessionButton")
    client.click("BeginVideoStudio")
    _ensure_job_parameters_open(client)
    assert str(client.req("value", "VideoJobWidthSetting")["value"]) != "480", "a new video window inherited the old preset"
    client.select("VideoSessionPicker", original_id)
    _ensure_job_parameters_open(client)
    assert str(client.req("value", "VideoJobWidthSetting")["value"]) == "480", "returning to a video window lost its own overrides"
    client.stop()
    client.history = False
    client.preserve_reading = True
    client.start(preserve_settings=True)
    wait_for_workspace(client)
    client.click("VideoModeItem")
    _ensure_job_parameters_open(client)
    client.select("VideoGenerationPresetPicker", preset_id)
    assert str(client.req("value", "VideoJobWidthSetting")["value"]) == "480"
    assert str(client.req("value", "VideoJobHeightSetting")["value"]) == "864"
    return {
        "appearance": saved["WorkspaceArtworkOverrides"],
        "artwork": {"video": video_artwork, "chat": chat_artwork},
        "presetCount": len(presets),
        "restoredParameters": saved_preset["Overrides"],
        "validationGuidance": validation_guidance,
        "restart": True,
    }
