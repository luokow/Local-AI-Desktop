"""Private-window acceptance for per-answer memory evidence.

This deliberately uses the existing loopback model fixture.  It proves what the
client actually sends and what a person can reopen from a completed answer; it
does not claim that the fixture's canned text is a model-quality judgement.
"""
import argparse
import time
import traceback
from pathlib import Path

import run
from chat_continuity import find, fixture, request, restart, session, wait_json
from chat_reference import choose, read


ORDINARY_FIRST = "给我两个辨认云层的小办法。"
ORDINARY_FOLLOW = "那第二个适合傍晚吗？"
SILVER = "《潮声》的林夏留银白色长发。"
BLACK = "第三章临时写成黑发，只限第三章。"
CHAPTER_FOUR = "请续写第四章，林夏从码头回来。"
WHY = "你为什么这么写？"
PDF = "周报默认导出 PDF。"
TEXT = "本周临时改为纯文本，不改变默认格式。"
WEEKLY = "本周周报按什么格式交？"


def _trace(root):
    path = root / "chat-service-requests.txt"
    return path.read_text(encoding="utf-8").splitlines() if path.exists() else []


def _generation_count(lines):
    return lines.count("/v1/chat/completions")


def _require_control(c, identifier):
    bounds = c.req("interactive-rects")["bounds"]
    assert identifier in bounds, f"missing UIA AutomationId {identifier}; found {sorted(bounds)}"
    return identifier


def _last_answer_control(c, prefix):
    """Recycled rows can remain in the tree while the next answer is still off screen."""
    saved = run.get(c.dir / "local-chat/data/sessions.json")
    tail = find(saved, saved["activeId"])["history"][-1]
    assert tail["role"] == "assistant" and tail.get("turnId"), "missing saved assistant turn"
    key = prefix + "_" + tail["turnId"]

    def available():
        bounds = c.req("rects")["bounds"]
        view, row = bounds.get("TranscriptList"), bounds.get(key)
        return (view and row and row["h"] > 0 and row["w"] > 0 and
                all(view[axis] <= row[axis] + row[size] / 2 < view[axis] + view[size]
                    for axis, size in (("x", "w"), ("y", "h"))))

    if not available():
        c.req("scroll-transcript-bottom")
        end = time.monotonic() + 5
        while not available():
            assert time.monotonic() < end, f"missing visible UIA AutomationId {key}"
            time.sleep(.04)
    return key


def _no_dialog(c):
    try:
        c.req("dialog-primary-enabled")
    except RuntimeError:
        c.ensure_running()
        return
    raise AssertionError("evidence dialog remained open")


def _require_dialog(c):
    try:
        return c.req("dialog-primary-enabled")
    except RuntimeError as error:
        raise AssertionError("expected ChatDialog for answer evidence") from error


def _visible_answer(c, text, seconds=5):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if c.req("contains", text)["contains"]:
            return time.monotonic()
        time.sleep(.04)
    raise AssertionError(f"reply did not become visible: {text!r}")


def _send(c, root, doc, prompt, previous_messages, *, answer="private-window-ok"):
    """Submit exactly once, then release the existing fake server after recording wire data."""
    req = root / "chat-request-body.json"
    before = _trace(root)
    req.unlink(missing_ok=True)
    (root / "chat-test-window").write_text("8192", encoding="ascii")
    (root / "reply-to-chat").unlink(missing_ok=True)
    answer += "-" + str(previous_messages)
    run.put(root / "private-advice-response.json",
            {"choices":[{"message":{"role":"assistant","content":answer},"finish_reason":"stop"}]})
    c.set_value("MessageInput", prompt)
    sent_at = time.monotonic()
    c.req("click", "SendButton")
    wire = request(req)
    after_request = time.monotonic()
    assert wire[-1] == {"role": "user", "content": prompt}, wire
    during = _trace(root)[len(before):]
    assert _generation_count(during) == 1, during
    (root / "reply-to-chat").touch()
    visible_at = _visible_answer(c, answer)
    saved = find(wait_json(doc, lambda data: len(find(data)["history"]) == previous_messages + 2))
    completed_at = time.monotonic()
    assert saved["history"][-2]["content"] == prompt, saved
    assert saved["history"][-1]["content"] == answer, saved
    assert _generation_count(_trace(root)[len(before):]) == 1
    return {
        "prompt": prompt,
        "wire": wire,
        "generationCalls": _generation_count(during),
        "sentSeconds": round(after_request - sent_at, 4),
        "firstSegmentSeconds": round(visible_at - sent_at, 4),
        "completeSeconds": round(completed_at - sent_at, 4),
    }


def _evidence(c, required, forbidden=()):
    button = _last_answer_control(c, "AnswerEvidenceButton")
    c.click(button)
    _require_dialog(c)
    _require_control(c, "AnswerEvidenceBody")
    body = read(c, "AnswerEvidenceBody")
    for text in required:
        assert text in body, (text, body)
    for text in forbidden:
        assert text not in body, (text, body)
    return button, body


