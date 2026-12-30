"""Private-desktop acceptance for the Hanhua queue.

This probe deliberately uses the shipped HanhuaPanel controls and a private
fixture tool pack.  It never touches an installed tool pack or user data.
Run it only after building the probe hook, for example:

  python hanhua_queue.py --exe <.../QwenLocalChat.WinUI.exe> --out <empty-dir>

The fake game runner holds A long enough to prepare B and C, then emits the
same JSONL terminal receipt expected from the normal Hanhua runner.
"""

import argparse
import json
import shutil
import sys
import tempfile
import time
from pathlib import Path

import run
from operations import wait_for_workspace


def put(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")


def read_snapshot(path, seconds=2):
    """When Windows locks a queue file during replacement, retry only the read."""
    deadline = time.monotonic() + seconds
    while True:
        try:
            return run.get(path)
        except PermissionError as error:
            if not run.retryable_reply_lock(error) or time.monotonic() >= deadline:
                raise
            time.sleep(.035)


def wait_until(predicate, seconds=8):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if predicate():
            return
        time.sleep(.08)
    raise AssertionError("Timed out waiting for Hanhua queue state")


def choose_folder(client, folder):
    bounds = client.req("rects")["bounds"]
    picker = "BeginHanhuaStudio" if "StudioHomeCard" in bounds else "HanhuaPickFolderSurface"
    assert client.info(picker)["enabled"], f"Disabled picker: {picker}"
    client.click(picker)
    assert run.drive_native_folder_picker(client, folder) == "selected"
    run.wait_value(client, "HanhuaSourcePath", str(folder))


def prepare(root):
    pack = root / "fake-hanhua-pack"
    tools = pack / "tools"
    tools.mkdir(parents=True)
    # The panel validates both names for every Hanhua mode.  The test exercises
    # a non-Unity game, so only one_click_rm.py is executed.
    runner = """import json, time
from pathlib import Path
print(json.dumps({'type':'progress','phase':'translate','done':1,'total':2,'message':'fixture running'}), flush=True)
release = Path(__file__).resolve().parents[2] / "queue-release"
for _ in range(900):
    if release.exists(): break
    time.sleep(.1)
print(json.dumps({'type':'done','phase':'inject','done':2,'total':2,'message':'fixture done','output':'ok'}), flush=True)
"""
    (tools / "one_click_rm.py").write_text(runner, encoding="utf-8")
    (tools / "one_click_unity.py").write_text("", encoding="utf-8")
    sources = [root / name for name in ("source-a", "source-b", "source-c")]
    for source in sources:
        source.mkdir()

    settings = root / "local-chat" / "data" / "settings.json"
    current = run.get(settings)
    current.update({
        "hanhua_pack_root": str(pack),
        "hanhua_python_exe": sys.executable,
        "hanhua_engine": "aliyun",
    })
    put(settings, current)
    # This session has no job-store entry: it models a completed result that
    # fell outside the bounded job history before a later app restart.
    old_output = root / "old-result"
    old_output.mkdir()
    put(root / "local-chat" / "data" / "hanhua-sessions.json", {
        "version": 1,
        "active_id": "old-result",
        "sessions": [{
            "id": "old-result", "title": "较早任务", "sourcePath": str(sources[0]),
            "kind": "game", "engine": "aliyun", "jobId": "pruned-job",
            "updatedAt": "2026-12-07T00:00:00+08:00",
            "resultOutputPath": str(old_output), "resultStatus": "succeeded",
            "resultMessage": "较早任务已经完成。",
        }],
        "queue": [],
    })
    return sources


def select_new_task(client):
    client.click("NewSessionButton")
    return client.req("selected", "HanhuaSessionPicker")["id"]


def run_queue_probe(exe, out):
    out.mkdir(parents=True, exist_ok=True)
    receipt = {"status": "RUNNING", "checks": []}
    put(out / "receipt.json", receipt)
    with tempfile.TemporaryDirectory(prefix="localai-hanhua-queue-", ignore_cleanup_errors=True) as temporary:
        root = run.picker_root(temporary)
        client = run.Client(exe, root, False)
        try:
            client.start(configure=prepare)
            client.resize(960, 740)
            wait_for_workspace(client)
            client.click("HanhuaModeItem")
            a, b, c = [root / name for name in ("source-a", "source-b", "source-c")]
            assert client.info("OpenHanhuaOutputButton")["enabled"], (
                "a saved old result lost its open-result entry after job history pruning")
            receipt["checks"].append("old session result remains openable after restart without its job record")

            # Start A through the normal folder-picker and primary-action path.
            client.click("NewSessionButton")
            choose_folder(client, a)
            client.click("HanhuaComposerStartButton")
            wait_until(lambda: client.info("HanhuaPickFolderSurface")["enabled"] is False)
            # B remains fully editable while A owns the execution slot.
            b_id = select_new_task(client)
            assert client.info("BeginHanhuaStudio")["enabled"], "B home picker disabled while A runs"
            choose_folder(client, b)
            assert client.info("HanhuaPickFolderSurface")["enabled"], "B workbench picker disabled while A runs"
            assert client.info("HanhuaComposerStartButton")["label"] == "加入队列"
            client.click("HanhuaComposerStartButton")
            assert client.info("HanhuaComposerStartButton")["label"] == "更新队列"
            sessions = read_snapshot(root / "local-chat" / "data" / "hanhua-sessions.json")
            assert sessions["queue"][0]["SessionId"] == b_id, "B was not persisted as the queue head"

            # Updating B leaves its FIFO place intact; cancelling B must leave
            # A's running record alone and preserve B's draft folder in sessions.
            client.select("HanhuaEngine", "local")
            client.click("HanhuaComposerStartButton")
            updated = read_snapshot(root / "local-chat" / "data" / "hanhua-sessions.json")
            assert updated["queue"][0]["Engine"] == "localQwen", "queue update did not save B's changed engine"
            client.click("CancelHanhuaButton")
            jobs = read_snapshot(root / "local-chat" / "data" / "hanhua-jobs.json")["jobs"]
            assert any(job["status"] == "running" and job["source_path"] == str(a) for job in jobs), "cancelling B cancelled A"
            cancelled = read_snapshot(root / "local-chat" / "data" / "hanhua-sessions.json")
            b_session = next(item for item in cancelled["sessions"] if item["Id"] == b_id)
            assert b_session["SourcePath"] == str(b), "cancelling B lost its draft source"
            receipt["checks"].append("A runs while B is editable; B update/cancel is isolated")

            # A bad B is retained as a failed task and C still receives a turn;
            # this catches both silent dequeue loss and endless head retries.
            bad_id = select_new_task(client)
            choose_folder(client, b)
            client.click("HanhuaComposerStartButton")
            c_id = select_new_task(client)
            choose_folder(client, c)
            client.click("HanhuaComposerStartButton")
            shutil.rmtree(b)
            (root / "queue-release").touch()
            wait_until(lambda: any(job["source_path"] == str(c) and job["status"] in ("running", "succeeded")
                               for job in read_snapshot(root / "local-chat" / "data" / "hanhua-jobs.json")["jobs"]), seconds=12)
            jobs = read_snapshot(root / "local-chat" / "data" / "hanhua-jobs.json")["jobs"]
            assert any(job["source_path"] == str(b) and job["status"] == "failed" for job in jobs), "bad B was swallowed instead of retained"
            assert c_id != bad_id, "fixture sessions collapsed"
            receipt["checks"].append("bad queue head becomes a retained failure and does not retry forever")
        finally:
            (root / "queue-release").touch()
            client.stop()
    receipt["status"] = "PASS"
    put(out / "receipt.json", receipt)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--exe", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    run_queue_probe(args.exe, args.out)


if __name__ == "__main__":
    main()
