"""Native chat actions against the isolated loopback fixture. Never opens the user's workspace."""
import argparse
from contextlib import contextmanager
import json
from pathlib import Path
import time
import traceback

import run
import explorer_probe
from export_roundtrip import export_conversation, menu_item
from operations import prepare_services, wait_for_workspace
from run import drive_native_file_picker
from window_layout import normal_close


def wait_json(path, test, seconds=20):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        try:
            data = run.get(path)
            if test(data):
                return data
        except (OSError, ValueError):
            pass
        time.sleep(.08)
    raise AssertionError(f"No matching data in {path.name}")


def session(key, messages, **extra):
    return dict(id=key, title="同名测试", isDefaultTitle=False,
                history=[dict(role=("user", "assistant")[i % 2], content=text) for i, text in enumerate(messages)],
                transcript=[dict(label=("你", "AI")[i % 2], text=text) for i, text in enumerate(messages)], **extra)


def named(key, title, *messages):
    return dict(session(key, list(messages)), title=title)


def find(data, key="A"):
    return next(s for s in data["sessions"] if s["id"] == key)


def pairs(s):
    return [(t["label"], t["text"]) for t in s["transcript"]]


def restart(c):
    c.stop()
    c.start(preserve_settings=True)
    wait_for_workspace(c)
    c.resize(1110, 810)


@contextmanager
def fixture(exe, configure, *, exports=False):
    with explorer_probe.workspace("local-ai-chat-") as folder:
        root = run.picker_root(folder)
        name = "ChatContinuity" + run.uuid.uuid4().hex[:8]
        desk = (explorer_probe.export_desktop(name) if exports else
                (name, run.svc.CreateDesktop(name, 0, run.con.MAXIMUM_ALLOWED, None)))
        c = run.Client(exe, root, False, desktop=desk)
        try:
            doc = root / "local-chat/data/sessions.json"
            def prepare(directory):
                prepare_services(directory)
                run.put(doc, dict(version=1, activeId="A", sessions=configure(directory)))
            c.start(configure=prepare)
            wait_for_workspace(c)
            c.resize(1110, 810)
            yield c, root, doc, root / "chat-request-body.json"
        finally:
            (root / "reply-to-chat").touch()
            (root / "enable-model-fixture").unlink(missing_ok=True)
            for pid in root.glob("listener-*.pid"):
                (root / ("exit-fixture-" + pid.read_text().strip())).touch()
            try:
                c.stop()
            finally:
                run.close_desktop(desk[1])


def export(c, root):
    # The hook continuously replaces request/reply files in root. Give Explorer
    # a stable delivery folder, with a second Markdown file to rule out misselection.
    delivery = root / "exports"
    delivery.mkdir()
    (delivery / "another.md").write_text("other", encoding="utf-8")
    target = delivery / "导出文件.md"
    export_conversation(c, target)
    return target.read_text(encoding="utf-8-sig")


def request(req):
    return wait_json(req, lambda d: bool(d.get("messages")))["messages"]


def committed(doc, predicate):
    return find(wait_json(doc, lambda d: predicate(find(d))))


def stop_and_reopen(exe, different=False):
    initial = ["再给我一个方案", "甲方案采用松木框架。", "换成蓝色", "蓝色已经保留。"]
    third = "另一个问题" if different else initial[0]
    def configure(_):
        return [session("A", initial), session("B", ["周三？", "整理资料。"])]
    with fixture(exe, configure, exports=True) as (c, root, doc, req):
        c.set_value("MessageInput", third)
        c.click("SendButton")
        assert request(req)[-1]["content"] == third
        if not different:
            c.select("SessionPicker", "B")
            c.select("SessionPicker", "A")
        c.click("SendButton")
        committed(doc, lambda s: s.get("draftInput") == third)
        c.select("SessionPicker", "B")
        c.select("SessionPicker", "A")
        (root / "reply-to-chat").touch()
        (root / "enable-model-fixture").unlink(missing_ok=True)
        restart(c)
        got = run.get(doc)
        actual = find(got)
        assert pairs(actual) == [("你", initial[0]), ("AI", initial[1]), ("你", initial[2]), ("AI", initial[3])], actual
        assert actual["draftInput"] == third and [m["content"] for m in actual["history"]] == initial
        assert pairs(find(got, "B")) == [("你", "周三？"), ("AI", "整理资料。")]
        body = export(c, root).split("---", 1)[1].strip()
        assert body == "\n\n".join(f"## {who}\n\n{text}" for who, text in pairs(actual)), body
        return dict(order=pairs(actual), draft=actual["draftInput"], export=body)


