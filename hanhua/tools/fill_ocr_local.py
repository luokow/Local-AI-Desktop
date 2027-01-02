# Fill already-extracted OCR strings.
# Default: Local AI chat Qwen. --mt: Aliyun qwen-mt via existing MTool config.
# Does not run detection / inpaint / typeset. Never prints API keys.
from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path

import bubble_recall_local
import cjk_wrap
import local_qwen
import translate_direct

SKIP = {"", "trans", "text"}


def load_mapping(path: Path) -> dict[str, str]:
    data = json.loads(path.read_text(encoding="utf-8-sig"))
    if isinstance(data, dict):
        out: dict[str, str] = {}
        for key, val in data.items():
            if isinstance(val, dict):
                for src, dst in val.items():
                    if isinstance(src, str):
                        out[src] = "" if dst is None else str(dst)
            elif isinstance(key, str):
                out[key] = "" if val is None else str(val)
        return out
    if isinstance(data, list):
        out = {}
        for row in data:
            if isinstance(row, dict) and row.get("text"):
                src = str(row["text"])
                dst = row.get("trans") or ""
                out[src] = str(dst)
            elif isinstance(row, str):
                out[row] = ""
        return out
    raise RuntimeError("unsupported JSON shape")


def collect_from_dir(root: Path) -> tuple[dict[str, str], Path]:
    trans_path = root / "translations.json"
    mapping: dict[str, str] = {}
    if trans_path.is_file():
        mapping.update(load_mapping(trans_path))
    for ocr in sorted(root.glob("*_ocr.json")):
        parsed = load_mapping(ocr)
        for src, dst in parsed.items():
            if src not in mapping or (not mapping[src] and dst):
                mapping[src] = dst
    if not mapping:
        raise RuntimeError(f"no OCR strings in {root}")
    return mapping, trans_path


def _translate_batch(
    batch: list[str], *, engine: str, retry: bool = False, glossary: str = "",
    contexts: list[dict | None] | None = None, book_note: str = "",
) -> list[str]:
    if engine == "local":
        model = local_qwen.fill_local_model()
        options = {"contexts": contexts} if contexts else {}
        if local_qwen.is_galtransl_model(model):
            glossary = local_qwen.glossary_for_texts(glossary, batch)
            terms_only = glossary
            if book_note:
                glossary = local_qwen.merge_glossaries(book_note, glossary)
                options["temperature"] = .1
            translated = local_qwen.translate_texts(
                batch, model=model, glossary=glossary, leftover=retry, **options
            )
            if book_note and len(batch) == 1 and len(translated) == 1:
                # Don't typeset echoed examples in a single balloon. Retry that
                # line without neighbours and keep the user's matching terms.
                def expands(reply):
                    size = len("".join((reply or "").split()))
                    return size >= 30 and size > len(batch[0]) * 1.5
                if expands(translated[0]):
                    print("retry without book examples: unusually long reply", flush=True)
                    translated = local_qwen.translate_texts(
                        batch, model=model, glossary=terms_only, leftover=retry
                    )
                    if len(translated) != 1 or expands(translated[0]):
                        return [""]
            return translated
        system = local_qwen.IMAGE_RETRY_SYSTEM if retry else local_qwen.IMAGE_SYSTEM
        glossary = local_qwen.without_context_rules(glossary)
        if glossary:
            system = system + "译名表：" + glossary
        return local_qwen.translate_texts(batch, system=system, model=model, **options)
    url, key, model = translate_direct.load_upstream()
    return translate_direct.call(url, key, model, batch, engine="mt", glossary=glossary)


def pending_keys(
    data: dict[str, str],
    originals: list[str],
    *,
    rewrite: bool = False,
    line_sources: dict[str, str] | None = None,
) -> list[str]:
    pending: list[str] = []
    original_set = set(originals)
    sources = line_sources or {}
    for key in originals:
        if key in SKIP:
            continue
        if bubble_recall_local.skip_as_art(key, overlay=False):
            continue
        cleaned = local_qwen.repair_ocr_bang(key)
        if cleaned != key and cleaned in original_set:
            continue
        dst = data.get(key, "")
        if not local_qwen.translation_ok(key, dst):
            pending.append(key)
            continue
        lined = sources.get(key) or sources.get(cleaned) or ""
        if "\n" in lined and "\n" not in str(dst):
            pending.append(key)
            continue
        if rewrite and not local_qwen.skip_rewrite(key):
            pending.append(key)
    return pending


