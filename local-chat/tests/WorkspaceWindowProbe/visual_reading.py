"""Reading commands change the active transcript, independently of the source and page preferences."""
import os
from pathlib import Path

import run
from operations import wait_for_workspace
from footer_actions import wait_until


def seed(root):
    document = root / "local-chat/data/sessions.json"
    saved = run.get(document)
    rows = {row["id"]: row for row in saved["sessions"]}
    first, second = rows["chat-history"], rows["chat-same-title"]
    assert first["title"] == second["title"]
    note = root / "甲稿.txt"
    note.write_text("仅甲使用的附件", encoding="utf-8")
    first.update(draftInput="甲原稿", draftAttachmentPaths=[str(note)])
    second["draftInput"] = "乙独立稿"
    run.put(document, saved)


def verify(client, root, out):
    data = root / "local-chat/data"
    path = data / "reading-layout.json"
    document = data / "sessions.json"
    def rows():
        return {row["id"]: row for row in run.get(document)["sessions"]}
    def history(row):
        return [(message["role"], message["content"]) for message in row["history"]]
    initial = rows()
    def check_pair():
        saved = rows()
        first, second = saved["chat-history"], saved["chat-same-title"]
        assert first["draftInput"] == "甲手改稿" and second["draftInput"] == "乙独立稿"
        assert not second.get("draftAttachmentPaths")
        attachment, = first["draftAttachmentPaths"]
        assert Path(attachment).samefile(root / "甲稿.txt")
        for row in (first, second):
            assert history(row) == history(initial[row["id"]])
    def visit(key, draft, attached):
        row = "RailHistory_Chat_" + key
        wait_until(client, lambda: row in client.req("rects")["bounds"])
        client.click(row)
        run.wait_value(client, "MessageInput", draft)
        assert client.req("selected", "SessionPicker")["id"] == key
        wait_until(client, lambda: ("PreviewChatAttachment_0" in client.req("rects")["bounds"]) == attached)
    client.click("ChatModeItem")
    selected = "chat-history"
    visit(selected, "甲原稿", True)
    client.set_value("MessageInput", "甲手改稿")
    def open_editor():
        client.click("MoreActionsButton")
        wait_until(client, lambda: client.info("EditReadingHere")["enabled"])
        client.click("EditReadingHere")
        wait_until(client, lambda: client.info("InlineBodySize")["enabled"])
    def saved_after(edit, expected):
        # MoveFileEx can fail while a reader holds the destination, even with
        # delete sharing. Watch the directory and read only published snapshots.
        def stamp():
            with os.scandir(data) as entries:
                return next(entry.stat().st_mtime_ns for entry in entries if entry.name == path.name)

        previous = stamp()
        edit()

        def published():
            nonlocal previous
            current = stamp()
            if current == previous:
                return False
            previous = current
            return expected(run.get(path))

        wait_until(client, published)

    def adjust(font, spacing):
        open_editor()
        client.req("set", "InlineBodySize", str(font))
        client.req("set", "InlineLineSpacing", str(spacing))
        client.select("InlineReadingWidth", "720")
        saved_after(lambda: client.req("set", "InlineInputSize", "18"),
                    lambda row: row.get("BodyFontSize") == font and row.get("InputFontSize") == 18
                    and row.get("LineSpacingPercent") == spacing and row.get("ChatReadingWidth") == 720)
    original_font = run.get(path).get("BodyFontSize", 17)
    adjust(18, 115)
    saved_after(lambda: client.click("UndoInlineReading"),
                lambda row: row["BodyFontSize"] == original_font)
    adjust(20, 120)
    client.click("FinishInlineReading")
    prefs = run.get(path)
    assert prefs["ChatReadingWidth"] == 720 and prefs["InputFontSize"] == 18
    assert prefs["LineSpacingPercent"] == 120 and prefs["BodyFontSize"] == 20

    # Keep the flyout open across the failed timer write. Editing the next
    # slider must not resubmit the rejected body size.
    open_editor()
    with path.open("rb"):
        client.req("set", "InlineBodySize", "21")
        wait_until(client, lambda: float(client.req("value", "InlineBodySize")["value"]) == 20)
        assert run.get(path) == prefs
    saved_after(lambda: client.req("set", "InlineInputSize", "19"),
                lambda row: row == {**prefs, "InputFontSize": 19})
    saved_after(lambda: client.click("UndoInlineReading"), lambda row: row == prefs)
    assert client.req("selected", "SessionPicker")["id"] == selected
    client.shot(out / "reading.png")
    visit("chat-same-title", "乙独立稿", False)
    visit(selected, "甲手改稿", True)
    wait_until(client, lambda: rows()[selected].get("draftInput") == "甲手改稿")
    check_pair()
    client.stop()
    client.history = False
    client.preserve_reading = True
    client.start(preserve_settings=True)
    wait_for_workspace(client)
    client.resize(960, 740)
    check_pair()
    visit("chat-same-title", "乙独立稿", False)
    visit(selected, "甲手改稿", True)
    assert run.get(path) == prefs
    client.click("SettingsButton")
    client.click("ReadingSettingsSectionItem")
    assert float(client.req("value","ReadingBodyFontSizeSetting")["value"]) == 20
    return {"body": 20, "line": 120, "width": 720, "undo": True, "sameSession": True,
            "failedPreviewRestored": True, "sameTitleDraftsAndAttachment": True}

