"""One bounded, local review of actual RPG Maker first-pass occurrences."""
from __future__ import annotations

from copy import deepcopy
import json
import os
import re
import shutil
import time
from urllib.parse import urlsplit
from uuid import uuid4

from game_texture_files import texture_access
import local_qwen
import position_translation
import rm_embed
import rm_text_review
import story_changes
import story_context
import story_review
import translate_direct as direct
import translation_memory as tm


def covered_sources(prior, items, locations, terms):
    """A blank global value may already be translated at each actual position."""
    saved = prior.state.get("initial_context", {})
    if not any(d.get("origin") == "rm_second" for d in saved.values()):
        return set(), set()
    import rm_choice_review
    rm_choice_review.inspect_choices(prior.source_data, locations)
    covered = set()
    partial = set()
    for src, entries in locations.items():
        if items.get(src) or not entries or any(local_qwen.matched_terms(src, terms)):
            continue
        decisions = [prior._initial(src, loc) for loc in entries]
        if any(d.get("origin") == "rm_second" and d.get("translation") for d in decisions):
            covered.add(src)
            # A global retry would overwrite a solved sense when another is still open.
            if not all(d.get("translation") for d in decisions):
                partial.add(src)
    return covered, partial


def _snapshot(state):
    path = state.work / ("first-" + uuid4().hex)
    path.mkdir()
    (path / "data").mkdir()
    for name in state.state["dest_hashes"]:
        shutil.copyfile(state._safe_destination_file(name), path / "data" / name)
    for name in ("ManualTransFile.json", "正文复核.json", "locations.json", "translation-quality.json"):
        src = story_review._owned(state, name)
        if src.is_file():
            shutil.copyfile(src, path / name)
    return path.name


_ICON = re.compile(r"\\[iI]\[\d+\]")
_COLOURED_ICON = re.compile(r"(\\[Cc]\[[1-9]\d*\])(\\[Ii]\[\d+\])")
_QUOTED = re.compile(r"「(\\[Cc]\[[1-9]\d*\][^\\「」\r\n]+\\[Cc]\[0\])」")
# Standalone plugin escapes are opaque. Never send them to the model, or
# assume what they expand to. Multi-letter commands and arguments are out.
_PLUGIN_VAR = re.compile(r"\\[A-FH-Z](?![a-zA-Z0-9_\[\{])")
_CONTROL = re.compile(local_qwen._CODE_RE.pattern + "|" + _PLUGIN_VAR.pattern)


def _plan(source, label=""):
    """Keep waiting, line layout, nameplates and icons out of the generated text."""
    if (r"\\" in source or direct._TEMPLATE_RE.search(source) or local_qwen._GAL_GAME_ID.search(source)
            or "\\" in _CONTROL.sub("", source)):
        return None
    # Where quotes follow the exact colour span, keep the *whole sentence*
    # together. Restore both layers of formatting from the original tokens.
    flat = _QUOTED.sub(r"\1", source)
    parts = direct._display_parts(flat)
    rows = []
    for i in range(0, len(parts), 2):
        piece = parts[i]
        if i == 0 and label:
            parts[i] = label
            continue
        text = piece.strip()
        if not re.search(r"[ぁ-ゖァ-ヺ一-鿿ｦ-ﾟ]", local_qwen._CODE_RE.sub("", text)):
            continue
        # A coloured icon belongs with its noun, even if the translated verb moves.
        plain = _COLOURED_ICON.sub(r"\1", text)
        prefix = ""
        if icon := _ICON.match(plain):
            prefix = icon[0]
            plain = plain[icon.end():]
        if _CONTROL.search(plain):
            # Reuse the existing X/Y/Z markers. The actual source escapes
            # below, not these temporary variables, are restored after generation.
            plan = direct._display_plan(_PLUGIN_VAR.sub(lambda _: r"\V[0]", plain), "")
            if not plan or len(plan[1]) != 1 or len(plan[0]) != 1:
                return None
            _, masked, marks = plan[1][0]
            # Pair by actual token position, including adjacent spans with the same colour.
            controls = iter(_CONTROL.finditer(text[len(prefix):]))
            restored = []
            for tag, _ in marks:
                match = next(controls)
                token = match[0]
                if tag == "「" and _ICON.match(match.string, match.end()):
                    token += next(controls)[0]
                restored.append((tag, token))
        else:
            masked, restored = plain, []
        if masked:
            left = piece[:len(piece) - len(piece.lstrip())] + prefix
            rows.append((i, masked, restored, left, piece[len(piece.rstrip()):]))
    return (parts, rows) if rows else None