def _assert_read_only(c, original):
    try:
        c.set_value("AnswerEvidenceBody", "probe must not alter evidence")
    except RuntimeError:
        return
    raise AssertionError("AnswerEvidenceBody accepted an edit")


def _ask_for_basis(c, root, required):
    """The recognised why-question opens a local dialog and sends no completion."""
    req = root / "chat-request-body.json"
    before = _trace(root)
    req.unlink(missing_ok=True)
    c.set_value("MessageInput", WHY)
    c.click("SendButton")
    _require_dialog(c)
    _require_control(c, "AnswerEvidenceBody")
    body = read(c, "AnswerEvidenceBody")
    for text in required:
        assert text in body, (text, body)
    _assert_read_only(c, body)
    assert _trace(root) == before and not req.exists(), "why-question started a generation request"
    choose(c, "cancel")
    _no_dialog(c)
    return body


def ordinary(exe):
    """A no-memory normal question and natural follow-up remain one generation each."""
    with fixture(exe, lambda _: [session("A", [])]) as (c, root, doc, _):
        first = _send(c, root, doc, ORDINARY_FIRST, 0)
        second = _send(c, root, doc, ORDINARY_FOLLOW, 2)
        contents = [message["content"] for message in second["wire"]]
        assert contents == [ORDINARY_FIRST, "private-window-ok-0", ORDINARY_FOLLOW], second["wire"]
        assert not any("记忆依据" in text or "AnswerEvidence" in text for text in contents), contents
        return {"first": first, "follow": second, "noExtraGeneration": True}


def creative(exe):
    """Chapter-local exception must not erase the work's retained character setting."""
    history = [SILVER, "记下了。", BLACK, "仅第三章采用。"]
    with fixture(exe, lambda _: [session("A", history)]) as (c, root, doc, _):
        generated = _send(c, root, doc, CHAPTER_FOUR, len(history))
        wire_text = "\n".join(message["content"] for message in generated["wire"])
        assert SILVER in wire_text and BLACK in wire_text and CHAPTER_FOUR in wire_text, wire_text
        system = "\n".join(message["content"] for message in generated["wire"] if message["role"]=="system")
        assert "林夏：银白色长发" in system and "黑发" not in system, system
        button, before = _evidence(c, (SILVER, BLACK, CHAPTER_FOUR))
        _assert_read_only(c, before)

        # These are client-only operations.  A click that silently sends another
        # model request is a regression even if the final prose looks plausible.
        request_lines = _trace(root)
        _require_control(c, "AnswerEvidenceIgnore")
        _require_control(c, "AnswerEvidenceCorrect")
        c.click("AnswerEvidenceIgnore")
        _no_dialog(c)
        chip = _require_control(c, "AnswerEvidenceSkipChip")
        ignored = c.info(chip)["accessibleName"]
        assert _trace(root) == request_lines, "ignore started a generation request"
        c.click(chip)
        assert "AnswerEvidenceSkipChip" not in c.req("rects")["bounds"], "skip chip did not undo the one-time ignore"
        assert _trace(root) == request_lines, "undoing ignore started a generation request"

        _, reopened_before_correct = _evidence(c, (SILVER, BLACK, CHAPTER_FOUR))
        c.click("AnswerEvidenceCorrect")
        _no_dialog(c)
        corrected = c.req("value", "MessageInput")["value"]
        assert corrected.strip(), "correct did not place an editable correction draft in the composer"
        c.set_value("MessageInput", corrected + "（仅验证可编辑，不发送）")
        assert c.req("value", "MessageInput")["value"].endswith("不发送）")
        assert _trace(root) == request_lines, "correct started a generation request"

        restart(c)
        reopened_button, reopened = _evidence(c, (SILVER, BLACK, CHAPTER_FOUR))
        choose(c, "cancel")
        why_body = _ask_for_basis(c, root, (SILVER, BLACK, CHAPTER_FOUR))
        # The local panel must expose recorded text, not invent a model rationale.
        assert "private-window-ok" not in why_body, why_body
        return {"chapterFour": generated, "answerEvidenceButton": button, "evidence": before,
                "ignoredChip": ignored, "correctedDraft": corrected, "reopenedButton": reopened_button,
                "reopened": reopened, "whyEvidence": why_body, "whyGenerationCalls": 0}


