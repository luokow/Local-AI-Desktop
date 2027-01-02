"""Independent, isolated WinUI probe. No API, model or executable from the backup."""
import argparse
import hashlib
from pathlib import Path
import tempfile
import traceback
from zipfile import ZipFile

import run
from chat_continuity import menu_item, session
from chat_reference import choose, read
from footer_actions import wait_until
from operations import wait_for_workspace
from portable_archive import CENTER, open_client
from search_sources import click_path
from window_layout import normal_close


def exercise(exe, out, english):
    out.mkdir(parents=True, exist_ok=False)
    report = dict(status="FAIL", english=english, exe=str(exe),
                  sha256=hashlib.sha256(exe.read_bytes()).hexdigest())

    def start(base, seed=False):
        def setup(root):
            data = root / "local-chat/data"
            (data / "ui-language.txt").write_text("en-US" if english else "zh-CN", encoding="utf-8")
            run.put(data / "appearance.json", dict(PaletteId="orbit" if english else "ripple"))
            if seed:
                run.put(data / "sessions.json", dict(version=1, activeId="A",
                        sessions=[session("A", [], draftInput="留下未发草稿")]))
        c = open_client(exe, base)
        if english:
            c.ratios = dict(UiFontSize=22, InputFontSize=24)
        try:
            c.start(configure=setup)
            wait_for_workspace(c)
            c.resize(480 if english else 1120, 760 if english else 840)
            return c
        except Exception:
            c.stop()
            raise

    def library(c):
        menu_item(c, "MoreActionsButton", "ChatDocumentLibrary", "Local documents…" if english else "本机资料夹…")
        c.click("ChatDocumentLibrary")
        read(c, "LibrarySource")

    def close_review(c):
        c.window_key(27)
        wait_until(c, lambda: "DocumentEdit" not in c.req("interactive-rects")["bounds"])

    def save_edits(c, root):
        folder = root / "inputs"
        folder.mkdir()
        source = folder / "ending.txt"
        source.write_bytes(b"same\r\nsame\r\noriginal ending\n")
        (folder / "unselected.txt").write_bytes(b"NEVER_INCLUDE_A_NEIGHBOUR")
        library(c)
        c.click("LibraryFolder")
        assert run.drive_native_folder_picker(c, folder) == "selected"
        read(c, "LibraryStatus", "2 files" if english else "匹配 2 份")
        c.set_value("LibraryQuery", "original ending")
        assert read(c, "LibraryCopy", "original ending") == "original ending"
        c.set_value("LibraryCopy", "手改结局")
        c.click("LibrarySave")
        read(c, "LibraryStatus", "Local copy saved" if english else "已保存本机副本")
        choose(c, "cancel")
        click_path(c, "HanhuaModeItem", "StudioHomeMore", "StudioDocumentTranslation", "DocumentImport")
        assert run.drive_native_file_picker(c, source) == "selected"
        click_path(c, "DocumentNext")
        c.set_value("DocumentEdit", "第二处")
        c.click("DocumentAccept")
        read(c, "DocumentProgress", "confirmed 1" if english else "已确认 1")
        close_review(c)
        tasks = root / "local-chat/data/document-translations"
        info = run.get(next(tasks.glob("*/task.json")))
        assert source.read_bytes() == b"same\r\nsame\r\noriginal ending\n"
        return info["Id"]

    def restore(c, root, key):
        click_path(c, "ChatModeItem", *CENTER, "ArchiveLibrary")
        report["scope"] = read(c, "ArchiveDocuments", "entire source" if english else "整份原件")
        report["details"] = read(c, "ArchiveDetails", "#" + key)
        assert "unselected.txt" not in report["details"]
        assert ("Document corrections" if english else "资料夹校正") in report["details"]
        c.shot(out / "before-save.png")
        choose(c, "cancel")
        assert not list(root.glob("*.laibackup"))
        click_path(c, *CENTER, "ArchiveLibrary")
        read(c, "ArchiveDetails", "#" + key)
        target = root / "sample.laibackup"
        choose(c)
        assert run.drive_native_file_picker(c, target, saving=True) == "selected"
        read(c, "ArchiveSavedPath", target.name, seconds=15)
        with ZipFile(target) as package:
            for name in package.namelist():
                assert b"NEVER_INCLUDE_A_NEIGHBOUR" not in package.read(name)
        (root / "inputs").rename(root / "away")
        click_path(c, "ArchiveCheckCopy")
        read(c, "ArchiveDocuments", "automatically" if english else "不会自动")
        read(c, "ArchiveDetails", "#" + key)
        dest = root / "destination"
        dest.mkdir()
        choose(c)
        assert run.drive_native_folder_picker(c, dest) == "selected"
        copy = Path(read(c, "ArchiveCopyPath", "LocalAI-", seconds=15)).resolve(strict=True)
        assert copy.parent == dest and (copy / "LocalAI-copy.json").is_file()
        choose(c, "cancel")  # Only the original probe executable may open the isolated copy.
        return copy

    def review(c, base, key):
        assert read(c, "MessageInput", "留下未发草稿") == "留下未发草稿"
        library(c)
        click_path(c, "LibraryRestored")
        read(c, "LibraryStatus", "1 files" if english else "匹配 1 份")
        c.set_value("LibraryQuery", "手改结局")
        assert read(c, "LibraryCopy", "手改结局") == "手改结局"
        assert read(c, "LibraryOriginal", "original ending") == "original ending"
        c.shot(out / "correction.png")
        choose(c, "cancel")
        click_path(c, "HanhuaModeItem", "StudioHomeMore", "StudioDocumentTranslation", "DocumentResume" + key)
        report["counts"] = read(c, "DocumentProgress", "unsent 3" if english else "未发 3")
        c.shot(out / "reopened.png")
        click_path(c, "DocumentTranslateAll", "DocumentDecline")
        c.set_value("DocumentFilename", "copy.txt")
        c.click("DocumentExport")
        assert run.drive_native_folder_picker(c, base) == "selected"
        exported = base / "copy.txt"
        read(c, "DocumentNotice", "copy.txt", seconds=15)
        assert exported.is_file()
        assert exported.read_bytes() == "same\r\n第二处\r\noriginal ending\n".encode()
        close_review(c)
        state = base / "local-chat/data/document-translations" / key
        original = Path(run.get(state / "task.json")["Original"]).resolve(strict=True)
        assert base in original.parents and original.name == "ending.txt"
        assert original.read_bytes() == (state / "source.bin").read_bytes()
        report["rows"] = run.get(state / "state-0.json")["Rows"]
        assert [row["Accepted"] for row in report["rows"]] == [False, True, False]
        assert all(row["Delivery"] == 0 and not row["Model"] for row in report["rows"])
        assert (state / "source.bin").read_bytes() == b"same\r\nsame\r\noriginal ending\n"

    try:
        with tempfile.TemporaryDirectory(dir=out, prefix="documents-") as directory:
            root = run.picker_root(directory)
            client = start(root, seed=True)
            try:
                key = save_edits(client, root)
                copy = restore(client, root, key)
                normal_close(client)
            finally:
                if client.process or int(client.desk):
                    client.stop()
            client = start(copy)
            try:
                review(client, copy, key)
                normal_close(client)
            finally:
                if client.process or int(client.desk):
                    client.stop()
            assert (root / "away/ending.txt").read_bytes() == b"same\r\nsame\r\noriginal ending\n"
            report.update(status="PASS", sourceUnchanged=True, draftPreserved=True, task=key)
    except Exception:
        report["error"] = traceback.format_exc()
        raise
    finally:
        run.put(out / "result.json", report)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--exe", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--english", action="store_true")
    args = parser.parse_args()
    exercise(args.exe.resolve(strict=True), args.out.resolve(), args.english)
