"""Isolated WinUI checks. Run only in the coordinator's window-test environment."""
import argparse
import json
from pathlib import Path
import time
import traceback

import run
from chat_continuity import find, fixture, menu_item, request, restart, session, wait_json
from chat_reference import choose, read
from memory_receipts import _evidence, _generation_count, _send, _trace, _visible_answer


MOCK = r"""
import {createInterface} from 'node:readline';
import {appendFileSync} from 'node:fs';
for await (const line of createInterface({input: process.stdin})) {
  const m = JSON.parse(line);
  if (m.id == null) continue;
  let result = {};
  if (m.method === "tools/call") {
    appendFileSync("memory-calls.jsonl", JSON.stringify(m.params) + "\n");
    const text = "fixture-memory";
    const payload = m.params.name === "memos_recall" ? {
      context: text, hits: [{refKind:"trace", refId:"trace-P", snippet:text}],
      evidence: [{id:"trace-P", text}]
    } : {ok:true};
    result = {content:[{type:"text", text:JSON.stringify(payload)}]};
  }
  console.log(JSON.stringify({jsonrpc:"2.0", id:m.id, result}));
}
"""


def configure(root):
    settings = root / "local-chat/data/settings.json"
    run.put(settings, dict(run.get(settings), use_memos=True, save_chat_logs=True))
    script = root / "scripts/mcp-server.mjs"
    script.parent.mkdir(exist_ok=True)
    script.write_text(MOCK, encoding="utf-8")
    return [session("A", ["普通问题", "ordinary-context"], draftInput="ordinary-edit"),
            session("B", ["另一版", "另一份结局"])]


def until(check, name, seconds=10):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if check():
            return
        time.sleep(.08)
    raise AssertionError(name)


def calls(root):
    path = root / "memory-calls.jsonl"
    return [json.loads(s)["name"] for s in path.read_text("utf-8").splitlines()] if path.exists() else []


def logs(root):
    return "\n".join(p.read_text(encoding="utf-8-sig") for p in (root / "local-chat/logs").rglob("*.md"))


def more(c, item, label):
    menu_item(c, "MoreActionsButton", item, label)
    c.click(item)


def temporary(exe):
    with fixture(exe, configure) as (c, root, doc, req):
        def begin():
            more(c, "TemporaryChatMenu", "新建临时对话…")
            assert choose(c)["result"] == "Primary"
            run.wait_value(c, "MessageInput", "")
            assert "RecentChatStrip" not in c.req("rects")["bounds"]

        def clean():
            persisted = doc.read_text(encoding="utf-8-sig") + logs(root)
            assert all(token not in persisted for token in ("private-answer", "private-edit", "private-prompt"))
            assert find(run.get(doc))["draftInput"] == "ordinary-edit"
            assert len(run.get(doc)["sessions"]) == 2
            assert not set(calls(root)) & {"memos_recall", "memos_remember"}

        begin()
        before = _generation_count(_trace(root))
        (root / "chat-test-window").write_text("8192", encoding="ascii")
        (root / "reply-to-chat").unlink(missing_ok=True)
        run.put(root / "private-advice-response.json",
                {"choices":[{"message":{"role":"assistant","content":"private-answer"},"finish_reason":"stop"}]})
        c.set_value("MessageInput", "同名测试")
        c.req("click", "SendButton")
        wire = request(req)
        assert wire[-1]["content"] == "同名测试"
        assert not any(term in str(wire) for term in ["ordinary-context", "fixture-memory"])
        (root / "reply-to-chat").touch()
        _visible_answer(c, "private-answer")
        assert _generation_count(_trace(root)) == before + 1
        c.set_value("MessageInput", "private-edit")
        c.click("TemporaryChatChip")
        assert choose(c, "cancel")["result"] == "None"
        c.select("SessionPicker", "A")
        run.wait_value(c, "MessageInput", "ordinary-edit")
        clean()
        c.click("SearchDockButton")
        c.set_value("ActivityDrawerSearch", "private-answer")
        until(lambda: c.req("contains", "没有匹配项。")["contains"], "temporary result in search")
        c.click("ActivityDrawerClose")
        more(c, "TemporaryChatMenu", "返回临时对话")
        run.wait_value(c, "MessageInput", "private-edit")
        _visible_answer(c, "private-answer")
        clean()
        restart(c)
        clean()
        run.wait_value(c, "MessageInput", "ordinary-edit")
        begin()
        c.set_value("MessageInput", "private-prompt")
        c.click("TemporaryChatChip")
        assert choose(c)["result"] == "Primary"
        saved = wait_json(doc, lambda d: len(d["sessions"]) == 3)
        key = saved["activeId"]
        assert key not in {"A", "B"} and find(saved, key)["draftInput"] == "private-prompt"
        restart(c)
        run.wait_value(c, "MessageInput", "private-prompt")
        assert find(run.get(doc))["draftInput"] == "ordinary-edit" and "private-answer" not in logs(root)
        return dict(temporaryModelCalls=1, automaticMemoryCalls=0, promotedId=key)


