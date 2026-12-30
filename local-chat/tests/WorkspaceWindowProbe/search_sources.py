"""Exercise history search on a private desktop without sending or starting a model."""
import argparse
import hashlib
from pathlib import Path
import tempfile
import time
import traceback

import run
import recall_drafts as recall
from chat_reference import choose, read
from operations import wait_for_workspace
from product_search import set_search, wait_item
from window_layout import normal_close


NOTICE = "材料缺失：桥灯+[旧]"
USER = "雨巷 + [旧]"
A_DRAFT = "A未发·桥灯"
B_DRAFT = "B未发·雨巷"
ID1, ID2 = "abcdef001001", "abcdef001002"
EARLY, LATE = "2026-12-12T01:00:00Z", "2026-12-12T03:00:00Z"
REPEATED = "暗桥摘记" + "水面很静。" * 7
LIVE = "手改甲·青穗·青穗"
PREVIEW = "旧问题附有很长的历史正文。" * 12 + USER


def configure(directory, language="zh-CN", *, repeated=False):
    """Pass to run.Client.start(configure=...). The initial selection is B."""
    data = directory / "local-chat/data"

    def chat(key, title, rows, draft="", updated=EARLY):
        return dict(id=key, title=title, isDefaultTitle=False, draftInput=draft,
                    createdAt=EARLY, updatedAt=updated,
                    transcript=[dict(label=label, text=text) for label, text in rows])

    a = chat("A", "风铃", [("你", USER), ("SYSTEM", NOTICE)], A_DRAFT)
    a["history"] = [dict(role="user", content=USER)]
    b = chat("B", "风铃", [], B_DRAFT, LATE)
    control = chat("C", "普通开场", [
        ("System", "当前会话为空。"),
        ("SYSTEM", "已复用当前本地模型服务：不应命中甲"),
        ("你", "普通开场"), ("AI", "答复Token.7|甲"), ("QwEn", "旧版应答?{2}"),
        ("sYsTeM", "磁盘未就绪：甲(1)"), ("你", "正在检查本地模型服务〔用户原文〕"),
        ("你", "当前会话为空。"), ("你", "普通开场"), ("旁白", "说话人待核"),
        ("ai", "换行之前\n星空🙂之后"), ("SYSTEM", "正在检查本地模型服务：不应命中乙")])
    rows = [a, b, control, chat("empty", "仅有提示", [("SYSTEM", "独立提示不入历史")]),
            chat(ID1, "重名副本", [("你", "同一摘要")]),
            chat(ID2, "重名副本", [("你", "同一摘要")]),
            chat("first-old", "错时副本", [("你", "共用尾句")]),
            chat("last-new", "错时副本", [("你", "共用尾句")], updated=LATE),
            chat("cross", "跨页同名", [("你", "独立聊天内容")])]
    if repeated:
        gap = "\n\n".join(f"独立段落 {n}" for n in range(48))
        # Separate C's identical questions from each other and from the bottom.
        for row in (3, 10):
            control["transcript"][row]["text"] += "\n\n" + gap
        rows.append(chat("repeat", "同文旧稿", [
            ("SYSTEM", "当前会话为空。"), ("AI", REPEATED + "甲处"), ("你", gap),
            ("AI", REPEATED + "乙处"), ("AI", gap)], "旧稿未发"))
        attachment = directory / "A.txt"
        attachment.write_text("只属于甲", encoding="utf-8")
        a["draftAttachmentPaths"] = [str(attachment)]
        a["history"][0].update(content=PREVIEW, turnId="old-A")
        a["transcript"][0].update(text=PREVIEW, turnId="old-A")

        def digest(text):
            return hashlib.sha256(text.encode()).hexdigest()

        def trip(key, source):
            return dict(id=key, source=source, destination="Video", targetSession="cross", picks=[])

        # C's second identical question is persisted at offset 8, visible as message 7.
        text = "普通开场"
        part = dict(sessionId="C", title=text, row=8, turnId=None, speaker="你",
                    excerpt=text, digest=digest(text).upper(), purpose="raw")
        work = dict(id="index", name="旧选段", number=1, items=[])
        run.put(data / "creative-studio.json", dict(works=[work], trips=[
            trip("input", dict(area="Chat", session="A", item="input/7/2",
                               version=digest(LIVE), caption="风铃", text="青穗")),
            dict(trip("legacy", dict(area="Chat", session="C", item="passage/8/你/" + digest(text),
                                     version=digest(part["digest"]), caption=text, text=text, passage=part)),
                 workId="index")]))
    run.put(data / "sessions.json", dict(version=1, activeId="B", sessions=rows))
    run.put(data / "video-sessions.json", dict(version=1, activeId="cross", sessions=[
        dict(id="cross", title="跨页同名", draftPrompt="独立视频内容", conditioningMode="text")]))
    layout = data / "reading-layout.json"
    run.put(layout, dict(run.get(layout), NavigationDock="top"))
    (data / "ui-language.txt").write_text(language, encoding="utf-8")


