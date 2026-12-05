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


def verify(client, root):
    data = Path(root) / "local-chat" / "data"
    appearance = data / "appearance.json"
    client.click("SettingsButton")
    client.click("AppearanceSettingsSectionItem")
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
    client.click("SaveSettingsButton")
    _wait_for_attachment_limit(data / "settings.json", 15001)
    client.click("VideoModeItem")
    _ensure_job_parameters_open(client)
    assert str(client.req("value", "VideoJobWidthSetting")["value"]) == "480", "saving attachment limits reset this video window"
    assert str(client.req("value", "VideoJobHeightSetting")["value"]) == "864", "saving attachment limits reset this video window"
    sessions = run.get(data / "video-sessions.json")
    original_id = sessions["activeId"]
    client.click("NewSessionButton")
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
        "restart": True,
    }
