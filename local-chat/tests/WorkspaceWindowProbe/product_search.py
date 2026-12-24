"""Search must find durable workspace content and return to its real owner."""
import argparse
from pathlib import Path
import tempfile
import time
import traceback

import run
from chat_continuity import session
from operations import prepare_services, wait_for_workspace


def wait_item(client, identifier, seconds=5):
    deadline = time.monotonic() + seconds
    last = None
    while time.monotonic() < deadline:
        try:
            return client.info(identifier)
        except RuntimeError as error:
            last = str(error)
        time.sleep(.08)
    raise AssertionError(f"search result {identifier!r} was not realized: {last}")


def set_search(client, text):
    client.set_value("ActivityDrawerSearch", text)


def check_task_filter(client, root, out):
    # Both copies start on disk. An existing result is history, a lost result
    # needs attention. Observe the open drawer while the same path changes.
    def tasks():
        return {key for key in client.req("interactive-rects")["bounds"] if key.startswith("ActivityItem_")}

    def expect(expected):
        end = time.monotonic() + 5
        while True:
            seen = tasks()
            if seen == expected:
                return
            if time.monotonic() >= end:
                raise AssertionError((sorted(expected), sorted(seen)))
            time.sleep(.1)

    client.click("TasksDockButton")
    wait_item(client, "ActivityDrawerSearch")
    waiting = {"ActivityItem_video_failed", "ActivityItem_hanhua_interrupted", "ActivityItem_hanhua_failed"}
    client.shot(out / "task-attention.png")
    expect(waiting)
    set_search(client, "无匹配任务")
    expect(set())
    set_search(client, "")
    expect(waiting)
    # The fixture owns an otherwise empty output directory.
    result = root / "completed"
    result.rmdir()
    expect(waiting | {"ActivityItem_hanhua_done"})
    result.mkdir()
    expect(waiting)
    client.click("ActivityItem_hanhua_interrupted")
    assert client.req("selected", "HanhuaSessionPicker")["id"] == "interrupted"
    client.click("SearchDockButton")
    set_search(client, "已发布作品")
    wait_item(client, "ActivitySearch_hanhua_done_session")
    client.click("ActivitySearch_hanhua_done_session")
    assert client.req("selected", "HanhuaSessionPicker")["id"] == "done"
    return sorted(waiting)


def inspect_task_filter(exe, out):
    with tempfile.TemporaryDirectory(prefix="localai-task-filter-", ignore_cleanup_errors=True) as folder:
        root = Path(folder)
        def prepare(directory):
            data = directory / "local-chat/data"
            result = root / "completed"
            result.mkdir()
            run.put(data / "video-sessions.json", dict(version=1, activeId="failed", sessions=[
                dict(id="failed", title="重试短片", lastPrompt="雨中", lastError="test error", conditioningMode="text"),
                dict(id="draft", title="未提交视频", draftPrompt="日落", conditioningMode="text")]))
            rows = []
            for key, title, status in (("done", "已发布作品", "Succeeded"), ("cancel", "已撤回项目", "Cancelled"),
                                       ("failed", "待重试作品", "Failed"), ("interrupted", "未完成作品", "Interrupted")):
                source = str(root / key)
                rows.append(dict(id=key, title=title, sourcePath=source, jobId="test-" + key,
                                 kind="game", engine="localQwen", resultSourcePath=source,
                                 resultOutputPath=str(result), resultStatus=status))
            run.put(data / "hanhua-sessions.json", dict(version=1, active_id="cancel", sessions=rows, queue=[]))
        client = run.Client(exe, root, False)
        try:
            client.start(configure=prepare)
            wait_for_workspace(client)
            client.resize(1100, 810)
            return check_task_filter(client, root, out)
        finally:
            client.stop()


