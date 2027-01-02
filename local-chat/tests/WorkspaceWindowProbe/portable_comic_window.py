"""Open a generated comic in the real restore dialog, edit its copy and reopen it."""
import argparse
from contextlib import contextmanager
import hashlib
from pathlib import Path
import shutil
import tempfile
import traceback

import native_review as native
import run
from chat_reference import choose, read
from operations import wait_for_workspace
from portable_archive import CENTER, open_client
from search_sources import click_path
from window_layout import normal_close


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


@contextmanager
def client(exe, base, english, *, install_tools=False, reopen=False):
    def setup(root):
        data = root / "local-chat/data"
        (data / "ui-language.txt").write_text("en-US" if english else "zh-CN", encoding="utf8")
        if install_tools:
            native.copy_tools(root)

    c = open_client(exe, base)
    try:
        c.start(configure=setup, preserve_settings=reopen)
        wait_for_workspace(c)
        c.resize(1120, 840)
        yield c
        normal_close(c)
    finally:
        if c.process or int(c.desk):
            c.stop()


def restore(c, root, incoming, out, report, full, english):
    package = root / incoming.name
    shutil.copyfile(incoming, package)
    dest = root / "receiver"
    dest.mkdir()
    for cancel in (True, False):
        click_path(c, "MoreActionsButton", "StudioChatHome", *CENTER[1:], "ArchiveRestore")
        assert run.drive_native_file_picker(c, package) == "selected"
        msg = read(c, "ArchiveComicReviews", "with review files (1)" if english else "1 项带校对稿")
        assert (f"results only ({int(full)})" if english else f"{int(full)} 项仅保留结果") in msg
        if cancel:
            c.shot(out / "scope.png")
            choose(c, "cancel")
            assert not list(dest.iterdir()) and not list(root.glob("LocalAI-*"))
            report.update(preview=msg, cancelled=True)
        else:
            assert msg == report["preview"]
            choose(c)
            assert run.drive_native_folder_picker(c, dest) == "selected"
    copy = Path(read(c, "ArchiveCopyPath", "LocalAI-", seconds=15)).resolve(strict=True)
    assert copy.parent == dest and (copy / "LocalAI-copy.json").is_file()
    choose(c, "cancel")
    return copy


def check_pages(work, expected):
    for folder, field in (("typeset_in", "inputs"), ("out", "outputs")):
        assert [digest(work / folder / p) for p in ("01.png", "02.png")] == expected[field]
    assert digest(work / ".image-proof-id") == expected["proof"]


def inspect(c, record, expected, out, report, *, legacy, full, english, reopen):
    _, first, locked, target = expected["keys"]
    before = run.get(record)
    check_pages(record.parent, expected)
    c.click("HanhuaModeItem")
    if full and not reopen:
        c.select("HanhuaSessionPicker", "review-b")
        report["neighbor"] = read(c, "HanhuaJobStatus", "Open available" if english else "可打开已有译图")
        if "HanhuaReviewButton" in c.req("rects")["bounds"]:
            assert not c.info("HanhuaReviewButton")["enabled"]
    c.select("HanhuaSessionPicker", "review-a")
    report["statusText"] = read(c, "HanhuaJobStatus", "Review images" if english else "可在副本中复核图片")
    native.wait_until(c, lambda: c.info("HanhuaReviewButton").get("enabled"))
    c.click("HanhuaReviewButton")
    editor = native.Review.wait_title(c, native.review_title(False, english))
    wait = lambda condition: native.wait_until(c, condition)
    wait(lambda: first in [row["id"] for row in editor.rows()])
    report["controls"] = native.check_review_language(editor, game=False, english=english)
    editor.select(first)
    wait(lambda: editor.info(editor.editor())["text"] == "第一页手改")
    editor.click("›")
    wait(lambda: target in [row["id"] for row in editor.rows()])
    editor.select(target)
    edit = "接收后手改"
    value = edit if reopen else "第二页校对"
    wait(lambda: editor.info(editor.editor())["text"] == value)
    if not reopen:
        editor.set_editor(edit)
        editor.click("Save here" if english else "只改此处")
        wait(lambda: run.get(record)["overrides"][target]["translation"] == edit)
    else:
        report["capture"] = native.capture_review(editor, out, "page2")
    editor.close()
    wait(lambda: c.info("HanhuaReviewButton").get("enabled"))
    after = run.get(record)
    overrides = after["overrides"]
    assert overrides[target]["translation"] == edit
    assert overrides[first]["translation"] == "第一页手改" and overrides[locked]["pinned"]
    assert {k: v for k, v in before["overrides"].items() if k != target} == {
        k: v for k, v in overrides.items() if k != target}
    if not legacy:
        assert len(after["characters"]) == 2 and after["characters"] == before["characters"]
        assert overrides[first]["example_origin"]["character_name"] == "澪"
        origin = overrides[target]["example_origin"]
        assert (origin["file"], origin["page_number"], origin["box_number"], origin["character_name"]) == (
            "02.png", 2, 7, "空")
        report["origin"] = origin
    check_pages(record.parent, expected)
    report["reopened" if reopen else "edited"] = True


def exercise(exe, out, fixtures, *, full, english, legacy):
    out.mkdir(parents=True, exist_ok=False)
    report = dict(status="FAIL", english=english, full=full, legacy=legacy, payload=run.sha(exe))
    try:
        native.TOOLS = exe.parent / "Resources/hanhua/tools"
        report["tools"] = {f: digest(native.TOOLS / f) for f in
                           ("image_text_review.py", "translation_memory.py", "character_memory.py")}
        incoming = fixtures / ("full.laibackup" if full else "work.laipack")
        expected = run.get(fixtures / "expected.json")
        report["package"] = digest(incoming)
        with tempfile.TemporaryDirectory(dir=out, prefix="comic-") as directory:
            root = run.picker_root(directory)
            with client(exe, root, english) as c:
                copy = restore(c, root, incoming, out, report, full, english)
            record, = (copy / "local-chat/data").rglob("图片复核.json")
            for reopen in (False, True):
                with client(exe, copy, english, install_tools=not reopen, reopen=reopen) as c:
                    inspect(c, record, expected, out, report, legacy=legacy, full=full,
                            english=english, reopen=reopen)
            assert digest(incoming) == report["package"]
        report.update(status="PASS", imagesUnchanged=True)
    except Exception:
        report["error"] = traceback.format_exc()
        raise
    finally:
        run.put(out / "receipt.json", report)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--exe", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--fixtures", type=Path, required=True)
    parser.add_argument("--english", action="store_true")
    parser.add_argument("--full", action="store_true")
    parser.add_argument("--legacy", action="store_true")
    args = parser.parse_args()
    if not __debug__:
        raise RuntimeError("Assertions must be enabled")
    exercise(args.exe.resolve(strict=True), args.out.resolve(), args.fixtures.resolve(strict=True),
             english=args.english, full=args.full, legacy=args.legacy)
