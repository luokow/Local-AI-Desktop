"""Local exchange of proposed edits for ImageReview. Never writes image data."""
from __future__ import annotations

from collections import Counter
import csv
from dataclasses import dataclass
import hashlib
import io
import os
from pathlib import Path
import re
from uuid import uuid4

from image_text_review import _guard
from translation_memory import fingerprint


HEADER = ("页 Page", "框 Box", "原文 Source", "现译 Current", "校对译文 Suggestion",
          "作品 Work ID", "页标识 Page ID", "气泡 Bubble ID", "基准 Revision", "格式 Format")
FORMAT = "LocalAI-bubbles-v1"
MAX_BYTES = 16 * 1024 * 1024
MAX_ROWS = 30000
# Reject obvious private literals even if they were pasted into the dialogue itself.
_PRIVATE = re.compile(
    r"(?i)(?:(?<![a-z0-9])[a-z]:[\\/]|\\\\[^\\\s]+\\|file:/|/(?:home|Users|mnt|private|var|tmp|root|Volumes)/|"
    r"(?<![a-z0-9])(?:bearer\s+|(?:api[_-]?key|token|password|secret|authorization)\s*['\"]?\s*[:=])|"
    r"(?<![a-z0-9])(?:sk-|gh[pousr]_|github_pat_|AKIA)[\w\-]{6,})")


def tr(zh, en):
    return en if os.environ.get("LOCALAI_REVIEW_LANGUAGE") == "en" else zh


def _check_review(review):
    if review.readonly or type(review.state.get("version")) is not int or review.state["version"] != 1:
        raise ValueError(tr("只读或版本不兼容，无法往返校对。", "Read-only or incompatible review version."))
    try:
        _guard(review.work, review.review_path, write=True)
        review.check_current()
    except ValueError as exc:
        raise ValueError(tr("本作记录已变化，请重开复核。", "The local record changed. Reopen review.")) from exc


def _work_id(review, *, create=False):
    # Keep this private identity outside the review record. Export must not invalidate
    # an existing preview or silently write an in-progress translation.
    path = _guard(review.work, review.work / ".image-proof-id", write=True)
    if create and not path.exists():
        with path.open("x", encoding="ascii") as stream:
            stream.write(uuid4().hex)
    if not path.is_file() or path.stat().st_size != 32:
        raise ValueError(tr("缺少本作校对编号，请从原任务导出新表。", "Export a new sheet from the original job."))
    token = path.read_text(encoding="ascii")
    if not re.fullmatch("[a-f0-9]{32}", token):
        raise ValueError(tr("本作校对编号无效。", "Invalid local work ID."))
    return "W" + token


def _literal(value):
    if _PRIVATE.search(value):
        raise ValueError(tr("文字含路径或疑似凭据，未导出。请检查内容或缩小范围。",
                            "Possible path or credential in the text. Check the text or export a smaller selection."))
    # Use a visible non-formula prefix, not an apostrophe stripped by some spreadsheets.
    # The suggestion column is a separate, initially empty plain-text field.
    if re.match(r"^(?:[\t\r\n]|[\s\ufeff\u200b]*[=+\-@＝＋－＠])", value):
        return "· " + value
    return value


def _layouts(review):
    pages = {name: [] for name in review.pages}
    for key, row in review.locations.items():
        pages[row["file"]].append((key, row["box"], row["ambiguous"], row.get("ocr_record")))
    return {name: fingerprint([sorted(items), review.pages[name]["unlocated"], review.pages[name]["extra"]])
            for name, items in pages.items()}


def _columns(review, work_id, row, layout, page_label, box_label):
    page = review.pages[row["file"]]
    key = row["id"]
    source, translation = row["source"], row["translation"]
    fixed = (page_label, box_label, _literal(source), _literal(translation), "",
             work_id, "P" + page["hash"], "B" + key)
    baseline = [FORMAT, layout, fixed, source, translation, row["global_translation"],
                row.get("style"), review.state["overrides"].get(key),
                review.state["baseline"][row["file"]]["output"]]
    # Bind the speaker without exporting the role. Unassigned rows keep their v1 revision.
    if row.get("character_id"):
        baseline.extend((row["character_id"], row["character_name"]))
    return (*fixed, "R" + fingerprint(baseline), FORMAT)


