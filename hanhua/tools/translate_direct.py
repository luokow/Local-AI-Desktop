# Translate ManualTransFile.json.
# Default: Aliyun qwen-mt-plus from MTool config (unchanged).
# --local: Local AI chat Qwen on 127.0.0.1:18135. Never prints API keys.
from __future__ import annotations

import hashlib
import json
import os
import re
import sys
import tempfile
import time
from collections import Counter
from contextlib import nullcontext
from pathlib import Path
from typing import Any, Callable, Mapping

import local_qwen
import actor_names
from translation_memory import file_revision, fingerprint

CONF = local_qwen.mtool_config()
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


class MalformedGameReply(str):
    """A live reply that cannot be assigned safely to its requested entry."""


class UnalignedGameReply(MalformedGameReply):
    """A nonempty response with a line mismatch, never usable as a translation."""


def _unaligned(source, reply):
    if (reply.strip() and reply.strip() != source.strip() and local_qwen._HAN_RE.search(reply)
            and not local_qwen.payload_problem(source, reply)
            and Counter(_TEMPLATE_RE.findall(source)) == Counter(_TEMPLATE_RE.findall(reply))):
        return UnalignedGameReply()
    return MalformedGameReply()


def cloud_config_path() -> Path:
    env = str(os.environ.get("HANHUA_CLOUD_CONFIG") or "").strip()
    if env:
        return Path(env)
    return CONF


def load_upstream():
    if "HANHUA_API_SCOPE" in os.environ:
        from workspace_api import upstream
        return upstream(cloud_config_path(), os.environ["HANHUA_API_SCOPE"])
    if "HANHUA_API_BATCH" in os.environ:
        from workspace_api import ApiFailure
        raise ApiFailure("汉化 API 缺少本次确认的连接，未发送请求。", disposition="unsent")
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
        return result

    def aligned(rows: list[str]) -> bool:
        return len(rows) == len(visible) and all(
            row and local_qwen.same_game_controls(parts[i], row) for i, row in zip(visible, rows)
        )

    def rejected(rows: list[str]) -> str:
        # A complete reply may have the right controls globally but put
        # a name on the wrong line. Never write it or infer its position.
        if len(rows) == len(visible) and all(rows) and local_qwen._CODE_RE.search(source):
            reply = "\n".join(rows)
            plain = local_qwen._CODE_RE.sub("", reply)
            original = local_qwen._CODE_RE.sub("", source)
            if (local_qwen._HAN_RE.search(plain) and plain.strip() != original.strip()
                    and Counter(_TEMPLATE_RE.findall(source)) == Counter(_TEMPLATE_RE.findall(reply))
                    and local_qwen.translation_ok(original, plain)):
                return local_qwen.RejectedGameControls()
        return _unaligned(source, "\n".join(rows))

    if not aligned(values):
        # A physical line may be only a predicate whose subject is on the
        # preceding line. Keep the *whole* entry on a single prompt line.
        # Never reinterpret an existing game escape or guess a missing row.
        if r"\n" in source:
            return rejected(values)
        retry = retry_entry(r" \n ".join(parts[i].strip() for i in visible))
        if isinstance(retry, local_qwen.RejectedGameControls) or not retry.strip():
            return retry
        if r"\n" in retry:
            if r"\\n" in retry or _LINE_BREAK.search(retry):
                return _unaligned(source, retry)
            values = [part.strip() for part in retry.split(r"\n")]
        else:
            values = [part.strip() for part in retry.splitlines()]
        if not aligned(values):
            return rejected(values)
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
                return MalformedGameReply()
            return values[0] if len(values) == 1 else MalformedGameReply()

        return _restore_game_lines(text, translate_one(text), translate_one)

    for i, text in enumerate(texts):
        if _LINE_BREAK.search(text):
            result[i] = multiline(i, text)
    return result


def call(
    url: str, key: str, model: str, texts: list[str], *, engine: str,
    glossary: str = "", source_language: str = "Japanese", contexts: list[Any] | None = None,
    mt_examples: list[dict[str, str]] | None = None, mt_domain: str = "",
) -> list[str]:
    managed = getattr(key, "protocol", None)
    mt = managed == "QwenMt" if managed else local_qwen.is_qwen_mt(model)
    if (mt_examples or mt_domain) and (engine == "local" or managed != "QwenMt"):
        raise ValueError("例句和领域提示仅支持已选择的 Qwen-MT 协议。")
    terms = local_qwen.glossary_terms(glossary, texts) if engine != "local" else []
    if engine == "local" or not mt:
        options: dict[str, Any] = {
            "timeout": local_qwen.TIMEOUT if engine == "local" else 180,
            "glossary": glossary,
            "source_language": source_language,
        }
        if engine != "local":
            options["retry_terms"] = False
            options["glossary"] = "\n".join(f"{t['source']} = {t['target']}" for t in terms)
        system = local_qwen.game_source_prompt(local_qwen.GAME_SYSTEM, source_language)
        if engine == "local" and local_qwen.is_galtransl_model(model) and any(map(_LINE_BREAK.search, texts)):
            def request(lines: list[str], indices: list[int]) -> list[str]:
                selected = [contexts[i] if contexts and i < len(contexts) else None for i in indices]
                return local_qwen.translate_chat(url, key, model, lines, system, **options,
                                                 contexts=selected if any(x is not None for x in selected) else None)
            # A standalone picture style is formatting, not a sentence. Keep
            # the exact prefix locally so omission cannot shift the reply.
            bodies = list(texts)
            prefixes = {}
            for i, ctx in enumerate((contexts or [])[:len(texts)]):
                loc = ctx.get("location") if isinstance(ctx, dict) else None
                if not isinstance(loc, dict) or loc.get("kind") != "plugin_text":
                    continue
                match = re.match(r"^[ \t　]*\\(?i:ps|fs)\[\d+\][ \t　]*(?:\r\n?|\n)\s*", texts[i])
                if match and match.end() < len(texts[i]):
                    prefixes[i] = match[0]
                    bodies[i] = texts[i][match.end():]
            result = _sakura_game_batch(bodies, request)
            for i, prefix in prefixes.items():
                if not result[i].strip():
                    continue
                if (not local_qwen.same_game_controls(bodies[i], result[i])
                        and not local_qwen.payload_problem(bodies[i], result[i])):
                    result[i] = local_qwen.RejectedGameControls()
                elif not _LINE_BREAK.search(bodies[i]) and _LINE_BREAK.search(result[i]):
                    result[i] = MalformedGameReply()
                else:
                    result[i] = prefix + result[i]
            return result
        if engine == "local" and contexts and any(item is not None for item in contexts):
            options["contexts"] = contexts
        return local_qwen.translate_chat(
            url,
            key,
            model,
            texts,
            system,
            **options,
        )
    payload = local_qwen.mt_payload(model, texts, terms=terms)
    payload["translation_options"]["source_lang"] = source_language
    if mt_examples:
        if (not isinstance(mt_examples, list) or any(not isinstance(row, dict) or set(row) != {"source", "target"}
                or any(not isinstance(row[k], str) or not row[k].strip() for k in ("source", "target"))
                for row in mt_examples)):
            raise ValueError("请填写完整的原文和译文例句。")
        payload["translation_options"]["tm_list"] = mt_examples
    if mt_domain:
        if not isinstance(mt_domain, str):
            raise ValueError("领域提示无效。")
        payload["translation_options"]["domains"] = mt_domain
    data = local_qwen.post_chat(url, payload, key, timeout=180)
    return local_qwen.parse_reply(local_qwen.message_text(data), len(texts))