def earlier_edit(exe):
    def configure(_):
        return [session("A", ["第一问", "原答", "后续问", "后续答"], draftInput="保留我的草稿")]
    with fixture(exe, configure) as (c, root, doc, req):
        c.click("EditUserMessageButton")
        c.set_value("EditUserMessageInput", "重写第一问")
        c.click("RegenerateUserMessageButton")
        assert request(req)[-1]["content"] == "重写第一问"
        assert pairs(find(run.get(doc)))[-1] == ("AI", "后续答")
        (root / "reply-to-chat").touch()
        committed(doc, lambda s: pairs(s)[-1] == ("AI", "private-window-ok"))
        restart(c)
        data = run.get(doc)
        assert data["activeId"] == "A"
        assert pairs(find(data)) == [("你", "重写第一问"), ("AI", "private-window-ok")]
        assert find(data)["draftInput"] == "保留我的草稿"
        old = [s for s in data["sessions"] if s["id"] != "A"]
        assert len(old) == 1 and not old[0].get("draftInput"), "successful edit lost later messages or copied a draft"
        c.select("SessionPicker", old[0]["id"])
        run.wait_value(c, "MessageInput", "")
        assert c.req("contains", "后续答")["contains"], old
        return dict(active=pairs(find(data)), previous=pairs(old[0]))


def complete(c, doc, req, trigger, expected, omitted=()):
    req.unlink(missing_ok=True)
    old_id = find(run.get(doc)).get("history", [{}]) or [{}]
    before = old_id[-1].get("turnId")
    c.click(trigger)
    messages = request(req)
    last = messages[-1]["content"]
    assert all(x in last for x in expected) and all(x not in last for x in omitted), last
    assert all("turnId" not in m and "sources" not in m for m in messages)
    saved = committed(doc, lambda s: len(s.get("history", [])) >= 2
                      and s["history"][-1].get("turnId") not in (None, before))
    assert saved["history"][-2]["content"] == last
    assert saved["history"][-1]["turnId"] == saved["history"][-2]["turnId"] == saved["transcript"][-2]["turnId"]
    return last


def file_versions(exe):
    def configure(root):
        for i, label in enumerate(["项目甲-09:30", "项目乙-16:30"]):
            f = root / str(i) / "日程.txt"
            f.parent.mkdir()
            f.write_text(label, encoding="utf-8")
        return [session("A", [], draftInput="提取时间", draftAttachmentPaths=[
            str(root / str(i) / "日程.txt") for i in (0, 1)])]
    with fixture(exe, configure, exports=True) as (c, root, doc, req):
        f = root / "1/日程.txt"
        run.wait_value(c, "MessageInput", "提取时间")
        assert c.req("selected", "SessionPicker")["id"] == "A"
        assert "ChatAttachmentsHost" in c.req("rects")["bounds"]
        f.unlink()
        c.click("SendButton")
        end = time.monotonic() + 8
        while time.monotonic() < end and not req.exists():
            status = c.req("value", "ChatWorkspaceStatus")["value"]
            if "未发送" in status:
                break
            time.sleep(.08)
        assert not req.exists() and "未发送" in status, (c.req("value", "MessageInput"), req.exists(), c.req("value", "ChatWorkspaceStatus"), c.req("selected", "SessionPicker"))
        assert str(f.relative_to(root)) in status and str(Path("0") / f.name) not in status, status
        assert c.req("value", "MessageInput")["value"] == "提取时间"
        assert find(run.get(doc))["draftAttachmentPaths"] == [str(root / "0" / f.name), str(f)]
        c.click("ReselectChatAttachment_1")
        assert drive_native_file_picker(c) == "cancelled"
        assert not req.exists()
        f.write_text("项目乙-16:30", encoding="utf-8")
        c.click("ReselectChatAttachment_1")
        assert drive_native_file_picker(c, f) == "selected"
        end = time.monotonic() + 8
        while time.monotonic() < end and "已重新选择" not in c.req("value", "ChatWorkspaceStatus")["value"]:
            time.sleep(.08)
        assert not req.exists()
        (root / "reply-to-chat").touch()
        first = complete(c, doc, req, "SendButton", ["项目甲-09:30", "项目乙-16:30"])
        f.write_text("改过原件-19:30", encoding="utf-8")
        restart(c)
        c.click("EditUserMessageButton")
        assert c.req("value", "EditUserMessageInput")["value"] == "提取时间"
        c.set_value("EditUserMessageInput", "只写两句")
        edited = complete(c, doc, req, "RegenerateUserMessageButton", ["只写两句", "项目甲-09:30", "项目乙-16:30"], ["19:30"])
        c.click("EditUserMessageButton")
        c.click("ReplaceEditFile")
        assert drive_native_file_picker(c, f) == "selected"
        end = time.monotonic() + 8
        while time.monotonic() < end and not c.req("contains", "新选")["contains"]:
            time.sleep(.1)
        # The replacement is a snapshot, not a path. Restore it even if the
        # source has changed again, without committing it to the old turn.
        c.set_value("EditUserMessageInput", "换过附件的改稿")
        c.click("NewSessionButton")
        c.select("SessionPicker", "A")
        run.wait_value(c, "EditUserMessageInput", "换过附件的改稿")
        assert "19:30" not in find(run.get(doc))["history"][0]["content"]
        f.write_text("后来又改成21:00", encoding="utf-8")
        normal_close(c)
        restart(c)
        run.wait_value(c, "EditUserMessageInput", "换过附件的改稿")
        replaced = complete(c, doc, req, "RegenerateUserMessageButton",
                            ["换过附件的改稿", "改过原件-19:30", "项目乙-16:30"], ["项目甲", "21:00"])
        assert not find(run.get(doc)).get("questionDraft")
        c.click("EditUserMessageButton")
        c.click("RemoveEditFile")
        reduced = complete(c, doc, req, "RegenerateUserMessageButton", ["项目乙-16:30"], ["19:30", "09:30"])
        md = export(c, root)
        assert "日程.txt" in md and all(x not in md for x in ("16:30", "19:30", "<attached_file")), md
        return dict(stopped=status, first=first, original=edited, replaced=replaced, reduced=reduced, exported=md)


