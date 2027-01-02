"""C04: the four real draft editors in a fresh private root. No Submit or file picker."""
import argparse
from pathlib import Path
import tempfile

import run
from chat_continuity import session
from chat_reference import choose, read
from footer_actions import wait_until
from operations import wait_for_workspace
from window_layout import normal_close


OLD = "人物小舟，半身居中，背景港口。"
NEW = "人物小舟，半身居中，背景雪林。"
OTHER = "乙稿的另一份结局"
IMAGE = "原图 {pic} {{name}}\n背景 雪林"
VIDEO = "旧镜 {id} {pic}\n背景 渡口"
TERMS = "Alice = 小舟\nHarbor = 渡口"


def text(c, name):
    return read(c, name).replace("\r\n", "\n").replace("\r", "\n")


def open_form(c, anchor, item):
    if anchor:
        c.click(anchor)
    c.click(item)
    read(c, "PromptTemplate")
    assert not c.req("dialog-primary-enabled")["enabled"]


def preview(c, before, after):
    c.click("PromptPreview")
    assert text(c, "PromptBefore") == before
    assert text(c, "PromptAfter") == after
    assert c.req("dialog-primary-enabled")["enabled"]


def apply(c):
    assert c.req("dialog-primary-enabled")["enabled"]
    assert choose(c)["result"] == "Primary"


def prepare(root, english):
    data = root / "local-chat/data"
    (data / "ui-language.txt").write_text("en-US" if english else "zh-CN", encoding="utf-8")
    run.put(data / "sessions.json", dict(version=1, activeId="A", sessions=[
        session("A", ["第一份结局", "未选原文甲"], draftInput=OLD),
        session("B", ["第二份结局", "未选原文乙"], draftInput=OTHER)]))
    run.put(data / "chat-instruction-presets.json", [
        dict(Id="instruction-test", Name="保留原件", Instruction="旧指令 {id} {{CLIPBOARD}}")])
    run.put(data / "image-starter-modules.json", dict(Version=1, CreativeDefaults=True,
        BuiltIns={"image-portrait": dict(Name="同名", Prompt="旧模板 {pic} {{name}}", Removed=False)}, Custom=[]))


def chat(c, data, report):
    run.wait_value(c, "MessageInput", OLD)
    original = (data / "chat-instruction-presets.json").read_bytes()
    open_form(c, "MoreActionsButton", "ChatPromptFields")
    c.select("PromptSource", "instruction-test")
    preview(c, OLD, OLD + "\n旧指令 {id} {{CLIPBOARD}}")
    choose(c, "cancel")
    run.wait_value(c, "MessageInput", OLD)
    open_form(c, "MoreActionsButton", "ChatPromptFields")
    c.set_value("PromptName", "背景")
    assert c.req("select-range", "PromptTemplate", "港口")["selected"] == "港口"
    c.click("PromptInsert")
    assert text(c, "PromptValue_0") == "港口"
    # A second selection with a different meaning must not inherit the first value.
    c.set_value("PromptName", "背景")
    original_template = text(c, "PromptTemplate")
    assert c.req("select-range", "PromptTemplate", "小舟")["selected"] == "小舟"
    c.click("PromptInsert")
    assert text(c, "PromptError") and text(c, "PromptTemplate") == original_template
    assert text(c, "PromptValue_0") == "港口"
    c.set_value("PromptValue_0", "")
    c.click("PromptPreview")
    assert text(c, "PromptError") and not c.req("dialog-primary-enabled")["enabled"]
    c.set_value("PromptValue_0", "雪林")
    preview(c, OLD, NEW)
    assert text(c, "PromptDiff") == "− 港口\n+ 雪林"
    c.set_value("PromptValue_0", "试改")
    assert not c.req("dialog-primary-enabled")["enabled"]
    c.set_value("PromptValue_0", "雪林")
    preview(c, OLD, NEW)
    c.set_value("PromptRevisionName", "只改背景")
    c.click("PromptSave")
    versions = run.get(data / "chat-prompt-revisions.json")
    assert len(versions) == 1 and "雪林" not in versions[0]["Template"]
    report["revision"] = versions[0]["Id"]
    apply(c)
    run.wait_value(c, "MessageInput", NEW)
    c.select("SessionPicker", "B")
    run.wait_value(c, "MessageInput", OTHER)
    open_form(c, "MoreActionsButton", "ChatPromptFields")
    assert text(c, "PromptTemplate") == OTHER
    c.select("PromptSource", report["revision"])
    assert text(c, "PromptValue_0") == ""
    c.set_value("PromptTemplate", "晨光，" + text(c, "PromptTemplate"))
    c.click("PromptSave")
    revisions = run.get(data / "chat-prompt-revisions.json")
    assert [v["Version"] for v in revisions] == [2, 1] and revisions[1] == versions[0]
    c.select("PromptSource", revisions[0]["Id"])
    assert text(c, "PromptValue_0") == ""
    c.set_value("PromptValue_0", "山村")
    preview(c, OTHER, OTHER + "\n晨光，" + OLD.replace("港口", "山村"))
    assert "晨光" in text(c, "PromptRevisionDiff")
    choose(c, "cancel")
    run.wait_value(c, "MessageInput", OTHER)
    c.select("SessionPicker", "A")
    run.wait_value(c, "MessageInput", NEW)
    open_form(c, "MoreActionsButton", "ChatPromptFields")
    assert text(c, "PromptValue_0") == "雪林"
    c.click("PromptUndo")
    assert text(c, "PromptAfter") == OLD
    apply(c)
    run.wait_value(c, "MessageInput", OLD)
    open_form(c, "MoreActionsButton", "ChatPromptFields")
    c.select("PromptSource", "sample")
    long_text = 'A $1 "中文" & \\n {{@背景|text}} {pic} 👩‍🎨\n' + "景" * 18000 + "末尾"
    c.set_value("PromptValue_0", long_text)
    c.click("PromptPreview")
    assert long_text in text(c, "PromptAfter")
    choose(c, "cancel")
    run.wait_value(c, "MessageInput", OLD)
    assert original == (data / "chat-instruction-presets.json").read_bytes()
    report["chat"] = "required, exact diff, scoped refill, undo, long literal, cancel"


