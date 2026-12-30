"""Per-page and per-balloon review with staged MIT previews and guarded output."""
from __future__ import annotations

import argparse
from collections import Counter
from dataclasses import dataclass
import io
import json
import os
from pathlib import Path
import re
import shutil
import sys
import tempfile

from PIL import Image, ImageChops

import bubble_recall_local as bubbles
import local_qwen
import texture_quality as texture
from image_regions import RegionMixin, overlaps, valid_box
import position_translation
from rm_text_review import _atomic_json, _read_json
import translation_memory as tm


REVIEW = "图片复核.json"
MANIFEST = "图片出图索引.json"


def read_blocks(text):
    """Only the latest OCR pass counts. One vertical bubble may occupy several lines."""
    section = re.split(r"(?m)^\[[^\r\n]+\]\s*$", text)[-1]
    rows = []
    parts = re.split(r"(?m)^--\s*(\d+)\s*--\s*$", section)
    blocks = list(zip(parts[1::2], parts[2::2]))
    if re.search(r"(?m)^text:", parts[0]):
        blocks.insert(0, (None, parts[0]))
    for index, (number, block) in enumerate(blocks, 1):
        source = re.search(r"(?ms)^text:[ \t]*(.+?)\r?\ntrans:", block)
        if not source or not source[1].strip():
            continue
        boxes = []
        for line in re.findall(r"(?m)^coords:\s*\[([^\]]+)\]", block):
            coords = re.sub(r"np\.(?:int|float)\d+\(([^)]+)\)", r"\1", line)
            box = bubbles._coords_to_box(bubbles._parse_coord_nums(coords))
            if box:
                boxes.append(box)
        row = {"number": int(number) if number else None, "source": source[1].strip(),
               "ocr_record": index}
        if boxes:
            row["box"] = [
                min(b[0] for b in boxes), min(b[1] for b in boxes),
                max(b[2] for b in boxes), max(b[3] for b in boxes)]
        rows.append(row)
    return _mark_uncertain_numbers(rows)


def _mark_uncertain_numbers(rows):
    """A record position distinguishes questionable IDs in the UI. It is never a replacement ID."""
    counts = Counter(r["number"] for r in rows)
    for row in rows:
        if row["number"] is not None and counts[row["number"]] == 1:
            row.pop("ocr_record", None)
    return rows


def _position(row):
    # Keep the v1 fingerprint stable. MIT's number may change when blocks are reordered.
    return {"source": row["source"], "box": row["box"]}


def read_boxes(text):
    return [_position(r) for r in read_blocks(text) if "box" in r]


def _page_blocks(work, page):
    unlocated = []
    for name in ("ocr_sidecars", "ocr_dump", "typeset_in", "ocr_retry_in"):
        sidecar = work / name / (page.stem + "_translations.txt")
        if sidecar.is_file():
            if name == "ocr_retry_in" and (sidecar.parent / page.name).is_file():
                if tm.file_revision(sidecar.parent / page.name) != tm.file_revision(page):
                    continue
            rows = read_blocks(_guard(work, sidecar).read_text("utf-8-sig"))
            if any("box" in r for r in rows):
                return rows
            if not unlocated:
                unlocated = rows
    if not unlocated:
        # Older jobs sometimes retain the transcription array but no MIT coordinates.
        for name in ("ocr_sidecars", "ocr_dump", "typeset_in"):
            sidecar = work / name / (page.stem + "_ocr.json")
            if not sidecar.is_file():
                continue
            try:
                raw = _read_json(_guard(work, sidecar), [])
            except json.JSONDecodeError:
                continue
            if isinstance(raw, list):
                unlocated = [{"number": r["id"] if type(r.get("id")) is int else None,
                              "source": r["text"].strip(), "ocr_record": order} for order, r in enumerate(raw, 1)
                             if isinstance(r,dict) and isinstance(r.get("text"),str) and r["text"].strip()]
                if unlocated:
                    return _mark_uncertain_numbers(unlocated)
    return unlocated


def _output_groups(work):
    result = {}
    for path in local_qwen.list_image_files(work / "out"):
        result.setdefault(path.stem.casefold(), []).append(path)
    return result


def _outputs(work):
    return {stem: paths[0] for stem, paths in _output_groups(work).items() if len(paths) == 1}


def _guard(work, path, *, write=False):
    if (not path.resolve().is_relative_to(work) or path.is_symlink() or path.parent.is_symlink()
            or getattr(path.parent, "is_junction", lambda: False)()
            or (write and path.is_file() and path.stat().st_nlink != 1)):
        raise ValueError("图片路径是链接或指向任务之外，已停止。")
    return path


def _hash_target(path):
    return tm.file_revision(path) if path else None


def _valid_album(work, state):
    if state and os.path.normcase(state.get("work", "")) != os.path.normcase(str(work.resolve())):
        raise ValueError("这份图片复核记录属于另一项任务，请从原任务打开。")


def album_images(work):
    """Legacy projects used in/ or src_rgb/ for the same originals."""
    for name in ("typeset_in", "in", "src_rgb"):
        paths = local_qwen.list_image_files(work / name)
        if paths:
            return paths
    return []


