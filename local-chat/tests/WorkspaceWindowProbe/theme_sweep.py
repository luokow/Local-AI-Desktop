"""Capture all four workspace pages after applying both light and dark presets.

The normal full probe establishes persistence and native picker behavior.  This
focused run supplies paired, same-window frames for reviewing visual alignment
after a user changes the appearance preset.
"""

from pathlib import Path
import argparse
import shutil
import tempfile
import time
import traceback
from itertools import combinations
from PIL import Image, ImageStat

import landing_continuity
from toggle_theme import PRESET_ACCENTS, _contrast

import run
from footer_actions import reveal_all_presets, reveal_preset


MEDIA_FIXTURE = run.HERE / "fixtures" / "media" / "neutral-preview.mp4"
MEDIA_FIXTURE_SHA256 = "9D6A67D98DCADB0BBA29A4081B659194DDDB5EE25CF356CF5051C61EC5DE7DAD"
MEDIA_FIXTURE_DIMENSIONS = "640 × 360"
THEME_ACTION_COLORS = dict(PRESET_ACCENTS)


def wait_for_bounds(client, required: tuple[str, ...], seconds: float = 5) -> dict:
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        bounds = client.req("rects")["bounds"]
        if all(identifier in bounds for identifier in required):
            return bounds
        time.sleep(.08)
    raise AssertionError(f"Missing expected controls: {required}")


def all_preset_ids(client) -> list[str]:
    reveal_all_presets(client)
    bounds = client.req("rects")["bounds"]
    suffixes = sorted(identifier.removeprefix("AppearancePreset")
                      for identifier in bounds if identifier.startswith("AppearancePreset"))
    if not suffixes:
        raise AssertionError("Appearance settings do not expose any preset choices")
    return [suffix[0].lower() + suffix[1:] for suffix in suffixes]


def rail_selection(screenshot: Path, frame: dict, expected: str) -> dict:
    """Read the actual moving selection surface, independent of rail direction.

    A horizontal rail has another mode immediately beyond a button's right edge;
    comparing that pixel to page background made the old probe report a second
    selected item.  ``DockSelection`` is the rendered indicator that follows the
    selected ListViewItem for top, bottom, left and right docks.
    """
    bounds = frame["bounds"]
    indicator = bounds.get("DockSelection")
    if indicator is None or indicator["w"] <= 0 or indicator["h"] <= 0:
        raise AssertionError(f"{screenshot.name}: workspace rail has no visible selection indicator")

    def overlap(first, second):
        width = max(0, min(first["x"] + first["w"], second["x"] + second["w"])
                    - max(first["x"], second["x"]))
        height = max(0, min(first["y"] + first["h"], second["y"] + second["h"])
                     - max(first["y"], second["y"]))
        return width * height

    marked = []
    offsets = {}
    for mode, (item, *_) in landing_continuity.WORKSPACES.items():
        box = bounds.get(item)
        if box is None:
            raise AssertionError(f"{screenshot.name}: missing mode item {item}")
        area = overlap(indicator, box)
        if area > min(box["w"], box["h"]):  # ignore subpixel edge rounding
            marked.append(mode)
        offsets[mode] = {
            "overlap": area,
            "dx": round(indicator["x"] - box["x"], 2),
            "dy": round(indicator["y"] - box["y"], 2),
            "dw": round(indicator["w"] - box["w"], 2),
            "dh": round(indicator["h"] - box["h"], 2),
        }
    if marked != [expected]:
        raise AssertionError(f"{screenshot.name}: expected only {expected}, found {marked}, indicator={indicator}")
    chosen = offsets[expected]
    if any(abs(chosen[key]) > 2 for key in ("dx", "dy", "dw", "dh")):
        raise AssertionError(f"{screenshot.name}: indicator is not aligned with {expected}: {chosen}")
    # Sample inside each item. Its outside neighbour may be a different
    # workspace button. A second painted highlight must still fail, even when
    # the selection rectangle itself is correct.
    fills = {}
    with Image.open(screenshot) as raw:
        image = raw.convert("RGB")
        for mode, (item, *_) in landing_continuity.WORKSPACES.items():
            x, y, w, h = (bounds[item][key] * frame["scale"] for key in "xywh")
            interior = (x+.15*w, y+.12*h, x+.85*w, y+.88*h)
            fills[mode] = ImageStat.Stat(image.crop(tuple(map(round, interior)))).median
    def contrast(a, b):
        return max(abs(i-j) for i, j in zip(a, b))
    others = [v for k, v in fills.items() if k != expected]
    if min(contrast(fills[expected], v) for v in others) < 14 or any(contrast(a, b) >= 14 for a, b in combinations(others, 2)):
        raise AssertionError(f"{screenshot.name}: painted selection disagrees with {expected}: {fills}")
    return {"selected": expected, "indicator": indicator, "offsets": offsets, "fills": fills}


