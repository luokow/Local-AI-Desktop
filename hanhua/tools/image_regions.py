"""Manual corrections belong to one image, outside the detector's stable reading order."""
from __future__ import annotations

from copy import deepcopy
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from types import SimpleNamespace
from uuid import uuid4

from PIL import Image

import translation_memory as tm


FONTS = {"yahei": "微软雅黑", "song": "宋体", "hei": "黑体", "kai": "楷体"}
DIRECTIONS = {"auto": "随框方向", "horizontal": "横排", "vertical": "竖排"}
MASKS = {"auto": "按字迹", "light": "浅色字", "dark": "深色字", "box": "整框擦除"}
ALIGNS = {"left": "靠前", "center": "居中", "right": "靠后"}
DEFAULT = {"font": "yahei", "size": 0, "ink": "auto", "outline": "auto",
           "direction": "auto", "align": "center", "mask": "auto"}


def style_values(values):
    if not isinstance(values, dict) or set(values) - DEFAULT.keys():
        raise ValueError("样式内容有误，请重新选择。")
    result = {**DEFAULT, **values}
    for field, options in (("font", FONTS), ("direction", DIRECTIONS), ("align", ALIGNS), ("mask", MASKS)):
        if not isinstance(result[field], str) or result[field] not in options:
            raise ValueError("字体或排版方向无效。")
    size = result["size"]
    if type(size) is not int or (size != 0 and not 8 <= size <= 256):
        raise ValueError("字号请填 8 至 256 像素，填 0 自动适应。")
    for k in ("ink", "outline"):
        if result[k]=="auto":
            continue
        if not isinstance(result[k], str) or not re.fullmatch("#[0-9a-fA-F]{6}", result[k]):
            raise ValueError("文字和描边颜色应为六位色值。")
        result[k] = result[k].lower()
    if result["ink"] == result["outline"] != "auto":
        raise ValueError("文字和描边需要不同颜色。")
    return result


def valid_box(box, size):
    return (isinstance(box, (list, tuple)) and len(box) == 4 and all(type(x) is int for x in box)
            and 0 <= box[0] < box[2] <= size[0] and 0 <= box[1] < box[3] <= size[1])


def overlaps(a, b):
    return max(a[0], b[0]) < min(a[2], b[2]) and max(a[1], b[1]) < min(a[3], b[3])


def _options(page):
    # Keep two identical utterances independent even in old OCR dumps with duplicate IDs.
    seen = {}
    for kind in ("unlocated", "extra"):
        for index, item in enumerate(page[kind], 1):
            identity = tm.fingerprint([kind, item])
            seen[identity] = seen.get(identity, 0) + 1
            ref = tm.fingerprint([page["hash"], identity, seen[identity]])
            box = item.get("xyxy")
            yield {"kind": kind, "index": index, "ref": ref, "raw": item,
                   "source": str(item.get("source") or item.get("text") or ""),
                   "box": list(box) if valid_box(box, page["size"]) else None}


def _make_row(key, name, record):
    evidence = record["location"]
    action = evidence["action"]
    return dict(id=key, file=name, ordinal=-record["serial"], source=evidence["source"],
                box_number=f"手{record['serial']}", kind="bubble" if action == "translate" else "repair",
                speaker=None, location=evidence, box=evidence["box"], before=[], after=[],
                ambiguous=False, manual=True, action_type=action, reference=record.get("ref"),
                ocr_record=None, region_style=record.get("style"))


