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
import os
import subprocess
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


def seed_services(root):
    # Disposable loopback-only catalog. The stand-in never opens an endpoint.
    import win32crypt
    row = dict(Version=2, Services=[dict(
        ServiceId=str(i)*32, Revision=str(i+2)*32, ServiceName="Queue " + tag.upper(), Protocol="QwenMt",
        Endpoint=f"http://127.0.0.1:{34200+i}/v1/chat/completions", ApiKey="fixture-only-"+tag,
        Models=[dict(Model="translation-"+tag, ScopeId=tag*32,
                     Options=dict(MaxTokens=None, Temperature=None, Stream=None))]) for i, tag in enumerate("ab", 1)])
    catalog = root / "local-chat/data/hanhua-api.bin"
    catalog.write_bytes(win32crypt.CryptProtectData(json.dumps(row).encode(), None, None, None, None, 5))


def compile_receiver(pack, name):
    worker = pack / (name + ".exe")
    compiler = Path(os.environ["WINDIR"]) / "Microsoft.NET/Framework64/v4.0.30319/csc.exe"
    compiled = subprocess.run([str(compiler), "/nologo", "/target:exe", "/codepage:65001", "/r:System.Web.Extensions.dll",
                               f"/out:{worker}", str(run.HERE / "fixtures/service" / (name + ".cs"))],
                              encoding="mbcs", errors="replace", capture_output=True, timeout=30,
                              creationflags=subprocess.CREATE_NO_WINDOW)
    if compiled.returncode:
        raise RuntimeError(compiled.stdout + compiled.stderr)
    return worker


