"""Use real landing buttons. Two records intentionally share each title."""
from pathlib import Path
import argparse
import tempfile

from image_generation import run, pressed, until, wait_for_workspace, normal_close

PAGES = {
    "chat": ("ChatModeItem", "SessionPicker", "sessions.json", "复制后续聊", "先读四十分钟"),
    "video": ("VideoModeItem", "VideoSessionPicker", "video-sessions.json", "另起视频稿", "雨后河面"),
    "hanhua": ("HanhuaModeItem", "HanhuaSessionPicker", "hanhua-sessions.json", "另起译稿", "桔梗"),
}
QUICK = "WorkspaceContinueShortcut"


def arrange(root):
    data = root / "local-chat/data"
    run.put(data / "reading-layout.json", dict(NavigationDock="top", InterfaceMotion=False,
                                              Workspaces=dict(RecentCount=7)))
    # A saved unsent draft opens its details. Keep it as a preservation
    # control and start from the actual empty landing page instead.
    chat = data / "sessions.json"
    state = run.get(chat)
    state["activeId"] = "chat-empty"
    state["sessions"][0].update(createdAt="2026-12-02T10:00:00+08:00", updatedAt="2026-12-02T10:00:01+08:00")
    state["sessions"][1]["draftInput"] = "还没有发出的追问"
    state["sessions"].insert(0, dict(id="chat-empty", title="新对话", draftInput="", history=[], transcript=[]))
    run.put(chat, state)
    book = data / "hanhua-sessions.json"
    state = run.get(book)
    for item, term in zip(state["sessions"][1:], ["桔梗", "紫苑", "龙胆"]):
        path = root / item["id"] / "汉化验收游戏"
        path.mkdir(parents=True)
        item.update(sourcePath=str(path), glossary="Flower = " + term)
    run.put(book, state)


def check_data(data, kind, key):
    _, _, name, _, sample = PAGES[kind]
    state = run.get(data / name)
    # The translation writer uses PascalCase for each form, unlike chat
    # and video. The outer document retains the original snake_case keys.
    rows = {item["Id" if kind == "hanhua" else "id"]: item for item in state["sessions"]}
    old, new = rows[kind+"-history"], rows[key]
    assert key not in (kind+"-same-title", kind+"-history", kind+"-empty", "chat-draft")
    if kind == "chat":
        assert old["history"] == new["history"] and sample in new["history"][-1]["content"]
        assert old["transcript"] == new["transcript"]
        assert old["draftInput"] == new["draftInput"] == "还没有发出的追问"
        assert rows["chat-draft"]["draftInput"] == "保留的对话草稿"
    elif kind == "video":
        assert old["draftPrompt"] == new["draftPrompt"] and sample in new["draftPrompt"]
        assert not new.get("lastPrompt") and not new.get("lastOutputPath")
    else:
        assert new["SourcePath"] == old["SourcePath"] and new["Glossary"] == old["Glossary"]
        assert sample in new["Glossary"] and not state["queue"] and not new.get("JobId")
        assert not new.get("ResultOutputPath") and new["IsUnsubmittedDraft"]
    return new


def verify(exe, out):
    out.mkdir(parents=True, exist_ok=True)
    record = {}
    with tempfile.TemporaryDirectory(prefix="workspace-continue-") as name:
        root = Path(name)
        data = root / "local-chat/data"
        for fresh in (True, False):
            c = run.Client(exe, root, False, history=fresh)
            c.extra_env["LOCAL_AI_USER_ROOT"] = str(root / "test-user")
            c.preserve_reading = True
            try:
                c.start(configure=arrange if fresh else None)
                wait_for_workspace(c)
                c.resize(1120, 810)
                bounds = lambda: c.req("rects")["bounds"]
                for kind, (mode, picker, _, title, sample) in PAGES.items():
                    if kind != "chat":
                        pressed(c, mode)
                    selected = lambda: c.req("selected", picker)["id"]
                    if fresh:
                        until(lambda: "ResumeRecentChat" in bounds())
                        c.shot(out / (kind+"-home.png"))
                        assert QUICK in bounds(), "Missing independent continuation on "+kind
                        assert title in c.info(QUICK)["accessibleName"]
                        assert c.info("BrowseRecentChats")["accessibleName"] == "历史记录"
                        before = selected()
                        for width in (470, 1120):
                            c.resize(width, 810)
                            group = bounds()
                            a, b = group[QUICK], group["BrowseRecentChats"]
                            assert a["w"] > 15 and a["x"]+a["w"] <= b["x"]+1, group[QUICK]
                            c.shot(out / f"{kind}-{width}.png")
                        if kind == "hanhua":
                            controls = ("RecentChatPreview", "SecondRecentPreview", "WorkspaceContinueSource")
                            labels = [c.req("value", key)["value"] for key in controls]
                            names = [c.info(key)["accessibleName"] for key in ("ResumeRecentChat", "SecondRecentChat", QUICK)]
                            for token, label, name in zip(("hanhua-history", "hanhua-same-title", "hanhua-history"), labels, names):
                                assert token in label[:23] and token in name, "same-title folders are indistinguishable"
                            run.put(out/"source-labels.json", dict(labels=labels, distinct=names[0]!=names[1]))
                        pressed(c, QUICK)
                        until(lambda: selected() != before)
                        key = selected()
                        until(lambda: QUICK not in bounds())
                        check_data(data, kind, key)
                        record[kind] = dict(previous=before, draft=key)
                    else:
                        key = record[kind]["draft"]
                        assert selected() == key, (kind, key, selected())
                        check_data(data, kind, key)
                        record[kind]["restored"] = key
                    if kind == "chat":
                        assert c.req("contains", sample)["contains"]
                    elif kind == "video":
                        assert sample in c.req("value", "VideoPromptInput")["value"]
                    else:
                        assert "hanhua-history" in c.req("value", "HanhuaSourcePath")["value"]
                    c.shot(out / (kind+("-draft.png" if fresh else "-restored.png")))
                    if not fresh:
                        pressed(c, "NewSessionButton")
                        until(lambda: selected() != key)
                        record[kind]["new"] = selected()
                        check_data(data, kind, key)
                normal_close(c)
            except Exception:
                if c.process:
                    c.shot(out / "interrupted.png")
                raise
            finally:
                if c.process or int(c.desk):
                    c.stop()
                run.put(out/"continuations.json", record)
    print(record)


if __name__ == "__main__":
    args = argparse.ArgumentParser()
    args.add_argument("--exe", type=Path, required=True)
    args.add_argument("--out", type=Path, required=True)
    options = args.parse_args()
    verify(options.exe.resolve(strict=True), options.out)