def export_sheet(review, *, page=None, bubble=None):
    _check_review(review)
    numbers = {name: f"P{i}" for i, name in enumerate(review.pages, 1)}
    rows = [r for r in review.rows() if r["kind"] == "bubble"
            and (page is None or r["file"] == page) and (bubble is None or r["id"] == bubble)]
    if not rows:
        raise ValueError(tr("所选范围没有可定位的气泡。", "No located bubbles in this selection."))
    if len(rows) > MAX_ROWS:
        raise ValueError(tr("表格太大，请按页导出。", "Sheet too large. Export by page."))
    for name in dict.fromkeys(r["file"] for r in rows):
        review.check_visual_input(name)
    work_id = _work_id(review, create=True)
    buffer = io.StringIO(newline="")
    writer = csv.writer(buffer, quoting=csv.QUOTE_ALL)
    layouts = _layouts(review)
    writer.writerow(HEADER)
    for row in rows:
        label = str(row["box_number"] or "—")
        writer.writerow(_columns(review, work_id, row, layouts[row["file"]], numbers[row["file"]], "#" + label))
    data = buffer.getvalue().encode("utf-8-sig")
    if len(data) > MAX_BYTES:
        raise ValueError(tr("表格太大，请按页导出。", "Sheet too large. Export by page."))
    folder = _guard(review.work, review.work / "校对表")
    folder.mkdir(exist_ok=True)
    path = _guard(review.work, folder / f"{work_id[:9]}-{uuid4().hex[:12]}.csv", write=True)
    with path.open("xb") as stream:
        stream.write(data)
    return path, len(rows)


@dataclass(frozen=True)
class Change:
    key: str
    place: str
    source: str
    original: str
    current: str
    proposed: str
    conflict: str = ""

    @property
    def ready(self):
        return not self.conflict


@dataclass(frozen=True)
class Sheet:
    path: Path
    digest: str
    changes: tuple[Change, ...]
    unchanged: int


def _read_sheet(path):
    if (not path.is_absolute() or str(path).startswith(("\\\\", "//"))
            or path.suffix.lower() != ".csv" or not path.is_file() or path.is_symlink()):
        raise ValueError(tr("请选择本机的校对表 CSV 文件。", "Select a local proof CSV file."))
    with path.open("rb") as stream:
        data = stream.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        raise ValueError(tr("文件超过 16 MB，请分成几页。", "File exceeds 16 MB. Split it by page."))
    try:
        reader = csv.reader(io.StringIO(data.decode("utf-8-sig"), newline=None), strict=True)
        if tuple(next(reader, [])) != HEADER:
            raise ValueError(tr("表头不符，请使用原表，只改「校对译文」列。", "Keep the original header and edit only Suggestion."))
        records = []
        for fields in reader:
            if not fields:
                continue
            if len(fields) != len(HEADER) or any("\0" in value for value in fields):
                raise ValueError(tr("校对表列数或文字有误，请检查文件。", "Invalid column count or text. Check the file."))
            if len(records) >= MAX_ROWS:
                raise ValueError(tr("行数过多，请分表。", "Too many rows. Split the file."))
            records.append(fields)
    except (csv.Error, UnicodeError) as exc:
        raise ValueError(tr("无法读表，请另存为 CSV UTF-8。", "Cannot read sheet. Save as CSV UTF-8.")) from exc
    if not records:
        raise ValueError(tr("校对表没有数据行。", "There are no data rows."))
    return hashlib.sha256(data).hexdigest(), records


def _page_conflict(review, name):
    try:
        review.check_visual_input(name)
        review._check_page(name)
        return ""
    except (ValueError, OSError):
        return tr("原图、位置或成品有变，重开核对", "Source, layout or output changed. Reopen to check.")


