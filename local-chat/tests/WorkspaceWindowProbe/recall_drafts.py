"""Exercise a private, already-running Client. Only submitted history is seeded.

Use --exe and --out for the private-window roundtrip, or call the individual
checks on a caller-owned Client. The test never submits anything for generation.
"""
from pathlib import Path
import time

import run


OLD = "雨巷 + [旧]"
A = "A未发·桥灯"
B = "B未发·雨巷"
EDITED = OLD + "·编辑"
CHAT = ("MessageInput", "SessionPicker", "sessions.json", "draftInput")
VIDEO = ("VideoPromptInput", "VideoSessionPicker", "video-sessions.json", "draftPrompt")


def configure_video(directory):
    run.put(Path(directory) / "local-chat/data/video-sessions.json",
            dict(version=1, activeId="B", sessions=[
                dict(id="A", title="风铃", draftPrompt=A, lastPrompt=OLD, conditioningMode="text"),
                dict(id="B", title="风铃", draftPrompt=B, conditioningMode="text"),
                dict(id="slots", title="分栏对照", draftPrompt="原镜头", conditioningMode="text",
                     draftTemplate="夜晚，固定机位。", draftTemplateTitle="夜景",
                     extraIdentity="原人物", extraAction="原镜头", extraSound="原声音",
                     extraMusic="原配乐", assembledOverride="保留手改的整稿")]))


def _wait(read, matches, label, seconds=5):
    end = time.monotonic() + seconds
    while True:
        actual = read()
        if matches(actual):
            return actual
        if time.monotonic() >= end:
            raise AssertionError(f"{label}: {actual!r}")
        time.sleep(.045)


def _drafts(c, page):
    _, _, filename, field = page
    records = run.get(c.dir / "local-chat/data" / filename)["sessions"]
    return {item["id"]: item.get(field, "") for item in records if item["id"] in ("A", "B")}


def _open(c, page, owner):
    box, picker, _, _ = page
    if c.req("selected", picker)["id"] != owner or box not in c.req("rects")["bounds"]:
        c.select(picker, owner)
    _wait(lambda: c.req("selected", picker)["id"], lambda seen: seen == owner, f"expected {owner}")
    _wait(lambda: box in c.req("rects")["bounds"], bool, f"{box} not visible")
    return c.req("value", box)["value"]


def _at_end(c, box):
    if c.focus(box)["id"] != box:
        raise AssertionError(f"{box} not focused")
    end = len(c.req("value", box)["value"])
    c.window_key(run.con.VK_END)
    _wait(lambda: c.req("text-selection", box),
          lambda s: s["start"] == end and not s["length"], f"{box} caret not at end")


def _arrow(c, box, key):
    # Home runs behind the posted key, so a no-op assertion cannot win a race
    # against input still waiting on the WinUI queue.
    _at_end(c, box)
    c.window_key(key)
    c.window_key(run.con.VK_HOME)
    _wait(lambda: c.req("text-selection", box),
          lambda s: not s["start"] and not s["length"], f"{box} input not processed")
    return c.req("value", box)["value"]


def _exercise(c, out, page):
    box, picker, _, _ = page
    label = "chat" if page == CHAT else "video"
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    trace = []
    errors = []

    def check(step, actual, expected):
        trace.append(dict(step=step, owner=c.req("selected", picker)["id"],
                          actual=actual, expected=expected))
        if actual != expected:
            errors.append(f"{step}: expected {expected!r}, got {actual!r}")
        run.put(out / f"recall-{label}.json", dict(trace=trace, errors=errors))

    if page == VIDEO:
        c.click("VideoModeItem")
    elif box not in c.req("rects")["bounds"]:
        c.click("ChatModeItem")
    check("open A", _open(c, page, "A"), A)
    c.req("seedRecall", box, OLD)
    check("preview A", _arrow(c, box, run.con.VK_UP), OLD)
    check("open B", _open(c, page, "B"), B)
    check("saved while previewing A", _drafts(c, page), {"A": A, "B": B})
    check("down in B", _arrow(c, box, run.con.VK_DOWN), B)
    check("return A", _open(c, page, "A"), A)
    check("saved after leaving B", _drafts(c, page), {"A": A, "B": B})
    if page == CHAT:
        # Activating a chat intentionally drops submitted input history.
        check("history cleared on chat switch", _arrow(c, box, run.con.VK_UP), A)
        c.req("seedRecall", box, OLD)
    check("preview again", _arrow(c, box, run.con.VK_UP), OLD)
    _at_end(c, box)
    c.window_text("·编辑")
    run.wait_value(c, box, EDITED)
    check("down after editing", _arrow(c, box, run.con.VK_DOWN), EDITED)
    check("B stayed independent", _open(c, page, "B"), B)
    check("edited draft persisted", _drafts(c, page), {"A": EDITED, "B": B})
    check("edited draft restored", _open(c, page, "A"), EDITED)
    if errors:
        raise AssertionError("\n".join(errors))
    return trace


def chat(c, out):
    return _exercise(c, out, CHAT)


