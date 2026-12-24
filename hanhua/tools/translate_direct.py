# Translate ManualTransFile.json.
# Default: Aliyun qwen-mt-plus from MTool config (unchanged).
# --local: Local AI chat Qwen on 127.0.0.1:18135. Never prints API keys.
from __future__ import annotations

import json
import os
import re
import sys
import time
from collections import Counter
from pathlib import Path
from typing import Any, Callable, Mapping

import local_qwen

CONF = Path(r"D:\grok\MTool\Tool\plugins\deepseek_config.json")
CHUNK = 20
_FAILED_BATCH_LIMIT = 3
_TEMPLATE_RE = re.compile(
    r"\{\{[^{}]+\}\}|\{(?:\d+|[A-Za-z_][\w.-]*)\}"  # template placeholders
    r"|%(?:\d+\$)?[sdif]|%\([^)]+\)[sdif]"  # printf placeholders
    r"|<[/!]?[A-Za-z][^<>]{0,80}>"  # engine markup tags
)
_ENGINE_PLACEHOLDER_RE = re.compile(
    local_qwen._CODE_RE.pattern + r"|@@RPG\d+@@|" + _TEMPLATE_RE.pattern
)


def cloud_config_path() -> Path:
    env = str(os.environ.get("HANHUA_CLOUD_CONFIG") or "").strip()
    if env:
        return Path(env)
    return CONF


def load_upstream() -> tuple[str, str, str]:
    cfg = json.loads(cloud_config_path().read_text(encoding="utf-8"))
    url = local_qwen.completions_url(str(cfg["baseUrl"]))
    return url, str(cfg["apiKey"]), str(cfg["model"])


def load_local() -> tuple[str, str, str]:
    env = str(os.environ.get("HANHUA_LOCAL_MODEL") or "").strip()
    return local_qwen.LOCAL_CHAT, local_qwen.LOCAL_KEY, env or local_qwen.LOCAL_MODEL


def resolve_engine(engine: str | None) -> str:
    if engine in ("local", "mt"):
        return engine
    env = str(os.environ.get("HANHUA_ENGINE") or "").strip().lower()
    if env in ("local", "mt"):
        return env
    return "mt"


_LINE_BREAK = re.compile(r"(\r\n|[\r\n\v\f\x1c-\x1e\x85\u2028\u2029])")


def _restore_game_lines(source: str, result: str, retry_entry: Callable[[str], str]) -> str:
    """Keep the game's separators, empty lines and indentation on a single logical entry."""
    if isinstance(result, local_qwen.RejectedGameControls):
        return result
    parts = _LINE_BREAK.split(source)
    visible = [i for i in range(0, len(parts), 2) if parts[i].strip()]
    values = [s.strip() for s in result.splitlines() if s.strip()]
    if not visible or not values:
        return ""

    def aligned(rows: list[str]) -> bool:
        return len(rows) == len(visible) and all(
            row and local_qwen.same_game_controls(parts[i], row) for i, row in zip(visible, rows)
        )

    if not aligned(values):
        # A physical line may be only a predicate whose subject is on the
        # preceding line. Keep the *whole* entry on a single prompt line.
        # Never reinterpret an existing game escape or guess a missing row.
        if r"\n" in source:
            return ""
        retry = retry_entry(r" \n ".join(parts[i].strip() for i in visible))
        if isinstance(retry, local_qwen.RejectedGameControls):
            return retry
        if r"\n" in retry:
            if r"\\n" in retry or _LINE_BREAK.search(retry):
                return ""
            values = [part.strip() for part in retry.split(r"\n")]
        else:
            values = [part.strip() for part in retry.splitlines()]
        if not aligned(values):
            return ""
    for i, value in zip(visible, values):
        old = parts[i]
        parts[i] = old[:len(old) - len(old.lstrip())] + value + old[len(old.rstrip()):]
    return "".join(parts)


