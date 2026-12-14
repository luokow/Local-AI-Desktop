"""Safe, repeatable redraws after a human corrects a UI label.

The caller keeps the source PNG immutable.  This module never sees game paths
and always starts from the supplied source bytes, so it cannot stack a new
label on a previous preview.
"""

from __future__ import annotations

import copy
import io
import re
from collections.abc import Sequence
from typing import Any

import numpy as np
from PIL import Image

from ui_text_layout import compose


_JAPANESE = re.compile(r"[ぁ-んァ-ヺ一-鿿]")
_CHINESE = re.compile(r"^[一-鿿0-9 ·・，、！？，（）…—\-]+$")
_SEMANTIC_REASONS = frozenset(
    {
        "uncertain_read",
        "conflicting_reads",
        "translation_conflict",
        "source_still_japanese",
        "translation_unavailable",
        "no_translation",
        "name_context_needed",
        "unconfirmed_proper_name",
        "possible_ocr_name_variant",
        "protected_target_mismatch",
        "protected_name_missing_in_target",
        "negation_changed",
    }
)


def editable(row: dict[str, Any]) -> bool:
    """Whether a row has a measured Japanese label and no geometry warning."""
    text = row.get("text")
    box = row.get("box")
    confidence = row.get("confidence", 0)
    if not isinstance(text, str) or not _JAPANESE.search(text):
        return False
    if not (
        isinstance(box, list)
        and len(box) == 4
        and all(isinstance(point, (int, float)) for point in box)
        and box[0] < box[2]
        and box[1] < box[3]
    ):
        return False
    if not isinstance(confidence, (int, float)) or confidence < 0.60:
        return False
    return all(reason in _SEMANTIC_REASONS for reason in row.get("reasons", []))


def _failure(number: int, detail: str) -> ValueError:
    return ValueError(f"第 {number} 行无法安全重排：{detail}")


def _edited_rows(rows: Sequence[dict[str, Any]], edits: Sequence[dict[str, Any]]) -> list[dict[str, Any]]:
    if len(rows) != len(edits):
        raise ValueError("校对行数与识别结果不一致，未生成预览。")
    result = []
    for number, (source, edit) in enumerate(zip(rows, edits), 1):
        if not isinstance(source, dict) or not isinstance(edit, dict):
            raise _failure(number, "校对数据格式错误")
        original = source.get("text", "")
        text = edit.get("text", original)
        target = edit.get("target", "")
        if not isinstance(text, str) or not isinstance(target, str):
            raise _failure(number, "原文或译文不是文字")
        changed = text != original or target != source.get("target", "")
        row = copy.deepcopy(source)
        if not editable(source):
            if changed:
                if isinstance(source.get("confidence"), (int, float)) and source["confidence"] < 0.60:
                    raise _failure(number, "文字位置不可靠，已保留原样")
                raise _failure(number, "这一行不可编辑，已保留原样")
            row.setdefault("reasons", []).append("manual_noneditable")
            row["target"] = ""
            result.append(row)
            continue
        if not target.strip():
            raise _failure(number, "缺少译文")
        if not _JAPANESE.search(text) or len(text) > 48:
            raise _failure(number, "校正原文不是可用的日文短标签")
        if not _CHINESE.fullmatch(target.strip()) or len(target.strip()) > 48:
            raise _failure(number, "译文只能是简体中文界面短语")
        row["text"] = text.strip()
        row["target"] = target.strip()
        row["reasons"] = [reason for reason in row.get("reasons", []) if reason not in _SEMANTIC_REASONS]
        if row["reasons"]:
            raise _failure(number, "位置或图形保护条件尚未满足")
        result.append(row)
    return result


def redraw(
    original: bytes, rows: Sequence[dict[str, Any]], edits: Sequence[dict[str, Any]]
) -> tuple[bytes, list[dict[str, Any]]]:
    """Render corrected labels into a new PNG without writing any game asset.

    Every editable line must be supplied with a Chinese target.  This avoids a
    partial result where one requested change silently remains Japanese.
    """
    if not isinstance(original, bytes) or not original:
        raise ValueError("原图数据无效，未生成预览。")
    try:
        with Image.open(io.BytesIO(original)) as image:
            if getattr(image, "is_animated", False):
                raise ValueError("多帧贴图不能在此处校对。")
            source = np.array(image.convert("RGBA"))
    except (OSError, ValueError) as error:
        if isinstance(error, ValueError) and str(error).startswith("多帧"):
            raise
        raise ValueError("原图无法读取，未生成预览。") from error
    prepared = _edited_rows(rows, edits)
    try:
        rendered, result = compose(source, prepared)
    except Exception as error:  # compose reports detailed, image-specific reasons
        raise ValueError(f"无法安全重排：{error}") from error
    for number, (input_row, output_row) in enumerate(zip(prepared, result), 1):
        if not editable(input_row):
            continue
        if output_row.get("status") != "draft":
            reasons = "、".join(output_row.get("reasons", [])) or "没有生成预览"
            raise _failure(number, reasons)
    stream = io.BytesIO()
    Image.fromarray(rendered).save(stream, format="PNG")
    return stream.getvalue(), result