def results(client, query, expected):
    """Check the realized rows in screen order, including the drawer's real empty state."""
    set_search(client, query)
    run.wait_value(client, "ActivityDrawerSearch", query, seconds=8)
    deadline = time.monotonic() + 8
    while True:
        bounds = client.req("interactive-rects")["bounds"]
        ids = sorted((key for key in bounds if key.startswith("ActivitySearch_")),
                     key=lambda key: bounds[key]["y"])
        count = client.info("ActivityDrawerItems")["count"]
        if ids == expected and count == len(expected) and (ids or "ActivityEmptyLabel" in bounds):
            return {key: client.info(key)["accessibleName"] for key in ids}
        if time.monotonic() >= deadline:
            raise AssertionError((query, "expected", expected, "observed", ids,
                                  "count", count, "empty", "ActivityEmptyLabel" in bounds))
        time.sleep(.08)


def check_shared(client, expected_draft=A_DRAFT, *, owner="A", index=1, language="zh-CN"):
    """Start on the other same-title chat with the drawer closed. Finish in A."""
    before = client.req("selected", "SessionPicker")["id"]
    assert before and before != owner, ("need a real owner change", before)
    original_draft = client.req("value", "MessageInput")["value"]
    client.click("SearchDockButton")
    wait_item(client, "ActivityDrawerSearch", seconds=8)
    key = f"ActivitySearch_chat_{owner}_{index}"
    name = results(client, "桥灯+[旧]", [key])[key]
    system, user = ("System notice", "Your message") if language == "en-US" else ("系统提示", "你的消息")
    assert NOTICE in name and system in name and user not in name, (key, name, system)
    client.click(key)
    run.wait_value(client, "MessageInput", expected_draft, seconds=8)
    selected = client.req("selected", "SessionPicker")["id"]
    assert selected == owner, (before, key, selected)
    deadline = time.monotonic() + 8
    while True:
        bounds = client.req("rects")["bounds"]
        view = bounds.get("TranscriptList")
        line = client.req("text-bounds", value=NOTICE)
        if view and "ActivityDrawerSearch" not in bounds and line["found"]:
            # A left-docked history row repeats the last message in a TextBlock.
            # Only a transcript RichTextBlock can establish the location here.
            if line["source"] == "TextBlock":
                span = client.req("select-rich-range", "", NOTICE)
                assert span["selected"] == NOTICE
                line = dict(source="TranscriptSelection", y=span["top"], h=span["bottom"] - span["top"],
                            selected=span["selected"], otherMatch=line)
            if (line["h"] > 0 and view["y"] <= line["y"] and line["y"] + line["h"] <= view["y"] + view["h"]
                    and ("x" not in line or view["x"] <= line["x"] < view["x"] + view["w"])):
                return dict(before=before, after=selected, fromDraft=original_draft, draft=expected_draft,
                            hit=key, name=name, line=line, view=view)
        if time.monotonic() >= deadline:
            raise AssertionError(("system notice outside the transcript viewport", view, line))
        time.sleep(.08)