class RegionMixin:
    def _restore_regions(self):
        by_hash = {v["hash"]: n for n, v in self.pages.items() if not v["ambiguous"]}
        self.lost_regions = set()
        for key, record in self.state.get("manual_regions", {}).items():
            loc = record["location"]
            name = by_hash.get(loc["page"])
            if (not name or tm.fingerprint(loc) != key or loc.get("action") not in {"translate", "clean", "restore"}
                    or not valid_box(loc["box"], self.pages[name]["size"])
                    or self._overlap(name, loc["box"])):
                self.lost_regions.add(key)
                continue
            self.locations[key] = _make_row(key, name, record)
        for name in self.pages:
            self._refresh_regions(name)

    def _overlap(self, name, box, ignore=None):
        return any(r["file"] == name and k != ignore and overlaps(r["box"], box)
                   for k, r in self.locations.items())

    def old_translation(self, source):
        """Retrieving an old table value must not confirm this placement or add it to memory."""
        import local_qwen
        self.check_current()
        text = source.strip()
        for item in (text, local_qwen.repair_ocr_bang(text)):
            value = self.translations.get(item)
            if isinstance(value, str) and value.strip() and value.strip() != text:
                return value
        return ""

    def region_options(self, name):
        resolved = {r.get("reference") for r in self.locations.values() if r["file"] == name}
        return [opt for opt in _options(self.pages[name]) if opt["ref"] not in resolved]

    def _refresh_regions(self, name):
        page = self.pages[name]
        options = self.region_options(name)
        problems = [s for s in page["problems"] if not s.startswith(
            ("无可定位文字", "缺少有效坐标", "补检待核", "手动区域待核"))]
        page["empty"] = not any(r["file"] == name for r in self.locations.values())
        if page["empty"]:
            problems.append("无可定位文字")
        for kind, title in (("unlocated", "缺少有效坐标"), ("extra", "补检待核")):
            remaining = [o["raw"] for o in options if o["kind"] == kind]
            page["pending_" + kind] = remaining
            if remaining:
                problems.append(f"{title} {len(remaining)} 处")
        if self._lost_on_page(page["hash"]):
            problems.append("手动区域待核")
        page["problems"] = problems

    def _lost_on_page(self, digest):
        return any(self.state["manual_regions"][k]["location"]["page"] == digest for k in self.lost_regions)

    def read_comic(self, name, box, reader, *, checkpoint=lambda: None):
        self.check_visual_input(name)
        page = self.pages[name]
        if not valid_box(box, page["size"]):
            raise ValueError("请在图内框一处漫画文字。")
        with Image.open(page["path"]) as image:
            selection = image.crop(box)
        result = reader.read(selection, checkpoint)
        checkpoint()
        self.check_visual_input(name)
        return result

    def detect_regions(self, name, box=None, *, checkpoint=lambda: None, detector=None):
        """On-demand, offline OCR. These are suggestions, never decisions or edits."""
        from vision_ocr import _detect
        from manga_detail import keep_candidate, PageReader
        if detector is None and box is None:
            with PageReader() as reader:
                return self.detect_regions(name, checkpoint=checkpoint, detector=reader)
        self.check_visual_input(name)
        page = self.pages[name]
        if box is not None and not valid_box(box, page["size"]):
            raise ValueError("请在图内选择识字范围。")
        with Image.open(page["path"]) as src:
            image = src.crop(box) if box else src.copy()
        x, y = box[:2] if box else (0, 0)
        found = []
        existing = [r for r in self.locations.values() if r["file"] == name] if box is None else []
        for hit in (detector or _detect)(SimpleNamespace(checkpoint=checkpoint), image):
            raw = hit.get("box")
            if not valid_box(raw, image.size):
                continue
            area = [raw[0]+x, raw[1]+y, raw[2]+x, raw[3]+y]
            hit = dict(hit, box=area)
            if not keep_candidate(hit, existing):
                continue
            found.append({"box": area, "source": str(hit.get("text") or "").strip(), "kind": "ocr",
                          "ref": None, "index": len(found)+1, "confidence": hit.get("confidence"),
                          "recheck": hit.get("recheck",""), "reasons": hit.get("reasons",[]),
                          "local_reading": hit.get("local_reading",""), "contrast_reading":hit.get("contrast_reading","")})
        checkpoint()
        self.check_visual_input(name)
        return found

    def _store_regions(self, **changes):
        # Do not leave a phantom position in this window after a stale/failed save.
        previous = self.state
        self.state = {**previous, **changes}
        try:
            self.save()
        except Exception:
            self.state = previous
            raise

    def add_region(self, name, box, source, translation="", *, style=None, reference=None,
                   action="translate", replacing=None):
        if name not in self.pages:
            raise ValueError("请先选择页面。")
        page = self._check_page(name)
        self.check_visual_input(name)
        if action not in ("translate", "restore", "clean"):
            raise ValueError("请选择补文字、只擦字或恢复原画。")
        if not valid_box(box, page["size"]):
            raise ValueError("请在原图内部拖出一个有效范围。")
        if not isinstance(source, str) or not isinstance(translation, str) or "\x00" in source:
            raise ValueError("原文或译文无效。")
        if action == "translate" and not source.strip():
            raise ValueError("请填写或识别框内原文。")
        if action != "translate" and (reference or translation.strip() or (style and action != "clean")):
            raise ValueError("局部修图不能同时确认译文。")
        region_style = style_values(style) if style is not None else None
        prior = self.locations.get(replacing)
        prior_edit = self.state["overrides"].get(replacing, {})
        if replacing and (not prior or not prior.get("manual") or prior["file"] != name
                          or prior_edit.get("pinned") or (prior_edit.get("keep") and prior["kind"]=="bubble")):
            raise ValueError("原来的手动框已变化或受到保护。")
        if self._overlap(name, box, replacing):
            raise ValueError("选区与已有文字框重叠，请缩小范围或选中原框修改。")
        if reference is not None and reference not in {o["ref"] for o in self.region_options(name)}:
            if not prior or prior.get("reference") != reference:
                raise ValueError("候选已变化或已补过，请重新选择。")
        text = source.strip() if action == "translate" else {"restore": "恢复原画", "clean": "局部擦字"}[action]
        loc = {"source": text, "page": page["hash"], "box": list(box), "action": action, "manual": True}
        key = tm.fingerprint(loc)
        manual = self.state.get("manual_regions", {}).copy()
        edits = self.state["overrides"].copy()
        serial = max((v["serial"] for v in manual.values()), default=0)+1
        if prior:
            serial = manual.pop(replacing)["serial"]
            edits.pop(replacing, None)
        manual[key] = {"location": loc, "serial": serial, "ref": reference, "style": region_style}
        row = _make_row(key, name, manual[key])
        if translation.strip() or action != "translate":
            edit = self.make_edit(dict(row, translation=""), translation.strip() or text, keep=action=="restore")
            if prior_edit and prior_edit.get("source") == text and prior_edit.get("translation") == edit["translation"]:
                for field in ("note", "remember", "locked", "inherited_from"):
                    if field in prior_edit:
                        edit[field] = prior_edit[field]
            if action != "translate":
                edit["remember"] = False
            edits[key] = edit
        self._store_regions(manual_regions=manual, overrides=edits)
        if prior:
            self.locations.pop(replacing)
        self.locations[key] = row
        self._refresh_regions(name)
        return key

    def _remove_region(self, key):
        manual = self.state["manual_regions"].copy()
        edits = self.state["overrides"].copy()
        manual.pop(key)
        edits.pop(key, None)
        self._store_regions(manual_regions=manual, overrides=edits)
        self._refresh_regions(self.locations.pop(key)["file"])

    def save_style(self, name, style, *, replace=False):
        self.check_current()
        name = name.strip()
        if not name or len(name)>32 or any(ord(c)<32 for c in name):
            raise ValueError("样式名请用 1 至 32 个字。")
        presets = self.state.get("style_presets", {}).copy()
        if name in presets and not replace:
            raise ValueError("已有同名样式，请换个名字。")
        presets[name] = style_values(style)
        self._store_regions(style_presets=presets)

    def remove_style(self, name):
        self.check_current()
        presets = self.state.get("style_presets", {}).copy()
        if name not in presets:
            raise ValueError("找不到这份样式。")
        del presets[name]
        self._store_regions(style_presets=presets)

    def style_block(self, row, *, individual=False):
        if not row or row["id"] in self.unmatched or row["ambiguous"] or row.get("ocr_record"):
            return "位置待核"
        if row["kind"] != "bubble" or row["status"] == "kept" or row.get("pinned"):
            return "保留或修图"
        if row["locked"] and not individual:
            return "已锁定"
        if not row["translation"].strip():
            return "待翻译"
        if self._overlap(row["file"], row["box"], row["id"]):
            return "邻框重叠"
        return ""

    def apply_style(self, selected, style, *, individual=False):
        self.check_current()
        values = style_values(style)
        keys = list(dict.fromkeys(selected))
        if not keys or (individual and len(keys) != 1):
            raise ValueError("请明确选择要调整的文字框。")
        rows = self._current_rows()
        pages = set()
        for key in keys:
            reason = self.style_block(rows.get(key), individual=individual)
            if reason:
                raise ValueError(f"所选位置中有{reason}的文字框，本次未修改。")
            pages.add(rows[key]["file"])
        for name in pages:
            self._check_page(name)
            self.check_visual_input(name)
        edits = self.state["overrides"].copy()
        before, after = {}, {}
        for key in keys:
            current = rows[key]
            if current.get("style") == values:
                continue
            before[key] = deepcopy(edits.get(key))
            if key in edits:
                edit = {**edits[key], "decision": uuid4().hex}
            else:
                edit = self.make_edit(current, current["translation"], lock=False)
                edit.update(remember=False, style_only=True)
            edits[key] = {**edit, "style": values.copy()}
            after[key] = deepcopy(edits[key])
        if not after:
            raise ValueError("所选文字已使用这份样式。")
        self._store_regions(overrides=edits, last_style={"before": before, "after": after})
        return len(after)

    def undo_style(self):
        self.check_current()
        batch = self.state.get("last_style")
        if not batch:
            raise ValueError("没有可撤回的样式。")
        edits = self.state["overrides"].copy()
        for key, item in batch["after"].items():
            if key in self.unmatched or key not in self.locations or edits.get(key) != item:
                raise ValueError("文字框又被编辑过，为保护新修改，未撤回。")
        for key, item in batch["before"].items():
            if item is None:
                edits.pop(key, None)
            else:
                edits[key] = item
        self._store_regions(overrides=edits, last_style=None)
        return len(batch["before"])

    def _render_regions(self, tmp, base, rows):
        from typeset_ocr_local import mit_paths
        root, python, _ = mit_paths()
        if not python.is_file() or not (root/"models/inpainting/lama_large_512px.ckpt").is_file():
            raise ValueError("缺少本机嵌字环境或 LaMa 权重，未下载、未写入。")
        request = tmp / "manual.json"
        data = [{"id": r["id"], "translation": r["translation"], "box": r["box"],
                 "style": style_values(r.get("style") or {}), "action": r.get("action_type", "translate")}
                for r in rows]
        request.write_text(json.dumps({"base": str(base), "rows": data}, ensure_ascii=False), "utf8")
        command = [str(python), "-B", "-s", "-X", "utf8", str(Path(__file__).with_name("region_render.py")), str(request)]
        env = dict(os.environ, HF_HUB_OFFLINE="1", HF_HUB_DISABLE_TELEMETRY="1", TRANSFORMERS_OFFLINE="1",
                   PYTHONDONTWRITEBYTECODE="1", PIP_NO_INDEX="1", PYTHONUTF8="1")
        managed = os.environ.get("HANHUA_REVIEW_PREPARE") == "1"
        if managed:
            print(json.dumps({"type": "prepare_mit"}), flush=True)
            if sys.stdin.readline().strip().lower() != "ready":
                raise RuntimeError("显卡正在处理其他任务，原有成品已保留。")
        try:
            result = subprocess.run(command, cwd=root, env=env, capture_output=True, timeout=300,
                                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        except subprocess.TimeoutExpired as exc:
            raise RuntimeError("本机局部修图超时，未改成品。请减少本页选区后再试。") from exc
        finally:
            if managed:
                print(json.dumps({"type": "render_done"}), flush=True)
        output, reply = tmp/"manual.png", tmp/"manual.result.json"
        info = json.loads(reply.read_text("utf8")) if reply.is_file() else {}
        if result.returncode or not output.is_file():
            raise RuntimeError(info.get("error") or "本机局部修图未完成，请检查嵌字工具和显存。")
        matches = info.get("matches", [])
        if data != [m.get("request") for m in matches] or tm.file_revision(output) != info.get("sha256"):
            raise ValueError("局部修图的文字或位置与请求不符。")
        return output, matches
