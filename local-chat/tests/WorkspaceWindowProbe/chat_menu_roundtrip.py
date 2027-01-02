"""Private-window chat menu comparison; no generation or external calls."""
import argparse
import shutil
from pathlib import Path
import traceback
import run
from chat_continuity import fixture, session, find, wait_json
from chat_reference import choose, read, select
from operations import wait_for_workspace


def exercise(exe, layout, english, compact, out):
    snippet = "北楼按十六点开会"
    draft = "未发送：只改选中的两句。"
    def configure(root):
        data = root / "local-chat/data"
        data.mkdir(parents=True, exist_ok=True)
        (data / "ui-language.txt").write_text("en-US" if english else "zh-CN", encoding="utf-8")
        return [session("A", []), session("B", ["会议在哪？", "背景不选。" + snippet + "尾句不选。"])]
    with fixture(exe, configure) as (c, root, doc, req):
        if compact: c.resize(500, 720)
        c.click("MoreActionsButton")
        visible = c.req("interactive-rects")["bounds"]
        assert ("ChatReferencesGroup" in visible) == (layout == "grouped"), visible.keys()
        assert "ChatManuscriptMenuButton" in visible
        menu, = [p for p in c.req("open-tooltips")["popups"] if p["isOpen"]
                 and "ChatManuscriptMenuButton" in p.get("menuItemIds", [])]
        first = [item for item in menu["menuItemIds"] if item in visible]
        assert len(first) == len(set(first)) and "ChatPromptFields" in first and "EditReadingHere" in first
        c.req("capture-overlay", "MenuFlyoutPresenter")
        shutil.copyfile(c.dir / "frame.png", out)
        if layout == "grouped":
            assert first[0] == "ChatManuscriptMenuButton", first
            assert not {"ReferenceHistoryButton", "ChatRuleMenuButton", "VoiceReadInput", "ChatApiMenu"}.intersection(first)
            for group in ("ChatReferencesGroup", "ChatWritingGroup", "ChatVoiceGroup", "ChatSessionGroup"):
                assert group in visible
            c.expose_chat_menu_item("VoiceReadInput")
            assert not c.info("VoiceReadInput")["enabled"]
            c.window_key(27)
            assert "ChatVoiceGroup" in c.req("interactive-rects")["bounds"]
        c.expose_chat_menu_item("ReferenceHistoryButton")
        c.click("ReferenceHistoryButton")
        c.set_value("ChatReferenceQuery", snippet)
        read(c, "ChatReferenceText", snippet)
        select(c, snippet)
        choose(c)
        c.set_value("MessageInput", draft)
        saved = wait_json(doc, lambda d: find(d).get("draftInput") == draft and find(d).get("draftReference"))
        before = find(saved)["draftReference"]
        assert before["excerpt"] == snippet and before["sessionId"] == "B", before
        c.click("MoreActionsButton")
        c.click("ChatManuscriptMenuButton")
        read(c, "ManuscriptBody")
        choose(c, "cancel")
        c.click("ImageDockButton")
        c.click("ImageBack")
        assert read(c, "MessageInput") == draft
        for nav in ("VideoModeItem", "HanhuaModeItem"):
            c.click(nav)
            c.click("ChatModeItem")
            assert read(c, "MessageInput") == draft
        c.click("SettingsButton")
        c.click("CloseSettingsButton")
        assert read(c, "MessageInput") == draft
        after = wait_json(doc, lambda d: find(d).get("draftInput") == draft)
        assert find(after).get("draftReference") == before
        assert not req.exists()
        c.click("ChatInputInfoButton")
        assert read(c, "ChatSendKeyHint")
        c.window_key(27)
        return {"topLevel": first, "topLevelCount": len(first), "referencePreserved": True, "chatRequest": False,
                "language": "en-US" if english else "zh-CN", "compact": compact, "layout": layout}

if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--exe", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--layout", choices=("direct", "grouped"), required=True)
    args = parser.parse_args(); args.out.mkdir(parents=True, exist_ok=True)
    result = {"status": "FAIL", "executable": str(args.exe), "sha256": run.sha(args.exe), "cases": {}}
    try:
        for english, compact in ((False, False), (False, True), (True, True)):
            key = ("en" if english else "zh") + ("-compact" if compact else "-wide")
            result["cases"][key] = exercise(args.exe, args.layout, english, compact, args.out / (key + ".png"))
        result["status"] = "PASS"
    except Exception:
        result["error"] = traceback.format_exc()
        raise
    finally:
        run.put(args.out / "receipt.json", result)
