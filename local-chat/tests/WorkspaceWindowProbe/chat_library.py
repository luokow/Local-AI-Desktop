"""Run on the isolated candidate only. Real pickers + loopback, no user files or model."""
from pathlib import Path
from zipfile import ZipFile

import run
from chat_continuity import committed, find, fixture, menu_item, request, restart, run_cases, session
from chat_reference import choose, read


def open_library(client):
    menu_item(client, "MoreActionsButton", "ChatDocumentLibrary", "本机资料夹…")
    client.click("ChatDocumentLibrary")
    read(client, "LibrarySource")


def folder(exe):
    def setup(root):
        for branch, line in [("甲", "甲结局在海边"), ("乙", "乙结局在山上")]:
            path = root / "小说" / branch / "结局.txt"
            path.parent.mkdir(parents=True)
            path.write_text("之前的未选原文\n" + line + "\n另一句", encoding="utf-8")
        return [session("A", [], draftInput="他们在哪里见面？"), session("B", [], draftInput="另一份稿")]

    with fixture(exe, setup) as (c, root, doc, req):
        base = root / "小说"
        source = base / "甲" / "结局.txt"
        before = source.read_bytes()
        open_library(c)
        c.click("LibraryFolder")
        assert run.drive_native_folder_picker(c, base) == "selected"
        read(c, "LibraryStatus", "匹配 2 份")
        c.set_value("LibraryQuery", "甲结局")
        read(c, "LibraryLocation", "甲\\结局.txt")
        assert read(c, "LibraryCopy", "甲结局") == "甲结局在海边"
        c.set_value("LibraryCopy", "不外发的前缀。码头见面。另有后文。")
        assert not c.req("dialog-primary-enabled")["enabled"]
        c.click("LibrarySave")
        read(c, "LibraryStatus", "已保存本机副本")
        assert read(c, "LibraryOriginal") == "甲结局在海边"
        assert source.read_bytes() == before and not req.exists()
        choose(c, "cancel")
        assert not find(run.get(doc)).get("draftAttachmentPaths")
        restart(c)
        open_library(c)
        read(c, "LibrarySource", str(base))
        c.click("LibraryRefresh")
        read(c, "LibraryStatus", "匹配 2 份")
        c.set_value("LibraryQuery", "码头")
        read(c, "LibraryCopy", "码头见面。")
        assert c.req("select-range", "LibraryCopy", "码头见面。")["selected"] == "码头见面。"
        choose(c)
        draft = committed(doc, lambda row: len(row.get("draftAttachmentPaths", [])) == 1)
        snapshot = Path(draft["draftAttachmentPaths"][0])
        assert snapshot.read_text(encoding="utf-8") == "码头见面。" and "L2" in snapshot.name
        source.write_text("新版去桥边", encoding="utf-8")
        open_library(c)
        c.click("LibraryRefresh")
        read(c, "LibraryStatus", "匹配 2 份")
        c.set_value("LibraryQuery", "新版")
        read(c, "LibraryLocation", "原件已更新")
        read(c, "LibraryPrevious", "码头见面。")
        assert read(c, "LibraryCopy") == "新版去桥边"
        choose(c, "cancel")
        c.select("SessionPicker", "B")
        run.wait_value(c, "MessageInput", "另一份稿")
        assert not find(run.get(doc), "B").get("draftAttachmentPaths") and not req.exists()
        c.select("SessionPicker", "A")
        run.wait_value(c, "MessageInput", "他们在哪里见面？")
        restart(c)
        c.click("PreviewChatAttachment_0")
        assert read(c, "ChatAttachmentPreviewText") == "码头见面。"
        choose(c, "cancel")
        (root / "reply-to-chat").touch()
        c.click("SendButton")
        wire = request(req)
        assert "码头见面。" in wire[-1]["content"]
        for secret in ("新版去桥边", "未选原文", "不外发的前缀", "另有后文", "甲结局", "乙结局", str(base)):
            assert all(secret not in item["content"] for item in wire), secret
        record = committed(doc, lambda row: len(row["history"]) == 2)["history"][0]
        location, = record["sources"]["files"]
        assert location["name"] == snapshot.name
        assert record["content"][location["offset"]:][:location["length"]] == "码头见面。"
        restart(c)
        c.click("AnswerEvidenceButton_" + record["turnId"])
        read(c, "AnswerEvidenceBody", snapshot.name)
        c.click("LibraryEvidence_0")
        assert read(c, "LibraryEvidenceText_0", "码头见面。") == "码头见面。"
        choose(c, "cancel")
        return dict(filename=snapshot.name, selection="码头见面。", received=wire[-1]["content"],
                    unchanged=True, retainedOldEdit=True, source=location)