def inspect_first_chat(exe, out):
    """Hold a genuine first send at the local fixture, then fail it and retry."""
    from footer_actions import wait_until
    from window_layout import normal_close

    with tempfile.TemporaryDirectory(prefix="localai-task-chat-", ignore_cleanup_errors=True) as folder:
        root = Path(folder)
        client = run.Client(exe, root, False)
        item = "ActivityItem_chat_fresh"
        def prepare(directory):
            prepare_services(directory)
            data = directory / "local-chat/data"
            run.put(data / "sessions.json", dict(version=1, activeId="fresh",
                    sessions=[dict(session("fresh", []), title="首问"), session("saved", ["旧提问", "旧回复"])]))
            run.put(data / "reading-layout.json", dict(NavigationDock="top", UiFontSize=16))
            run.put(data / "appearance.json", dict(PaletteId="folio", ArtworkId="folio", IconId="folio"))
            run.put(directory / "private-advice-response.json", {"choices": []})

        def expect(label):
            def matches():
                ids = client.req("interactive-rects")["bounds"]
                return item in ids and label in client.info(item)["accessibleName"]
            wait_until(client, matches, seconds=6)

        received = root / "chat-request-received"
        release = root / "reply-to-chat"
        question = "这是新对话的第一条提问"
        try:
            client.start(configure=prepare)
            wait_for_workspace(client)
            client.resize(940, 740)
            client.set_value("MessageInput", question)
            client.click("SendButton")
            wait_until(client, received.exists, seconds=18)
            client.click("TasksDockButton")
            expect("正在生成")
            client.shot(out / "first-generating.png")
            release.touch()
            wait_until(client, lambda: client.req("value", "MessageInput")["value"] == question, seconds=12)
            expect("生成失败")
            client.shot(out / "first-failed.png")
            client.click(item)
            run.wait_value(client, "MessageInput", question)
            run.put(root / "private-advice-response.json", {"choices": [
                {"message": {"role": "assistant", "content": "private-window-ok"}, "finish_reason": "stop"}]})
            received.unlink()
            release.unlink()
            client.click("SendButton")
            wait_until(client, received.exists, seconds=18)
            client.click("TasksDockButton")
            expect("正在生成")
            release.touch()
            wait_until(client, lambda: client.req("contains", "private-window-ok")["contains"], seconds=10)
            wait_until(client, lambda: item not in client.req("interactive-rects")["bounds"])
            assert "ActivityDrawerSearch" in client.req("interactive-rects")["bounds"]
            client.shot(out / "first-completed.png")
            client.click("ActivityDrawerClose")
            client.click("SearchDockButton")
            assert "对话记录" in wait_item(client, item)["accessibleName"]
            client.click("ActivityItem_chat_saved")
            client.click("CompactHistoryButton")
            client.click("CompactHistory_Chat_fresh")
            assert client.req("selected", "SessionPicker")["id"] == "fresh"
            assert client.req("contains", "private-window-ok")["contains"]
            normal_close(client)
            return ["running", "failed", "retrying", "completed", "restored"]
        finally:
            if client.process:
                client.stop()


