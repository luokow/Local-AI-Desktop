"""Direct operations on the landing page, using an isolated starter library."""
import time
import run
from footer_actions import wait_until


def verify(client, root, out):
    path = root / "local-chat/data/starter-modules.json"

    def rects():
        return client.req("rects")["bounds"]

    def select(action, key="organize", context=False):
        if context:
            client.req("context-menu-open", "StarterModule_" + key)
        else:
            client.click("StarterOptions_" + key)
        identifier = "HomeShortcut" + action + "_" + key
        wait_until(client, lambda: client.info(identifier)["enabled"])
        client.click(identifier)

    def close(which):
        result = client.req("dialog-choice", which)
        wait_until(client, lambda: "NewHomeShortcut" in rects())
        time.sleep(.25)
        return result

    def save(name, prompt):
        client.set_value("HomeShortcutName", name)
        client.set_value("HomeShortcutPrompt", prompt)
        close("primary")
        return next(x for x in run.get(path)["Custom"] if x["Name"] == name)["Id"]

    def video_order():
        bounds = rects()
        return [key for _, key in sorted((box["x"], key.removeprefix("StarterModule_"))
                                        for key, box in bounds.items() if key.startswith("StarterModule_video-"))]

    key = "StarterModule_organize"
    width = rects()[key]["w"]
    assert client.info(key)["canDrag"] and client.info(key)["allowDrop"]
    assert width < rects()["ChatComposerSurface"]["w"] / 4
    client.shot(out / "home.png")
    select("Later")
    wait_until(client, lambda: rects()[key]["x"] > rects()["StarterModule_polish"]["x"])
    select("Earlier", context=True)
    wait_until(client, lambda: rects()[key]["x"] < rects()["StarterModule_polish"]["x"])
    select("Copy")
    assert client.req("value", "HomeShortcutPrompt")["value"]
    close("cancel")
    assert not run.get(path)["Custom"]
    client.click("NewHomeShortcut")
    mode = save("续写", "延续前文，写下一段。")
    assert abs(rects()[key]["w"] - width) < 2
    client.shot(out / "four.png")
    select("Edit", mode)
    save("章节续写", "只续写下一段。")
    select("Pin", mode)
    wait_until(client, lambda: rects()["StarterModule_" + mode]["x"] < rects()[key]["x"])
    client.click("NewHomeShortcut")
    long_id = save("撰写人物关系与背景设定的超长快捷模块名称", "这个模块仅用于检查折叠。")
    widths = {}
    for size in (1700, 500, 960):
        client.resize(size, 740, allow_offscreen=True)
        frame = rects()
        composer = frame["ChatComposerSurface"]
        widths[size] = {k: r for k, r in frame.items() if k.startswith("StarterModule_") or k in ("NewHomeShortcut", "MoreStarterModules")}
        assert "NewHomeShortcut" in frame
        for rect in widths[size].values():
            assert rect["x"] >= composer["x"] - 2 and rect["x"] + rect["w"] <= composer["x"] + composer["w"] + 2
        if size == 500:
            assert "MoreStarterModules" in frame
            client.shot(out / "narrow.png")
            folded = "StarterModule_" + long_id
            assert folded not in frame
            client.click("MoreStarterModules")
            wait_until(client, lambda: client.info(folded)["enabled"])
            client.click(folded)
            wait_until(client, lambda: "这个模块仅用于检查折叠。" in client.req("value", "MessageInput")["value"])
            client.set_value("MessageInput", "")
            wait_until(client, lambda: "NewHomeShortcut" in rects())
        if size == 1700:
            assert abs(frame[key]["w"] - width) < 2
            # Five items can exceed the capped landing column even on a large
            # display. Verify availability in the overflow and measure the long
            # title directly below after removal of the temporary pinned card.
            if "StarterModule_" + long_id not in frame:
                assert "MoreStarterModules" in frame
                client.click("MoreStarterModules")
                wait_until(client, lambda: client.info("StarterModule_" + long_id)["enabled"])
                client.click("StarterModule_" + long_id)
                wait_until(client, lambda: "这个模块仅用于检查折叠。" in client.req("value", "MessageInput")["value"])
                client.set_value("MessageInput", "")
                wait_until(client, lambda: "NewHomeShortcut" in rects())
            else:
                assert frame["StarterModule_" + long_id]["w"] > width
            client.shot(out / "five.png")
    # The welcome card already owns video-image. Move across it in one click
    # without moving that entry in the full settings list.
    chat_before = path.read_bytes()
    video_path = path.with_name("video-starter-modules.json")
    client.click("VideoModeItem")
    wait_until(client, lambda: video_order() == ["video-prompt", "video-frames"])
    select("Later", "video-prompt")
    wait_until(client, video_path.exists)
    moved = run.get(video_path)["Order"]
    assert moved == ["video-frames", "video-image", "video-prompt"], moved
    wait_until(client, lambda: video_order() == ["video-frames", "video-prompt"])
    client.click("ChatModeItem")
    wait_until(client, lambda: key in rects())
    assert path.read_bytes() == chat_before
    client.stop()
    client.start(preserve_settings=True)
    from operations import wait_for_workspace
    wait_for_workspace(client)
    client.resize(960, 740)
    assert rects()["StarterModule_" + mode]["x"] < rects()[key]["x"]
    client.click("VideoModeItem")
    wait_until(client, lambda: video_order() == ["video-frames", "video-prompt"])
    select("Earlier", "video-prompt", context=True)
    wait_until(client, lambda: video_order() == ["video-prompt", "video-frames"])
    assert run.get(video_path)["Order"] == ["video-prompt", "video-image", "video-frames"]
    client.click("ChatModeItem")
    wait_until(client, lambda: key in rects())
    assert path.read_bytes() == chat_before
    select("Delete", mode)
    assert "章节续写" in close("cancel")["title"]
    assert len(run.get(path)["Custom"]) == 2
    select("Delete", mode)
    close("primary")
    assert [x["Id"] for x in run.get(path)["Custom"]] == [long_id]
    client.resize(1700, 740, allow_offscreen=True)
    frame = rects()
    assert abs(frame[key]["w"] - width) < 2 and frame["StarterModule_" + long_id]["w"] > width
    client.click(key)
    assert "请根据下面的前文续写小说" in client.req("value", "MessageInput")["value"]
    return {"width": width, "byWindowWidth": widths, "restoredPin": True, "cancelAndDelete": True,
            "usedOverflow": True, "videoOrderAcrossHiddenAction": moved}

