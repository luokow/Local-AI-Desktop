"""Exercise result menus and the actual bubble editor on a private desktop."""
import argparse
from pathlib import Path
import shutil
import sys
import tempfile
import traceback

from footer_actions import wait_until
from operations import wait_for_workspace
import game_review
import run
from native_review import Review

TOOLS = Path(__file__).resolve().parents[3] / "hanhua" / "tools"


def exercise_image(client, root, out):
    sys.path.insert(0, str(TOOLS))
    from test_image_text_review import ImageMemoryTests
    sample = ImageMemoryTests()
    sample.setUp()
    try:
        # The second bubble on the second page cannot pass via default selection.
        first, target = [item for item in sample.state.rows() if item["file"] == "b.png"]
        before = sample.state.review_path.read_bytes()
        package = root / "local-review"
        def prepare(directory):
            data = directory / "local-chat/data"
            work = sample.work
            tools = package / "tools"
            tools.mkdir(parents=True)
            for module in TOOLS.glob("*.py"):
                shutil.copy2(module, tools / module.name)
            settings = run.get(data / "settings.json")
            settings.update(hanhua_pack_root=str(package), hanhua_python_exe=sys.executable)
            run.put(data / "settings.json", settings)
            source = work / "typeset_in/b.png"
            now = "2026-12-07T00:00:00+08:00"
            job = dict(id="comic", kind="image", engine="localQwen", phase="typeset", status="succeeded",
                       source_path=str(source), work_path=str(work), output_path=str(work / "out"),
                       done=1, total=1, message="嵌字完成", started_at=now, updated_at=now, finished_at=now)
            run.put(data / "hanhua-jobs.json", dict(schema_version=1, jobs=[job]))
            session = dict(id="single-image", title=source.name, sourcePath=str(source),
                           kind="image", engine="localQwen", jobId="comic", updatedAt=now,
                           resultOutputPath=job["output_path"], resultStatus="succeeded", resultMessage="嵌字完成")
            run.put(data / "hanhua-sessions.json", dict(version=1, active_id=session["id"], sessions=[session], queue=[]))
        client.start(configure=prepare)
        wait_for_workspace(client)
        client.resize(960, 740)
        client.click("HanhuaModeItem")
        wait_until(client, lambda: "HanhuaResultPreviewButton" in client.req("rects")["bounds"])
        client.click("HanhuaResultPreviewButton")
        button = "ReviewBubble_" + target["id"]
        wait_until(client, lambda: button in client.req("interactive-rects")["bounds"], seconds=15)
        frame = client.req("interactive-rects")
        bounds = frame["bounds"]
        upper, lower = bounds["ReviewBubble_" + first["id"]], bounds[button]
        assert {key for key in bounds if key.startswith("ReviewBubble_")} == {"ReviewBubble_" + first["id"], button}
        # Both text boxes are on the same vertical line in the translated half.
        # The requested window width includes the non-client frame. Coordinates
        # here are in DIPs relative to the actual XAML content area.
        assert upper["x"] == lower["x"] and all(
            frame["width"] / 2 < r["x"] < r["x"] + r["w"] <= frame["width"]
            and 0 <= r["y"] < r["y"] + r["h"] <= frame["height"]
            for r in (upper, lower)), (frame["width"], upper, lower)
        assert upper["y"] + upper["h"] < lower["y"], (upper, lower)
        client.req("capture-dialog")
        shutil.copyfile(client.dir / "frame.png", out / "compare-images.png")
        client.click(button)
        review = Review.wait_title(client, "图片复核", seconds=15)
        rows = review.rows()
        assert any(row["id"] == target["id"] for row in rows), rows
        tree = review.list_view()
        wait_until(client, lambda: review.info(tree).get("selected") == target["id"], seconds=15)
        selected = review.info(tree).get("selected")
        assert selected == target["id"], selected
        editor = review.editor()
        wait_until(client, lambda: review.info(editor).get("text") == target["translation"], seconds=15)
        actual = dict(page="b.png", selected=[selected], editor=selected,
                      translationLoaded=review.info(editor).get("text") == target["translation"])
        assert actual == dict(page="b.png", selected=[target["id"]], editor=target["id"], translationLoaded=True), actual
        review.capture()
        shutil.copyfile(client.dir / f"review-{review.window_id}.png", out / "native-image-review.png")
        review.close()
        assert sample.state.review_path.read_bytes() == before
        return {**actual, "contentWidth": frame["width"], "bubbleBounds": [upper, lower], "reviewUnchanged": True}
    except Exception:
        try:
            client.req("capture-dialog")
            shutil.copyfile(client.dir / "frame.png", out / "image-error.png")
        except Exception:
            pass
        raise
    finally:
        sample.doCleanups()


def exercise_game(client, root, out):
    # Existing stub tools only record their arguments, never launch a game.
    client.start(configure=game_review.fixture)
    wait_for_workspace(client)
    client.resize(960, 740)
    client.click("HanhuaModeItem")
    client.open_hanhua_glossary()
    client.set_value("HanhuaGlossaryText", "ミルノア = 米露诺娅")
    client.click("HanhuaGlossaryClose")
    client.click("HanhuaMoreButton")
    wait_until(client, lambda: client.info("HanhuaUnityTermsItem")["enabled"])
    client.click("HanhuaUnityTermsItem")
    pack = root / "tool pack"
    wait_until(client, (pack / "terms-impact.json").is_file)
    args, terms = run.get(pack / "terms-impact.json")
    assert args == ["--terms-impact", str(root / "Demo")] and terms == "ミルノア = 米露诺娅", (args, terms)
    wait_until(client, lambda: "CloseButton" in client.req("interactive-rects")["bounds"])
    client.click("CloseButton")
    client.click("HanhuaMoreButton")
    wait_until(client, lambda: client.info("HanhuaUnityRestoreItem")["enabled"])
    client.click("HanhuaUnityRestoreItem")
    client.req("dialog-choice", "cancel")
    assert not (pack / "restore.json").exists()
    return dict(termsForCurrentCopy=True, restoreCancelled=True)


def verify(exe, out):
    out.mkdir(parents=True, exist_ok=True)
    receipt = dict(status="RUNNING", sha256=run.sha(exe), checks={})
    for scenario in (exercise_game, exercise_image):
        with tempfile.TemporaryDirectory(dir=out, ignore_cleanup_errors=True) as directory:
            root = Path(directory)
            client = run.Client(exe, root, False, history=False)
            try:
                receipt["checks"][scenario.__name__] = scenario(client, root, out)
            except Exception:
                receipt["checks"][scenario.__name__] = dict(failure=traceback.format_exc())
                try:
                    client.shot(out / (scenario.__name__ + "-error.png"))
                except Exception:
                    pass
            finally:
                client.stop()
            run.put(out / "receipt.json", receipt)
    receipt["status"] = "FAIL" if any("failure" in c for c in receipt["checks"].values()) else "PASS"
    run.put(out / "receipt.json", receipt)
    if receipt["status"] != "PASS":
        raise SystemExit(f"Review result acceptance failed, see {out / 'receipt.json'}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--exe", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    options = parser.parse_args()
    verify(options.exe, options.out)