def protected_pages(work):
    """Never automatically erase a pending decision, accepted output or external edit."""
    state = _read_json(work / REVIEW, {})
    _valid_album(work, state)
    # A review baseline only says what was seen on first open. It does not
    # prove this program rendered the file or that no manual repair preceded it.
    manifest = _read_json(work / MANIFEST, {})
    observed = state.get("baseline", {})
    protected = set()
    groups = _output_groups(work)
    out = {stem: paths[0] for stem, paths in groups.items() if len(paths) == 1}
    active = {r["evidence"]["page"] for r in state.get("overrides", {}).values()}
    active.update(r["location"]["page"] for r in state.get("manual_regions", {}).values())
    for p in album_images(work):
        old, baseline = manifest.get(p.name), observed.get(p.name)
        target = out.get(p.stem.casefold())
        if len(groups.get(p.stem.casefold(), [])) > 1 or (target and not old):
            protected.add(p.name)
            continue
        if not old and not baseline and not active and not state.get("published"):
            continue
        identity = tm.file_revision(p)
        output = _hash_target(target)
        if identity in active or identity in state.get("published", {}):
            protected.add(p.name)
        elif any(record and (record.get("input") != identity or record.get("output") != output)
                 for record in (old, baseline)):
            protected.add(p.name)
    return protected


def initial_translation(work, fresh, *, confirmed_sources=()):
    """Plan per-position meanings and local hints for unique neighbouring dialogue."""
    if not local_qwen.list_image_files(work / "typeset_in"):
        return {}, {}, {}
    review = ImageReview(work)
    confirmed_sources = {str(source) for source in confirmed_sources}
    protected = protected_pages(work)
    counts = Counter(row["source"] for row in review.locations.values())
    by_page_ordinal = {(row["file"], row["ordinal"]): row for row in review.locations.values()}
    trusted = {}
    for row in review.locations.values():
        page = row["file"]
        if (page not in protected and not row["ambiguous"] and not row.get("ocr_record")
                and not review.pages[page]["unlocated"] and not local_qwen.is_short_vocal(row["source"])
                and not bubbles.skip_as_art(row["source"], row["box"])):
            trusted[page, row["ordinal"]] = row["source"]

    def continuation_pair(first, second):
        """Whether two OCR blocks are one sentence split around an art label."""
        head, tail = str(first["source"] or "").strip(), str(second["source"] or "").strip()
        if (not head or not tail or head.endswith(("。", "！", "？", "…", "!", "?"))
                or tail.startswith(("。", "！", "？", "…", "!", "?"))):
            return False
        left, top, right, bottom = first["box"]
        x1, y1, x2, y2 = second["box"]
        horizontal = max(0, min(right, x2) - max(left, x1))
        vertical = max(0, min(bottom, y2) - max(top, y1))
        same_column = horizontal >= min(right - left, x2 - x1) * .6
        same_row = vertical >= min(bottom - top, y2 - y1) * .6
        if not (same_column or same_row):
            return False
        # A grammatical continuation gives the geometry a textual check.  This
        # intentionally excludes a new sentence, a sound effect, or a label.
        return bool(re.match(r"(?:[がをにへとで]|[ぁ-んァ-ンー]*[でて]|[でま]す|[な]い)", tail))

    def adjacent_context(page, ordinal, direction):
        """Find the normal neighbour, or a safe sentence continuation over art."""
        neighbour = by_page_ordinal.get((page, ordinal + direction))
        if neighbour and (page, ordinal + direction) in trusted:
            return neighbour
        # Do not cross ordinary text, uncertain OCR, or more than two art labels.
        first = by_page_ordinal.get((page, ordinal))
        skipped = []
        for distance in range(1, 4):
            candidate = by_page_ordinal.get((page, ordinal + direction * distance))
            if candidate is None:
                break
            if (page, candidate["ordinal"]) in trusted:
                if skipped and first:
                    ordered = (first, candidate) if direction > 0 else (candidate, first)
                    if continuation_pair(*ordered):
                        return candidate
                break
            if not bubbles.skip_as_art(candidate["source"], candidate["box"]):
                break
            skipped.append(candidate)
        return None
    def unresolved_nearby(page, rows):
        """Keep uncertain recall candidates out of the same local dialogue only."""
        for candidate in review.pages[page]["extra"]:
            box = candidate.get("xyxy")
            if not (isinstance(box, list) and len(box) == 4
                    and all(isinstance(value, (int, float)) for value in box)):
                return True
            left, top, right, bottom = box
            if not left < right or not top < bottom:
                return True
            for other in rows:
                x1, y1, x2, y2 = other["box"]
                if max(left, x1) < min(right, x2) and max(top, y1) < min(bottom, y2):
                    # A duplicate reading of the exact same source at the exact
                    # dialogue position does not make its neighbours ambiguous.
                    if texture._norm(candidate.get("text")) == texture._norm(other["source"]):
                        continue
                    # A separately corroborated crop lets this source use a
                    # neighbouring sentence as context. The candidate itself
                    # remains visible to review and never becomes a new key.
                    if other["source"] in confirmed_sources:
                        continue
                    return True
        return False

    positions = []
    hints, pages = {}, {}
    for key, row in review.locations.items():
        src, page, i = row["source"], row["file"], row["ordinal"]
        if src not in fresh or (page, i) not in trusted:
            continue
        previous_row = adjacent_context(page, i, -1)
        following_row = adjacent_context(page, i, 1)
        previous = [previous_row["source"]] if previous_row else []
        following = [following_row["source"]] if following_row else []
        if counts[src] > 1:
            positions.append((src, key, {"speaker": "", "previous": previous, "following": following}))
        elif previous or following:
            # Keep persistent box identity unchanged. The reply between an offer
            # and its explanation may carry very little information on its own.
            if previous and previous_row["ordinal"] == i - 1 and (page, i - 2) in trusted:
                previous.insert(0, trusted[page, i - 2])
            nearby = [row]
            for neighbour in (previous_row, following_row):
                if neighbour:
                    nearby.append(neighbour)
            if not unresolved_nearby(page, nearby):
                hints[src] = {"speaker": "", "previous": previous, "following": following}
                pages[src] = page
    groups = position_translation.candidates(positions)
    if review.state.get("characters"):
        from character_memory import Book
        Book(review).initial(groups, fresh, trusted=trusted)
    return groups, hints, pages


