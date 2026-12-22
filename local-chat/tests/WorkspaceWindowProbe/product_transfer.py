"""Chat-to-video draft handoff on the isolated private desktop; never starts inference."""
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
        chat_data = find(run.get(chat))
        assert chat_data["draftInput"] == "聊天中的未发草稿" and chat_data["manuscript"]["parts"], chat_data
        assert not req.exists()
        after = screenshot(c, "current-draft-after.png")
        return dict(text=draft["draftPrompt"], parts=2, chatDraftKept=True, noGeneration=True,
                    before=before, after=after)


CASES = {
    "selection": selected_text,
    "reply": full_reply,
    "manual-duration": manual_duration_wins,
    "current-draft": current_draft,
}


if __name__ == "__main__":
    run_cases(CASES)
