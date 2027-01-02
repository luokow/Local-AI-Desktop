"""Use the existing private chat fixture and its local recording endpoint only."""
import run
from chat_continuity import find, fixture, request, restart, run_cases, session, wait_json
from chat_manuscript import open_book
from chat_reference import choose, read
from footer_actions import wait_until

FIRST = "第一章 出发\r\n\r\n　清晨，只有她一个人。\n\n"
SECOND = "## 第二章 入夜\n\n披上蓝斗篷。\r\n\r\n"
LAST = "第三章 结局\n甲结局"
ALT = "第三章 结局\n乙结局手改"


def setup(root):
    (root / "原稿.md").write_bytes((FIRST + SECOND + LAST).encode("utf-8-sig"))
    return [session("A", ["先写结局", "未来剧透"], draftInput="甲未发"),
            session("B", ["同名对照", "乙旧回复"], draftInput="乙未发")]


def chapters(c, key=None):
    open_book(c)
    c.click("ManuscriptChapters")
    if key is None:
        c.set_value("BookWorkName", "渡船")
    else:
        c.select("BookWork", key)
    choose(c)
    wait_until(c, lambda: c.info("BookImport")["enabled"])


def import_book(c, root, doc):
    chapters(c)
    ledger = doc.with_name("creative-studio.json")
    empty = run.get(ledger)
    c.click("BookImport")
    run.drive_native_file_picker(c, root / "原稿.md")
    read(c, "BookPreview", "清晨")
    choose(c, "cancel")
    read(c, "BookStatus", "拆章")
    assert run.get(ledger) == empty
    c.click("BookImport")
    run.drive_native_file_picker(c, root / "原稿.md")
    read(c, "BookPreview", "清晨")
    choose(c)
    read(c, "BookText", "清晨")
    work = run.get(ledger)["works"][0]
    assert [ch["text"] for ch in work["chapters"]] == [FIRST, SECOND, LAST]
    assert all(not ch["final"] for ch in work["chapters"])
    return ledger, work


def mark_final(c, key, previous=None):
    c.select("BookChapter", key)
    c.click("BookLinks")
    if previous:
        c.select("BookPrevious", previous)
    assert c.req("check", "BookFinal", "toggle")["isChecked"]
    choose(c)
    read(c, "BookOrigin", "定稿")


def assembly(exe):
    with fixture(exe, setup) as (c, root, doc, req):
        ledger, work = import_book(c, root, doc)
        first, middle, end = [ch["id"] for ch in work["chapters"]]
        mark_final(c, first)
        mark_final(c, end, first)
        c.click("BookEdit")
        read(c, "ManuscriptEdit", "甲结局")
        c.set_value("ManuscriptEdit", ALT)
        choose(c)
        read(c, "BookText", "乙结局手改")
        after = run.get(ledger)["works"][0]["chapters"]
        assert after[2]["text"] == LAST and after[3]["parentId"] == end and not after[3]["final"]
        alternate = after[3]["id"]
        mark_final(c, alternate, first)
        c.click("BookArrange")
        c.click("BookFinals")
        c.select("BookOrder", alternate)
        for _ in range(3):
            c.click("BookUp")
        read(c, "BookOrderBody", "乙结局手改")
        choose(c, "secondary")
        target = root / "选定章节.md"
        run.drive_native_file_picker(c, target, saving=True)
        read(c, "BookExportStatus", str(target), seconds=15)
        assert target.read_bytes().decode("utf-8") == ALT + "\r\n" + FIRST
        choose(c)
        read(c, "BookText", "乙结局手改")
        choose(c, "cancel")
        choose(c, "cancel")
        assert read(c, "MessageInput") == "甲未发"
        c.select("SessionPicker", "B")
        wait_json(doc, lambda d: d["activeId"] == "B")
        restart(c)
        assert c.req("selected", "SessionPicker")["id"] == "B"
        chapters(c, work["id"])
        read(c, "BookText", "乙结局手改")
        saved = run.get(ledger)["works"][0]["chapters"]
        assert [ch["id"] for ch in saved] == [alternate, first, middle, end]
        assert [ch["id"] for ch in saved if ch["include"]] == [alternate, first]
        assert saved[0]["previousId"] == first and not saved[3]["final"]
        assert saved[3]["text"] == LAST and not req.exists()
        assert (root / "原稿.md").read_bytes() == (FIRST + SECOND + LAST).encode("utf-8-sig")
        assert find(run.get(doc), "B")["draftInput"] == "乙未发"
        return dict(sourceUnchanged=True, exported=target.read_bytes().decode(), selected=[alternate, first],
                    original=end, reopenedFrom="B", noRequest=True)


