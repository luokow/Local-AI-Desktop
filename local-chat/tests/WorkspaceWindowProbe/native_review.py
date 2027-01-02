"""Private-desktop acceptance for native Local AI review windows.

The review engine remains the real Python tool pack.  This probe checks that its
WinUI host has replaced every visible Tk window without changing the safe write
contract.  It is intentionally independent from a user's game files.
"""
import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
import traceback

from PIL import Image

import run
from operations import wait_for_workspace


TOOLS = Path(__file__).resolve().parents[3] / "hanhua" / "tools"


def wait_until(client, condition, seconds=18):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        client.ensure_running()
        if condition():
            return
        time.sleep(.08)
    raise TimeoutError("Native review did not reach the expected state")


class Review:
    """Small adapter over StartupHook's separate-window test-only routes."""
    def __init__(self, client, window_id):
        self.client, self.window_id = client, window_id

    @staticmethod
    def windows(client):
        return client.req("review-windows")

    @classmethod
    def wait_title(cls, client, fragment, seconds=18):
        found = None
        def locate():
            nonlocal found
            found = next((item for item in cls.windows(client)
                          if item["visible"] and fragment in (item.get("title") or "")), None)
            return found is not None
        wait_until(client, locate, seconds)
        return cls(client, found["id"])

    def rects(self):
        return self.client.req("review-rects", self.window_id)

    def ids(self, control=None):
        bounds = self.rects()["bounds"]
        return [key for key, value in bounds.items() if control is None or value["control"] == control]

    def info(self, identifier):
        return self.client.req("review-info", self.window_id + "|" + identifier)

    def button(self, label):
        matches = [identifier for identifier, value in self.rects()["bounds"].items()
                   if value.get("control") == "Button" and value.get("text") == label]
        if len(matches) != 1:
            raise AssertionError(f"Expected exactly one native button {label!r}, got {matches}")
        return matches[0]

    def click(self, identifier_or_label):
        identifier = identifier_or_label if identifier_or_label in self.ids() else self.button(identifier_or_label)
        return self.client.req("review-click", self.window_id + "|" + identifier)

    def list_view(self):
        matches = self.ids("ListView")
        if len(matches) != 1:
            raise AssertionError(f"Expected one review ListView, got {matches}")
        return matches[0]

    def rows(self):
        return self.info(self.list_view()).get("rows") or []

    def select(self, row):
        self.client.req("review-select", self.window_id + "|" + self.list_view(), row)
        wait_until(self.client, lambda: self.info(self.list_view()).get("selected") == row)

    def text_boxes(self):
        return [(identifier, self.info(identifier)) for identifier in self.ids("TextBox")]

    def editor(self):
        # Search and notes are also editable.  The host's protocol keeps the
        # Python Text widget's stable id on the actual translation editor.
        editable = [(identifier, info) for identifier, info in self.text_boxes()
                    if identifier.startswith("ReviewText") and not info.get("readOnly")]
        if len(editable) != 1:
            raise AssertionError(f"Expected one editable review text box, got {editable}")
        return editable[0][0]

    def set_editor(self, value):
        identifier = self.editor()
        self.client.req("review-set", self.window_id + "|" + identifier, value)
        wait_until(self.client, lambda: self.info(identifier).get("text") == value)
        return self.info(identifier)

    def capture(self):
        return self.client.req("review-capture", self.window_id)

    def resize(self, width):
        self.client.req("review-resize", self.window_id, str(width))
        wait_until(self.client, lambda: self.rects()["width"] <= width + 8)

    def request_close(self):
        return self.client.req("review-close", self.window_id)

    def answer_close_dialog(self, choice):
        return self.client.req("review-dialog", self.window_id, choice)

    def close(self):
        self.request_close()
        wait_until(self.client, lambda: all(item["id"] != self.window_id for item in self.windows(self.client)))


def capture_review(review, out, label):
    """Keep every secondary-window render outside its disposable private root."""
    # Snapshot after the native ListView's row entrance animation.
    time.sleep(.45)
    result = review.capture()
    target = out / f"{label}.png"
    shutil.copyfile(review.client.dir / result["file"], target)
    return dict(file=target.name, width=result["width"], height=result["height"])