def _call_with_retry(
    url: str, key: str, model: str, batch: list[str], *, engine: str,
    glossary: str = "", source_language: str = "Japanese", contexts: list[Any] | None = None,
) -> list[str]:
    options: dict[str, Any] = {"engine": engine, "glossary": glossary, "source_language": source_language}
    if contexts and any(item is not None for item in contexts):
        options["contexts"] = contexts
    if engine != "local" or getattr(key, "protocol", None):
        return call(url, key, model, batch, **options)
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


def _translated_turn(source: str, value: str, locations) -> bool:
    """An unchanged MV nameplate can trip the OCR copy detector on a short reply."""
    name, _, body = source.partition("\n")
    title, _, rendered = value.partition("\n")
    if (name != title or not re.fullmatch(r"[一-鿿]{3,10}", name)
            or not local_qwen.has_hiragana(body) or not local_qwen._HAN_RE.search(rendered)
            or not local_qwen.is_kanji_transliteration(source, value)):
        return False
    if not any(loc.get("kind") == "speaker" or loc.get("kind") == "db"
               and loc.get("file") in ("Actors.json", "Enemies.json") and loc.get("field") == "name"
               for loc in locations.get(name, ())):
        return False
    return (len(body.splitlines()) == len(rendered.splitlines())
            and _quality_reason(body, rendered) is None)


def _quality_reason(source: str, translation: Any, *, structured_game_text: bool = False, actor_name: bool = False,
                    actor_runtime: bool = False, dialogue_contexts=None) -> str | None:
    if isinstance(translation, MalformedGameReply):
        return "malformed"
    value = "" if translation is None else str(translation)
    if not value.strip():
        return "empty"
    if value.strip() == str(source).strip():
        return "echo"
    if (not local_qwen.same_game_controls(str(source), value)
            or Counter(_ENGINE_PLACEHOLDER_RE.findall(str(source))) != Counter(_ENGINE_PLACEHOLDER_RE.findall(value))):
        return "placeholder"
    if not local_qwen.translation_ok(source, value, structured_game_text=structured_game_text) and not (
        dialogue_contexts and _translated_turn(source, value, dialogue_contexts)
    ):
        return "invalid"
    if actor_runtime and actor_names.runtime_actor_text_problem(source, value):
        return "actor_name"
    if actor_name and actor_names.pronoun_name(value):
        return "actor_name"
    return None


def ambiguous_label(row: dict[str, str]) -> bool:
    """Identical Han labels are weak evidence about model health, never a verified translation."""
    text = row["source"].strip()
    return (row["reason"] == "echo" and 0 < len(text) <= 12
            and re.search(r"[\u4e00-\u9fff]", text) is not None
            and re.fullmatch(r"[A-Z0-9 \-\u4e00-\u9fff]+", text) is not None)


def _source_repetition(source: str, value: str) -> bool:
    """A translated sustained sound can straddle the repetition cutoff.
    Only excuse the batch stop, never the rejection or writeback check.
    """
    runs = local_qwen._REPEAT_RE
    if not local_qwen.is_repetition_hallucination(value, source):
        return False
    left, right = source.splitlines(), value.splitlines()
    if len(left) != len(right):
        return False
    for a, b in zip(left, right):
        original = [len(m[0]) for m in runs.finditer(a)]
        translated = [len(m[0]) for m in runs.finditer(b)]
        if len(original) != len(translated) or any(abs(x-y) > 1 for x, y in zip(original, translated)):
            return False
    src, dst = runs.sub("", source).strip(), runs.sub("", value).strip()
    return bool(src and dst != src and local_qwen._HAN_RE.search(dst) and local_qwen.translation_ok(src, dst))


def _review_only(row, context, local_game):
    """Content rejected by the local game validator is not an outage."""
    if row["reason"] == "control":
        return True
    if not local_game:
        return False
    if row["reason"] in ("invalid", "actor_name"):
        source, value = row["source"], row["translation"]
        return not local_qwen.payload_problem(source, value) or _source_repetition(source, value)
    if row["reason"] == "echo":
        loc = context.get("location") if isinstance(context, dict) else None
        # Event identifiers frequently have no translatable words. An echo
        # in ordinary dialogue remains a signal of an unusable model.
        return ambiguous_label(row) or isinstance(loc, dict) and loc.get("kind") in {"eventName", "ceName"}
    return False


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
        verse=kind in ("message","choice","scroll","plugin_text")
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


