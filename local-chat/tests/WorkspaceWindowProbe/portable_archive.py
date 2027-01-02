"""Run only with the isolated WinUI probe. No service, account or generation."""
import argparse
import base64
import hashlib
from pathlib import Path
import tempfile
import uuid

import run
from chat_reference import choose, read
from footer_actions import wait_until
from operations import wait_for_workspace
from product_search import wait_item
from search_sources import click_path
from window_layout import normal_close

PNG = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII=")
WORKS = ("StudioAction", "StudioWorks")
CENTER = WORKS + ("ArchiveCenter",)


def fixture(root):
    data = root / "local-chat/data"
    chats = run.get(run.HERE / "fixtures/history/sessions.json")
    chats["activeId"] = "chat-history"
    run.put(data / "sessions.json", chats)
    run.put(root / "history.json", chats)
    frame = root / "third.png"
    frame.write_bytes(PNG)
    start = dict(path=str(frame), sha256=hashlib.sha256(PNG).hexdigest(), imageId=uuid.uuid4().hex,
                 frameId=uuid.uuid4().hex, caption="第三张")
    board = dict(shots=[dict(action="船离岸", seconds=5), dict(action="停船", seconds=5, openingFrame=start)])
    run.put(data / "video-sessions.json", dict(version=1, activeId="other", sessions=[
        dict(id="other", title="河岸", draftPrompt="UNSELECTED"),
        dict(id="movie", title="河岸", draftPrompt="做一个 10 秒的视频，第 1 镜：船离岸。第 2 镜：停船", storyboardDraft=board)]))
    book = dict(works=[], trips=[])
    for key, target in [("one", "movie"), ("two", "other")]:
        book["works"].append(dict(id=key, name="河岸", items=[]))
        source = dict(area="Chat", session="chat-history", item="excerpt", version="v1",
                      caption="选段", text="手改的选段" if key == "one" else "UNSELECTED")
        book["trips"].append(dict(id="trip-" + key, workId=key, source=source, destination="Video",
                                  targetSession=target, picks=[], priorChoice=None))
    run.put(data / "creative-studio.json", book)


def open_client(exe, root):
    c = run.Client(exe, root, False, history=False)
    c.extra_env["LOCAL_AI_USER_ROOT"] = str(root / "test-user")
    return c


def check_single(c):
    details = read(c, "ArchiveDetails", "#one")
    assert "#movie" in details and "#two" not in details and "#other" not in details
    return details


def export_and_restore(exe, root, record, relink=False):
    c = open_client(exe, root)
    try:
        c.start(configure=fixture)
        wait_for_workspace(c)
        c.resize(1120, 810)
        target = root / "copy.laipack"
        click_path(c, *WORKS, "StudioWorkone", "ArchiveWork")
        check_single(c)
        choose(c, "cancel")
        assert not target.exists()
        if relink:
            # First expose a changed file at the recorded path, and a second
            # identically named but unrelated file in the chosen search root.
            wrong = root / "unrelated"
            moved = root / "new location"
            wrong.mkdir()
            (moved / "nested").mkdir(parents=True)
            (root / "third.png").rename(moved / "nested" / "renamed.png")
            (root / "third.png").write_bytes(PNG + b"changed")
            (wrong / "third.png").write_bytes(PNG + b"other")
        click_path(c, *WORKS, "StudioWorkone", "ArchiveWork")
        if relink:
            assert "内容改变" in check_single(c)
            click_path(c, "ArchiveReconnect")
            run.drive_native_folder_picker(c, wrong)
            assert "内容改变" in check_single(c)
            click_path(c, "ArchiveReconnect")
            run.drive_native_folder_picker(c, moved)
            found = read(c, "ArchiveDetails", "已按摘要找回")
            assert "renamed.png" in found and str(wrong) not in found
            record["relink"] = dict(rejectedWrongFile=True, renamedNestedMatch=True)
        record["work"] = check_single(c)
        choose(c)
        run.drive_native_file_picker(c, target, saving=True)
        read(c, "ArchiveSavedPath", target.name, seconds=15)
        assert target.is_file()
        (root / "third.png").rename(root / "third.gone")
        if relink:
            (moved / "nested" / "renamed.png").rename(root / "offline.gone")
            assert (root / "third.gone").read_bytes() == PNG + b"changed"
        click_path(c, "ArchiveCheckCopy")
        record["preview"] = check_single(c)
        dest = root / "restored"
        dest.mkdir()
        choose(c)
        run.drive_native_folder_picker(c, dest)
        copy = Path(read(c, "ArchiveCopyPath", "LocalAI-", seconds=15)).resolve(strict=True)
        assert copy.parent == dest and (copy / "LocalAI-copy.json").is_file()
        # The probe harness, not an unmanaged second process, will reopen this copy.
        choose(c, "cancel")
        click_path(c, *CENTER, "ArchiveReopen")
        run.drive_native_folder_picker(c, copy)
        assert Path(read(c, "ArchiveCopyPath", "LocalAI-")).resolve() == copy
        choose(c, "cancel")
        click_path(c, *CENTER, "ArchiveLibrary")
        record["library"] = read(c, "ArchiveDetails", "#two")
        assert "#one" in record["library"] and "#chat-history" in record["library"]
        choose(c, "cancel")
        c.resize(480, 760)
        click_path(c, *CENTER, "ArchiveHistory")
        run.drive_native_file_picker(c, root / "history.json")
        click_path(c, "ArchivePickChats")
        wait_item(c, "ArchiveFilter")
        c.set_value("ArchiveFilter", "#chat-history")
        click_path(c, "ArchiveSelectMatches")
        choose(c)
        record["filtered"] = read(c, "ArchiveDetails", "#chat-history")
        assert "#chat-same-title" not in record["filtered"] and "#chat-draft" not in record["filtered"]
        choose(c, "cancel")
        normal_close(c)
        return copy
    finally:
        if c.process or int(c.desk):
            c.stop()