def _sakura_game_batch(texts: list[str], request: Callable[[list[str], list[int]], list[str]]) -> list[str]:
    """Sakura returns physical lines. A multiline entry needs its own request, with its original context."""
    regular = [i for i, text in enumerate(texts) if not _LINE_BREAK.search(text)]
    result = [""] * len(texts)
    if regular:
        values = request([texts[i] for i in regular], regular)
        if len(values) != len(regular):
            raise local_qwen.GaltranslLineCountError("unexpected galtransl reply length")
        for i, value in zip(regular, values):
            result[i] = value
    def multiline(index: int, text: str) -> str:
        def translate_one(entry: str) -> str:
            try:
                values = request([entry], [index])
            except local_qwen.GaltranslLineCountError:
                return ""
            return values[0] if len(values) == 1 else ""

        return _restore_game_lines(text, translate_one(text), translate_one)

    for i, text in enumerate(texts):
        if _LINE_BREAK.search(text):
            result[i] = multiline(i, text)
    return result


def call(
    url: str, key: str, model: str, texts: list[str], *, engine: str,
    glossary: str = "", source_language: str = "Japanese", contexts: list[Any] | None = None,
) -> list[str]:
    if engine == "local" or not local_qwen.is_qwen_mt(model):
        options: dict[str, Any] = {
            "timeout": local_qwen.TIMEOUT if engine == "local" else 180,
            "glossary": glossary,
            "source_language": source_language,
        }
        system = local_qwen.game_source_prompt(local_qwen.GAME_SYSTEM, source_language)
        if engine == "local" and local_qwen.is_galtransl_model(model) and any(map(_LINE_BREAK.search, texts)):
            def request(lines: list[str], indices: list[int]) -> list[str]:
                selected = [contexts[i] if contexts and i < len(contexts) else None for i in indices]
                return local_qwen.translate_chat(url, key, model, lines, system, **options,
                                                 contexts=selected if any(x is not None for x in selected) else None)
            return _sakura_game_batch(texts, request)
        if contexts and any(item is not None for item in contexts):
            options["contexts"] = contexts
        return local_qwen.translate_chat(
            url,
            key,
            model,
            texts,
            system,
            **options,
        )
    payload = local_qwen.mt_payload(model, texts, terms=local_qwen.glossary_terms(glossary))
    payload["translation_options"]["source_lang"] = source_language
    data = local_qwen.post_chat(url, payload, key, timeout=180)
    return local_qwen.parse_reply(local_qwen.message_text(data), len(texts))


def _call_with_retry(
    url: str, key: str, model: str, batch: list[str], *, engine: str,
    glossary: str = "", source_language: str = "Japanese", contexts: list[Any] | None = None,
) -> list[str]:
    options: dict[str, Any] = {"engine": engine, "glossary": glossary, "source_language": source_language}
    if contexts and any(item is not None for item in contexts):
        options["contexts"] = contexts
    for attempt, wait in enumerate((1, 2, 4), 1):
        try:
            return call(url, key, model, batch, **options)
        except Exception as exc:  # noqa: BLE001
            # Repeating an unalignable batch can move a valid line to a different
            # speaker. Let the caller retry individual entries immediately.
            if engine == "local" and isinstance(exc, local_qwen.GaltranslLineCountError):
                raise
            print(f"retry {attempt} after {wait}s: {type(exc).__name__}: {exc}")
            time.sleep(wait)
    return call(url, key, model, batch, **options)


def _quality_reason(source: str, translation: Any, *, structured_game_text: bool = False) -> str | None:
    value = "" if translation is None else str(translation)
    if not value.strip():
        return "empty"
    if value.strip() == str(source).strip():
        return "echo"
    if (not local_qwen.same_game_controls(str(source), value)
            or Counter(_ENGINE_PLACEHOLDER_RE.findall(str(source))) != Counter(_ENGINE_PLACEHOLDER_RE.findall(value))):
        return "placeholder"
    if not local_qwen.translation_ok(source, value, structured_game_text=structured_game_text):
        return "invalid"
    return None


