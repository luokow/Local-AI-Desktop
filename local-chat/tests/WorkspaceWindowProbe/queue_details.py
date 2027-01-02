"""Private-desktop acceptance for the queued submission versus unsubmitted draft details.

This is deliberately separate from the maintenance snapshot probes.  It uses
the normal Hanhua queue controls, private files, and the existing holding
runner; no installed tool pack or user data is opened.
"""
import argparse
from pathlib import Path
import tempfile

import hanhua_queue as queue
import hanhua_submission as submission
import operations
import run


def queue_details(exe, out):
    out.mkdir(parents=True, exist_ok=True)
    receipt = {"status": "RUNNING"}
    run.put(out / "receipt.json", receipt)
    with tempfile.TemporaryDirectory(prefix="localai-hanhua-queue-details-", ignore_cleanup_errors=True) as temporary:
        root = run.picker_root(temporary)
        data = root / "local-chat/data"
        client = run.Client(exe, root, False)
        try:
            client.start(configure=queue.prepare)
            assert client.dname != "Default", "The probe must create its own private desktop."
            operations.wait_for_workspace(client)
            client.resize(680, 740)
            client.click("HanhuaModeItem")
            source_a, source_b, source_c = (root / name for name in ("source-a", "source-b", "source-c"))

            # Hold A in the only execution slot, then submit B with a complete
            # form.  This is the factual submitted state shown in the queue.
            running_id = queue.select_new_task(client)
            queue.choose_folder(client, source_a)
            queue.select_connection(client)
            queue.submit_cloud(client)
            queue.wait_until(lambda: client.info("HanhuaPickFolderSurface")["enabled"] is False)
            queued_id = queue.select_new_task(client)
            queue.choose_folder(client, source_b)
            client.select("HanhuaEngine", "local")
            submission.terms(client, "港町 = 潮音港")
            client.click("HanhuaComposerStartButton")
            submitted = queue.read_snapshot(data / "hanhua-sessions.json")["queue"]
            assert len(submitted) == 1 and submitted[0]["SessionId"] == queued_id, submitted
            assert submitted[0]["SourcePath"] == str(source_b)
            assert submitted[0]["Engine"] == "localQwen"
            assert submitted[0]["Glossary"] == "港町 = 潮音港"

            # Change every independently submitted field but do not update.
            # The visible two-form detail must describe this real divergence.
            queue.choose_folder(client, source_c)
            client.select("HanhuaEngine", "aliyun")
            submission.terms(client, "港町 = 海岸城")
            client.select("HanhuaKind", "image")
            detail = client.req("value", "HanhuaStatusDetails")["value"]
            expected = ("已提交", "草稿", "本机", "云端", "术语 1 项", "港町 = 潮音港", "港町 = 海岸城",
                        source_b.name, source_c.name, "更新队列")
            assert all(field in detail for field in expected), detail
            status = client.info("HanhuaJobStatus")["accessibleName"]
            assert str(source_b) in status and str(source_c) in status, status
            box = client.req("rects")["bounds"]["HanhuaStatusDetails"]
            assert box["h"] >= 59, ("two lines hide the draft or the handoff", box, detail)
            assert "HanhuaRestoreQueued" in client.req("rects")["bounds"], "A divergent queued draft must offer restore."
            unchanged = queue.read_snapshot(data / "hanhua-sessions.json")["queue"]
            assert unchanged == submitted, (submitted, unchanged)
            client.shot(out / "submitted-and-draft.png")
            assert "ReturnRunningButton" in client.req("interactive-rects")["bounds"]
            client.click("ReturnRunningButton")
            queue.wait_until(lambda: client.req("selected", "HanhuaSessionPicker")["id"] == running_id)
            assert "ReturnRunningButton" not in client.req("interactive-rects")["bounds"]
            client.select("HanhuaSessionPicker", queued_id)
            run.wait_value(client, "HanhuaSourcePath", str(source_c))
            assert queue.read_snapshot(data / "hanhua-sessions.json")["queue"] == submitted

            # Restore must use the exact queued form, keep the queued record,
            # and remove the unsaved-draft warning without updating or running.
            client.click("HanhuaRestoreQueued")
            run.wait_value(client, "HanhuaSourcePath", str(source_b))
            assert client.req("selected", "HanhuaEngine")["id"] == "local"
            assert client.req("selected", "HanhuaKind")["id"] == "game"
            submission.toggle_terms(client)
            run.wait_value(client, "HanhuaGlossaryText", "港町 = 潮音港")
            submission.toggle_terms(client)
            assert "HanhuaRestoreQueued" not in client.req("rects")["bounds"]
            restored = queue.read_snapshot(data / "hanhua-sessions.json")["queue"]
            assert restored == submitted, (submitted, restored)
            assert "修改未应用" not in client.req("value", "HanhuaJobStatus")["value"]
            receipt.update(status="PASS", privateDesktop=client.dname,
                           submitted=dict(source=str(source_b), engine="localQwen", glossary="港町 = 潮音港"),
                           restored=dict(source=client.req("value", "HanhuaSourcePath")["value"], engine="localQwen",
                                         glossary="港町 = 潮音港"))
        finally:
            (root / "queue-release").touch()
            client.stop()
            run.put(out / "receipt.json", receipt)
    if receipt["status"] != "PASS":
        raise SystemExit(f"Queue detail acceptance failed; see {out / 'receipt.json'}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--exe", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args()
    queue_details(args.exe.resolve(), args.out.resolve())
    print("PASS queue details")