def check_matrix(client, record, language):
    system, user, assistant, draft = (("System notice", "Your message", "AI reply", "Unsent draft")
                                       if language == "en-US" else ("系统提示", "你的消息", "AI 回复", "未发送草稿"))
    # Each suffix is an independently numbered visible row, not a physical JSON offset.
    cases = [
        ("雨巷 + [旧]", {"A_0": user}), ("  桥灯+[旧]  ", {"A_1": system}),
        ("A未发·桥灯", {"A_draft": draft}), ("B未发·雨巷", {"B_draft": draft}),
        ("桥灯", {"A_draft": draft, "A_1": system}),
        ("雨巷", {"B_draft": draft, "A_0": user}),
        ("桥灯+旧", {}), ("桥灯.[旧]", {}), ("桥灯+[旧", {"A_1": system}),
        ("答复token.7|甲", {"C_1": assistant}), ("旧版应答?{2}", {"C_2": assistant}),
        ("磁盘未就绪：甲(1)", {"C_3": system}), ("正在检查本地模型服务", {"C_4": user}),
        ("当前会话为空。", {"C_5": user}), ("说话人待核", {"C_7": "旁白"}),
        ("星空🙂之后", {"C_8": assistant}), ("不应命中甲", {}), ("不应命中乙", {}),
        ("独立提示不入历史", {}), ("仅有提示", {}),
        ("普通开场", {"C_0": "普通开场", "C_6": user}),
        ("错时副本", {"last-new_session": "共用尾句", "first-old_session": "共用尾句"}),
        ("风铃", {"B_session": B_DRAFT, "A_session": NOTICE}),
    ]
    client.click("SearchDockButton")
    wait_item(client, "ActivityDrawerSearch", seconds=8)
    for query, expected in cases:
        targets = {"ActivitySearch_chat_" + suffix: token for suffix, token in expected.items()}
        names = results(client, query, list(targets))
        record.append(dict(query=query, rows=names))
        for key, name in names.items():
            assert targets[key] in name and "不应命中" not in name, (query, key, name, targets[key])
            assert "\0" not in name, (query, key, name)
            if targets[key] in (system, user, assistant, draft, "旁白"):
                assert all(other not in name for other in (system, user, assistant, draft)
                           if other != targets[key]), (query, key, name)
        if query == "错时副本":
            assert not any(raw in name for name in names.values() for raw in ("first-", "last-n")), names
        if query == "风铃":
            assert all(name.count("风铃") == 1 and not {"A", "B"}.intersection(name.split())
                       for name in names.values()), names
    keys = ["ActivitySearch_chat_cross_session", "ActivitySearch_video_cross_session"]
    names = results(client, "跨页同名", keys)
    record.append(dict(query="跨页同名", rows=names))
    assert "独立聊天内容" in names[keys[0]] and "独立视频内容" not in names[keys[0]], names
    assert "独立视频内容" in names[keys[1]] and "独立聊天内容" not in names[keys[1]], names
    client.click("ActivityDrawerClose")


def check_twins(client, record):
    # The stored creation and update times tie, so the workspace's descending Id order applies.
    keys = [f"ActivitySearch_chat_{key}_session" for key in (ID2, ID1)]
    for owner in (ID2, ID1):
        client.click("SearchDockButton")
        wait_item(client, "ActivityDrawerSearch", seconds=8)
        names = results(client, "重名副本", keys)
        record.append(dict(query="重名副本", rows=names))
        assert len(set(names.values())) == 2 and all("\0" not in name for name in names.values()), names
        for key, target in zip(keys, (ID2, ID1)):
            assert target in names[key], (key, names[key], target)
        client.click(f"ActivitySearch_chat_{owner}_session")
        deadline = time.monotonic() + 8
        while True:
            selected = client.req("selected", "SessionPicker")
            if selected["id"] == owner and "ActivityDrawerSearch" not in client.req("rects")["bounds"]:
                break
            if time.monotonic() >= deadline:
                raise AssertionError((owner, selected))
            time.sleep(.08)
        record[-1]["selected"] = selected
        assert owner in selected["selected"], selected


def check_repeated(client, record):
    client.click("SearchDockButton")
    wait_item(client, "ActivityDrawerSearch", seconds=8)
    keys = ["ActivitySearch_chat_repeat_0", "ActivitySearch_chat_repeat_2"]
    names = results(client, "暗桥摘记", keys)
    assert names[keys[0]] != names[keys[1]], names
    client.click(keys[1])
    run.wait_value(client, "MessageInput", "旧稿未发", seconds=8)
    assert client.req("selected", "SessionPicker")["id"] == "repeat"
    deadline = time.monotonic() + 8
    while True:
        bounds = client.req("rects")["bounds"]
        view = bounds["TranscriptList"]
        line = client.req("text-bounds", value=REPEATED + "乙处")
        if ("ActivityDrawerSearch" not in bounds and line["found"] and line["source"] == "RichTextRun"
                and line["h"] > 0 and view["y"] <= line["y"] and line["y"] + line["h"] <= view["y"] + view["h"]):
            record.append(dict(query="暗桥摘记", rows=names, hit=keys[1], line=line, view=view))
            return
        if time.monotonic() >= deadline:
            raise AssertionError(("second repeated preview did not reveal its own message", view, line))
        time.sleep(.08)


def click_path(c, *buttons):
    for button in buttons:
        wait_item(c, button)
        c.click(button)


