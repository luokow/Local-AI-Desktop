"""Private desktop only. Exercise native proof controls with synthetic pages, no model."""
import argparse
import csv
from pathlib import Path
import tempfile
import traceback

import native_review as native
import run


def exercise(client, out):
    fixture = {}
    client.start(configure=lambda root: fixture.update(native.image_fixture(root)))
    work = fixture["work"]
    native.wait_for_workspace(client)
    client.resize(950, 710)
    review = native.open_native_review(client, "图片复核")
    # One identical expression in each page. The first is already hand-edited.
    first = review.rows()[0]["id"]
    review.set_editor("第一页手改")
    review.click("只改此处")
    record = work / "图片复核.json"

    def saved(key):
        return run.get(record)["overrides"].get(key, {}).get("translation")

    wait = lambda test: native.wait_until(client, test)
    wait(lambda: saved(first) == "第一页手改")
    review.click("›")
    wait(lambda: len(review.rows()) == 2)
    target = next(row["id"] for row in review.rows() if "はい" in row["values"])
    review.select(target)
    review.click("校对表")
    child = native.Review.wait_title(client, "校对表")
    child.click("导出全作")
    wait(lambda: any(info.get("text", "").endswith(".csv") for _, info in child.text_boxes()))
    path, = (work / "校对表").glob("*.csv")
    with path.open(encoding="utf-8-sig", newline="") as stream:
        header, *rows = csv.reader(stream)
    assert len(rows) == 3 and rows[0][2] == rows[2][2] == "はい"
    assert rows[0][7] == "B" + first and rows[2][7] == "B" + target
    assert str(work) not in path.read_text(encoding="utf-8-sig")
    rows[0][4], rows[2][4] = "不可覆盖", "第二页校对"
    with path.open("w", encoding="utf-8-sig", newline="") as stream:
        csv.writer(stream).writerows([header, *rows[::-1]])
    before = record.read_bytes()
    child.click("比较改动")
    wait(lambda: len(child.rows()) == 2)
    diff = child.rows()
    assert diff[0]["values"][-1] == "可采用" and "锁定" in diff[1]["values"][-1], diff
    child.resize(650)
    child.click("全选可用")
    wait(lambda: child.rows()[0]["values"][0] == "☑")
    assert child.rows()[1]["values"][0] == "—"
    capture = native.capture_review(child, out, "proof-conflict")
    child.click("采用勾选项")
    wait(lambda: child.answer_close_dialog("cancel").get("open"))
    wait(lambda: not child.answer_close_dialog("inspect").get("open"))
    assert record.read_bytes() == before
    child.click("采用勾选项")
    wait(lambda: child.answer_close_dialog("accept").get("open"))
    wait(lambda: saved(target) == "第二页校对")
    wait(lambda: all(w["id"] != child.window_id for w in native.Review.windows(client)))
    wait(lambda: review.info(review.editor())["text"] == "第二页校对")
    assert review.info(review.list_view())["selected"] == target
    assert review.info(review.button("预览重绘"))["enabled"]
    assert saved(first) == "第一页手改"
    review.close()
    wait(lambda: client.info("HanhuaReviewButton").get("enabled"))
    client.click("HanhuaReviewButton")
    again = native.Review.wait_title(client, "图片复核")
    wait(lambda: again.info(again.editor())["text"] == "第一页手改")
    again.click("›")
    wait(lambda: len(again.rows()) == 2)
    again.select(target)
    wait(lambda: again.info(again.editor())["text"] == "第二页校对")
    again.set_editor("重开后再改")
    again.click("只改此处")
    wait(lambda: saved(target) == "重开后再改")
    assert saved(first) == "第一页手改" and len(run.get(record)["overrides"]) == 2
    for name in ("a.png", "b.png"):
        assert (work / "typeset_in" / name).read_bytes() == (work / "out" / name).read_bytes()
    again.close()
    return dict(first=first, target=target, exported=len(rows), changed=1, conflicts=1,
                cancelledWithoutWrite=True, reopenedAndCorrected=True, renderEnabled=True, capture=capture)


def verify(exe, out):
    out.mkdir(parents=True, exist_ok=False)
    receipt = dict(status="RUNNING", sha256=run.sha(exe))
    with tempfile.TemporaryDirectory(dir=out, ignore_cleanup_errors=True) as directory:
        client = run.Client(exe, Path(directory), False, history=False)
        try:
            receipt["imageProof"] = exercise(client, out)
            receipt["status"] = "PASS"
        except Exception:
            receipt.update(status="FAIL", failure=traceback.format_exc())
            raise
        finally:
            client.stop()
            run.put(out / "receipt.json", receipt)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--exe", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--tools", type=Path)
    args = parser.parse_args()
    if args.tools:
        native.TOOLS = args.tools.resolve(strict=True)
    verify(args.exe.resolve(strict=True), args.out.resolve())