def prepare_initial_context(work, groups, glossary):
    review = ImageReview(work)
    results = position_translation.initial(groups, review.translations, review.validate,
                                           phase="fill", glossary=glossary)
    if results:
        review.state.setdefault("initial_context", {}).update(results)
        for key in results:
            review.state.get("initial_matches", {}).pop(key, None)
        review.save()


def initial_plan(work, images):
    if not _read_json(work / REVIEW, {}).get("initial_context"):
        return {}
    review = ImageReview(work, readonly=True)
    selected = {tm.file_revision(p) for p in images}
    protected = protected_pages(work)
    plan = {}
    for key, row in review.locations.items():
        digest = row["location"]["page"]
        if (digest not in selected or row["file"] in protected or row["ambiguous"]
                or row.get("ocr_record") or review.pages[row["file"]]["unlocated"]):
            continue
        result = review.state["initial_context"].get(key, {})
        if (not result.get("translation") or result.get("base") != review.translations.get(row["source"])
                or local_qwen.payload_problem(row["source"],result["translation"])):
            continue
        plan.setdefault(digest, []).append({"id": key, "source": row["source"], "box": row["box"],
                                           "translation": result["translation"]})
    return plan


def record_outputs(work, pages, *, matches=None):
    index = _guard(work, work / MANIFEST, write=True)
    review_path = _guard(work, work / REVIEW, write=True)
    old = index.read_bytes() if index.is_file() else None
    fresh = json.loads(old.decode("utf-8-sig")) if old is not None else {}
    targets = _outputs(work)
    review_revision = tm.file_revision(review_path)
    state = _read_json(review_path, {})
    _valid_album(work, state)
    if state and matches is not None:
        state.setdefault("initial_matches", {}).update(matches)
    for p in pages:
        dest = targets.get(p.stem.casefold())
        if dest:
            fresh[p.name] = {"input": tm.file_revision(p), "output": tm.file_revision(dest)}
            if state:
                state.setdefault("baseline", {})[p.name] = fresh[p.name]
    if (index.read_bytes() if index.is_file() else None) != old:
        raise ValueError("出图索引已变化，请重新打开任务。")
    _atomic_json(index, fresh)
    try:
        if tm.file_revision(review_path) != review_revision:
            raise ValueError("复核记录已变化，请重新打开任务。")
        if state:
            _atomic_json(review_path, state)
    except Exception:
        if _read_json(index, None) == fresh:
            if old is None:
                index.unlink()
            else:
                _replace(index, old)
        raise


@dataclass
class Preview:
    name: str
    data: bytes
    revision: str
    original: str
    dest: str
    positions: list
    evidence: list
    copy_only: bool = False
    areas: dict | None = None


