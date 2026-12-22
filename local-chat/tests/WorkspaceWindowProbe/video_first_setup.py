"""Exercise the first-video configuration journey on an isolated desktop.

The candidate path deliberately uses a tiny ComfyUI-shaped fixture. Its
``main.py`` exits immediately, so this is a persistence/retry check only: it
does not download weights or claim a generated video.
"""

import argparse
import tempfile
import time
import traceback
import venv
from pathlib import Path

import run
from footer_actions import wait_until
from operations import wait_for_workspace


PROMPT = "雨后石阶，缓慢推进镜头。"


def configure_missing_video_root(root):
    profiles_path = root / "runtime" / "video-model-profiles.json"
    profiles = run.get(profiles_path)
    profiles["profiles"][0]["Service"]["comfyUiRoot"] = str(root / "missing-ComfyUI")
    profiles["profiles"][0]["Service"]["outputDirectory"] = str(root / "missing-ComfyUI" / "output")
    run.put(profiles_path, profiles)

    invalid = root / "not-a-comfyui-root"
    invalid.mkdir()
    fixture = root / "minimal-ComfyUI"
    # Use a real venv rather than copying python.exe.  A copied launcher lacks
    # the DLL layout required to prove that the configured main.py was invoked.
    venv.EnvBuilder(with_pip=False).create(fixture / ".venv")
    marker = fixture / "main-ran.txt"
    assert not marker.exists()
    (fixture / "main.py").write_text(
        "from pathlib import Path\n"
        "Path(__file__).with_name('main-ran.txt').write_text('ran', encoding='utf-8')\n"
        "raise SystemExit(9)\n",
        encoding="utf-8")
    return invalid, fixture


def wait_for_failure(client, seconds=18, after=None):
    deadline = time.monotonic() + seconds
    value = ""
    while time.monotonic() < deadline:
        value = client.req("value", "VideoJobStatus")["value"]
        if ("失败" in value or "failed" in value.lower()) and value != after:
            return value
        time.sleep(.15)
    raise TimeoutError(f"Video start did not fail within the test window: {value}")


def profile_roots(root):
    return [profile["Service"]["comfyUiRoot"] for profile in run.get(root / "runtime" / "video-model-profiles.json")["profiles"]]


def selected_profile_id(root):
    settings = run.get(root / "local-chat" / "data" / "settings.json")
    return settings.get("selected_video_profile_id") or settings.get("SelectedVideoProfileId")


def wait_for_visible(client, identifier):
    return wait_until(client, lambda: identifier in client.req("rects")["bounds"])


def choose_folder(client, folder=None):
    client.click("VideoImportButton")
    result = run.drive_native_folder_picker(client, folder)
    # The picker returns before the async import handler has updated the
    # profile store.  Its disabled operation button is the UI's own completion
    # signal, avoiding a timing assumption about disk writes.
    wait_until(client, lambda: client.info("VideoImportButton")["enabled"])
    return result