def other_workspaces(c, data, report):
    original = (data / "image-starter-modules.json").read_bytes()
    c.click("ImageDockButton")
    open_form(c, "ImageHomeMore", "HomePromptFields")
    c.select("PromptSource", "starter-image-portrait")
    assert text(c, "PromptTemplate") == "旧模板 {pic} {{name}}"
    c.set_value("PromptTemplate", "原图 {pic} {{name}}\n背景 {{@背景|textarea:required}}")
    c.click("PromptPreview")
    c.set_value("PromptValue_0", "雪林")
    preview(c, "", IMAGE)
    apply(c)
    assert text(c, "ImagePrompt") == IMAGE
    c.set_value("ImagePrompt", IMAGE + " 手改")
    open_form(c, "ImageHomeMore", "HomePromptFields")
    assert text(c, "PromptTemplate") == IMAGE + " 手改"
    assert "PromptUndo" not in c.req("interactive-rects")["bounds"]
    choose(c, "cancel")
    assert original == (data / "image-starter-modules.json").read_bytes()
    c.click("VideoModeItem")
    open_form(c, "StudioHomeMore", "HomePromptFields")
    c.select("PromptSource", "current")
    c.set_value("PromptTemplate", "旧镜 {id} {pic}\n背景 {{@背景|textarea:required}}")
    c.click("PromptPreview")
    assert text(c, "PromptValue_0") == ""
    c.set_value("PromptValue_0", "渡口")
    preview(c, "", VIDEO)
    apply(c)
    assert text(c, "StudioHomePrompt") == VIDEO
    c.click("BeginVideoStudio")
    c.edit_video_draft()
    assert text(c, "VideoPromptInput") == VIDEO
    open_form(c, "VideoSessionMenuButton", "VideoPromptFields")
    c.select("PromptSource", "phrase-appearanceClause")
    assert "{pic}" in text(c, "PromptTemplate")
    choose(c, "cancel")
    c.click("HanhuaModeItem")
    open_form(c, "StudioHomeMore", "HomePromptFields")
    c.select("PromptSource", "current")
    c.set_value("PromptTemplate", "Alice = 小舟\nHarbor = {{@背景|text:required}}")
    c.click("PromptPreview")
    assert text(c, "PromptValue_0") == ""
    c.set_value("PromptValue_0", "景" * 12001)
    c.click("PromptPreview")
    assert text(c, "PromptError") and not c.req("dialog-primary-enabled")["enabled"]
    c.set_value("PromptValue_0", "渡口")
    preview(c, "", TERMS)
    apply(c)
    assert "BeginHanhuaStudio" in c.req("rects")["bounds"]
    c.click("ImageDockButton")
    assert text(c, "ImagePrompt") == IMAGE + " 手改"
    c.click("ChatModeItem")
    run.wait_value(c, "MessageInput", OLD)
    report["beforeClose"] = [IMAGE + " 手改", VIDEO, TERMS]


