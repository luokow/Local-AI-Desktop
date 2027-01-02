"""Isolated E03 WinUI probe. Run against a built candidate on the controller's desktop runner."""
import argparse
import hashlib
import json
from pathlib import Path
import sys
import tempfile

from PIL import Image

import native_review as nr


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def sample(root, kind, english):
    if english:
        (root / "local-chat/data/ui-language.txt").write_text("en-US", "utf8")
    if kind == "game":
        return nr.game_fixture(root)
    sys.path.insert(0, str(nr.TOOLS))
    import character_memory as cm
    import image_text_review as images
    fixture = nr.image_fixture(root)
    # A jump to the blue output instead of the cream original must be visible.
    Image.new("RGB", (360, 420), "#4477aa").save(fixture["work"] / "out/b.png")
    review = images.ImageReview(fixture["work"])
    same = [r for r in review.rows() if r["source"] == "はい"]
    for row, jp, zh in zip(same, ("ミナ", "アヤ"), ("米娜", "小绫"), strict=True):
        book = cm.Book(review)
        book.save(book.link(cm.profile(jp, zh), row["id"], "voice"))
    return fixture


def inspect_examples(review, en, expected, out, label, *, jump=False):
    client = review.client
    entry = "Work memory" if en else "本作记忆"
    review.click(entry)
    memory = nr.Review.wait_title(client, entry)
    nr.wait_until(client, lambda: len(memory.rows()) == 1)
    row, = memory.rows()
    actual = " · ".join(row["values"])
    assert all(piece in actual for piece in expected), (expected, row)
    fill = memory.button("Fill editor" if en else "填入编辑框")
    assert not memory.info(fill)["enabled"], row
    locate = None
    if label.startswith("image"):
        locate = memory.button("Show original box" if en else "定位原框")
        assert memory.info(locate)["enabled"] == jump
    memory.resize(820)
    capture = nr.capture_review(memory, out, label)
    memory.click(locate if jump else ("Close" if en else "关闭"))
    nr.wait_until(client, lambda: all(w["id"] != memory.window_id for w in nr.Review.windows(client)))
    return dict(row=row, disabledFill=fill, locate=locate, jumped=jump, capture=capture)


def exercise(exe, out, root, kind, en):
    data = {}
    client = nr.run.Client(exe, root, False, history=False)
    client.extra_env.update(LOCALAI_MEMOS_HOME=str(root / "no-model"), HANHUA_GLOSSARY="",
                            HANHUA_PICK_SCREENSHOT="0", PYTHONDONTWRITEBYTECODE="1")
    try:
        client.start(configure=lambda directory: data.update(sample(directory, kind, en)))
        nr.wait_for_workspace(client)
        client.resize(950, 710)
        game = kind == "game"
        title = nr.review_title(game, en)
        work = data["work"]
        tools = {name: digest(root / "pack/tools" / name) for name in (
            "translation_memory.py", "memory_window.py", "character_memory.py",
            "rm_text_review.py", "rm_text_window.py", "image_text_review.py", "image_text_window.py")}
        # The saved filename is independent of the visible window title.
        record = work / ("正文复核.json" if game else "图片复核.json")
        original = data["source"] / "data/Map001.json" if game else work / "typeset_in/b.png"
        output = data["dest"] / "data/Map001.json" if game else work / "out/b.png"
        replacement = original.parent / "System.json" if game else original
        before = (digest(original), digest(output), digest(replacement))
        review = nr.open_native_review(client, title)
        nr.wait_until(client, lambda: len(review.rows()) > 0)
        nr.capture_review(review, out, kind + "-main")
        nr.check_review_language(review, game=game, english=en)
        if game:
            first, target = [r for r in review.rows() if "ミルノア、待って。" in r["values"]]
        else:
            first, = review.rows()
            review.click("›")
            nr.wait_until(client, lambda: len(review.rows()) == 2)
            target = review.rows()[1]
            assert "はい" in target["values"] and "2" in target["values"]
        review.select(target["id"])
        nr.wait_until(client, lambda: review.info(review.editor())["text"] == ("请等一等。" if game else "是"))
        text = "米露诺娅，请留步。" if game else "行呀。"
        review.set_editor(text)
        review.click("Save here" if en else "只改此处")
        nr.wait_until(client, lambda: record.exists() and
                      nr.run.get(record)["overrides"].get(target["id"], {}).get("translation") == text)
        review.close()
        edits = nr.run.get(record)["overrides"]
        assert set(edits) == {target["id"]}
        version = edits[target["id"]]["example_origin"]["version"][:12] if game else before[0][:12]
        review = nr.open_native_review(client, title)
        review.select(first["id"])
        nr.wait_until(client, lambda: review.info(review.editor())["text"] == ("请等一等。" if game else "是"))
        where = ["Map001.json", "event:1:page:0", "リコ"] if game else ["b.png", "小绫", "Box 2" if en else "框 2"]
        check = inspect_examples(review, en, [text, version, *where, "Different speaker" if en else "说话人不同"],
                                 out, kind + "-same-version", jump=not game)
        if game:
            assert review.info(review.list_view())["selected"] == first["id"]
        else:
            nr.wait_until(client, lambda: review.info(review.list_view())["selected"] == target["id"]
                          and review.info(review.editor())["text"] == text)
            check["originalBox"] = nr.capture_review(review, out, "image-b-box-2")
        review.close()
        assert before == (digest(original), digest(output), digest(replacement))
        assert nr.run.get(record)["overrides"] == edits
        # Change only this disposable fixture after the first review closes.
        if game:
            nr.run.put(replacement, {"gameTitle": "同名作品的第二份结局"})
            reason = "Different version" if en else "来源版本不同"
        else:
            Image.new("RGB", (360, 420), "#001122").save(replacement)
            reason = "Location not matched" if en else "原位置未匹配"
        changed = (digest(original), digest(output), digest(replacement))
        assert changed[2] != before[2] and changed[1] == before[1]
        review = nr.open_native_review(client, title)
        review.select(first["id"])
        nr.wait_until(client, lambda: review.info(review.editor())["text"] == ("请等一等。" if game else "是"))
        other = inspect_examples(review, en, [text, version, reason, *where], out, kind + "-changed")
        assert review.info(review.list_view())["selected"] == first["id"]
        review.close()
        assert changed == (digest(original), digest(output), digest(replacement))
        assert nr.run.get(record)["overrides"] == edits
        return dict(query=first["id"], confirmed=target["id"], original=check, changed=other, tools=tools,
                    editsAndOutputPreserved=True)
    finally:
        client.stop()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--exe", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--language", choices=("zh", "en"), default="zh")
    args = parser.parse_args()
    if not __debug__:
        raise RuntimeError("Assertions must be enabled.")
    packaged = args.exe.resolve().parent / "Resources/hanhua/tools"
    if packaged.is_dir():
        nr.TOOLS = packaged
    folder = args.out.resolve()
    folder.mkdir(parents=True, exist_ok=False)
    receipt = dict(status="RUNNING", language=args.language, executable=nr.run.sha(args.exe), checks={})
    try:
        for domain in ("image", "game"):
            with tempfile.TemporaryDirectory(dir=folder) as tmp:
                receipt["checks"][domain] = exercise(args.exe.resolve(), folder, Path(tmp), domain, args.language == "en")
        receipt["status"] = "PASS"
    except Exception as exc:
        receipt.update(status="FAIL", error=str(exc))
        raise
    finally:
        (folder / "receipt.json").write_text(json.dumps(receipt, ensure_ascii=False, indent=2), "utf8")