def context(exe):
    with fixture(exe, setup) as (c, root, doc, req):
        ledger, work = import_book(c, root, doc)
        first, middle, end = [ch["id"] for ch in work["chapters"]]
        mark_final(c, first)
        c.select("BookChapter", middle)
        assert c.req("select-range", "BookText", "蓝斗篷")["selected"] == "蓝斗篷"
        c.click("BookKeep")
        assert read(c, "StudioOnlyChapter") == "2"
        c.select("StudioKind", "Outfit")
        c.set_value("StudioItemName", "斗篷")
        choose(c)
        read(c, "StudioChapterScope", "2")
        pick = run.get(ledger)["works"][0]["items"][0]["versions"][0]
        assert pick["source"]["text"] == "蓝斗篷" and pick["source"]["onlyChapter"] == 2
        choose(c, "cancel")
        c.click("BookLinks")
        c.select("BookPrevious", first)
        c.select("BookPin_" + pick["id"], "1")
        choose(c)
        read(c, "BookStatus", "v1")
        assert c.req("select-range", "BookText", "披上蓝斗篷")["selected"] == "披上蓝斗篷"
        c.click("BookKeep")
        read(c, "StudioOnlyChapter", "2")
        c.select("StudioKind", "Outfit")
        c.select("StudioAppend", pick["id"])
        c.set_value("StudioItemName", "斗篷改名")
        choose(c)
        read(c, "StudioChapterUse_" + middle, "v1")
        choose(c)
        read(c, "StudioChapterUse_" + middle, "现为 v2")
        c.click("StudioFindOriginal")
        read(c, "BookText", "披上蓝斗篷")
        choose(c, "cancel")
        read(c, "BookStatus", "现为 v2")
        c.select("BookChapter", end)
        c.click("BookLinks")
        read(c, "BookExcluded_" + pick["id"], "斗篷")
        choose(c, "cancel")
        c.select("BookChapter", middle)
        c.click("BookWrite")
        check = read(c, "BookContext", "清晨")
        assert "斗篷 · v1" in check and "斗篷改名" not in check and "甲结局" not in check
        choose(c, "cancel")
        assert not req.exists()
        c.select("BookChapter", first)
        c.click("BookWrite")
        read(c, "BookContext", "清晨")
        c.set_value("BookInstruction", "倒写第一章")
        (root / "reply-to-chat").touch()
        choose(c)
        sent = request(req)
        assert len(sent) == 2 and sent[0]["role"] == "system" and "清晨" in sent[0]["content"]
        assert sent[-1]["content"] == "倒写第一章"
        assert all(word not in str(sent) for word in ("甲未发", "未来剧透", "结局", "斗篷", "乙旧回复"))
        state = wait_json(doc, lambda d: len(find(d)["history"]) == 4)
        assert find(state)["draftInput"] == "甲未发" and find(state)["history"][1]["content"] == "未来剧透"
        return dict(sent=sent, pinned=pick["id"], originalChatPreserved=True, cancelledBeforeSend=True)


if __name__ == "__main__":
    run_cases(dict(assembly=assembly, context=context))