def rail_pair(screenshot: Path, frame: dict, mode: str, entry: str) -> dict:
    """Keep each navigation/history/new-control independently usable.

    The selected mode pill, history picker and new-session button no longer form
    one vertical rail.  They therefore must not be forced to share left edges,
    glyph starts or fills; their separate layout roles are intentional.
    """
    scale, bounds = frame["scale"], frame["bounds"]
    with Image.open(screenshot) as raw:
        image = raw.convert("RGB")

    def diff(a, b):
        return max(abs(i - j) for i, j in zip(a, b))

    def measure(key, minimum):
        if key not in bounds:
            raise AssertionError(f"{screenshot.name}: missing {key}")
        x, y, w, h = (round(bounds[key][k] * scale) for k in "xywh")
        if w < round(minimum[0] * scale) or h < round(minimum[1] * scale):
            raise AssertionError(f"{screenshot.name}: {key} is below its minimum target: {(w / scale, h / scale)}")
        if x < 0 or y < 0 or x + w > image.width or y + h > image.height:
            raise AssertionError(f"{screenshot.name}: {key} is clipped by the captured window")
        fill = image.getpixel((min(x + round(5 * scale), x + w - 1), y + h // 2))
        # Retain a rendered-content check, without assuming a particular icon/text
        # alignment for a control that may move between the rail and page toolbar.
        ink = [i for i in range(x + round(4 * scale), x + w - round(4 * scale))
               if any(diff(image.getpixel((i, j)), fill) > 65
                      for j in range(y + round(4 * scale), y + h - round(4 * scale)))]
        assert ink, (key, "missing content")
        return dict(x=x / scale, y=y / scale, w=w / scale, h=h / scale,
                    inkColumns=len(ink), fill=fill)

    selection = rail_selection(screenshot, frame, mode)
    nav = measure(run.MODES[mode][0], (36, 32))
    row = measure(entry, (28, 28))
    new = measure("NewSessionButton", (32, 32))
    return dict(selection=selection, mode=nav, history=row, new=new)


def prepare_history_with_media(root: Path) -> Path:
    """Seed a real, neutral clip only inside the isolated Local AI root."""
    if not MEDIA_FIXTURE.is_file() or run.hashlib.sha256(MEDIA_FIXTURE.read_bytes()).hexdigest().upper() != MEDIA_FIXTURE_SHA256:
        raise FileNotFoundError("The neutral video fixture is unavailable or has changed")
    data = root / "local-chat" / "data"
    data.mkdir(parents=True, exist_ok=True)
    for fixture in (run.HERE / "fixtures" / "history").glob("*.json"):
        shutil.copyfile(fixture, data / fixture.name)
    clip = root / "视频结果验收.mp4"
    shutil.copyfile(MEDIA_FIXTURE, clip)
    sessions_path = data / "video-sessions.json"
    sessions = run.get(sessions_path)
    history = next(session for session in sessions["sessions"] if session["id"] == "video-history")
    history.update(lastOutputPath=str(clip), lastStatus="生成完成 00:00:01 视频结果验收.mp4")
    run.put(sessions_path, sessions)
    # A job ID alone intentionally opens the source viewer. A saved job
    # receipt is required for the log (and its native wrap toggle) to exist.
    path = data / "hanhua-sessions.json"
    translations = run.get(path)
    previous = next(row for row in translations["sessions"] if row["id"] == "hanhua-history")
    folder = root / "translated-example"
    folder.mkdir()
    previous["sourcePath"] = str(folder)
    run.put(path, translations)
    run.put(data / "hanhua-jobs.json", {"schema_version": 1, "jobs": [{
        "id": previous["jobId"], "kind": previous["kind"], "engine": previous["engine"],
        "status": "interrupted", "phase": "translate", "source_path": str(folder),
        "done": 1, "total": 2, "message": "测试任务已中断",
        "started_utc": "2026-12-05T07:00:00Z", "updated_utc": "2026-12-05T07:01:00Z",
    }]})
    return clip


def page_snapshot(client, out: Path, record: dict, theme_id: str) -> None:
    # A fresh video or translation session remains on the common landing card
    # until the user begins its actual task.  The generated-workspace controls
    # are intentionally absent here, so do not use ``run.MODES`` as a source
    # of landing IDs.
    landing_controls = {
        "chat": ("ChatComposerSurface", "SendButton", "MessageInput"),
        "image": ("ImageComposerSurface", "ImageSubmit", "ImagePrompt"),
        "video": ("StudioHomeCard", "BeginVideoStudio", "StudioHomePrompt"),
        "hanhua": ("StudioHomeCard", "BeginHanhuaStudio", "HomeGameKind"),
    }
    pages: dict[str, dict] = {}
    frames = {}
    for mode, (mode_item, *_) in landing_continuity.WORKSPACES.items():
        client.click(mode_item)
        # The indicator takes 235 ms after layout begins, not after input
        # dispatch. Measure the resting state; motion has a separate probe.
        deadline = time.monotonic() + 2
        while True:
            frame = client.req("rects")
            bounds = frame["bounds"]
            indicator = bounds.get("DockSelection")
            if indicator and all(abs(indicator[k] - bounds[mode_item][k]) < .25 for k in "xywh"):
                break
            if time.monotonic() >= deadline:
                raise AssertionError((theme_id, mode, "indicator did not settle", indicator, bounds[mode_item]))
            time.sleep(.04)
        composer_id, action_id, content_id = landing_controls[mode]
        missing = [identifier for identifier in (composer_id, action_id, content_id)
                   if identifier not in bounds]
        if missing:
            raise AssertionError(f"{theme_id}: {mode} landing is missing {missing}")
        panel = {
            "workspace": bounds.get("WorkspaceLayoutHost"),
            "composer": bounds.get(composer_id),
            "action": bounds.get(action_id),
            "title": bounds.get("ChapterTitle"),
            "label": bounds.get("SectionLabel"),
            "art": bounds.get("ChapterArtwork"),
            "inner": {
                "content": bounds.get(content_id),
                "action": bounds.get(action_id),
                "tools": bounds.get("ChatComposerTools") if mode == "chat" else None,
            },
        }
        pages[mode] = panel
        frames[mode] = {"restored": frame}
        screenshot = out / f"theme-{theme_id}-{mode}.png"
        client.shot(screenshot)
        panel["railSelection"] = rail_selection(screenshot, frame, mode)
        expected = THEME_ACTION_COLORS[theme_id]
        initial = client.req("interaction-state", action_id)
        panel["initialAction"] = initial
        enabled_frame, enabled_file = frame, screenshot
        if not initial["enabled"]:
            if mode not in {"chat", "image", "video"}:
                raise AssertionError(f"{mode}: no way to enable {action_id} on the landing page")
            client.set_value(content_id, "检查主题")
            enabled_frame = client.req("rects")
            enabled_file = out / f"theme-{theme_id}-{mode}-ready.png"
            client.shot(enabled_file)
        ready = client.req("interaction-state", action_id)
        panel["readyAction"] = ready
        assert ready["enabled"] and ready["fill"] == expected, (theme_id, mode, ready, expected)
        contrast = _contrast(ready["fill"], ready["ink"])
        assert contrast >= 4.5, (theme_id, mode, ready, contrast)
        panel["contrast"] = round(contrast, 2)
        box = enabled_frame["bounds"][action_id]
        x, y, w, h = (box[k] * enabled_frame["scale"] for k in ("x", "y", "w", "h"))
        with Image.open(enabled_file) as image:
            crop = image.convert("RGB").crop((round(x), round(y), round(x+w), round(y+h)))
            color = bytes.fromhex(expected[1:])
            pixels = sum(n for n, rgb in crop.getcolors(crop.width * crop.height)
                         if max(abs(value - target) for value, target in zip(rgb, color)) <= 3)
            panel["accentRatio"] = round(pixels / (crop.width * crop.height), 4)
            assert panel["accentRatio"] > .15, (theme_id, mode, expected, panel["accentRatio"])
        if theme_id in ("orbit", "cinema"):
            states = panel["states"] = {}
            for state in ("PointerOver", "Pressed", "Normal"):
                actual = states[state] = client.req("interaction-state", action_id, state)
                assert actual["fill"] == expected, (theme_id, mode, state, actual)
                assert actual["parts"]["Inset"] == (1 if state == "Pressed" else 0)
                assert (actual["parts"]["Wash"] > 0) == (state == "PointerOver")
        if not initial["enabled"]:
            client.set_value(content_id, "")
            again = client.req("interaction-state", action_id)
            assert not again["enabled"] and again["fill"] == expected and again["parts"]["Face"] < 1, again

    errors = []
    for mode, state_frame in frames.items():
        errors.extend(landing_continuity._landing_errors(state_frame["restored"], mode))
    errors.extend(landing_continuity._cross_page_errors(run, frames, "wide"))
    if pages["chat"]["composer"] and pages["chat"]["composer"]["w"] > 843:
        errors.append("chat landing composer exceeds the 840-DIP cap")
    record["themes"].append({
        "id": theme_id,
        "window": {"width": frame["width"], "height": frame["height"], "dpi": client.dpi},
        "pages": pages,
        "errors": errors,
    })
    record["errors"].extend(f"{theme_id}: {error}" for error in errors)


def check_player_fit(client, record: dict, label: str) -> dict:
    """The fitting rectangle excludes all chrome, including the always available timeline."""
    keys = ("VideoPreviewSurface", "VideoPreviewViewport", "VideoPreview", "VideoPreviewSizeButton",
            "VideoPreviewTimelineSurface", "VideoVersionActions", "VideoPlayPauseButton", "VideoPreviewTimeline", "VideoEditDraft")
    bounds = wait_for_bounds(client, keys)
    player, viewport = bounds["VideoPreview"], bounds["VideoPreviewViewport"]
    record.setdefault("playerLayouts", {})[label] = {k: bounds[k] for k in keys}
    assert run.contains(viewport, player) and run.contains(bounds["VideoPreviewSurface"], viewport), (label, viewport, player)
    assert player["h"] > 0 and abs(player["w"] - player["h"] * 640/360) < 3, (label, player)
    timeline, size = bounds["VideoPreviewTimelineSurface"], bounds["VideoPreviewSizeButton"]
    assert all(run.contains(bounds["VideoPreviewSurface"], r) for r in (timeline, size))
    assert not run.geometry.intersects(timeline, size), (label, timeline, size)
    for key in ("VideoPreviewCaption", "VideoPreviewSizeButton", "VideoPreviewTimelineSurface", "VideoVersionActions"):
        if key in bounds:
            assert not run.geometry.intersects(player, bounds[key]), (label, key, player, bounds[key])
    assert not run.geometry.intersects(bounds["VideoEditDraft"], bounds["VideoVersionActions"])
    assert "StartVideoButton" not in bounds and "VideoComposerSurface" not in bounds
    assert run.contains(timeline, bounds["VideoPlayPauseButton"]) and run.contains(timeline, bounds["VideoPreviewTimeline"])
    assert not client.req("video-position", "VideoPreview")["nativeBar"]
    return bounds


def inspect_video_result(client, out: Path, record: dict, clip: Path) -> None:
    client.click("VideoModeItem")
    # Selecting the workspace first lands on the shared card. Entering it is
    # the normal transition that exposes a real session picker.
    if "VideoSessionPicker" not in client.req("rects")["bounds"]:
        client.click("BeginVideoStudio")
        wait_for_bounds(client, ("VideoSessionPicker", "VideoComposerSurface"))
    client.select("VideoSessionPicker", "video-history")
    required = ("VideoPreview", "VideoVersionActions", "ClipMenuButton", "VideoEditDraft", "VideoPreviewOpenOutputButton")
    def clip_metadata():
        client.click("ClipMenuButton")
        try:
            return (client.req("value", "VideoResultNameText")["value"],
                    client.req("value", "VideoResultDetailText")["value"])
        finally:
            client.req("close-flyout", "ClipMenuButton")
            time.sleep(.24)
    bounds = wait_for_bounds(client, required)
    name, detail = clip_metadata()
    status = client.req("value", "VideoPreviewMetric")["value"]
    open_action = client.info("VideoPreviewOpenOutputButton")
    errors = []
    if name != clip.name:
        errors.append(f"video result name does not match selected record: {name!r}")
    if MEDIA_FIXTURE_DIMENSIONS not in status or "本版" not in status or "VideoTaskStatusSurface" in bounds:
        errors.append(f"Current clip needs a single concise version and size label: {status!r}")
    if detail != MEDIA_FIXTURE_DIMENSIONS:
        errors.append(f"video result does not report the fixture's exact dimensions: {detail!r}")
    if not open_action.get("enabled"):
        errors.append("video result has no enabled file-location action")
    if not run.contains(bounds["VideoPreviewSurface"], bounds["VideoPreview"]):
        errors.append("video preview is outside its content surface")
    if run.geometry.intersects(bounds["VideoPreview"], bounds["VideoVersionActions"]):
        errors.append("video result summary overlays the playable preview")
    actions = bounds["VideoVersionActions"]
    if not (run.bottom(actions) <= bounds["VideoPreview"]["y"] + 1
            or actions["y"] >= run.bottom(bounds["VideoPreviewTimelineSurface"]) - 1):
        errors.append("result actions must sit above the clip or below the playback strip")
    if run.geometry.intersects(bounds["VideoVersionActions"], bounds["VideoEditDraft"]):
        errors.append("clip commands overlap next-draft actions")
    client.shot(out / "video-result-history.png")
    compact = check_player_fit(client, record, "compact")
    client.click("VideoPreviewSizeButton")
    frame = client.req("rects")
    raw = frame["bounds"]["VideoPreview"]
    assert abs(raw["w"] * frame["scale"] - 640) < 3 and abs(raw["h"] * frame["scale"] - 360) < 3, raw
    record["originalSize"] = {"player": raw, "scale": frame["scale"]}
    client.click("VideoPreviewSizeButton")
    fitted = check_player_fit(client, record, "fit-again")
    assert abs(fitted["VideoPreview"]["h"] - compact["VideoPreview"]["h"]) < 2
    client.resize(1065, 752, allow_offscreen=True)
    check_player_fit(client, record, "wide")
    client.shot(out / "video-result-wide.png")
    client.resize(960, 740)

    client.select("VideoSessionPicker", "video-same-title")
    other_bounds = client.req("rects")["bounds"]
    if "VideoVersionActions" in other_bounds:
        errors.append("video result leaked into another same-title history record")
    client.select("VideoSessionPicker", "video-history")
    wait_for_bounds(client, required)
    restored, restored_dimensions = clip_metadata()
    assert restored_dimensions == detail, restored_dimensions
    restored_status = client.req("value", "VideoPreviewMetric")["value"]
    selected_id = client.req("selected", "VideoSessionPicker")["id"]
    sessions = run.get(client.dir / "local-chat" / "data" / "video-sessions.json")["sessions"]
    saved = next(item for item in sessions if item["id"] == "video-history")
    # The fixture starts with a legacy Chinese status. Switching away saves
    # a language-independent completion code; the UI restores localized text.
    if (restored != clip.name or selected_id != saved["id"]
            or Path(saved["lastOutputPath"]) != clip or restored_status != status
            or saved["lastStatus"] != "__local_ai_video_completed__"):
        errors.append("selected video record did not restore its own file and task status")
    check_player_fit(client, record, "restored")
    client.shot(out / "video-result-restored.png")
    client.click("VideoEditDraft")
    edit = wait_for_bounds(client, ("VideoPreview", "VideoVersionActions", "VideoComposerSurface", "VideoPromptInput"))
    assert not run.geometry.intersects(edit["VideoVersionActions"], edit["VideoComposerSurface"])
    assert not run.geometry.intersects(edit["VideoPreview"], edit["VideoComposerSurface"])
    client.click("VideoWatchClip")
    wait_for_bounds(client, required)
    playback = inspect_playback(client)
    if playback.get("naturalVideoWidth") != 640 or playback.get("naturalVideoHeight") != 360:
        errors.append(f"video player did not report the fixture dimensions: {playback}")
    if not playback.get("advanced"):
        errors.append(f"video player position did not advance during private playback: {playback}")
    if abs(playback.get("positionRestoredMilliseconds", 0) - playback.get("positionBeforeMilliseconds", 0)) > 100:
        errors.append(f"video player did not restore its original position: {playback}")
    record["videoResult"] = dict(path=str(clip), name=name, status=status, detail=detail, restoredName=restored,
                                 selectedId=selected_id, restoredStatus=restored_status,
                                 storedStatus=saved["lastStatus"], storedPath=saved["lastOutputPath"],
                                 playback=playback,
                                 preview=bounds["VideoPreview"], summary=bounds["VideoVersionActions"], errors=errors)
    record["errors"].extend("video: " + error for error in errors)


def inspect_playback(client) -> dict:
    """Use the real MediaPlayer and wait for its actual loaded metadata."""
    deadline = time.monotonic() + 5
    last = {}
    while time.monotonic() < deadline:
        last = client.req("playback", "VideoPreview")
        if last.get("naturalVideoWidth") and last.get("naturalVideoHeight"):
            return last
        time.sleep(.1)
    raise AssertionError(f"VideoPreview did not expose loaded media metadata: {last}")


def inspect_directory_selection(client, out: Path, record: dict, root: Path) -> None:
    client.click("HanhuaModeItem")
    selected_dir = root / "汉化目录选择验收"
    selected_dir.mkdir(exist_ok=True)
    client.click("BeginHanhuaStudio")
    selected = run.drive_native_folder_picker(client, selected_dir)
    wait_for_bounds(client, ("HanhuaSourcePath", "HanhuaSourceNameText"))
    value = run.wait_value(client, "HanhuaSourcePath", str(selected_dir))
    client.click("HanhuaPickFolderSurface")
    cancelled = run.drive_native_folder_picker(client)
    after_cancel = run.wait_value(client, "HanhuaSourcePath", value)
    label = client.req("value", "HanhuaSourceNameText").get("value")
    picker = client.info("HanhuaPickFolderSurface")
    client.shot(out / "hanhua-directory-selected.png")
    errors = []
    if selected != "selected" or cancelled != "cancelled" or after_cancel != str(selected_dir):
        errors.append("hanhua directory selection was not retained after native picker cancellation")
    if label != selected_dir.name or "更换" not in (picker.get("accessibleName") or ""):
        errors.append(f"hanhua selected directory action has an unclear label: {label!r}")
    if str(selected_dir) not in (picker.get("accessibleName") or ""):
        errors.append("hanhua selected directory is absent from the accessible action name")
    record["directorySelection"] = dict(path=str(selected_dir), selected=selected, cancelled=cancelled,
                                        label=label, accessibleName=picker.get("accessibleName"), errors=errors)
    record["errors"].extend("hanhua: " + error for error in errors)


def inspect_log_wrap(client, out: Path, record: dict) -> None:
    """The log toggle uses a different native template from a settings switch."""
    client.select("HanhuaSessionPicker", "hanhua-history")
    key = "HanhuaLogWrap"
    wait_for_bounds(client, (key,))
    original = client.toggle_state(key)["isOn"]
    if not original:
        client.toggle(key)
    samples = record["logWrap"] = {}
    for palette in ("pine", "coast", "orbit"):
        client.click("SettingsButton")
        client.click("AppearanceSettingsSectionItem")
        preset = "AppearancePreset" + palette.capitalize()
        reveal_preset(client, preset)
        client.click(preset)
        client.click("CloseSettingsButton")
        wait_for_bounds(client, (key,))
        assert client.toggle_state(key)["isOn"], palette
        active = client.req("interaction-state", key)
        assert active["fill"] == THEME_ACTION_COLORS[palette], (palette, active)
        contrast = _contrast(active["fill"], active["ink"])
        assert contrast >= 4.5, (palette, contrast, active)
        client.toggle(key)
        off = client.req("interaction-state", key)
        assert not client.toggle_state(key)["isOn"] and off["fill"] != active["fill"], off
        client.toggle(key)
        restored = client.req("interaction-state", key)
        assert client.toggle_state(key)["isOn"] and restored["fill"] == active["fill"], restored
        samples[palette] = {"on": active, "off": off, "restored": restored, "contrast": round(contrast, 2)}
    if not original:
        client.toggle(key)
    assert client.toggle_state(key)["isOn"] == original


def inspect(exe: Path, out: Path, record: dict, root: Path) -> None:
    desktop_name = "ThemeQA" + run.uuid.uuid4().hex[:8]
    desktop = run.svc.CreateDesktop(desktop_name, 0, run.con.MAXIMUM_ALLOWED, None)
    clip = prepare_history_with_media(root)
    client = run.Client(exe, root, False, desktop=(desktop_name, desktop))
    appearance = root / "local-chat" / "data" / "appearance.json"
    try:
        client.start()
        client.resize(960, 740)
        client.click("SettingsButton")
        client.click("AppearanceSettingsSectionItem")
        preset_ids = all_preset_ids(client)
        record["expectedPresetIds"] = preset_ids
        for theme_id in preset_ids:
            button_suffix = theme_id[0].upper() + theme_id[1:]
            identifier = "AppearancePreset" + button_suffix
            reveal_preset(client, identifier)
            client.click(identifier)
            selected = run.get(appearance)
            expected = {"PaletteId": theme_id, "ArtworkId": theme_id, "IconId": theme_id}
            actual = {key: selected.get(key) for key in expected}
            if actual != expected:
                record["errors"].append(f"{theme_id}: preset did not keep its paired assets: {actual}")
            client.click("CloseSettingsButton")
            page_snapshot(client, out, record, theme_id)
            client.click("SettingsButton")
            client.click("AppearanceSettingsSectionItem")
        client.click("CloseSettingsButton")
        inspect_video_result(client, out, record, clip)
        inspect_directory_selection(client, out, record, root)
        inspect_log_wrap(client, out, record)
    finally:
        client.stop()
        run.close_desktop(desktop)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--exe", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    receipt = {"status": "RUNNING", "themes": [], "errors": [], "sha256": run.sha(args.exe)}
    run.put(args.out / "receipt.json", receipt)
    try:
        with tempfile.TemporaryDirectory(prefix="localai-theme-sweep-", ignore_cleanup_errors=True) as temp:
            inspect(args.exe, args.out, receipt, run.picker_root(temp))
        if len(receipt["themes"]) != len(receipt.get("expectedPresetIds", ())):
            receipt["errors"].append("theme sweep did not capture every visible preset")
        if receipt["sha256"] != run.sha(args.exe):
            receipt["errors"].append("package changed during theme sweep")
        receipt["status"] = "FAIL" if receipt["errors"] else "PASS"
    except Exception:
        receipt.update(status="FAIL", exception=traceback.format_exc())
    finally:
        run.put(args.out / "receipt.json", receipt)
    return 0 if receipt["status"] == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