def shot(data):
    doc = run.get(data / "video-sessions.json")
    rows = [s for s in doc["sessions"] if s["id"] == "movie"]
    assert len(rows) == 1
    return rows[0]["storyboardDraft"]["shots"][1]


def check_reopen(exe, copy, edit):
    data = copy / "local-chat/data"
    c = open_client(exe, copy)
    try:
        c.start()
        wait_for_workspace(c)
        c.resize(1120, 810)
        click_path(c, "VideoModeItem")
        c.edit_video_draft()
        click_path(c, "VideoShotPreviewButton")
        expected = "停船" if edit else "靠岸"
        assert read(c, "VideoStoryboardAction_2", expected) == expected
        assert read(c, "VideoStoryboardAction_1") == "船离岸"
        if edit:
            c.set_value("VideoStoryboardAction_2", "靠岸")
            choose(c)
            wait_until(c, lambda: shot(data)["action"] == "靠岸")
        else:
            choose(c, "cancel")
        normal_close(c)
    finally:
        if c.process or int(c.desk):
            c.stop()


def verify_recipe(exe, out):
    """Export the selected image, disconnect its folder, then reopen the restored copy."""
    from PIL import Image
    import zipfile
    out.mkdir(parents=True, exist_ok=True)
    keys = ("a" * 32, "b" * 32)
    with tempfile.TemporaryDirectory(prefix="recipe-probe-", dir=out) as folder:
        root = Path(folder).resolve()
        data = root / "local-chat/data"
        originals = data / "generated-images"
        originals.mkdir(parents=True)
        rows = []
        for index, key in enumerate(keys):
            image = originals / (key + ".png")
            Image.new("RGB", (720, 1280), ("#435e6a", "#efcc83")[index]).save(image)
            content = image.read_bytes()
            rows.append(dict(id=key, state="Completed", prompt="同名图片", draft=("只保留黄昏", "不能带入的另一张")[index],
                             settings=dict(width=720, height=1280),
                             local=dict(origin="Disk", sha256=hashlib.sha256(content).hexdigest(), length=len(content))))
        run.put(data / "image-sessions.json", dict(activeId=keys[0], sessions=rows, inspirationId=keys[1]))
        c = open_client(exe, root)
        try:
            c.start()
            wait_for_workspace(c)
            c.resize(1040, 780)
            click_path(c, "ImageDockButton")
            assert read(c, "ImagePrompt", rows[0]["draft"]) == rows[0]["draft"]
            wait_item(c, "ImageOpen")
            click_path(c, "ImageActions", "ArchivePicture")
            details = read(c, "ArchiveDetails", keys[0])
            assert keys[1] not in details
            choose(c)
            target = root / "one.lairecipe"
            run.drive_native_file_picker(c, target, saving=True)
            read(c, "ArchiveSavedPath", target.name, seconds=15)
            with zipfile.ZipFile(target) as package:
                indexes = [p for p in package.namelist() if p.startswith("index/")]
                assert len(indexes) == 1
                metadata = package.read(indexes[0])
                assert keys[0].encode() in metadata and keys[1].encode() not in metadata
                assert rows[1]["local"]["sha256"].encode() not in metadata
            # Preserve both originals while making the source paths unavailable.
            originals.rename(root / "retained-originals")
            click_path(c, "ArchiveCheckCopy")
            details = read(c, "ArchiveDetails", keys[0])
            assert keys[1] not in details
            dest = root / "new"
            dest.mkdir()
            choose(c)
            run.drive_native_folder_picker(c, dest)
            copy = Path(read(c, "ArchiveCopyPath", "LocalAI-", seconds=15)).resolve(strict=True)
            assert copy.parent == dest and (copy / "LocalAI-copy.json").is_file()
            choose(c, "cancel")
            normal_close(c)
        finally:
            if c.process or int(c.desk):
                c.stop()
        recovered = copy / "local-chat/data"
        restored = run.get(recovered / "image-sessions.json")
        assert [r["id"] for r in restored["sessions"]] == [keys[0]]
        assert restored["sessions"][0]["draft"] == rows[0]["draft"]
        file = recovered / "generated-images" / (keys[0] + ".png")
        assert hashlib.sha256(file.read_bytes()).hexdigest() == rows[0]["local"]["sha256"]
        assert not (file.parent / (keys[1] + ".png")).exists()
        c = open_client(exe, copy)
        try:
            c.start()
            wait_for_workspace(c)
            click_path(c, "ImageDockButton")
            wait_item(c, "ImageOpen")
            assert read(c, "ImagePrompt", rows[0]["draft"]) == rows[0]["draft"]
            c.set_value("ImagePrompt", "副本里再改")
            normal_close(c)
        finally:
            if c.process or int(c.desk):
                c.stop()
        after = run.get(recovered / "image-sessions.json")
        assert after["sessions"][0]["draft"] == "副本里再改"
        assert run.get(data / "image-sessions.json")["sessions"][0]["draft"] == rows[0]["draft"]
        for row in rows:
            file = root / "retained-originals" / (row["id"] + ".png")
            assert hashlib.sha256(file.read_bytes()).hexdigest() == row["local"]["sha256"]
        run.put(out / "recipe.json", dict(status="PASS", restored=keys[0], digest=rows[0]["local"]["sha256"],
                                           excluded=keys[1], draft=after["sessions"][0]["draft"], original=rows[0]["draft"]))


