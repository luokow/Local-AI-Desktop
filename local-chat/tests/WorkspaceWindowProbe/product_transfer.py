"""Chat and media draft handoff on the isolated private desktop; never starts inference."""
import hashlib
import json
import time
import sys
from pathlib import Path

import run
from chat_continuity import find, fixture, restart, run_cases, session, wait_json
from footer_actions import wait_until
from chat_reference import choose, read, select


def screenshot(c, name):
    """Keep visual evidence when run as a probe, remain import-safe for helpers."""
    if "--out" not in sys.argv:
        return None
    target = Path(sys.argv[sys.argv.index("--out") + 1])
    target.mkdir(parents=True, exist_ok=True)
    path = target / name
    c.shot(path)
    return str(path)


def wait_for_source(c, text=None, expected_session=None):
    end = time.monotonic() + 8
    last = ""
    while time.monotonic() < end:
        try:
            last = c.req("value", "VideoChatSource")["value"]
            if text is None or text in last:
                bounds = c.req("rects")["bounds"]
                if expected_session and c.req("selected", "VideoSessionPicker")["id"] != expected_session:
                    time.sleep(.08)
                    continue
                prompt, origin = bounds["VideoPromptInput"], bounds["OpenVideoChatSource"]
                assert prompt["h"] > 0 and prompt["y"] + prompt["h"] <= origin["y"] + 1, (prompt, origin)
                return last
        except RuntimeError:
            pass
        time.sleep(.08)
    raise AssertionError(("VideoChatSource", text, last))


def video_document(root):
    return root / "local-chat/data/video-sessions.json"


def saved_video(doc, predicate):
    return wait_json(doc, lambda data: any(predicate(item) for item in data["sessions"]))


def new_video(data, old="old-video"):
    active = data["activeId"]
    assert active != old, data
    return next(item for item in data["sessions"] if item["id"] == active)


def configure(root):
    video = video_document(root)
    run.put(video, {
        "version": 1,
        "activeId": "old-video",
        "sessions": [{
            "id": "old-video", "title": "原视频草稿", "draftPrompt": "原视频稿不可被替换",
            "conditioningMode": "text", "durationSeconds": 8,
            "referenceImagePaths": ["C:/kept-reference.png"], "referenceImagePath": "C:/kept-reference.png"
        }]
    })
    selected = "做个五秒的短片，纸船从桥下缓慢漂过。"
    reply = "完整助手回复：纸船穿过晨雾。"
    return [session("A", ["请想一个纸船镜头。", "前文不要。" + selected + "后文不要。",
                          "再给一版。", reply], draftInput="聊天中的未发草稿"),
            session("B", ["另一会话", "不应成为来源"])], selected, reply


def selected_text(exe):
    with fixture(exe, lambda root: configure(root)[0]) as (c, root, chat, req):
        selected = "做个五秒的短片，纸船从桥下缓慢漂过。"
        before = screenshot(c, "selection-before.png")
        assert c.req("select-rich-range", "", selected)["selected"] == selected
        wait_until(c, lambda: "SendSelectedTextToVideo" in c.req("interactive-rects")["bounds"])
        c.click("SendSelectedTextToVideo")
        doc = video_document(root)
        data = saved_video(doc, lambda item: item.get("draftPrompt") == selected)
        draft = new_video(data)
        source = draft["draftChatSource"]
        assert source["excerpt"] == selected and source["sessionId"] == "A" and source["row"] == 1, source
        assert draft.get("durationSeconds") == 5, draft
        old = next(item for item in data["sessions"] if item["id"] == "old-video")
        assert old["durationSeconds"] == 8 and old["draftPrompt"] == "原视频稿不可被替换" and old["referenceImagePath"] == "C:/kept-reference.png", old
        assert not req.exists(), "Creating a draft must not submit an inference request"
        c.resize(370, 700)
        assert "OpenVideoChatSource" in c.req("rects")["bounds"], "Narrow video view hid the source return action"
        wait_for_source(c, "5 秒", draft["id"])
        after = screenshot(c, "selection-after.png")
        c.click("OpenVideoChatSource")
        assert c.req("selected", "SessionPicker")["id"] == "A"
        restart(c)
        c.click("VideoModeItem")
        wait_for_source(c, "5 秒", draft["id"])
        c.click("OpenVideoChatSource")
        assert c.req("selected", "SessionPicker")["id"] == "A"
        return dict(source=source, duration=draft["durationSeconds"], oldVideoKept=True,
                    noGeneration=True, sourcePersists=True, narrowReturnAction=True, before=before, after=after)