def _control_prompt(source: str, glossary: str, *, multiline=False):
    """One local review line only. Use ordinary protection for ambiguous input."""
    if ((not multiline and re.search(r"[\r\n]", source)) or re.search("[ABXYZＡＢＸＹＺ「」“”]", source + glossary)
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


_PAUSE = re.compile(r"(\r\n|[\r\n「」“”]|(?:\\[|.!<>^{}])+)")  # one fixed boundary, even for a run of waits
_COLOUR_CHANGE = re.compile(r"\\[Cc]\[([0-9]+)\]")
_INLINE = re.compile(r"\\([CcNnVvPp])\[([0-9]+)\](?:\\[Ii]\[[0-9]+\])?")
_TAG = re.compile(r"[ABXYZ「」]")
_ORDINAL = re.compile(r"(?<!\\)(\\[Vv]\[\d+\])(回|日|年|人|個|冊)目")
_ORDINAL_UNITS = {"回": "次回", "日": "天日", "年": "年", "人": "位人", "個": "个", "冊": "本册"}
_COLOUR_SPAN = re.compile(r"\\[Cc]\[[1-9]\d*\][^\r\n]*?\\[Cc]\[0\]")


def lost_uncoloured_text(source, value):
    """A translated label on its own can pass the control and length checks while losing the instruction."""
    if not value or not _COLOUR_SPAN.search(source):
        return False
    def outside(line):
        return local_qwen._CODE_RE.sub("", _COLOUR_SPAN.sub("", line))
    for before, after in zip(source.splitlines(), value.splitlines()):
        if not _COLOUR_SPAN.search(before):
            continue
        # The verb may move from after the highlighted noun to before it.
        if (len(re.findall(r"[ぁ-ゖァ-ヺ一-鿿]", outside(before))) >= 2
                and not re.search(r"[^\W\d_]", outside(after))):
            return True
    return False


def runtime_ordinals(source, value):
    """Only move a stranded 第 for the unique runtime counter explicitly marked ordinal in Japanese."""
    if not value or "第" not in value or "目" not in source or not local_qwen.same_game_controls(source, value):
        return value
    for code, unit in _ORDINAL.findall(source):
        if source.count(code) != 1 or value.count(code) != 1:
            continue
        allowed = _ORDINAL_UNITS[unit]
        stranded = r"(?<![第\\])" + re.escape(code) + r"[ 　]*第[ 　]*([" + allowed + r"])(?=的|[。！？，、：\s]|$)"
        value = re.sub(stranded, lambda m: "第" + code + ("次" if unit == "回" else m[1]), value)
    return value


def _display_parts(source):
    """Odd parts are fixed in the game. MV colour changes remain in force until the next change."""
    parts = []
    for i, part in enumerate(_PAUSE.split(source)):
        if i % 2:
            parts.append(part)
            continue
        changes = list(_COLOUR_CHANGE.finditer(part))
        pos = cursor = 0
        while pos < len(changes):
            change = changes[pos]
            # A complete emphasis inside a clause can still move with its noun.
            # Everything else is a state transition, including leading resets,
            # nonzero-to-nonzero switches, and a colour spanning physical rows.
            if (change[1].strip("0") and pos + 1 < len(changes)
                    and not changes[pos + 1][1].strip("0")
                    and part[change.end():changes[pos + 1].start()].strip()):
                pos += 2
                continue
            parts.extend((part[cursor:change.start()], change[0]))
            cursor = change.end()
            pos += 1
        parts.append(part[cursor:])
    return parts


def _display_plan(source, glossary):
    """Keep line breaks, state changes and waits local. Expose only complete spans and distinct slots."""
    if (r"\\" in source or _TEMPLATE_RE.search(source) or local_qwen._GAL_GAME_ID.search(source)
            or not local_qwen._CODE_RE.search(source)):
        return None
    parts = _display_parts(source)
    rows = []
    palette = {"N": iter("AB"), "V": iter("XYZ")}
    palette["P"] = palette["N"]
    for index in range(0, len(parts), 2):
        text = parts[index].strip()
        # Hide the icon with its opening colour, never as a movable variable.
        # A standalone icon has no independently checkable end of its label.
        if len(local_qwen._ITEM_ICON.findall(text)) != len(local_qwen._ITEM_SPAN.findall(text)):
            return None
        plain = _INLINE.sub("", text)
        if "\\" in plain or local_qwen._RPG_SLOT_RE.search(plain):
            return None
        # A runtime name alone, punctuation or a counter with a shared written
        # unit needs no generated words. Keep its original escapes byte for byte.
        if not re.search(r"[^\W\d_]", plain) or (
                re.search(r"\\[Vv]\[\d+\]", text) and re.fullmatch(r"\s*[分秒年月日人点]\s*[!！。]*", plain)):
            continue
        marks = []
        colour = False
        for token in _INLINE.finditer(text):
            kind = token[1].upper()
            if kind == "C":
                if colour == bool(token[2].strip("0")):
                    return None
                colour = not colour
                mark = "「" if colour else "」"
            else:
                mark = next(palette[kind], None)
                if not mark or mark in glossary:
                    return None
            marks.append((mark, token[0]))
        if colour or re.search("[ABXYZＡＢＸＹＺ]", plain):
            return None
        labels = iter(marks)
        masked = _INLINE.sub(lambda _: next(labels)[0], text)
        rows.append((index, masked, marks))
    return (parts, rows) if rows else None


def _repeated_controls(source):
    # A long wait or several formatted counters can turn a short panel into
    # dozens of consecutive @@RPG...@@ tokens and cause decoder loops.
    count = len(local_qwen._CODE_RE.findall(source))
    if count >= 2 and _COLOUR_CHANGE.search(source) and any(
            _COLOUR_CHANGE.fullmatch(item) for item in _display_parts(source)[1::2]):
        return True
    return count >= 4 and bool(re.search(r"(?:\\[|.]){4}|^\s*[\r\n]|\\[{}]", source)
                               or count >= 8 and re.search(r"\\[|.Vv]", source))


def _same_display_counts(masked, value):
    """Keep each number with its own counter, even when two values are equal."""
    def numbers(text):
        return list(re.finditer(r"(\d+)(?=\s*(.?))", text.translate(local_qwen._FULLWIDTH_DIGITS)))
    left, right = numbers(masked), numbers(value)
    if [m[1] for m in left] != [m[1] for m in right]:
        return False
    for a, b in zip(left, right):
        if a[2] in ("回", "分", "秒") and (not b[2] or b[2] not in local_qwen._COUNT_CLASSES[a[2]]):
            return False
    return True


def _restore_display_row(masked, value, marks):
    if _LINE_BREAK.search(value):
        return None
    if re.search("[『』]", value) and not re.search("[『』]", masked):
        if re.search("[「」“”]", value) or not any(tag == "「" for tag, _ in marks):
            return None
        value = value.translate(str.maketrans("『』", "「」"))
    elif re.findall("[『』]", masked) != re.findall("[『』]", value):
        return None
    text = value.strip().translate(str.maketrans("ＡＢＸＹＺ“”", "ABXYZ「」"))
    if (not text or "\\" in text or _ENGINE_PLACEHOLDER_RE.search(text) or local_qwen._GAL_GAME_ID.search(text)
            or _TAG.findall(text) != [tag for tag, code in marks]
            or not _same_display_counts(masked, text)
            or re.search(r"[a-zA-Z0-9_][ABXYZ]|[ABXYZ][a-zA-Z0-9_]", text)):
        return None
    for before, after in zip(re.findall("「(.*?)」", masked), re.findall("「(.*?)」", text)):
        if (not re.search(r"\w", after) or (re.search("[。！？!?]$", after) and not re.search("[。！？!?]$", before))
                or (before in text and before not in after)
                or not _same_display_counts(before, after)):
            return None
    for tag, code in marks:
        if code[1].upper() != "V":
            continue
        unit = masked.partition(tag)[2].lstrip()[:1]
        if unit in local_qwen._COUNT_CLASSES:
            suffix = text.partition(tag)[2].lstrip()
            allowed = local_qwen._COUNT_CLASSES[unit]
            if unit in _ORDINAL_UNITS and tag + unit + "目" in masked:
                allowed += _ORDINAL_UNITS[unit]
                suffix = suffix.removeprefix("第").lstrip()
            if not suffix or suffix[0] not in allowed:
                return None
    if re.search(r"[^\W\d_]", _TAG.sub("", masked)) and not re.search(r"[^\W\d_]", _TAG.sub("", text)):
        return None
    codes = iter(marks)
    return _TAG.sub(lambda _: next(codes)[1], text)


def _translate_display_plan(url, key, model, source, context, glossary, plan, *, first_attempt=False):
    parts, rows = plan
    masked = "\n".join(row[1] for row in rows)
    hint = "逐行翻译，不合并。保留原有的「」强调范围，A、B 代表人名，X、Y、Z 代表变量，原有代号逐行保留，不要新增。"
    if local_qwen._ITEM_ICON.search(source):
        hint += "标出的物品只保留物品名称，动作放在标记之外。"
        context = {}
    values = local_qwen.translate_chat(url, key, model, [masked], local_qwen.GAME_SYSTEM, glossary=glossary,
        contexts=[{"复核": hint, **context}], temperature=0, max_tokens=min(2048, max(128, 4 * len(masked) + 64)))
    if len(values) != 1 or not values[0] or not values[0].strip():
        return ""
    value = values[0]
    if local_qwen.payload_problem(masked, value):
        return MalformedGameReply()
    lines = value.splitlines()
    if len(lines) != len(rows):
        return _unaligned(masked, value)
    restored = [_restore_display_row(prompt, line, marks) for (_, prompt, marks), line in zip(rows, lines)]
    failed = [i for i, translated in enumerate(restored) if translated is None]
    if (first_attempt and 0 < len(failed) < len(rows)
            and any(re.search(r"\d+\s*[回分秒]", rows[i][1]) for i in failed)
            and all(re.search(r"\d", rows[i][1]) or not re.search(r"\w", lines[i]) for i in failed)):
        # Independently aligned counters may have become words, or a predicate
        # may have vanished. Never join a missing row to a neighbour by position.
        retry = "\n".join(rows[i][1] for i in failed)
        hint = "只译以下各行。保留阿拉伯数字、各自的单位和「」范围，不能省去谓语，逐行对应。"
        try:
            extra = local_qwen.translate_chat(url, key, model, [retry], local_qwen.GAME_SYSTEM,
                contexts=[{"复核": hint}], glossary=glossary, temperature=0,
                max_tokens=min(2048, max(128, 4 * len(retry) + 64)))
        except (ValueError, OSError, RuntimeError, TimeoutError):
            extra = []
        if (len(extra) == 1 and extra[0] and not local_qwen.payload_problem(retry, extra[0])
                and len(extra[0].splitlines()) == len(failed)):
            for i, line in zip(failed, extra[0].splitlines()):
                _, prompt, marks = rows[i]
                restored[i] = _restore_display_row(prompt, line, marks)
    previous = None
    for (index, prompt, marks), translated in zip(rows, restored):
        if translated is None:
            return local_qwen.RejectedGameControls()
        if previous and _COLOUR_CHANGE.fullmatch(parts[index - 1]):
            prior_index, prior_prompt, prior_value = previous
            if (index == prior_index + 2 and prompt != prior_prompt and translated == prior_value):
                return local_qwen.RejectedGameControls()
        previous = index, prompt, translated
        original = parts[index]
        parts[index] = original[:len(original)-len(original.lstrip())] + translated + original[len(original.rstrip()):]
    result = "".join(parts)
    if (not local_qwen.same_game_controls(source, result) or lost_uncoloured_text(source, result)
            or not local_qwen.game_icon_scope_ok(source, result, glossary)):
        return local_qwen.RejectedGameControls()
    return runtime_ordinals(source, result)


_CHOICE_NOTE = re.compile(r"([^()（）\r\n]*?)[ 　]*([（(]([^()（）\r\n]+)[）)])[ 　。！？!?…]*")


def missing_choice_action(source, value, terms=()):
    """Identify an instruction reduced to its parenthetical aside, only at a choice location."""
    if not value or not isinstance(value, str):
        return None
    original = _CHOICE_NOTE.fullmatch(source.strip())
    result = _CHOICE_NOTE.fullmatch(value.strip())
    if not original or not result or result[1].strip():
        return None
    action = original[1].strip()
    visible = local_qwen._CODE_RE.sub("", action)
    if (len(re.findall("[ぁ-ゖァ-ヺ一-鿿]", visible)) < 2 or not re.search("[ぁ-ゖ]", visible)
            or any(t["target"] and t["target"] in value for t in local_qwen.matched_terms(source, terms))):
        return None
    note = original[2] if result[3].strip() == original[3].strip() else result[2]
    return action, note


def _recover_choice_action(url, key, model, source, context, glossary, missing):
    """Retry the missing phrase once. The aside cannot stand in for it again."""
    import translation_memory
    import rm_embed
    action, note = missing
    if _ENGINE_PLACEHOLDER_RE.search(source) or rm_embed.visible_kana(note):
        return None
    try:
        reply = local_qwen.translate_chat(url, key, model, [action], local_qwen.GAME_SYSTEM,
            glossary=glossary, contexts=[{"复核":"只翻译这个选项的动作，不添加括注。", **context}], temperature=0)
    except (ValueError, OSError, RuntimeError, TimeoutError):
        return None
    text = reply[0].strip() if len(reply) == 1 and isinstance(reply[0], str) else ""
    if (not local_qwen._HAN_RE.search(text) or text.strip(" 。！!？?…") == note[1:-1].strip()
            or re.search("[()（）]", text) or _LINE_BREAK.search(text)
            or local_qwen._GAL_GAME_ID.search(text) or rm_embed.visible_kana(text)
            or _quality_reason(action, text) or translation_memory.warnings(action, text)):
        return None
    result = text + note
    if _quality_reason(source, result) or translation_memory.warnings(source, result):
        return None
    return result


def _speaker_body(source, value, locations):
    """An exact, separate name over direct speech can remain pending independently of the body."""
    if not value or "\n" not in source or "\n" not in value or not locations:
        return False
    import rm_embed
    import rm_name_consistency
    import rm_text_review
    import translation_memory
    places = locations.get(source)
    if not places or not all(p.get("kind") == "message" for p in places):
        return False
    name, body = source.split("\n", 1)
    title, rendered = value.split("\n", 1)
    plate = rm_name_consistency._PLATE.fullmatch(name)
    if (not plate or not re.fullmatch("[ァ-ヺー]{3,10}", plate[1]) or title != name
            or rm_embed.visible_kana(rendered) or not local_qwen._HAN_RE.search(rendered)
            or local_qwen._GAL_GAME_ID.search(value) or not rm_text_review.writable(source, value)
            or _restore_game_lines(source, value, lambda _: "") != value
            or _quality_reason(body, rendered, actor_runtime=True)
            or translation_memory.warnings(body, rendered) or rm_text_review.display_warnings(body, rendered)
            or (re.search(r"ない[。！？!?」』]", body) and not re.search("[不无没未别勿莫难]", rendered))
            or not local_qwen.game_icon_scope_ok(body, rendered)):
        return False
    quoted = r"「.+」|『.+』|“.+”"
    return all(re.fullmatch(quoted, local_qwen._CODE_RE.sub("", text).strip(), re.S)
               for text in (body, rendered))


def _same_speaker_evidence(source, value, items, locations, protected):
    """Do not turn another page's vote into a name for this page."""
    def scope(text):
        return {(p.get("file"), p.get("owner"), tuple(p.get("face") or ()), p.get("speaker"))
                for p in locations.get(text, ()) if p.get("kind") == "message"}
    pages = scope(source)
    if len(locations[source]) != 1 or len(pages) != 1 or not all(next(iter(pages))[:2]):
        return False
    def split(text):
        head, _, body = local_qwen._CODE_RE.sub("", text).partition("\n")
        return head.strip(), body.strip()
    name, body = split(source)
    expected = split(value)[0]
    turns = set()
    for other, label in items.items():
        if other in protected or not label or scope(other) != pages:
            continue
        head, speech = split(other)
        if (head == name and split(label)[0] == expected and speech != body
                and re.fullmatch(r"「.+」|『.+』|“.+”", speech, re.S)):
            turns.add(speech)
    return len(turns) >= 2


def _recover_display_text(url, key, model, source, context, glossary, *, mode, actor_runtime, contexts,
                          allow_pending_name=False):
    """One isolated attempt, retaining the original rejection on any uncertainty."""
    from rm_embed import visible_kana
    import translation_memory
    if mode == "control":
        plan = _display_plan(source, glossary)
        if not plan:
            return None
    try:
        if mode == "control":
            result = _translate_display_plan(url, key, model, source, context, glossary, plan)
        else:
            hint = ("保留原句和语气，用简短的中文拟声表达持续声音，不要扩写或连续重复。" if mode == "sound"
                    else "将整段译成简体中文，片假名词也译成中文，保持每行对应。")
            values = local_qwen.translate_chat(url, key, model, [source], local_qwen.GAME_SYSTEM,
                glossary=glossary, contexts=[{"复核": hint, **context}], temperature=0)
            result = values[0] if len(values) == 1 else ""
    except (ValueError, OSError, RuntimeError, TimeoutError):
        return None
    if allow_pending_name and _speaker_body(source, result, contexts):
        return result
    if (not result or visible_kana(result) or local_qwen._GAL_GAME_ID.search(result)
            or local_qwen.payload_problem(source, result)
            or lost_uncoloured_text(source, result)
            or not local_qwen.game_icon_scope_ok(source, result, glossary)
            or not local_qwen.same_game_controls(source, result)):
        return None
    # Never reconstruct missing lines from neighbouring text or move a marker.
    result = _restore_game_lines(source, result, lambda _: "")
    if (not result or _quality_reason(source, result, actor_runtime=actor_runtime, dialogue_contexts=contexts)
            or translation_memory.warnings(source, result) or not local_qwen._HAN_RE.search(result)):
        return None
    return result


def _mapping_changed() -> RuntimeError:
    if os.environ.get("LOCALAI_REVIEW_LANGUAGE") == "en":
        return RuntimeError("The translation table or review decisions changed. Reopen the task to review them.")
    return RuntimeError("译表或复核决定已变化，请重新打开任务核对。")


def _mapping_version(dest: Path, initial: dict[str, str] | None = None):
    """A review-only change can protect a blank row without changing the table."""
    if dest.name != "ManualTransFile.json":
        return file_revision(dest), None
    from rm_text_review import _REVIEW
    from rm_version_bridge import PENDING
    if dest.with_name(PENDING).exists():
        raise _mapping_changed()
    review = file_revision(dest.with_name(_REVIEW))
    if initial is not None and dest.with_name("locations.json").is_file():
        # one_click_rm has already materialized this input. Compare and fingerprint
        # the same bytes. A standalone export may intentionally have another input.
        try:
            raw = dest.read_bytes()
            if json.loads(raw.decode("utf-8-sig")) != initial:
                raise _mapping_changed()
        except (OSError, ValueError):
            raise _mapping_changed() from None
        return hashlib.sha256(raw).hexdigest(), review
    return file_revision(dest), review


def _save_mapping(dest: Path, data: dict[str, str], expected, *, managed: bool = False):
    """Stage completely, then check both versions while holding the RPG review writer's lock."""
    text = json.dumps(data, ensure_ascii=False, indent=2)
    if not managed:
        text = text.replace("\n", os.linesep)  # Preserve the standalone writer's newlines.
    raw = text.encode("utf-8")
    work = dest.parent
    temp = None
    try:
        with tempfile.NamedTemporaryFile(dir=work, delete=False) as stream:
            temp = Path(stream.name)
            stream.write(raw)
            stream.flush()
            os.fsync(stream.fileno())
        guard = nullcontext()
        if dest.name == "ManualTransFile.json" and work.parent.name == "work" and (work / "source.txt").is_file():
            from game_texture_files import texture_access
            guard = texture_access(work.parent.parent / work.name, inspect_only=True)
        with guard:
            if _mapping_version(dest) != expected:
                raise _mapping_changed()
            if expected[0] is None and os.name == "nt":
                os.rename(temp, dest)  # Refuse a newly created file even after the check.
            else:
                os.replace(temp, dest)
        # Never adopt an intervening edit as our next base by rereading the path.
        return hashlib.sha256(raw).hexdigest(), expected[1]
    finally:
        if temp is not None:
            temp.unlink(missing_ok=True)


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
    game_locations: Mapping[str, list[dict[str, Any]]] | None = None,
    protected_names=(),
    resuming_game: bool = False,
    speaker_bodies: dict[str, str] | None = None,
    position_version: str | None = None,
) -> dict[str, str]:
    version = _mapping_version(dest, data if game_locations is not None else None)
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
    positions = None
    held = 0
    if getattr(key, "protocol", None) and "HANHUA_API_BATCH" in os.environ:
        from workspace_api import positions_for
        from workspace_api_positions import source_version
        positions = positions_for(dest.parent, key.scope, source_language, document=dest.name,
                                  source_version=position_version or source_version(data.keys()))
        pending = positions.pending(keys)
        held = len(keys) - len(pending)
        keys = pending
        if held:
            print(f"有 {held} 条已有 API 回执或结果待核，已跳过，不会自动重投。")
    done = 0
    valid = 0
    attention = 0
    same_labels = 0
    local_game = kind == "local" and source_language == "Japanese" and contexts is not None
    recover = local_game and defer_control_errors and not retry_controls and local_qwen.is_galtransl_model(model)
    if recover:
        import rm_embed
        terms = local_qwen.local_terms(glossary)
    samples = [] if local_game else None
    quality: list[dict[str, str]] = []
    pending_speakers = set()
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
    protected = set()
    if recover:
        for src in keys:
            if not _repeated_controls(src):
                continue
            ctx = contexts.get(src)
            loc = ctx.get("location") if isinstance(ctx, dict) else None
            locations = (game_locations or {}).get(src) or [loc]
            if all(isinstance(p, dict) and p.get("kind") in rm_embed.DISPLAY_TEXT for p in locations):
                protected.add(src)
        separate = separate.union(protected)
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
    release_work = None
    if positions and "released" in positions.items.values():
        if dest.name == "ManualTransFile.json":
            release_work = dest.parent
        elif position_version is not None:
            release_work = dest.parent.parent
    for batch in batches:
        if _mapping_version(dest) != version:
            raise _mapping_changed()
        if positions:
            if release_work is not None:
                from api_reply_recovery import check_released_batch
                try:
                    check_released_batch(positions, release_work, batch, game_locations)
                except (OSError, ValueError):
                    raise _mapping_changed() from None
            # A later extraction may match every string but change who says it.
            evidence = ({text: fingerprint(game_locations.get(text, [])) for text in batch}
                        if game_locations is not None else None)
            positions.change(batch, "unknown", evidence=evidence)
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
        plan = (_display_plan(batch[0], batch_options["glossary"])
                if batch[0] in protected and not local_qwen._ITEM_ICON.search(batch[0]) else None)
        try:
            if plan:
                out = [_translate_display_plan(url, key, model, batch[0], batch_contexts[0] or {},
                                               batch_options["glossary"], plan, first_attempt=True)]
            else:
                inputs = [prompt[0]] if prompt else batch
                out = _call_with_retry(url, key, model, inputs, **batch_options)
                if prompt:
                    out = [_restore_controls(prompt[0], out[0], prompt[1])] if len(out) == 1 else [""]
        except Exception as exc:  # noqa: BLE001
            if kind != "local" or getattr(key, "protocol", None):
                if positions:
                    positions.failed(batch, exc)
                raise
            if plan:
                # Preserve the normal empty-batch stop and its saved checkpoint.
                if not isinstance(exc, (ValueError, OSError, RuntimeError, TimeoutError)):
                    raise
                out = [""]
            elif retry_controls and kind == "local":
                raise  # Already requested individually with transport retries.
            else:
                print(f"batch failed, trying one by one: {type(exc).__name__}: {exc}")
                out = []
            for one in ([] if plan else batch):
                try:
                    one_context = [contexts.get(one)] if contexts and kind == "local" else None
                    one_options: dict[str, Any] = {
                        "engine": kind, "glossary": glossary, "source_language": source_language,
                    }
                    if one_context and one_context[0] is not None:
                        one_options["contexts"] = one_context
                        if catalog_first:
                            one_options["glossary"] = game_advisor.batch_reference(data,contexts,[one],glossary)
                    values = _call_with_retry(url, key, model, [one], **one_options)
                    out.append(values[0] if len(values) == 1 else MalformedGameReply())
                except Exception as one_exc:  # noqa: BLE001
                    preview = one.replace("\n", " ")[:40]
                    print(f"skip {type(one_exc).__name__}: {preview}")
                    out.append(MalformedGameReply() if isinstance(one_exc, local_qwen.GaltranslLineCountError) else "")
        # A malformed JSON response can be shorter than the requested batch.
        # Keep its positional contract: every requested source receives a
        # report row and a retryable blank value rather than disappearing.
        out = list(out[:len(batch)]) + [MalformedGameReply()] * max(0, len(batch) - len(out))
        missing_responses = 0
        updates = {}
        for src_text, dst_text, context in zip(batch, out, batch_contexts):
            actor_runtime = bool(local_game and isinstance(context, dict) and context.get("runtime_actor_names"))
            if actor_runtime:
                repaired = actor_names.repair_runtime_actor_text(src_text, str(dst_text or ""))
                if repaired is not None:
                    dst_text = repaired
            location = context.get("location") if isinstance(context, dict) else None
            # An isolated fallback intentionally has no neighbours in its prompt.
            # It still belongs to a known display field for validation and retry.
            if not location and game_locations:
                locations = game_locations.get(src_text, ())
                if locations and all(p.get("kind") == "message" for p in locations):
                    location = {"kind": "message"}
            structured = (isinstance(location, dict) and location.get("kind") in
                          {"db", "terms", "termMessage", "system", "speaker"})
            actor_name = bool(local_game and isinstance(context, dict) and context.get("actor_name"))
            dialogue = local_game and isinstance(location, dict) and location.get("kind") == "message"
            can_defer_name = (recover and dialogue and src_text not in protected_names
                              and "\n" in src_text and not any(local_qwen.matched_terms(src_text, terms)))
            if recover and isinstance(location, dict) and location.get("kind") in rm_embed.DISPLAY_TEXT:
                dst_text = runtime_ordinals(src_text, dst_text)
            reason = _quality_reason(src_text, dst_text, structured_game_text=structured, actor_name=actor_name,
                                     actor_runtime=actor_runtime, dialogue_contexts=game_locations if dialogue else None)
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
            recovery = ""
            if plan:
                if not reason:
                    import translation_memory
                    if (rm_embed.visible_kana(dst_text) or translation_memory.warnings(src_text, dst_text)
                            or not local_qwen._HAN_RE.search(dst_text)):
                        reason = "invalid"
                    else:
                        recovery = "control_layout"
            elif recover and isinstance(location, dict) and location.get("kind") in rm_embed.DISPLAY_TEXT:
                if not reason and (lost_uncoloured_text(src_text, dst_text)
                                   or not local_qwen.game_icon_scope_ok(src_text, dst_text, batch_options["glossary"])):
                    reason = "control"
                # Retry only a recognizable, bounded layout. Never accept the
                # leaked context, nor turn a failed retry into service evidence.
                item_leak = (reason == "placeholder" and local_qwen._ITEM_ICON.search(src_text)
                             and local_qwen.payload_problem(src_text, dst_text) == "译文异常，含模型返回的记录")
                split_span = (isinstance(dst_text, UnalignedGameReply) and _COLOUR_SPAN.search(src_text))
                partial = (reason in (None, "invalid", "echo") and rm_embed.visible_kana(str(dst_text))
                           and not local_qwen.payload_problem(src_text, str(dst_text))
                           and not any(rm_embed.visible_kana(term["target"])
                                       for term in local_qwen.matched_terms(src_text, terms)))
                sound = reason == "invalid" and _source_repetition(src_text, str(dst_text))
                if partial and reason is None:
                    reason = "invalid"
                if partial or sound or reason == "control" or item_leak or split_span:
                    mode = "kana" if partial else "sound" if sound else "control"
                    replacement = _recover_display_text(
                        url, key, model, src_text, context or {}, batch_options["glossary"],
                        mode=mode, actor_runtime=actor_runtime,
                        contexts=game_locations if dialogue else None,
                        allow_pending_name=can_defer_name and mode == "control")
                    if replacement:
                        recovery = mode
                        dst_text, reason = replacement, None
            if (can_defer_name and reason in (None, "invalid") and rm_embed.visible_kana(dst_text)
                    and _speaker_body(src_text, dst_text, game_locations)):
                # Leave the usual corroborated-name pass its chance to finish the turn.
                pending_speakers.add(src_text)
                reason = "invalid"
            if recover and reason in (None, "invalid") and src_text not in protected_names:
                places = (game_locations or {}).get(src_text) or [location]
                if all(isinstance(p,dict) and p.get("kind") == "choice" for p in places):
                    missing = missing_choice_action(src_text, dst_text, terms)
                    if missing and not local_qwen.payload_problem(src_text, dst_text):
                        fixed = None if recovery or plan else _recover_choice_action(
                            url, key, model, src_text, context or {}, batch_options["glossary"], missing)
                        if fixed:
                            dst_text, reason, recovery = fixed, None, "choice_action"
                        else:
                            reason = "invalid"
            if reason is None:
                updates[src_text] = str(dst_text)
                valid += 1
                quality.append({"source": src_text, "translation": str(dst_text), "state": "valid", "reason": ""})
                if recovery:
                    quality[-1]["recovered"] = recovery
            else:
                if reason == "empty":
                    missing_responses += 1
                updates[src_text] = ""
                attention += 1
                quality.append({"source": src_text, "translation": "" if dst_text is None else str(dst_text), "state": "attention", "reason": reason})
                if local_game and structured and ambiguous_label(quality[-1]):
                    same_labels += 1
        done += len(batch)
        recent = quality[-len(batch):]
        try:
            version = _save_mapping(dest, {**data, **updates}, version, managed=positions is not None)
        except (OSError, RuntimeError) as exc:
            if positions is None or dest.name != "ManualTransFile.json":
                raise
            from workspace_api import ApiFailure, preserve_reply
            # The receiver already acknowledged this group. Keep its positions
            # on hold even if no safe translation can be encrypted for recovery.
            preserved = preserve_reply(positions, dest, batch, updates, recent)
            if os.environ.get("LOCALAI_REVIEW_LANGUAGE") == "en":
                cause = ("Check file access." if isinstance(exc, OSError)
                         else "The table or review decisions changed.")
                detail = " Valid translations are encrypted locally." if preserved else ""
                raise ApiFailure(f"API reply received but not saved. {cause}{detail} "
                                 "Open Review API entries.") from None
            cause = "请检查文件占用和权限。" if isinstance(exc, OSError) else "译表或复核决定已变化。"
            detail = "可用译文已在本机加密暂存。" if preserved else ""
            raise ApiFailure(f"汉化 API 已返回，译表未写入。{cause}{detail}请打开「核对 API 内容」。") from None
        data.update(updates)
        print(f"progress {done}/{len(keys)}")
        local_qwen.emit(
            "progress", "translate", done=done, total=len(keys),
            empty=missing_responses,
            message=_eta_message(done, len(keys), valid, attention, started, samples=samples, same_labels=same_labels),
        )
        _write_quality_report(dest, quality, len(keys))
        if getattr(key, "protocol", None) and "HANHUA_API_BATCH" in os.environ:
            from workspace_api import saved_batch
            saved_batch(all(row["state"] == "valid" for row in recent))
            positions.change(batch, "saved")
        # RPG Maker often ends with lists of short stats shared by both languages.
        # Keep those rows retryable. They neither prove nor reset a failure streak.
        if kind == "local" and source_language == "Japanese" and all(map(ambiguous_label, recent)):
            continue
        # Only waive a whole batch when *each* row is independently
        # explained. A missing reply or leaked template still counts.
        if all(_review_only(row, ctx, local_game) for row, ctx in zip(recent, batch_contexts)):
            continue
        batch_valid = any(row["state"] == "valid" for row in recent)
        # A resume can start with a long tail of labels and rejected controls.
        # One unassignable turn must not make that tail count as an outage.
        # It still counts towards the existing consecutive-failure limit.
        if not valid and not (resuming_game and recover and len(quality) > len(recent)
                and all(isinstance(value, UnalignedGameReply) or _review_only(row, ctx, local_game)
                        for value, row, ctx in zip(out, recent, batch_contexts))):
            raise RuntimeError("首批没有有效译文，已停止后续请求。请查看 translation-quality.json 后修正模型或模板。")
        failed_batches = 0 if batch_valid else failed_batches + 1
        if failed_batches >= _FAILED_BATCH_LIMIT:
            raise RuntimeError(
                f"连续 {_FAILED_BATCH_LIMIT} 批没有有效译文，已停止后续请求。"
                "请查看 translation-quality.json 后修正模型或模板。"
            )
    if held:
        raise RuntimeError(f"汉化 API 有 {held} 条结果待核，已处理其余未发送项目；请核对服务记录。")
    if recover and game_locations and attention:
        import rm_name_consistency
        import translation_memory
        repaired = 0
        adjusted = data.copy()
        for row, value in rm_name_consistency.speaker_candidates(adjusted, game_locations, quality, protected_names):
            src = row["source"]
            if src in pending_speakers and not _same_speaker_evidence(src, value, adjusted, game_locations, protected_names):
                continue
            value = _restore_game_lines(src, value, lambda _: "")
            if (not value or _quality_reason(src, value, actor_runtime=True)
                    or _quality_reason(src.split("\n", 1)[1], value.split("\n", 1)[1])
                    or translation_memory.warnings(src, value)):
                continue
            adjusted[src] = value
            row.update(translation=value, state="valid", reason="", recovered="speaker")
            repaired += 1
        if repaired:
            valid += repaired
            attention -= repaired
            _save_mapping(dest, adjusted, version)
            data.update(adjusted)
    for row in quality:
        if row["source"] in pending_speakers and row["state"] == "attention" and speaker_bodies is not None:
            row["reason"] = "speaker"
            speaker_bodies[row["source"]] = row["translation"]
    # Control-only or body-only runs still need their review list.
    if keys and not valid and not all(row["reason"] in ("control", "speaker") for row in quality) and not any(
        value and value != src and (eligible_keys is None or src in eligible_keys)
        and _quality_reason(src, value) is None for src, value in data.items()
    ):
        if any(row["reason"] == "control" for row in quality):
            raise RuntimeError("控制符校验未通过，尚无可写入的译文。请查看 translation-quality.json。")
        if all(row["reason"] == "echo" for row in quality):
            raise RuntimeError("仅收到与原文相同的标签，尚无可写入的译文。请查看 translation-quality.json。")
        raise RuntimeError("本轮回复均未通过译文检查，尚无可写入的译文。请查看 translation-quality.json。")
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