def preview_sheet(review, path):
    """Resolve by identity, not OCR text, display labels, row order or a file path from the sheet."""
    _check_review(review)
    path = Path(path)
    digest, records = _read_sheet(path)
    work_id = _work_id(review)
    rows = review._current_rows()
    layouts = _layouts(review)
    counts = Counter(r[7] for r in records)
    changes, page_checks = [], {}
    unchanged = 0
    for fields in records:
        page, box, source, original, proposed, work, page_id, bubble, revision, version = fields
        key = bubble.removeprefix("B")
        row = rows.get(key)
        reason = ""
        if version != FORMAT:
            reason = tr("格式版本不符，请重新导出", "Unsupported version. Export again.")
        elif work != work_id:
            reason = tr("属于另一作品", "Different work")
        elif counts[bubble] != 1:
            reason = tr("气泡编号重复，请核对原表", "Duplicate bubble ID. Check the sheet.")
        elif not row or row["kind"] != "bubble" or page_id != "P" + review.pages[row["file"]]["hash"]:
            reason = tr("原页或气泡不匹配", "Page or bubble no longer matches")
        elif row["ambiguous"] or row.get("ocr_record") or key in review.unmatched:
            reason = tr("位置不明确", "Ambiguous position")
        elif _PRIVATE.search(row["source"]) or _PRIVATE.search(row["translation"]):
            reason = tr("本地文字含敏感内容，请单独核对", "Sensitive local text. Check separately.")
        # A filled suggestion can explicitly choose the dictionary reference for
        # an unverified bubble. Never offer a second decision over a local edit.
        elif not proposed or (proposed == row["translation"] and
                              (key in review.state["overrides"] or review._initial_text(key)[1] is not None)):
            if not proposed and (source, original) != (_literal(row["source"]), _literal(row["translation"])):
                reason = tr("对照列有变，请核对后只填校对译文", "Reference changed. Check it and edit only Suggestion.")
            else:
                unchanged += 1
                continue
        elif row["locked"] or row["pinned"] or row["status"] == "kept":
            reason = tr("已有手改或锁定", "Edited or locked locally")
        elif row.get("style") or row.get("manual") or key in review.state["overrides"]:
            reason = tr("保留手工布局或已有决定", "Manual layout or decision protected")
        elif not proposed.strip() or _PRIVATE.search(proposed):
            reason = tr("建议为空或含敏感内容", "Empty or sensitive suggestion")
        else:
            name = row["file"]
            if name not in page_checks:
                page_checks[name] = _page_conflict(review, name)
            reason = page_checks[name]
            if not reason:
                expected = _columns(review, work_id, row, layouts[name], page, box)
                if (*fields[:4], "", *fields[5:]) != expected:
                    reason = tr("原文、译文、角色、布局或表格基准不符", "Source, translation, speaker, layout or sheet baseline differs")
        # Never expose a matching position in this album for a foreign or unrecognized sheet.
        if version != FORMAT or work != work_id or not row or page_id != "P" + review.pages[row["file"]]["hash"]:
            row = None
        place = f'{row["file"]} · #{row["box_number"]}' if row else f"{page[:24]} · {box[:24]}"
        changes.append(Change(key if row else "", place, source, original, row["translation"] if row else "",
                              proposed, reason))
    return Sheet(path, digest, tuple(changes), unchanged)


def apply_sheet(review, sheet, selected):
    """Compare again after confirmation. Persist all selected decisions in one atomic review save."""
    chosen = set(selected)
    if not chosen or "" in chosen:
        raise ValueError(tr("请先勾选可采用的改译。", "Select eligible suggestions first."))
    latest = preview_sheet(review, sheet.path)
    previewed = {c.key: c for c in sheet.changes if c.ready}
    ready = {c.key: c for c in latest.changes if c.ready}
    if (sheet.digest != latest.digest or not chosen.issubset(ready)
            or any(ready[k] != previewed.get(k) for k in chosen)):
        raise ValueError(tr("校对表或本作已变化，请重新比较。", "The sheet or work changed. Compare again."))
    rows = review._current_rows()
    edits = {key: review.make_edit(rows[key], ready[key].proposed) for key in chosen}
    # Only untouched bubbles can be accepted. Store the exact post-save decisions
    # separately from the existing style and translation-memory undo records.
    review._store_regions(overrides={**review.state["overrides"], **edits},
                          **review._publication_changes(edits),
                          last_proof={k: fingerprint(edit) for k, edit in edits.items()})
    return len(edits)


def undo_sheet(review):
    _check_review(review)
    batch = review.state.get("last_proof")
    if not batch:
        raise ValueError(tr("没有可撤回的校对。", "There is no proof batch to undo."))
    edits = review.state["overrides"].copy()
    pages = set()
    for key, stamp in batch.items():
        if key not in review.locations or key in review.unmatched or fingerprint(edits.get(key)) != stamp:
            raise ValueError(tr("本批已有新改动，请回到图片复核逐处核对。", "This batch changed. Check individual bubbles in review."))
        pages.add(review.locations[key]["file"])
        del edits[key]
    for name in pages:
        reason = _page_conflict(review, name)
        if reason:
            raise ValueError(reason)
    review._store_regions(overrides=edits, last_proof=None, **review._publication_changes(dict.fromkeys(batch)))
    return len(batch)