def queued_close(exe):
    def configure(root):
        note = root / "排队稿.txt"
        note.write_text("资料仍在", encoding="utf-8")
        return [session("A", ["原问", "原答"]), session("B", [], draftInput="待发送的乙稿",
                draftAttachmentPaths=[str(note)])]
    with fixture(exe, configure) as (c, root, doc, req):
        c.set_value("MessageInput", "甲任务")
        c.click("SendButton")
        assert request(req)[-1]["content"] == "甲任务"
        c.select("SessionPicker", "B")
        run.wait_value(c, "MessageInput", "待发送的乙稿")
        c.click("SendButton")
        run.wait_value(c, "MessageInput", "")
        assert "排队" in c.info("SendButton")["accessibleName"]
        c.set_value("MessageInput", "更晚的乙草稿")
        normal_close(c)
        (root / "reply-to-chat").touch()
        got = run.get(doc)
        a, b = find(got), find(got, "B")
        assert not b.get("history") and b["draftInput"] == "更晚的乙草稿"
        pending = b.get("pendingRecoveries", [])
        assert len(pending) == 1 and pending[0]["input"] == "待发送的乙稿", b
        assert pending[0]["attachmentPaths"] == [str(root / "排队稿.txt")]
        assert pairs(a) == [("你", "原问"), ("AI", "原答")] and a.get("draftInput") == "甲任务", a
        c.start(preserve_settings=True)
        wait_for_workspace(c)
        run.wait_value(c, "MessageInput", "更晚的乙草稿")
        c.select("SessionPicker", "A")
        run.wait_value(c, "MessageInput", "甲任务")
        return dict(interrupted=a["draftInput"], draft=b["draftInput"], queued=pending[0]["input"])


