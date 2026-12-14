"""Isolated MIT runner for review or contextual first passes. Never edits the vendor."""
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


def main():
    sys.path.insert(0, str(Path.cwd()))
    from manga_translator.manga_translator import MangaTranslator
    contextual = bool(os.environ.get("LOCALAI_CONTEXT_REGIONS"))
    request = Path(os.environ["LOCALAI_CONTEXT_REGIONS" if contextual else "LOCALAI_REVIEW_REGIONS"])
    decisions = json.loads(request.read_text("utf8"))
    original = MangaTranslator._run_text_translation

    async def apply_regions(self, config, ctx):
        # Let MIT prepare target language, font direction and alignment first.
        regions = list(ctx.text_regions)
        translated = await original(self, config, ctx)
        if contextual:
            apply_context(translated, getattr(ctx.input, "filename", ""), decisions, request)
            return translated
        selected, matches = bind(regions, decisions)
        request.with_suffix(".matched.json").write_text(json.dumps(matches, ensure_ascii=False), "utf8")
        return selected

    MangaTranslator._run_text_translation = apply_regions
    runpy.run_module("manga_translator", run_name="__main__")


if __name__ == "__main__":
    main()
