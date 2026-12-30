"""Private-desktop acceptance for per-workspace starter modules.

Actions include a settings draft interleaved with a Home edit. Never start
a model or submit a video/translation job.
"""
from __future__ import annotations

import argparse
import tempfile
import time
import traceback
from pathlib import Path

import landing_continuity
from starter_editing import verify_media_merge
import run
from operations import wait_for_workspace
from settings_paths import select_file
from settings_layout import wait_for_settled_bounds


STARTERS = {
    "chat": ("organize", "polish", "compare"),
    "video": ("video-prompt", "video-frames"),
    "hanhua": ("hanhua-image", "hanhua-single-image"),
}


def until(test, seconds=8):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        result = test()
        if result:
            return result
        time.sleep(.08)
    raise AssertionError(f"Timed out: {test}")


def check(client, out: Path, report: dict, case: str) -> None:
    def fixture(root: Path) -> None:
        # The normal history fixture supplies non-active sessions for the recent
        # strip.  These two files model the old persisted chat catalog variants
        # from the diagnosis: ordinary pre-creative defaults and a fully hidden
        # old catalog.
        landing_continuity._prepare(run, root)
        builtins = ({} if case in ("old", "reordered") else {
            name: {"Removed": True} for name in STARTERS["chat"]
        })
        state = {"Version": 1, "BuiltIns": builtins, "Custom": []}
        if case == "reordered":
            # Hand-checked persisted order: this is deliberately different
            # from STARTERS["chat"] so the probe cannot reconstruct success
            # by filtering the expected id sequence.
            state.update({"CreativeDefaults": True, "Order": ["polish", "organize", "compare"]})
        run.put(root / "local-chat/data/starter-modules.json", state)

    def bounds() -> dict:
        return client.req("rects")["bounds"]

    def visible(identifier: str) -> bool:
        return identifier in bounds()

    def direct_starters(workspace: str) -> list[str]:
        present = bounds()
        coordinates = [(box["x"], item) for item in STARTERS[workspace]
                       if (box := present.get("StarterModule_" + item))]
        return [item for _, item in sorted(coordinates)]

    def select(mode: str) -> None:
        client.click(mode + "ModeItem")
        until(lambda: "StudioHomeCard" in bounds() if mode != "Chat" else "MessageInput" in bounds())

    def cancel_file(starter: str) -> None:
        client.click("StarterModule_" + starter)
        assert run.drive_native_file_picker(client) == "cancelled"
        until(lambda: not any(run.gui.IsWindowVisible(w) and run.gui.GetClassName(w) == "#32770"
                              for w in client.desk.EnumDesktopWindows() if run.gui.IsWindow(w)))
        wait_for_settled_bounds(client, "StudioHomeCard")

    def cancel_folder(starter: str) -> None:
        client.click("StarterModule_" + starter)
        assert run.drive_native_folder_picker(client) == "cancelled"
        until(lambda: not any(run.gui.IsWindowVisible(w) and run.gui.GetClassName(w) == "#32770"
                              for w in client.desk.EnumDesktopWindows() if run.gui.IsWindow(w)))
        wait_for_settled_bounds(client, "StudioHomeCard")

    client.start(fixture)
    wait_for_workspace(client)

    # At desktop width the welcome card owns its equivalent source action.
    # The remaining defaults must stay direct actions, rather than silently
    # surviving only in an overflow menu.
    client.resize(1280, 900, allow_offscreen=True)
    for mode, workspace in (("Chat", "chat"), ("Video", "video"), ("Hanhua", "hanhua")):
        select(mode)
        actual = direct_starters(workspace)
        # ``empty`` preserves an explicit old user removal; it must not revive
        # chat defaults merely because video and Hanhua gained their own rows.
        if case == "empty" and workspace == "chat":
            expected = []
        elif case == "reordered" and workspace == "chat":
            expected = ["polish", "organize", "compare"]
        else:
            expected = list(STARTERS[workspace])
        assert actual == expected, (case, workspace, actual)
        report["wide"][workspace] = actual

    # The old/fresh starter state must not make a small welcome page lose the
    # existing cross-workspace recent entry when the user switches studios.
    client.resize(1000, 570, allow_offscreen=True)
    for mode in ("Video", "Hanhua"):
        select(mode)
        present = bounds()
        assert "RecentChatStrip" in present and "ResumeRecentChat" in present, (case, mode, present.keys())
        report["compactRecents"][mode.lower()] = {
            "strip": present["RecentChatStrip"],
            "resume": client.info("ResumeRecentChat")["accessibleName"],
        }

    client.resize(1280, 900, allow_offscreen=True)
    select("Chat")
    if case == "old":
        assert "compare" in direct_starters("chat")
        assert client.info("StarterModule_compare")["accessibleName"] == "比较方案"
        client.click("StarterModule_compare")
        prompt = client.req("value", "MessageInput")["value"]
        assert prompt.startswith("请简明比较下面的方案。"), prompt
        report["oldCompare"] = prompt[:48]

    select("Video")
    if case == "empty":
        # This variant is the control for geometry and independently persisted
        # removals. The same three modes and picker routes run in the old case.
        client.shot(out / "empty-video.png")
        return
    # The welcome card owns the default one-image route.  The cards keep the
    # distinct text and first-last-frame routes.  Every picker cancellation
    # returns to home without submitting a generation.
    assert "StarterModule_video-image" not in bounds()
    client.click("ImportFirstFrame")
    assert run.drive_native_file_picker(client) == "cancelled"
    wait_for_settled_bounds(client, "StudioHomeCard")
    cancel_file("video-frames")
    assert "StartVideoButton" not in bounds(), "cancelled video source opened a generation editor"
    report["videoPickerCancels"] = ["ImportFirstFrame", "video-frames"]

    # 文生视频 only creates a draft editor.  The generate action is present but
    # remains uninvoked; a cancellation action would prove that a job started.
    client.click("StarterModule_video-prompt")
    until(lambda: "VideoPromptInput" in bounds() and "StartVideoButton" in bounds())
    after_text = bounds()
    assert "StudioHomeCard" not in after_text and "CancelVideoButton" not in after_text
    report["videoTextDraft"] = {
        "editor": "VideoPromptInput" in after_text,
        "generateButton": client.info("StartVideoButton")["enabled"],
    }

    # A new isolated Hanhua session returns to its home, avoiding any accidental
    # continuation from the video editor before exercising all three picker routes.
    select("Hanhua")
    assert "StarterModule_hanhua-game" not in bounds()
    client.click("BeginHanhuaStudio")
    assert run.drive_native_folder_picker(client) == "cancelled"
    wait_for_settled_bounds(client, "StudioHomeCard")
    client.click("HomeImageKind")
    until(lambda: "StarterModule_hanhua-game" in bounds() and "StarterModule_hanhua-image" not in bounds())
    cancel_folder("hanhua-game")
    cancel_file("hanhua-single-image")
    report["hanhuaPickerCancels"] = ["BeginHanhuaStudio", "hanhua-game", "hanhua-single-image"]

    chosen = client.dir / "single-image.png"
    from PIL import Image
    Image.new("RGB", (120, 88), "white").save(chosen)
    client.click("StarterModule_hanhua-single-image")
    select_file(client, chosen)
    until(lambda: "HanhuaPickFolderSurface" in bounds())
    run.wait_value(client, "HanhuaSourcePath", str(chosen))
    selected = client.req("value", "HanhuaSourcePath")["value"]
    assert "HanhuaComposerStartButton" in bounds(), "single image did not open the translation editor"
    report["hanhuaSingleImage"] = {"path": str(chosen), "picker": selected}

    client.shot(out / f"workspace-starters-{case}.png")