def check_draft_targets(c, record):
    box, key = "MessageInput", "ActivitySearch_chat_A_draft"

    def check_selected(start, text=LIVE):
        run.wait_value(c, box, text)
        assert c.req("selected", "SessionPicker")["id"] == "A"
        selection = recall._wait(lambda: c.req("text-selection", box),
                                 lambda s: (s["start"], s["length"], s["selected"]) == (start, 2, "青穗"),
                                 "wrong draft occurrence")
        assert "A.txt" in c.info("PreviewChatAttachment_0")["accessibleName"]
        record.append(dict(draft=text, selection=selection))

    # Stay on A after the search matrix. Its session-switch timer has already had
    # a checkpoint, so the observation below belongs to this edit.
    assert c.req("selected", "SessionPicker")["id"] == "A"
    run.wait_value(c, box, A_DRAFT)
    # Open search immediately after editing, before the one-second checkpoint.
    pending = LIVE + "后文" * 22
    c.req("set", box, pending)
    c.req("click", "SearchDockButton")
    wait_item(c, "ActivityDrawerSearch")
    c.req("set", "ActivityDrawerSearch", "青穗")
    wait_item(c, key)
    assert recall._drafts(c, recall.CHAT)["A"] == A_DRAFT, "missed the pre-save observation"
    # Change only the clipped tail. Refresh must retire the stale target even when the label matches.
    c.req("set", box, pending + "新")
    c.click(key)
    run.wait_value(c, box, pending + "新")
    assert "ActivityDrawerSearch" in c.req("rects")["bounds"], "stale draft hit was accepted"
    assert not c.req("text-selection", box)["length"]
    c.click(key)
    check_selected(4, pending + "新")
    c.req("set", box, LIVE)
    c.click("SearchDockButton")
    results(c, "手改甲", [key])
    c.req("select", "SessionPicker", "B")
    c.click(key)
    run.wait_value(c, box, B_DRAFT)
    assert c.req("selected", "SessionPicker")["id"] == "B"
    # A fresh hit from B can intentionally navigate back to its owner.
    results(c, "青穗", [key])
    c.click(key)
    check_selected(4)

    def preview():
        recall._at_end(c, box)
        c.window_key(run.con.VK_UP)
        run.wait_value(c, box, PREVIEW)

    c.req("seedChatTurn", "old-A", PREVIEW)
    preview()
    for query, hit in ((USER, "ActivitySearch_chat_A_0"), ("青穗", key)):
        c.click("SearchDockButton")
        results(c, query, [hit])
        c.click(hit)
        if query == USER:
            run.wait_value(c, box, PREVIEW)
    check_selected(4)
    preview()
    click_path(c, "StudioAction", "StudioTrips", "StudioTripinput")
    assert read(c, "StudioTripSourceText") == "青穗"
    c.click("StudioLocate")
    check_selected(7)
    c.set_value(box, LIVE + "改")
    recall._at_end(c, box)
    click_path(c, "StudioAction", "StudioTrips", "StudioTripinput", "StudioLocate")
    wait_item(c, "ArtStudioProblem")
    choose(c, "cancel")
    run.wait_value(c, box, LIVE + "改")
    assert not c.req("text-selection", box)["length"]
    c.set_value(box, LIVE)


def check_indexed_passage(c, record, language):
    def require_second(entry):
        recall._wait(lambda: c.req("selected", "SessionPicker")["id"], lambda owner: owner == "C", entry)

        def visible(layout):
            view = layout["viewport"]
            return [row["index"] for row in layout["rows"] if row["index"] in (0, 6)
                    and row["bounds"]["h"] > 0 and row["bounds"]["y"] >= view["y"] - 1
                    and row["bounds"]["y"] + row["bounds"]["h"] <= view["y"] + view["h"] + 1]

        layout = recall._wait(lambda: c.req("transcript-native-layout"), lambda x: visible(x) == [6], entry)
        record.append(dict(entry=entry, target=6, rows=layout["rows"], viewport=layout["viewport"]))

    c.click("SearchDockButton")
    names = results(c, "普通开场", ["ActivitySearch_chat_C_0", "ActivitySearch_chat_C_6"])
    number = "Message 7" if language == "en-US" else "第 7 条"
    assert number in names["ActivitySearch_chat_C_6"]
    c.click("ActivitySearch_chat_C_6")
    require_second("search")
    c.select("SessionPicker", "A")
    run.wait_value(c, "MessageInput", LIVE)
    click_path(c, "StudioAction", "StudioWorks", "StudioWorkindex", "StudioBrowse")
    wait_item(c, "StudioSearch")
    c.set_value("StudioSearch", number)
    links = recall._wait(lambda: [i for i in c.req("interactive-rects")["bounds"]
                                  if i.startswith("StudioLocation")], lambda ids: len(ids) == 1, "visible work row")
    click_path(c, links[0], "StudioLocationTrip")
    location = read(c, "StudioTripSourceLocation")
    record.append(dict(legacy=location, search=names))
    assert number in location, location
    c.click("StudioLocate")
    require_second("legacy work")