def source_row(exe):
    """Opening a chat is independent of locating the saved message within it."""
    from chat_turn_navigation import settle_at_latest, visible_row_reading

    # Keep the candidate replies away from both ends of the viewport. The old
    # SYSTEM placeholder is included in saved row numbers but has no container.
    messages = [text for i in range(24) for text in (f"问题 {i}", f"回复 {i}")]
    messages[13], messages[15], messages[17] = "旁行。", "选中的船。", "灯亮了。改过后半句。"
    messages[19], messages[21] = "同号问答中的回复。", "旧稿的回复。"
    owner = session("A", messages, draftInput="甲手改稿")
    for rows in (owner["history"], owner["transcript"]):
        for i, row in enumerate(rows):
            row["turnId"] = "t6" if i == 15 else f"t{i // 2}"
    owner["transcript"].insert(0, dict(label="SYSTEM", text="当前会话为空。"))

    def source(index, *, saved=None, key="A", legacy=False):
        text = saved or messages[index]
        ref = dict(sessionId=key, title=owner["title"], row=index + 1, speaker="AI", excerpt=text,
                   digest=hashlib.sha256(text.encode()).hexdigest().upper(), purpose="raw")
        if not legacy:
            ref["turnId"] = owner["transcript"][index + 1]["turnId"]
        return ref

    videos = {"duplicate": source(15), "normal": source(19), "legacy": source(21, legacy=True),
              "missing": source(19, key="deleted")}
    edited = source(17, saved="灯亮了。改前的后半句。")
    image_id = "123456789abc4def123456789abcdef0"

    def setup(root):
        note = root / "A.txt"
        note.write_text("甲附件", encoding="utf-8")
        owner["draftAttachmentPaths"] = [str(note)]
        run.put(video_document(root), dict(version=1, activeId="duplicate", sessions=[
            dict(id=key, title="同名分镜", draftPrompt="手改分镜 " + key, draftChatSource=ref)
            for key, ref in videos.items()]))
        run.put(video_document(root).with_name("image-sessions.json"), dict(activeId=image_id, sessions=[
            dict(id=image_id, draft="手改画稿", chatSource=edited)]))
        return [owner, session("B", ["独立问题", "独立答复"], draftInput="乙未发稿")]

    with fixture(exe, setup) as (c, root, chat, req):
        observations = {}

        def view():
            return visible_row_reading(c.req("transcript-native-layout"))

        def open_video(key):
            c.click("VideoModeItem")
            c.select("VideoSessionPicker", key)
            wait_for_source(c, expected_session=key)
            c.click("OpenVideoChatSource")

        def check(key, target=None):
            assert read(c, "MessageInput", "甲手改稿") == "甲手改稿"
            assert c.req("selected", "SessionPicker")["id"] == "A"
            if target is None:
                position = view()
                assert not {13, 15, 17}.intersection(position["visibleRows"]), (key, position)
                position["notice"] = read(c, "ChatWorkspaceStatus", "原消息")
            else:
                wait_until(c, lambda: target in view()["visibleRows"])
                position = view()
                assert target in position["visibleRows"], (key, position)
            observations[key] = position

        settle_at_latest(c)
        open_video("duplicate")
        check("duplicate")
        c.select("SessionPicker", "B")
        assert read(c, "MessageInput", "乙未发稿") == "乙未发稿"
        c.click("ImageDockButton")
        assert read(c, "ImagePrompt", "手改画稿") == "手改画稿"
        c.click("ImageActions")
        check("edited")
        restart(c)
        for key, target in (("normal", 19), ("legacy", 21)):
            settle_at_latest(c)
            open_video(key)
            check(key, target)
        open_video("missing")
        assert c.req("selected", "ModeSelector")["selectedElementId"] == "VideoModeItem"
        observations["missing"] = read(c, "VideoJobStatus", "不可用")
        saved = run.get(chat)
        assert find(saved)["draftInput"] == "甲手改稿" and find(saved)["transcript"][18]["text"] == messages[17]
        assert find(saved)["draftAttachmentPaths"] == [str(root / "A.txt")]
        assert (root / "A.txt").read_text(encoding="utf-8") == "甲附件"
        assert find(saved, "B")["draftInput"] == "乙未发稿" and find(saved, "B")["history"][1]["content"] == "独立答复"
        image = find(run.get(chat.with_name("image-sessions.json")), image_id)
        assert image["draft"] == "手改画稿" and image["chatSource"] == edited
        saved = run.get(video_document(root))
        for key, ref in videos.items():
            video = find(saved, key)
            assert video["draftPrompt"] == "手改分镜 " + key
            assert {k: v for k, v in video["draftChatSource"].items() if v is not None} == ref
        assert not req.exists()
        return dict(positions=observations, reopened=True, noGeneration=True)


