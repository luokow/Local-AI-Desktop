"""Check explicit script selection with independent data and an incomplete older pack."""
import argparse
import hashlib
from contextlib import contextmanager
from pathlib import Path
import sys
import tempfile
import time
import traceback

import native_review as native
import portable_comic_window as comic
import run
from operations import wait_for_workspace
from portable_archive import open_client
from window_layout import normal_close

CHOICE = "HanhuaEditorSourceSetting"
FIELD = "hanhua_use_bundled_editors"


def contents(path):
    return {f.name: hashlib.sha256(f.read_bytes()).hexdigest()
            for f in path.iterdir() if f.is_file()}


def old_directory(root, english):
    # One independent module and two missing review scripts. Never execute the user's tools.
    pack = root / "choice"
    (pack / "tools").mkdir(parents=True)
    (pack / "tools/one_click_rm.py").write_text("raise RuntimeError('unselected fixture')\n", "utf-8")
    data = root / "local-chat/data"
    (data / "ui-language.txt").write_text("en-US" if english else "zh-CN", "utf-8")
    settings = run.get(data / "settings.json")
    settings.pop(FIELD, None)
    settings.update(hanhua_pack_root=str(pack), hanhua_python_exe=sys.executable, hanhua_engine="local")
    run.put(data / "settings.json", settings)
    return pack


@contextmanager
def window(exe, root, out, setup=None):
    c = open_client(exe, root)
    try:
        c.start(configure=setup, preserve_settings=setup is None)
        wait_for_workspace(c)
        c.resize(1100, 820)
        yield c
        normal_close(c)
    except Exception:
        try:
            c.shot(out / "failure.png")
        except Exception:
            pass
        raise
    finally:
        if c.process or int(c.desk):
            c.stop()


def prefs(c, expected):
    data = run.get(c.dir / "local-chat/data/settings.json")
    assert data.get(FIELD, False) is expected
    assert Path(data["hanhua_pack_root"]) == c.dir / "choice"
    assert Path(data["hanhua_python_exe"]) == Path(sys.executable)


def open_setting(c, expected):
    c.click("SettingsButton")
    bounds = c.req("rects")["bounds"]
    if "HanhuaSettingsSectionItem" in bounds:
        c.click("HanhuaSettingsSectionItem")
    else:
        c.popup_select("CompactSettingsPagePicker", "HanhuaSettingsSectionItem")
    native.wait_until(c, lambda: CHOICE in c.req("rects")["bounds"], 6)
    assert c.req("selected", CHOICE)["id"] == expected


def leave(c, save):
    if save:
        c.click("HeaderSaveSettingsButton")
    else:
        c.click("CloseSettingsButton")
        native.wait_until(c, lambda: c.info("DiscardSettingsButton")["enabled"], 5)
        c.click("DiscardSettingsButton")
    native.wait_until(c, lambda: "CloseSettingsButton" not in c.req("rects")["bounds"])


def choose(c, to):
    c.focus(CHOICE)
    result = c.popup_select(CHOICE, to)
    assert result["route"] == "uia-popup-selection-item", result
    assert c.req("selected", CHOICE)["id"] == to
    return result["route"]


def enable(c, report, out):
    prefs(c, False)
    open_setting(c, "directory")
    report["route"] = choose(c, "bundled")
    leave(c, False)
    prefs(c, False)
    open_setting(c, "directory")
    report["cancelledChoice"] = True
    choose(c, "bundled")
    c.shot(out / "chosen.png")
    leave(c, True)
    prefs(c, True)
    report["saved"] = True


def glossary(c, english, bundled, out):
    c.click("HanhuaModeItem")
    c.open_hanhua_glossary()
    needle = (("New local RPG" if english else "仅用于本机 RPG") if bundled
              else ("Custom scripts are unverified" if english else "自选脚本未核验"))
    assert c.req("contains", needle)["contains"], needle
    c.shot(out / ("app-terms.png" if bundled else "folder-terms.png"))
    c.click("HanhuaGlossaryClose")


