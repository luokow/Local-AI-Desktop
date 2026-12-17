"""Local, read-only UI discovery. All translations are drafts in a separate run directory."""

from __future__ import annotations

import argparse
import copy
import hashlib
import io
import json
import re
import socket
import subprocess
import time
import unicodedata
import urllib.request
from collections import Counter
from contextlib import contextmanager
from pathlib import Path

import numpy as np
from PIL import Image


def identifier(raw):
    return hashlib.sha256(raw).hexdigest()


def norm(text):
    return unicodedata.normalize("NFKC", text).strip().replace("·", "・")


def _weak_mark(row, height):
    x, y, right, bottom = row["box"]
    return (
        len(row["text"]) == 1
        and row["confidence"] < 0.90
        and bottom - y >= 0.70 * height
        and 0.55 <= (right - x) / max(1, bottom - y) <= 1.55
    )


def measured_label(rgba, rows, line, reader):
    """Separate reading an entire control from locating the ink to replace."""
    from ui_panel_line import read_line

    if line.get("method") != "contrast_label" or line["reasons"]:
        return None
    l, t, right, bottom = line["box"]
    words = [r for r in rows if re.search("[ぁ-んァ-ヺ一-鿿]", r["text"])]
    reliable = [r for r in words if not r["reasons"] and r["confidence"] >= 0.90]
    if len(reliable) != 1:
        return None
    hit = reliable[0]
    x, y, X, Y = hit["box"]
    if not (l < x < X < right and t < y < Y < bottom):
        return None
    label = dict(
        hit, line_reads=line["line_reads"], method="detected_label", panel=line["box"]
    )
    if len(words) == 1 and hit["text"] == line["text"]:
        return label
    # An isolated icon can be read as an extra character on every matte.
    # Keep the entire second box protected and reread only the measured text.
    if len(words) != 2 or len(hit["text"]) < 2:
        return None
    mark = next(r for r in words if r is not hit)
    if not _weak_mark(mark, bottom - t):
        return None
    a, _, b, _ = mark["box"]
    gap = max(3, (Y - y) // 8)
    whole, word = line["text"], hit["text"]
    if not (
        (b + gap <= x and whole in (word, whole[:1] + word))
        or (X + gap <= a and whole in (word, word + whole[-1:]))
    ):
        return None
    text, confidence = read_line(rgba[y:Y, x:X], reader)
    if text != word or confidence < 0.90:
        return None
    label.update(local_read=[text, confidence], protected_box=mark["box"])
    return label


class Reader:
    """Run independently on one RGBA bitmap. No asset name or peer examples are inputs."""

    def __init__(self):
        from importlib.metadata import version

        import rapidocr
        from rapidocr import RapidOCR

        if version("rapidocr") != "3.10.1":
            raise RuntimeError("This preview was tested with rapidocr==3.10.1")
        root = Path(rapidocr.__file__).parent / "models"
        weights = {
            "PP-OCRv6_det_small.onnx": "090f04abcd9d9a7498bc4ebf677e4cb9bdce1fe4197ddb7e529f1ef44e1ff94f",
            "PP-OCRv6_rec_small.onnx": "6f327246b50388f3c176ae304bd95767ea6dc0c9ae92153ef8cbe210b3c14884",
            "ch_ppocr_mobile_v2.0_cls_mobile.onnx": "e47acedf663230f8863ff1ab0e64dd2d82b838fceb5957146dab185a89d6215c",
        }
        for name, digest in weights.items():
            if identifier((root / name).read_bytes()) != digest:
                raise RuntimeError(f"Model checksum failed for {name}")
        self.engine = RapidOCR(
            params={
                "Global.log_level": "error",
                "Global.use_cls": False,
                "EngineConfig.onnxruntime.intra_op_num_threads": 3,
                "EngineConfig.onnxruntime.inter_op_num_threads": 1,
                "Global.text_score": 0.30,
                "Det.limit_type": "max",
                "Det.limit_side_len": 1536,
            }
        )

    def read(self, rgba):
        image = Image.fromarray(rgba)
        alpha = image.getchannel(3)
        visible = alpha.getbbox()
        if not visible:
            return []
        # Reconstruct contrast independently of invisible RGB. A light glyph on a
        # transparent background can disappear completely on a white matte.
        mattes = [255]
        if np.any(rgba[:, :, 3] < 250):
            foreground = rgba[rgba[:, :, 3] > 127, :3]
            if len(foreground) and np.percentile(foreground, 80) > 185:
                mattes.append(24)
        hits = []
        for shade in mattes:
            sheet = Image.new("RGB", image.size, (shade,) * 3)
            sheet.paste(image, mask=alpha)
            # Keep small fonts readable without blowing short, wide buttons
            # up to a 736-pixel minimum height.
            zoom = max(1, min(4, 1240 // max(image.size), 768 // min(image.size)))
            if zoom > 1:
                sheet = sheet.resize(
                    (image.width * zoom, image.height * zoom), Image.Resampling.BICUBIC
                )
            result = self.engine(
                np.asarray(sheet)[:, :, ::-1].copy(),
                use_det=True,
                use_cls=False,
                use_rec=True,
            )
            if result.boxes is None:
                continue
            for pts, text, score in zip(result.boxes, result.txts, result.scores):
                pts = np.asarray(pts, dtype=float) / zoom
                word = norm(text)
                if not re.search(r"[A-Za-z0-9ぁ-んァ-ヺ一-鿿]", word):
                    continue
                x, y = pts.min(axis=0).astype(int)
                X, Y = pts.max(axis=0).astype(int) + 1
                box = [
                    max(0, int(x)),
                    max(0, int(y)),
                    min(int(X), image.width),
                    min(int(Y), image.height),
                ]
                if box[2] <= box[0] or box[3] <= box[1]:
                    continue
                hits.append(
                    {
                        "text": word,
                        "raw_text": text,
                        "box": box,
                        "quad": pts.astype(int).tolist(),
                        "confidence": round(float(score), 5),
                        "matte": shade,
                    }
                )
        # Do not count a second rendering of the same line as independent evidence.
        rows = []
        for hit in sorted(hits, key=lambda r: -r["confidence"]):
            x, y, X, Y = hit["box"]
            same = None
            for r in rows:
                u, v, U, V = r["box"]
                common = max(0, min(X, U) - max(x, u)) * max(0, min(Y, V) - max(y, v))
                if common >= 0.65 * min((X - x) * (Y - y), (U - u) * (V - v)):
                    same = r
                    break
            if same is None:
                rows.append(dict(**hit, alternates=[], reasons=[]))
            else:
                same["alternates"].append(hit)
                if hit["text"] != same["text"] and hit["confidence"] >= 0.6:
                    same["reasons"].append("conflicting_reads")
        for r in rows:
            if r["confidence"] < 0.90:
                r["reasons"].append("uncertain_read")
            if not re.search(r"[ぁ-んァ-ヺ一-鿿A-Za-z]", r["text"]):
                r["reasons"].append("numeric")
            if len(r["text"]) > 48:
                r["reasons"].append("long_line")
        from ui_sprite_line import inspect_bands, inspect_line

        bands = inspect_bands(rgba, visible, rows, self.engine)
        if bands is not None:
            return bands

        line = inspect_line(rgba, visible, rows, self.engine)
        if line is not None:
            return [measured_label(rgba, rows, line, self.engine) or line]
        from ui_panel_line import inspect_panel, read_line

        line = inspect_panel(rgba, visible, rows, self.engine)
        if line:
            return [line]
        # A wide title can defeat the detector on both mattes. Agreement
        # without a measured glyph location is useful only as a search hint.
        x, y, X, Y = visible
        if (
            not any(re.search("[ぁ-んァ-ヺ一-鿿]", r["text"]) for r in rows)
            and 1.4 <= (X - x) / (Y - y) <= 15
            and Y - y >= 12
        ):
            tile = rgba[y:Y, x:X]
            first = read_line(tile, self.engine, 255)
            if first[1] >= 0.80 and len(re.findall("[ぁ-んァ-ヺ一-鿿]", first[0])) >= 2:
                second = read_line(tile, self.engine, 24, pad=max(1, (Y - y) // 20))
                if first[0] == second[0] and second[1] >= 0.80:
                    rows.append(
                        {
                            "text": first[0],
                            "box": list(visible),
                            "quad": [[x, y], [X, y], [X, Y], [x, Y]],
                            "confidence": min(first[1], second[1]),
                            "method": "unlocalized",
                            "reasons": ["partial_footprint"],
                            "line_reads": [first, second],
                            "alternates": [],
                        }
                    )
        # A low-score single mark enclosing most of a picture is typically a
        # symbol or an icon. Keep small local glyphs and legible single kanji.
        if len(rows) == 1 and _weak_mark(rows[0], visible[3] - visible[1]):
            # Keep a localized single character. A low-confidence mark
            # spanning the full control height needs additional evidence.
            _, top, _, bottom = rows[0]["box"]
            if top <= visible[1] and bottom >= visible[3]:
                return []
        if (
            len(rows) == 1
            and len(rows[0]["text"]) == 1
            and rows[0]["confidence"] < 0.65
        ):
            x, y, X, Y = rows[0]["box"]
            if (X - x) * (Y - y) >= 0.70 * image.width * image.height:
                return []
        return sorted(rows, key=lambda r: (r["box"][1], r["box"][0]))


def write_json(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")


@contextmanager
def endpoint(args, out):
    if args.port:
        if not 1 <= args.port <= 65535:
            raise ValueError("Invalid local port")
        yield f"http://127.0.0.1:{args.port}"
        return
    if (
        not args.server
        or not args.model
        or not args.server.is_file()
        or not args.model.is_file()
    ):
        raise ValueError("Specify --server and --model, --port or --detect-only")
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    base = f"http://127.0.0.1:{port}"
    with (out / "sakura.log").open("w", encoding="utf8") as log:
        proc = subprocess.Popen(
            [
                str(args.server.resolve()),
                "-m",
                str(args.model.resolve()),
                "--host",
                "127.0.0.1",
                "--port",
                str(port),
                "--alias",
                args.alias,
                "-ngl",
                "99",
                "-c",
                "4096",
                "-np",
                "1",
            ],
            cwd=args.server.resolve().parent,
            stdout=log,
            stderr=subprocess.STDOUT,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        try:
            deadline = time.monotonic() + 180
            direct = urllib.request.build_opener(urllib.request.ProxyHandler({}))
            while time.monotonic() < deadline:
                if proc.poll() is not None:
                    raise RuntimeError("Local translation server exited")
                try:
                    with direct.open(base + "/health", timeout=2) as r:
                        if r.status == 200:
                            break
                except OSError:
                    time.sleep(0.5)
            else:
                raise TimeoutError("Local translation server not ready")
            yield base
        finally:
            if proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(10)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait()


def bilingual_hint(rows, line):
    """Only neighbouring, aligned captions. A caption is a hint, never a glossary."""
    if len(rows) != 2 or not re.search("[ぁ-んァ-ヺ一-鿿]", line["text"]):
        return ""
    other = next(r for r in rows if r is not line)
    if other["confidence"] < 0.93 or not re.fullmatch(
        r"[A-Za-z][A-Za-z0-9 .'\-]{2,46}", other["text"]
    ):
        return ""
    x, y, X, Y = line["box"]
    l, t, R, B = other["box"]
    height = max(B - t, Y - y)
    gap = max(t - Y, y - B)
    if (
        min(X, R) <= max(x, l)
        or not -0.28 * height <= gap <= height
        or min(abs(x - l), abs(X - R), abs(x + X - l - R) / 2) > height * 0.6
    ):
        return ""
    return other["text"]


def translate(base, model, word, *, verify=False, context=(), caption=""):
    from local_qwen import message_text, post_chat

    payload = {
        "model": model,
        "temperature": 0,
        "max_tokens": min(80, max(16, 4 * len(word))),
        "cache_prompt": False,
        "seed": 0,
        "messages": [
            {
                "role": "system",
                "content": "你是游戏本地化译员。请将下面日文游戏界面上的按钮、选项或状态标签译成简体中文。输出简短准确的中文界面用语。只输出译文，不用对话语气，不加标点。",
            },
            {"role": "user", "content": word},
        ],
    }
    if verify:
        payload["messages"] = [
            {
                "role": "system",
                "content": "你是一个轻小说翻译模型，可以通顺地使用简体中文翻译日文。",
            },
            {
                "role": "user",
                "content": "将下面的日文游戏菜单翻译成中文，每行是一个可点击的按钮，使用简短的操作名称，禁止写成角色对白。只输出译文：\n"
                + word,
            },
        ]
    if context:
        hint = "\n".join(f"{a} → {b}" for a, b in context[:8])
        payload["messages"][-1]["content"] = (
            (
                "沿用本游戏已确认的译名，以下对照仅供参考。\n"
                + hint
                + "\n请只翻译下列一行游戏界面文字。\n"
                + word
            )
            if not verify
            else (
                "本游戏已确认的译名如下。\n"
                + hint
                + "\n"
                + payload["messages"][-1]["content"]
            )
        )
    if caption:
        # Keep captions out of the source: line-oriented models translate or
        # echo every extra line. The nearby text is never a confirmed term.
        payload["messages"][0]["content"] += (
            f"相邻英文标题为「{caption}」，请结合标题辨认地名或其他专名，只输出日文的中文译名。"
        )
    return message_text(
        post_chat(base + "/v1/chat/completions", payload, "local", 90)
    ).strip()


def write_index(out, items, summary):
    from rm_ui_report import render

    return render(out, items, summary)


REASONS = {
    "contrast_hint": "局部增强后才读到，保留原图",
    "numeric": "数字",
    "uncertain_read": "识别不稳定",
    "conflicting_reads": "换底色后读法不一致",
    "insufficient_space": "译文放不下",
    "attached_alpha": "透明层与邻图相连",
    "mixed_opacity": "色块与透明边缘相交",
    "graphic_intersection": "文字紧邻图形",
    "graphic_collision": "译字会压到图形",
    "irregular_background": "无法可靠恢复底图",
    "touches_edge": "文字框靠边",
    "unsuitable_target": "译文格式存疑",
    "unconfirmed_proper_name": "专名待核对",
    "partial_footprint": "原字可能没找全",
    "no_ink": "字形不明确",
    "long_line": "长文本待核对",
    "off_center_footprint": "字形位置不确定",
    "uncertain_name": "人名待核对",
    "protected_target_mismatch": "译文与术语表冲突",
    "readback_mismatch": "预览回读与译文不一致",
    "angle": "倾斜文字",
    "no_translation": "未得到译文",
}
REASONS.update(
    name_context_needed="疑似专名，缺少上下文",
    possible_ocr_name_variant="读音或字形接近已有专名",
    protected_name_missing_in_target="译文与已知人名冲突",
    merged_rows="可能粘连多行",
    mixed_glyph_colours="字形和图案颜色难分开",
    alpha_in_text="文字范围有透明边缘",
    implausible_ink="笔画占比异常",
    background_collision="新字会碰到底图",
    neighbour_label="可能影响相邻文字",
    overlapping_labels="文字区域重叠",
    neighbour_alpha="会碰到相邻图形",
    tiny_text="文字过小",
    negation_changed="可能增加或丢失否定含义",
    translation_conflict="两次短语翻译不一致",
    no_flat_fill="未能确认一致的底色",
    bad_box="文字区域不适用",
    protected_pixel="会改到保护区",
    missing_glyph="缺少可用字形",
    unexpected_change="修改超出预期范围",
    bounds="排版超出边界",
    empty_change="未产生可见改动",
    unsampled_background="背景取样不足",
    keep_original_language="保留非日文标记",
    translation_unavailable="本机翻译服务未返回有效结果",
    repeated_state_mismatch="同一组不同状态的字形或位置不一致",
    source_still_japanese="译文仍有假名",
)


def classify_preview(a, dst, entry, detector):
    """Measure the actual result. No release policy or path-specific decisions here."""
    from ui_panel_line import read_line

    drawn = [r for r in entry["rows"] if r["status"] == "draft"]
    japanese = [r for r in entry["rows"] if re.search("[ぁ-んァ-ヺ一-鿿]", r["text"])]
    if len(drawn) != 1 or len(japanese) != 1:
        return
    r = drawn[0]
    x, y, X, Y = r["draw_box"]
    pad = max(2, round(min(X - x, Y - y) * 0.12))
    glyph = dst[max(0, y - pad) : Y + pad, max(0, x - pad) : X + pad]
    r["readback"] = [read_line(glyph, detector.engine, shade) for shade in (255, 24)]
    valid = [v for v, conf in r["readback"] if conf >= 0.86]
    r["verified_readback"] = bool(valid and all(v == r["target"] for v in valid))
    if (
        not r["verified_readback"]
        or r["confidence"] < 0.94
        or r["vertical"]
        or not re.fullmatch("[ぁ-んァ-ヺ一-鿿ー・]{2,18}", r["text"])
        or not re.fullmatch("[一-鿿]{1,18}", r["target"])
        or max(map(abs, r["center_delta"])) > 2
        or not (r.get("term_evidence") or r.get("alternate_target") == r["target"])
    ):
        return
    # A candidate must include all changes in the measured ink rectangle plus
    # the antialias fringe. A second line or unrelated art stays protected.
    l, t, R, B = r["ink_box"]
    diff = np.any(dst != a, axis=2)
    if diff.sum() != diff[max(0, t - 2) : B + 2, max(0, l - 2) : R + 2].sum():
        return
    if r["mode"] in ("isolated_alpha", "letter_layer"):
        entry["candidate_class"] = "alpha_label"
    elif (
        r["mode"] in ("flat_panel", "row_fill", "contrast_label")
        and not r["alpha_changes"]
    ):
        entry["candidate_class"] = "panel_label"
    elif r["mode"] == "surface" and not r["alpha_changes"]:
        entry["candidate_class"] = "surface_label"


def check_states(items):
    # Similar button states are only comparable at the same source location.
    groups = {}
    for item in items:
        if len(item["rows"]) != 1 or "size" not in item:
            continue
        r = item["rows"][0]
        x, y, X, Y = r["box"]
        key = (*item["size"], r["text"], round((x + X) / 16), round((y + Y) / 16))
        groups.setdefault(key, []).append(item)
    for group in groups.values():
        if len(group) < 2 or not any("candidate_class" in i for i in group):
            continue
        labels = [i["rows"][0] for i in group]
        if (
            all("candidate_class" in i for i in group)
            and len({r.get("target") for r in labels}) == 1
            and np.ptp(np.array([r["draw_box"] for r in labels]), axis=0).max() <= 2
        ):
            continue
        for i in group:
            if i.pop("candidate_class", None):
                i["rows"][0]["reasons"].append("repeated_state_mismatch")


def disagreement_preview(a, rows, terms):
    """Try a preview, never a recommendation, for one clearly located label.

    A translation disagreement may be inspected visually. All other reasons
    (including polarity, identity, OCR and geometry) continue to block it.
    """
    from ui_text_layout import compose

    labels = [r for r in rows if re.search("[ぁ-んァ-ヺ一-鿿]", r["text"])]
    if len(labels) != 1:
        return None
    row = labels[0]
    if row.get("reasons") != ["translation_conflict"] or row.get("confidence", 0) < 0.90:
        return None
    valid = []
    pair = [row.get("target", ""), row.get("alternate_target", "")]
    for text in pair:
        if (text and text != row["text"] and text not in valid
                and re.fullmatch(r"[一-鿿0-9 ·・，、！？，（）…—\-]{1,48}", text)
                and re.search("[一-鿿]", text)
                and not terms.check(row["text"], text)["reasons"]):
            valid.append(text)
    for text in valid:
        index = next(i for i, r in enumerate(rows) if r is row)
        probe = list(rows)
        probe[index] = dict(row, target=text, reasons=[])
        rendered, updated = compose(a, probe)
        chosen = updated[index]
        if chosen["status"] != "draft" or np.array_equal(a, rendered):
            continue
        chosen.update(
            reasons=["translation_conflict"],
            alternate_target=pair[1] if text == pair[0] else pair[0],
            alternatives=[text] + [t for t in valid if t != text],
        )
        return rendered, updated
    return None


def execute(args):
    import texture_quality
    from ui_assets import _game_layout, iter_assets
    from ui_terms import Terms
    from ui_text_layout import compose

    src = args.source.resolve()
    out = args.output.resolve()
    if out.is_relative_to(src):
        raise ValueError("Choose a new directory outside the source")
    if not src.is_dir():
        raise ValueError("No input directory")
    out.mkdir(parents=True, exist_ok=False)
    (out / "images").mkdir()
    layout = _game_layout(src)
    actors = layout[1] / "Actors.json" if layout else None
    if actors and not actors.is_file():
        actors = None
    terms = Terms.from_files(
        glossary=args.glossary,
        source_data=args.actors or actors,
        target_data=args.target_actors,
    )
    if layout and getattr(args, "target_data", None):
        terms.add_game_labels(layout[1], args.target_data)
    prior = getattr(args, "resolved_ui", None)
    previous = json.loads(prior.read_text(encoding="utf8")) if prior else {}
    detector = None
    items = []
    words = {}
    seen = {}
    captions = {}
    for n, (rel, raw, error) in enumerate(iter_assets(src, args.scope)):
        print(n + 1, "scan", flush=True)
        entry = {"path": rel, "rows": []}
        items.append(entry)
        if error:
            entry["error"] = error
            continue
        entry["sha256"] = identifier(raw)
        decision = previous.get("resolved", {}).get(rel, {})
        if decision.get("sha256") == entry["sha256"] and decision.get("status") in {
            "kept",
            "applied",
        }:
            entry["resolved"] = decision["status"]
            continue
        try:
            with Image.open(io.BytesIO(raw)) as im:
                if im.width * im.height > 16_000_000 or getattr(
                    im, "is_animated", False
                ):
                    raise ValueError("超大贴图或多帧图，保留原件")
                a = np.array(im.convert("RGBA"))
            entry["size"] = [a.shape[1], a.shape[0]]
            if entry["sha256"] not in seen:
                if detector is None:
                    detector = Reader()
                seen[entry["sha256"]] = detector.read(a)
                texture_quality.check_readings(a, seen[entry["sha256"]], getattr(detector, "engine", None))
                texture_quality.contrast_hints(a, seen[entry["sha256"]], getattr(detector, "engine", None))
            rows = copy.deepcopy(seen[entry["sha256"]])
        except Exception as exc:  # noqa: BLE001 - isolate failures and return a nonzero job status
            entry["error"] = f"{type(exc).__name__}: {exc}"
            continue
        if not rows:
            continue
        entry["original"] = f"images/{n:05d}-source.png"
        (out / entry["original"]).write_bytes(raw)
        entry["rows"] = rows
        for r in rows:
            caption = bilingual_hint(rows, r)
            if caption:
                captions.setdefault(r["text"], set()).add(caption)
                r["context_caption"] = caption
            if not re.search("[ぁ-んァ-ヺ一-鿿]", r["text"]):
                r["reasons"].append("keep_original_language")
            quad = np.asarray(r["quad"])
            corners = np.roll(quad, -1, axis=0) - quad
            if np.any(
                np.minimum(abs(corners[:, 0]), abs(corners[:, 1]))
                > np.maximum(2, 0.12 * np.max(abs(corners), axis=1))
            ):
                r["reasons"].append("angle")
            if not r["reasons"]:
                words[r["text"]] = None
    if not items:
        raise ValueError("No PNGs or referenced assets to process")
    write_json(out / "scan.json", items)
    if not args.detect_only:
        # Exact, unambiguous labels only. Do not use substring matching or
        # let a past choice override a current glossary or protected name.
        remembered = previous.get("terms", {})
        for word in words:
            if word in terms.confirmed:
                words[word] = terms.confirmed[word]
            elif (
                word not in terms.evidence
                and word not in terms.candidates
                and word in remembered
            ):
                words[word] = remembered[word]
        missing = sorted(word for word, target in words.items() if not target)
        alternatives = {}
        if missing:
            with endpoint(args, out) as local:
                failures = 0
                for j, word in enumerate(missing, 1):
                    print(j, "translate", len(missing), flush=True)
                    if failures >= 3:
                        continue
                    context = [(s, t) for s, t in terms.confirmed.items() if s in word]
                    hints = captions.get(word, set())
                    caption = next(iter(hints)) if len(hints) == 1 else ""
                    try:
                        words[word] = translate(
                            local, args.alias, word, context=context, caption=caption
                        )
                        if words[word] != word:
                            alternatives[word] = translate(
                                local,
                                args.alias,
                                word,
                                verify=True,
                                context=context,
                                caption=caption,
                            )
                        failures = 0
                    except (OSError, RuntimeError, ValueError, KeyError, IndexError):
                        failures += 1
                        words[word] = None
        write_json(out / "second-readings.json", alternatives)
        write_json(out / "translations.json", words)
        for idx, entry in enumerate(items):
            if not entry["rows"]:
                continue
            for r in entry["rows"]:
                if r["reasons"]:
                    continue
                alt = alternatives.get(r["text"])
                if alt is not None:
                    r["alternate_target"] = alt
                check = terms.check(r["text"], words[r["text"]] or "", alternate=alt)
                r.update(target=check["target"], term_evidence=check["evidence"])
                if (
                    not r["term_evidence"]
                    and r["target"]
                    and r["target"] == remembered.get(r["text"])
                ):
                    r["term_evidence"] = [{"kind": "review_memory"}]
                r["reasons"].extend(check["reasons"])
                if not r["target"]:
                    r["reasons"].append("translation_unavailable")
                elif re.search("[ぁ-んァ-ヺ]", r["target"]):
                    r["reasons"].append("source_still_japanese")
            a = np.array(Image.open(out / entry["original"]).convert("RGBA"))
            try:
                dst, rows = compose(a, entry["rows"])
                entry["rows"] = rows
                if not np.array_equal(dst, a):
                    classify_preview(a, dst, entry, detector)
                elif suggestion := disagreement_preview(a, rows, terms):
                    dst, entry["rows"] = suggestion
                    entry["tentative"] = True
            except Exception as exc:  # noqa: BLE001 - isolate corrupt images and allow later previews
                entry["error"] = f"{type(exc).__name__}: {exc}"
                continue
            if not np.array_equal(dst, a):
                entry["draft"] = f"images/{idx:05d}-draft.png"
                Image.fromarray(dst).save(out / entry["draft"])
                entry["draft_sha256"] = identifier((out / entry["draft"]).read_bytes())
                entry["changes"] = int(np.any(a != dst, axis=2).sum())
        check_states(items)
    summary = {
        "quality": texture_quality.scan_summary(out, items),
        "total": len(items),
        "resolved": sum("resolved" in x for x in items),
        "with_candidates": sum(
            any(re.search("[ぁ-んァ-ヺ一-鿿]", r["text"]) for r in x["rows"])
            for x in items
        ),
        "errors": sum("error" in x for x in items),
        "draft_images": sum("draft" in x for x in items),
        "tentative": sum(bool(x.get("tentative")) for x in items),
        "candidate_classes": dict(
            Counter(x["candidate_class"] for x in items if "candidate_class" in x)
        ),
        "translation_errors": sum(
            "translation_unavailable" in r["reasons"] for x in items for r in x["rows"]
        ),
        "states": dict(
            Counter(r.get("status", "detected") for x in items for r in x["rows"])
        ),
    }
    write_index(out, items, summary)
    write_json(out / "report.json", {"summary": summary, "items": items})
    print(json.dumps(summary, ensure_ascii=False))
    return 2 if summary["errors"] else 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--scope", choices=("all", "events", "ui"), default="all")
    for name in (
        "glossary",
        "resolved-ui",
        "actors",
        "target-actors",
        "target-data",
        "server",
        "model",
    ):
        parser.add_argument("--" + name, type=Path)
    parser.add_argument("--alias", default="sakura-galtransl-7b-v3-7")
    parser.add_argument("--port", type=int)
    parser.add_argument("--detect-only", action="store_true")
    raise SystemExit(execute(parser.parse_args()))
