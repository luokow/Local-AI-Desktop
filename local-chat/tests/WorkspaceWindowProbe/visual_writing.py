"""Focused acceptance for visual writing controls on an isolated workspace.

Starts at the ordinary empty chat at 960x740, then restarts against a small
synthetic conversation.  It never opens or writes the user's Local AI data.
"""
import argparse
import hashlib
from pathlib import Path
import traceback

import run
from chat_continuity import find, fixture, session, wait_for_workspace, wait_json
from chat_reference import choose, read
from chat_revision import flat
from footer_actions import wait_until


def _seed(client, root, document):
    """Keep the blank-session entry check separate from data-bearing checks."""
    client.stop()
    note = root / "可预览附件.txt"
    note.write_text("附件正文：保持可预览，重选或移除不应改动输入。\n\n末段也要显示：$9 + 3 = 12$。", encoding="utf-8")
    image = root / "预览图.png"
    # Reuse a packaged PNG rather than hand-writing a tiny encoded sample:
    # native image decoders correctly reject a malformed IDAT checksum.
    packaged = Path(__file__).resolve().parents[2] / "src/QwenLocalChat.WinUI/Assets/AppIconMark.png"
    image.write_bytes(packaged.read_bytes())
    settings_path = root / "local-chat/data/settings.json"
    settings = run.get(settings_path)
    settings["chat_attachments"] = dict(settings.get("chat_attachments", {}), allow_image=True)
    run.put(settings_path, settings)
    excerpt = "可直接加入当前稿的选段。"
    answer = "前文不带走。" + excerpt + "后文也不带走。"
    style = "请沿用这份样文的节奏。"
    seeded = session("A", ["请整理通知。", answer], draftInput="这份输入不能被改写。",
                     # A restored path need not be spelled the way the loader
                     # expands it (e.g. a Windows short temp-directory name).
                     draftAttachmentPaths=[str(root / "local-chat" / ".." / note.name), str(image)],
                     systemInstruction="语气保持简明。")
    def reference(key, title, row, text, purpose):
        return dict(sessionId=key, title=title, row=row, turnId=None, speaker="AI", excerpt=text,
                    digest=hashlib.sha256(text.encode("utf-8")).hexdigest().upper(), purpose=purpose)
    primary = reference("A", "同名测试", 1, excerpt, "decision")
    primary["digest"] = hashlib.sha256(answer.encode("utf-8")).hexdigest().upper()
    primary["additional"] = [reference("B", "写法资料", 3, style, "style")]
    seeded["draftReference"] = primary
    sources = session("B", ["第一问", "无关回答。", "请给写法", style])
    sources["title"] = "写法资料"
    run.put(document, dict(version=1, activeId="A", sessions=[seeded, sources]))
    client.start(preserve_settings=True)
    wait_for_workspace(client)
    client.resize(960, 740)
    return excerpt, answer, note


