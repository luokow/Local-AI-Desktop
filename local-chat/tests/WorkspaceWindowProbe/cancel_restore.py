"""Exercise dismissals through the real controls, on a private desktop and fixture data."""
import argparse
import hashlib
from pathlib import Path
import tempfile

from PIL import Image

import run
import time
from operations import wait_for_workspace


def configure(root, english):
    data = root / "local-chat/data"
    if english:
        (data / "ui-language.txt").write_text("en-US", encoding="utf-8")
    run.put(data / "appearance.json", {"PaletteId": "orbit" if english else "ripple"})
    saved = run.get(data / "hanhua-sessions.json")
    source = root / "illustrations"
    work = root / "prior-work"
    source.mkdir()
    work.mkdir()
    Image.new("RGB", (128, 96), "white").save(source / "page.png")
    run.put(work / "translations.json", {"sample": "原有译文"})
    history = next(s for s in saved["sessions"] if s["id"] == "hanhua-history")
    other = next(s for s in saved["sessions"] if s["id"] == "hanhua-same-title")
    history.update(sourcePath=str(source), kind="image", glossary="空 = 天空")
    other.update(sourcePath=str(root / "other"), kind="image", jobId=None)
    run.put(data / "hanhua-sessions.json", saved)
    run.put(data / "hanhua-jobs.json", {"schema_version": 1, "jobs": [{
        "id": history["jobId"], "kind": "image", "engine": "localQwen", "phase": "translate",
        "status": "succeeded", "source_path": str(source), "work_path": str(work),
        "message": "Previous translation complete" if english else "上次译文已完成",
        "done": 1, "total": 1, "started_utc": "2026-12-05T07:00:00Z",
        "updated_utc": "2026-12-05T07:01:00Z",
    }]})


def translation(c, root, out, report):
    data = root / "local-chat/data"
    jobs = run.get(data / "hanhua-jobs.json")
    terms = (root / "prior-work/translations.json").read_bytes()
    c.click("HanhuaModeItem")
    picker = "HanhuaSessionPicker"
    original = "hanhua-history"
    c.select(picker, original)

    def snapshot(name):
        ids = c.req("rects")["bounds"]
        state = dict(session=c.req("selected", picker)["id"],
                     status=c.req("value", "HanhuaJobStatus")["value"],
                     confirm="HanhuaDuplicateCancelButton" in ids,
                     resize="HanhuaInputResizeBar" in ids,
                     source=c.req("value", "HanhuaSourcePath")["value"] if "HanhuaSourcePath" in ids else "")
        report[name] = state
        if name in ("before", "confirm", "cancel", "other"):
            c.shot(out / (name + ".png"))
        return state

    before = snapshot("before")
    assert before["session"] == original and before["status"] == jobs["jobs"][0]["message"], before
    assert not before["confirm"] and before["resize"]
    c.click("HanhuaComposerStartButton")
    assert snapshot("confirm")["confirm"], "Existing translated pictures must prompt before submitting"
    c.click("HanhuaDuplicateCancelButton")
    cancelled = snapshot("cancel")
    c.click("HanhuaComposerStartButton")
    assert snapshot("second")["confirm"]
    c.select(picker, "hanhua-same-title")
    other = snapshot("other")
    c.select(picker, original)
    restored = snapshot("return")
    saved = run.get(data / "hanhua-sessions.json")
    assert not saved["queue"] and run.get(data / "hanhua-jobs.json") == jobs
    assert (root / "prior-work/translations.json").read_bytes() == terms
    assert next(s for s in saved["sessions"] if s["Id"] == original)["Glossary"] == "空 = 天空"
    assert cancelled == before, ("Cancel left a transient choice in the task", before, cancelled)
    assert other["session"] == "hanhua-same-title" and not other["confirm"] and other["resize"], other
    assert restored == before, ("Switching tasks saved a prompt as a result", restored)
    c.click("HanhuaComposerStartButton")
    assert snapshot("beforeNew")["confirm"]
    c.click("NewSessionButton")
    new = snapshot("new")
    assert new["session"] != original and not new["confirm"] and new["resize"] and not new["source"]
    c.select(picker, original)
    assert snapshot("reselect") == before
    c.click("HanhuaComposerStartButton")
    c.select("HanhuaKind", "game")
    changed = snapshot("kindChange")
    assert not changed["confirm"] and changed["resize"] and changed["status"] == before["status"]
    c.select("HanhuaKind", "image")
    assert snapshot("kindReturn") == before
    assert run.get(data / "hanhua-jobs.json") == jobs


