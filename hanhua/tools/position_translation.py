"""Local, per-work first translations of short lines with different neighbours.

The general dictionary stays reusable. These machine suggestions are never
explicit review decisions or examples for the user's translation memory.
"""
from __future__ import annotations

import os
from collections import defaultdict
from urllib.parse import urlsplit

import local_qwen
import translate_direct
import translation_memory as tm


def game_key(source, location):
    # Include precise command identity as well as both neighbours. A source
    # ordinal alone silently moves a suggestion when a map is inserted.
    return tm.fingerprint([source, {k: v for k, v in location.items() if k != "legacy_history"}])


def dialogue(location):
    ctx = {"speaker": location.get("speaker") or "",
           "previous": list(location.get("before") or [])[-2:],
           "following": list(location.get("following") or [])[:1]}
    if location.get("after"):
        ctx["choices"] = location["after"][:4]
    return ctx


def game_candidates(locations, pending):
    """A named question can disambiguate a reply without becoming its speaker's history."""
    import story_context

    repeated = {s for s in pending if s and len(s) <= 48 and len(locations.get(s, ())) > 1}
    if not repeated:
        return {}
    scenes = story_context.scene_rows(
        dict(source=s, location=loc) for s, entries in locations.items() for loc in entries
        if loc.get("kind") == "message")
    positions = []
    for row in scenes:
        source, loc = row["source"], row["location"]
        if source not in repeated:
            continue
        ctx = dialogue(loc)
        who = ctx["speaker"].strip()
        if who and not row["ambiguous"] and row["previous"]:
            last = row["previous"][0]
            name, question = last["speaker"].strip(), last["source"].strip()
            if name and name != who and question.endswith(("?", "？")):
                ctx["对话线索"] = f"{name[:30]}「{question}」\n{who[:30]}「{source}」"
        positions.append((source, game_key(source, loc), ctx))
    return candidates(positions)


def candidates(positions):
    """Group only genuinely different contexts, irrespective of page or event names."""
    grouped = defaultdict(dict)
    for source, key, context in positions:
        if not source or len(source) > 48 or not any(context.get(k) for k in ("previous", "following", "choices", "对话线索")):
            continue
        signature = tm.fingerprint(context)
        grouped[source].setdefault(signature, (context, []))[1].append(key)
    return {source: list(groups.values()) for source, groups in grouped.items() if len(groups) > 1}


def planned_sources(groups, limit=128):
    """Keep each work bounded, admitting all meanings of a given source together."""
    selected = set()
    for src, variants in sorted(groups.items(), key=lambda item: (len(item[1]), item[0])):
        if len(variants) > limit:
            break
        limit -= len(variants)
        selected.add(src)
    return selected


def initial(groups, translations, validate, *, phase="translate", glossary=None, limit=128):
    """Give each meaning its own request. Fail closed to the ordinary first translation."""
    if not groups:
        return {}
    url, secret, model = translate_direct.load_local()
    if urlsplit(url).hostname not in ("127.0.0.1", "localhost", "::1"):
        raise ValueError("按语境初译仅使用本机翻译端口。")
    if phase == "fill":
        model = local_qwen.fill_local_model()
    glossary = os.environ.get("HANHUA_GLOSSARY", "") if glossary is None else glossary
    # Do not let a long work's incidental repeats dominate first-pass latency.
    # Allocate a whole source at a time. Show unresolved positions in review.
    requests = []
    decisions = {}
    planned = planned_sources(groups, limit)
    for src, variants in groups.items():
        base = translations.get(src, "")
        if translate_direct._quality_reason(src, base):
            continue
        if src not in planned:
            for _, keys in variants:
                for key in keys:
                    decisions[key] = {"base": base, "warning": "多种语境，沿用通用译文待核"}
            continue
        requests.extend((src, base, ctx, keys) for ctx, keys in variants)
    total = len(requests)
    if total:
        local_qwen.emit("phase", phase, done=0, total=total, message=f"结合前后文翻译 {total} 组短句")
    for number, (src, base, ctx, keys) in enumerate(requests, 1):
        result = {"base": base}
        role = ctx.get("character")
        if role:
            result["origin"] = "character"
        try:
            exact = (role or {}).get("terms", {}).get(src)
            values = [exact] if exact else local_qwen.translate_chat(
                url, secret, model, [src], local_qwen.GAME_SYSTEM,
                glossary=glossary, contexts=[ctx], temperature=0)
            if (len(values) != 1 or not isinstance(values[0], str)
                    or translate_direct._quality_reason(src, values[0]) or tm.warnings(src, values[0])
                    or any(word not in values[0] for word in (role or {}).get("terms", {}).values())):
                raise ValueError("invalid single translation")
            validate(src, values[0])
            result["translation"] = values[0]
        except (OSError, ValueError, RuntimeError, TimeoutError):
            result["warning"] = "语境初译未通过检查，已沿用通用译文"
        for key in keys:
            decisions[key] = result.copy()
        local_qwen.emit("progress", phase, done=number, total=total, message=f"已核对短句语境 {number}/{total}")
    return decisions