def ambiguous_label(row: dict[str, str]) -> bool:
    """Identical Han labels are weak evidence about model health, never a verified translation."""
    text = row["source"].strip()
    return (row["reason"] == "echo" and 0 < len(text) <= 12
            and re.search(r"[\u4e00-\u9fff]", text) is not None
            and re.fullmatch(r"[A-Z0-9 \-\u4e00-\u9fff]+", text) is not None)


def _quality_path(dest: Path) -> Path:
    return dest.parent / "translation-quality.json"


def _write_quality_report(dest: Path, items: list[dict[str, str]], total: int) -> Path:
    valid = sum(row["state"] == "valid" for row in items)
    report = {
        "schema_version": 1,
        "summary": {"total": total, "valid": valid, "attention": len(items) - valid},
        "items": items,
    }
    path = _quality_path(dest)
    temporary = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    try:
        temporary.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)
    return path


def _eta_message(done: int, total: int, valid: int, attention: int, started: float, *,
                 samples: list[tuple[int, float]] | None = None, same_labels: int = 0) -> str:
    elapsed = max(0.001, time.monotonic() - started)
    remaining = max(0, total - done)
    text = f"已处理 {done}/{total}，有效 {valid}，待复核 {attention - same_labels}"
    if same_labels:
        text += f"，同形短词 {same_labels}"
    average = elapsed / max(done, 1)
    if samples is not None and remaining:
        # The first batch deliberately mixes long and short lines. It is not
        # representative of a whole game. Wait for repeatable batch timings.
        samples.append((done, elapsed))
        del samples[:-5]
        if elapsed < 8 or len(samples) < 5:
            return text
        rates = [(end - start) / max(n - prev, 1)
                 for (prev, start), (n, end) in zip(samples, samples[1:])]
        if max(average, *rates) > 2 * min(average, *rates):
            return text
    return f"{text}，预计剩余 {round(average * remaining)} 秒"


def _coverage_kind(source: str) -> str:
    if "\n" in source or "\r" in source:
        return "newline"
    if _ENGINE_PLACEHOLDER_RE.search(source):
        return "placeholder"
    if len("".join(source.split())) <= 12:
        return "short"
    return "dialogue"


def _coverage_first_batch(keys: list[str], chunk: int) -> list[str]:
    """Bring four representative source shapes into batch one when useful.

    The translation table itself remains insertion ordered.  This only changes
    request order, and only when all shapes exist and one would otherwise miss
    the first request.
    """
    if chunk < 4 or len(keys) <= chunk:
        return keys
    selected: dict[str, str] = {}
    for source in keys:
        selected.setdefault(_coverage_kind(source), source)
    required = ("short", "dialogue", "placeholder", "newline")
    if any(kind not in selected for kind in required):
        return keys
    probes = [selected[kind] for kind in required]
    first = keys[:chunk]
    if all(source in first for source in probes):
        return keys
    probe_set = set(probes)
    return probes + [source for source in keys if source not in probe_set]


def _scene_batches(batch,contexts):
    """Only present adjacent turns from the same event to Sakura as one dialogue."""
    previous=None
    group=[]
    for text in batch:
        ctx=contexts.get(text)
        if not isinstance(ctx,dict):ctx={}
        loc=ctx.get("location")
        if not isinstance(loc,dict):loc={}
        kind=loc.get("kind")
        verse=kind in ("message","choice","scroll")
        separate=bool(local_qwen._COUNT_SLOT.search(text))
        linked=False
        if previous:
            prev_name,prior,was_verse=previous
            same=(loc.get("owner") and (prior.get("file"),prior.get("owner"))==(loc.get("file"),loc.get("owner")))
            linked=(not verse and not was_verse) or bool(verse and was_verse and same and (
                (ctx.get("previous") or [])[-1:]==[prev_name] or kind=="choice" and prior.get("kind")=="choice"
                and loc.get("index")==prior.get("index")))
        if group and (separate or not linked):
            yield group
            group=[]
        if separate:
            yield [text]
            previous=None
        else:
            group.append(text)
            previous=text,loc,verse
    if group:yield group