def video(c, out):
    return _exercise(c, out, VIDEO)


def controls(c, out, page=CHAT):
    """Run after chat or video, on the same page. Leave A on its edited text."""
    box = page[0]
    trace = []
    path = Path(out) / f"recall-{box}-controls.json"

    def check(step, actual, expected):
        trace.append(dict(step=step, actual=actual, expected=expected))
        run.put(path, trace)
        if actual != expected:
            raise AssertionError(trace[-1])

    check("start", _open(c, page, "A"), EDITED)
    c.req("seedRecall", box, "更早的手稿")
    c.req("seedRecall", box, OLD)
    for key, expected in [(run.con.VK_UP, OLD), (run.con.VK_UP, "更早的手稿"),
                          (run.con.VK_DOWN, OLD), (run.con.VK_DOWN, EDITED)]:
        check(f"walk {key}", _arrow(c, box, key), expected)

    # Neither a selection nor a caret mid-line is an invitation to browse.
    for selected in (True, False):
        c.req("select-range", box, "雨巷")
        if not selected:
            c.window_key(run.con.VK_RIGHT)
            _wait(lambda: c.req("text-selection", box),
                  lambda s: not s["length"] and s["start"] == 2, "mid-line caret")
        c.window_key(run.con.VK_UP)
        c.window_key(run.con.VK_HOME)
        _wait(lambda: c.req("text-selection", box),
              lambda s: not s["start"] and not s["length"], "Home")
        check("selection" if selected else "mid-line", c.req("value", box)["value"], EDITED)

    for label, text in (("newline", "第一行\r第二行末"), ("wrap", "桥灯和雨巷" * 42 + "末")):
        c.set_value(box, text)
        c.req("select-range", box, "末")
        c.window_key(run.con.VK_RIGHT)
        _wait(lambda: c.req("text-selection", box),
              lambda s: s["start"] == len(text) and s["length"] == 0, label + " end")
        c.window_key(run.con.VK_UP)
        _wait(lambda: c.req("text-selection", box),
              lambda s: s["start"] < len(text), label + " cursor movement")
        check(label, run.normalized_text(c.req("value", box)["value"]), run.normalized_text(text))

    # A fresh edit that has never been saved must survive an immediate recall.
    c.set_value(box, "刚写的稿")
    check("preview unsaved", _arrow(c, box, run.con.VK_UP), OLD)
    # The pending reply may append a history record while its owner is browsing.
    c.req("seedRecall", box, "晚到的记录")
    check("late record", _arrow(c, box, run.con.VK_DOWN), "刚写的稿")
    check("next browse sees late record", _arrow(c, box, run.con.VK_UP), "晚到的记录")
    _at_end(c, box)
    c.window_text("改")
    run.wait_value(c, box, "晚到的记录改")
    c.window_key(run.con.VK_BACK)
    run.wait_value(c, box, "晚到的记录")
    check("edit then manually restore old line", _arrow(c, box, run.con.VK_DOWN), "晚到的记录")

    c.set_value(box, EDITED)
    c.req("seedRecall", box, "旧稿第一行\r\n旧稿第二行")
    _at_end(c, box)
    c.window_key(run.con.VK_UP)
    _wait(lambda: run.normalized_text(c.req("value", box)["value"]),
          lambda s: s == "旧稿第一行\n旧稿第二行", "multiline preview")
    c.window_key(run.con.VK_DOWN)
    run.wait_value(c, box, EDITED)
    check("Down at preview end returns to draft", c.req("value", box)["value"], EDITED)
    _at_end(c, box)
    c.window_key(run.con.VK_UP)
    _wait(lambda: run.normalized_text(c.req("value", box)["value"]),
          lambda s: s == "旧稿第一行\n旧稿第二行", "multiline preview repeated")
    check("open B during multiline preview", _open(c, page, "B"), B)
    check("multiline preview saved", _drafts(c, page), {"A": EDITED, "B": B})
    check("return A", _open(c, page, "A"), EDITED)
    return trace