def office(exe):
    def setup(root):
        with ZipFile(root / "草稿.docx", "w") as doc:
            doc.writestr("word/document.xml", '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
                         '<w:body><w:p><w:r><w:t>未选开头</w:t></w:r></w:p>'
                         '<w:p><w:r><w:t>最后</w:t></w:r><w:r><w:t>一句</w:t></w:r></w:p></w:body></w:document>')
        return [session("A", [], draftInput="读一句")]

    with fixture(exe, setup) as (c, root, doc, req):
        source = root / "草稿.docx"
        c.click("AttachChatFileButton")
        assert run.drive_native_file_picker(c, source) == "selected"
        committed(doc, lambda row: row.get("draftAttachmentPaths") == [str(source)])
        c.click("PreviewChatAttachment_0")
        read(c, "ChatAttachmentPreviewText", "[¶2] 最后一句")
        choose(c, "secondary")
        read(c, "LibraryStatus", "匹配 1 份")
        c.set_value("LibraryQuery", "最后一句")
        read(c, "LibraryCopy", "最后一句")
        choose(c)
        revised = committed(doc, lambda row: len(row.get("draftAttachmentPaths", [])) == 1 and row["draftAttachmentPaths"][0] != str(source))
        path, = revised["draftAttachmentPaths"]
        assert Path(path).read_text(encoding="utf-8") == "最后一句" and not req.exists()
        c.click("RemoveChatAttachment_0")
        committed(doc, lambda row: not row.get("draftAttachmentPaths"))
        c.set_value("MessageInput", "2+3？")
        (root / "reply-to-chat").touch()
        c.click("SendButton")
        actual = request(req)[-1]["content"]
        assert actual == "2+3？", actual
        return dict(singleAttachment=True, ordinaryQuestion=actual)


def scan(exe):
    """Blank page must not become a guessed quote. Manual fallback must persist."""
    from PIL import Image

    def setup(root):
        Image.new("RGB", (600, 180), "white").save(root / "空白页.png")
        return [session("A", [], draftInput="请核对")]

    with fixture(exe, setup) as (c, root, doc, req):
        path = root / "空白页.png"
        before = path.read_bytes()
        open_library(c)
        c.click("LibraryFile")
        assert run.drive_native_file_picker(c, path) == "selected"
        read(c, "LibraryStatus", "没有可提取文字")
        c.click("LibraryOcr")
        status = read(c, "LibraryStatus", "识别失败", seconds=30)
        assert not c.req("dialog-primary-enabled")["enabled"]
        c.set_value("LibraryCopy", "手工录入的校正版")
        c.click("LibrarySave")
        read(c, "LibraryStatus", "已保存本机副本")
        choose(c, "cancel")
        restart(c)
        open_library(c)
        c.click("LibraryRefresh")
        assert read(c, "LibraryCopy", "手工录入") == "手工录入的校正版"
        choose(c, "secondary")
        draft = committed(doc, lambda row: len(row.get("draftAttachmentPaths", [])) == 1)
        content = Path(draft["draftAttachmentPaths"][0]).read_text(encoding="utf-8")
        assert "手工录入的校正版" in content and "P1" in content
        assert path.read_bytes() == before and not req.exists()
        return dict(blankOrUnavailable=status, manualText=content, originalUnchanged=True)


if __name__ == "__main__":
    run_cases({"folder": folder, "office": office, "scan": scan})
