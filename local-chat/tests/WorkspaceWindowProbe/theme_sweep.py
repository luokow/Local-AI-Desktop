"""Capture the three workspace pages after applying both light and dark presets.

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
from PIL import Image

import run


MEDIA_FIXTURE = run.HERE / "fixtures" / "media" / "neutral-preview.mp4"
MEDIA_FIXTURE_SHA256 = "9D6A67D98DCADB0BBA29A4081B659194DDDB5EE25CF356CF5051C61EC5DE7DAD"
MEDIA_FIXTURE_DIMENSIONS = "640 × 360"
THEME_ACTION_COLORS = {
    "lemon": (105, 67, 9),
    "gilt": (244, 203, 117),
}


def wait_for_bounds(client, required: tuple[str, ...], seconds: float = 5) -> dict:
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        bounds = client.req("rects")["bounds"]
        if all(identifier in bounds for identifier in required):
            return bounds
        time.sleep(.08)
    raise AssertionError(f"Missing expected controls: {required}")


def all_preset_ids(client) -> list[str]:
    bounds = client.req("rects")["bounds"]
    suffixes = sorted(identifier.removeprefix("AppearancePreset")
                      for identifier in bounds if identifier.startswith("AppearancePreset"))
    if not suffixes:
        raise AssertionError("Appearance settings do not expose any preset choices")
    return [suffix[0].lower() + suffix[1:] for suffix in suffixes]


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
    return clip


def page_snapshot(client, out: Path, record: dict, theme_id: str) -> None:
    pages: dict[str, dict] = {}
    for mode, (mode_item, *identifiers) in run.MODES.items():
        client.click(mode_item)
        frame = client.req("rects")
        bounds = frame["bounds"]
        status, primary, composer, footer, action = identifiers
        content_id, action_id = run.COMPOSER_INNER[mode]
        panel = {
            "workspace": bounds.get("WorkspaceLayoutHost"),
            "toolbar": bounds.get("WorkspaceModeToolbar"),
            "status": bounds.get(status),
            "primary": bounds.get(primary),
            "composer": bounds.get(composer),
            "footer": bounds.get(footer),
            "action": bounds.get(action),
            "title": bounds.get("ChapterTitle"),
            "label": bounds.get("SectionLabel"),
            "art": bounds.get("ChapterArtwork"),
            "inner": {
                "content": bounds.get(content_id),
                "action": bounds.get(action_id),
                "tools": bounds.get(run.COMPOSER_TOOLS[mode]),
                "outerScroller": "HanhuaComposerScrollViewer" in bounds if mode == "hanhua" else False,
            },
        }
        if mode == "hanhua":
            panel["directoryPicker"] = {
                "picker": client.info("HanhuaPickFolderSurface"),
                "label": client.req("value", "HanhuaPickFolderLabel").get("value"),
                "start": client.info("HanhuaComposerStartButton"),
            }
        if mode == "video":
            assert client.info("StartVideoModelPageButton")["label"] == "启动模型", "Expected the idle video workspace"
        pages[mode] = panel
        screenshot = out / f"theme-{theme_id}-{mode}.png"
        client.shot(screenshot)
        if theme_id in THEME_ACTION_COLORS and client.info(action_id)["enabled"]:
            action_box = bounds[action_id]
            x, y, w, h = (action_box[k] * frame["scale"] for k in ("x", "y", "w", "h"))
            with Image.open(screenshot) as image:
                action_pixels = image.convert("RGB").crop((round(x), round(y), round(x+w), round(y+h)))
                expected = THEME_ACTION_COLORS[theme_id]
                accent_pixels = sum(n for n, rgb in action_pixels.getcolors(action_pixels.width * action_pixels.height)
                                    if max(abs(value - target) for value, target in zip(rgb, expected)) <= 3)
                assert accent_pixels > action_pixels.width * action_pixels.height * .15, (
                    f"{mode}: {theme_id} action lost its expected fill {expected}")

    state = {"pages": pages}
    errors = run.geometry.state_errors(state)
    errors.extend(run.geometry.composer_errors(pages, common_vertical=True))
    directory = pages["hanhua"]["directoryPicker"]
    picker = directory["picker"]
    if picker.get("control") != "Button" or not picker.get("enabled"):
        errors.append("hanhua directory selection is not an enabled button")
    if "选择" not in (picker.get("accessibleName") or "") or "目录" not in (picker.get("accessibleName") or ""):
        errors.append("hanhua directory button does not identify a directory-selection action")
    if directory["label"] != "选择游戏目录":
        errors.append("hanhua empty directory action does not say which directory to choose")
    if directory["start"].get("enabled"):
        errors.append("hanhua start action is enabled before directory selection")
    record["themes"].append({
        "id": theme_id,
        "window": {"width": frame["width"], "height": frame["height"], "dpi": client.dpi},
        "pages": pages,
        "errors": errors,
    })
    record["errors"].extend(f"{theme_id}: {error}" for error in errors)


def inspect_video_result(client, out: Path, record: dict, clip: Path) -> None:
    client.click("VideoModeItem")
    client.select("VideoSessionPicker", "video-history")
    required = ("VideoPreview", "VideoResultSummary", "VideoResultNameText", "VideoResultDetailText",
                "VideoPreviewOpenOutputButton")
    bounds = wait_for_bounds(client, required)
    name = client.req("value", "VideoResultNameText").get("value")
    detail = client.req("value", "VideoResultDetailText").get("value")
    status = client.req("value", "VideoJobStatus").get("value")
    open_action = client.info("VideoPreviewOpenOutputButton")
    errors = []
    if name != clip.name:
        errors.append(f"video result name does not match selected record: {name!r}")
    if "生成完成" not in status or clip.name not in status:
        errors.append(f"video status does not belong to the seeded completed result: {status!r}")
    if detail != MEDIA_FIXTURE_DIMENSIONS:
        errors.append(f"video result does not report the fixture's exact dimensions: {detail!r}")
    if not open_action.get("enabled"):
        errors.append("video result has no enabled file-location action")
    if not run.contains(bounds["VideoPreviewSurface"], bounds["VideoPreview"]):
        errors.append("video preview is outside its content surface")
    if run.geometry.intersects(bounds["VideoPreview"], bounds["VideoResultSummary"]):
        errors.append("video result summary overlays the playable preview")
    if bounds["VideoResultSummary"]["y"] < run.bottom(bounds["VideoPreviewSurface"]) + 6:
        errors.append("video result summary did not move into its separate row")
    if run.bottom(bounds["VideoResultSummary"]) > bounds["VideoComposerSurface"]["y"] + 1:
        errors.append("video result summary overlaps the input card")
    client.shot(out / "video-result-history.png")

    client.select("VideoSessionPicker", "video-same-title")
    other_bounds = client.req("rects")["bounds"]
    if "VideoResultSummary" in other_bounds:
        errors.append("video result leaked into another same-title history record")
    client.select("VideoSessionPicker", "video-history")
    wait_for_bounds(client, required)
    restored = client.req("value", "VideoResultNameText").get("value")
    restored_status = client.req("value", "VideoJobStatus").get("value")
    selected_id = client.req("selected", "VideoSessionPicker")["id"]
    sessions = run.get(client.dir / "local-chat" / "data" / "video-sessions.json")["sessions"]
    saved = next(item for item in sessions if item["id"] == "video-history")
    # The fixture starts with a legacy Chinese status. Switching away saves
    # a language-independent completion code; the UI restores localized text.
    if (restored != clip.name or selected_id != saved["id"]
            or Path(saved["lastOutputPath"]) != clip or restored_status != status
            or saved["lastStatus"] != "__local_ai_video_completed__"):
        errors.append("selected video record did not restore its own file and task status")
    client.shot(out / "video-result-restored.png")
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
                                 preview=bounds["VideoPreview"], summary=bounds["VideoResultSummary"], errors=errors)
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
    client.click("HanhuaPickFolderSurface")
    selected = run.drive_native_folder_picker(client, selected_dir)
    wait_for_bounds(client, ("HanhuaSourcePath", "HanhuaPickFolderLabel"))
    value = run.wait_value(client, "HanhuaSourcePath", str(selected_dir))
    client.click("HanhuaPickFolderSurface")
    cancelled = run.drive_native_folder_picker(client)
    after_cancel = run.wait_value(client, "HanhuaSourcePath", value)
    label = client.req("value", "HanhuaPickFolderLabel").get("value")
    picker = client.info("HanhuaPickFolderSurface")
    client.shot(out / "hanhua-directory-selected.png")
    errors = []
    if selected != "selected" or cancelled != "cancelled" or after_cancel != str(selected_dir):
        errors.append("hanhua directory selection was not retained after native picker cancellation")
    if label != "更换游戏目录":
        errors.append(f"hanhua selected directory action has an unclear label: {label!r}")
    if str(selected_dir) not in (picker.get("accessibleName") or ""):
        errors.append("hanhua selected directory is absent from the accessible action name")
    record["directorySelection"] = dict(path=str(selected_dir), selected=selected, cancelled=cancelled,
                                        label=label, accessibleName=picker.get("accessibleName"), errors=errors)
    record["errors"].extend("hanhua: " + error for error in errors)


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
            client.click("AppearancePreset" + button_suffix)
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
    finally:
        client.stop()
        desktop.CloseDesktop()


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
