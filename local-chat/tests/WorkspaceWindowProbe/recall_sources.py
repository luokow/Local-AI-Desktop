"""Check draft source identity during history previews and immediate media changes."""
import argparse
import json
from pathlib import Path
import shutil
import socket
import tempfile
import traceback
from urllib.parse import urlsplit

import recall_drafts as recall
import run
from operations import wait_for_workspace
from product_search import wait_item
from window_layout import normal_close


FIRST, SECOND = "<Picture 1>", "<Picture 2>"
HISTORY = "画出 <Picture 2> 的远景。"
OTHER = "另一段未发草稿"


def configure(root, partial):
    data = root / "local-chat/data"
    old, new = root / "previous", root / "selected"
    old.mkdir()
    new.mkdir()
    assets = Path(__file__).resolve().parents[2] / "src/QwenLocalChat.WinUI/Assets"
    files = [("same.png", "BrandApricot.png", "BrandCoast.png")]
    if partial:
        files.append(("second.png", "BrandLemon.png", "BrandCinema.png"))
    for name, original, selected in files:
        shutil.copyfile(assets / original, old / name)
        shutil.copyfile(assets / selected, new / name)
    draft = "按 <Picture 1> 的颜色画 <Picture 2> 。" if partial else "按 <Picture 1> 的颜色。"
    session = dict(id="A", title="同名素材", conditioningMode="single_reference_image",
                   draftPrompt=draft, automaticMedia=False, automaticDuration=False, qualityMode="manual",
                   referenceImagePaths=[str(new / name) for name, _, _ in files],
                   promptTagSources={f"<Picture {i}>": str(old / name)
                                     for i, (name, _, _) in enumerate(files, 1)})
    other = dict(id="B", title="同名素材", draftPrompt=OTHER, conditioningMode="text")
    run.put(data / "video-sessions.json", dict(version=1, activeId="B", sessions=[session, other]))
    (data / "ui-language.txt").write_text("zh-CN", encoding="utf-8")


def reject_missing(c, log):
    # Exercise the local validation failure only. Require an empty service stub,
    # a private endpoint that cannot listen, and an already visible missing-file error.
    profiles = run.get(c.dir / "runtime/video-model-profiles.json")["profiles"]
    assert len(profiles) == 1
    service = profiles[0]["Service"]
    address = urlsplit(service["BaseUri"])
    stub = Path(service["comfyUiRoot"])
    assert address.hostname == "127.0.0.1" and address.port == service["port"]
    assert stub.resolve() == c.dir / "ComfyUI" and stub.is_file() and stub.stat().st_size == 0
    with socket.socket() as fence:
        fence.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        fence.bind(("127.0.0.1", address.port))
        plan = c.req("video-plan")
        assert plan["editLabel"] == "检查素材" and SECOND + " 没有对应素材" in plan["preview"]
        assert c.req("value", "VideoPromptInput")["value"] == HISTORY
        c.click("StartVideoButton")
        log["validation"] = recall._wait(lambda: c.req("value", "VideoJobStatus")["value"],
                                         lambda value: SECOND + " 没有对应素材" in value,
                                         "expected a missing-file error")


def accept(c, text, before, after):
    c.click("VideoShotPreviewButton")
    wait_item(c, "ExpandedShotRebindButton", seconds=8)
    run.wait_value(c, "ExpandedEditorText", text)
    warning = c.req("video-plan")["warning"]
    assert before in warning and after in warning, warning
    c.click("ExpandedShotRebindButton")
    recall._wait(lambda: c.req("video-plan").get("warning"), lambda text: not text, "warning after confirmation")
    c.click("ExpandedEditorCloseButton")
    run.wait_value(c, "VideoPromptInput", text)
    return warning