def empty_dest_keys(
    data: dict[str, str],
    originals: list[str],
    *,
    line_sources: dict[str, str] | None = None,
    strict: bool = False,
) -> list[str]:
    """Select normal retry candidates, or only blank entries for a catch-up."""
    if strict:
        return [key for key in originals if not str(data.get(key, "") or "").strip()]
    return [
        key
        for key in pending_keys(
            data, originals, rewrite=False, line_sources=line_sources
        )
        if not local_qwen.translation_ok(key, data.get(key, ""))
    ]


def _iter_batches(
    keys: list[str], chunk: int, line_sources: dict[str, str], separate=(), pages=None,
    query_for_key=None,
):
    batch: list[str] = []
    size = max(1, int(chunk))
    for key in keys:
        query = query_for_key(key) if query_for_key else cjk_wrap.fill_query(key, line_sources)
        if pages and batch and pages.get(batch[-1]) != pages.get(key):
            yield batch
            batch = []
        if "\n" in query or key in separate:
            if batch:
                yield batch
                batch = []
            yield [key]
            continue
        batch.append(key)
        if len(batch) >= size:
            yield batch
            batch = []
    if batch:
        yield batch


def _book_notes(lines, fresh, user_terms=""):
    """Supply evidence from the same book, never invent a persistent dictionary."""
    import re
    from collections import Counter

    lines = list(dict.fromkeys(s for s in lines if s and not re.search(r"[\r\n#]|->|https?://", s)))
    tokens = re.compile(r"[A-Z]{2,}[ァ-ヺー]+|[ァ-ヺ][ァ-ヺー]{2,}|[A-Za-z]{3,}")
    stats = Counter(t for s in lines for t in dict.fromkeys(tokens.findall(s)) if 3 <= len(t) <= 24)
    topic = [t for t, n in stats.most_common() if n >= 2 and t.lower() not in {"http", "https", "www", "com"}][:16]
    # Ordinary short dialogue should not carry an unrelated theme or character list.
    if not any(re.fullmatch("[A-Za-z]{3,}", t) for t in topic):
        return {}
    titles = re.findall(r"『([ぁ-んァ-ヺー]{4,})[！!]?』", "\n".join(lines[:12]))
    terms = [t for t in dict.fromkeys(titles + topic) if re.search("[ぁ-ヺ]", t)
             and sum(t in s for s in lines) >= 3]
    if len(terms) < 2:
        return {}
    lead = "# 本作反复出现的词语（供理解语境，不翻译本行）：" + "、".join(topic)
    examples = {}
    for term in terms:
        def score(text):
            return (2 * bool(re.search(r"\(.+?\)|（.+?）", text))
                    + sum(x in text for x in topic if x != term)
                    + 3 * bool(re.search("[一-龯]+の" + re.escape(term), text)) - len(text) / 100)
        ranked = sorted((s for s in lines if term in s and len(s) < 110), key=score, reverse=True)
        examples[term] = [s for s in ranked[:2] if score(s) >= 2]
    result = {}
    for key in fresh:
        hits = [t for t in terms if t in key]
        if not hits or local_qwen.glossary_for_texts(user_terms, [key]):
            continue
        refs = []
        for term in hits[:3]:
            example = next((s for s in examples[term] if s != key), None)
            if example and example not in refs:
                refs.append(example)
        result[key] = lead + "".join("\n# 该词在同一作品中的用法（勿翻译）：" + s for s in refs)
    return result