def inspect(exe, out):
    marker = "纸船正文命中乙：同名但不同会话。"
    owners = {}
    with tempfile.TemporaryDirectory(prefix="local-ai-product-search-", ignore_cleanup_errors=True) as folder:
        root = Path(folder)
        desk_name = "LocalAiProductSearch" + run.uuid.uuid4().hex[:8]
        desk = (desk_name, run.svc.CreateDesktop(desk_name, 0, run.con.MAXIMUM_ALLOWED, None))
        client = run.Client(exe, root, False, desktop=desk)
        try:
            def configure(directory):
                prepare_services(directory)
                data = directory / "local-chat/data"
                run.put(data / "sessions.json", {
                    "version": 1, "activeId": "A", "sessions": [
                        dict(session("A", ["普通开场", "当前草稿", "普通开场", "第二次开场"],
                                     draftInput="保留当前草稿"), title="普通开场"),
                        session("paper-a", ["同名问题", "纸船正文命中甲：只回到这一条。"]),
                        session("paper-b", ["同名问题", "很长的前段不应替代命中上下文。\n" * 50 + marker + "\n后段也必须能确认这是目标附近的文字。" * 8]),
                    ]})
                run.put(data / "video-sessions.json", {"version": 1, "activeId": "video-other", "sessions": [
                    {"id": "video-paper", "title": "同名视频", "draftPrompt": "纸船视频提示：雨后河面，固定镜头", "lastPrompt": "纸船视频提示：雨后河面，固定镜头", "conditioningMode": "text"},
                    {"id": "video-other", "title": "同名视频", "draftPrompt": "晨雾码头", "conditioningMode": "text"},
                ]})
                run.put(data / "hanhua-sessions.json", {"version": 1, "active_id": "hanhua-other", "sessions": [
                    {"id": "hanhua-paper", "title": "同名汉化", "sourcePath": "D:\\fixture\\纸船原作", "kind": "game", "engine": "localQwen", "jobId": "paper-job",
                     "resultSourcePath": "D:\\fixture\\纸船原作", "resultOutputPath": "D:\\fixture\\纸船汉化结果", "resultStatus": "Succeeded"},
                    {"id": "hanhua-other", "title": "同名汉化", "sourcePath": "D:\\fixture\\其他作品", "kind": "game", "engine": "localQwen", "jobId": "other-job",
                     "resultSourcePath": "D:\\fixture\\其他作品", "resultOutputPath": "D:\\fixture\\其他汉化结果", "resultStatus": "Succeeded"},
                    {"id": "hanhua-stale", "title": "已改源任务", "sourcePath": "D:\\fixture\\新草稿", "kind": "game", "engine": "localQwen", "jobId": "stale-job", "isUnsubmittedDraft": True,
                     "resultSourcePath": "D:\\fixture\\旧来源", "resultOutputPath": "D:\\fixture\\过期结果不应该出现", "resultStatus": "Succeeded"},
                ], "queue": []})
                # The default top dock uses compact history at this width. Make
                # the side rail explicit so both history surfaces are exercised.
                layout = data / "reading-layout.json"
                reading = run.get(layout)
                reading["NavigationDock"] = "left"
                run.put(layout, reading)

            client.start(configure=configure)
            wait_for_workspace(client)
            client.resize(1110, 810)

            # Exercise an actual owner change on every page. Merely opening the
            # correct tab used to pass when the result was already active.
            for page, mode, owner in (("video", "Video", "video-other"), ("hanhua", "Hanhua", "hanhua-other"), ("chat", "Chat", "A")):
                client.click(mode + "ModeItem")
                picker = (mode if page != "chat" else "") + "SessionPicker"
                selected = client.req("selected", picker)["id"]
                assert selected == owner, (page, selected)
                owners[page] = [selected]

            client.click("SearchDockButton")
            blank_a = wait_item(client, "ActivityItem_chat_paper-a")
            blank_b = wait_item(client, "ActivityItem_chat_paper-b")
            assert blank_a["accessibleName"] != blank_b["accessibleName"], (blank_a, blank_b)
            # Only combine the generated title with its owning question.
            # A later verbatim turn must still have its own jump target.
            set_search(client, "普通开场")
            first = wait_item(client, "ActivitySearch_chat_A_0")
            later = wait_item(client, "ActivitySearch_chat_A_2")
            assert "ActivitySearch_chat_A_session" not in client.req("interactive-rects")["bounds"]
            assert all(item["accessibleName"].count("普通开场") == 1 for item in (first, later))
            assert first["accessibleName"] != later["accessibleName"]
            assert "未发送草稿" in first["accessibleName"]
            client.click("ActivityDrawerClose")
            client.click("TasksDockButton")
            task_a = wait_item(client, "ActivityItem_hanhua_hanhua-paper")
            task_b = wait_item(client, "ActivityItem_hanhua_hanhua-other")
            assert task_a["accessibleName"] != task_b["accessibleName"], (task_a, task_b)
            assert all("找不到汉化结果" in item["accessibleName"] for item in (task_a, task_b))
            assert "ActivityItem_hanhua_hanhua-stale" not in client.req("interactive-rects")["bounds"]
            client.click("ActivityDrawerClose")

            # The old product is red here: it searches only title/status, so a
            # unique chat-body phrase never creates a result.
            client.click("SearchDockButton")
            set_search(client, "纸船正文命中乙")
            hit = wait_item(client, "ActivitySearch_chat_paper-b_1")
            assert "纸船正文命中乙" in hit["accessibleName"]
            client.shot(out / "search-body.png")
            client.click("ActivitySearch_chat_paper-b_1")
            owners["chat"].append(client.req("selected", "SessionPicker")["id"])
            assert owners["chat"][-1] == "paper-b", owners
            assert client.req("contains", "纸船正文命中乙")["contains"]
            # A realized paragraph can still be several screens out of view.
            deadline = time.monotonic() + 4
            while True:
                pos = client.req("text-bounds", value=marker)
                view = client.req("rects")["bounds"]["TranscriptList"]
                if (pos["found"] and view["y"] <= pos["y"]
                        and pos["y"] + pos["h"] <= view["y"] + view["h"]):
                    break
                if time.monotonic() >= deadline:
                    client.shot(out / "search-missed.png")
                    raise AssertionError(("Search stopped outside the visible match", pos, view))
                time.sleep(.06)
            match = dict(y=pos["y"], h=pos["h"], top=view["y"], bottom=view["y"] + view["h"])
            client.shot(out / "search-visible.png")

            client.click("SearchDockButton")
            set_search(client, "纸船视频提示")
            wait_item(client, "ActivitySearch_video_video-paper_session")
            client.click("ActivitySearch_video_video-paper_session")
            owners["video"].append(client.req("selected", "VideoSessionPicker")["id"])
            assert owners["video"][-1] == "video-paper", owners
            run.wait_value(client, "VideoPromptInput", "纸船视频提示：雨后河面，固定镜头")

            client.click("SearchDockButton")
            set_search(client, "纸船汉化结果")
            wait_item(client, "ActivitySearch_hanhua_hanhua-paper_session")
            client.click("ActivitySearch_hanhua_hanhua-paper_session")
            owners["hanhua"].append(client.req("selected", "HanhuaSessionPicker")["id"])
            assert owners["hanhua"][-1] == "hanhua-paper", owners

            run.wait_value(client, "HanhuaSourcePath", r"D:\fixture\纸船原作")
            assert not "OpenHanhuaOutputButton" in client.req("interactive-rects")["bounds"]
            client.click("SearchDockButton")
            set_search(client, "新草稿")
            assert "尚未提交" in wait_item(client, "ActivitySearch_hanhua_hanhua-stale_session")["accessibleName"]
            set_search(client, "过期结果不应该出现")
            try:
                wait_item(client, "ActivitySearch_hanhua_hanhua-stale_session", seconds=.6)
            except AssertionError:
                pass
            else:
                raise AssertionError("a receipt for an edited translation form leaked into search")

            # Same persisted titles must remain distinct wherever a user chooses
            # between them. The search summaries are the executable minimum;
            # the paired picker, rail, compact history and landing checks are
            # intentionally left to the product acceptance runner at its chosen
            # window size.
            set_search(client, "同名问题")
            first = wait_item(client, "ActivitySearch_chat_paper-a_0")
            second = wait_item(client, "ActivitySearch_chat_paper-b_0")
            assert first["accessibleName"] != second["accessibleName"], (first, second)
            client.shot(out / "search-same-title-long-body.png")
            client.click("ActivityDrawerClose")
            client.click("ChatModeItem")
            rail_a = wait_item(client, "RailHistory_Chat_paper-a")
            rail_b = client.info("RailHistory_Chat_paper-b")
            assert rail_a["accessibleName"] != rail_b["accessibleName"], (rail_a, rail_b)
            client.resize(700, 810)
            client.click("CompactHistoryButton")
            compact_a = client.info("CompactHistory_Chat_paper-a")
            compact_b = client.info("CompactHistory_Chat_paper-b")
            assert compact_a["label"] != compact_b["label"], (compact_a, compact_b)
            client.shot(out / "history-same-title.png")
            return {"chat": "paper-b", "video": "video-paper", "hanhua": "hanhua-paper",
                    "owners": owners, "match": match,
                    "screenshots": ["search-visible.png", "search-same-title-long-body.png", "history-same-title.png"]}
        finally:
            client.stop()
            desk[1].CloseDesktop()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--exe", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    receipt = {"status": "RUNNING", "sha256": run.sha(args.exe)}
    run.put(args.out / "receipt.json", receipt)
    failed = False
    try:
        receipt["taskFilter"] = inspect_task_filter(args.exe, args.out)
        receipt["firstChat"] = inspect_first_chat(args.exe, args.out)
        receipt.update(inspect(args.exe, args.out), status="PASS")
    except Exception:
        failed = True
        receipt.update(status="FAIL", exception=traceback.format_exc())
    finally:
        run.put(args.out / "receipt.json", receipt)
    if failed:
        raise SystemExit(1)