def verify(client, root, out):
    """Verify the visual-writing essentials using a caller-provided blank client."""
    client.resize(960, 740)
    assert "MessageInput" in client.req("rects")["bounds"], "blank chat must remain usable at 960x740"
    document = root / "local-chat/data/sessions.json"
    excerpt, answer, note = _seed(client, root, document)

    client.shot(out / "writing.png")
    # Compact attachments expose a real preview; neither preview changes input.
    client.click("PreviewChatAttachment_0")
    preview = read(client, "ChatAttachmentPreviewText", "附件正文")
    assert flat(preview) == note.read_text(encoding="utf-8"), "Attachment preview must include all lines and blank rows"
    assert Path(read(client, "ChatAttachmentPath")).samefile(note)
    from overlay_theme import check_dialog_surface
    run.put(out / "text-preview-backdrop.json", check_dialog_surface(client, preview=True))
    client.click("PreviewChatAttachment_1")
    # Dialog content belongs to the transient popup root, not the window root.
    wait_until(client, lambda: "ChatAttachmentPreviewImage" in client.req("interactive-rects")["bounds"])
    assert Path(read(client, "ChatAttachmentPath")).samefile(root / "预览图.png")
    choose(client, "cancel")
    assert read(client, "MessageInput") == "这份输入不能被改写。"

    # A selected reply goes straight into the current draft, retaining the source snapshot.
    client.req("scroll-transcript-bottom")
    assert client.req("select-rich-range", "", excerpt)["selected"] == excerpt
    wait_until(client, lambda: "AddSelectedTextToManuscript" in client.req("interactive-rects")["bounds"])
    client.click("AddSelectedTextToManuscript")
    saved = wait_json(document, lambda d: bool(find(d).get("manuscript", {}).get("parts")))
    part = find(saved)["manuscript"]["parts"][0]
    assert part["text"] == excerpt and part["source"]["excerpt"] == excerpt
    assert [m["content"] for m in find(saved)["history"]] == ["请整理通知。", answer]
    assert find(saved)["draftInput"] == "这份输入不能被改写。"

    # Editing the second source must retain the first source and its distinct use.
    client.click("ReviewChatReferencePart_3")
    client.select("ChatReferencePurpose", "method")
    choose(client)
    revised = wait_json(document, lambda d: find(d).get("draftReference", {}).get("additional", [{}])[0].get("purpose") == "method")
    reference = find(revised)["draftReference"]
    assert reference["purpose"] == "decision" and reference["additional"][0]["purpose"] == "method"
    client.click("RemoveChatReferencePart_3")
    assert not find(wait_json(document, lambda d: not find(d).get("draftReference", {}).get("additional")))["draftReference"].get("additional")

    # The legacy selector remains for keyboard/regression paths; cards add direct source review.
    client.click("ReviewManuscript")
    wait_until(client, lambda: "ManuscriptPartCards" in client.req("interactive-rects")["bounds"])
    cards = client.req("interactive-rects")["bounds"]
    card = next(key for key in cards if key.startswith("ManuscriptPartCard_"))
    assert "ManuscriptPart" in cards and client.info("ManuscriptPartCards")["canDrag"]
    client.req("context-menu-open", card)
    wait_until(client, lambda: "ManuscriptCardCopy_" + part["id"] in client.req("interactive-rects")["bounds"])
    client.click("ManuscriptCardSource_" + part["id"])
    assert read(client, "ManuscriptOriginal") == excerpt
    choose(client, "primary")
    # The pre-existing action remains a separate, keyboard-friendly fallback.
    client.click("ManuscriptSource")
    assert read(client, "ManuscriptOriginal") == excerpt
    choose(client, "primary")
    choose(client, "cancel")

    # The session instruction is editable in place and the context menu exposes one-turn skip.
    client.click("ReviewChatInstruction")
    client.set_value("ChatInstructionSetting", "语气保持简洁，保留日期。")
    assert read(client, "ChatInstructionSetting") == "语气保持简洁，保留日期。"
    client.req("close-flyout", "ChatInstructionButton")
    wait_until(client, lambda: "ChatInstructionSetting" not in client.req("interactive-rects")["bounds"])
    # Closed rebuilds the chip after the popup has left the visual tree.
    # Opening a context menu on the old chip races its replacement.
    wait_until(client, lambda: "简洁" in client.info("ReviewChatInstruction")["accessibleName"])
    client.req("context-menu-open", "ReviewChatInstruction")
    wait_until(client, lambda: client.info("SkipChatInstructionOnce")["enabled"])
    client.click("SkipChatInstructionOnce")
    assert find(wait_json(document, lambda d: "简洁" in find(d).get("systemInstruction", "")))["draftInput"] == "这份输入不能被改写。"
    skipped_name = client.info("ReviewChatInstruction")["accessibleName"]
    assert "下一条已跳过" in skipped_name or "next skipped" in skipped_name
    # The same lightweight shortcut is a cancellation/recovery path before send.
    client.req("context-menu-open", "ReviewChatInstruction")
    wait_until(client, lambda: client.info("SkipChatInstructionOnce")["enabled"])
    client.click("SkipChatInstructionOnce")
    restored_name = client.info("ReviewChatInstruction")["accessibleName"]
    assert "下一条已跳过" not in restored_name and "next skipped" not in restored_name

    result = dict(size=[960, 740], excerpt=excerpt, attachmentPreview=True,
                  sourceSnapshot=True, manuscriptCards=True, instructionEditable=True,
                  preservedInput=True)
    run.put(out / "visual-writing.json", result)
    return result


def focused(exe, out):
    # An empty session is the actual entry point; _seed restarts only inside
    # this isolated fixture so source, attachment and instruction paths are testable.
    with fixture(exe, lambda _: [session("A", [])]) as (client, root, _document, _request):
        return verify(client, root, out)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--exe", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    receipt = dict(status="FAIL", executable=str(args.exe), sha256=run.sha(args.exe))
    try:
        receipt["result"] = focused(args.exe, args.out)
        receipt["status"] = "PASS"
        print("PASS visual-writing", flush=True)
    except Exception:
        receipt["error"] = traceback.format_exc()
        raise
    finally:
        run.put(args.out / "receipt.json", receipt)