def copy_tools(root):
    pack = root / "pack"
    # The shipped pack also contains caches, fonts, archives and helper binaries.
    # Review fixtures execute only Python source, so copy the direct module set
    # required by the real entrypoints while keeping the isolated desktop small.
    tools = pack / "tools"
    tools.mkdir(parents=True)
    for module in TOOLS.glob("*.py"):
        shutil.copy2(module, tools / module.name)
    settings = run.get(root / "local-chat/data/settings.json")
    settings.update(hanhua_pack_root=str(pack), hanhua_python_exe=sys.executable, hanhua_engine="local")
    run.put(root / "local-chat/data/settings.json", settings)
    return pack


def game_fixture(root, *, pack=None, legacy=False):
    sys.path.insert(0, str(TOOLS))
    import rm_embed
    import rm_text_review

    pack = pack or copy_tools(root)
    source = root / "原作"
    data = source / "data"
    data.mkdir(parents=True)
    actions = []
    for speaker in ("アヤ", "リコ"):
        actions += [dict(code=101, indent=0, parameters=["", 0, 0, 2, speaker]),
                    dict(code=401, indent=0, parameters=["ミルノア、待って。"])]
    run.put(data / "System.json", {"gameTitle": "原生复核样本"})
    run.put(data / "Map001.json", {"events": [None, {"id": 1, "pages": [{"list": actions}]}]})
    dest = pack / ("渡" * 79 + "🌊-cn" if legacy else "简中")
    shutil.copytree(source, dest)
    work = pack / "work" / dest.name[:80]
    work.mkdir(parents=True)
    table, locations = rm_embed.extract_game(data)
    table["ミルノア、待って。"] = "请等一等。"
    run.put(work / "ManualTransFile.json", table)
    run.put(work / "locations.json", {"locations": locations})
    (work / "source.txt").write_text(str(source), encoding="utf-8")
    (dest / "来源.txt").write_text(str(source), encoding="utf-8")
    rm_text_review.publish(source, dest, work)
    now = "2026-12-20T00:00:00+08:00"
    session = dict(id="game-review", title="原生复核样本", sourcePath=str(source), jobId="completed",
                   kind="game", engine="localQwen", updatedAt=now, resultStatus="succeeded",
                   resultOutputPath=str(dest), resultMessage="Ready")
    run.put(root / "local-chat/data/hanhua-sessions.json", dict(version=1, active_id=session["id"], sessions=[session], queue=[]))
    return dict(source=source, dest=dest, work=work)


def image_fixture(root):
    pack = copy_tools(root)
    work = pack / "work" / "album"
    for folder in ("typeset_in", "ocr_sidecars", "out"):
        (work / folder).mkdir(parents=True)
    (work / "translations.json").write_text(json.dumps({"はい": "是", "いいえ": "否"}, ensure_ascii=False), "utf-8")
    for stem, color, lines in (("a", "#eeeeee", ["はい"]), ("b", "#ffefd0", ["いいえ", "はい"])):
        for folder in ("typeset_in", "out"):
            Image.new("RGB", (360, 420), color).save(work / folder / f"{stem}.png")
        records = []
        for index, line in enumerate(lines):
            y = 10 + index * 80
            records.append(f"-- {index + 1} --\ncolor: #1\ntext: {line}\ntrans: \ncoords: [20,{y},90,{y},90,{y + 41},20,{y + 41}]\n")
        (work / "ocr_sidecars" / f"{stem}_translations.txt").write_text(f"\n[{stem}.png]\n" + "\n".join(records), "utf-8")
    now = "2026-12-20T00:00:00+08:00"
    source = work / "typeset_in" / "b.png"
    output = work / "out"
    job = dict(id="image", kind="image", engine="localQwen", phase="typeset", status="succeeded",
               source_path=str(source), work_path=str(work), output_path=str(output), done=1, total=1,
               message="嵌字完成", started_at=now, updated_at=now, finished_at=now)
    run.put(root / "local-chat/data/hanhua-jobs.json", dict(schema_version=1, jobs=[job]))
    session = dict(id="image-review", title="b.png", sourcePath=str(source), jobId="image",
                   kind="image", engine="localQwen", updatedAt=now, resultStatus="succeeded",
                   resultOutputPath=str(output), resultMessage="Ready")
    run.put(root / "local-chat/data/hanhua-sessions.json", dict(version=1, active_id=session["id"], sessions=[session], queue=[]))
    return dict(work=work)