class ImageReview(RegionMixin, tm.WorkMemory):
    def __init__(self, work, *, readonly=False):
        self.readonly = readonly
        self.work = Path(work).resolve()
        self._preview_cache = None
        self.review_path = self.work / REVIEW
        self._revision = tm.file_revision(self.review_path)
        self.state = _read_json(self.review_path, {"version": 1, "work": str(self.work), "overrides": {},
                                                   "published": {}, "baseline": {}})
        _valid_album(self.work, self.state)
        self.translations = _read_json(self.work / "translations.json", {})
        if not isinstance(self.translations, dict):
            raise ValueError("图片译文表格式有误。")
        self._map_revision = tm.file_revision(self.work / "translations.json")
        self.pages, self.locations = {}, {}
        paths = album_images(self.work)
        if not paths:
            raise ValueError("找不到此任务的图片原件副本。")
        hashes = {p: tm.file_revision(_guard(self.work, p)) for p in paths}
        counts, stems = Counter(hashes.values()), Counter(p.stem.casefold() for p in paths)
        outputs = _output_groups(self.work)
        manifest = _read_json(self.work / MANIFEST, {})
        recall = _read_json(self.work / "bubble_recall.json", {})
        for p in paths:
            digest = hashes[p]
            targets = outputs.get(p.stem.casefold(), [])
            dest = targets[0] if len(targets) == 1 else None
            if dest:
                _guard(self.work, dest, write=True)
            with Image.open(p) as img:
                width, height = img.size
            entries = _page_blocks(self.work, p)
            ordered = self._ordered_boxes(entries, digest)
            boxes = [r for r in ordered if 0 <= r["box"][0] < r["box"][2] <= width
                     and 0 <= r["box"][1] < r["box"][3] <= height]
            unlocated = [{k: v for k, v in r.items() if k != "box"} for r in entries if r not in boxes]
            extra = [r for r in recall.get(p.stem, {}).get("regions", []) if not r.get("covered", False)]
            old = self.state["baseline"].get(p.name) or manifest.get(p.name)
            if not old:
                prior = [v for v in self.state["baseline"].values() if v["input"] == digest]
                old = prior[0] if len(prior) == 1 else {"input": digest, "output": _hash_target(dest)}
            self.state["baseline"][p.name] = old
            target_hash = _hash_target(dest)
            duplicate = counts[digest] > 1 or stems[p.stem.casefold()] > 1 or len(targets)>1
            problems = []
            legacy = bool(dest and not manifest.get(p.name))
            if legacy:
                problems.append("旧成品缺出图记录，已保护")
            if len(targets)>1:
                problems.append("同一页面有多个成品")
            elif not dest:
                problems.append("尚未出图")
            if old["input"] != digest:
                problems.append("原图已改变")
            if old["output"] != target_hash:
                problems.append("成品有外部修改")
            if not boxes:
                problems.append("无可定位文字")
            if unlocated:
                problems.append(f"缺少有效坐标 {len(unlocated)} 处")
            if extra:
                problems.append(f"补检待核 {len(extra)} 处")
            if duplicate:
                problems.append("存在相同页面或重名")
            self.pages[p.name] = {"path": p, "dest": dest, "hash": digest, "empty": not boxes, "extra": extra,
                                  "size": (width, height), "ambiguous": duplicate, "problems": problems, "legacy": legacy,
                                  "unlocated": unlocated, "ocr_hash": tm.fingerprint(entries)}
            texts = [r["source"] for r in boxes]
            for i, record in enumerate(boxes):
                loc = dict(_position(record), page=digest, before=texts[max(0, i-1):i], after=texts[i+1:i+2])
                key = tm.fingerprint(loc)
                if duplicate:
                    key = tm.fingerprint([key, p.name])
                if key in self.locations:
                    self.locations[key]["ambiguous"] = True
                    continue
                self.locations[key] = {"id": key, "file": p.name, "ordinal": i, "source": record["source"],
                                       "box_number": record["number"], "kind": "bubble", "speaker": None,
                                       "ocr_record": record.get("ocr_record"),
                                       "location": loc, "box": loc["box"],
                                       "before": loc["before"], "after": loc["after"], "ambiguous": duplicate}
        self._restore_regions()
        self.unmatched = {k: v for k, v in self.state["overrides"].items()
                          if k not in self.locations or self.locations[k]["ambiguous"]
                          or v.get("evidence") != self.locations[k]["location"]}
        if not readonly and (not self._revision or self.state.pop("_order_updated", False)):
            self.state.pop("_order_updated", None)
            self.save()

    def _ordered_boxes(self, blocks, digest):
        # A detector may enumerate the very same boxes in a different order.
        # Only restore the previous reading order for a unique, unchanged set.
        entries = [r for r in blocks if "box" in r]
        hashes = [tm.fingerprint(_position(e)) for e in entries]
        order = self.state.setdefault("reading_order", {})
        if digest not in order:
            order[digest] = hashes
            self.state["_order_updated"] = True
        earlier = order[digest]
        if sorted(hashes) == sorted(earlier) and len(set(hashes)) == len(hashes):
            indexed = dict(zip(hashes, entries))
            return [indexed[k] for k in earlier]
        return entries

    @staticmethod
    def _location_evidence(loc):
        return loc

    @staticmethod
    def validate(source, value):
        if not isinstance(value, str) or not value.strip():
            raise ValueError("译文不能为空。要保留原画，请点“保留原文”。")
        if "\x00" in value:
            raise ValueError("译文含有无效字符。")

    def check_current(self):
        super().check_current()
        if tm.file_revision(self.work / "translations.json") != self._map_revision:
            raise ValueError("图片译文表有变化，请重新打开复核。")

    def save(self):
        if self.readonly:
            raise ValueError("只读质检不能写入复核记录。")
        self.check_current()
        _atomic_json(self.review_path, self.state)
        self._revision = tm.file_revision(self.review_path)
        self._preview_cache = None

    def rows(self, *, problems_only=False):
        out = []
        for key, original in self.locations.items():
            src = original["source"]
            base = self.translations.get(src) or self.translations.get(local_qwen.repair_ocr_bang(src)) or ""
            if original.get("manual"):
                # A dictionary hit is a suggestion, not evidence that this place was typeset.
                base = ""
            edit = {} if key in self.unmatched else self.state["overrides"].get(key, {})
            first = self.state.get("initial_context", {}).get(key, {})
            if (edit or original["ambiguous"] or original.get("ocr_record") or first.get("base") != base
                    or not first or self.pages[original["file"]]["unlocated"]):
                first = {}
            match = self.state.get("initial_matches", {}).get(key)
            applied = bool(first.get("translation") and first["translation"] == match)
            shown = edit.get("translation", first["translation"] if applied else base)
            keep = edit.get("keep", False)
            problems = [] if keep or original["kind"] == "repair" else tm.warnings(src, shown)
            if first and not applied:
                problems.append(first.get("warning") or "语境初译尚未确认出图，位置待核")
            if original.get("ocr_record"):
                problems.append("原框号重复" if original["box_number"] is not None else "缺原框号")
            if original["ambiguous"]:
                problems.append("位置待确认")
            if not problems_only or problems or self.state.get("characters"):
                out.append(dict(original, translation=shown, global_translation=base, contextual=applied,
                                locked=bool(edit.get("locked")), pinned=bool(edit.get("pinned")),
                                note=edit.get("note", ""), warnings=problems,
                                style=edit.get("style") or original.get("region_style"),
                                status="kept" if keep else "needs_review" if problems else "translated"))
        if self.state.get("characters"):
            from character_memory import annotate
            annotate(self, out)
            if problems_only:
                return [row for row in out if row["warnings"]]
        return out

    def make_edit(self, row, text, *, note="", lock=True, keep=False):
        result = super().make_edit(row, text, note=note, lock=lock, keep=keep)
        if row.get("style") and not keep:
            result["style"] = row["style"].copy()
        return result

    def edit(self, key, translation, *, note="", keep=False):
        self.check_current()
        row = self._current_rows().get(key)
        if not row or row["ambiguous"] or row["kind"] == "repair" or key in self.unmatched:
            raise ValueError("请选择一个位置明确的文字框。修图区域可用“撤回此处”移除。")
        self.state["overrides"][key] = self.make_edit(row, row["source"] if keep else translation,
                                                     note=note, keep=keep)
        self.save()

    def keep_here(self, key):
        self.edit(key, "", keep=True)

    def retry(self, key):
        """Translate one selected bubble with local context. Return an unsaved candidate only."""
        import translate_direct
        self.check_current()
        row = self._current_rows().get(key)
        if not row or row["ambiguous"] or row["locked"] or row["status"] == "kept":
            raise ValueError("所选位置已保护或位置不明确，未发起重译。")
        url, secret, model = translate_direct.load_local()
        if not local_qwen.is_loopback_url(url):
            raise ValueError("本地重译仅允许本机端口。")
        context = {"speaker": "", "previous": row["before"], "following": row["after"]}
        if self.state.get("characters"):
            from character_memory import Book
            self.check_visual_input(row["file"])
            context = Book(self).context(key, context)
        managed = os.getenv("HANHUA_REVIEW_PREPARE") == "1"
        if managed:
            print(json.dumps({"type": "prepare_model"}), flush=True)
            if sys.stdin.readline().strip().lower() != "ready":
                raise RuntimeError("本地翻译模型尚未就绪或显卡正在使用。")
        try:
            answers = local_qwen.translate_chat(
                url, secret, model, [row["source"]], local_qwen.GAME_SYSTEM,
                glossary=os.getenv("HANHUA_GLOSSARY", ""), contexts=[context], temperature=0)
        finally:
            if managed:
                print(json.dumps({"type": "render_done"}), flush=True)
        self.check_current()
        if len(answers) != 1 or translate_direct._quality_reason(row["source"], answers[0]):
            raise ValueError("没有收到有效单句，已保留原有译文。")
        return answers[0]

    def revert(self, key):
        self.check_current()
        if key not in self.locations:
            raise ValueError("气泡位置已变化。")
        if self.locations[key].get("manual"):
            self._remove_region(key)
            return
        self.state["overrides"].pop(key, None)
        self.save()

    def pending(self, page):
        digest = self.pages[page]["hash"]
        current = {k: v["decision"] for k, v in self.state["overrides"].items()
                   if v["evidence"]["page"] == digest and k not in self.unmatched
                   and not (v.get("pinned") and not v.get("style") and not v["evidence"].get("manual")
                            and self.translations.get(v["source"]) == v["translation"])}
        return current != self.state["published"].get(digest, {})

    def check_visual_input(self, name):
        """Check a read-only page, including unlocated OCR rows and the detector's own labels."""
        self.check_current()
        page = self.pages[name]
        path = _guard(self.work, page["path"])
        if tm.file_revision(path) != page["hash"]:
            raise ValueError("原图已有变化，请重新打开复核。")
        recall = _read_json(self.work / "bubble_recall.json", {})
        extra = [r for r in recall.get(path.stem, {}).get("regions", []) if not r.get("covered", False)]
        if tm.fingerprint(_page_blocks(self.work, path)) != page["ocr_hash"] or extra != page["extra"]:
            raise ValueError("文字框、框号或补检结果有变化，请重新打开复核。")

    def _check_page(self, name):
        self.check_current()
        page = self.pages[name]
        baseline = self.state["baseline"][name]
        if (page["ambiguous"] or self._lost_on_page(page["hash"])
                or any(v["evidence"]["page"] == page["hash"] for v in self.unmatched.values())):
            raise ValueError("页面或气泡已变化，旧决定不能安全放回，已保留现有成品。")
        if page["dest"] is None:
            raise ValueError("该页还没有译图。")
        current = _output_groups(self.work).get(page["path"].stem.casefold(), [])
        if current != [page["dest"]]:
            raise ValueError("成品位置已变化或有多个同名成品，未覆盖。")
        _guard(self.work, page["dest"], write=True)
        if baseline["input"] != tm.file_revision(page["path"]) or page["hash"] != baseline["input"]:
            raise ValueError("原图已改变，请重新核对。")
        if baseline["output"] != tm.file_revision(page["dest"]):
            raise ValueError("译图有外部修改，未覆盖。请保留手改后再处理。")
        old_boxes = [_position(r) for r in self.locations.values() if r["file"] == name and not r.get("manual")]
        blocks = _page_blocks(self.work, page["path"])
        if any(r["file"] == name and (r.get("manual") or self.state["overrides"].get(k, {}).get("style"))
               for k,r in self.locations.items()):
            self.check_visual_input(name)
        if old_boxes != [_position(r) for r in self._ordered_boxes(blocks, page["hash"])
                         if valid_box(r["box"], page["size"])]:
            raise ValueError("气泡识别结果变动，未覆盖。")
        return page

    def _backup(self, page, output_hash=None):
        # Automatic typesetting can produce a new baseline after a full revert.
        digest = page["hash"]
        saved = self.state.get("backup_hashes", {}).get(digest)
        key = tm.fingerprint([digest, output_hash or saved])
        return _guard(self.work, self.work / "图片复核原版" / (key + ".original"), write=True)

    def preview(self, name):
        page = self._check_page(name)
        revision = self._revision
        target = page["dest"]
        digest = page["hash"]
        baseline = self.state["baseline"][name]
        base = target
        copy_only = _jpeg_output(target)
        if digest in self.state["published"]:
            expected = self.state.get("backup_hashes", {}).get(digest)
            base = self._backup(page)
            if not base.is_file():
                raise ValueError("找不到最初的译图备份，已停止。")
            if tm.file_revision(base) != expected:
                raise ValueError("备份有外部修改，已停止。")
        cached = self._preview_cache
        if (cached and cached.name == name and cached.revision == revision and cached.original == digest
                and cached.dest == baseline["output"] and cached.copy_only == copy_only):
            return cached
        rows = [r for r in self.rows() if r["file"] == name]
        edits = [r for r in rows if r["id"] in self.state["overrides"]
                 and not (r.get("pinned") and not _precise(r) and r["translation"] == r["global_translation"])]
        published = self.state["published"].get(digest, {})
        unchanged = {r["id"] for r in edits
                     if published.get(r["id"]) == self.state["overrides"][r["id"]]["decision"]}
        fresh = [r for r in edits if r["id"] not in unchanged and r["status"] != "kept"]
        render = [r for r in fresh if not _precise(r) and r["translation"] != r["global_translation"]]
        manual = [r for r in fresh if _precise(r)]
        matches, areas = [], {}
        with tempfile.TemporaryDirectory(dir=self.work, prefix=".preview-") as tmp:
            tmp = Path(tmp)
            rendered = exact = None
            if render:
                rendered, matches = self._render(tmp, page, render)
            if manual:
                exact, evidence = self._render_regions(tmp, base, manual)
                matches.extend(evidence)
            if edits or copy_only:
                data = _compose(tmp, page, base, rows, edits, rendered, as_png=copy_only,
                                exact=exact, unchanged=unchanged, areas=areas,
                                previous=self.state.get("published_areas", {}).get(digest, {}))
            else:
                data = base.read_bytes()
        # A successful MIT process/receipt is not enough: it can return old translated
        # pixels. Compare the exported preview with the actual current translated image,
        # never with the Japanese source image.
        if render:
            _require_target_box_changes(target, data, render)
        self._check_page(name)
        if revision != self._revision:
            raise ValueError("重绘期间有新决定，请再次预览。")
        preview = Preview(name, data, revision, digest, baseline["output"], [r["id"] for r in edits],
                          matches, copy_only, areas)
        self._preview_cache = preview
        return preview

    def _render(self, tmp, page, render):
        import typeset_ocr_local as typeset
        src, dest = tmp / "typeset_in", tmp / "out"
        src.mkdir()
        shutil.copy2(page["path"], src / page["path"].name)
        request = tmp / "regions.json"
        _atomic_json(request, [{k: r[k] for k in ("id", "source", "translation", "box")} for r in render])
        managed = os.environ.get("HANHUA_REVIEW_PREPARE") == "1"
        if managed:
            print(json.dumps({"type": "prepare_mit"}), flush=True)
            if sys.stdin.readline().strip().lower() != "ready":
                raise RuntimeError("显卡正在处理其他任务，原有成品已保留。")
        try:
            rc = typeset.run_mit_folder(tmp, src, dest, trans=self.work / "translations.json", review_regions=request)
        finally:
            if managed:
                print(json.dumps({"type": "render_done"}), flush=True)
        images = local_qwen.list_image_files(dest)
        if rc or len(images) != 1:
            raise RuntimeError("嵌字工具未能生成预览，请检查工具路径或显卡占用。")
        matches = _read_json(request.with_suffix(".matched.json"), [])
        if {r["id"]: r["translation"] for r in render} != {r["id"]: r["translation"] for r in matches}:
            raise ValueError("重新识别时文字或位置没有唯一匹配，未覆盖原有译图。")
        return images[0], matches

    def commit_preview(self, preview):
        if self.readonly:
            raise ValueError("只读质检不能改动成品。")
        page = self._check_page(preview.name)
        target, digest = page["dest"], page["hash"]
        if (preview.revision != self._revision or digest != preview.original
                or tm.file_revision(target) != preview.dest):
            raise ValueError("预览已过期，请重新预览。")
        if _jpeg_output(target):
            if not preview.copy_only or not preview.data.startswith(b"\x89PNG\r\n\x1a\n"):
                raise ValueError("JPEG 成品只能另存 PNG，请重新预览。")
            return _export_png(self.work, target, preview.data)
        if preview.copy_only:
            raise ValueError("预览格式已变化，请重新预览。")
        if digest not in self.state["published"] and preview.positions:
            backup = self._backup(page, preview.dest)
            backup.parent.mkdir(exist_ok=True)
            if not backup.exists():
                _replace(backup, target.read_bytes())
            if tm.file_revision(backup) != preview.dest:
                raise ValueError("原译图备份与当前输出不符，未覆盖。")
            self.state.setdefault("backup_hashes", {})[digest] = preview.dest
        prior = target.read_bytes()
        self._check_page(preview.name)
        _replace(target, preview.data)
        try:
            if preview.positions:
                self.state["published"][digest] = {k: self.state["overrides"][k]["decision"] for k in preview.positions}
                self.state.setdefault("published_areas", {})[digest] = preview.areas or {}
            else:
                self.state["published"].pop(digest, None)
                self.state.get("published_areas", {}).pop(digest, None)
            self.state["baseline"][preview.name]["output"] = tm.file_revision(target)
            self.save()
        except Exception:
            _replace(target, prior)
            raise
        if os.environ.get("HANHUA_REVIEW_PREPARE") == "1":
            print(json.dumps({"type": "image_saved"}), flush=True)
        return target


