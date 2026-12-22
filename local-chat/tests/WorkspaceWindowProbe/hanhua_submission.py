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
with (root / "calls.jsonl").open("a", encoding="utf-8") as out:
    out.write(json.dumps([source, "--local" in sys.argv, os.getenv("HANHUA_GLOSSARY", "")]) + "\n")
print(json.dumps(dict(type="progress", phase="translate", done=1, total=2, message="fixture running")), flush=True)
if source == "source-a":
    for _ in range(900):
        if (root / "release").exists(): break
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
    cases = ["draft", "update", "kind", "restore", "cancel", "reverse"]
    parser.add_argument("--case", choices=cases)
    args = parser.parse_args()
    if args.case:
        exercise(args.exe.resolve(), args.out.resolve(), args.case)
        print("PASS", args.case)
    else:
        for case in cases:
            exercise(args.exe.resolve(), args.out.resolve() / case, case)
        run.put(args.out / "receipt.json", {"status": "PASS", "cases": cases})
        print("PASS", ", ".join(cases))