def after_close(c, data, report):
    def saved(file, field, expected):
        doc = run.get(data / file)
        matches = [s for s in doc["sessions"] if s.get(field, "").replace("\r\n", "\n").replace("\r", "\n") == expected]
        assert len(matches) == 1, (file, field, len(matches))
        return matches[0]

    first = saved("sessions.json", "draftInput", OLD)
    second = saved("sessions.json", "draftInput", OTHER)
    assert first["id"] == "A" and second["id"] == "B"
    assert [m["content"] for m in first["history"]] == ["第一份结局", "未选原文甲"]
    assert [m["content"] for m in second["history"]] == ["第二份结局", "未选原文乙"]
    revisions = run.get(data / "chat-prompt-revisions.json")
    assert [v["Version"] for v in revisions] == [2, 1] and revisions[1]["Id"] == report["revision"]
    assert all(x not in v["Template"] for x in ("未选原文", OTHER, "山村", "雪林") for v in revisions)
    assert not saved("image-sessions.json", "draft", IMAGE + " 手改").get("prompt")
    assert not saved("video-sessions.json", "draftPrompt", VIDEO).get("lastPrompt")
    glossary = saved("hanhua-sessions.json", "Glossary", TERMS)
    assert not glossary.get("JobId") and not glossary.get("SourcePath")
    assert not (c.dir / "chat-request-body.json").exists()
    report["saved"] = [first["id"], second["id"], glossary["Id"]]


def verify(exe, out, english):
    out.mkdir(parents=True, exist_ok=True)
    report = dict(status="FAIL", sha256=run.sha(exe), english=english)
    name = "PromptFields" + run.uuid.uuid4().hex[:10]
    desk = run.svc.CreateDesktop(name, 0, run.con.MAXIMUM_ALLOWED, None)
    try:
        with tempfile.TemporaryDirectory(prefix="prompt-", dir=out) as folder:
            root = Path(folder)
            data = root / "local-chat/data"
            c = run.Client(exe, root, False, desktop=(name, desk))
            c.extra_env["LOCAL_AI_USER_ROOT"] = str(root / "test-user")
            try:
                c.start(lambda directory: prepare(directory, english))
                wait_for_workspace(c)
                c.resize(1110, 810)
                chat(c, data, report)
                other_workspaces(c, data, report)
                normal_close(c)
                after_close(c, data, report)
                c.start(preserve_settings=True)
                wait_for_workspace(c)
                c.resize(720, 700)
                c.click("ChatModeItem")
                run.wait_value(c, "MessageInput", OLD)
                open_form(c, "MoreActionsButton", "ChatPromptFields")
                c.select("PromptSource", report["revision"])
                assert text(c, "PromptValue_0") == ""
                choose(c, "cancel")
                c.click("HanhuaModeItem")
                wait_until(c, lambda: "BeginHanhuaStudio" not in c.req("rects")["bounds"])
                c.open_hanhua_glossary()
                assert text(c, "HanhuaGlossaryText") == TERMS
                open_form(c, None, "GlossaryPromptFields")
                assert text(c, "PromptTemplate") == TERMS
                choose(c, "cancel")
                c.click("HanhuaGlossaryClose")
                normal_close(c)
                after_close(c, data, report)
                report["status"] = "PASS"
            finally:
                if c.process is not None:
                    c.stop()
    finally:
        run.close_desktop(desk)
        run.put(out / "receipt.json", report)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--exe", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--english", action="store_true")
    args = parser.parse_args()
    verify(args.exe.resolve(), args.out.resolve(), args.english)