def check_reopened_targets(records, trips, images, videos):
    # Equal excerpts can still point to different places in the same answer.
    # Match each original trip to its actual draft, even after a restart.
    assert len(trips) == len(records)
    assert {t["id"]: (t["destination"], t["targetSession"], t["source"]) for t in trips} == records
    assert len({(area, target) for area, target, _ in records.values()}) == len(records)
    for area, target, source in records.values():
        rows, text, reference = ((images, "draft", "chatSource") if area == "Image"
                                 else (videos, "draftPrompt", "draftChatSource"))
        draft, = [row for row in rows if row["id"] == target]
        assert draft[text].splitlines() == source["text"].splitlines(), (area, target)
        assert draft[reference] == source["passage"], (area, target)


def repeated_selection(exe):
    """Direct and manuscript transfers keep the selected occurrence in one answer."""
    chosen = "停船。"
    paragraphs = ["桥边，" + chosen, "岸边，" + chosen]
    last = "转身。"
    reply = "\n\n".join([*paragraphs, last])

    def setup(root):
        items, _, _ = configure(root)
        items[0] = session("A", ["分写两处。", reply], draftInput="聊天中的未发草稿")
        for item in items:
            note = root / (item["id"] + ".txt")
            note.write_text(item["id"], encoding="utf-8")
            item["draftAttachmentPaths"] = [str(note)]
        items[1]["draftInput"] = "乙独立未发"
        return items

    with fixture(exe, setup) as (c, root, chat, req):
        studio = chat.with_name("creative-studio.json")
        records = {}
        offsets = {}

        def select_context(context, text):
            span = c.req("select-rich-context", context, text)
            assert span["selected"] == text and span["prefix"] == context[:-len(text)], span
            assert span["actualStart"] == span["requestedStart"] and span["actualEnd"] == span["requestedEnd"]
            return span

        def transfer(area, button, expected):
            wait_until(c, lambda: button in c.req("interactive-rects")["bounds"])
            c.click(button)
            if area == "Image":
                prompt = read(c, "ImagePrompt", expected.splitlines()[-1])
                assert prompt.replace("\r\n", "\n").replace("\r", "\n") == expected.replace("\r\n", "\n")
                target = run.get(chat.with_name("image-sessions.json"))["activeId"]
            else:
                wait_for_source(c)
                draft = new_video(run.get(video_document(root)))
                assert draft["draftPrompt"] == expected
                target = draft["id"]
            saved = wait_json(studio, lambda b: len(b["trips"]) == len(records) + 1)
            trip, = [t for t in saved["trips"] if t["id"] not in records]
            source = trip["source"]
            assert trip["destination"] == area and trip["targetSession"] == target
            assert source["session"] == "A" and source["text"] == expected
            records[trip["id"]] = (area, target, source)
            c.click("ImageActions" if area == "Image" else "OpenVideoChatSource")
            assert read(c, "MessageInput", "聊天中的未发草稿") == "聊天中的未发草稿"
            assert c.req("selected", "SessionPicker")["id"] == "A"
            return source

        for area in ("Image", "Video"):
            for paragraph in paragraphs:
                span = select_context(paragraph, chosen)
                source = transfer(area, "SendSelectedTextTo" + area, chosen)
                assert source["passage"]["row"] == 1 and source["passage"]["excerpt"] == chosen
                assert source.get("locator"), ("missing original selection", area, span, source)
                location = json.loads(source["locator"])
                assert location["Block"] >= 0 and (location["Start"], location["End"]) == (
                    span["actualStart"], span["actualEnd"]), (location, span)
                assert offsets.setdefault(paragraph, location) == location
        assert offsets[paragraphs[0]] != offsets[paragraphs[1]]
        expected = chosen + "\r\n\r\n" + last
        for index, paragraph in enumerate(paragraphs):
            if index:
                c.click("ReviewManuscript")
                read(c, "ManuscriptBody", last)
                for before, after in ((last, chosen), (chosen, "")):
                    assert read(c, "ManuscriptBody").endswith(before)
                    c.click("ManuscriptUndo")
                    wait_until(c, lambda: c.req("value", "ManuscriptBody")["value"] == after)
                choose(c, "cancel")
            for count, (context, text) in enumerate(((paragraph, chosen), (last, last)), 1):
                span = select_context(context, text)
                wait_until(c, lambda: "AddSelectedTextToManuscript" in c.req("interactive-rects")["bounds"])
                c.click("AddSelectedTextToManuscript")
                data = wait_json(chat, lambda d: len((find(d).get("manuscript") or {}).get("parts", [])) == count)
                part = find(data)["manuscript"]["parts"][-1]
                assert part["text"] == text and part["source"]["row"] == 1
                assert (part["range"]["Start"], part["range"]["End"]) == (span["actualStart"], span["actualEnd"])
            if index:
                c.select("SessionPicker", "B")
                assert read(c, "MessageInput", "乙独立未发") == "乙独立未发"
                c.select("SessionPicker", "A")
                restart(c)
                assert read(c, "MessageInput", "聊天中的未发草稿") == "聊天中的未发草稿"
            parts = find(run.get(chat))["manuscript"]["parts"]
            assert parts[0]["range"] == offsets[paragraph]
            for area in ("Image", "Video"):
                c.click("ReviewManuscript")
                assert read(c, "ManuscriptBody", last).splitlines() == expected.splitlines()
                source = transfer(area, "Create" + area + "DraftFromManuscript", expected)
                assert json.loads(source["locator"])["Parts"] == [p["range"] for p in parts]
        restart(c)
        assert read(c, "MessageInput", "未发草稿") == "聊天中的未发草稿"
        check_reopened_targets(records, run.get(studio)["trips"],
                               run.get(chat.with_name("image-sessions.json"))["sessions"],
                               run.get(video_document(root))["sessions"])
        chats = run.get(chat)
        assert find(chats)["history"][1]["content"] == reply and not req.exists()
        assert find(chats)["manuscript"]["parts"] == parts
        other = find(chats, "B")
        assert other["history"][1]["content"] == "不应成为来源" and other["draftInput"] == "乙独立未发"
        for key in ("A", "B"):
            note = root / (key + ".txt")
            assert find(chats, key)["draftAttachmentPaths"] == [str(note)] and note.read_bytes() == key.encode()
        return dict(positions=offsets, trips=len(records), reopened=True, noGeneration=True,
                    targets={key: [area, target] for key, (area, target, _) in records.items()})