def stream_stop(exe):
    """Stopping a visible stream must not overwrite a newer draft in another chat."""
    from chat_stream_reading import reset_stream_gate, start_chat_fixture, wait_for_file

    prompt = "流式首段后停止的甲问题"
    newer_draft = "乙会话在后台生成期间写下的新草稿"

    def configure(root):
        (root / "one-stream-fragment").touch()
        settings = root / "local-chat/data/settings.json"
        run.put(settings, dict(run.get(settings), stream_responses=True))
        (root / "enable-stream-reading").touch()
        return [session("A", []), session("B", ["同名旧问题", "乙会话旧回答"], draftInput="乙会话原草稿")]

    with fixture(exe, configure) as (c, root, doc, req):
        start_chat_fixture(c)
        reset_stream_gate(root)
        c.set_value("MessageInput", prompt)
        c.click("SendButton")
        assert request(req)[-1]["content"] == prompt
        wait_for_file(root / "stream-awaiting-finish")

        deadline = time.monotonic() + 5
        while not c.req("contains", "第 001 段流式内容")["contains"]:
            if time.monotonic() >= deadline:
                raise AssertionError("The first stream fragment never became visible in chat A")
            time.sleep(.05)
        assert not find(run.get(doc))["history"]
        assert "停止" in c.info("SendButton")["accessibleName"]

        c.select("SessionPicker", "B")
        run.wait_value(c, "MessageInput", "乙会话原草稿")
        c.set_value("MessageInput", newer_draft)
        status_b_before = c.req("value", "ChatWorkspaceStatus")["value"]
        assert "后台" in status_b_before and "停止" not in c.info("SendButton")["accessibleName"], status_b_before
        assert "乙会话旧回答" in status_b_before and "原草稿" not in status_b_before and newer_draft not in status_b_before, status_b_before

        c.select("SessionPicker", "A")
        assert c.req("selected", "SessionPicker")["id"] == "A"
        c.click("SendButton")
        saved = find(wait_json(doc, lambda data: len(find(data, "A").get("history", [])) == 2), "A")
        partial = saved["history"][1]["content"]
        assert "第 001 段流式内容" in partial and "最终一段。" not in partial, partial

        # Let the cancelled service finish. Its delayed final event must not replace A's partial reply.
        (root / "stream-continue").touch()
        time.sleep(.35)
        after_late_event = find(run.get(doc), "A")["history"]
        assert len(after_late_event) == 2 and after_late_event[1]["content"] == partial, after_late_event

        c.select("SessionPicker", "B")
        run.wait_value(c, "MessageInput", newer_draft)
        status_b_after = (c.req("value", "ChatWorkspaceStatus")["value"]
                          if "ChatWorkspaceStatus" in c.req("rects")["bounds"] else "")
        assert "生成" not in status_b_after and "Generating" not in status_b_after, status_b_after
        restart(c)
        assert c.req("selected", "SessionPicker")["id"] == "B"
        run.wait_value(c, "MessageInput", newer_draft)
        restored = run.get(doc)
        assert find(restored, "B")["draftInput"] == newer_draft
        answer = find(restored, "A")["history"][1]["content"]
        assert answer == partial and "最终一段。" not in answer, answer
        return dict(partial=partial, activeAfterRestart=restored["activeId"],
                    newerDraft=find(restored, "B")["draftInput"],
                    backgroundStatusBefore=status_b_before, backgroundStatusAfter=status_b_after)


def legacy(exe):
    from chat_reference import read, choose
    messages = ["再给我一个方案", "甲方案采用松木框架。", "换成蓝色", "蓝色已经保留。"]
    def configure(_):
        wrong_order = session("A",messages, draftInput="不要动这条草稿")
        rows = wrong_order["transcript"]
        wrong_order["transcript"] = rows[1:] + rows[:1]
        mismatch = session("B",["可见提问","同样的回答"])
        mismatch["history"][0]["content"] = "不同的请求和不可见正文"
        return [wrong_order, mismatch]
    with fixture(exe, configure) as (c, root, doc, req):
        c.click("EditUserMessageButton")
        order = read(c, "ChatLegacyDifferences", "第 1 条")
        assert "回答" in order and "提问" in order and not req.exists(), order
        choose(c, "cancel")
        c.select("SessionPicker", "B")
        c.click("EditUserMessageButton")
        mismatch = read(c, "ChatLegacyDifferences", "提问")
        assert "可见提问" in mismatch and "不可见正文" not in mismatch
        choose(c)
        assert read(c,"ChatReferenceText","可见提问") == "可见提问"
        choose(c)
        data = wait_json(doc,lambda d:d["activeId"] not in ("A","B"))
        assert find(data,data["activeId"])["draftReference"]["excerpt"] == "可见提问"
        a,b = find(data),find(data,"B")
        assert [x[1] for x in pairs(a)] == messages[1:]+messages[:1]
        assert [m["content"] for m in a["history"]] == messages
        assert a["draftInput"] == "不要动这条草稿" and not req.exists()
        assert b["history"][0]["content"] == "不同的请求和不可见正文"
        return dict(order=order, mismatch=mismatch, visibleOnly=True)


CASES = {"legacy": legacy, "cancel": stop_and_reopen, "different": lambda exe: stop_and_reopen(exe, True),
         "files": file_versions, "earlier": earlier_edit, "queue": queued_close, "stream_stop": stream_stop}


def run_cases(cases):
    parser = argparse.ArgumentParser()
    parser.add_argument("--exe", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--case", choices=list(cases))
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    result = dict(status="FAIL", executable=str(args.exe), sha256=run.sha(args.exe), cases={})
    try:
        for key, test in cases.items():
            if not args.case or args.case == key:
                result["cases"][key] = test(args.exe)
                print("PASS", key, flush=True)
        result["status"] = "PASS"
    except Exception:
        result["error"] = traceback.format_exc()
        raise
    finally:
        run.put(args.out / "receipt.json", result)


if __name__ == "__main__":
    run_cases(CASES)
