"""Optional offline readers. Only use on new, unresolved comic regions."""
from __future__ import annotations

import os
from types import SimpleNamespace

from vision_ocr import BatchReader
import texture_quality as tq


# BallonsTranslator v1.5.27, JustANormalTinkerer/hayai-ocr-v2.7-supernova @ 517bdeeb
HAYAI = "hayai-ocr-v2.7-supernova"
FILES = {
    "config.json": "e5cf0e59b888ef29155edb40b28f42184b1e22523fca3b38ba62261e743cb91b",
    "configuration_hayai.py": "bbff66c6a1bb7ee2f8097359992546e1c440b65285c608c22c41b204d13927fe",
    "model.safetensors": "c7dd04f7138e74abb48ea0dcf6bad7f2bdedd704fe5f8ec6328962e799c65837",
    "modeling_hayai.py": "cb78b50775a049e066ceb501667228c471f10365d66fb3f0de019b76ca3017a6",
    "preprocessor_config.json": "bd64b7f81adb30a4d6ab4a24cda78ddad3eced0c1dfa6c58d87ed10dd069de95",
    "processing_hayai.py": "047db0d41055d44322a0e446d3fa8aa3cfb5525ef0d59351e8e8fa2e1443b484",
    "processor_config.json": "0da16f576f41bc6ab34f456d2cc2a9ef89b9076d68b9e86b612bfb94da5478cb",
    "tokenizer.json": "f8a0a909c628a684fe463094614e236a8b1d3609e7770f77e7beafaf1056bf13",
    "tokenizer_config.json": "6fb6c69afaedf1275872d3e62e276fd4467bd00da7a84cbbb5566a2cd28f58f6"
}


