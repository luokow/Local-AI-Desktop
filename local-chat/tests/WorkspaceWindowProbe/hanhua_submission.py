"""Drive the translation queue with real WinUI controls, private data and loopback fixtures."""
import argparse
import json
import tempfile
import time
from pathlib import Path

import hanhua_queue as queue
import operations
import run


RUNNER = r'''import json, os, sys, time
from pathlib import Path
root = Path(__file__).resolve().parents[2]
source = next(Path(s).name for s in sys.argv[1:] if Path(s).is_dir())
def event(name):
    with (root / "events.jsonl").open("a", encoding="utf-8") as out:
        out.write(name + "\n")
with (root / "calls.jsonl").open("a", encoding="utf-8") as out:
    out.write(json.dumps([source, "--local" in sys.argv, os.getenv("HANHUA_GLOSSARY", "")]) + "\n")
if source == "source-b" and (root / "handoff-case").exists():
    jobs = json.loads((root / "local-chat/data/hanhua-jobs.json").read_text(encoding="utf-8-sig"))["jobs"]
    event("A at B start: " + next(j["status"] for j in jobs if Path(j["source_path"]).name == "source-a"))
event("start " + source)
print(json.dumps(dict(type="progress", phase="translate", done=1, total=2, message="fixture running")), flush=True)
if source == "source-a" and (root / "handoff-case").exists():
    for _ in range(900):
        if (root / "second-progress").exists(): break
        time.sleep(.1)
    event("second-progress source-a")
    print(json.dumps(dict(type="progress", phase="translate", done=1, total=3, message="source-a second progress")), flush=True)
if source == "source-a":
    for _ in range(900):
        if (root / "release").exists(): break
        time.sleep(.1)
if source == "source-b" and (root / "handoff-case").exists():
    for _ in range(900):
        if (root / "release-b").exists(): break
        time.sleep(.1)
print(json.dumps(dict(type="done", phase="inject", done=2, total=2, message="fixture done", output="ok")), flush=True)
'''


def configure(root, mode):
    queue.prepare(root)
    operations.prepare_services(root)
    if mode in ("kind", "reverse"):
        run.put(root / "local-chat/data/appearance.json", dict(PaletteId="folio", ArtworkId="folio"))
    (root / "fake-hanhua-pack/tools/one_click_rm.py").write_text(RUNNER, encoding="utf-8")


def toggle_terms(c):
    bounds = c.req("rects")["bounds"]
    if "HanhuaGlossaryText" in bounds:
        c.click("HanhuaGlossaryClose")
        queue.wait_until(lambda: "HanhuaGlossaryText" not in c.req("rects")["bounds"])
    else:
        if "HanhuaMoreButton" in bounds:
            c.click("HanhuaMoreButton")
            c.click("HanhuaMoreGlossaryItem")
        elif "HanhuaComposerMoreButton" in bounds:
            c.click("HanhuaComposerMoreButton")
            c.click("HanhuaComposerGlossaryMenuItem")
        else:
            c.click("HanhuaGlossaryQuickButton")
        queue.wait_until(lambda: "HanhuaGlossaryText" in c.req("rects")["bounds"])


def terms(c, text):
    toggle_terms(c)
    c.set_value("HanhuaGlossaryText", text)
    run.wait_value(c, "HanhuaGlossaryText", text)
    toggle_terms(c)


