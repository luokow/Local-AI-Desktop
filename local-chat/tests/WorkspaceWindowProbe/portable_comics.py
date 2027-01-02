"""Synthetic portable review fixture and actual Python receiver. No window, OCR or model."""
import csv
import hashlib
import json
from pathlib import Path
import shutil
import sys

from PIL import Image, ImageChops, ImageDraw

TOOLS = Path(__file__).resolve().parents[3] / "hanhua/tools"
sys.path.insert(0, str(TOOLS))
import character_memory as cast
import image_proof as proof
import image_text_review as images

PAGES = ("01.png", "02.png")


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def save(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")


def sample(root):
    source = root / "source"
    work = root / "hanhua-work/_local_ai/a1b2c3d4e5f6"
    for folder in [source, work / "typeset_in", work / "out", work / "ocr_sidecars"]:
        folder.mkdir(parents=True)
    save(work / "translations.json", {"いいよ": "好", "次は？": "下一步呢？", "UNRELATED": "NOT_IN_THIS_BOOK"})
    for i, name in enumerate(PAGES):
        image = Image.new("RGB", (320, 240), ("#faf5e8", "#f5faff")[i])
        draw = ImageDraw.Draw(image)
        draw.rectangle([46, 30, 105, 61], fill="#304863")
        draw.rectangle([46, 152, 105, 190], fill="#563808")
        image.save(source / name)
        shutil.copyfile(source / name, work / "typeset_in" / name)
        draw.rectangle([46, 30, 105, 61], fill="#357830")
        draw.rectangle([46, 152, 105, 190], fill=("#794595", "#003ac8")[i])
        image.save(work / "out" / name)
        sidecar = work / "ocr_sidecars" / (Path(name).stem + "_translations.txt")
        sidecar.write_text(f"[{name}]\n-- 2 --\ntext: 次は？\ntrans: \ncoords: [25,15,145,15,145,74,25,74]\n"
                           "-- 7 --\ntext: いいよ\ntrans: \ncoords: [25,135,145,135,145,205,25,205]\n", encoding="utf-8")
    images.record_outputs(work, [work / "typeset_in" / name for name in PAGES])
    review = images.ImageReview(work)
    a, first, locked, target = [row["id"] for row in review.rows()]
    # Real model-free publication and backup. Reverting this area must restore the exact automatic file.
    automatic = sha(work / "out/01.png")
    review.keep_here(a)
    review.commit_preview(review.preview("01.png"))
    assert automatic != sha(work / "out/01.png")
    for name, translated, key in (("ミオ", "澪", first), ("ソラ", "空", target)):
        people = cast.Book(review)
        person = cast.profile(name, translated, label="本篇", style="慢一点", forms="私=我")
        people.save(people.link(person, key, "voice"))
    review.edit(first, "第一页手改", note="台词保留")
    review.apply_style([first], {"size": 21, "direction": "vertical"}, individual=True)
    review.protect_here(locked)
    sheet, count = proof.export_sheet(review)
    assert count == 4
    with sheet.open(encoding="utf-8-sig", newline="") as stream:
        header, *rows = csv.reader(stream)
    rows[1][4], rows[2][4], rows[3][4] = "不能覆盖", "保持锁定", "第二页校对"
    returned = root / "returned.csv"
    with returned.open("w", encoding="utf-8-sig", newline="") as stream:
        csv.writer(stream).writerows([header, *rows[::-1]])
    changes = proof.preview_sheet(review, returned)
    assert [c.key for c in changes.changes if c.ready] == [target]
    proof.apply_sheet(review, changes, [target])
    # A private sidecar and a fake executable never belong to the review payload.
    Image.new("RGB", (320, 240), "#234567").save(source / "unselected.png")
    Image.new("RGB", (320, 240), "#456789").save(work / "out/unselected.png")
    (work / "out/unlisted.png").write_text("NEVER_IN_PACKAGE", encoding="utf-8")
    (work / "settings.json").write_text('{"api_key":"NEVER_IN_PACKAGE"}', encoding="utf-8")
    (work / "image_text_review.py").write_text("NEVER_IN_PACKAGE", encoding="utf-8")
    (work / "ignored.exe").write_bytes(b"MZNEVER_IN_PACKAGE")
    (work / "ocr_sidecars/unused_translations.txt").write_text("NEVER_IN_PACKAGE", encoding="utf-8")
    save(root / "expected.json", dict(keys=[a, first, locked, target], proof=sha(work / ".image-proof-id"), automatic=automatic,
                                     inputs=[sha(source / name) for name in PAGES],
                                     outputs=[sha(work / "out" / name) for name in PAGES]))
    print("fixture: two pages, four boxes, reversed sheet, one eligible, two protected", flush=True)


def single(root):
    source = root / "source"
    work = root / "hanhua-work/_local_ai/b1b2c3d4e5f6"
    for folder in [source, work / "typeset_in", work / "out", work / "ocr_dump"]:
        folder.mkdir(parents=True)
    image = Image.new("RGB", (300, 250), "white")
    image.save(source / "page.png")
    image.save(work / "typeset_in/page.png")
    save(work / "translations.json", {"分かった": "明白了"})
    image.paste("#563808", (40, 34, 105, 54))
    image.save(work / "out/page.png")
    image.paste("#563808", (180, 34, 205, 54))
    image.save(source / "unselected.png")
    image.save(work / "out/unselected.png")
    (work / "ocr_dump/page_translations.txt").write_text(
        "[old]\n-- 2 --\ntext: 未选\ntrans: \ncoords: [0,0,2,2]\n"
        "[page.png]\n-- 4 --\ntext: 分かった\ntrans: \ncoords: [np.int64(22),18,120,76]\n", encoding="utf-8-sig")
    save(work / "bubble_recall.json", {"page": {"regions": [
        {"covered": False, "text": "追加", "score": 0.97, "xyxy": [170, 160, 250, 206],
         "local_reading": "追加", "recheck": "agrees"}]}})
    images.record_outputs(work, [work / "typeset_in/page.png"])
    review = images.ImageReview(work)
    key = review.rows()[0]["id"]
    review.protect_here(key)
    option = review.region_options("page.png")[0]
    other = review.add_region("page.png", [170, 160, 250, 206], "追加", "补字",
                              style={"font": "kai", "mask": "box"}, reference=option["ref"])
    save(root / "expected.json", [key, other, option["ref"]])


def receive_single(root, work):
    first, other, ref = json.loads((root / "expected.json").read_text("utf-8"))
    review = images.ImageReview(work)
    assert list(review.locations) == [first, other] and not review.lost_regions
    assert review.rows()[0]["pinned"] and review.rows()[0]["box_number"] == 4
    assert review.rows()[1]["manual"] and review.rows()[1]["style"]["font"] == "kai"
    assert review.rows()[1]["reference"] == ref and not review.region_options("page.png")
    assert not (work / ".image-proof-id").exists()
    review.edit(other, "修改")
    images.ImageReview(work).revert(other)
    review = images.ImageReview(work)
    assert review.rows()[1]["translation"] == "补字"
    _, count = proof.export_sheet(review)
    assert count == 2 and (work / ".image-proof-id").is_file()
    print("single image: protected OCR, manual region, style, recall reference and first proof export", flush=True)


def interrupted(root):
    # Use the existing review suite's sidecar format, including a page explicitly marked empty.
    from test_image_text_review import ImageMemoryTests
    from unittest.mock import patch

    source = root / "source"
    work = root / "hanhua-work/_local_ai/c1b2c3d4e5f6"
    for folder in [source, work / "typeset_in", work / "out", work / "ocr_sidecars"]:
        folder.mkdir(parents=True)
    fixture = ImageMemoryTests()
    fixture.work = work
    save(work / "translations.json", {"いいよ": "好", "行きますか？": "去吗？", "すみません": "抱歉"})
    fixture.page("a", "#eeeeee", ["行きますか？", "いいよ", "すみません", "いいよ"])
    fixture.page("b", "#ffefd0", ["行きますか？", "いいよ"])
    fixture.page("c", "#ffefcc", [])
    fixture.page("d", "#caeedd", ["いいよ"] * 4)
    from ocr_extract_local import mark_empty_ocr
    for leaf in ("typeset_in", "out"):
        Image.new("RGB", (360, 420), "#baf7ac").save(work / leaf / "e.png")
    mark_empty_ocr([work / "typeset_in/e.png"], work / "ocr_dump")
    for page in (work / "typeset_in").glob("*.png"):
        shutil.copyfile(page, source / page.name)
    fixture.automatic_output()
    state = fixture.state
    sheet, count = proof.export_sheet(state)
    assert count == 10
    with sheet.open(encoding="utf-8-sig", newline="") as stream:
        header, *rows = csv.reader(stream)
    for i in range(7):
        rows[i][4] = f"收回{i+1}"
    returned = root / "returned.csv"
    with returned.open("w", encoding="utf-8-sig", newline="") as stream:
        csv.writer(stream).writerows([header, *rows[::-1]])
    first = proof.preview_sheet(state, returned)
    assert (len(first.changes), first.unchanged) == (7, 3)
    accepted = [r[7][1:] for r in rows[:6]]
    proof.apply_sheet(state, first, accepted)
    before = sha(state.review_path)
    with patch("image_text_review._atomic_json", side_effect=OSError("interrupt")):
        try:
            proof.apply_sheet(state, proof.preview_sheet(state, returned), [rows[6][7][1:]])
            raise AssertionError("a failed write became a decision")
        except OSError:
            pass
    assert before == sha(state.review_path) and set(state.state["overrides"]) == set(accepted)
    save(root / "expected.json", {"accepted": accepted, "target": rows[6][7][1:]})
    print("10 proof rows: 7 received, 6 saved, 1 interrupted at local save, 3 unchanged, no API request", flush=True)


def resume(root, work):
    from unittest.mock import patch
    import local_qwen
    import typeset_ocr_local
    ids = json.loads((root / "expected.json").read_text("utf-8"))
    with patch.object(local_qwen, "translate_chat", side_effect=AssertionError("no request")) as network, \
            patch.object(typeset_ocr_local, "run_mit_folder", side_effect=AssertionError("no render")) as render:
        state = images.ImageReview(work)
        assert state.pages["c.png"]["empty"] and state.pages["e.png"]["empty"] and len(state.locations) == 10
        assert set(state.state["overrides"]) == set(ids["accepted"])
        pending = proof.preview_sheet(state, root / "returned.csv")
        assert [(c.key, c.proposed) for c in pending.changes if c.ready] == [(ids["target"], "收回7")]
        proof.apply_sheet(state, pending, [ids["target"]])
        final = images.ImageReview(work)
        assert len(final.state["overrides"]) == 7 and not proof.preview_sheet(final, root / "returned.csv").changes
        assert [r["translation"] for r in final.rows()][7:] == ["好", "好", "好"]
        network.assert_not_called()
        render.assert_not_called()
    print("copy reopened: 6 prior decisions, only 7 pending, 7 saved, 3 unchanged, 0 renders, 0 sends", flush=True)


def relay_edit(root, work):
    expected = json.loads((root / "expected.json").read_text("utf-8"))
    target = expected["keys"][3]
    review = images.ImageReview(work)
    assert review.rows()[3]["translation"] == "第二页校对"
    review.edit(target, "接收后手改", note="只改本页")
    assert target in review.state["portable_previous"]


def assert_cast(review, first, target, *, legacy_origin=False):
    assert [(row.get("character_name"), row["box_number"]) for row in (review.rows()[1], review.rows()[3])] == [
        ("澪", 7), ("空", 7)], "both actors must be restored at their own identical line"
    assert len(review.state["characters"]) == 2
    if legacy_origin:
        assert not any("example_origin" in row for row in review.state["overrides"].values()), "unexpected attribution"
        return
    assert review.state["overrides"][first]["example_origin"]["character_name"] == "澪"
    origin = review.state["overrides"][target]["example_origin"]
    assert (origin["file"], origin["page_number"], origin["box_number"], origin["character_name"]) == ("02.png", 2, 7, "空")


def relay_check(root, work):
    expected = json.loads((root / "expected.json").read_text("utf-8"))
    a, first, locked, target = expected["keys"]
    review = images.ImageReview(work)
    assert "portable_previous" not in review.state
    assert_cast(review, first, target)
    assert list(review.locations) == [a, first, locked, target]
    assert [row["translation"] for row in review.rows()] == ["次は？", "第一页手改", "下一步呢？", "接收后手改"]
    assert review.rows()[1]["style"]["direction"] == "vertical" and review.rows()[2]["pinned"]
    assert review.rows()[3]["locked"] and review.rows()[3]["note"] == "只改本页"
    before = sha(review.review_path)
    try:
        proof.undo_sheet(review)
        raise AssertionError("a stale batch overwrote newer local work")
    except ValueError:
        assert sha(review.review_path) == before
    assert [sha(work / "out" / page) for page in PAGES] == expected["outputs"]
    print("second transfer: new edit and lock retained, stale proof undo refused, prior temporary undo not exported", flush=True)


def publish_synthetic(review, target, text, colour):
    """Substitute only the model response. Keep production request, binding and pixel checks."""
    from types import SimpleNamespace
    from unittest.mock import patch
    import mit_review_local
    import typeset_ocr_local
    expected = {"id": target, "source": "いいよ", "translation": text, "box": [25, 135, 145, 205]}
    current = review.work / "out/02.png"
    with Image.open(current) as image:
        old = image.convert("RGB")

    def render(tmp, src, dest, *, trans, review_regions):
        assert list(src.iterdir()) == [src / "02.png"]
        assert sha(src / "02.png") == sha(review.work / "typeset_in/02.png")
        assert trans == review.work / "translations.json"
        request = json.loads(review_regions.read_text("utf-8"))
        assert request == [expected]
        candidates = [SimpleNamespace(text="いいよ", translation="好",
                       lines=[SimpleNamespace(ravel=lambda y=y: (25, y, 145, y, 145, y+70, 25, y+70))])
                      for y in (4, 135)]
        _, matched = mit_review_local.bind(candidates, request)
        assert [r.translation for r in candidates] == ["好", text]
        save(review_regions.with_suffix(".matched.json"), matched)
        dest.mkdir(exist_ok=True)
        rendered = old.copy()
        # Deliberately spill onto the pinned neighbour. Production composition must discard it.
        ImageDraw.Draw(rendered).rectangle([46, 30, 105, 61], fill="#ec1090")
        ImageDraw.Draw(rendered).rectangle([46, 152, 105, 190], fill=colour)
        rendered.save(dest / "02.png")
        return 0

    with patch.object(typeset_ocr_local, "run_mit_folder", side_effect=render) as mit:
        preview = review.preview("02.png")
        mit.assert_called_once()
    assert preview.positions == [target] and preview.evidence[0]["translation"] == text
    assert sha(current) == preview.dest
    review.commit_preview(preview)
    with Image.open(current) as image:
        assert ImageChops.difference(old, image.convert("RGB")).getbbox() == (46, 152, 106, 191)
    assert not images.ImageReview(review.work).pending("02.png")


def receive(root, work, *, legacy_origin=False):
    expected = json.loads((root / "expected.json").read_text("utf-8"))
    a, first, locked, target = expected["keys"]
    review = images.ImageReview(work)
    assert not review.unmatched and not review.lost_regions
    assert_cast(review, first, target, legacy_origin=legacy_origin)
    assert list(review.locations) == [a, first, locked, target]
    assert [r["translation"] for r in review.rows()] == ["次は？", "第一页手改", "下一步呢？", "第二页校对"]
    assert review.rows()[1]["style"]["size"] == 21 and review.rows()[1]["note"] == "台词保留"
    assert review.rows()[2]["pinned"] and review.rows()[2]["locked"]
    assert review.rows()[3]["locked"] and review.rows()[3]["box_number"] == 7
    assert sha(work / ".image-proof-id") == expected["proof"]
    assert [sha(work / "typeset_in" / name) for name in PAGES] == expected["inputs"]
    assert [sha(work / "out" / name) for name in PAGES] == expected["outputs"]
    assert all(not page["legacy"] for page in review.pages.values())
    replay = proof.preview_sheet(review, root / "returned.csv")
    assert not any(c.ready for c in replay.changes)
    before = review.state["overrides"].copy()
    pending = work / "typeset_in/02.png"
    intact = pending.read_bytes()
    try:
        pending.write_bytes((work / "typeset_in/01.png").read_bytes())
        try:
            review.edit(target, "不应写入")
            raise AssertionError("live input changed but the editor kept writing")
        except ValueError:
            assert review.state["overrides"] == before
    finally:
        pending.write_bytes(intact)
    review.edit(target, "新位置只改这里")
    edited = images.ImageReview(work)
    assert edited.rows()[3]["translation"] == "新位置只改这里"
    assert all(edited.state["overrides"][k] == before[k] for k in [a, first, locked])
    publish_synthetic(edited, target, "新位置只改这里", "#aa7710")
    assert sha(work / "out/01.png") == expected["outputs"][0]
    edited.revert(target)
    reopened = images.ImageReview(work)
    assert reopened.state["overrides"] == before, "undo lost the previously accepted proof or lock"
    publish_synthetic(reopened, target, "第二页校对", "#23455b")
    assert proof.undo_sheet(reopened) == 1
    reopened.commit_preview(reopened.preview("02.png"))
    assert images.ImageReview(work).rows()[3]["translation"] == "好"
    print("synthetic MIT: selected 02.png #7 twice, own edit and restored proof, neighbour spill discarded", flush=True)
    assert [sha(work / "out" / name) for name in PAGES] == expected["outputs"]
    print("receiver: exact page 2 box 7, hand edit, style, pin, revision, local and proof undo", flush=True)
    review = images.ImageReview(work)
    page = work / "out/02.png"
    with Image.open(page) as image:
        original = image.convert("RGB")
    review.keep_here(target)
    preview = review.preview("02.png")
    assert preview.positions == [target] and sha(page) == expected["outputs"][1]
    review.commit_preview(preview)
    with Image.open(page) as image:
        changed = ImageChops.difference(original, image.convert("RGB")).getbbox()
    assert changed == (46, 152, 106, 191), changed
    assert sha(work / "out/01.png") == expected["outputs"][0]
    review = images.ImageReview(work)
    review.revert(target)
    review.commit_preview(review.preview("02.png"))
    assert review.state["overrides"][locked] == before[locked] and sha(page) == expected["outputs"][1]
    review.revert(a)
    review.revert(first)
    review.commit_preview(review.preview("01.png"))
    assert sha(work / "out/01.png") == expected["automatic"]
    assert [sha(work / "typeset_in" / name) for name in PAGES] == expected["inputs"]
    print("pixels: preview retained, page 2 delta", changed, "originals and locked area unchanged, both outputs restored", flush=True)


if __name__ == "__main__":
    commands = {"receive_legacy": lambda root, work: receive(root, work, legacy_origin=True),
                "sample": sample, "receive": receive, "single": single, "receive_single": receive_single,
                "interrupted": interrupted, "resume": resume, "relay_edit": relay_edit, "relay_check": relay_check}
    commands[sys.argv[1]](*(Path(p).resolve() for p in sys.argv[2:]))