def load_hayai(folder):
    """Validate both model and bundled Python before loading any custom code."""
    from bubble_recall_local import _sha256
    for name, expected in FILES.items():
        path = folder / name
        if path.resolve().parent != folder.resolve() or _sha256(path) != expected:
            raise ValueError("Hayai 本机文件校验失败")
    os.environ.update(HAYAI_DISABLE_COMPILE="1", TOKENIZERS_PARALLELISM="false",
                      HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1", HF_HUB_DISABLE_TELEMETRY="1")
    import torch
    from transformers import AutoConfig, AutoModel, AutoProcessor, Siglip2VisionConfig
    torch.set_num_threads(3)
    options = dict(local_files_only=True, trust_remote_code=True)
    config = AutoConfig.from_pretrained(folder, **options)
    config.vision_config = Siglip2VisionConfig().to_dict()
    processor = AutoProcessor.from_pretrained(folder, **options)
    model = AutoModel.from_pretrained(folder, config=config, use_safetensors=True, **options).eval()

    def read(image):
        with torch.inference_mode():
            return model.ocr(image.convert("RGB"), processor, max_patches=256,
                             max_new_tokens=128, use_cuda_graph=False)
    return read


class HayaiReader(BatchReader):
    """One on-demand CPU process per job. An unavailable reader never blocks later pages."""
    mode = "--hayai"

    def __init__(self, root):
        super().__init__()
        self.enabled = (root / "models" / HAYAI / "model.safetensors").is_file()
        self.count = 0

    def read(self, crop):
        from manga_detail import has_strokes
        if not self.enabled or not has_strokes(crop):
            return ""
        try:
            result, = self(SimpleNamespace(checkpoint=lambda: None), crop)
            if not isinstance(result, str):
                raise ValueError("invalid model output")
        except (OSError, ValueError) as error:
            self.close()
            self.enabled = False
            print(f"Hayai 本轮不可用，继续原补检流程（{type(error).__name__}）。", flush=True)
            return ""
        self.count += 1
        return result.strip() if tq._norm(result) and len(result) <= 160 else ""



def _recurrent_spellings(work, pages):
    """Only consider a small-kana variant seen in multiple distinct lines."""
    from bubble_recall_local import sidecar_texts
    from collections import Counter
    import re

    tokens = re.compile(r"[ァ-ヺー]{4,}|[ぁ-ゖー]{4,}")
    lines = {s for path in pages for s in sidecar_texts(work, path.stem)}
    counts = Counter(word for line in lines for word in set(tokens.findall(line)))
    # A name inside a longer phrase may have a particle appended.
    variants = {}
    for s in lines:
        match = tokens.match(s)
        if not match:
            continue
        old = match[0]
        if counts[old] != 1:
            continue
        choices = set()
        for i, c in enumerate(old):
            for group in ("ゃゅょ", "ャュョ", "ぁぃぅぇぉ", "ァィゥェォ"):
                if c not in group:
                    continue
                for alt in group.replace(c, ""):
                    word = old[:i] + alt + old[i+1:]
                    if sum(word in line for line in lines) >= 2:
                        choices.add(word + s[len(old):])
        if len(choices) == 1:
            variants[s] = choices.pop()
    return variants


def confirm_gaps(work, img, image, extra, reader, mapping):
    """Compare a main text block against an independent overlapping detection.

    A call is only useful for a meaningful competing reading. The third read
    uses the main crop, never the larger supplemental crop which could contain
    a neighbouring caption. Preserve the OCR source as the render key.
    """
    from bubble_recall_local import sidecar_labeled_boxes, skip_as_art
    from difflib import SequenceMatcher
    from translation_memory import file_revision
    from collections import defaultdict

    blocks = sidecar_labeled_boxes(work, img.stem)
    proposals = defaultdict(list)
    for row in extra:
        other = row["text"]
        hits = [(src, box) for src, box in blocks if tq.same_area(box, row["xyxy"])]
        if len(hits) != 1:
            continue
        src, box = hits[0]
        if src in mapping or skip_as_art(src, box) or not tq._box(box, image.size):
            continue
        a, b = tq._norm(src), tq._norm(other)
        if min(len(a), len(b)) < 5 or a == b or len(b) < len(a):
            continue
        # Avoid partial fragments, joined speech balloons, and extra numbers.
        if not all(ch.isalpha() or ch == "ー" for ch in a + b):
            continue
        ops = SequenceMatcher(None, a, b, autojunk=False).get_opcodes()
        edits = [op for op in ops if op[0] != "equal"]
        if len(edits) != 1:
            continue
        kind, i, j, k, end = edits[0]
        if kind == "insert" and i >= 2 and len(a)-i >= 2 and end-k <= len(a):
            proposals[(src, tuple(box))].append(other)
        elif kind == "replace" and j-i == end-k == 1:
            proposals[(src, tuple(box))].append(other)
    if any(c in s for s, _ in blocks for c in "ゃゅょャュョぁぃぅぇぉァィゥェォ"):
        if not hasattr(reader, "spellings"):
            from local_qwen import list_image_files
            reader.spellings = _recurrent_spellings(work, list_image_files(work / "typeset_in"))
        for src, box in blocks:
            if (src not in mapping and src in reader.spellings and tq._box(box, image.size)
                    and not skip_as_art(src, box)):
                proposals[(src, tuple(box))].append(reader.spellings[src])
    confirmed = []
    # A split sentence needs a crop containing the predicate. Only change
    # one disputed katakana in the head, with the complete reread as a check.
    import re
    from bubble_recall_local import split_predicates
    for src, box, tail, end in split_predicates(blocks, extra):
        if src in mapping or tail in mapping or (src,tuple(box)) in proposals:
            continue
        choices = set()
        for row in extra:
            if not tq.same_area(box,row["xyxy"]) or not tq.same_area(end,row["xyxy"]):
                continue
            for old in re.findall(r"[ァ-ヺー]{4,}", src):
                for word in re.findall(r"[ァ-ヺー]{4,}", row["text"]):
                    if len(old) == len(word) and sum(x != y for x,y in zip(old,word)) == 1:
                        choices.add(src.replace(old,word,1))
        if len(choices) != 1:
            continue
        expected, = choices
        crop = [min(box[0],end[0]),box[1],max(box[2],end[2]),end[3]]
        if not tq._box(crop, image.size):
            continue
        actual = reader.read(image.crop(crop))
        if actual and tq._norm(actual) == tq._norm(expected+tail):
            confirmed.append({"source":src, "box":box, "reading":expected, "full_reading":actual,
                              "corroboration":expected, "sha256":file_revision(img)})
    for (src, box), options in proposals.items():
        if len({tq._norm(s) for s in options}) != 1:
            continue
        reading = reader.read(image.crop(box))
        if not reading or tq._norm(reading) != tq._norm(options[0]) or skip_as_art(reading, box):
            continue
        confirmed.append({"source":src, "box":list(box), "reading":reading,
                          "corroboration":options[0], "sha256":file_revision(img)})
    return confirmed


def corrected_sources(work, fresh):
    """Only supply unique fresh keys. Old reviews and changed pages stay untouched."""
    from bubble_recall_local import _records, sidecar_labeled_boxes
    from local_qwen import list_image_files, repair_ocr_bang
    from translation_memory import file_revision
    from collections import Counter

    if not fresh or (work / "图片复核.json").exists():
        return {}
    records = _records(work)
    if not any(r.get("confirmed_readings") for r in records.values()):
        return {}
    counts, corrected = Counter(), {}
    for page in list_image_files(work / "typeset_in"):
        blocks = sidecar_labeled_boxes(work, page.stem)
        # pending_keys collapses punctuation variants. Bind the verified
        # raw box first and require uniqueness across ALL aliases.
        counts.update(repair_ocr_bang(src) for src, _ in blocks)
        entry = records.get(page.stem, {})
        for item in entry.get("confirmed_readings", []):
            src = item["source"]
            key = repair_ocr_bang(src)
            if (key in fresh and (src,item["box"]) in blocks
                    and item["sha256"] == file_revision(page)
                    and tq._norm(item["reading"]) == tq._norm(item["corroboration"])):
                corrected[key] = item["reading"]
    return {s:v for s,v in corrected.items() if counts[s] == 1}