def queued_chat(exe, out, report):
    from chat_continuity import fixture, session, request, find, menu_item, normal_close
    from chat_recovery_menu import _restore_first_available

    def setup(root):
        note = root / "排队稿.txt"
        note.write_text("测试资料", encoding="utf-8")
        return [session("A", ["原问", "原答"])] + [
            session(key, ["问题", "回答"], draftInput="原稿" + key, draftAttachmentPaths=[str(note)])
            for key in ("B", "C", "D")]

    with fixture(exe, setup) as (c, root, doc, req):
        c.set_value("MessageInput", "甲任务")
        c.click("SendButton")
        assert request(req)[-1]["content"] == "甲任务"
        for key in ("B", "C", "D"):
            c.select("SessionPicker", key)
            run.wait_value(c, "MessageInput", "原稿" + key)
            c.click("SendButton")
            run.wait_value(c, "MessageInput", "")
            assert "排队" in c.info("SendButton")["accessibleName"]
            assert c.req("contains", "排队中")["contains"]
            if key == "D":
                c.set_value("MessageInput", "保留较新的草稿")
            if key == "B":
                c.select("SessionPicker", "A")
                c.select("SessionPicker", key)
                report["queuedAfterSwitch"] = c.req("contains", "排队中")["contains"]
                c.click("SendButton")
            else:
                menu_item(c, "MoreActionsButton", "ClearConversationButton", "清空当前会话")
                c.click("ClearConversationButton")
                assert c.req("dialog-choice", "primary")["result"] == "Primary"
                time.sleep(.36)
            c.shot(out / (key + ".png"))
            report[key] = dict(value=c.req("value", "MessageInput")["value"],
                               stale=c.req("contains", "排队中")["contains"],
                               button=c.info("SendButton")["accessibleName"])
        c.select("SessionPicker", "B")
        data = run.get(doc)
        for key in ("B", "C", "D"):
            saved = find(data, key)
            pending = saved.get("pendingRecoveries", [])
            report[key].update(transcript=[row["text"] for row in saved["transcript"]],
                               draft=saved.get("draftInput"), attachments=saved.get("draftAttachmentPaths"),
                               recoveries=pending)
        for key in ("B", "C", "D"):
            value = report[key]
            assert not value["stale"], value
            assert "取消排队" not in value["button"]
            assert not any(t.startswith("排队中") for t in value["transcript"]), value
            assert value["value"] == value["draft"] == ("保留较新的草稿" if key == "D" else "原稿" + key), value
            if key == "D":
                recovered, = value["recoveries"]
                assert recovered["input"] == "原稿D" and recovered["attachmentPaths"] == [str(root / "排队稿.txt")]
            else:
                assert value["attachments"] == [str(root / "排队稿.txt")]
        assert report["queuedAfterSwitch"]
        assert request(req)[-1]["content"] == "甲任务"
        normal_close(c)
        (root / "reply-to-chat").touch()
        c.start(preserve_settings=True)
        wait_for_workspace(c)
        for key in ("B", "C", "D"):
            c.select("SessionPicker", key)
            run.wait_value(c, "MessageInput", report[key]["value"])
        assert find(run.get(doc), "D")["pendingRecoveries"] == report["D"]["recoveries"]
        report["reopened"] = True
        _restore_first_available(c)
        run.wait_value(c, "MessageInput", "原稿D")
        assert "ChatAttachmentsHost" in c.req("rects")["bounds"]
        c.shot(out / "restored.png")
        normal_close(c)
        c.start(preserve_settings=True)
        wait_for_workspace(c)
        run.wait_value(c, "MessageInput", "原稿D")
        _restore_first_available(c)
        run.wait_value(c, "MessageInput", "保留较新的草稿")
        assert "ChatAttachmentsHost" not in c.req("rects")["bounds"]
        report["exchanged"] = True


def exercise(exe, out, english, queue):
    out.mkdir(parents=True, exist_ok=False)
    report = dict(status="FAIL", english=english,
                  manifest=hashlib.sha256(exe.with_name("release-manifest.json").read_bytes()).hexdigest())
    if queue:
        try:
            queued_chat(exe, out, report)
            report["status"] = "PASS"
        finally:
            run.put(out / "result.json", report)
        return
    with tempfile.TemporaryDirectory(prefix="cancel-restore-") as folder:
        root = Path(folder)
        c = run.Client(exe, root, False, history=True)
        c.extra_env["LOCAL_AI_USER_ROOT"] = str(root / "private-user")
        if english:
            c.ratios = {"UiFontSize": 22, "InputFontSize": 24, "BodyFontSize": 23}
        try:
            c.start(configure=lambda r: configure(r, english))
            wait_for_workspace(c)
            c.resize(460 if english else 960, 675 if english else 740)
            translation(c, root, out, report)
            report["status"] = "PASS"
        finally:
            c.stop()
            run.put(out / "result.json", report)
    print("PASS cancellation", out)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--exe", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--english", action="store_true")
    parser.add_argument("--queue", action="store_true")
    args = parser.parse_args()
    exercise(args.exe.resolve(), args.out, args.english, args.queue)