def inspect(exe: Path, out: Path, case: str) -> None:
    report = {"status": "FAIL", "case": case, "errors": [], "wide": {}, "compactRecents": {}, "sha": run.sha(exe)}
    with tempfile.TemporaryDirectory(dir=out, prefix=f"localai-starters-{case}-", ignore_cleanup_errors=True) as folder:
        client = run.Client(exe, Path(folder), False, history=True)
        try:
            client.extra_env = {'LOCAL_AI_USER_ROOT': str(Path(folder) / 'test-user')}
            check(client, out, report, case)
            if case == 'empty':
                client.resize('maximize', 0)
                verify_media_merge(client, Path(folder) / 'local-chat/data', report)
            report["status"] = "PASS"
        except Exception:
            report["error"] = traceback.format_exc()[:2400]
            raise
        finally:
            client.stop()
            run.put(out / f"workspace-starters-{case}.json", report)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--exe", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--case", choices=("old", "empty", "reordered", "all"), default="all")
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=False)
    cases = {}
    for selected_case in (("old", "empty", "reordered") if args.case == "all" else (args.case,)):
        inspect(args.exe, args.out, selected_case)
        cases[selected_case] = run.get(args.out / f"workspace-starters-{selected_case}.json")
        assert cases[selected_case]["status"] == "PASS" and not cases[selected_case]["errors"]
    run.put(args.out / "receipt.json", dict(status="PASS", sha=run.sha(args.exe), cases=cases))
