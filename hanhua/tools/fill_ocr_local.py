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
    contexts: list[dict | None] | None = None,
) -> list[str]:
    if engine == "local":
        model = local_qwen.fill_local_model()
        options = {"contexts": contexts} if contexts else {}
        if local_qwen.is_galtransl_model(model):
            return local_qwen.translate_texts(
                batch, model=model, glossary=glossary, leftover=retry, **options
            )
        system = local_qwen.IMAGE_RETRY_SYSTEM if retry else local_qwen.IMAGE_SYSTEM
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
    keys: list[str], chunk: int, line_sources: dict[str, str], separate=(), pages=None
):
    batch: list[str] = []
    size = max(1, int(chunk))
    for key in keys:
        query = cjk_wrap.fill_query(key, line_sources)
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
    dest.parent.mkdir(parents=True, exist_ok=True)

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
            outcome="needs_attention" if held else outcome,
            message=(
                "没有新的识别候选可补译"
                if outcome == "no_new"
                else f"已译 {completed}/{initial_pending} 条识别候选"
                if not remaining
                else f"已译 {completed}/{initial_pending} 条识别候选，仍缺 {len(remaining)} 条"
            ) + (f"。补检有 {len(held)} 条原文未核实，未自动采用" if held else ""),
        )
        return durable

    if not keys:
        return finish()

    using_default = translate_fn is None
    hints, pages = {}, {}
    model_name = local_qwen.LOCAL_MODEL
    custom_glossary = str(os.environ.get("HANHUA_GLOSSARY") or "").strip()
    glossary = local_qwen.merge_glossaries(local_qwen.name_glossary(data), custom_glossary)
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
        if leftover:
            queries = [local_qwen.repair_ocr_bang(item) for item in batch]
        else:
            queries = [
                cjk_wrap.fill_query(
                    local_qwen.preferred_ocr_key(data, item), line_sources
                )
                for item in batch
            ]
        last_exc: Exception | None = None
        out: list[str] | None = None

        def request(lines, keys):
            if translate_fn is not None:
                return translate_fn(lines)
            # OCR repair can map one raw key to text from a different page.
            # Supply hints only for the location that produced this exact query.
            contexts = [hints.get(key) if key == line else None for key, line in zip(keys, lines)]
            return _translate_batch(
                lines, engine=engine, retry=leftover or leftover_only, glossary=glossary,
                **({"contexts": contexts} if not leftover and any(contexts) else {}),
            )

        for attempt in range(4):
            try:
                out = request(queries, batch)
                last_exc = None
                break
            except Exception as exc:  # noqa: BLE001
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
                else cjk_wrap.keep_or_force_breaks(query, dst_text)
            )
            if leftover:
                isolated = {src_text: data.get(src_text, "")}
                local_qwen.store_translation(isolated, src_text, body)
                data[src_text] = isolated.get(src_text, "")
            else:
                local_qwen.store_translation(data, src_text, body)
                preferred = local_qwen.preferred_ocr_key(data, src_text)
                if preferred != src_text:
                    local_qwen.store_translation(data, preferred, body)
        persist()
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
    if using_default and engine == "local" and not rewrite and not leftover_only and dest.name == "translations.json":
        fresh = {key for key in keys if not original_destinations.get(key)}
        if fresh and (dest.parent / "typeset_in").is_dir():
            import image_text_review
            import position_translation
            groups, hints, pages = image_text_review.initial_translation(dest.parent, fresh)
            separate = position_translation.planned_sources(groups)
    if leftover_only:
        for one in keys:
            run_batch([one], leftover=True)
    else:
        for batch in _iter_batches(keys, chunk, line_sources, separate, pages):
            run_batch(batch)
    for round_i in range(2):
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
    translate_mapping(
        data, dest, engine=engine, rewrite=rewrite, leftover_only=leftover_only
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
