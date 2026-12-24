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
from typing import Any, Mapping

import local_qwen

CONF = Path(r"D:\grok\MTool\Tool\plugins\deepseek_config.json")
CHUNK = 20
_FAILED_BATCH_LIMIT = 3
_ENGINE_PLACEHOLDER_RE = re.compile(
    r"\\(?:[cCnNiIvV]|msgev)\[[^\]]*\]"  # RPG Maker control codes
    r"|@@RPG\d+@@"  # protected local-model control-code placeholders
    r"|\{\{[^{}]+\}\}|\{(?:\d+|[A-Za-z_][\w.-]*)\}"  # template placeholders
    r"|%(?:\d+\$)?[sdif]|%\([^)]+\)[sdif]"  # printf placeholders
    r"|<[/!]?[A-Za-z][^<>]{0,80}>"  # engine markup tags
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
        if contexts and any(item is not None for item in contexts):
            options["contexts"] = contexts
        return local_qwen.translate_chat(
            url,
            key,
            model,
            texts,
            local_qwen.game_source_prompt(local_qwen.GAME_SYSTEM, source_language),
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
    last_exc: Exception | None = None
    for attempt in range(4):
        try:
            options: dict[str, Any] = {"engine": engine, "glossary": glossary, "source_language": source_language}
            if contexts and any(item is not None for item in contexts):
                options["contexts"] = contexts
            return call(url, key, model, batch, **options)
        except Exception as exc:  # noqa: BLE001
            last_exc = exc
            wait = 2 ** attempt
            print(f"retry {attempt+1} after {wait}s: {type(exc).__name__}: {exc}")
            time.sleep(wait)
    assert last_exc is not None
    raise last_exc


def _quality_reason(source: str, translation: Any) -> str | None:
    value = "" if translation is None else str(translation)
    if not value.strip():
        return "empty"
    if value.strip() == str(source).strip():
        return "echo"
    if Counter(_ENGINE_PLACEHOLDER_RE.findall(str(source))) != Counter(_ENGINE_PLACEHOLDER_RE.findall(value)):
        return "placeholder"
    if not local_qwen.translation_ok(source, value):
        return "invalid"
    return None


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


def _eta_message(done: int, total: int, valid: int, attention: int, started: float) -> str:
    elapsed = max(0.001, time.monotonic() - started)
    remaining = max(0, total - done)
    seconds = int(round(elapsed * remaining / max(done, 1)))
    return f"已处理 {done}/{total}，有效 {valid}，待复核 {attention}，预计剩余 {seconds} 秒"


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


def translate_mapping(
    data: dict[str, str],
    dest: Path,
    *,
    engine: str | None = None,
    eligible_keys: set[str] | None = None,
    source_language: str = "Japanese",
    contexts: Mapping[str, Any] | None = None,
    separate: set[str] | None = None,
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
    quality: list[dict[str, str]] = []
    started = time.monotonic()
    keys = _coverage_first_batch(keys, chunk)
    failed_batches = 0
    # Even without explicit context, adjacent items in the same request can
    # fix a short line to the first event's meaning. Ask for its base alone.
    separate = separate or set()
    ordinary = [src for src in keys if src not in separate]
    batches = [ordinary[i:i + chunk] for i in range(0, len(ordinary), chunk)]
    batches.extend([src] for src in keys if src in separate)
    for i, batch in enumerate(batches):
        batch_contexts = [contexts.get(source) if contexts else None for source in batch]
        batch_options: dict[str, Any] = {
            "engine": kind, "glossary": glossary, "source_language": source_language,
        }
        if kind == "local" and any(item is not None for item in batch_contexts):
            batch_options["contexts"] = batch_contexts
        try:
            out = _call_with_retry(url, key, model, batch, **batch_options)
        except Exception as exc:  # noqa: BLE001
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
        for src_text, dst_text in zip(batch, out):
            reason = _quality_reason(src_text, dst_text)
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
        done += len(batch)
        dest.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"progress {done}/{len(keys)}")
        local_qwen.emit(
            "progress", "translate", done=done, total=len(keys),
            empty=missing_responses,
            message=_eta_message(done, len(keys), valid, attention, started),
        )
        _write_quality_report(dest, quality, len(keys))
        batch_valid = any(row["state"] == "valid" for row in quality[-len(batch):])
        if i == 0 and not batch_valid:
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