def full_reply(exe):
    reply = "完整助手回复：纸船穿过晨雾。"
    def setup(root):
        items, _, _ = configure(root)
        items[0] = session("A", ["请写一个镜头。", reply], draftInput="聊天中的未发草稿")
        return items
    with fixture(exe, setup) as (c, root, chat, req):
        # One assistant reply keeps this AutomationId unambiguous.
        before = screenshot(c, "reply-before.png")
        c.click("SendReplyToVideo")
        data = saved_video(video_document(root), lambda item: item.get("draftPrompt") == reply)
        draft = new_video(data)
        assert draft["draftChatSource"]["excerpt"] == reply and draft["draftChatSource"]["row"] == 1, draft
        assert draft.get("durationSeconds") == 8, draft
        wait_for_source(c, "未指定时长", draft["id"])
        after = screenshot(c, "reply-after.png")
        assert not req.exists()
        return dict(exactReply=draft["draftPrompt"], sourceRow=1, inheritedDuration=8, noGeneration=True,
                    before=before, after=after)


def manual_duration_wins(exe):
    selected = "做个五秒的短片，纸船从桥下缓慢漂过。"
    with fixture(exe, lambda root: configure(root)[0]) as (c, root, chat, req):
        c.click("VideoModeItem")
        c.click("VideoJobParametersExpander")
        c.set_value("VideoJobDurationSetting", "7")
        c.set_value("VideoJobDurationSetting", "8")
        doc = video_document(root)
        saved_video(doc, lambda item: item["id"] == "old-video" and item.get("durationSeconds") == 8 and item.get("automaticDuration") is False)
        c.click("ChatModeItem")
        before = screenshot(c, "manual-duration-before.png")
        assert c.req("select-rich-range", "", selected)["selected"] == selected
        wait_until(c, lambda: "SendSelectedTextToVideo" in c.req("interactive-rects")["bounds"])
        c.click("SendSelectedTextToVideo")
        data = saved_video(doc, lambda item: item.get("draftPrompt") == selected)
        draft = new_video(data)
        assert draft.get("durationSeconds") == 8, draft
        wait_for_source(c, "保留手动", draft["id"])
        after = screenshot(c, "manual-duration-after.png")
        assert not req.exists()
        return dict(textDuration=5, manualDuration=8, preservedManualChoice=True, noGeneration=True,
                    before=before, after=after)