def weekly(exe):
    """A temporary weekly exception is traceable back to the original default."""
    history = [PDF, "默认已保存。", TEXT, "本周按纯文本。"]
    with fixture(exe, lambda _: [session("A", history)]) as (c, root, doc, _):
        generated = _send(c, root, doc, WEEKLY, len(history))
        wire_text = "\n".join(message["content"] for message in generated["wire"])
        assert PDF in wire_text and TEXT in wire_text and WEEKLY in wire_text, wire_text
        button, body = _evidence(c, (PDF, TEXT, WEEKLY))
        choose(c, "cancel")
        restart(c)
        reopened_button, reopened = _evidence(c, (PDF, TEXT, WEEKLY))
        choose(c, "cancel")
        _evidence(c, (PDF, TEXT, WEEKLY))
        c.click("AnswerEvidenceIgnore")
        _no_dialog(c)
        _require_control(c, "AnswerEvidenceSkipChip")
        once = _send(c, root, doc, "请只说一句问候。", len(history) + 2)
        assert [m["content"] for m in once["wire"]] == [once["prompt"]], once
        assert "AnswerEvidenceSkipChip" not in c.req("rects")["bounds"]
        _, ignored_body = _evidence(c, ("本次已忽略", once["prompt"]), (PDF, TEXT, WEEKLY))
        choose(c, "cancel")
        restored = _send(c, root, doc, "回到前面的周报。", len(history) + 4)
        assert all(x in [m["content"] for m in restored["wire"]] for x in (PDF, TEXT, WEEKLY, once["prompt"])), restored
        return {"weekly": generated, "answerEvidenceButton": button, "evidence": body,
                "reopenedButton": reopened_button, "reopened": reopened,
                "ignoredOnce": once, "ignoredEvidence": ignored_body, "restored": restored,
                "proofScope": "same-session sent history only; no cross-session MCP claim"}


def transfer(exe):
    from product_transfer import configure, video_document, saved_video, new_video
    # Replay the exact saved pair (including the reply's evidence) on a short
    # branch so the existing SendReplyTo... buttons have unambiguous IDs.
    with fixture(exe, lambda _: [session("A", [SILVER, "已确认。", BLACK, "仅此章。"])]) as (c, root, doc, _):
        generated = _send(c, root, doc, CHAPTER_FOUR, 4, answer="林夏走出码头。")
        branch = find(run.get(doc))
        for key in ("history", "transcript"):
            branch[key] = branch[key][-2:]
        text = branch["history"][-1]["content"]
        message = branch["history"][-1]
        assert "evidence" not in message and branch["answerEvidence"][message["turnId"]]["Items"], branch
    def setup(directory):
        configure(directory)
        branch["draftInput"] = "原对话尚未发送的草稿"
        return [branch]
    results = {"source": text, "chapterFour": generated, "replay": "saved pair"}
    for target in ("Image", "Video"):
        with fixture(exe, setup) as (c, root, doc, req):
            c.click("SendReplyTo" + target)
            if target == "Video":
                data = saved_video(video_document(root), lambda s: text in s.get("draftPrompt", ""))
                current = new_video(data)
                draft, ref = current["draftPrompt"], current["draftChatSource"]
                assert current["durationSeconds"] == 8
                assert any(s.get("draftPrompt") == "原视频稿不可被替换" for s in data["sessions"])
            else:
                data = wait_json(doc.parent / "image-sessions.json", lambda d: any(text in s.get("draft", "") for s in d["sessions"]))
                current = new_video(data)
                draft, ref = current["draft"], current["chatSource"]
                assert current["state"] == "Draft"
            assert "林夏：银白色长发" in draft and "黑发" not in draft and text in draft, draft
            assert ref["excerpt"] == text and ref["sessionId"] == "A", ref
            assert not req.exists() and _generation_count(_trace(root)) == 0
            assert find(run.get(doc))["draftInput"] == branch["draftInput"]
            results[target] = {"draft": draft, "source": ref, "generationCalls": 0}
    return results


CASES = {"ordinary": ordinary, "creative": creative, "weekly": weekly, "transfer": transfer}


def run_suite(exe, selected, results):
    for name, test in CASES.items():
        if selected == "chat" and name == "transfer": continue
        if selected and selected not in ("chat", name):
            continue
        results[name] = test(exe)
        print("PASS", name, flush=True)
    return results


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--exe", type=Path, required=True, help="candidate executable")
    parser.add_argument("--baseline-exe", type=Path, help="optional .104 executable; ordinary case only")
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--case", choices=[*CASES,"chat"])
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    receipt = {"status": "FAIL", "candidate": str(args.exe), "cases": {}}
    try:
        if args.baseline_exe:
            if args.case and args.case not in ("chat", "ordinary"):
                parser.error("--baseline-exe only compares the ordinary no-memory case")
            receipt["baseline"] = str(args.baseline_exe)
            receipt["baselineOrdinary"] = ordinary(args.baseline_exe)
        run_suite(args.exe, args.case, receipt["cases"])
        receipt["status"] = "PASS"
    except BaseException:
        receipt["error"] = traceback.format_exc()
        raise
    finally:
        run.put(args.out / "receipt.json", receipt)


if __name__ == "__main__":
    main()