def _translate_continuations(work, fresh, corrected, glossary):
    """Translate both halves of a split Japanese negative together, retaining both boxes."""
    import image_text_review
    import re
    from collections import Counter

    br = bubble_recall_local
    records = br._records(work)
    if not records:
        return {}
    protected = image_text_review.protected_pages(work)
    pages = {img: br.sidecar_labeled_boxes(work, img.stem)
             for img in local_qwen.list_image_files(work / "typeset_in")}
    counts = Counter(text for rows in pages.values() for text, _ in rows)
    paired = {}
    for img, rows in pages.items():
        if img.name in protected:
            continue
        regions = records.get(img.stem, {}).get("regions", [])
        for head, _, tail, _ in br.split_predicates(rows, regions):
            if not all(src in fresh and counts[src] == 1 for src in (head, tail)):
                continue
            query = corrected.get(head, head).rstrip() + corrected.get(tail, tail).lstrip()
            try:
                reply, = _translate_batch([query], engine="local", glossary=glossary)
            except Exception as exc:
                print(f"split predicate fallback: {type(exc).__name__}")
                continue
            parts = re.fullmatch(r"(.+?)(?:\s*)((?:无法|不能|不可以|没法|不得|不允许|禁止)[^，。！？；\n]{1,10}[!！。？]?)", (reply or "").strip(), re.S)
            if parts:
                candidate = {head: parts[1].rstrip(), tail: parts[2]}
                if all(local_qwen.translation_ok(key, value) for key, value in candidate.items()):
                    paired.update(candidate)
    return paired