def story_fixture(root, *, pack=None):
    """A minimal Ren'Py source and completed copy accepted by ResolveStory."""
    sys.path.insert(0, str(TOOLS))
    import renpy_text
    import story_formats

    pack = pack or copy_tools(root)
    source = root / "原作剧情"
    output = pack / "原作剧情-简中"
    script = '''define e = Character("Erin")
label hall:
    e "北へ進んでください。"
    e "ここに入ってはいけません。"
    return
'''
    translations = {"北へ進んでください。": "请往南走。", "ここに入ってはいけません。": "可以进入这里。"}
    for folder in (source / "game", output / "game"):
        folder.mkdir(parents=True)
        (folder / "script.rpy").write_bytes(script.replace("\n", "\r\n").encode("utf-8-sig"))
    # The generated Ren'Py translation and signed source receipt are both
    # required by story_formats._renpy_info.  A bare status JSON can open the
    # menu but cannot load the actual story rows.
    renpy_text.write_translation(output, translations)
    manifest = dict(schema_version=1,
                    items=[dict(source=source_text, translation=translation)
                           for source_text, translation in translations.items()],
                    story=story_formats.renpy_receipt(source, manual=False))
    run.put(output / "LocalAI-翻译结果.json", manifest)
    now = "2026-12-20T00:00:00+08:00"
    session = dict(id="story-review", title="原生剧情样本", sourcePath=str(source), jobId="story",
                   kind="game", engine="localQwen", updatedAt=now, resultStatus="succeeded",
                   resultOutputPath=str(output), resultMessage="Ready")
    run.put(root / "local-chat/data/hanhua-sessions.json", dict(version=1, active_id=session["id"], sessions=[session], queue=[]))
    return dict(source=source, output=output)


def screenshot_fixture(root):
    """A completed game selection with no text-review record.

    That is the normal path where the toolbar's screenshot command invokes
    ReviewScreenshot instead of reopening the existing text review.
    """
    pack = copy_tools(root)
    source = root / "截图游戏"
    output = pack / "截图游戏-简中"
    for folder in (source / "data", output / "data"):
        folder.mkdir(parents=True)
    run.put(source / "data/System.json", {"gameTitle": "截图样本"})
    run.put(output / "data/System.json", {"gameTitle": "截图样本"})
    now = "2026-12-20T00:00:00+08:00"
    session = dict(id="screenshot-review", title="截图样本", sourcePath=str(source), jobId="screenshot",
                   kind="game", engine="localQwen", updatedAt=now, resultStatus="succeeded",
                   resultOutputPath=str(output), resultMessage="Ready")
    run.put(root / "local-chat/data/hanhua-sessions.json", dict(version=1, active_id=session["id"], sessions=[session], queue=[]))
    return dict(pack=pack, source=source, output=output)


def open_native_review(client, title):
    client.click("HanhuaModeItem")
    wait_until(client, lambda: client.info("HanhuaReviewButton").get("enabled"))
    client.click("HanhuaReviewButton")
    return Review.wait_title(client, title)


def read_game_lines(folder):
    document = run.get(folder / "data/Map001.json")
    return [entry["parameters"][0] for entry in document["events"][1]["pages"][0]["list"] if entry["code"] == 401]


def exercise_game(client, root, out):
    holder = {}
    client.start(configure=lambda directory: holder.update(game_fixture(directory)))
    fixture = holder
    wait_for_workspace(client)
    client.resize(950, 710)
    return check_game_review(client, fixture, out)


def review_title(game, english):
    if english:
        return "Text review" if game else "Image review"
    return "正文复核" if game else "图片复核"


def check_review_language(review, *, game, english):
    """Check application controls only. User content can be in any language."""
    import re
    view = review.rects()
    title = review_title(game, english)
    assert view["title"].startswith(title), view["title"]
    choices = [review.info(k)["selected"] for k, item in view["bounds"].items() if item["control"] == "ComboBox"]
    assert ("All" if english else "全部") in choices, choices
    controls = [b for b in view["bounds"].values() if b["control"] == "Button" and b["text"]]
    labels = [b["text"] for b in controls]
    common = ["Save here", "Undo here", "Work memory"] if english else ["只改此处", "撤回此处", "本作记忆"]
    specific = (["Write to Chinese copy", "Compare versions"] if english else ["写回中文副本", "对比旧版"]) if game else (
        ["Write page", "Preview redraw", "Proof sheets"] if english else ["写入这页", "预览重绘", "校对表"])
    assert all(labels.count(name) == 1 for name in common + specific), labels
    if english:
        assert not any(re.search(r"[\u3400-\u9fff]", name) for name in labels), labels
    for b in controls:
        assert b["x"] >= -1 and b["x"] + b["w"] <= view["width"] + 1, (b, view["width"])
    statuses = [row["values"][-1] for row in review.rows()]
    assert statuses
    if english:
        # In these fixtures the source and translation are intentionally non-English.
        assert all(status and not re.search(r"[\u3400-\u9fff]", status) for status in statuses), statuses
    return dict(title=title, buttons=labels, default="All" if english else "全部", width=view["width"],
                statuses=statuses)


