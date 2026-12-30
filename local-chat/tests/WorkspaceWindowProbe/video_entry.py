"""Observe entering a saved clip as well as the settled player. Private data only."""
from pathlib import Path
import tempfile

import run


def check_entry(samples):
    if not samples or not any(row["phase"] == "render" for row in samples):
        return ["No video frames were observed"]
    errors = []
    for state in ("editor", "landing"):
        if any(row[state] for row in samples):
            errors.append(f"{state} appeared before or over a saved clip")
    if any(row["play"] and not row["clip"] for row in samples):
        errors.append("Playback was offered before a clip was ready")
    final = samples[-1]
    if not final["draft"] or not final["clip"] or final["loading"]:
        errors.append("Opening the saved clip did not end in Watch mode")
    return errors


def check(exe: Path, out: Path, desktop=None):
    from theme_sweep import prepare_history_with_media, wait_for_bounds
    from window_layout import normal_close

    out.mkdir(parents=True, exist_ok=False)
    receipt = {"status": "RUNNING", "sha256": run.sha(exe), "errors": [], "entries": {}}
    with tempfile.TemporaryDirectory(prefix="localai-clip-entry-", ignore_cleanup_errors=True) as folder:
        home = Path(folder)
        client = run.Client(exe, home, False, desktop=desktop)
        client.extra_env["LOCAL_AI_USER_ROOT"] = str(home / "test-user")
        store = home / "local-chat" / "data" / "video-sessions.json"

        def seed(root):
            prepare_history_with_media(root)
            history = run.get(store)
            history["activeId"] = "video-history"
            missing = next(s for s in history["sessions"] if s["id"] == "video-same-title")
            missing.update(lastOutputPath=str(home / "missing.mp4"), lastStatus="生成完成")
            run.put(store, history)

        def enter(label, action):
            client.req("video-entry-trace", "start", "video-history")
            try:
                action()
                wait_for_bounds(client, ("VideoEditDraft", "VideoPreview"), seconds=12)
            finally:
                trace = client.req("video-entry-trace", "stop")
                receipt["entries"][label] = trace
            receipt["errors"].extend(label + ": " + e for e in check_entry(trace["samples"]))

        try:
            client.start(configure=seed)
            wait_for_bounds(client, ("ChatModeItem", "VideoModeItem"), seconds=12)
            client.resize(1040, 740)
            enter("cold", lambda: client.click("VideoModeItem"))
            client.click("VideoEditDraft")
            wait_for_bounds(client, ("VideoPromptInput", "VideoWatchClip"))
            draft = "从历史进入后编辑的描述仍在"
            client.set_value("VideoPromptInput", draft)
            client.click("ChatModeItem")
            client.click("VideoModeItem")
            wait_for_bounds(client, ("VideoPromptInput", "VideoWatchClip"))
            receipt["editorReturn"] = client.req("value", "VideoPromptInput")["value"] == draft
            client.select("VideoSessionPicker", "video-same-title")
            bounds = wait_for_bounds(client, ("VideoPromptInput", "VideoComposerSurface"))
            receipt["missing"] = not {"VideoEditDraft", "VideoWatchClip", "VideoPreview", "VideoOpeningHint"} & bounds.keys()
            client.resize(740, 720)
            enter("history", lambda: client.select("VideoSessionPicker", "video-history"))
            normal_close(client)
            saved = next(s for s in run.get(store)["sessions"] if s["id"] == "video-history")
            receipt["retained"] = saved["draftPrompt"] == draft
            for key in ("editorReturn", "missing", "retained"):
                if not receipt[key]:
                    receipt["errors"].append(key + " control failed")
            if receipt["sha256"] != run.sha(exe):
                receipt["errors"].append("Program changed while checking video")
        finally:
            diagnostics = home / "initialization-exceptions.jsonl"
            if diagnostics.is_file():
                (out / diagnostics.name).write_bytes(diagnostics.read_bytes())
            if client.process or (desktop is None and int(client.desk)):
                client.stop()
            receipt["status"] = "PASS" if not receipt["errors"] and "retained" in receipt else "FAIL"
            run.put(out / "receipt.json", receipt)
    return receipt