def verify(exe, out, relink=False):
    out.mkdir(parents=True, exist_ok=True)
    record = {}
    with tempfile.TemporaryDirectory(prefix="archive-probe-", dir=out) as name:
        root = Path(name).resolve()
        copy = export_and_restore(exe, root, record, relink)
        data = copy / "local-chat/data"
        video = run.get(data / "video-sessions.json")
        assert [s["id"] for s in video["sessions"]] == ["movie"]
        moved = Path(shot(data)["openingFrame"]["path"]).resolve(strict=True)
        assert data in moved.parents and moved.read_bytes() == PNG
        assert not (data / "sessions.json").exists()
        record["frame"] = hashlib.sha256(moved.read_bytes()).hexdigest()
        original = root / "local-chat/data"
        before = (original / "video-sessions.json").read_bytes()
        check_reopen(exe, copy, True)
        check_reopen(exe, copy, False)
        assert shot(original)["action"] == "停船" and shot(data)["action"] == "靠岸"
        assert (original / "video-sessions.json").read_bytes() == before
        record.update(original="停船", reopened="靠岸", launch="isolated probe root")
        run.put(out / "portable-archive.json", record)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--exe", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--recipe", action="store_true", help="Export and reopen one picture with its recipe")
    modes.add_argument("--relink", action="store_true", help="Recover a moved opening frame by digest")
    options = parser.parse_args()
    if options.recipe:
        verify_recipe(options.exe.resolve(strict=True), options.out.resolve())
    else:
        verify(options.exe.resolve(strict=True), options.out.resolve(), options.relink)