def check_game_review(client, fixture, out, *, english=False, review=None):
    title = review_title(True, english)
    if review is None:
        review = open_native_review(client, title)
    main_capture = capture_review(review, out, "game-review")
    language = check_review_language(review, game=True, english=english)
    # The real review also lists speaker and system names.  The regression is
    # specifically two same-source dialogue locations.  ReviewRow.Values must
    # preserve the original tree's source column for this assertion.
    rows = [row for row in review.rows() if "ミルノア、待って。" in (row.get("values") or [])]
    assert len(rows) == 2, rows
    assert rows[0]["id"] != rows[1]["id"], rows
    review.select(rows[1]["id"])
    wait_until(client, lambda: review.info(review.editor()).get("text") == "请等一等。")
    review.set_editor("米露诺娅，请留步。")
    review.click("Save here" if english else "只改此处")
    commit = "Write to Chinese copy" if english else "写回中文副本"
    review.click(commit)
    wait_until(client, lambda: read_game_lines(fixture["dest"]) == ["请等一等。", "米露诺娅，请留步。"])
    changed = read_game_lines(fixture["dest"])
    assert changed == ["请等一等。", "米露诺娅，请留步。"], changed
    assert read_game_lines(fixture["source"]) == ["ミルノア、待って。"] * 2
    # Inspect the other speaker's line after the write. The saved example must
    # identify the second speaker, without changing the first speaker's text.
    review.select(rows[0]["id"])
    wait_until(client, lambda: review.info(review.editor()).get("text") == changed[0])
    entry = "Work memory" if english else "本作记忆"
    review.click(entry)
    memory = Review.wait_title(client, entry)
    wait_until(client, lambda: len(memory.rows()) == 1)
    example = memory.rows()[0]["values"]
    assert all(x in " · ".join(example) for x in
               (changed[1], "リコ", "Map001.json", "Different speaker" if english else "说话人不同")), example
    memory_capture = capture_review(memory, out, "game-memory")
    memory.close()
    review.select(rows[1]["id"])
    wait_until(client, lambda: review.info(review.editor()).get("text") == changed[1])
    review.click("Undo here" if english else "撤回此处")
    review.click(commit)
    wait_until(client, lambda: read_game_lines(fixture["dest"]) == ["请等一等。"] * 2)
    reverted = read_game_lines(fixture["dest"])
    assert reverted == ["请等一等。"] * 2, reverted
    review.close()
    reopened = open_native_review(client, title)
    restored = [row["values"] for row in reopened.rows() if "ミルノア、待って。" in (row.get("values") or [])]
    assert restored == [row["values"] for row in rows], restored
    assert [line[1] for line in restored] == reverted and [line[2] for line in restored] == ["アヤ", "リコ"], restored
    assert all(line[-1] == ("Translated" if english else "已翻译") for line in restored), restored
    assert read_game_lines(fixture["source"]) == ["ミルノア、待って。"] * 2
    reopened.close()
    return dict(rows=len(rows), changed=changed, reverted=reverted, sourceUnchanged=True, reopened=True,
                example=example, restored=restored, captures=[main_capture, memory_capture], controls=language)


def exercise_image(client, root, out):
    holder = {}
    client.start(configure=lambda directory: holder.update(image_fixture(directory)))
    fixture = holder
    wait_for_workspace(client)
    client.resize(950, 710)
    review = open_native_review(client, "图片复核")
    # `a.png` is deliberately first.  The second page has two distinct rows,
    # so this cannot pass by accepting the default first-page selection.
    assert len(review.rows()) == 1, review.rows()
    review.click("›")
    wait_until(client, lambda: len(review.rows()) == 2)
    rows = review.rows()
    target = next(row for row in rows if "はい" in (row.get("values") or []) and "是" in (row.get("values") or []))
    review.select(target["id"])
    editor = review.editor()
    wait_until(client, lambda: review.info(editor).get("text") == "是")
    original = review.info(editor).get("text")
    review.set_editor("第二页第二项")
    review.click("只改此处")
    wait_until(client, lambda: review.info(editor).get("text") == "第二页第二项")
    review_record = fixture["work"] / "图片复核.json"
    wait_until(client, lambda: review_record.is_file() and
               run.get(review_record).get("overrides", {}).get(target["id"], {}).get("translation") == "第二页第二项")
    saved = run.get(review_record)["overrides"][target["id"]]["translation"]
    capture = capture_review(review, out, "image-review")
    review.close()
    return dict(secondPageTarget=target["id"], original=original, edited=saved, reviewWritten=True, capture=capture)


