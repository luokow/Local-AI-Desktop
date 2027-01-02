"""Work-scoped, human-confirmed names and speaker preferences.

Names in the text and the person speaking are different kinds of evidence.
Only a checked proposal becomes an override. The normal writers still own
control sequences, scene positions, page styles and output protection.
"""
from __future__ import annotations

from collections import Counter, defaultdict
from copy import deepcopy
import json
import os
import re
from uuid import uuid4

import context_terms
import local_qwen
import translation_memory as tm

_NAME = r"[一-鿿々ぁ-ゖァ-ヺー・A-Za-z]{1,18}"
_CAPTION = re.compile(r"^\s*(?:【(" + _NAME + r")】|(" + _NAME + r")[：:「『])")
_HONORIFIC = re.compile(r"([ァ-ヺー・]{2,16}|[一-鿿々]{1,5})(?:さん|くん|君|ちゃん|様|さま|先輩|先生)")
_VISIBLE = {"speaker", "message", "bubble", "scroll", "choice", "actor_field"}
_VOICE = {"message", "bubble"}


def _word(value, required=True):
    v = str(value or "").strip()
    if (required and not v) or len(v) > 48 or re.search(r"[\x00-\x1f\\|#=<>%{}\[\]]|@@|->", v):
        raise ValueError("请填入不含控制码或分隔符的原名、译名与称呼，每项至多 48 个字。")
    return v


def profile(source, target, *, previous="", label="", style="", forms="", auto=False,
            id=None, voices=(), mentions=()):
    """Prefix an alias with @. Unmarked speech rules belong to the speaker."""
    source, target, previous = _word(source), _word(target), _word(previous, False)
    label, style = str(label).strip(), str(style).strip()
    if len(label) > 40 or len(style) > 100 or re.search(r"[\x00-\x1f]", label + style):
        raise ValueError("身份或阶段限 40 个字，说话习惯限 100 个字，均为单行。")
    seen, cleaned = {source}, []
    for line in str(forms).splitlines():
        if not line.strip():
            continue
        fields = re.split(r"\s*(?:->|=|＝)\s*", line, maxsplit=1)
        if len(fields) != 2:
            raise ValueError("每行一条，例如「私=本小姐|我」。竖线后的旧译可省略。")
        alias = fields[0].startswith(("@", "＠"))
        key = _word(fields[0][1:] if alias else fields[0])
        new, _, old = fields[1].partition("|")
        if key.startswith(("@", "＠")) or key in seen or len(seen) > 12:
            raise ValueError("请勿重复填写原名或称呼。每个角色最多 12 条称呼。")
        seen.add(key)
        cleaned.append(("@" if alias else "") + key + "=" + _word(new) + ("|" + _word(old) if old else ""))
    return dict(id=id or uuid4().hex, source=source, target=target, previous=previous,
                label=label, style=style, forms="\n".join(cleaned), auto=bool(auto),
                voices=sorted(set(voices)), mentions=sorted(set(mentions)))


def _rules(p):
    names = [(p["source"], p["target"], p["previous"])]
    speech, manual = [], set()
    for line in p["forms"].splitlines():
        key, value = line.split("=", 1)
        new, _, old = value.partition("|")
        term = (key.removeprefix("@"), new, old)
        if key.startswith("@"):
            manual.add(term[0])
        if key.startswith("@") or p["source"] in key:
            names.append(term)
        else:
            speech.append(term)
    return names, speech, manual


def _caption(row):
    if row["kind"] == "speaker":
        return row["source"]
    if row["kind"] in _VOICE:
        if row.get("speaker"):
            return row["speaker"].strip()
        match = _CAPTION.match(row["source"])
        if match:
            return match[1] or match[2]
    return ""


def _actor(row):
    loc = row["location"]
    return row["kind"] == "db" and row["file"] == "Actors.json" and loc.get("field") == "name"


def _contains(text, word, *, name=False):
    # Never shorten a katakana/Latin name or a kanji compound to fit a card.
    if not word or word not in text:
        return False
    for m in re.finditer(re.escape(word), text):
        left, right = text[m.start()-1:m.start()], text[m.end():]
        if name and re.fullmatch(r"[一-鿿々]", left) and re.match(r"[ァ-ヺーA-Za-z]", word):
            # A kanji surname next to a katakana given name is still one name.
            continue
        if right.startswith(("たち", "ども", "らが", "らを", "らは", "らの", "らも")):
            continue
        if any(re.fullmatch(charset, word[0]) and re.fullmatch(charset, left)
               or re.fullmatch(charset, word[-1]) and re.match(charset, right)
               for charset in (r"[ァ-ヺー]", r"[a-zA-Z0-9_]", r"[一-鿿々]")):
            continue
        return True
    return False