def game(exe, root, out, report, english):
    sample = {}

    def setup(home):
        pack = old_directory(home, english)
        sample.update(native.game_fixture(home, pack=pack, legacy=True))

    with window(exe, root, out, setup) as c:
        before = contents(root / "choice/tools")
        glossary(c, english, False, out)
        enable(c, report, out)
    with window(exe, root, out) as c:
        prefs(c, True)
        open_setting(c, "bundled")
        c.resize(760, 750)
        c.focus(CHOICE)
        time.sleep(.3)
        c.shot(out / "narrow.png")
        assert c.req("selected", CHOICE)["id"] == "bundled"
        c.click("CloseSettingsButton")
        native.wait_until(c, lambda: "CloseSettingsButton" not in c.req("rects")["bounds"])
        c.resize(1080, 800)
        glossary(c, english, True, out)
        report["game"] = native.check_game_review(c, sample, out, english=english)
        assert not (sample["work"].parent / sample["dest"].name).exists()
        report["legacyChars"] = len(sample["work"].name)
        open_setting(c, "bundled")
        choose(c, "directory")
        leave(c, True)
        prefs(c, False)
    with window(exe, root, out) as c:
        prefs(c, False)
        glossary(c, english, False, out)
        assert contents(root / "choice/tools") == before
        assert native.read_game_lines(sample["source"]) == ["ミルノア、待って。"] * 2
        assert native.read_game_lines(sample["dest"]) == ["请等一等。"] * 2
        report.update(restoredCustomChoice=True, independentScriptsUnchanged=True)


def included_story(exe, root, out, report):
    def setup(home):
        pack = old_directory(home, False)
        native.story_fixture(home, pack=pack)
        settings = home / "local-chat/data/settings.json"
        run.put(settings, {**run.get(settings), FIELD: True})

    with window(exe, root, out, setup) as c:
        prefs(c, True)
        pack = root / "choice"
        before = contents(pack / "tools")
        assert set(before) == {"one_click_rm.py"}
        report["story"] = native.check_story(c, root, out, check_screenshot=True)
        assert contents(pack / "tools") == before
        records = [path for path in (pack / "work/story").iterdir() if path.is_dir()]
        assert len(records) == 1
        report["story"].update(externalWork=True, screenshotEnabled=True)


def imported(exe, root, out, report, english, fixtures):
    incoming = fixtures / "full.laibackup"
    expected = run.get(fixtures / "expected.json")
    report["package"] = comic.digest(incoming)
    with comic.client(exe, root, english) as c:
        copy = comic.restore(c, root, incoming, out, report, True, english)
    record, = (copy / "local-chat/data").rglob("图片复核.json")
    with window(exe, copy, out, lambda home: old_directory(home, english)) as c:
        before = contents(copy / "choice/tools")
        assert not (copy / "choice/tools/image_text_review.py").exists()
        enable(c, report, out)
    for reopened in (False, True):
        with window(exe, copy, out) as c:
            prefs(c, True)
            comic.inspect(c, record, expected, out, report, legacy=False, full=True, english=english, reopen=reopened)
    assert contents(copy / "choice/tools") == before
    assert comic.digest(incoming) == report["package"]
    report.update(importedOriginalIntact=True, independentScriptsUnchanged=True)


def verify(exe, out, english=False, fixtures=None):
    out.mkdir(parents=True, exist_ok=False)
    report = dict(status="FAIL", sha256=run.sha(exe), english=english, mode="imported" if fixtures else "rpg")
    try:
        native.TOOLS = exe.parent / "Resources/hanhua/tools"
        report["tools"] = {s: comic.digest(native.TOOLS / s)
                           for s in ("one_click_rm.py", "rm_text_review.py", "context_terms.py", "image_text_review.py",
                                     "story_external.py", "vision_window.py")}
        with tempfile.TemporaryDirectory(prefix="scope-") as folder:
            root = run.picker_root(folder)
            if fixtures:
                imported(exe, root, out, report, english, fixtures)
            else:
                game(exe, root, out, report, english)
        if not fixtures and not english:
            with tempfile.TemporaryDirectory(prefix="story-source-") as folder:
                included_story(exe, run.picker_root(folder), out, report)
        report["status"] = "PASS"
    except Exception:
        report["error"] = traceback.format_exc()
        raise
    finally:
        run.put(out / "receipt.json", report)


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("Checks require assertions.")
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--exe", type=Path, required=True)
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--english", action="store_true")
    p.add_argument("--fixtures", type=Path)
    args = p.parse_args()
    verify(args.exe.resolve(strict=True), args.out.resolve(), args.english, args.fixtures)