def check_first_input(c):
    box = "MessageInput"
    c.click("NewSessionButton")
    blank = c.req("selected", "SessionPicker")["id"]
    assert blank and blank not in ("A", "B", "C")
    run.wait_value(c, box, "")
    c.click("SearchDockButton")
    c.req("set", box, "雪原初稿")
    first = f"ActivitySearch_chat_{blank}_session"
    results(c, "雪原", [first])
    c.click(first)
    assert c.req("text-selection", box)["selected"] == "雪原"
    recall._wait(lambda: run.get(c.dir / "local-chat/data/sessions.json")["sessions"],
                 lambda rows: any(s["id"] == blank and s.get("draftInput") == "雪原初稿" for s in rows),
                 "search suppressed the pending save")
    c.click("SearchDockButton")
    c.req("set", box, "")
    results(c, "雪原", [])
    c.click("ActivityDrawerClose")
    c.select("SessionPicker", "A")
    run.wait_value(c, box, LIVE)


def inspect(exe, out, language, receipt):
    with tempfile.TemporaryDirectory(prefix="history-search-", dir=out) as folder:
        client = run.Client(exe, Path(folder), False)
        client.extra_env["LOCAL_AI_USER_ROOT"] = str(Path(folder) / "test-user")
        try:
            client.start(configure=lambda root: configure(root, language, repeated=True))
            wait_for_workspace(client)
            client.resize(1110, 810)
            assert client.req("selected", "SessionPicker")["id"] == "B"
            run.wait_value(client, "MessageInput", B_DRAFT, seconds=8)
            receipt["shared"] = check_shared(client, language=language)
            check_matrix(client, receipt["cases"], language)
            check_draft_targets(client, receipt["cases"])
            check_indexed_passage(client, receipt["cases"], language)
            check_first_input(client)
            normal_close(client)
            client = run.Client(exe, Path(folder), False)
            client.extra_env["LOCAL_AI_USER_ROOT"] = str(Path(folder) / "test-user")
            client.preserve_reading = True
            client.start(preserve_settings=True)
            wait_for_workspace(client)
            client.resize(1110, 810)
            run.wait_value(client, "MessageInput", LIVE)
            assert client.req("selected", "SessionPicker")["id"] == "A"
            assert "A.txt" in client.info("PreviewChatAttachment_0")["accessibleName"]
            client.select("SessionPicker", "B")
            run.wait_value(client, "MessageInput", B_DRAFT)
            saved = run.get(client.dir / "local-chat/data/sessions.json")
            rows = {s["id"]: s for s in saved["sessions"]}
            assert rows["A"]["draftAttachmentPaths"] == [str(client.dir / "A.txt")]
            assert not rows["B"].get("draftAttachmentPaths")
            assert rows["A"]["draftInput"] == LIVE and rows["B"]["draftInput"] == B_DRAFT
            assert rows["A"]["transcript"][0]["text"] == rows["A"]["history"][0]["content"] == PREVIEW
            assert rows["C"]["transcript"][8]["text"] == "普通开场"
            assert run.get(client.dir / "local-chat/data/creative-studio.json")["trips"][1]["source"]["passage"]["row"] == 8
            receipt["reopened"] = dict(A=LIVE, B=B_DRAFT, attachment="A.txt", row=8)
            check_twins(client, receipt["cases"])
            check_repeated(client, receipt["cases"])
            client.select("SessionPicker", "B")
            run.wait_value(client, "MessageInput", B_DRAFT, seconds=8)
            assert client.req("selected", "SessionPicker")["id"] == "B"
            normal_close(client)
        finally:
            client.stop()


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("Search checks require Python assertions")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--exe", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--language", choices=("zh-CN", "en-US"), default="zh-CN")
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    receipt = dict(status="RUNNING", sha256=run.sha(args.exe), language=args.language, cases=[])
    run.put(args.out / "receipt.json", receipt)
    try:
        inspect(args.exe.resolve(), args.out.resolve(), args.language, receipt)
        receipt["status"] = "PASS"
    except Exception:
        receipt.update(status="FAIL", exception=traceback.format_exc())
        raise
    finally:
        run.put(args.out / "receipt.json", receipt)
