"""Check the RPG text editor that actually opens from an isolated WinUI result."""
import argparse
import hashlib
from pathlib import Path
import tempfile
import traceback

import native_review as native
import run
from operations import wait_for_workspace


def script_digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def check_layout(client, review, out, width, height):
    window, = [w for w in review.windows(client) if w["visible"] and w["id"] == review.window_id]
    hwnd = window["hwnd"]
    assert hwnd != client.hwnd and run.proc.GetWindowThreadProcessId(hwnd)[1] == run.proc.GetProcessId(client.process)
    scale = review.rects()["scale"]
    run.gui.SetWindowPos(hwnd, 0, 20, 20, round(width * scale), round(height * scale),
                         run.con.SWP_NOACTIVATE | run.con.SWP_NOZORDER)
    capture = native.capture_review(review, out, "body-" + str(width))
    view = review.rects()
    # AppWindow uses the outer size. The XAML root excludes borders and caption.
    assert width - 40 <= view["width"] <= width + 1 and height - 80 <= view["height"] <= height + 1, view
    check = native.check_review_language(review, game=True, english=False)
    return dict(requested=[width, height], capture=capture, buttons=check["buttons"])


def check_launch(client, folder):
    # Only the review child of this isolated client. Record the two relevant settings.
    import psutil
    child_script = str(Path(folder) / "pack/tools/rm_text_review.py")
    launched, = [p for p in psutil.Process(run.proc.GetProcessId(client.process)).children()
                 if child_script in p.cmdline()]
    args = launched.cmdline()
    assert args[args.index("--engine") + 1] == "local"
    assert launched.environ().get("HANHUA_REVIEW_PREPARE") == "1"
    return dict(engine="local", prepare=True)


def filter_lines(review):
    bounds = review.rects()["bounds"]
    search, = [k for k in review.ids("TextBox") if k.startswith("ReviewEntry")
               and bounds[k]["y"] < bounds[review.list_view()]["y"]]
    review.client.req("review-set", review.window_id + "|" + search, "ミルノア")
    native.wait_until(review.client, lambda: len(review.rows()) == 2)
    rows = [row["values"] for row in review.rows()]
    assert [row[2] for row in rows] == ["アヤ", "リコ"], rows
    assert all(row[0] == "ミルノア、待って。" for row in rows), rows
    return rows


def main(exe, out, tools):
    out.mkdir(parents=True, exist_ok=False)
    native.TOOLS = tools
    report = dict(status="FAIL", sha256=run.sha(exe), layouts=[], tools={name: script_digest(tools / name) for name in
                  ("rm_text_review.py", "rm_text_window.py", "translation_memory.py", "rm_embed.py")})
    try:
        with tempfile.TemporaryDirectory(dir=out) as folder:
            client = run.Client(exe, Path(folder), False, history=False)
            client.extra_env.update(LOCALAI_MEMOS_HOME=str(Path(folder) / "no-model"), HANHUA_GLOSSARY="",
                                        HANHUA_REVIEW_PREPARE="0")
            sample = {}
            try:
                client.start(configure=lambda root: sample.update(native.game_fixture(root)))
                wait_for_workspace(client)
                client.resize(900, 710)
                review = native.open_native_review(client, "正文复核")
                for width, height in [(820, 570), (1150, 730)]:
                    report["layouts"].append(check_layout(client, review, out, width, height))
                report["launch"] = check_launch(client, folder)
                report["speakers"] = filter_lines(review)
                game = native.check_game_review(client, sample, out, review=review)
                report.update(game=game, edited=game["changed"], reverted=game["reverted"])
                for name, stamp in report["tools"].items():
                    assert script_digest(Path(folder) / "pack/tools" / name) == stamp
            finally:
                client.stop()
        report.update(status="PASS", result="PASS")
    except Exception:
        report["error"] = traceback.format_exc()
        raise
    finally:
        run.put(out / "receipt.json", report)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("exe", "out", "tools"):
        parser.add_argument("--" + name, type=Path, required=True)
    args = parser.parse_args()
    main(args.exe.resolve(strict=True), args.out.resolve(), args.tools.resolve(strict=True))
