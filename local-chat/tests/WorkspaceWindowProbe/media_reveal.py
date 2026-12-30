"""Prove first-use Explorer selection for generated images, video and Hanhua result actions.

Each case uses an empty private desktop, a previously unopened Chinese-named
folder and a neighbouring file.  The product action is clicked exactly once.
No model, game, translator, or user shell is started.
"""
import argparse
import json
import shutil
import tempfile
import time
import traceback
from pathlib import Path

from PIL import Image

import explorer_probe
import run
from footer_actions import MEDIA_FIXTURE, wait_until
from operations import wait_for_workspace


def _finish(client, before, folder, expected):
    """Inspect and close only the first Explorer window created by this action."""
    try:
        proof = explorer_probe.finish(client, before, folder, expected)
    except explorer_probe.ExplorerError:
        # The regression being checked gets to the requested folder but leaves
        # selection empty.  Keep its failure evidence, then close only a newly
        # created Explorer whose UIA breadcrumbs prove it is this test folder.
        current = explorer_probe.windows(client)
        new = current.keys() - before.keys()
        if len(new) == 1:
            key, = new
            observed = explorer_probe._observe(client, key[0], key[1])
            if observed is not None and "queryError" not in observed:
                observed["errors"] = []
                if explorer_probe.matches(observed, Path(folder).resolve(), None):
                    explorer_probe.win32gui.PostMessage(
                        key[0], explorer_probe.win32con.WM_CLOSE, 0, 0)
        raise
    assert len(proof["selected"]) == 1, proof
    assert proof["itemCount"] >= 2 and proof["selectable"] >= 2, proof
    return proof


def _video(root):
    output = root / "视频结果目录" / "output"
    output.mkdir(parents=True)
    result = output / "history-result.mp4"
    neighbour = output / "another-result.mp4"
    shutil.copyfile(MEDIA_FIXTURE, result)
    shutil.copyfile(MEDIA_FIXTURE, neighbour)
    sessions = run.get(root / "local-chat/data/video-sessions.json")
    item = next(x for x in sessions["sessions"] if x["id"] == "video-history")
    item.update(lastOutputPath=str(result), lastStatus="生成完成 history-result.mp4")
    run.put(root / "local-chat/data/video-sessions.json", sessions)
    profiles = run.get(root / "runtime/video-model-profiles.json")
    profile = profiles["profiles"][0]
    service = profile["Service"]
    service.update(comfyUiRoot=str(output.parent), outputDirectory=str(output))
    run.put(root / "runtime/video-model-profiles.json", profiles)
    return result


def _image(root):
    source = root / "图片来源" / "原稿.png"
    output = root / "图片译图结果"
    source.parent.mkdir(parents=True)
    output.mkdir()
    result = output / source.name
    for file, color in [(source, "red"), (result, "green"), (output / "邻图.png", "blue")]:
        Image.new("RGB", (64, 64), color).save(file)
    now = "2026-12-26T00:00:00+08:00"
    session = dict(id="image-result", title=source.name, sourcePath=str(source), kind="image",
                   engine="localQwen", jobId="image-job", updatedAt=now,
                   resultOutputPath=str(output), resultStatus="succeeded", resultMessage="嵌字完成")
    job = dict(id="image-job", kind="image", engine="localQwen", phase="typeset",
               status="succeeded", source_path=str(source), output_path=str(output),
               done=1, total=1, message="嵌字完成", started_at=now, updated_at=now, finished_at=now)
    run.put(root / "local-chat/data/hanhua-sessions.json",
            dict(version=1, active_id=session["id"], sessions=[session], queue=[]))
    run.put(root / "local-chat/data/hanhua-jobs.json", dict(schema_version=1, jobs=[job]))
    return result


def _game(root, *, with_file=True):
    output = root / "汉化游戏结果"
    output.mkdir()
    if with_file:
        result = output / "点我打开中文版.bat"
        result.write_text("@echo off\r\n", encoding="ascii")
        (output / "说明.txt").write_text("neighbour", encoding="utf-8")
    else:
        result = None
        (output / "说明.txt").write_text("folder only", encoding="utf-8")
    source = root / "游戏来源"
    source.mkdir()
    now = "2026-12-26T00:00:00+08:00"
    session = dict(id="game-result", title="游戏来源", sourcePath=str(source), kind="game",
                   engine="localQwen", jobId="game-job", updatedAt=now,
                   resultOutputPath=str(output), resultStatus="succeeded", resultMessage="汉化完成")
    job = dict(id="game-job", kind="game", engine="localQwen", phase="inject",
               status="succeeded", source_path=str(source), output_path=str(output),
               done=1, total=1, message="汉化完成", game_ready=False,
               started_at=now, updated_at=now, finished_at=now)
    run.put(root / "local-chat/data/hanhua-sessions.json",
            dict(version=1, active_id=session["id"], sessions=[session], queue=[]))
    run.put(root / "local-chat/data/hanhua-jobs.json", dict(schema_version=1, jobs=[job]))
    return output, result