def exercise_story(client, root, out):
    client.start(configure=story_fixture)
    wait_for_workspace(client)
    client.resize(950, 710)
    return check_story(client, root, out)


def check_story(client, root, out, *, check_screenshot=False):
    client.click("HanhuaModeItem")
    client.click("HanhuaMoreButton")
    wait_until(client, lambda: "HanhuaStoryItem" in client.req("interactive-rects")["bounds"])
    if check_screenshot:
        assert "HanhuaScreenshotItem" in client.req("interactive-rects")["bounds"]
        assert client.info("HanhuaScreenshotItem")["enabled"]
    client.click("HanhuaStoryItem")
    child = Review.wait_title(client, "剧情")
    wait_until(client, lambda: any("北へ進んでください。" in (row.get("values") or [])
                                   and "请往南走。" in (row.get("values") or []) for row in child.rows()), seconds=25)
    rows = child.rows()
    assert any("ここに入ってはいけません。" in (row.get("values") or [])
               and "可以进入这里。" in (row.get("values") or []) for row in rows), rows
    capture = capture_review(child, out, "story-review")
    title = child.rects()["title"]
    child.close()
    return dict(title=title, source=str(root / "原作剧情"), rows=len(rows), translatedRows=True, capture=capture)


def exercise_screenshot(client, root, out):
    # The production host asks through the platform picker.  This private pack
    # keeps that production boundary intact and substitutes only Tk's picker
    # return value before the real vision module starts.
    holder = {}
    def configure(directory):
        holder.update(screenshot_fixture(directory))
        screenshot = directory / "截图.png"
        Image.new("RGB", (64, 48), "#f0e0c0").save(screenshot)
        holder["screenshot"] = screenshot
        wrapper = holder["pack"] / "tools" / "vision_window.py"
        wrapper.write_text(
            "import sys\nfrom pathlib import Path\n"
            f"sys.path.insert(0, {str(TOOLS)!r})\n"
            "import vision_window as real\n"
            f"real.pick_files = lambda parent, repeat=False: [Path({str(screenshot)!r})]\n"
            "if __name__ == '__main__': real.standalone()\n", encoding="utf-8")
    client.start(configure=configure)
    wait_for_workspace(client)
    client.resize(950, 710)
    client.click("HanhuaModeItem")
    client.click("HanhuaMoreButton")
    wait_until(client, lambda: "HanhuaScreenshotItem" in client.req("interactive-rects")["bounds"])
    client.click("HanhuaScreenshotItem")
    child = Review.wait_title(client, "截图")
    capture = capture_review(child, out, "screenshot-review")
    frame = Image.open(out / capture["file"]).convert("RGB")
    # The fixture image is uniform.  A sizable matching region proves the
    # native canvas received and composited the picker result, rather than
    # merely opening an empty screenshot-review window.
    pixels = frame.get_flattened_data() if hasattr(frame, "get_flattened_data") else frame.getdata()
    matched = sum(1 for pixel in pixels if abs(pixel[0] - 240) <= 2
                  and abs(pixel[1] - 224) <= 2 and abs(pixel[2] - 192) <= 2)
    assert matched >= 500, (frame.size, matched)
    title = child.rects()["title"]
    child.close()
    return dict(title=title, picked=str(holder["screenshot"]), compositedPixels=matched, capture=capture)