def _restore(source, plan, reply):
    parts, rows = plan
    lines = reply.splitlines()
    if len(lines) != len(rows):
        return ""
    for (i, prompt, marks, left, right), line in zip(rows, lines):
        if re.findall(r"\d+", prompt) != re.findall(r"\d+", line):
            # Numeric width can vary. Values and assignment to each span cannot.
            prompt = prompt.translate(local_qwen._FULLWIDTH_DIGITS)
            line = line.translate(local_qwen._FULLWIDTH_DIGITS)
        value = direct._restore_display_row(prompt, line, marks)
        if not value or (rm_embed.visible_kana(prompt) and not local_qwen._HAN_RE.search(value)):
            return ""
        parts[i] = left + value + right
    rendered = "".join(parts)
    if _QUOTED.search(source):
        openings = {m.start(1) for m in _QUOTED.finditer(source)}
        closings = {m.end(1) for m in _QUOTED.finditer(source)}
        colours = iter(direct._COLOUR_CHANGE.finditer(source))
        def quoted(match):
            old = next(colours)
            return ("「" if old.start() in openings else "") + match[0] + ("」" if old.end() in closings else "")
        rendered = direct._COLOUR_CHANGE.sub(quoted, rendered)
    return direct.runtime_ordinals(source, rendered)


def _short_questions(src, text):
    """A short question may legitimately preserve all Han text of a date or place."""
    def parts(value):
        value = re.sub(r"\\[.!|]", "", value)
        return re.split("[？?]", re.sub(r"[\s…・「」“”『』]", "", value.translate(local_qwen._FULLWIDTH_DIGITS)))
    source = parts(src)
    if (len(src) > 40 or len(source) not in (2, 3) or source[-1] or not re.search("[ぁ-ゖ]", src)):
        return None
    facts = [re.fullmatch(r"(?:えっ?、?)?(もう|まだ|今は)?([一-鿿0-9]{1,10})(に|へ|が|は|で|の|か|だ|だと|って|なの|ですか|かな|なのか|だっけ|です|だよね|でしょ|なのに|にか)?", q)
             for q in source[:-1]]
    if not all(facts):
        return None
    target = parts(text)
    if (len(target) != len(source) or target[-1] or
            [_CONTROL.findall(q) for q in re.split("[？?\n]", src)] !=
            [_CONTROL.findall(q) for q in re.split("[？?\n]", text)] or
            [len(parts(s)) for s in src.splitlines()] != [len(parts(s)) for s in text.splitlines()]):
        return False
    for match, question in zip(facts, target):
        noun = match[2].translate(local_qwen._JP_SIMP)
        suffix = r"(?:份)?" if noun.endswith("月") else ""
        modifier = {"もう":r"(?:已经|都|已)", "まだ":r"还", "今は":r"现在"}.get(match[1], "")
        if match[3] == "なのに":
            modifier += r"明明"
        if not re.fullmatch(r"(?:诶|咦|啊)?" + modifier + r"(?:是|在|到|去|你说|你说的|说的是|是在|是去|你是说|你说是)?" +
                            re.escape(noun) + suffix + r"(?:吗|么|啊|呀|呢|吧|的|了|了吗|了啊)?", question):
            return False
    return True


