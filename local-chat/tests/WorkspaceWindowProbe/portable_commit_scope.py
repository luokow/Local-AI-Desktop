"""Synthetic portable comic acceptance. --check-only reads test packages without starting WinUI."""
import argparse
import json
import shutil
import tempfile
from hashlib import sha256
from pathlib import Path
from zipfile import ZipFile

CASES = {"review": "stopped.laipack", "single": "single/stopped.laipack", "result": "only-result/partial.laibackup",
         "missing": "only-neighbor/partial.laibackup"}


def inspect(path):
    with ZipFile(path) as package:
        index, *payload = package.namelist()
        return json.loads(package.read(index)), {sha256(package.read(name)).hexdigest() for name in payload}


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def check_job(job, case):
    assert job["id"] == ("single" if case == "single" else "album")
    assert job["history_only"] and job["status"].lower() == "interrupted"
    assert (job["done"], job["total"]) == (7, 10) and not job.get("api_scope_id") and not job.get("api_policy")


def preflight(sample):
    assert sample.name.startswith(("catchup-scope-", "catchup-current-"))
    expected = json.loads((sample / "expected.json").read_text(encoding="utf-8"))
    original = sample / "source.offline/01.png"
    translated = sample / "hanhua-work/_local_ai/a1b2c3d4e5f6.offline/out/01.png"
    assert digest(original) == expected["inputs"][0] != expected["outputs"][0] == digest(translated)
    for case, name in CASES.items():
        manifest, blobs = inspect(sample / name)
        job, = manifest["documents"]["hanhua-jobs.json"]["jobs"]
        check_job(job, case)
        assert not manifest["documents"].get("hanhua-sessions.json", {}).get("queue")
        assert bool(manifest.get("comics")) == (case in ("review", "single"))
        images = set(expected["inputs"])
        if case == "single":
            images = {digest(sample / "single/source/page.png"),
                      digest(sample / "single/hanhua-work/_local_ai/b1b2c3d4e5f6/out/page.png")}
        if case == "review":
            images.update([*expected["outputs"], expected["automatic"]])
        if case == "result":
            images.add(expected["outputs"][1])
        assert blobs == images, (name, blobs)
    return original, translated, expected