_RETRY_MARK = re.compile("[ABXYZ「」“”]")


def _control_prompt(source: str, glossary: str):
    """One local review line only. Use ordinary protection for ambiguous input."""
    if (re.search(r"[\r\n]", source) or re.search("[ABXYZＡＢＸＹＺ「」“”]", source + glossary)
            or _TEMPLATE_RE.search(source) or "\\" in local_qwen._CODE_RE.sub("", source)):
        return None
    palette = {"N": iter("AB"), "V": iter("XYZ")}
    tokens = {}
    for code in local_qwen._CODE_RE.findall(source):
        if re.fullmatch(r"\\[NV]\[[0-9]+\]", code):
            mark = next(palette[code[1]], None)
        elif re.fullmatch(r"\\C\[[1-9][0-9]*\]", code):
            mark = "「"
        elif code == r"\C[0]" and "「" in tokens.values():
            mark = "」"
        else:
            return None
        if not mark or mark in tokens.values() or code in tokens:
            return None
        tokens[code] = mark
    if not tokens or ("「" in tokens.values() and "」" not in tokens.values()):
        return None
    return local_qwen._CODE_RE.sub(lambda m: tokens[m[0]], source), {v:k for k,v in tokens.items()}


def _restore_controls(masked: str, value: str, markers: dict[str, str]) -> str:
    # Empty responses and malformed payloads must still trip normal service guards.
    if not value or not value.strip() or local_qwen.payload_problem(masked, value):
        return value
    text = value.translate(str.maketrans("ＡＢＸＹＺ", "ABXYZ"))
    if text.count("“") == text.count("”") == 1 and not re.search("[「」]", text):
        text = text.translate(str.maketrans("“”", "「」"))
    if (_RETRY_MARK.findall(text) != list(markers) or local_qwen._CODE_RE.search(text)
            or re.search(r"[a-zA-Z0-9_][ABXYZ]|[ABXYZ][a-zA-Z0-9_]", text)):
        return local_qwen.RejectedGameControls()
    return _RETRY_MARK.sub(lambda m: markers[m[0]], text)