def _replace(path, data):
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
        tmp = Path(f.name)
        f.write(data)
        f.flush()
        os.fsync(f.fileno())
    try:
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def _jpeg_output(target):
    with Image.open(target) as image:
        return image.format == "JPEG" or target.suffix.lower() in {".jpg", ".jpeg"}


def _export_png(work, target, data):
    """Save reviewed JPEG pixels separately. Never publish over a lossy original or earlier export."""
    folder = _guard(work, work / "复核导出")
    folder.mkdir(exist_ok=True)
    for number in range(1, 10001):
        suffix = "" if number == 1 else f"-{number}"
        path = _guard(work, folder / f"{target.stem}{suffix}.png", write=True)
        try:
            stream = path.open("xb")
        except FileExistsError:
            if path.is_file() and path.stat().st_size == len(data) and path.read_bytes() == data:
                return path
            continue
        try:
            with stream:
                stream.write(data)
                stream.flush()
                os.fsync(stream.fileno())
        except OSError:
            path.unlink(missing_ok=True)
            raise
        return path
    raise ValueError("同名导出已过多，请整理复核导出目录。")


def _precise(row):
    return bool(row.get("manual") or row.get("style"))


def _require_target_box_changes(existing, preview_data, rows):
    """Refuse a claimed MIT rewrite when its requested box did not materially change."""
    with Image.open(existing) as before, Image.open(io.BytesIO(preview_data)) as after:
        if before.size != after.size:
            raise ValueError("预览尺寸已变化，未导出。")
        before = before.convert("RGBA")
        after = after.convert("RGBA")
        for row in rows:
            box = tuple(row["box"])
            delta = ImageChops.difference(before.crop(box).convert("RGBa"), after.crop(box).convert("RGBa"))
            # A single antialias/noise pixel does not prove that the requested text was
            # repainted. Text ink must affect several pixels inside its own OCR box.
            # Count distinct visible pixels, discounting small JPEG rounding differences.
            red, green, blue, alpha = delta.split()
            peak = ImageChops.lighter(ImageChops.lighter(red,green),ImageChops.lighter(blue,alpha))
            changed = sum(peak.histogram()[8:])
            if changed < 4:
                raise ValueError("本次改译没有写入目标框；MIT 预览保留了旧像素或只有邻近噪点。请改用手动精确重排。")