def exercise(c, partial, log):
    box, picker, filename, _ = recall.VIDEO

    def saved():
        records = run.get(c.dir / "local-chat/data" / filename)["sessions"]
        item = next(row for row in records if row["id"] == "A")
        assert not item.get("activeJob") and not item.get("lastPrompt")
        return dict(text=item["draftPrompt"], paths=item["referenceImagePaths"], sources=item["promptTagSources"])

    def preview():
        return c.req("video-plan").get("preview") or ""

    def switch():
        c.select(picker, "B")
        run.wait_value(c, box, OTHER)
        state = saved()
        c.select(picker, "A")
        run.wait_value(c, box, original["text"])
        return state

    old1, new1 = (str(c.dir / folder / "same.png") for folder in ("previous", "selected"))
    old2, new2 = (str(c.dir / folder / "second.png") for folder in ("previous", "selected"))
    original = log["original"] = saved()
    c.click("VideoModeItem")
    run.wait_value(c, box, OTHER)
    c.select(picker, "A")
    run.wait_value(c, box, original["text"])
    log["initial"] = recall._wait(preview, lambda value: old1 in value and new1 in value, "initial warning")
    c.req("seedRecall", box, HISTORY)
    assert recall._arrow(c, box, run.con.VK_UP) == HISTORY
    log["preview"] = recall._wait(preview, lambda value: SECOND in value, "history missing")
    expected = {FIRST: old1}
    if partial:
        log["partial"] = accept(c, HISTORY, old2, new2)
        assert old1 not in log["partial"] and FIRST not in log["partial"]
        expected[SECOND] = new2
    else:
        assert len(original["paths"]) == 1
        reject_missing(c, log)
    assert recall._arrow(c, box, run.con.VK_DOWN) == original["text"]
    restored = log["restored"] = switch()
    assert restored == dict(original, sources=expected), restored
    log["unconfirmed"] = recall._wait(preview, lambda value: old1 in value and new1 in value, "warning lost")

    # Now explicitly confirm the visible draft. A later switch must not resurrect its old warning.
    log["confirmation"] = accept(c, original["text"], old1, new1)
    confirmed = log["confirmed"] = switch()
    assert confirmed == dict(original, sources={**expected, FIRST: new1}), confirmed
    log["final"] = preview()
    assert log["final"] and old1 not in log["final"] and old2 not in log["final"]

    if not partial:
        # One free slot. A repeat must not crowd out the next distinct pick.
        picks = c.req("video-pick-reference-images", "2", json.dumps([new1, old1]))
        log["picks"] = picks
        assert picks == [new1, old1] and saved() == dict(confirmed, paths=picks)
        c.set_value(box, "手改稿，保留“海边”。@")
        c.req("video-end", box)
        labels = recall._wait(lambda: c.req("video-suggestions", "VideoMentionList").get("labels"),
                              lambda rows: rows and len(rows) == 2, "missing reference choices")
        log["choices"] = labels
        assert "selected" in labels[0] and FIRST in labels[0] and "previous" in labels[1] and SECOND in labels[1]
        recall._wait(saved, lambda state: not state["sources"], "deleted tag still bound")
        c.req("video-type-and-clear", "ClearReference_image_图1", original["text"])
        log["immediate"] = recall._wait(saved, lambda state: state["paths"] == [old1], "first image not removed")
        expected = dict(confirmed, paths=[old1])
        assert log["immediate"] == expected and switch() == expected
        log["afterRemoval"] = recall._wait(preview, lambda value: new1 in value and old1 in value,
                                          "a pending tag silently followed the new first image")


FRAME_DRAFT = "手改稿，保留窗台上的书。"
FRAME_OTHER = "另一份手稿，保留 <Picture 2> 的花。"


def frame_paths(root):
    return tuple(str(root / folder / "same.png") for folder in ("opening", "ending", "replacement"))


def configure_frames(root):
    from PIL import Image

    data = root / "local-chat/data"
    paths = frame_paths(root)
    for path, color in zip(paths, ("red", "blue", "green")):
        Path(path).parent.mkdir()
        Image.new("RGB", (384, 384), color).save(path)
    a, b, x = paths
    common = dict(title="同名素材", conditioningMode="first_last_frame", automaticMedia=False,
                  automaticDuration=False, qualityMode="manual")
    # A is an older record without promptTagSources. B has the same slot paths as A
    # at picker launch, so a path comparison alone cannot protect the other draft.
    session = dict(common, id="A", draftPrompt=FRAME_DRAFT, lastPrompt="甲旧稿",
                   firstFramePath=a, lastFramePath=b, referenceImagePaths=[x])
    other = dict(common, id="B", draftPrompt=FRAME_OTHER, lastPrompt="乙旧稿",
                 firstFramePath=b, lastFramePath=a, referenceImagePaths=[a], promptTagSources={SECOND: a})
    run.put(data / "video-sessions.json", dict(version=1, activeId="A", sessions=[session, other]))
    (data / "ui-language.txt").write_text("zh-CN", encoding="utf-8")


