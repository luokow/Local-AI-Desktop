"""Isolated MIT runner for review and automatic page rendering. Never edits the vendor."""
from __future__ import annotations

from collections import Counter
import hashlib
import json
import os
from pathlib import Path
import runpy
import sys


def _bbox(region):
    coords = [int(v) for line in region.lines for v in line.ravel()]
    return [min(coords[::2]), min(coords[1::2]), max(coords[::2]), max(coords[1::2])]


def _matches(a, b):
    if len(a) != 4 or len(b) != 4:
        return False
    return all(abs(x - y) <= 3 for x, y in zip(a, b))


def bind(regions, decisions):
    """Only bind a unique exact OCR string at practically the same detected coordinates."""
    candidates, render, receipt = [], [], []
    for edit in decisions:
        matches = [r for r in regions if r.text.strip() == edit["source"].strip()
                   and _matches(_bbox(r), edit["box"])]
        if len(matches) == 1:
            candidates.append((matches[0], edit))
    claims = Counter(id(r) for r, _ in candidates)
    identifiers = Counter(edit["id"] for edit in decisions)
    for region, edit in candidates:
        if claims[id(region)] != 1 or identifiers[edit["id"]] != 1:
            continue
        region.translation = edit["translation"]
        render.append(region)
        receipt.append({"id": edit["id"], "box": _bbox(region), "translation": region.translation})
    return render, receipt


def apply_context(regions, page, plan, request):
    """Retain every other region returned by MIT, including normal translations."""
    if not page or not Path(page).is_file():
        return
    digest = hashlib.sha256(Path(page).read_bytes()).hexdigest()
    edits = plan.get(digest)
    if not edits:
        return
    _, matches = bind(regions, edits)
    (request.parent / (digest + ".matched.json")).write_text(json.dumps(matches, ensure_ascii=False), "utf8")


def track_ocr(local):
    """Record successful detector skips in this sequential MIT worker only.

    MIT normally catches errors twice. A swallowed detector error emits the same
    skip event as a blank page. Propagate it out of the stage while retaining
    the outer per-file handler, so later pages are still processed.
    """
    original = local._translate_file
    progress = local._report_progress

    async def observe(self, state, finished=False):
        if finished and state in ("skip-no-regions","skip-no-text"):
            self._local_ai_skip = state
        return await progress(self, state, finished)

    async def process(self, path, dest, config, ctx):
        image = Path(path)
        receipt = Path(dest).parent / (image.stem + "_ocr-result.json")
        outer = self.ignore_errors
        self.ignore_errors = False
        self._local_ai_skip = None
        status = "failed"
        try:
            ok = await original(self, path, dest, config, ctx)
            if ok and Path(dest).is_file():
                status = self._local_ai_skip or "processed"
            return ok
        finally:
            self.ignore_errors = outer
            receipt.write_text(json.dumps({"state":status, "name":image.name,
                                           "sha256":hashlib.sha256(image.read_bytes()).hexdigest()}),"utf8")

    local._report_progress = observe
    local._translate_file = process


def confirmed_regions(regions, page, rules):
    """Exclude an unverified reading only at the corresponding position."""
    if not rules or not regions:
        return regions
    if not page:
        raise ValueError("无法对应待核文字和原图，已停止嵌字。")
    held = rules.get(Path(page).stem.casefold(), [])
    if not held:
        return regions
    from texture_quality import _norm, same_area
    return [r for r in regions if not any(
        _norm(r.text) in {_norm(key) for key in row["keys"]} and same_area(_bbox(r),row["box"])
        for row in held)]


def main():
    sys.path.insert(0, str(Path.cwd()))
    if sys.argv[1:2] == ["--track-ocr"]:
        sys.argv.pop(1)
        from manga_translator.mode.local import MangaTranslatorLocal
        track_ocr(MangaTranslatorLocal)
        runpy.run_module("manga_translator", run_name="__main__")
        return
    from manga_translator.manga_translator import MangaTranslator
    contextual = bool(os.environ.get("LOCALAI_CONTEXT_REGIONS"))
    explicit = bool(os.environ.get("LOCALAI_REVIEW_REGIONS"))
    dialogue = os.environ.get("LOCALAI_PAGE_DIALOGUE") == "1" and not explicit
    if dialogue:
        from manga_translator import rendering
        from manga_layout import install
        install(rendering)
    rules = os.environ.get("LOCALAI_HELD_REGIONS")
    held = json.loads(Path(rules).read_text("utf8")) if rules else {}
    if contextual or explicit:
        request = Path(os.environ["LOCALAI_CONTEXT_REGIONS" if contextual else "LOCALAI_REVIEW_REGIONS"])
        decisions = json.loads(request.read_text("utf8"))
    elif not held and not dialogue:
        raise ValueError("没有本次嵌字的区域记录。")
    original = MangaTranslator._run_text_translation

    async def apply_regions(self, config, ctx):
        # Let MIT prepare target language, font direction and alignment first.
        regions = list(ctx.text_regions)
        translated = await original(self, config, ctx)
        if not explicit:
            page = getattr(ctx.input, "filename", "")
            translated = confirmed_regions(translated, page, held)
            if contextual:
                apply_context(translated, page, decisions, request)
            return translated
        selected, matches = bind(regions, decisions)
        request.with_suffix(".matched.json").write_text(json.dumps(matches, ensure_ascii=False), "utf8")
        return selected

    if contextual or explicit or held:
        MangaTranslator._run_text_translation = apply_regions
    runpy.run_module("manga_translator", run_name="__main__")


if __name__ == "__main__":
    main()