def _protected(review, r):
    if r.get("ambiguous") or r.get("ocr_record") or r.get("action_key") == "outdated":
        return "位置待核"
    if r["status"] == "kept":
        return "保留原文"
    if r["locked"] or r.get("global_locked") or r.get("pinned"):
        return "已有确认译文"
    if context_terms.applied(review, r):
        return "任务词表优先"
    return ""


def _missing(row, term):
    word, target, old = term
    dst = row["translation"]
    if row["source"] == word:
        return dst != target
    # The preferred spelling can itself be a prefix of the old name.
    return target not in dst or bool(old and old != target and target in old and old in dst)


def _replace(row, terms):
    """Use exact labels or explicitly provided old spellings. No fuzzy matching."""
    src, dst = row["source"], row["translation"]
    edits = []
    for word, target, old in terms:
        if src == word:
            return target
        if not old or dst.count(old) != 1 or src.count(word) != 1:
            return ""
        start = dst.index(old)
        end = start + len(old)
        if dst[end:].startswith(("们", "們")):
            return ""
        if any(end > a and start < b for a, b, _ in edits):
            return ""
        edits.append((start, end, target))
    for start, end, target in sorted(edits, reverse=True):
        dst = dst[:start] + target + dst[end:]
    return dst


class Book:
    """A snapshot for one review window. Never share identity by filename or list index."""
    def __init__(self, review, rows=None, terms=None):
        self.review = review
        self.rev = review._revision
        self.people = deepcopy(review.state.get("characters", {}))
        self.terms = local_qwen.local_terms(os.getenv("HANHUA_GLOSSARY", "")) if terms is None else terms
        self.rows = {r["id"]: r for r in (review.rows() if rows is None else rows)
                     if r["kind"] in _VISIBLE or (r["kind"] == "db" and r["file"] == "Actors.json"
                     and r["location"].get("field") in ("name", "nickname", "profile"))}
        self.images = hasattr(review, "pages")
        self.anchors, self.by_name = {}, defaultdict(set)
        self._names = Counter()
        self._faces = defaultdict(set)
        files = {}
        for key, r in self.rows.items():
            loc = r["location"]
            caption = _caption(r)
            face = ()
            if _actor(r):
                self._names[r["source"]] += 1
            elif not self.images and r["kind"] in ("message", "speaker"):
                # Read the command even on older extraction records without face metadata.
                from review_quality import _commands
                file = r["file"]
                if file not in files:
                    path = review.source_data / file
                    if path.resolve().parent != review.source_data.resolve() or path.is_symlink():
                        raise ValueError("原游戏事件路径已变化。")
                    files[file] = json.loads(path.read_text(encoding="utf-8-sig"))
                try:
                    cmd = _commands(files[file], loc["owner"])[loc["index"]]
                    params = cmd["parameters"]
                    title = (params[4] or "").strip() if len(params) >= 5 else ""
                    if cmd["code"] != 101 or title != (r["source"] if r["kind"] == "speaker" else r.get("speaker") or "").strip():
                        raise ValueError()
                    if params and params[0]:
                        face = tuple(params[:2])
                        if caption:
                            self._faces[caption].add(face)
                except (KeyError, IndexError, StopIteration, ValueError, AttributeError, TypeError):
                    self.rows[key] = dict(r, ambiguous=True)
            self.anchors[key] = tm.fingerprint([r["source"], review._location_evidence(loc), face])
        self._unique = Counter(self.anchors.values())
        self._cast = self._index()
        self.by_name = self._cast[1]

    def _index(self, draft=None):
        people = dict(self.people)
        if draft:
            people[draft["id"]] = draft
        rules, names, speakers, mentions = {}, defaultdict(set), {}, defaultdict(set)
        for pid, p in people.items():
            rules[pid] = _rules(p)
            for word, _, _ in rules[pid][0]:
                names[word].add(pid)
            for stamp in p["voices"]:
                speakers[stamp] = pid
            for stamp in p["mentions"]:
                mentions[stamp].add(pid)
        return rules, names, speakers, mentions, people

    def candidates(self):
        """Unconfirmed source names only. A recurring OCR string is not a speaker."""
        names = Counter()
        for r in self.rows.values():
            if r.get("ambiguous") or r.get("ocr_record"):
                continue
            who = r["source"] if _actor(r) else _caption(r)
            if who and re.fullmatch(_NAME, who):
                names[who] += 1
            for m in _HONORIFIC.finditer(r["source"]):
                names[m[1]] += 1
        return [k for k, _ in names.most_common()]

    def _certain(self, p, word=None, index=None):
        names = (index or self._cast)[1]
        return p["auto"] and all(not names.get(n, set()).difference({p["id"]})
                                 and self._names[n] < 2 and len(self._faces[n]) < 2
                                 for n in {p["source"], word or p["source"]})

    @staticmethod
    def _hits(src, index):
        words = sorted((k for k in index[1] if _contains(src, k, name=True)), key=lambda k: (-len(k), k))
        return {t["source"] for t in local_qwen.matched_terms(src, [{"source": k} for k in words])}

    def link(self, p, key, how):
        """An explicit voice does not identify a mentioned person, and vice versa."""
        r = self.rows.get(key)
        if not r or r.get("ambiguous") or r.get("ocr_record") or self._unique[self.anchors[key]] != 1:
            raise ValueError("文字位置不明确，不能绑定角色。")
        stamp = self.anchors[key]
        p = deepcopy(p)
        if how == "clear":
            for field in ("voices", "mentions"):
                p[field] = [s for s in p[field] if s != stamp]
            return p
        index = self._index(p)
        aliases = {f[0] for f in index[0][p["id"]][0]}
        if how == "voice":
            if r["kind"] not in _VOICE or (_caption(r) and _caption(r) not in aliases):
                raise ValueError("只能标记对白。显示名不同时请先填 @别名=译名。")
            field = "voices"
        elif how == "mention":
            hits = self._hits(r["source"], index).intersection(aliases)
            if not hits:
                raise ValueError("原文中没有独立的原名或别称。可先填 @别名=译名。")
            field = "mentions"
        else:
            raise ValueError("未知的角色关联。")
        if any(q["id"] != p["id"] and stamp in q[field] and
               (field == "voices" or any(q["id"] in index[1][s] for s in hits)) for q in self.people.values()):
            raise ValueError("已标给其他角色。请先解除原有标记。")
        p[field] = sorted(set(p[field]) | {stamp})
        return p

    def _matches(self, key, index):
        rules, names, speakers, mentions, people = index
        row = self.rows[key]
        src, stamp = row["source"], self.anchors[key]
        hits = self._hits(src, index)
        speaker = _caption(row)
        explicit = list(local_qwen.matched_terms(src, self.terms))
        blocked = row.get("ambiguous") or row.get("ocr_record") or self._unique[stamp] != 1
        result = {}
        for pid, p in people.items():
            aliases, forms, manual = rules[pid]
            title = pid in names.get(speaker, ())
            voiced = speakers.get(stamp)
            voice = row["kind"] in _VOICE and (
                (voiced == pid and (not speaker or title)) if voiced
                else title and speaker not in manual and self._certain(p, speaker, index))
            named = [f for f in aliases if f[0] in hits]
            speech = [f for f in forms if _contains(src, f[0])]
            if not (voice or named or title or speech):
                continue
            tagged = pid in mentions.get(stamp, ())
            terms = [f for f in named if (tagged or f[0] not in manual and self._certain(p, f[0], index))
                     and not names[f[0]].intersection(mentions.get(stamp, ())).difference({pid})]
            unresolved = len(terms) < len(named)
            if voice:
                # The speaker's self-address must not consume somebody else's longer name.
                choices = sorted(hits | {f[0] for f in speech}, key=lambda k: (-len(k), k))
                visible = {t["source"] for t in local_qwen.matched_terms(src, [{"source": s} for s in choices])}
                terms.extend(f for f in speech if f[0] in visible and f[0] not in hits)
            conflict = any((word in t["source"] or t["source"] in word)
                           and (word != t["source"] or target != t["target"])
                           for word, target, _ in terms for t in explicit)
            if blocked or conflict:
                result[pid] = False, [], "位置待核" if blocked else "任务词表优先"
                continue
            why = "已标记" if voiced == pid or tagged else "本作同名"
            if unresolved:
                why = "原名待指认"
            elif not voice and not terms:
                why = "其他说话人" if speaker and not title else "说话人待指认"
            result[pid] = voice, terms, why
        return result

    def preview(self, p):
        result = []
        index = self._index(p)
        for key, r in self.rows.items():
            matches = self._matches(key, index)
            match = matches.get(p["id"])
            if not match:
                continue
            voice, terms, why = match
            reason = _protected(self.review, r)
            missing = [t for t in terms if _missing(r, t)]
            proposal = ""
            if not reason and missing:
                # Confirming one row locks the entire line. Preview every unambiguous
                # spelling on that line together, or leave it open for manual review.
                missing = list(dict.fromkeys(t for _, ts, _ in matches.values()
                                             for t in ts if _missing(r, t)))
                missing.sort(key=lambda t: (r["source"].find(t[0]), t))
                proposal = _replace(r, missing)
                if proposal:
                    try:
                        self.review.validate(r["source"], proposal)
                        flags = (tm.warnings(r["source"], proposal) if self.images
                                 else self.review.checks(r, proposal))
                        if set(flags) - set(r["warnings"]) or any(_missing(dict(r, translation=proposal), t)
                                                                for _, ts, _ in matches.values() for t in ts):
                            raise ValueError()
                        if len(missing) > 1:
                            reason = "同句合并核对"
                    except ValueError:
                        reason, proposal = "变量或文字待核", ""
                elif not reason:
                    reason = "对照旧译或重译"
            elif not reason and terms:
                reason = "用词一致"
            result.append(dict(r, proposal=proposal, eligible=bool(proposal and proposal != r["translation"]),
                               reason=reason or why, identity=why, voice=voice, missing=missing))
        return result

    def context(self, key, base):
        if key not in self.rows or _protected(self.review, self.rows[key]):
            return base
        context = {}
        mapping, conflicting = {}, set()
        for pid, (voice, terms, _) in self._matches(key, self._cast).items():
            p = self.people[pid]
            if voice:
                context.update(name=p["target"], style=p["style"])
            for src, target, _ in terms:
                if src in mapping and mapping[src] != target:
                    conflicting.add(src)
                mapping[src] = target
        for src in conflicting:
            mapping.pop(src, None)
        if mapping:
            context["terms"] = mapping
        return {"character": context, **base} if context else base

    def initial(self, groups, fresh, *, trusted=None):
        """The same text can be spoken by two people. Never update its general dictionary entry."""
        import position_translation
        positions = defaultdict(dict)
        for key, r in self.rows.items():
            src = r["source"]
            if (src not in fresh or r.get("ambiguous") or r.get("ocr_record")
                    or (trusted is not None and (r["file"], r["ordinal"]) not in trusted)):
                continue
            base = (dict(speaker="", previous=r["before"], following=r["after"]) if self.images
                    else position_translation.dialogue(r["location"]))
            ctx = self.context(key, base)
            if "character" not in ctx:
                continue
            ident = key if self.images else position_translation.game_key(src, r["location"])
            positions[src].setdefault(tm.fingerprint(ctx), (ctx, []))[1].append(ident)
        for src, entries in positions.items():
            assigned = {k for _, keys in entries.values() for k in keys}
            other = [(ctx, [k for k in keys if k not in assigned]) for ctx, keys in groups.get(src, [])]
            groups[src] = list(entries.values()) + [(ctx, keys) for ctx, keys in other if keys]
        return groups

    def _verify(self, keys):
        state = self.review
        state.check_current()
        if state._revision != self.rev:
            raise ValueError("复核记录已更新，请重新查看角色。")
        if self.images:
            for name in {self.rows[k]["file"] for k in keys}:
                state.check_visual_input(name)
                if state.pages[name]["dest"]:
                    state._check_page(name)
        else:
            state.check_review_inputs()

    def _commit(self, p, pid, after):
        before = {k: deepcopy(self.review.state["overrides"].get(k)) for k in after}
        last = dict(id=pid, prior=self.people.get(pid), saved=deepcopy(p), before=before, after=deepcopy(after))
        self._write(pid, p, after, last)

    def _write(self, pid, p, changes, last):
        old = self.review.state
        nxt = deepcopy(old)
        if p:
            nxt.setdefault("characters", {})[pid] = deepcopy(p)
        else:
            nxt.get("characters", {}).pop(pid, None)
        if last:
            nxt["last_character"] = last
        else:
            nxt.pop("last_character", None)
        for key, value in changes.items():
            if value is None:
                nxt["overrides"].pop(key, None)
            else:
                nxt["overrides"][key] = deepcopy(value)
        self.review.state = nxt
        try:
            self.review.save()
        except Exception:
            self.review.state = old
            raise

    def save(self, p, selected=()):
        p = profile(**p)
        pid, keys = p["id"], set(selected)
        prior = self.people.get(pid)
        if prior and prior["source"] != p["source"]:
            raise ValueError("请为不同原名另建角色，避免转移旧标记。")
        if any(q["id"] != pid and q["source"] == p["source"] and
               (not p["label"] or q["label"] == p["label"]) for q in self.people.values()):
            raise ValueError("已有同名角色，请填写不同的身份或剧情阶段。")
        touched = set(keys)
        current = {stamp: k for k, stamp in self.anchors.items()}
        for field, kind in [("voices", "voice"), ("mentions", "mention")]:
            for stamp in set(p[field]).difference((prior or {}).get(field, [])):
                key = current.get(stamp)
                self.link(p, key, kind)
                touched.add(key)
        candidates = {r["id"]: r for r in self.preview(p) if r["eligible"]}
        if not keys.issubset(candidates):
            raise ValueError("所选位置受保护、身份或旧译不明确，未修改。")
        self._verify(touched)
        edits = {}
        for key in keys:
            item = candidates[key]
            if item.get("voice"):
                item = dict(item, character_id=pid, character_name=p["target"], character_label=p["label"])
            edit = self.review.make_edit(item, item["proposal"], note=item["note"])
            edit["character_id"] = pid
            edits[key] = edit
        self._commit(p, pid, edits)
        return len(keys)

    def remove(self, pid):
        self._verify(set())
        if pid not in self.people:
            raise ValueError("这份角色档案不存在。")
        # Forgetting a profile must not discard accepted translations.
        self._commit(None, pid, {})

    def undo(self):
        last = self.review.state.get("last_character")
        if not last:
            raise ValueError("没有可撤回的角色操作。")
        if (self.people.get(last["id"]) != last["saved"]
                or any(k not in self.rows or self.review.state["overrides"].get(k) != v
                       for k, v in last["after"].items())):
            raise ValueError("有位置已变化或另作修改，已保留新决定。")
        self._verify(set(last["after"]))
        self._write(last["id"], last["prior"], last["before"], None)
        return len(last["before"])