def _valid(row, text):
    src = row["source"]
    if not text:
        return False
    if _PLUGIN_VAR.search(src) or _PLUGIN_VAR.search(text):
        if ([_CONTROL.findall(line) for line in src.splitlines()] !=
                [_CONTROL.findall(line) for line in text.splitlines()]):
            return False
    short = _short_questions(src, text)
    if short is False:
        return False
    plain = local_qwen._CODE_RE.sub("", text).strip()
    for direction in re.findall(r"[東西南北左右](?=へ|に|方面|方向|側)", local_qwen._CODE_RE.sub("", src)):
        if direction.replace("東", "东") not in plain:
            return False
    for turn in row.get("previous", []) + row.get("following", []):
        if (isinstance(turn, dict) and turn["source"] != src and turn["translation"]
                and plain == local_qwen._CODE_RE.sub("", turn["translation"]).strip()):
            return False
    # A matching pair of short questions can span two 401 lines. Qualify
    # the two labels together, then validate all actual controls and lines.
    check_src, check_text = (("".join(src.splitlines()), "".join(text.splitlines()))
                             if short else (src, text))
    return (text and text != src and local_qwen._HAN_RE.search(text)
            and not rm_embed.visible_kana(text) and not local_qwen._GAL_GAME_ID.search(text)
            and not direct._quality_reason(check_src, check_text, actor_runtime=True, structured_game_text=bool(short))
            and not tm.warnings(src, text) and not story_context.flags(src, text)
            and not rm_text_review.display_warnings(src, text)
            and not direct.lost_uncoloured_text(src, text)
            and rm_text_review.writable(src, text))


def _write(state, rows, changes):
    """Use the existing backup, transactional read-back and interruption recovery."""
    updated = deepcopy(state.state)
    initial = updated.setdefault("initial_context", {})
    values = {}
    for item in changes:
        src = item["source"]
        initial[position_translation.game_key(src, item["location"])] = {
            "origin": "rm_second", "base": state.translations[src], "translation": item["after"]}
        values[item["id"]] = item["after"]
    with texture_access(state.dest, inspect_only=True):
        before, after = story_changes._plan(state, rows, values)
        return story_changes._commit(state, {"rows": rows}, before, after, updated, values, uuid4().hex)


_SEMANTIC = {story_context.DECISION, story_context.DIRECTION, story_context.NEGATIVE,
             story_context.PERSON, story_context.ADDRESS}


def _editable(row, state, pending, terms):
    src, loc = row["source"], row["location"]
    if (src not in pending or row["status"] == "kept" or row["id"] in state.state["overrides"]
            or row["global_locked"] or src in state.state["global_previous"] or row.get("pinned")
            or row.get("character_id") or row.get("character_issues") or row.get("ambiguous")
            or row.get("identity_conflict") or row.get("role_terms") or row.get("action_key") == "outdated"
            or any(local_qwen.matched_terms(src, terms))):
        return False
    initial = state._initial(src, loc)
    return not initial.get("translation") or initial.get("origin") == "rm_choice_missing_action"


def _context(row, label):
    if row["kind"] in story_context.KINDS:
        info = story_review._evidence(row, current=False)
        info.pop("日文", None)
        if row["kind"] == "choice":
            info["同组选项"] = [s[:50] for s in row["after"][:6]]
    else:
        info = {"类型": "角色简介" if row["kind"] == "db" else "画面提示"}
    if label:
        info["说话人"] = label
    return {"第二轮": "根据场景只翻译下方各行，保留动作、否定、强调范围和代号，不合并或增加行。", **info}


def _question_replies(state, pending):
    """Reuse the original response only for a fully aligned, still-blank game question."""
    try:
        path = story_review._owned(state, "translation-quality.json")
        entries = json.loads(path.read_text("utf-8-sig"))["items"]
        return {r["source"]: r["translation"] for r in entries
                if r["reason"] == "invalid" and r["source"] in pending
                and not state.translations.get(r["source"]) and isinstance(r["translation"], str)
                and _short_questions(r["source"], r["translation"])}
    except (OSError, KeyError, TypeError, ValueError):
        return {}