def _generated(client, root):
    from image_generation import FIXTURE, until, pressed

    (root / "generate.py").write_text(FIXTURE, encoding="utf-8")
    (root / "mode.txt").write_text("success")
    Image.new("RGB", (1024, 1024), "#1f8b76").save(root / "sample.png")
    client.extra_env.update(LOCAL_AI_USER_ROOT=str(root / "test-user"), LOCAL_AI_IMAGE_FIXTURE="1")
    client.start()
    wait_for_workspace(client)
    client.resize(1080, 770)
    pressed(client, "ImageDockButton")
    prompt = "一盆绿植"
    client.set_value("ImagePrompt", prompt)
    pressed(client, "ImageSubmit")
    sessions = root / "local-chat/data/image-sessions.json"
    until(lambda: any(x["state"] == "Completed" and x["prompt"] == prompt
                      for x in run.get(sessions)["sessions"]))
    record, = (root / "received.jsonl").read_text(encoding="utf-8").splitlines()
    target = Path(json.loads(record)["output"]).resolve(strict=True)
    assert target.is_relative_to(root / "local-chat/data/generated-images") and target.suffix == ".png"
    Image.new("RGB", (600, 600), "#3999aa").save(target.parent / "相邻 图片.png")
    before = explorer_probe.windows(client)
    assert not before, before
    until(lambda: "ImageOpen" in client.req("rects")["bounds"])
    assert Path(client.info("ImageOpen")["tooltip"]) == target
    pressed(client, "ImageOpen")
    time.sleep(.5)
    choice = client.req("dialog-choice", "secondary")
    assert choice["label"] == "文件位置" and choice["result"] == "Secondary", choice
    return {"folder": str(target.parent), "selected": target.name,
            "opened": _finish(client, before, target.parent, target)}


def _run_case(exe, name):
    with explorer_probe.workspace("localai-media-reveal-") as temporary:
        root = Path(temporary)
        desktop = explorer_probe.export_desktop("LocalAIExport" + run.uuid.uuid4().hex[:8])
        client = run.Client(exe, root, False, history=name != "generated", desktop=desktop)
        try:
            if name == "generated":
                return _generated(client, root)
            prepared = {}
            def configure(path):
                if name == "video":
                    prepared["value"] = _video(path)
                elif name == "image":
                    prepared["value"] = _image(path)
                else:
                    prepared["value"] = _game(path, with_file=name != "folder")
            client.start(configure=configure)
            client.resize(960, 740)
            wait_for_workspace(client)
            client.click("VideoModeItem" if name == "video" else "HanhuaModeItem")
            if name == "video":
                client.select("VideoSessionPicker", "video-history")
                wait_until(client, lambda: client.info("VideoPreviewOpenOutputButton")["enabled"])
                control, expected = "VideoPreviewOpenOutputButton", prepared["value"]
                folder_only = False
            else:
                wait_until(client, lambda: client.info("OpenHanhuaOutputButton")["enabled"])
                if name == "image":
                    control = "OpenHanhuaOutputButton"
                    expected, folder_only = prepared["value"], False
                else:
                    # No game or Unity marker is present. Never invoke a play action.
                    control = "OpenHanhuaOutputButton"
                    assert client.info(control)["accessibleName"] == "打开汉化结果"
                    folder, expected = prepared["value"]
                    folder_only = expected is None
            before = explorer_probe.windows(client)
            assert not before, before
            client.click(control)
            if folder_only:
                opened = explorer_probe.finish(client, before, folder, None)
                assert not opened["selected"] and opened["itemCount"] == 1, opened
                return {"folder": str(folder), "selected": None, "opened": opened}
            return {"folder": str(expected.parent), "selected": expected.name,
                    "opened": _finish(client, before, expected.parent, expected)}
        finally:
            client.stop()
            run.close_desktop(desktop[1])


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--exe", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    cases = ("generated", "video", "image", "game", "folder")
    parser.add_argument("--case", choices=(*cases, "all"), default="all")
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=False)
    requested = cases if args.case == "all" else (args.case,)
    receipt = {"status": "RUNNING", "exe": str(args.exe), "sha256": run.sha(args.exe), "cases": {}}
    try:
        for case in requested:
            receipt["cases"][case] = _run_case(args.exe, case)
        receipt["status"] = "PASS"
    except Exception:
        receipt.update(status="FAIL", error=traceback.format_exc())
        raise
    finally:
        run.put(args.out / "receipt.json", receipt)


if __name__ == "__main__":
    main()