def translate_mapping(
    data: dict[str, str],
    dest: Path,
    *,
    engine: str | None = None,
    eligible_keys: set[str] | None = None,
    source_language: str = "Japanese",
    contexts: Mapping[str, Any] | None = None,
    separate: set[str] | None = None,
    defer_control_errors: bool = False,
    retry_controls: bool = False,
) -> dict[str, str]:
    glossary = str(os.environ.get("HANHUA_GLOSSARY") or "").strip()
    keys = [
        key
        for key, value in data.items()
        if (eligible_keys is None or key in eligible_keys) and (not value or value == key)
    ]
    scope_total = len(data) if eligible_keys is None else sum(key in eligible_keys for key in data)
    kind = resolve_engine(engine)
    if kind == "local":
        url, key, model = load_local()
        chunk = local_qwen.fill_chunk()
        ok, detail = local_qwen.probe()
        if not ok:
            raise RuntimeError(
                f"local model not listening on 127.0.0.1:{local_qwen.LOCAL_PORT} ("
                + detail
                + "). Open Local AI first; do not start MiniMax H3."
            )
        print(f"translate {len(keys)}/{scope_total} empty keys engine=local model={model}")
    else:
        url, key, model = load_upstream()
        chunk = CHUNK
        print(f"translate {len(keys)}/{scope_total} empty keys engine=mt model={model}")
    done = 0
    valid = 0
    attention = 0
    same_labels = 0
    local_game = kind == "local" and source_language == "Japanese" and contexts is not None
    samples = [] if local_game else None
    quality: list[dict[str, str]] = []
    started = time.monotonic()
    keys = _coverage_first_batch(keys, chunk)
    catalog_first = local_game and any(isinstance(ctx, dict) and ctx.get("term_candidate")
                                       for ctx in contexts.values())
    if catalog_first:
        import game_advisor
        keys.sort(key=lambda src: not (contexts.get(src) or {}).get("term_candidate"))
    failed_batches = 0
    # Even without explicit context, adjacent items in the same request can
    # fix a short line to the first event's meaning. Ask for its base alone.
    separate = set(keys) if retry_controls and kind == "local" else separate or set()
    if kind == "local" and contexts:
        separate = separate.union(src for src, ctx in contexts.items()
                                  if isinstance(ctx, dict) and ctx.get("character"))
    ordinary = [src for src in keys if src not in separate]
    if catalog_first:
        # Complete the last name batch before using its output in dialogue.
        count = sum(bool((contexts.get(s) or {}).get("term_candidate")) for s in ordinary)
        batches = [group[i:i+chunk] for group in (ordinary[:count],ordinary[count:]) for i in range(0,len(group),chunk)]
    else:
        batches = [ordinary[i:i + chunk] for i in range(0, len(ordinary), chunk)]
    batches.extend([src] for src in keys if src in separate)
    if local_game and local_qwen.is_galtransl_model(model) and any(
            isinstance(c,dict) and isinstance(c.get("location"),dict) for c in contexts.values()):
        batches=[scene for batch in batches for scene in _scene_batches(batch,contexts)]
    for batch in batches:
        batch_contexts = [contexts.get(source) if contexts else None for source in batch]
        batch_options: dict[str, Any] = {
            "engine": kind, "glossary": glossary, "source_language": source_language,
        }
        if kind == "local" and any(item is not None for item in batch_contexts):
            batch_options["contexts"] = batch_contexts
            if catalog_first:
                batch_options["glossary"] = game_advisor.batch_reference(data,contexts,batch,glossary)
        prompt = (_control_prompt(batch[0], batch_options["glossary"])
                  if retry_controls and kind == "local" else None)
        try:
            inputs = [prompt[0]] if prompt else batch
            out = _call_with_retry(url, key, model, inputs, **batch_options)
            if prompt:
                out = [_restore_controls(prompt[0], out[0], prompt[1])] if len(out) == 1 else [""]
        except Exception as exc:  # noqa: BLE001
            if retry_controls and kind == "local":
                raise  # Already requested individually with transport retries.
            print(f"batch failed, trying one by one: {type(exc).__name__}: {exc}")
            out = []
            for one in batch:
                try:
                    one_context = [contexts.get(one)] if contexts and kind == "local" else None
                    one_options: dict[str, Any] = {
                        "engine": kind, "glossary": glossary, "source_language": source_language,
                    }
                    if one_context and one_context[0] is not None:
                        one_options["contexts"] = one_context
                        if catalog_first:
                            one_options["glossary"] = game_advisor.batch_reference(data,contexts,[one],glossary)
                    out.extend(_call_with_retry(url, key, model, [one], **one_options))
                except Exception as one_exc:  # noqa: BLE001
                    preview = one.replace("\n", " ")[:40]
                    print(f"skip {type(one_exc).__name__}: {preview}")
                    out.append("")
        # A malformed JSON response can be shorter than the requested batch.
        # Keep its positional contract: every requested source receives a
        # report row and a retryable blank value rather than disappearing.
        out = list(out[:len(batch)]) + [""] * max(0, len(batch) - len(out))
        missing_responses = 0
        for src_text, dst_text, context in zip(batch, out, batch_contexts):
            location = context.get("location") if isinstance(context, dict) else None
            structured = (isinstance(location, dict) and location.get("kind") in
                          {"db", "terms", "termMessage", "system", "speaker"})
            reason = _quality_reason(src_text, dst_text, structured_game_text=structured)
            # Some decoders already rejected unsafe control markers and returned
            # a typed blank. Other models leave the mismatch in the response.
            if defer_control_errors and kind == "local" and (
                isinstance(dst_text, local_qwen.RejectedGameControls)
                or (reason == "placeholder" and local_qwen._CODE_RE.search(src_text)
                    and not local_qwen.same_game_controls(src_text, str(dst_text))
                    and Counter(_TEMPLATE_RE.findall(src_text)) == Counter(_TEMPLATE_RE.findall(str(dst_text)))
                    and not local_qwen.payload_problem(src_text, str(dst_text)))
            ):
                reason = "control"
            if reason is None:
                data[src_text] = str(dst_text)
                valid += 1
                quality.append({"source": src_text, "translation": str(dst_text), "state": "valid", "reason": ""})
            else:
                if reason == "empty":
                    missing_responses += 1
                data[src_text] = ""
                attention += 1
                quality.append({"source": src_text, "translation": "" if dst_text is None else str(dst_text), "state": "attention", "reason": reason})
                if local_game and structured and ambiguous_label(quality[-1]):
                    same_labels += 1
        done += len(batch)
        dest.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"progress {done}/{len(keys)}")
        local_qwen.emit(
            "progress", "translate", done=done, total=len(keys),
            empty=missing_responses,
            message=_eta_message(done, len(keys), valid, attention, started, samples=samples, same_labels=same_labels),
        )
        _write_quality_report(dest, quality, len(keys))
        recent = quality[-len(batch):]
        # RPG Maker often ends with lists of short stats shared by both languages.
        # Keep those rows retryable. They neither prove nor reset a failure streak.
        if kind == "local" and source_language == "Japanese" and all(map(ambiguous_label, recent)):
            continue
        # Defer only confirmed control damage. It neither counts as a service
        # failure nor resets a run of unrelated failures. The rows are saved above.
        if all(row["reason"] == "control" for row in recent):
            continue
        batch_valid = any(row["state"] == "valid" for row in recent)
        if not valid:
            raise RuntimeError("首批没有有效译文，已停止后续请求。请查看 translation-quality.json 后修正模型或模板。")
        if not batch_valid:
            failed_batches += 1
        else:
            failed_batches = 0
        if failed_batches >= _FAILED_BATCH_LIMIT:
            raise RuntimeError(
                f"连续 {_FAILED_BATCH_LIMIT} 批没有有效译文，已停止后续请求。"
                "请查看 translation-quality.json 后修正模型或模板。"
            )
    # A control-only run (including a retry) still needs its review list.
    if keys and not valid and not all(row["reason"] == "control" for row in quality) and not any(
        value and value != src and (eligible_keys is None or src in eligible_keys)
        and _quality_reason(src, value) is None for src, value in data.items()
    ):
        if any(row["reason"] == "control" for row in quality):
            raise RuntimeError("控制符校验未通过，尚无可写入的译文。请查看 translation-quality.json。")
        raise RuntimeError("仅收到与原文相同的短标签，尚无可写入的译文。请查看 translation-quality.json。")
    _write_quality_report(dest, quality, len(keys))
    print(f"done filled={valid} attention={attention} total={scope_total}")
    return data


def main() -> int:
    argv = list(sys.argv[1:])
    engine = None
    argv, jsonl = local_qwen.take_flag(argv, "--progress-jsonl")
    local_qwen.enable_progress(jsonl)
    if "--local" in argv:
        engine = "local"
        argv = [a for a in argv if a != "--local"]
    if len(argv) < 1:
        print("usage: translate_direct.py [--local] src.json [dst.json]", file=sys.stderr)
        return 2
    src = Path(argv[0])
    dst = Path(argv[1]) if len(argv) > 1 else src
    data = json.loads(src.read_text(encoding="utf-8-sig"))
    if not isinstance(data, dict):
        print("translation file is not a JSON object", file=sys.stderr)
        return 1
    translate_mapping(data, dst, engine=engine)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