def translate_mapping(
    data: dict[str, str],
    dest: Path,
    *,
    engine: str = "local",
    translate_fn=None,
    rewrite: bool = False,
    leftover_only: bool = False,
) -> dict[str, str]:
    # Keep previous drafts on disk. Do not normalize them, call the model on
    # them, copy them by approximate lookup or include them in changed pages.
    from rm_text_review import _atomic_json
    from translation_memory import file_revision
    revision = file_revision(dest)
    ledger = bubble_recall_local.recall_path(dest.parent)
    ledger_revision = file_revision(ledger)
    held = bubble_recall_local.held_keys(dest.parent) if dest.name=="translations.json" else set()
    durable = data
    if held:
        data = {k:v for k,v in data.items() if k not in held}

    def persist():
        nonlocal revision
        if file_revision(dest) != revision or file_revision(ledger) != ledger_revision:
            raise ValueError("填字期间译文或补检记录有变化，已保留当前文件。请重新打开任务。")
        if held:
            durable.update((k,v) for k,v in data.items() if k not in held)
        _atomic_json(dest, durable)
        revision = file_revision(dest)

    legacy_vocals = bubble_recall_local.clear_legacy_semantic_vocals(data)
    if leftover_only:
        changed: list[str] = []
        latin: list[str] = []
        vocals: list[str] = []
    else:
        changed = local_qwen.normalize_mapping(data)
        local_qwen.prepare_ocr_mapping(data)
        latin = bubble_recall_local.apply_latin_identity(data)
        vocals = bubble_recall_local.apply_short_vocal_dest(data)
    originals = [key for key in data if key not in SKIP and key not in held]
    original_destinations = {key: data.get(key, "") for key in originals}
    line_sources = cjk_wrap.load_line_sources(dest.parent)
    if leftover_only:
        keys = empty_dest_keys(data, originals, line_sources=line_sources, strict=True)
    else:
        keys = pending_keys(
            data, originals, rewrite=rewrite, line_sources=line_sources
        )
    initial_pending = len(keys)
    positions = None
    held_api = 0
    if engine != "local" and "HANHUA_API_BATCH" in os.environ and translate_fn is None:
        from workspace_api import positions_for
        from workspace_api_positions import source_version
        positions = positions_for(dest.parent, os.environ.get("HANHUA_API_SCOPE", ""), "Japanese",
                                  document=dest.name, source_version=source_version(data.keys()))
        pending_api = positions.pending(keys)
        held_api = len(keys) - len(pending_api)
        keys = pending_api
    dest.parent.mkdir(parents=True, exist_ok=True)
    review_note, review_warning, review_state = "", False, "not_requested"

    def finish() -> dict[str, str]:
        persist()
        changed_keys = [
            key
            for key in originals
            if original_destinations.get(key, "") != data.get(key, "")
        ]
        for key in [*legacy_vocals, *changed, *latin, *vocals]:
            if key not in held and key not in changed_keys:
                changed_keys.append(key)
        _atomic_json(dest.parent / "filled_keys.json", changed_keys)
        remaining = empty_dest_keys(
            data, originals, line_sources=line_sources, strict=leftover_only
        )
        # The result number must describe exactly the same request set as its
        # denominator.  `changed_keys` also records pre-existing dictionary
        # normalizations for typesetting, so it cannot be used as this count.
        completed = sum(
            local_qwen.translation_ok(key, data.get(key, "")) for key in keys
        )
        outcome = (
            "no_new"
            if initial_pending == 0
            else "completed"
            if not remaining
            else "needs_attention"
        )
        print(
            f"done filled={completed} leftover={len(remaining)} "
            f"total={initial_pending} -> {dest}"
        )
        local_qwen.emit(
            "done",
            "fill",
            done=completed,
            total=initial_pending,
            empty=len(remaining),
            output=str(dest),
            outcome="needs_attention" if held or review_warning else outcome,
            review_state=review_state,
            message=review_note + (
                "没有新的识别候选可补译"
                if outcome == "no_new"
                else f"已译 {completed}/{initial_pending} 条识别候选"
                if not remaining
                else f"已译 {completed}/{initial_pending} 条识别候选，仍缺 {len(remaining)} 条"
            ) + (f"。补检有 {len(held)} 条原文未核实，未自动采用" if held else ""),
        )
        return durable

    if not keys:
        if held_api:
            from workspace_api import ApiFailure
            raise ApiFailure(f"汉化 API 有 {held_api} 处结果待核，已跳过未确认内容。")
        return finish()

    using_default = translate_fn is None
    hints, pages = {}, {}
    model_name = local_qwen.LOCAL_MODEL
    custom_glossary = str(os.environ.get("HANHUA_GLOSSARY") or "").strip()
    # Names inferred from earlier pages are local hints, even when they match this batch.
    glossary = (local_qwen.merge_glossaries(local_qwen.name_glossary(data), custom_glossary)
                if engine == "local" else custom_glossary)
    if using_default and engine == "local":
        model_name = local_qwen.fill_local_model()
        if local_qwen.is_galtransl_model(model_name):
            glossary = local_qwen.merge_glossaries(local_qwen.galtransl_glossary(data), custom_glossary)
    kind = "rewrite" if rewrite else "empty OCR strings"
    if translate_fn is None:
        if engine == "local":
            ok, detail = local_qwen.probe()
            if not ok:
                raise RuntimeError(
                    f"local model not listening on 127.0.0.1:{local_qwen.LOCAL_PORT} ("
                    + detail
                    + "). Open Local AI first; do not start MiniMax H3."
                )
            chunk = local_qwen.fill_chunk()
            print(
                f"translate {len(keys)}/{len(data)} {kind} engine=local model={model_name}"
            )
        else:
            chunk = translate_direct.CHUNK
            print(f"translate {len(keys)}/{len(data)} {kind} engine=mt")

    else:
        chunk = local_qwen.fill_chunk()
        print(f"translate {len(keys)}/{len(data)} {kind} engine={engine}")

    total = len(keys)
    sent = 0
    local_qwen.emit("phase", "fill", done=0, total=total, message=f"填字 {total}")

    def run_batch(batch: list[str], *, leftover: bool = False) -> None:
        nonlocal sent
        if positions:
            positions.change(batch, "unknown")
        if leftover:
            queries = [local_qwen.repair_ocr_bang(item) for item in batch]
        else:
            queries = [query_for_key(item) for item in batch]
        last_exc: Exception | None = None
        out: list[str] | None = None

        def request(lines, keys):
            if translate_fn is not None:
                return translate_fn(lines)
            # The detector splits one dialogue into physical columns, sometimes
            # midway through a word. Sakura treats newlines as separate requests.
            # Only remove our own layout breaks and retain them for typesetting.
            if not leftover and engine == "local" and local_qwen.is_galtransl_model(model_name):
                lines = [line.replace("\n", "") if key in fresh and "\n" not in key else line
                         for key, line in zip(keys, lines)]
            # OCR repair can map one raw key to text from a different page.
            # Supply hints only for the location that produced this exact query.
            contexts = [hints.get(key) if key == line else None for key, line in zip(keys, lines)]
            return _translate_batch(
                lines, engine=engine, retry=leftover or leftover_only, glossary=glossary,
                **({"contexts": contexts} if not leftover and any(contexts) else {}),
                **({"book_note": notes[keys[0]]} if not leftover and len(keys)==1 and keys[0] in notes else {}),
            )

        for attempt in range(4):
            try:
                out = request(queries, batch)
                last_exc = None
                break
            except Exception as exc:  # noqa: BLE001
                if engine != "local":
                    if positions:
                        positions.failed(batch, exc)
                    raise
                last_exc = exc
                wait = 2 ** attempt
                print(f"retry {attempt+1} after {wait}s: {type(exc).__name__}: {exc}")
                time.sleep(wait)
        if out is None:
            print(f"batch failed, trying one by one: {type(last_exc).__name__}: {last_exc}")
            out = []
            for original, one in zip(batch, queries):
                try:
                    out.extend(request([one], [original]))
                except Exception as one_exc:  # noqa: BLE001
                    preview = one.replace("\n", " ")[:40]
                    print(f"skip {type(one_exc).__name__}: {preview}")
                    out.append("")
        for src_text, dst_text, query in zip(batch, out, queries):
            body = (
                dst_text
                if leftover
                else cjk_wrap.keep_or_force_breaks(
                    line_sources.get(src_text, query) if src_text in corrected_sources else query, dst_text
                )
            )
            if leftover:
                isolated = {src_text: data.get(src_text, "")}
                local_qwen.store_translation(isolated, src_text, body)
                data[src_text] = isolated.get(src_text, "")
            else:
                local_qwen.store_translation(data, src_text, body)
                preferred = selected_key(src_text)
                if preferred != src_text:
                    local_qwen.store_translation(data, preferred, body)
        persist()
        if engine != "local" and "HANHUA_API_BATCH" in os.environ:
            from workspace_api import saved_batch
            saved_batch(all(local_qwen.translation_ok(key, data.get(key, "")) for key in batch))
            if positions:
                positions.change(batch, "saved")
        sent += len(batch)
        if rewrite:
            accepted = min(total, sent)
        else:
            accepted = sum(
                local_qwen.translation_ok(key, data.get(key, "")) for key in keys
            )
        print(f"progress {accepted}/{total}")
        local_qwen.emit(
            "progress", "fill", done=max(0, accepted), total=total, message=f"{accepted}/{total}"
        )

    groups = {}
    separate = set()
    corrected_sources = {}
    paired = {}
    notes = {}
    fresh = set()
    had_review = (dest.parent / "图片复核.json").exists()
    separate_context = set()
    if using_default and engine == "local" and not rewrite and not leftover_only and dest.name == "translations.json":
        fresh = {key for key in keys if not original_destinations.get(key)}
        if fresh:
            # The optional reader only returns corroborated original-key replacements.
            # Translation storage, review identities and manual edits continue to use
            # the OCR key from the task.
            import manga_assist
            corrected_sources = manga_assist.corrected_sources(dest.parent, fresh)
        if fresh and (dest.parent / "typeset_in").is_dir():
            import image_text_review
            import position_translation
            paired = _translate_continuations(dest.parent, fresh, corrected_sources, glossary)
            if paired:
                for src, dst in paired.items():
                    layout = cjk_wrap.fill_query(src, line_sources)
                    local_qwen.store_translation(data, src, cjk_wrap.keep_or_force_breaks(layout, dst))
                persist()
            groups, hints, pages = image_text_review.initial_translation(
                dest.parent, fresh, confirmed_sources=corrected_sources
            )
            separate = position_translation.planned_sources(groups)
            separate_context = separate
            if local_qwen.is_galtransl_model(model_name):
                lines = [text for page in local_qwen.list_image_files(dest.parent / "typeset_in")
                         for text, box in bubble_recall_local.sidecar_labeled_boxes(dest.parent, page.stem)
                         if not bubble_recall_local.skip_as_art(text, box)]
                notes = _book_notes(lines, fresh, custom_glossary)
                separate = set(separate).union(notes)

    def selected_key(item):
        preferred = local_qwen.preferred_ocr_key(data, item)
        # A shorter title can also be a prefix of the full message. Translating
        # that title must not replace the paired warning or an existing edit.
        if preferred in paired or (not rewrite and original_destinations.get(preferred)):
            return item
        return preferred

    def query_for_key(item: str) -> str:
        original = selected_key(item)
        corrected = corrected_sources.get(item) or corrected_sources.get(original) or original
        return cjk_wrap.fill_query(corrected, line_sources)

    if leftover_only:
        for one in keys:
            run_batch([one], leftover=True)
    else:
        remaining = [k for k in keys if k not in paired]
        for batch in _iter_batches(remaining, chunk, line_sources, separate, pages, query_for_key):
            run_batch(batch)
    # A provider can bill an empty or rejected result. Leave those entries
    # pending for an explicit follow-up instead of retrying them here.
    # An injected offline translation callback can still repair an overlong
    # balloon. The built-in cloud transport never retries an empty answer.
    offline_callback = not using_default and not any(name in os.environ for name in (
        "HANHUA_API_SCOPE", "HANHUA_API_BATCH", "HANHUA_CLOUD_CONFIG"))
    for round_i in range(2 if engine == "local" or offline_callback else 0):
        leftover = empty_dest_keys(
            data, originals, line_sources=line_sources, strict=leftover_only
        )
        if not leftover:
            break
        print(f"retry untranslated round {round_i + 2}: {len(leftover)}")
        for one in leftover:
            run_batch([one], leftover=True)

    if groups:
        image_text_review.prepare_initial_context(dest.parent, groups, glossary)
    # Seal the new machine draft only after every batch and position has completed.
    if (fresh and not had_review and not rewrite and not leftover_only
            and engine == "local" and using_default and model_name == "sakura-galtransl-7b-v3-7"
            and os.environ.get("HANHUA_LOCAL_MODEL") == model_name):
        try:
            import manga_pass
            persist()
            planned = manga_pass.stage(dest.parent, data, fresh - set(paired) - set(separate_context),
                                       corrected_sources, custom_glossary)
            if planned == 0:
                review_note = "本次无待审的新译文。"
            else:
                review_state = "pending"
        except (ImportError, ValueError, RuntimeError, OSError, TypeError, KeyError) as exc:
            review_note, review_warning, review_state = "审校计划未建立，初稿仍需核对。", True, "needs_attention"
            print("manga review skipped:", type(exc).__name__, flush=True)
    if held_api:
        from workspace_api import ApiFailure
        raise ApiFailure(f"汉化 API 有 {held_api} 处结果待核，已处理其余未发送内容。")
    return finish()