def live(options, sample, originals):
    import run
    import native_review as native
    from chat_reference import choose, read
    from footer_actions import wait_until
    from operations import wait_for_workspace
    from portable_archive import CENTER, WORKS, open_client
    from product_search import wait_item
    from search_sources import click_path
    from window_layout import normal_close

    exe = options.exe.resolve(strict=True)
    out = options.out.resolve()
    out.mkdir(parents=True, exist_ok=True)
    english = options.english
    receipt = dict(build=run.sha(exe), english=english, font=options.font, palette=options.palette)
    first, second, expected = originals

    def configure(root):
        data = root / "local-chat/data"
        (data / "ui-language.txt").write_text("en-US" if english else "zh-CN", encoding="utf-8")
        run.put(data / "appearance.json", dict(PaletteId=options.palette, ArtworkId=options.palette, IconId=options.palette))
        run.put(data / "reading-layout.json", dict(UiFontSize=options.font))

    def window(root, operation, init=configure):
        client = open_client(exe, root)
        try:
            client.start(configure=init)
            wait_for_workspace(client)
            client.resize(1120, 810)
            value = operation(client)
            normal_close(client)
            return value
        finally:
            if client.process or int(client.desk):
                client.stop()

    def restore(client, destination):
        destination.mkdir()
        choose(client)
        run.drive_native_folder_picker(client, destination)
        copy = Path(read(client, "ArchiveCopyPath", "LocalAI-", seconds=18)).resolve(strict=True)
        assert copy.parent == destination and (copy / "LocalAI-copy.json").is_file()
        choose(client, "cancel")
        return copy

    def export(client, path, work_id, picture):
        click_path(client, *WORKS, "StudioWork" + work_id, "ArchiveWork")
        read(client, "ArchiveDetails", "#" + work_id)
        choose(client)
        run.drive_native_file_picker(client, path, saving=True)
        read(client, "ArchiveSavedPath", path.name, seconds=18)
        index, blobs = inspect(path)
        assert blobs == {picture} and "hanhua-jobs.json" not in index["documents"]
        form, = index["documents"]["hanhua-sessions.json"]["sessions"]
        assert form["Id"] == "draft" and not form.get("JobId") and not form.get("ApiScopeId")
        assert index["assets"][int(form["SourcePath"].split(":")[1])]["sha256"] == picture
        return digest(path)

    def draft(root):
        a, b = root / "A/01.png", root / "B/01.png"
        for source, selected in ((first, a), (second, b)):
            selected.parent.mkdir(parents=True)
            shutil.copyfile(source, selected)

        def setup(folder):
            configure(folder)
            form = dict(Id="draft", Title=a.name, Kind="image", Engine="localQwen", SourcePath=str(a))
            run.put(folder / "local-chat/data/hanhua-sessions.json", dict(version=1, active_id="draft", sessions=[form], queue=[]))

        def keep(c):
            click_path(c, "HanhuaModeItem")
            read(c, "HanhuaSourcePath", str(a))
            click_path(c, "StudioAction", "StudioKeep")
            wait_item(c, "StudioWorkName")
            c.set_value("StudioWorkName", "同名")
            c.set_value("StudioItemName", "甲")
            choose(c)
            wait_item(c, "StudioEditCard")
            choose(c, "cancel")
            data = root / "local-chat/data"
            work, = run.get(data / "creative-studio.json")["works"]
            piece = work["items"][0]["versions"][0]["source"]
            assert piece["session"] == "draft" and piece["item"] == "art"
            kept = piece["picture"]
            assert kept == digest(data / "image-materials" / (kept + ".png"))
            click_path(c, "HanhuaPickFolderSurface")
            run.drive_native_file_picker(c, b)
            read(c, "HanhuaSourcePath", str(b))
            assert c.req("selected", "HanhuaSessionPicker")["id"] == "draft"
            receipt["first"] = export(c, root / "one.laipack", work["id"], kept)
            click_path(c, "ArchiveCheckCopy")
            read(c, "ArchiveDetails", "#" + work["id"])
            return restore(c, root / "copy"), work["id"], kept

        copy, key, picture = window(root, keep, setup)

        def again(c):
            click_path(c, "HanhuaModeItem")
            actual = Path(read(c, "HanhuaSourcePath", str(copy)))
            assert digest(actual) == picture
            receipt["second"] = export(c, root / "two.laipack", key, picture)
            choose(c, "cancel")

        window(copy, again)
        assert digest(a) == digest(first) and digest(b) == digest(second)
        receipt["kept"] = picture

    def interrupt(root, case):
        sample_file = sample / CASES[case]
        fingerprint = digest(sample_file)
        has_review = case in ("review", "single")
        preview = ("review files (1) and results only (0)" if english else "1 项带校对稿，0 项仅保留结果") if has_review else (
            "review files (0) and results only (1)" if english else "0 项带校对稿，1 项仅保留结果")

        def receive(c):
            click_path(c, "MoreActionsButton", "StudioChatHome", *CENTER[1:], "ArchiveRestore")
            run.drive_native_file_picker(c, sample_file)
            read(c, "ArchiveDetails", "#single" if case == "single" else "#album", seconds=18)
            if case == "missing":
                assert "ArchiveComicReviews" not in c.req("rects")["bounds"]
                read(c, "ArchiveAssets", "1 omitted" if english else "未带入 1")
            else:
                read(c, "ArchiveComicReviews", preview)
            c.shot(out / (case + "-preview.png"))
            return restore(c, root / "copies")

        copy = window(root, receive)
        data = copy / "local-chat/data"
        history = data / "hanhua-jobs.json"
        job, = run.get(history)["jobs"]
        check_job(job, case)

        def setup(folder):
            configure(folder)
            native.copy_tools(folder)

        def check_view(c):
            click_path(c, "HanhuaModeItem")
            label = {"review": ("可在副本中复核图片", "Review images in this copy"),
                     "result": ("可打开已有译图", "Open available translations"),
                     "missing": ("副本缺少译图", "No translated image")}["review" if has_review else case][int(english)]
            status = read(c, "HanhuaJobStatus", label, seconds=18)
            assert ("cannot resume" if english else "不能续跑原任务") in status
            assert "continue from the current step" not in status and "当前步骤继续" not in status
            if case != "missing":
                wait_item(c, "HanhuaResultPreviewButton")
            bounds = c.req("rects")["bounds"]
            assert "HanhuaCatchUpButton" not in bounds
            assert ("HanhuaSaveImageButton" in bounds) == (case == "single")
            assert ("OpenHanhuaOutputButton" in bounds) == (case != "missing")
            assert ("HanhuaReviewButton" in bounds) == has_review
            assert ("HanhuaResultPreviewButton" in bounds) == (case != "missing")
            c.shot(out / (case + "-wide.png"))
            if case != "missing":
                click_path(c, "HanhuaResultPreviewButton")
                wait_item(c, "HanhuaImageCompareDialog", seconds=18)
                c.shot(out / (case + "-view.png"))
                choose(c, "cancel")
            if case == "single":
                destination = root / "saved.png"
                click_path(c, "HanhuaSaveImageButton")
                run.drive_native_file_picker(c, saving=True)
                assert not destination.exists()
                click_path(c, "HanhuaSaveImageButton")
                run.drive_native_file_picker(c, destination, saving=True)
                wait_until(c, destination.is_file)
                assert digest(destination) == digest(sample / "single/hanhua-work/_local_ai/b1b2c3d4e5f6/out/page.png")
                receipt["saved"] = digest(destination)
            if case == "review":
                work = Path(job["work_path"])
                assert work.resolve().is_relative_to(data.resolve())
                click_path(c, "HanhuaReviewButton")
                review = native.Review.wait_title(c, work.name)
                target = expected["keys"][3]
                native.wait_until(c, lambda: len(review.rows()) == 2)
                if not any(row["id"] == target for row in review.rows()):
                    review.click("›")
                native.wait_until(c, lambda: any(row["id"] == target for row in review.rows()))
                review.select(target)
                native.wait_until(c, lambda: review.info(review.editor())["text"] == "第二页校对")
                native.capture_review(review, out, "review-page2")
                assert not c.info("HanhuaReviewButton")["enabled"]
                review.close()
                wait_until(c, lambda: c.info("HanhuaReviewButton")["enabled"])
                after_close = read(c, "HanhuaJobStatus")
                c.shot(out / "review-return.png")
                assert after_close == status, ("review closed", status, after_close)
                receipt["review_closed"] = after_close
                assert [digest(work / "typeset_in" / name) for name in ("01.png", "02.png")] == expected["inputs"]
            c.resize(480, 760)
            c.shot(out / (case + "-narrow.png"))
            if case == "result":
                # The preview was visible. A now-empty output folder must not
                # leave that old thumbnail or a command which opens a stale file.
                c.resize(1120, 810)
                output = Path(job["output_path"]).resolve(strict=True)
                assert output.is_relative_to(data.resolve())
                page, = output.glob("*.png")
                assert digest(page) == expected["outputs"][1]
                held = root / "held.png"
                assert not held.exists()
                page.rename(held)
                try:
                    click_path(c, "HanhuaResultPreviewButton")
                    read(c, "HanhuaJobStatus", "No translated image" if english else "副本缺少译图")
                    absent = c.req("rects")["bounds"]
                    assert not {"HanhuaResultPreviewButton", "OpenHanhuaOutputButton",
                                "HanhuaSaveImageButton", "HanhuaReviewButton"} & absent.keys()
                    c.shot(out / "result-removed.png")
                finally:
                    held.rename(page)
            return status

        receipt[case] = window(copy, check_view, setup)
        after, = run.get(history)["jobs"]
        check_job(after, case)
        assert not run.get(data / "hanhua-sessions.json")["queue"]
        assert digest(sample_file) == fingerprint

    with tempfile.TemporaryDirectory(prefix="commit-scope-", dir=out) as temporary:
        root = Path(temporary).resolve()
        if not options.review_only:
            draft(root / "draft")
        for case in (("review",) if options.review_only else CASES):
            interrupt(root / case, case)
    run.put(out / "portable-commit-scope.json", receipt)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--sample", type=Path, required=True)
    parser.add_argument("--check-only", action="store_true")
    parser.add_argument("--review-only", action="store_true")
    parser.add_argument("--exe", type=Path)
    parser.add_argument("--out", type=Path)
    parser.add_argument("--english", action="store_true")
    parser.add_argument("--palette", default="orbit")
    parser.add_argument("--font", type=int, default=15)
    args = parser.parse_args()
    folder = args.sample.resolve(strict=True)
    pages = preflight(folder)
    if args.check_only:
        print("PASS fixture checks only: two original selections, 7/10, review, results only, missing, exact blobs")
    elif not args.exe or not args.out:
        parser.error("WinUI requires --exe and --out")
    else:
        live(args, folder, pages)