def running_cancel(exe, out):
    """Cancel a running A while B is the edited queued task.

    B's fixture holds after A has been persisted as cancelled. This exposes
    handoff order and cross-session UI state that a terminal-only check misses.
    """
    out.mkdir(parents=True, exist_ok=True)
    report = {"case": "running_cancel", "status": "failed"}
    with tempfile.TemporaryDirectory(prefix="hanhua-running-cancel-", ignore_cleanup_errors=True) as name:
        root = run.picker_root(name)
        data = root / "local-chat/data"
        calls = root / "calls.jsonl"
        events = root / "events.jsonl"

        def sessions():
            return queue.read_snapshot(data / "hanhua-sessions.json")

        def jobs():
            return queue.read_snapshot(data / "hanhua-jobs.json")["jobs"]

        def event_lines():
            return events.read_text(encoding="utf-8").splitlines() if events.exists() else []

        client = run.Client(exe, root, False)
        try:
            def prepare(folder):
                configure(folder, "running_cancel")
                (folder / "handoff-case").touch()

            client.start(configure=prepare)
            operations.wait_for_workspace(client)
            client.resize(960, 740)
            client.click("HanhuaModeItem")

            a = queue.select_new_task(client)
            queue.choose_folder(client, root / "source-a")
            client.click("HanhuaComposerStartButton")
            queue.wait_until(lambda: "start source-a" in event_lines())

            b = queue.select_new_task(client)
            queue.choose_folder(client, root / "source-b")
            client.select("HanhuaEngine", "local")
            terms(client, "港町 = 潮音港")
            client.click("HanhuaComposerStartButton")
            queued = sessions()
            assert len(queued["queue"]) == 1, queued
            queued_item = queued["queue"][0]
            assert queued_item["SessionId"] == b and queued_item["SourcePath"] == str(root / "source-b"), queued_item
            assert queued_item["Engine"] == "localQwen" and queued_item["Glossary"] == "港町 = 潮音港", queued_item
            assert client.info("HanhuaComposerStartButton")["label"] == "更新队列"

            # A's late progress must never take over B, which remains selected.
            (root / "second-progress").touch()
            queue.wait_until(lambda: "second-progress source-a" in event_lines())
            before_cancel = {
                "selected": client.req("selected", "HanhuaSessionPicker")["id"],
                "source": client.req("value", "HanhuaSourcePath")["value"],
                "engine": client.req("selected", "HanhuaEngine")["id"],
                "button": client.info("HanhuaComposerStartButton")["label"],
                "status": client.req("value", "HanhuaJobStatus")["value"],
                "queue": sessions()["queue"],
            }
            assert before_cancel["selected"] == b and before_cancel["source"] == str(root / "source-b"), before_cancel
            assert before_cancel["engine"] == "local" and before_cancel["button"] == "更新队列", before_cancel
            assert "source-a" not in before_cancel["status"] and before_cancel["queue"] == queued["queue"], before_cancel
            toggle_terms(client)
            run.wait_value(client, "HanhuaGlossaryText", "港町 = 潮音港")
            toggle_terms(client)
            report["duringAProgress"] = before_cancel

            client.select("HanhuaSessionPicker", a)
            client.click("CancelHanhuaButton")
            immediate = next(job for job in jobs() if job["source_path"] == str(root / "source-a"))
            report["immediateAStatus"] = immediate["status"]
            assert immediate["status"] in ("cancelling", "cancelled"), immediate

            # B's runner waits. Seeing it running only after A is recorded as
            # cancelled proves the queue handoff is ordered before terminal UI.
            def ordered_handoff():
                state = {job["source_path"]: job["status"] for job in jobs()}
                return state.get(str(root / "source-a")) == "cancelled" and state.get(str(root / "source-b")) == "running"
            queue.wait_until(ordered_handoff, seconds=16)
            client.select("HanhuaSessionPicker", b)
            queue.wait_until(lambda: "HanhuaJobPhase" in client.req("rects")["bounds"])
            after_handoff = {
                "selected": client.req("selected", "HanhuaSessionPicker")["id"],
                "source": client.req("value", "HanhuaSourcePath")["value"],
                "engine": client.req("selected", "HanhuaEngine")["id"],
                "status": client.req("value", "HanhuaJobPhase")["value"],
            }
            assert after_handoff["selected"] == b and after_handoff["source"] == str(root / "source-b"), after_handoff
            assert after_handoff["engine"] == "local" and "source-a" not in after_handoff["status"], after_handoff
            report["afterHandoff"] = after_handoff

            (root / "release-b").touch()
            queue.wait_until(lambda: all(job["status"] not in ("running", "queued", "cancelling") for job in jobs()), seconds=16)
            report["calls"] = [json.loads(line) for line in calls.read_text(encoding="utf-8").splitlines()]
            report["events"] = event_lines()
            report["jobs"] = [[Path(job["source_path"]).name, job["status"]] for job in jobs()]
            assert [row[0] for row in report["calls"]] == ["source-a", "source-b"], report
            assert report["events"] == ["start source-a", "second-progress source-a", "A at B start: cancelled", "start source-b"], report
            assert sorted(report["jobs"]) == [["source-a", "cancelled"], ["source-b", "succeeded"]], report
            assert not sessions()["queue"], sessions()

            client.stop()
            client = run.Client(exe, root, False)
            client.start(preserve_settings=True)
            operations.wait_for_workspace(client)
            client.click("HanhuaModeItem")
            reopened = sessions()
            report["reopened"] = {"queue": reopened["queue"],
                                  "jobs": [[Path(job["source_path"]).name, job["status"]] for job in jobs()]}
            assert not reopened["queue"] and report["reopened"]["jobs"] == report["jobs"], report
            client.select("HanhuaSessionPicker", b)
            run.wait_value(client, "HanhuaSourcePath", str(root / "source-b"))
            report["status"] = "PASS"
        finally:
            (root / "release").touch()
            (root / "release-b").touch()
            (root / "enable-model-fixture").unlink(missing_ok=True)
            client.stop()
            run.put(out / "receipt.json", report)