def memory(exe):
    with fixture(exe, configure) as (c, root, doc, _):
        first = _send(c, root, doc, "第一份怎样安排？", 2, answer="ordinary-answer")
        assert "fixture-memory" in str(first["wire"])
        until(lambda: "ordinary-answer-2" in logs(root) and "memos_remember" in calls(root),
              "ordinary log or remembered round missing")
        _evidence(c, ("fixture-memory",))
        c.click("AnswerEvidenceSources")
        read(c, "MemoryDetail_0", "trace-P")
        c.click("MemoryChange_0")
        wait_json(doc, lambda d: d.get("suppressedMemoryIds") == ["trace-P"])
        restart(c)
        blocked = _send(c, root, doc, "第二份怎样安排？", 4)
        assert "fixture-memory" not in str(blocked["wire"])
        more(c, "MemorySourcesMenu", "停用的记忆来源…")
        read(c, "MemoryDetail_0", "trace-P")
        c.click("MemoryChange_0")
        wait_json(doc, lambda d: not d.get("suppressedMemoryIds"))
        restored = _send(c, root, doc, "再试一份。", 6)
        assert "fixture-memory" in str(restored["wire"])
        assert calls(root).count("memos_recall") == 3
        return dict(recall=3, contextSent=[True, False, True], ordinaryLog=True)


AREAS = {
    "chat": ("ChatModeItem", "sessions.json", "A", "ordinary-edit"),
    "video": ("VideoModeItem", "video-sessions.json", "v-A", "edited-video"),
    "hanhua": ("HanhuaModeItem", "hanhua-sessions.json", "h-A", "edited-term"),
    "image": ("ImageDockButton", "image-sessions.json", "a" * 32, "edited-image"),
}


def history_setup(root):
    data = root / "local-chat/data"
    original = root / "shared.txt"
    original.write_bytes(b"source")
    rows = [session("A", ["第一版", "第一份结局"], draftInput="ordinary-edit", draftAttachmentPaths=[str(original)]),
            session("B", ["第二版", "第二份结局"], draftInput="untouched", draftAttachmentPaths=[str(original)])]
    run.put(data / "video-sessions.json", dict(version=1, activeId="v-A", sessions=[
        dict(id="v-" + k, title="同名测试", draftPrompt=prompt, conditioningMode="text")
        for k, prompt in [("A", "edited-video"), ("B", "untouched")]]))
    run.put(data / "hanhua-sessions.json", dict(version=1, active_id="h-A", queue=[], sessions=[
        dict(id="h-" + k, title="同名测试", sourcePath="", kind="image", engine="localQwen",
             isUnsubmittedDraft=True, glossary=glossary)
        for k, glossary in [("A", "edited-term=manual"), ("B", "untouched=manual")]]))
    run.put(data / "image-sessions.json", dict(activeId="a" * 32, sessions=[
        dict(id="a" * 32, draft="edited-image"), dict(id="b" * 32, draft="untouched")]))
    return rows