def current_draft(exe):
    first = "纸船先在桥洞阴影中出现。"
    last = "做个五秒的短片，随后顺流漂进晨雾。"
    def setup(root):
        items, _, _ = configure(root)
        items[0] = session("A", ["第一段", "第一个场景：" + first, "第二段", "第二个场景：" + last], draftInput="聊天中的未发草稿")
        return items
    with fixture(exe, setup) as (c, root, chat, req):
        before = screenshot(c, "current-draft-before.png")
        for i, part in enumerate((first, last), 1):
            if i == 2:
                c.req("scroll-transcript-bottom")
                time.sleep(.3)
            assert c.req("select-rich-range", "", part)["selected"] == part
            wait_until(c, lambda: "AddSelectedTextToManuscript" in c.req("interactive-rects")["bounds"])
            c.click("AddSelectedTextToManuscript")
            wait_json(chat, lambda d: len(find(d).get("manuscript", {}).get("parts", [])) == i)
        c.click("ReviewManuscript")
        read(c, "ManuscriptBody", first)
        c.click("CreateVideoDraftFromManuscript")
        text = first + "\r\n\r\n" + last
        data = saved_video(video_document(root), lambda item: item.get("draftPrompt") == text)
        draft = new_video(data)
        assert draft["draftChatSource"]["excerpt"] == first
        assert len(draft["draftChatSource"].get("additional", [])) == 1
        studio = chat.with_name("creative-studio.json")

        def source_for(video, expected):
            trip, = [t for t in run.get(studio)["trips"]
                     if t["destination"] == "Video" and t["targetSession"] == video["id"]]
            source = trip["source"]
            assert source["session"] == "A" and source["text"] == expected, trip
            saved = source["passage"]
            assert [saved["excerpt"], *[p["excerpt"] for p in saved["additional"]]] == expected.split("\r\n\r\n")
            return source

        source = source_for(draft, text)
        chat_data = find(run.get(chat))
        assert chat_data["draftInput"] == "聊天中的未发草稿" and chat_data["manuscript"]["parts"], chat_data
        after = screenshot(c, "current-draft-after.png")
        wait_for_source(c, expected_session=draft["id"])
        c.click("OpenVideoChatSource")
        assert c.req("selected", "SessionPicker")["id"] == "A"
        c.click("ReviewManuscript")
        read(c, "ManuscriptBody", last)
        c.select("ManuscriptPart", "1")
        choose(c)
        assert read(c, "ManuscriptEdit") == last
        revised = "做个五秒的短片，随后停在岸边。"
        c.set_value("ManuscriptEdit", revised)
        choose(c)
        read(c, "ManuscriptBody", revised)
        c.click("CreateVideoDraftFromManuscript")
        updated = first + "\r\n\r\n" + revised
        second = new_video(saved_video(video_document(root), lambda item: item.get("draftPrompt") == updated))
        assert second["id"] != draft["id"]
        changed = source_for(second, updated)
        assert source["version"] != changed["version"]
        assert source["passage"]["additional"][0]["digest"] == changed["passage"]["additional"][0]["digest"]
        wait_for_source(c, expected_session=second["id"])
        c.click("OpenVideoChatSource")
        restart(c)
        assert read(c, "MessageInput", "聊天中的未发草稿") == "聊天中的未发草稿"
        saved = run.get(video_document(root))["sessions"]
        assert len(saved) == 3 and {v["id"]: v["draftPrompt"].splitlines() for v in saved} == {
            "old-video": ["原视频稿不可被替换"], draft["id"]: text.splitlines(), second["id"]: updated.splitlines()}
        assert source_for(draft, text) == source and source_for(second, updated) == changed
        assert not req.exists()
        return dict(text=draft["draftPrompt"], parts=2, chatDraftKept=True, noGeneration=True,
                    revised=updated, versions=[source["version"], changed["version"]], reopened=True,
                    before=before, after=after)


CASES = {
    "selection": selected_text,
    "source-row": source_row,
    "repeated-selection": repeated_selection,
    "reply": full_reply,
    "manual-duration": manual_duration_wins,
    "current-draft": current_draft,
}


if __name__ == "__main__":
    run_cases(CASES)