def check_frames(document, paths, owner, text, first, last, sources):
    a, b, x = paths
    rows = document["sessions"]
    assert document["activeId"] == owner and sorted(row["id"] for row in rows) == ["A", "B"], document
    actual = {}
    for row in rows:
        assert row["title"] == "同名素材" and row["conditioningMode"] == "first_last_frame", row
        assert not row.get("activeJob") and not row.get("lastError"), row
        actual[row["id"]] = (row["draftPrompt"], row.get("firstFramePath"), row.get("lastFramePath"),
                             row.get("promptTagSources") or {}, row["referenceImagePaths"], row["lastPrompt"])
    assert actual["A"] == (text, first, last, sources, [x], "甲旧稿"), actual
    assert actual["B"] == (FRAME_OTHER, b, a, {SECOND: a}, [a], "乙旧稿"), actual
    return actual


def exercise_frames(c, log, reopened):
    box, picker, filename, _ = recall.VIDEO
    paths = frame_paths(c.dir)
    a, b, x = paths
    plain, opening, ending = FRAME_DRAFT, FRAME_DRAFT + "参照 <Picture 1>。", FRAME_DRAFT + "参照 <Picture 2>。"
    swap = "SwapVideoFramesButton"
    store = c.dir / "local-chat/data" / filename

    def check(step, text, first, last, sources, *warning, owner="A"):
        run.wait_value(c, box, text if owner == "A" else FRAME_OTHER)
        assert c.req("selected", picker)["id"] == owner
        saved = recall._wait(lambda: run.get(store),
                             lambda data: any(row["id"] == "A" and row.get("firstFramePath") == first
                                              and row.get("lastFramePath") == last for row in data["sessions"]), step)
        log[step] = dict(owner=owner, records=check_frames(saved, paths, owner, text, first, last, sources))
        shown = [c.info(slot + "FramePathText").get("tooltip") for slot in ("First", "Last")]
        log[step]["displayedPaths"] = shown
        assert shown == ([first, last] if owner == "A" else [b, a]), (step, shown)
        label = "检查素材" if warning else "拍摄要求"
        plan = recall._wait(lambda: c.req("video-plan"),
                            lambda p: p["editLabel"] == label and p["preview"]
                            and all(part in p["preview"] for part in warning), step)
        log[step]["preview"] = plan["preview"]

    def pick(slot, **result):
        c.req("video-pick-frame", "Pick" + slot + "FrameButton", json.dumps(result))

    c.click("VideoModeItem")
    if not reopened:
        check("legacy", plain, a, b, {})
        c.req("video-type-and-clear", swap, opening)
        check("swap", opening, b, a, {FIRST: a}, FIRST, a, b)
        c.select(picker, "B")
        check("away", opening, b, a, {FIRST: a}, owner="B")
        c.select(picker, "A")
        check("back", opening, b, a, {FIRST: a}, FIRST, a, b)
        return

    check("reopened", opening, b, a, {FIRST: a}, FIRST, a, b)
    c.click(swap)
    check("undo", opening, a, b, {FIRST: a})
    c.req("video-type-and-clear", swap, plain)
    check("deleted", plain, b, a, {})
    c.req("video-type-and-clear", "ClearFirstFrameButton", opening)
    check("missingFirst", opening, None, a, {FIRST: b}, FIRST + " 没有对应素材")
    pick("First", path=x)
    check("refill", opening, x, a, {FIRST: b}, FIRST, b, x)
    pick("First", path=b)
    check("restoreFirst", opening, b, a, {FIRST: b})
    for slot, text, tag, original, first, last in (
            ("Last", ending, SECOND, a, b, x), ("First", opening, FIRST, b, x, a)):
        pick(slot, text=text, path=x)
        check("replace" + slot, text, first, last, {tag: original}, tag, original, x)
        pick(slot, path=original)
        check("undo" + slot, text, b, a, {tag: original})
        pick(slot, path=None)
        check("cancel" + slot, text, b, a, {tag: original})
        pick(slot)  # Keep the chooser pending while switching through the normal session picker.
        c.select(picker, "B")
        run.wait_value(c, box, FRAME_OTHER)
        c.req("video-return-frame", "", x)
        check("late" + slot, text, b, a, {tag: original}, owner="B")
        c.select(picker, "A")
        check("afterLate" + slot, text, b, a, {tag: original})
    c.req("video-type-and-clear", "ClearLastFrameButton", ending)
    check("missingLast", ending, b, None, {SECOND: a}, SECOND + " 没有对应素材")
    pick("Last", path=a)
    check("restoreLast", ending, b, a, {SECOND: a})
    pick("Last")
    c.click(swap)
    c.req("video-return-frame", "", x)
    check("newerChoice", ending, a, b, {SECOND: a}, SECOND, a, b)
    pick("Last")
    c.click("ClearFirstFrameButton")
    c.req("video-return-frame", "", x)
    check("otherSlotChanged", ending, None, x, {SECOND: a}, SECOND, a, x)
    pick("First", path=b)
    pick("Last", path=a)
    pick("First")
    c.select(picker, "B")
    run.wait_value(c, box, FRAME_OTHER)
    c.req("video-return-frame", "error")
    check("lateError", ending, b, a, {SECOND: a}, owner="B")
    c.select(picker, "A")  # Leaving B also captures any error written to the wrong view.
    check("afterLateError", ending, b, a, {SECOND: a})
    pick("First")
    c.req("video-return-frame", "error")
    log["currentError"] = recall._wait(lambda: c.req("value", "VideoJobStatus")["value"],
                                       lambda status: "frame-picker-failure" in status, "current picker failure hidden")