def prepare(root):
    pack = root / "fake-hanhua-pack"
    tools = pack / "tools"
    tools.mkdir(parents=True)
    # Even when a second job is queued, keep the production choice of
    # script, --output-root, scope, job owner and request limit observable.
    for name in ("one_click_rm.py", "one_click_unity.py"):
        (tools / name).touch()
    worker = compile_receiver(pack, "TranslationFixture")
    (root / "queue-fixture").touch()
    seed_services(root)
    sources = [root / name for name in ("source-a", "source-b", "source-c")]
    for source in sources:
        (source / "data").mkdir(parents=True)
        put(source / "data/System.json", dict(gameTitle="queue fixture"))

    settings = root / "local-chat" / "data" / "settings.json"
    current = run.get(settings)
    current.update({
        "hanhua_pack_root": str(pack),
        "hanhua_python_exe": str(worker),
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


def select_connection(client, tag="a"):
    """Select an existing service on this editor, leaving the saved queue untouched."""
    button = "QuickWorkspaceApi_" + str("ab".index(tag))
    client.click("WorkspaceModelMenu")
    wait_until(lambda: button in client.req("interactive-rects")["bounds"])
    assert client.info(button)["enabled"], (button, "inactive draft cannot switch to a saved service")
    client.click(button)
    wait_until(lambda: client.req("selected", "HanhuaEngine")["id"] == "aliyun")
    wait_until(lambda: button not in client.req("interactive-rects")["bounds"])


def submit_cloud(client, tag="a", *, english=False):
    client.click("HanhuaComposerStartButton")
    wait_until(lambda: client.req("dialog-surface", "count")["count"] == 1)
    wait_until(lambda: "HanhuaApiSend" in client.req("interactive-rects")["bounds"])
    for item in ("translation-" + tag, f"127.0.0.1:{34201+'ab'.index(tag)}", "game files stay local" if english else "游戏文件留在本机"):
        assert client.req("contains", item)["contains"], item
    client.set_value("HanhuaApiRequestLimit", "3")
    wait_until(lambda: client.req("dialog-primary-enabled")["enabled"])
    assert client.req("dialog-choice", "primary")["result"] == "Primary"
    wait_until(lambda: client.req("dialog-surface", "count")["count"] == 0)


def cloud_receipts(root):
    """Only the selected request may cross the process boundary."""
    path = root / "approvals.jsonl"
    entries = [json.loads(line) for line in path.read_text(encoding="utf8").splitlines()] if path.exists() else []
    data = root / "local-chat/data"
    sessions = read_snapshot(data / "hanhua-sessions.json")["sessions"]
    jobs = read_snapshot(data / "hanhua-jobs.json")["jobs"]
    for row in entries:
        owner = next(s for s in sessions if s.get("JobId") == row["job"])
        job = next(j for j in jobs if j["id"] == row["job"])
        assert row["session"] == owner["Id"] and row["scope"] == job["api_scope_id"]
        assert row["limit"] == 3 and Path(job["source_path"]).name == row["source"]
    return [[row["source"], row["scope"][0]] for row in entries]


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
            select_connection(client)
            submit_cloud(client)
            wait_until(lambda: client.info("HanhuaPickFolderSurface")["enabled"] is False)
            # B remains fully editable while A owns the execution slot.
            b_id = select_new_task(client)
            assert client.info("BeginHanhuaStudio")["enabled"], "B home picker disabled while A runs"
            choose_folder(client, b)
            assert client.info("HanhuaPickFolderSurface")["enabled"], "B workbench picker disabled while A runs"
            assert client.info("HanhuaComposerStartButton")["label"] == "加入队列"
            select_connection(client)
            submit_cloud(client)
            wait_until(lambda: client.info("HanhuaComposerStartButton")["label"] == "更新队列")
            sessions = read_snapshot(root / "local-chat" / "data" / "hanhua-sessions.json")
            assert sessions["queue"][0]["SessionId"] == b_id, "B was not persisted as the queue head"

            # The same engine can point to two recipients. Test changing only
            # the saved connection before any other field is modified.
            assert sessions["queue"][0]["ApiScopeId"] == "a" * 32
            select_connection(client, "b")
            def editing_second_service():
                saved = read_snapshot(root / "local-chat" / "data" / "hanhua-sessions.json")
                assert saved["queue"] == sessions["queue"], "a menu choice replaced the original submission"
                return next(item for item in saved["sessions"] if item["Id"] == b_id).get("ApiScopeId") == "b" * 32
            wait_until(editing_second_service)
            notice = client.req("value", "HanhuaStatusDetails")["value"]
            assert all(item in notice for item in ("translation-a", "translation-b", "仍按已提交")), notice
            header = client.req("value", "TextModelSummaryText")["value"]
            assert "translation-a" in header, header
            client.click("WorkspaceModelMenu")
            wait_until(lambda: "QuickWorkspaceApi_Settings" in client.req("interactive-rects")["bounds"])
            client.click("QuickWorkspaceApi_Settings")
            wait_until(lambda: "WorkspaceApiModel" in client.req("interactive-rects")["bounds"])
            assert client.req("selected", "WorkspaceApiSaved")["id"] == "b" * 32
            assert client.req("value", "WorkspaceApiModel")["value"] == "translation-b"
            assert "127.0.0.1:34202/" in client.req("value", "WorkspaceApiAddress")["value"]
            assert client.req("dialog-choice", "cancel")["result"] == "None"
            wait_until(editing_second_service)
            assert "translation-a" in client.req("value", "TextModelSummaryText")["value"]
            receipt["checks"].append("manage and cancel use draft B while the submitted header and queue keep A")
            client.click("HanhuaRestoreQueued")
            wait_until(lambda: "HanhuaRestoreQueued" not in client.req("rects")["bounds"])
            saved = read_snapshot(root / "local-chat" / "data" / "hanhua-sessions.json")
            assert saved["queue"] == sessions["queue"]
            assert next(item for item in saved["sessions"] if item["Id"] == b_id)["ApiScopeId"] == "a" * 32
            receipt["checks"].append("saved service A stays queued while B is a draft; restore returns to A")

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
            select_connection(client)
            submit_cloud(client)
            c_id = select_new_task(client)
            choose_folder(client, c)
            select_connection(client)
            submit_cloud(client)
            (b / "data/System.json").unlink()
            (b / "data").rmdir()
            b.rmdir()
            (root / "queue-release").touch()
            wait_until(lambda: any(job["source_path"] == str(c) and job["status"] in ("running", "succeeded")
                               for job in read_snapshot(root / "local-chat" / "data" / "hanhua-jobs.json")["jobs"]), seconds=12)
            jobs = read_snapshot(root / "local-chat" / "data" / "hanhua-jobs.json")["jobs"]
            assert any(job["source_path"] == str(b) and job["status"] == "failed" for job in jobs), "bad B was swallowed instead of retained"
            assert c_id != bad_id, "fixture sessions collapsed"
            wait_until(lambda: any(job["source_path"] == str(c) and job["status"] == "succeeded"
                                   for job in read_snapshot(root / "local-chat/data/hanhua-jobs.json")["jobs"]))
            receipt["approvals"] = cloud_receipts(root)
            assert receipt["approvals"] == [["source-a", "a"], ["source-c", "a"]]
            receipt["checks"].append("bad queue head becomes a retained failure and does not retry forever")
        except Exception as error:
            receipt["status"] = "FAIL"
            receipt["failure"] = str(error)[:250]
            jobs = root / "local-chat/data/hanhua-jobs.json"
            receipt["jobs"] = [{k: j.get(k) for k in ("id", "status", "phase", "message", "engine", "error")}
                               for j in read_snapshot(jobs)["jobs"]] if jobs.exists() else []
            receipt["process"] = (root / "calls.jsonl").exists()
            put(out / "receipt.json", receipt)
            raise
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