def slots(c, out):
    """Run on the video page with configure_video's third session."""
    picker = VIDEO[1]
    c.req("seedRecall", VIDEO[0], OLD)
    c.select(picker, "slots")
    run.wait_value(c, "ExtraActionBox", "原镜头")
    trace = []
    for box, key, expected in [("ExtraActionBox", run.con.VK_UP, OLD),
                                ("ExtraSoundBox", run.con.VK_DOWN, "原声音"),
                                ("ExtraSoundBox", run.con.VK_UP, OLD),
                                ("ExtraActionBox", run.con.VK_DOWN, "原镜头")]:
        actual = _arrow(c, box, key)
        trace.append(dict(box=box, key=key, actual=actual, expected=expected))
        run.put(Path(out) / "recall-slots.json", trace)
        if actual != expected:
            raise AssertionError(trace[-1])
    _open(c, VIDEO, "A")
    saved = next(s for s in run.get(c.dir / "local-chat/data/video-sessions.json")["sessions"]
                 if s["id"] == "slots")
    expected = dict(extraAction="原镜头", extraSound="原声音", extraMusic="原配乐",
                    extraIdentity="原人物", assembledOverride="保留手改的整稿")
    actual = {key: saved.get(key) for key in expected}
    trace.append(dict(saved=actual, expected=expected, draft=saved["draftPrompt"]))
    run.put(Path(out) / "recall-slots.json", trace)
    if actual != expected or OLD in saved["draftPrompt"]:
        raise AssertionError(trace[-1])

    def check_full(step, expected, action):
        state = next(s for s in run.get(c.dir / "local-chat/data/video-sessions.json")["sessions"]
                     if s["id"] == "slots")
        assembled = c.req("video-plan")["assembled"]
        trace.append(dict(step=step, manual=state.get("assembledOverride"), action=state["extraAction"],
                          composed=assembled, expected=expected))
        run.put(Path(out) / "recall-slots.json", trace)
        assert state.get("assembledOverride") == expected and state["extraAction"] == action, trace[-1]
        assert (expected or action) in assembled, trace[-1]

    # Save an actual editor change, then switch away and back without any arrow keys.
    c.select(picker, "slots")
    run.wait_value(c, "ExtraActionBox", "原镜头")
    check_full("restore existing manual text", "保留手改的整稿", "原镜头")
    c.click("VideoShotPreviewButton")
    manual = "天亮后纸船向南漂，镜头不动。"
    c.set_value("ExpandedEditorText", manual)
    run.wait_value(c, "ExpandedEditorText", manual)
    c.click("ExpandedEditorCloseButton")
    run.wait_value(c, "ExtraActionBox", "原镜头")
    check_full("full editor saved", manual, "原镜头")
    _open(c, VIDEO, "A")
    c.select(picker, "slots")
    run.wait_value(c, "ExtraActionBox", "原镜头")
    check_full("switch back without any slot edit", manual, "原镜头")
    c.set_value("ExtraActionBox", "镜头推近船帆")
    run.wait_value(c, "ExtraActionBox", "镜头推近船帆")
    _open(c, VIDEO, "A")
    c.select(picker, "slots")
    run.wait_value(c, "ExtraActionBox", "镜头推近船帆")
    check_full("real slot edit reassembles", None, "镜头推近船帆")
    assert manual not in trace[-1]["composed"]
    _open(c, VIDEO, "A")
    return trace


def run_roundtrip(exe, out):
    """Follow the two same-title chat and video drafts through one clean restart."""
    import tempfile
    from operations import wait_for_workspace
    from window_layout import normal_close
    import search_sources
    import detached_display

    out.mkdir(parents=True, exist_ok=True)
    name = "LocalAIRecall" + run.uuid.uuid4().hex[:10]
    report = dict(status="FAIL", sha256=run.sha(exe), placement={}, active=[])
    desk = run.svc.CreateDesktop(name, 0, run.con.MAXIMUM_ALLOWED, None)
    try:
        with tempfile.TemporaryDirectory(prefix="recall-", dir=out) as private:
            root = Path(private)
            client = run.Client(exe, root, False, desktop=(name, desk))
            client.extra_env["LOCAL_AI_USER_ROOT"] = str(root / "test-user")

            def setup(directory):
                search_sources.configure(directory)
                configure_video(directory)
                path = directory / "local-chat/data/reading-layout.json"
                run.put(path, dict(run.get(path), NavigationDock="left"))

            def assert_saved():
                for page in (CHAT, VIDEO):
                    drafts = _drafts(client, page)
                    assert drafts == {"A": EDITED, "B": B}, (page[0], drafts)
                study = run.get(root / "local-chat/data/sessions.json")
                report["active"].append(study["activeId"])
                assert study["activeId"] == "A"
                a = next(row for row in study["sessions"] if row["id"] == "A")
                assert [row["text"] for row in a["transcript"]] == [OLD, search_sources.NOTICE]

            try:
                client.start(setup)
                wait_for_workspace(client)
                client.resize(1110, 810)
                run.wait_value(client, CHAT[0], B, seconds=8)
                report["chat"] = chat(client, out)
                report["chatControls"] = controls(client, out)
                report["video"] = video(client, out)
                report["videoControls"] = controls(client, out, VIDEO)
                report["slots"] = slots(client, out)
                client.click("ChatModeItem")
                client.select(CHAT[1], "B")
                run.wait_value(client, CHAT[0], B)
                report["before"] = search_sources.check_shared(client, expected_draft=EDITED)
                detached_display.reopen_after_disconnect(client, report["placement"])
                run.wait_value(client, CHAT[0], EDITED, seconds=8)
                assert_saved()
                client.select(CHAT[1], "B")
                run.wait_value(client, CHAT[0], B)
                report["after"] = search_sources.check_shared(client, expected_draft=EDITED)
                normal_close(client)
                assert_saved()
                report["status"] = "PASS"
            finally:
                if client.process is not None:
                    client.stop()
    finally:
        run.close_desktop(desk)
        run.put(out / "receipt.json", report)


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--exe", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    run_roundtrip(args.exe.resolve(), args.out.resolve())