def _review(state, pending, terms, report, started):
    import rm_name_consistency
    import rm_scene_choice

    if not pending:
        return set(), 0, 0
    rows = state.rows(terms=terms)
    scenes = story_review.analyze_rows(state, rows, terms)["rows"]
    scenes.extend(r for r in rows if r["kind"] == "plugin_text" or (
        r["kind"] == "db" and r["file"] == "Actors.json" and r["location"]["field"] == "profile"))
    editable = {r["id"] for r in scenes if _editable(r, state, pending, terms)}
    machine = [r for r in scenes if r["id"] not in state.state["overrides"]
               and r["source"] not in state.state["global_previous"]]
    names = rm_name_consistency.second_plates(machine, state.locations, editable, terms)
    labels = rm_name_consistency.second_labels(machine, state.locations, editable, terms)
    choices = rm_scene_choice.second_choices(scenes, state.locations, editable, terms, state.source_data)
    mentions, variants = rm_name_consistency.speaker_mentions(rows, scenes, state, editable)
    report["speaker_candidates"] = len(mentions)
    report["repeated_spellings"] = len(variants)
    questions = _question_replies(state, pending)
    changes = []
    tasks = []
    for row in scenes:
        rid, src = row["id"], row["source"]
        if rid not in editable:
            continue
        before = row["translation"] or src
        mention = mentions.get(rid)
        proposal = choices.get(rid) or names.get(rid)
        reason = "同页署名" if rid in names else "事件分支动作"
        if mention and not proposal:
            proposal = rm_name_consistency.speaker_slot(row, mention)
            reason = "独立署名与称呼一致"
            if not proposal:
                proposal = rm_name_consistency.variant_slot(row, mention, variants.get(rid))
                reason = "独立署名与不同原句中的姓名位置相互印证"
        if (not mention and not proposal and before == src and row["kind"] == "message"
                and src in questions and _valid(row, questions[src])):
            proposal = questions[src]
            reason = "首译短问句逐项核对通过"
        if proposal:
            if (proposal != before and _valid(row, proposal) and (row["kind"] != "choice"
                    or rm_scene_choice.safe_retry(src, proposal, terms) and not state.checks(row, proposal))):
                changes.append(dict(id=rid, source=src, location=row["location"], before=before,
                                    after=proposal, reason=reason))
            continue
        missing = before == src and rm_embed.visible_kana(src)
        if not missing and (row.get("protected", True) or not mention and not _SEMANTIC.intersection(row["flags"])):
            continue
        if row["kind"] == "choice" and not row.get("action_key"):
            continue
        if len(src) > 600:
            continue
        plan = _plan(src, labels.get(rid))
        if plan:
            context = _context(row, labels.get(rid))
            if mention:
                context = {"人名": f"A 代表{mention[1]}。译文原样保留一个大写 A，不要展开。", **context}
            tasks.append((row, missing, plan, context))

    url, key, model = direct.load_local()
    report["candidates"] = len(tasks)
    cache = {}
    failures = 0
    tasks.sort(key=lambda t: (t[0]["kind"] != "choice", not t[1]))
    for number, (row, missing, plan, context) in enumerate(tasks, 1):
        src, rid = row["source"], row["id"]
        prompt = "\n".join(r[1] for r in plan[1])
        mention = mentions.get(rid)
        if mention:
            if prompt.count(mention[0]) != 1 or "A" in prompt:
                continue
            prompt = prompt.replace(mention[0], "A", 1)
        signature = tm.fingerprint([src, prompt, context])
        if signature not in cache:
            if urlsplit(url).hostname not in {"127.0.0.1", "localhost", "::1"}:
                report["status"] = "local_only"
                break
            if report["requests"] >= 128 or time.monotonic() - started >= 240:
                report["status"] = "limited"
                break
            local_qwen.emit("progress", "inject", message=f"第二轮复核 {number}/{len(tasks)}，核对对白和选项。")
            report["requests"] += 1
            try:
                reply = local_qwen.translate_chat(url, key, model, [prompt], local_qwen.GAME_SYSTEM,
                    contexts=[context], temperature=0, timeout=20, max_tokens=min(1536, 4 * len(prompt) + 96))
            except OSError:
                report["status"] = "model_error"
                break
            except (ValueError, RuntimeError, AttributeError, TypeError, KeyError, IndexError):
                reply = []
            cache[signature] = reply[0] if len(reply) == 1 and isinstance(reply[0], str) else ""
            failures = 0 if cache[signature].strip() else failures + 1
            if failures >= direct._FAILED_BATCH_LIMIT:
                report["status"] = "model_error"
                break
        candidate = cache[signature]
        if mention:
            candidate = candidate.replace("Ａ", "A")
            if candidate.count("A") == 1 and mention[1] not in candidate:
                candidate = candidate.replace("A", mention[1], 1)
            elif candidate.count(mention[1]) != 1 or "A" in candidate:
                continue
        value = _restore(src, plan, candidate)
        if mention:
            value = rm_name_consistency.aligned_speaker(row, mention, value, variants.get(rid))
        if (not _valid(row, value) or row["kind"] == "choice" and (
                not rm_scene_choice.safe_retry(src, value, terms) or state.checks(row, value))):
            continue
        if mention:
            reason = "独立署名与语境补译相互印证"
        elif missing:
            reason = "补译残留日文"
        else:
            reason = story_review.auto_evidence(row, value)
            if not reason:
                continue
        changes.append(dict(id=rid, source=src, location=row["location"],
                            before=row["translation"] or src, after=value, reason=reason))
    if not changes:
        return set(), 0, 0
    for row in scenes:
        row["translation"] = row["translation"] or row["source"]
    try:
        receipt = _write(state, scenes, changes)
    except (OSError, ValueError, RuntimeError) as exc:
        # Only continue to launch when the original first pass is demonstrably
        # intact. A pending journal or an external edit needs user attention.
        if (state.work / story_changes.JOURNAL).exists():
            raise
        state.check_review_inputs()
        report.update(status="write_failed", error=type(exc).__name__)
        return set(), 0, 0
    report.update(changes=changes, verified=receipt["verified"])
    fixed = {item["id"] for item in changes}
    added = {item["source"] for item in changes if item["before"] == item["source"]}
    translated = {r["source"] for r in rows if r["translation"] and r["translation"] != r["source"]}
    unresolved = {r["source"] for r in rows if r["id"] not in fixed and r["status"] != "kept"
                  and (not r["translation"] or r["translation"] == r["source"])}
    return added - unresolved, len(added - translated), sum(c["before"] == c["source"] for c in changes)


def run(source, dest, work, pending, terms):
    started = time.monotonic()
    local_qwen.emit("phase", "inject", message="正在进行第二轮自动复核。")
    state = rm_text_review.load(source, dest, work)
    report = dict(status="complete", snapshot="", candidates=0, requests=0, changes=[], verified=0)
    if os.getenv("HANHUA_RM_SNAPSHOT") == "1":
        exporting = time.monotonic()
        report["snapshot"] = _snapshot(state)
        duration = time.monotonic() - exporting
        started += duration
        report["snapshot_seconds"] = round(duration, 3)
    result = _review(state, pending, terms, report, started)
    report["elapsed_seconds"] = round(time.monotonic() - started, 3)
    rm_text_review._atomic_json(story_review._owned(state, "second-pass.json"), report)
    notice = f"第二轮复核修正 {report['verified']} 处，用时 {report['elapsed_seconds']:.1f} 秒。"
    if report["status"] == "write_failed":
        notice += "复核写入失败，已核对并保留首译。"
    elif report["status"] != "complete":
        notice += ("已达到复核上限。" if report["status"] == "limited" else "复核中断。") + "其余位置保留首译，请复核正文。"
    local_qwen.log(notice)
    return notice, *result