def _compose(tmp, page, base, rows, edits, rendered, *, as_png=False, exact=None, unchanged=(),
             areas=None, previous=None):
    """Composite only pixels from the MIT render or original artwork, never draw text here."""
    import crop_mit_local as crop
    with Image.open(base) as image, Image.open(page["path"]) as source:
        fmt = "PNG" if as_png else image.format
        if fmt not in {"PNG", "WEBP", "BMP"}:
            raise ValueError("当前只支持无损重绘 PNG、WebP 和 BMP 成品。")
        mode = "RGBA" if "A" in image.getbands() or "transparency" in image.info else "RGB"
        out, art = image.convert(mode), source.convert(mode)
    if out.size != art.size:
        raise ValueError("原图与成品尺寸不同。")
    def load(path):
        if not path:
            return None
        with Image.open(path) as image:
            if image.size != out.size:
                raise ValueError("重绘尺寸已改变。")
            return image.convert(mode)

    result, patches = load(rendered), load(exact)
    current = load(page["dest"]) if unchanged else None
    boxes = [r["box"] for r in rows]
    detector_boxes = [r["box"] for r in rows if not r.get("manual")]
    previous = previous or {}
    protected = []
    # Work from the original output. Reuse the whole previously approved ink, including
    # strokes beyond the detected bounds. New neighbours must not trim these strokes.
    for row in sorted(edits, key=lambda r: r["id"] not in unchanged):
        key, box = row["id"], row["box"]
        precise = _precise(row)
        if not precise and row["status"] != "kept" and row["translation"] == row["global_translation"]:
            continue
        if any(other["id"] != key and overlaps(other["box"], box) for other in rows):
            raise ValueError("相邻气泡重叠，已保留原有译图。")
        if key in unchanged:
            replacement = current
            if key in previous:
                region = previous[key]
                if region is None:
                    if areas is not None:
                        areas[key] = None
                    continue
                if not valid_box(region, out.size):
                    raise ValueError("原有改图范围已变化，未覆盖。")
            else:
                # An older job had no manual rectangles. Reconstruct its original padding.
                region = box if precise else crop.padded_box_away_from_neighbors(box, detector_boxes, *out.size, pad=26)
        else:
            if any(overlaps(zone, box) for zone in protected):
                raise ValueError("选区碰到了先前确认的笔画，请缩小范围。")
            replacement = art if row["status"] == "kept" else patches if precise else result
            region = box if precise else crop.padded_box_away_from_neighbors(box, boxes+protected, *out.size, pad=26)
        patch = replacement.crop(region)
        if replacement is result and ImageChops.difference(patch.convert("RGB"), art.crop(region).convert("RGB")).getbbox() is None:
            raise ValueError("嵌字没有改变所选区域，已保留原译图。")
        changed = ImageChops.difference(patch, out.crop(region)).getbbox(alpha_only=False)
        extent = None
        if changed:
            extent = [region[0]+changed[0], region[1]+changed[1], region[0]+changed[2], region[1]+changed[3]]
            out.paste(patch.crop(changed), extent)
            if key in unchanged:
                protected.append(extent)
        if areas is not None:
            areas[key] = extent
    path = tmp / "preview.image"
    out.save(path, format=fmt, lossless=True, exact=True)
    return path.read_bytes()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--work", required=True)
    # Local AI's result preview may name a concrete rendered page.  Keep the
    # review window's own click-to-edit workflow, but arrive on that page so a
    # user does not have to rediscover the bubble in a multi-page album.
    parser.add_argument("--focus-page")
    parser.add_argument("--focus-id")
    parser.add_argument("--locations-json", action="store_true",
                        help="emit reviewable bubble locations for a host preview, then exit")
    args = parser.parse_args()
    import tkinter as tk
    from image_text_window import ImageWindow
    state = ImageReview(Path(args.work), readonly=args.locations_json)
    if args.locations_json:
        # This is deliberately read-only.  The host needs the stable review id,
        # page and box so a click can reach the existing per-bubble editor.  A
        # review warning and an unrendered manual edit are separate facts: do
        # not call either one an OCR-confidence result.
        locations = []
        for row in state.rows():
            edit = state.state.get("overrides", {}).get(row["id"], {})
            digest = state.pages[row["file"]]["hash"]
            unpublished = bool(edit) and state.state.get("published", {}).get(digest, {}).get(row["id"]) != edit.get("decision")
            needs_review = row["status"] == "needs_review"
            locations.append({"id": row["id"], "file": row["file"], "box": row["box"],
                              "source": row["source"], "translation": row["translation"],
                              "ordinal": row.get("box_number") or 0,
                              "review_state": "needs_review" if needs_review else "unpublished_edit" if unpublished else "reviewable",
                              "needs_review": needs_review, "unpublished_edit": unpublished})
        print(json.dumps(locations, ensure_ascii=False))
        return
    root = tk.Tk()
    ImageWindow(root, state, focus_page=args.focus_page, focus_id=args.focus_id)
    root.mainloop()


if __name__ == "__main__":
    main()