def exercise(exe, out, mode):
    out.mkdir(parents=True, exist_ok=True)
    report = {"case": mode, "status": "failed"}
    with tempfile.TemporaryDirectory(prefix="hanhua-submit-", ignore_cleanup_errors=True) as name:
        root = run.picker_root(name)
        data = root / "local-chat/data"
        calls = root / "calls.jsonl"
        def sessions():
            return queue.read_snapshot(data / "hanhua-sessions.json")

        def jobs():
            return queue.read_snapshot(data / "hanhua-jobs.json")["jobs"]

        client = run.Client(exe, root, False)
        try:
            client.start(configure=lambda folder: configure(folder, mode))
            operations.wait_for_workspace(client)
            client.resize(680 if mode in ("restore", "reverse") else 960, 740)
            client.click("HanhuaModeItem")
            queue.select_new_task(client)
            queue.choose_folder(client, root / "source-a")
            client.click("HanhuaComposerStartButton")
            queue.wait_until(calls.exists)
            b = queue.select_new_task(client)
            queue.choose_folder(client, root / "source-b")
            reverse = mode == "reverse"
            client.select("HanhuaEngine", "aliyun" if reverse else "local")
            terms(client, "港町 = 潮音港")
            client.click("HanhuaComposerStartButton")
            before = sessions()["queue"]
            assert len(before) == 1 and before[0]["SessionId"] == b
            assert before[0]["Engine"] == ("aliyun" if reverse else "localQwen") and before[0]["Glossary"] == "港町 = 潮音港"
            queue.choose_folder(client, root / "source-c")
            client.select("HanhuaEngine", "local" if reverse else "aliyun")
            terms(client, "港町 = 海岸城")
            if mode in ("kind", "restore"):
                client.select("HanhuaKind", "image")
            if mode == "update":
                client.click("HanhuaComposerStartButton")
            if mode == "restore":
                client.click("HanhuaRestoreQueued")
                run.wait_value(client, "HanhuaSourcePath", str(root / "source-b"))
                toggle_terms(client)
                run.wait_value(client, "HanhuaGlossaryText", "港町 = 潮音港")
                toggle_terms(client)
            report["queue"] = sessions()["queue"]
            report["statusText"] = client.req("value", "HanhuaJobStatus")["value"]
            report["modelHeader"] = client.req("value", "TextModelSummaryText")["value"]
            if mode in ("kind", "restore", "draft", "reverse"):
                client.shot(out / "waiting.png")
            if reverse:
                report["notice"] = client.req("value", "HanhuaStatusDetails")["value"]
                assert "仍会使用云端" in report["notice"], report
            if mode == "cancel":
                client.click("CancelHanhuaButton")
            (root / "release").touch()
            queue.wait_until(lambda: all(j["status"] not in ("running", "queued") for j in jobs())
                             or len(calls.read_text().splitlines()) == 2, seconds=30)
            queue.wait_until(lambda: not any(j["status"] == "running" for j in jobs()), seconds=8)
            report["calls"] = [json.loads(line) for line in calls.read_text().splitlines()]
            report["jobs"] = [[Path(j["source_path"]).name, j["engine"], j["status"]] for j in jobs()]
            report["remaining"] = sessions()["queue"]
            expected = [["source-a", False, ""]]
            if mode == "update":
                expected.append(["source-c", False, "港町 = 海岸城"])
            elif mode != "cancel":
                expected.append(["source-b", not reverse, "港町 = 潮音港"])
            assert report["calls"] == expected, report
            assert len(jobs()) == 2 and not report["remaining"], report
            assert {j["status"] for j in jobs()} == ({"succeeded", "cancelled"} if mode == "cancel" else {"succeeded"}), report
            if mode in ("draft", "kind", "cancel", "reverse"):
                assert "未应用" in report["statusText"] and "source-b" in report["statusText"], report
            assert ("云端翻译" in report["modelHeader"]) == (mode in ("update", "reverse")), report
            client.stop()
            client = run.Client(exe, root, False)
            client.start(preserve_settings=True)
            operations.wait_for_workspace(client)
            client.click("HanhuaModeItem")
            after = sessions()
            report["reopened"] = [[s["Id"], Path(s["SourcePath"]).name, s["Kind"], s["Engine"],
                                    s.get("Glossary", ""), s.get("JobId")] for s in after["sessions"]]
            assert not after["queue"] and not any(j["status"] == "queued" for j in jobs()), report
            if mode in ("draft", "kind", "cancel", "reverse"):
                drafts = [s for s in after["sessions"] if s.get("JobId") is None
                          and Path(s["SourcePath"]).name == "source-c"]
                assert len(drafts) == 1 and drafts[0]["Glossary"] == "港町 = 海岸城", report
                assert drafts[0]["Kind"] == ("image" if mode == "kind" else "game")
                assert drafts[0]["Engine"] == ("localQwen" if reverse else "aliyun")
                client.select("HanhuaSessionPicker", drafts[0]["Id"])
                run.wait_value(client, "HanhuaSourcePath", str(root / "source-c"))
                toggle_terms(client)
                run.wait_value(client, "HanhuaGlossaryText", "港町 = 海岸城")
            else:
                assert not any(not s.get("JobId") and s["SourcePath"] for s in after["sessions"]), report
            report["status"] = "PASS"
        finally:
            (root / "release").touch()
            (root / "enable-model-fixture").unlink(missing_ok=True)
            client.stop()
            run.put(out / "receipt.json", report)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--exe", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    cases = ["draft", "update", "kind", "restore", "cancel", "reverse", "running_cancel"]
    parser.add_argument("--case", choices=cases)
    args = parser.parse_args()
    if args.case:
        if args.case == "running_cancel":
            running_cancel(args.exe.resolve(), args.out.resolve())
        else:
            exercise(args.exe.resolve(), args.out.resolve(), args.case)
        print("PASS", args.case)
    else:
        for case in cases:
            if case == "running_cancel":
                running_cancel(args.exe.resolve(), args.out.resolve() / case)
            else:
                exercise(args.exe.resolve(), args.out.resolve() / case, case)
        run.put(args.out / "receipt.json", {"status": "PASS", "cases": cases,
            "running_cancel": run.get(args.out / "running_cancel/receipt.json")})
        print("PASS", ", ".join(cases))