def main() -> int:
    argv = list(sys.argv[1:])
    argv, jsonl = local_qwen.take_flag(argv, "--progress-jsonl")
    argv, rewrite = local_qwen.take_flag(argv, "--rewrite")
    argv, leftover_only = local_qwen.take_flag(argv, "--leftover")
    local_qwen.enable_progress(jsonl)
    engine = "local"
    if "--mt" in argv:
        engine = "mt"
        argv = [a for a in argv if a != "--mt"]
    if "--local" in argv:
        engine = "local"
        argv = [a for a in argv if a != "--local"]
    if len(argv) < 1:
        print(
            "usage: fill_ocr_local.py [--mt] [--rewrite] [--leftover] [--progress-jsonl] "
            "<translations.json | work-folder>",
            file=sys.stderr,
        )
        return 2
    target = Path(argv[0])
    if target.is_dir():
        if leftover_only:
            pass
        elif bubble_recall_local.recall_cache_fresh(target):
            added = bubble_recall_local.merge_cached_recall_keys(target)
            print(f"bubble-recall skip: cache fresh added_keys={added}")
        else:
            rc = bubble_recall_local.launch_with_mit(target)
            if rc not in (0, None):
                local_qwen.emit("error", "fill", message=f"补检未完成（代码 {rc}），已保留原表。请稍后重试。")
                return 1
        data, dest = collect_from_dir(target)
    elif target.is_file():
        data = load_mapping(target)
        dest = target
    else:
        print(f"not found: {target}", file=sys.stderr)
        return 1
    from workspace_api import ApiFailure
    try:
        translate_mapping(
            data, dest, engine=engine, rewrite=rewrite, leftover_only=leftover_only
        )
    except ApiFailure as exc:
        local_qwen.emit("error", "fill", message=str(exc))
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