def candidate_journey(client, root, invalid, fixture, report):
    assert "ConfigureVideoModelButton" in client.req("rects")["bounds"], "missing layout gave no configuration action"
    client.click("ConfigureVideoModelButton")
    wait_for_visible(client, "VideoImportButton")
    report["setupPage"] = client.req("settings-layout")["selectedTab"]
    wait_until(client, lambda: client.req("focused")["id"] == "VideoImportButton", seconds=8)
    report["focusedControl"] = client.req("focused")["id"]
    assert report["setupPage"] == "VideoSettingsSectionItem", report["setupPage"]
    assert report["focusedControl"] == "VideoImportButton", report["focusedControl"]

    initial_roots = profile_roots(root)
    report["cancelPicker"] = choose_folder(client)
    assert report["cancelPicker"] == "cancelled"
    wait_until(client, lambda: profile_roots(root) == initial_roots)

    report["invalidPicker"] = choose_folder(client, invalid)
    assert report["invalidPicker"] == "selected"
    wait_until(client, lambda: profile_roots(root) == initial_roots)

    report["fixturePicker"] = choose_folder(client, fixture)
    assert report["fixturePicker"] == "selected"
    assert profile_roots(root) == initial_roots, "choosing a folder must not replace the running profile before Save"
    client.click("HeaderSaveSettingsButton")
    imported_id = wait_until(client, lambda: (selected_profile_id(root) not in {None, "minimax-h3"}) and selected_profile_id(root))
    wait_until(client, lambda: str(fixture) in profile_roots(root))
    report["importedProfileId"] = imported_id
    report["savedComfyUiRoot"] = str(fixture)
    assert imported_id != "minimax-h3", "folder import did not select its saved profile"

    wait_until(client, lambda: "CloseSettingsButton" not in client.req("rects")["bounds"])
    wait_for_visible(client, "VideoPromptInput")
    report["restoredPrompt"] = client.req("value", "VideoPromptInput")["value"]
    assert report["restoredPrompt"] == PROMPT

    # The fixture has the exact production launch layout but intentionally exits.
    # This proves that Retry uses the saved folder and retained draft without
    # claiming successful model inference.
    # After an environment error, use the page's recovery action.  This also
    # preserves the failed session rather than creating a second submission.
    retry = "RetryVideoButton" in client.req("rects")["bounds"]
    report["retryControl"] = "RetryVideoButton" if retry else "StartVideoButton"
    previous_failure = client.req("value", "VideoJobStatus")["value"]
    client.click("RetryVideoButton" if retry else "StartVideoButton")
    marker = fixture / "main-ran.txt"
    try:
        wait_until(client, marker.exists, seconds=12)
    except AssertionError as error:
        report["retryStatusWithoutMarker"] = client.req("value", "VideoJobStatus")["value"]
        raise AssertionError(f"configured ComfyUI main.py was not invoked: {report['retryStatusWithoutMarker']}") from error
    report["simulatedMainRan"] = marker.read_text(encoding="utf-8")
    assert report["simulatedMainRan"] == "ran"
    report["simulatedServiceFailure"] = wait_for_failure(client, after=previous_failure)
    assert "ConfigureVideoModelButton" not in client.req("rects")["bounds"], (
        "a runnable-layout service failure incorrectly redirected to model import")


def inspect(exe, out, baseline):
    name = "LocalAIVideoFirst" + run.uuid.uuid4().hex[:8]
    desktop = (name, run.svc.CreateDesktop(name, 0, run.con.MAXIMUM_ALLOWED, None))
    report = {"status": "FAIL", "executable": str(exe), "mode": "baseline" if baseline else "candidate"}
    with tempfile.TemporaryDirectory(prefix="localai-video-first-", ignore_cleanup_errors=True) as temp:
        root = run.picker_root(temp)
        client = run.Client(exe, root, False, desktop=desktop)
        try:
            fixtures = {}
            client.start(configure=lambda config_root: fixtures.update(zip(("invalid", "fixture"), configure_missing_video_root(config_root))))
            wait_for_workspace(client)
            client.resize(1100, 800)
            client.click("VideoModeItem")
            from overlay_theme import enter_video_studio
            enter_video_studio(client)
            client.set_value("VideoPromptInput", PROMPT)
            client.click("StartVideoButton")
            report["missingInstallationFailure"] = wait_for_failure(client)
            has_setup = "ConfigureVideoModelButton" in client.req("rects")["bounds"]
            report["hasSetupActionOnVideoPage"] = has_setup
            if baseline:
                assert not has_setup, "baseline unexpectedly contains the candidate setup action"
            else:
                candidate_journey(client, root, fixtures["invalid"], fixtures["fixture"], report)
            report["status"] = "PASS"
        except Exception as error:
            report["error"] = str(error)
            report["trace"] = traceback.format_exc()
            try:
                report["lastVideoStatus"] = client.req("value", "VideoJobStatus")["value"]
                report["lastFocusedControl"] = client.req("focused")["id"]
            except Exception:
                pass
            raise
        finally:
            client.stop()
            desktop[1].CloseDesktop()
            run.put(out / "receipt.json", report)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--exe", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--baseline", action="store_true", help="Assert the published build lacks the candidate route.")
    options = parser.parse_args()
    options.out.mkdir(parents=True, exist_ok=True)
    try:
        inspect(options.exe, options.out, options.baseline)
    except Exception:
        raise
