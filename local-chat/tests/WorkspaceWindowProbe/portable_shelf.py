"""Coordinator-only isolated WinUI probe for four-area archive selection."""
import argparse
from hashlib import sha256
from pathlib import Path
import tempfile

import run
from chat_reference import choose, read
from operations import wait_for_workspace
from portable_archive import CENTER, WORKS, fixture, open_client
from product_search import wait_item
from search_sources import click_path
from window_layout import normal_close

MOVED = "2026-12-30T11:00:00+08:00"
AREAS = ("sessions", "video-sessions", "image-sessions", "hanhua-sessions")
IDS = (("stored", "removed"), ("film-b", "film-c"), ("b"*32, "c"*32), ("form-b", "form-c"))


def configure(root, english, palette, font):
    fixture(root)
    data = root / "local-chat/data"
    if english:
        (data / "ui-language.txt").write_text("en-US", encoding="utf-8")
    run.put(data / "appearance.json", dict(PaletteId=palette, ArtworkId=palette, IconId=palette))
    run.put(data / "reading-layout.json", dict(UiFontSize=font))
    documents = [
        run.get(data / "sessions.json"), run.get(data / "video-sessions.json"),
        dict(activeId="a"*32, sessions=[dict(id="a"*32, state="Draft", draft="live")]),
        dict(version=1, active_id="form-a", sessions=[dict(Id="form-a", Title="同名",
             Kind="image", Engine="localQwen", SourcePath="", Glossary="live")], queue=[])]
    for index, (area, ids, doc) in enumerate(zip(AREAS, IDS, documents)):
        hidden = []
        for i, key in enumerate(ids):
            marker = "shelf-" + key
            session = [dict(id=key, title="同名", draftInput=marker),
                       dict(id=key, title="同名", draftPrompt=marker),
                       dict(id=key, prompt="", draft=marker, state="Draft"),
                       dict(Id=key, Title="同名", Glossary=marker, Kind="image", Engine="localQwen", SourcePath="")][index]
            entry = dict(Session=session, Deleted=bool(i), MovedAt=MOVED)
            if index == 2:
                entry["OlderImages"] = i
            hidden.append(entry)
        doc["shelved"] = hidden
        run.put(data / (area + ".json"), doc)


def check_disk(data):
    for area, ids, draft in zip(AREAS, IDS, ("draftinput", "draftprompt", "draft", "glossary")):
        doc = run.get(data / (area + ".json"))
        rows = {}
        for cell in doc["shelved"]:
            entry = {k.lower(): v for k, v in cell.items()}
            item = {k.lower(): v for k, v in entry["session"].items()}
            rows[item["id"]] = (entry["deleted"], item[draft])
        assert len(doc["shelved"]) == 2 and rows == {key: (bool(i), "shelf-"+key) for i, key in enumerate(ids)}, rows
        assert not any(row.get("Id", row.get("id")) in ids for row in doc["sessions"])


def verify(exe, out, english, palette, font):
    out.mkdir(parents=True, exist_ok=True)
    receipt = dict(build=run.sha(exe), english=english, palette=palette, font=font)
    with tempfile.TemporaryDirectory(prefix="shelf-probe-", dir=out) as name:
        root = Path(name).resolve()
        c = open_client(exe, root)
        target = root / "shelf.laibackup"
        count = "4 archived and 4 in the recycle bin" if english else "已归档 4 条，回收站 4 条"
        single = "0 archived and 1 in the recycle bin" if english else "已归档 0 条，回收站 1 条"
        try:
            c.start(configure=lambda r: configure(r, english, palette, font))
            wait_for_workspace(c)
            c.resize(1120, 810)
            click_path(c, *CENTER, "ArchiveLibrary")
            receipt["preview"] = read(c, "ArchiveCounts", count)
            c.shot(out / "library.png")
            choose(c, "cancel")
            assert not target.exists()
            click_path(c, *WORKS, "StudioWorkone", "ArchiveWork")
            details = read(c, "ArchiveDetails", "#movie")
            assert "#film-b" not in details and "#film-c" not in details and "#other" not in details
            choose(c, "cancel")
            click_path(c, *CENTER, "ArchiveLibrary")
            read(c, "ArchiveCounts", count)
            choose(c)
            run.drive_native_file_picker(c, target, saving=True)
            read(c, "ArchiveSavedPath", target.name, seconds=15)
            receipt["package"] = sha256(target.read_bytes()).hexdigest()
            click_path(c, "ArchiveCheckCopy")
            read(c, "ArchiveCounts", count)
            dest = root / "restored"
            dest.mkdir()
            choose(c)
            run.drive_native_folder_picker(c, dest)
            copy = Path(read(c, "ArchiveCopyPath", "LocalAI-", seconds=15)).resolve(strict=True)
            assert copy.parent == dest and (copy / "LocalAI-copy.json").is_file()
            choose(c, "cancel")
            check_disk(copy / "local-chat/data")
            c.resize(480, 760)
            click_path(c, *CENTER, "ArchiveHistory")
            run.drive_native_file_picker(c, target)
            click_path(c, "ArchivePickChats")
            for key, label in zip(IDS[0], ("[Archived]", "[Recycle bin]") if english else ("【已归档】", "【回收站】")):
                name = wait_item(c, "ArchiveChat_" + key)["accessibleName"]
                assert label in name and "同名" in name and "#" + key in name, name
                receipt[key] = name
            c.set_value("ArchiveFilter", "#removed")
            click_path(c, "ArchiveSelectMatches")
            c.shot(out / "selection.png")
            choose(c)
            receipt["selected"] = read(c, "ArchiveCounts", single)
            details = read(c, "ArchiveDetails", "#removed")
            assert "#stored" not in details and "#chat-" not in details
            c.shot(out / "selected-preview.png")
            choose(c, "cancel")
            normal_close(c)
            check_disk(root / "local-chat/data")
            assert list(dest.iterdir()) == [copy]
            receipt["verified"] = ["cancel", "linked work", "library copy", "history filter", "original shelf"]
            run.put(out / "portable-shelf.json", receipt)
        finally:
            if c.process or int(c.desk):
                c.stop()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--exe", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--english", action="store_true")
    parser.add_argument("--palette", default="orbit")
    parser.add_argument("--font", type=int, default=15)
    opts = parser.parse_args()
    verify(opts.exe.resolve(strict=True), opts.out.resolve(), opts.english, opts.palette, opts.font)