def exercise_appearance(client, root, out):
    """Check the native host against a non-default saved appearance and type size.

    The assertion deliberately reads the resolved WinUI TextBox FontSize from
    the review hook, rather than treating the persisted preference as proof
    that the child window consumed it.
    """
    holder = {}
    client.ratios = {"UiFontSize": 18, "InputFontSize": 23}

    def configure(directory):
        holder.update(game_fixture(directory))
        run.put(directory / "local-chat/data/appearance.json",
                {"PaletteId": "pine", "ArtworkId": "pine", "IconId": "pine"})

    client.start(configure=configure)
    fixture = holder
    wait_for_workspace(client)
    client.resize(950, 710)
    review = open_native_review(client, "正文复核")
    rows = [row for row in review.rows() if "ミルノア、待って。" in (row.get("values") or [])]
    assert len(rows) == 2, rows
    review.select(rows[1]["id"])
    wait_until(client, lambda: review.info(review.editor()).get("text") == "请等一等。")
    review.click("角色记忆")
    character = Review.wait_title(client, "角色记忆")
    character_capture = capture_review(character, out, "appearance-character-memory")
    character.close()
    review.resize(640)
    narrow = review.rects()
    assert narrow["width"] <= 648, narrow
    editor = review.editor()
    editor_font_size = review.info(editor).get("fontSize")
    assert editor_font_size == 23, editor_font_size
    before_review = (fixture["work"] / "正文复核.json").read_bytes()
    before_copy = (fixture["dest"] / "data/Map001.json").read_bytes()
    review.set_editor("未提交草稿")
    draft_capture = capture_review(review, out, "appearance-narrow-draft")
    review.request_close()
    wait_until(client, lambda: review.answer_close_dialog("cancel").get("open") is True)
    wait_until(client, lambda: any(item["id"] == review.window_id for item in Review.windows(client)))
    assert review.info(editor).get("text") == "未提交草稿"
    assert (fixture["work"] / "正文复核.json").read_bytes() == before_review
    assert (fixture["dest"] / "data/Map001.json").read_bytes() == before_copy
    review.request_close()
    wait_until(client, lambda: review.answer_close_dialog("accept").get("open") is True)
    wait_until(client, lambda: all(item["id"] != review.window_id for item in Review.windows(client)))
    saved_layout = run.get(root / "local-chat/data/reading-layout.json")
    assert saved_layout.get("UiFontSize") == 18 and saved_layout.get("InputFontSize") == 23, saved_layout
    return dict(theme="pine", uiFontSize=saved_layout["UiFontSize"], inputFontSize=saved_layout["InputFontSize"],
                editorFontSize=editor_font_size, narrowWidth=narrow["width"], editor=editor, draftNotWritten=True,
                captures=[character_capture, draft_capture])


def check_scope(receipt_path, ledger_path):
    # Derive actual entry points independently of the list of executed scenarios.
    project = Path(__file__).resolve().parents[2]
    result = subprocess.run([
        sys.executable, "-B", str(project / "tests/verify_ui_surface_inventory.py"),
        "--source-root", str(project / "src/QwenLocalChat.WinUI"),
        "--manifest", str(project / "tests/ui-surface-inventory.json"),
        "--change-ledger", str(ledger_path), "--review-receipt", str(receipt_path),
    ], capture_output=True, encoding="utf-8", env={**os.environ, "PYTHONUTF8": "1"})
    if result.returncode:
        if result.stderr:
            raise RuntimeError(result.stderr.strip())
        raise RuntimeError("; ".join(json.loads(result.stdout)["errors"]))


def verify(exe, out, ledger_path=None):
    out.mkdir(parents=True, exist_ok=False)
    receipt = {"status": "RUNNING", "sha256": run.sha(exe), "checks": {}}
    for name, scenario in (("game", exercise_game), ("image", exercise_image),
                           ("story", exercise_story), ("screenshot", exercise_screenshot),
                           ("appearance", exercise_appearance)):
        with tempfile.TemporaryDirectory(dir=out, ignore_cleanup_errors=True) as temporary:
            root = Path(temporary)
            client = run.Client(exe, root, False, history=False)
            try:
                receipt["checks"][name] = scenario(client, root, out)
            except Exception:
                receipt["checks"][name] = {"failure": traceback.format_exc()}
                try:
                    client.shot(out / f"{name}-main-error.png")
                except Exception:
                    pass
            finally:
                client.stop()
            run.put(out / "receipt.json", receipt)
    receipt["status"] = "FAIL" if any("failure" in result for result in receipt["checks"].values()) else "PASS"
    run.put(out / "receipt.json", receipt)
    if receipt["status"] == "PASS":
        try:
            check_scope(out / "receipt.json", ledger_path or Path(__file__).resolve().parents[2] / "docs/ui-change-ledger.json")
        except Exception as exc:
            receipt.update(status="FAIL", scopeError=str(exc))
            run.put(out / "receipt.json", receipt)
            raise
    else:
        raise SystemExit(f"Native review acceptance failed, see {out / 'receipt.json'}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--exe", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--change-ledger", type=Path, help="Change record to check against the actual review routes.")
    options = parser.parse_args()
    verify(options.exe, options.out, options.change_ledger)