def get(row, key):
    return next((v for k, v in row.items() if k.lower().replace("_", "") == key.lower()), None)


def verify(path, key, token, deleted):
    def check(doc):
        live = get(doc, "sessions")
        moved = get(doc, "shelved") or []
        if deleted is None:
            matching = [r for r in live if get(r, "id") == key]
            if moved or get(doc, "activeId") != key:
                return False
        else:
            if any(get(r, "id") == key for r in live) or get(doc, "activeId") == key:
                return False
            matching = [get(r, "session") for r in moved if get(r, "deleted") is deleted
                        and get(get(r, "session"), "id") == key]
        return len(matching) == 1 and token in str(matching[0]) and any(
            "untouched" in str(r) for r in live if get(r, "id") != key)
    wait_json(path, check)


def open_manager(c, key, status, selecting):
    c.click("SearchDockButton")
    c.click("HistoryManagerButton")
    if selecting:
        read(c, "HistoryManagerDetail")
        c.select("HistoryManagerSelection", key)
    detail = read(c, "HistoryManagerDetail", "  " + key)
    assert status in detail, detail


def delete(c, area):
    bounds = c.req("interactive-rects")["bounds"]
    if area == "chat":
        c.click("DeleteSessionButton")
    elif area == "video" and "VideoSessionMenuButton" in bounds:
        c.click("VideoSessionMenuButton")
        c.click("DeleteVideoSessionButton")
    elif area == "image" and "DeleteImageSessionButton" in bounds:
        c.click("DeleteImageSessionButton")
    elif area == "hanhua" and "DeleteHanhuaSessionButton" in bounds:
        c.click("DeleteHanhuaSessionButton")
    else:
        c.click("ImageHomeMore" if area == "image" else "StudioHomeMore")
        c.click("StudioHomeDelete")


def history(exe, area):
    tab, file, key, token = AREAS[area]
    with fixture(exe, history_setup) as (c, root, doc, _):
        path = doc.parent / file

        def enter():
            if area != "chat":
                c.click(tab)

        enter()
        for deleted in (False, True):
            if deleted:
                delete(c, area)
                assert choose(c, "cancel")["result"] == "None"
                verify(path, key, token, None)
                delete(c, area)
            else:
                open_manager(c, key, "当前", False)
                c.click("HistoryStorage")
                report = read(c, "HistoryStorageReport", "已核实")
                if area == "chat":
                    assert "6 字节" in report and "shared.txt" in report
                    assert "对话  A" in report and "对话  B" in report
            assert choose(c)["result"] == "Primary"
            verify(path, key, token, deleted)
            restart(c)
            enter()
            verify(path, key, token, deleted)
            open_manager(c, key, "回收站" if deleted else "已归档", True)
            assert choose(c)["result"] == "Primary"
            verify(path, key, token, None)
            assert (root / "shared.txt").read_bytes() == b"source"
            assert _generation_count(_trace(root)) == 0
        return dict(id=key, archive=True, deleteCancel=True, trash=True, reopenedAndRestored=2)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--exe", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--case", choices=["temporary", "memory", *AREAS, "all"], default="all")
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    record = dict(sha256=run.sha(args.exe), cases={}, status="RUNNING")
    try:
        for key in ("temporary", "memory", *AREAS):
            if args.case not in ("all", key):
                continue
            record["current"] = key
            run.put(args.out / "receipt.json", record)
            record["cases"][key] = (temporary(args.exe) if key == "temporary" else
                                    memory(args.exe) if key == "memory" else history(args.exe, key))
        record.update(status="PASS", current=None)
    except Exception:
        record.update(status="FAIL", error=traceback.format_exc())
        raise
    finally:
        run.put(args.out / "receipt.json", record)


if __name__ == "__main__":
    main()