def exercise_mentions(c, log):
    c.click("VideoModeItem")
    c.select("VideoSessionPicker", "A")
    draft = "保留未提交文字 @"

    def bounds():
        return c.req("interactive-rects")["bounds"]

    def suggest(box, listing):
        c.set_value(box, "保留未提交文字")
        c.set_value(box, draft)
        c.req("video-end", box)
        wait_item(c, listing)
        labels = c.req("video-suggestions", listing)["labels"]
        assert labels and FIRST in labels[0], labels

    box, listing = "VideoPromptInput", "VideoMentionList"
    suggest(box, listing)
    for source in (box, listing):
        inside = c.req("studio-surface", source)
        assert inside["adapter"] and inside["mentions"], inside
    c.window_key(run.con.VK_TAB)
    recall._wait(lambda: c.req("value", box)["value"], lambda v: FIRST in v, "choice not inserted")
    log["selected"] = c.req("value", box)["value"]
    suggest(box, listing)
    outside = c.req("studio-surface", "VideoLayoutRoot")
    assert outside["adapter"] and not outside["mentions"], outside
    assert listing not in bounds() and c.req("value", box)["value"] == draft
    log["outside"] = outside
    c.click("ExpandVideoInputButton")
    box, listing = "ExpandedEditorText", "ExpandedMentionList"
    suggest(box, listing)
    c.window_key(run.con.VK_ESCAPE)
    recall._wait(bounds, lambda r: listing not in r and box in r, "Escape dismissed the whole editor")
    assert c.req("value", box)["value"] == draft
    c.window_key(run.con.VK_ESCAPE)
    recall._wait(bounds, lambda r: box not in r, "expanded editor was left open")
    run.wait_value(c, "VideoPromptInput", draft)
    log["expanded"] = {"oneLayer": True, "preserved": draft}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--exe", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    scope = parser.add_mutually_exclusive_group()
    scope.add_argument("--frames-only", action="store_true")
    scope.add_argument("--mentions-only", action="store_true")
    args = parser.parse_args()
    if not __debug__:
        raise RuntimeError("Assertions required for the isolated validation probe")
    out = args.out.resolve()
    exe = args.exe.resolve(strict=True)
    out.mkdir(parents=True, exist_ok=True)
    log = dict(status="RUNNING", sha256=run.sha(exe))
    try:
        cases = ("frames",) if args.frames_only else ("mentions",) if args.mentions_only else ("missing", "partial", "frames", "mentions")
        for name in cases:
            with tempfile.TemporaryDirectory(prefix=name + "-", dir=out) as folder:
                root = Path(folder)
                log[name] = {}
                def setup(directory):
                    if name == "frames":
                        configure_frames(directory)
                    else:
                        configure(directory, name == "partial")

                for launch in range(2 if name == "frames" else 1):
                    c = run.Client(exe, root, False)
                    c.extra_env["LOCAL_AI_USER_ROOT"] = str(root / "test-user")
                    try:
                        c.start(None if launch else setup)
                        wait_for_workspace(c)
                        c.resize(1110, 810)
                        settings = run.get(root / "local-chat/data/settings.json")
                        assert settings["startup_model"] == "none" and not settings["use_memos"]
                        if name == "mentions":
                            exercise_mentions(c, log[name])
                        elif name == "frames":
                            exercise_frames(c, log[name], reopened=bool(launch))
                        else:
                            exercise(c, name == "partial", log[name])
                        normal_close(c)
                    except BaseException:
                        c.stop()
                        raise
        log["status"] = "PASS"
    except Exception:
        log.update(status="FAIL", error=traceback.format_exc())
        raise
    finally:
        run.put(out / "receipt.json", log)


if __name__ == "__main__":
    main()