def annotate(state, rows, terms=None):
    if not state.state.get("characters"):
        return
    book = Book(state, rows, terms)
    for key, row in book.rows.items():
        for pid, (voice, terms, _) in book._matches(key, book._cast).items():
            p = book.people[pid]
            if voice:
                row["character_id"] = p["id"]
                row["character_name"] = p["target"]
            missing = [t for t in terms if _missing(row, t)]
            accepted = state.state["overrides"].get(key, {}).get("character_id")
            if missing and (not _protected(state, row) or (accepted and row["status"] != "kept")):
                expected = "、".join(t[1] for t in missing)
                msg = ("角色译名" if any(t[0] == p["source"] for t in missing) else "角色称呼")
                row.setdefault("character_issues", []).append((msg + "待核", f"{p['source']} · 建议核对「{expected}」"))
                if msg + "待核" not in row["warnings"]:
                    row["warnings"].append(msg + "待核")
                row["status"] = "needs_review"


def local_glossary(glossary, contexts):
    """A card's vocabulary is valid for just one isolated local request."""
    if not contexts or len(contexts) != 1:
        return glossary
    terms = (contexts[0] or {}).get("character", {}).get("terms", {})
    if not terms:
        return glossary
    # Keep task terms authoritative. Discard inferred duplicates from old machine dictionaries.
    explicit = {t["source"] for t in local_qwen.local_terms(os.getenv("HANHUA_GLOSSARY", ""))}
    extra = {k: v for k, v in terms.items() if k not in explicit}
    if not extra:
        return glossary
    lines = [s for s in (glossary or "").splitlines()
             if not any(t["source"] in extra for t in local_qwen.local_terms(s))]
    return "\n".join(lines + [f"{k}->{v}" for k,v in extra.items()])
