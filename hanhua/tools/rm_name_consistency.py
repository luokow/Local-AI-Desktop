"""Reconcile spelling within a work. Never use a translated substring as evidence of identity."""
from __future__ import annotations

from collections import defaultdict
import re

import local_qwen
import rm_embed

_NAME = re.compile(r"[ぁ-ゖァ-ヺー一-鿿々]{2,16}")
_ZH = re.compile(r"[一-鿿]{2,16}")
_TITLE = r"(?:さん|様|くん|君|先輩|ちゃん|先生)"
_LEFT = r"(?<![一-鿿ァ-ヺー々])"
_RIGHT = r"(?=$|[^\w]|[はがにもとでへをの]|" + _TITLE + r")"
_FIELD = re.compile(r"\\[A-Za-z]+\[[^\]\r\n]*\]|<[^>\r\n]+>|\{[^{}\r\n]*\}")
_PLATE = re.compile(r"[ 　]*(?:\\[Cc]\[\d+\])?([ァ-ヺー]{2,10}|[一-鿿]{2,10})(?:\\[Cc]\[0\])?(?:\\[.!|])*[ 　]*")


def _quoted_plates(rows, *, conflicts_only=True):
    """Only a complete name line followed by direct speech, scoped to one event page."""
    groups = defaultdict(list)
    owners = defaultdict(set)
    for row in rows:
        if row.get("kind") != "message" or row.get("status") == "kept" or not row.get("translation"):
            continue
        loc = row["location"]
        page = loc.get("file"), loc.get("owner")
        if not all(page) or not isinstance(loc.get("index"), int):
            continue
        head, _, body = row["source"].partition("\n")
        label, _, rendered = row["translation"].partition("\n")
        a, b = _PLATE.fullmatch(head), _PLATE.fullmatch(label)
        if (not a or not b or not re.fullmatch("[ァ-ヺー]{2,10}", a[1]) or not _ZH.fullmatch(b[1])
                or not rendered.strip() or not local_qwen.same_game_controls(head, label)):
            continue
        speech = local_qwen._CODE_RE.sub("", body).strip()
        if not re.fullmatch(r"「.+」|『.+』|“.+”", speech, re.S):
            continue
        groups[page, a[1]].append((row, b[1], speech))
        owners[page, b[1]].add(a[1])
    for (page, name), turns in groups.items():
        labels = {label for _, label, _ in turns}
        if not conflicts_only or len(labels) > 1:
            yield name, turns, any(len(owners[page, label]) > 1 for label in labels)


def annotate_plates(rows, overrides):
    # Re-evaluate effective text on every review, including saved per-position
    # decisions. A human fix should clear the warning on the other turns too.
    for _, turns, _ in _quoted_plates(rows):
        for row, _, _ in turns:
            if row["id"] not in overrides and not row["global_locked"]:
                row["warnings"].append("同页署名不一致")
                row["status"] = "needs_review"


def consecutive_plates(rows, locations, editable):
    """Correct one outlier only inside an uninterrupted, unambiguous run of fresh dialogue."""
    updates = {}
    for name, turns, collision in _quoted_plates(rows):
        if collision or any(map(_label, locations.get(name, ()))):
            continue
        turns.sort(key=lambda t: t[0]["location"]["index"])
        run = []
        for turn in turns:
            row, label, speech = turn
            loc = row["location"]
            if run:
                prev = run[-1][0]
                before = prev["location"]
                if (loc.get("before", [])[-1:] != [prev["source"]]
                        or loc["index"] != before["index"] + 1 + before.get("count", 0)
                        or loc.get("face") != before.get("face") or loc.get("speaker") != before.get("speaker")):
                    _resolve_plate_run(run, editable, updates)
                    run = []
            run.append(turn)
        _resolve_plate_run(run, editable, updates)
    return updates


def _plate_identity(row):
    loc = row["location"]
    return loc.get("file"), loc.get("owner"), tuple(loc.get("face") or ()), loc.get("speaker")


_CAPTION = re.compile(r"[ぁ-ゖァ-ヺー一-鿿々][ぁ-ゖァ-ヺー一-鿿々・ 　]{1,15}")
_SPOKEN_NAME = re.compile(r"[一-鿿]{1,9}(?:[·・][一-鿿]{1,8})?")
_GENERIC_LABEL = re.compile(r"(?:主人公|自分|彼女?|あなた|わたし|オレ|僕|私|みんな|誰か|ナレーション|男の子|女の子|"
                            r"少年|少女|男性|女性|母親|父親|店員|店主|先生|村人|町人|通行人|兵士|客|受付|先輩|後輩|友人)")
_NOT_ALIAS = re.compile(r"[我你您他她它咱谁这那某自的了着]|大家|对方|两人|少女|少年|女孩|男孩|孩子|男人|女人|姑娘|小伙|"
                        r"老师|姐姐|妹妹|哥哥|弟弟|父亲|母亲|爸爸|妈妈|前辈|同学|主人|朋友|众人|大伙|同伴|小姐|先生|"
                        r"不是|一个|已经|真的|什么|不要|可以|就是|现在|怎么|原来|还是|好像|这里|明天|今天|"
                        r"急忙|赶紧|这时|忽然|突然|于是|一边|马上|然后|竟然|那个|开始|终于|接着|轻轻|慢慢|悄悄")
_SUFFIX = r"(?:さん|様|さま|くん|君|先輩|ちゃん|先生|殿)"
_ZH_TITLE = r"(?:同学|小姐|先生|前辈|大人|老师|女士|酱|桑|君|阁下)"


def _caption(text):
    return re.sub(r"\\[cC]\[\d+\]", "", text).strip(" 　【】")


def _speaker_index(rows, scenes, state):
    """Join independent 101 captions to actual dialogue, never to a following 102."""
    turns = {(r["file"], r["location"].get("owner"), r["location"].get("index")): r
             for r in scenes if r["kind"] == "message"}
    speeches, spellings, owners = defaultdict(set), defaultdict(set), defaultdict(set)
    blocked = {p["source"] for p in state.state.get("characters", {}).values()}
    actors = defaultdict(set)
    for r in rows:
        loc = r["location"]
        if r["kind"] != "speaker" and not (r["kind"] == "db" and loc.get("field") == "name"):
            continue
        src, label = _caption(r["source"]), _caption(r["translation"])
        if not _CAPTION.fullmatch(src):
            continue
        if r["kind"] == "db":
            if r["file"] != "Actors.json":
                blocked.add(src)
                continue
            actors[src].add(loc.get("id"))
        if label:
            owners[label].add(src)
            spellings[src].add(label)
        if (r["status"] == "kept" or r["global_locked"] or r["id"] in state.state["overrides"]
                or r["source"] in state.state["global_previous"] or r.get("character_id")):
            blocked.add(src)
        if r["kind"] != "speaker":
            continue
        speech = turns.get((r["file"], loc.get("owner"), loc.get("index")))
        if (not label or not _SPOKEN_NAME.fullmatch(label) or _GENERIC_LABEL.fullmatch(src)
                or not local_qwen.same_game_controls(r["source"], r["translation"])
                or speech and (speech.get("ambiguous") or speech.get("ambiguous_voice")
                               or speech.get("speaker") != r["source"])):
            blocked.add(src)
        elif speech:
            speeches[src].add(speech["source"])
    trusted = {}
    for name, evidence in speeches.items():
        if name in blocked or len(evidence) < 3 or len(spellings[name]) != 1 or len(actors[name]) > 1:
            continue
        label, = spellings[name]
        if owners[label] == {name} and not _NOT_ALIAS.search(label):
            trusted[name] = label
    return trusted, set(spellings) | blocked, set(owners)


_QUOTE = " 　\r\n「『“（(【…"
_PARTICLE = re.compile("^" + _SUFFIX + r"?[はがもをのにとへで]")


def _variants(scenes, mentions):
    """Learn a localized spelling only at repeated, independent name positions.

    A common prefix is not the name if its end is unobserved. Compare both
    continuations, and exclude words also used without this original name.
    """
    votes = defaultdict(dict)
    for row in scenes:
        ref = mentions.get(row["id"])
        if not ref or not row["translation"]:
            continue
        name, target, labels = ref
        src = _caption(row["source"]).lstrip(_QUOTE)
        translated = _caption(row["translation"]).lstrip(_QUOTE)
        if not src.startswith(name):
            continue
        tail = src[len(name):]
        predicate = _PARTICLE.sub("", tail, count=1)
        address = speaker_slot(row, ref)
        subject = bool(re.match(_SUFFIX + "|[はがも]", tail))
        for n in range(2, min(7, len(translated)) + 1):
            alt, rest = translated[:n], translated[n:]
            if not _SPOKEN_NAME.fullmatch(alt):
                break
            if alt in labels or alt in target or target in alt or _NOT_ALIAS.search(alt):
                continue
            edge = (not rest or rest[0] in "，,。！？!?”」』、…"
                    or rest.startswith("的") and re.match(_SUFFIX + "?の", tail)
                    or re.match(_ZH_TITLE, rest) and re.match(_SUFFIX, tail))
            explicit = bool(address and _caption(address).lstrip(_QUOTE) == target + rest)
            votes[name, alt][row["source"]] = (predicate[:2], rest[:1], bool(edge), subject, explicit)
    variants = defaultdict(dict)
    for (name, alt), evidence in votes.items():
        if len(evidence) < 2:
            continue
        jp, zh, edges, subjects, explicit = zip(*evidence.values())
        if (len(set(jp)) < 2 or len(set(zh)) < 2 or not any(explicit) and sum(subjects) < 2):
            continue
        if any(alt in r["translation"] and name not in r["source"] for r in scenes):
            continue
        variants[name][alt] = any(explicit) or any(edges) and len(set(zh)) >= 3
    return variants


def speaker_mentions(rows, scenes, state, editable):
    """An exact visible mention of one independently attested person per location."""
    trusted, cast, labels = _speaker_index(rows, scenes, state)
    if not trusted:
        return {}, {}
    by_first = defaultdict(list)
    for name in cast:
        if name:
            by_first[name[0]].append(name)
    mentions, contextual = {}, set()
    confirmed = defaultdict(set)
    for r in scenes:
        if (r["id"] not in editable or r["kind"] not in ("message", "choice", "scroll")
                or r["kind"] == "choice" and not r["action_key"] or r.get("ambiguous_voice")
                or r.get("reference_hint") or r.get("continuity")):
            continue
        src, old = r["source"], r["translation"]
        if len(src) > 400 or re.search(r"\\(?![Cc]\[\d+\]|[.!|])|[<>{}ＡＢＸＹＺABXYZ]", src):
            continue
        plain = _caption(src)
        found = [n for ch in set(plain) for n in by_first[ch] if n in plain]
        if len(found) != 1:
            continue
        name, = found
        target = trusted.get(name)
        if not target or src.count(name) != 1:
            continue
        left, _, right = plain.partition(name)
        if re.search(r"[一-鿿々ァ-ヺー・A-Za-z0-9]$", left) or (
                re.match("[ぁ-ゖ]", name) and re.search("[ぁ-ゖ]$", left)
                and not re.search("[をのはがへともでにや]$", left)):
            continue
        head = not left.strip(_QUOTE)
        call = head and (not right or re.match(r"[、，。！？!?,…」』”\\]", right))
        human = re.match(_SUFFIX + r"|と(?:一緒|いっしょ|話|遊|行|帰|出|会|付き合)|に(?:会|逢|話|声|相談|聞|告白)|を(?:呼|助|誘|迎)|の(?:ところ|所へ|部屋|家に|家へ|こと)", right)
        choice = r["kind"] == "choice" and (re.match(r"(?:を選|にする|ルート|エンド|編)", right)
                 or any(other != name and any(other in s for s in r["after"]) for other in trusted))
        if not (call or human or _PARTICLE.match(right) or choice and re.match(r"ルート|エンド|編",right)):
            continue
        if target in old:
            confirmed[name].add(src)
            continue
        if head and re.match(r"(?:[我你他她它您咱]|自己|大家|那个人|对方)", _caption(old).lstrip(_QUOTE)):
            continue
        if not (call or human or choice):
            contextual.add(r["id"])
        mentions[r["id"]] = (name, target, labels)
    variants = _variants(scenes, mentions)
    aligned = {}
    for row in scenes:
        rid = row["id"]
        if rid not in mentions:
            continue
        name, target, labels = mentions[rid]
        old = row["translation"]
        alternatives = [alt for alt in variants[name] if old.count(alt) == 1]
        if len(alternatives) == 1:
            alt, = alternatives
            aligned[rid] = (alt, variants[name][alt])
        elif rid in contextual and (len(confirmed[name]) < 2 or not (
                re.match(r"[はがも]", _caption(row["source"]).partition(name)[2])
                or row["kind"] == "choice" or _caption(row["source"]).partition(name)[0].strip(_QUOTE))):
            # Ordinary nouns can share the spelling. A bare particle alone
            # cannot justify treating a possession or object as a person.
            del mentions[rid]
    return mentions, aligned


def _replace_mention(text, span, mention):
    name, target, labels = mention
    left, right = span
    old = text[left:right]
    if (not _SPOKEN_NAME.fullmatch(old) or old in labels or _NOT_ALIAS.search(old)
            or old == target or old in target or target in old or text.count(old) != 1):
        return ""
    return text[:left] + target + text[right:]


def speaker_slot(row, mention):
    """Only isolated addresses or paired button frames can be repaired without inference."""
    name, _, _ = mention
    src, text = row["source"], row["translation"]
    title = _ZH_TITLE + "?" if re.search(re.escape(name) + _SUFFIX, src) else ""
    slot = r"([一-鿿·・]{1,10}?)" + title
    start = r'[\s「『“【（(]*' + r"(?:\\[Cc]\[\d+\])?"
    end = r"(?:\\[Cc]\[0\])?(?=[、，,！!？?…。」』”）)】\\]|$)"
    if call := re.match(start + re.escape(name) + _SUFFIX + "?" + end, src):
        match = re.match(start + slot + end, text)
        if match and (bool(re.search(r"[一-鿿ぁ-ゖァ-ヺ]", src[call.end():]))
                      == bool(re.search(r"[一-鿿]", text[match.end():]))) and (
                src[call.end():].startswith(("、","，",",")) == text[match.end():].startswith(("、","，",","))):
            return _replace_mention(text, match.span(1), mention)
    if row["kind"] == "choice":
        for source, rendered in ((r"(?:を選ぶ|にする|を選択)", r"(?:选择|选中|选|就选|决定选){}"),
                                 (r"(?:の)?(?:ルート|編|エンド)", r"{}(?:的)?(?:线|路线|篇|结局|线路|分支)")):
            if (re.fullmatch(re.escape(name) + _SUFFIX + "?" + source, src)
                    and (match := re.fullmatch(rendered.format(slot), text))):
                return _replace_mention(text, match.span(1), mention)
    return ""


def variant_slot(row, mention, variant, draft=""):
    """Retain every word around an attested spelling, including the original punctuation."""
    if not variant:
        return ""
    name, target, _ = mention
    alt, strong = variant
    old = row["translation"]
    begin = old.index(alt)
    end = begin + len(alt)
    source = _caption(row["source"]).lstrip(_QUOTE)
    at_head = source.startswith(name) and _caption(old).lstrip(_QUOTE).startswith(alt)
    if not draft:
        if not strong or not (at_head or row["kind"] == "choice"):
            return ""
    else:
        left, _, right = draft.partition(target)
        matched = ((at_head and not _caption(left).strip(_QUOTE)) or
                   (len(left) >= 2 and old[:begin].endswith(left[-2:])) or
                   (len(right) >= 2 and old[end:].startswith(right[:2])))
        if not matched:
            return ""
    return _replace_mention(old, (begin, end), mention)


def aligned_speaker(row, mention, draft, variant=None):
    """Compare around the name. Never adopt the model's rewording of a usable line."""
    _, target, _ = mention
    old = row["translation"]
    if draft.count(target) != 1:
        return ""
    if not old or old == row["source"]:
        return draft
    if value := variant_slot(row, mention, variant, draft):
        return value
    # Compare punctuation-insensitively but map back to the exact original
    # span. No matching across a line break, tag, or multiple name fragments.
    def comparable(text):
        return [(ch, i) for i, ch in enumerate(text) if ch not in " ，,。.!！?？…、：:「」“”‘’"]
    left, _, right = draft.partition(target)
    prefix, suffix = comparable(left), comparable(right)
    letters = comparable(old)
    if not prefix and not suffix or len(letters) <= len(prefix) + len(suffix):
        return ""
    a, b = len(prefix), len(letters) - len(suffix)
    if ([c for c,_ in letters[:a]+letters[b:]] != [c for c,_ in prefix+suffix]):
        return ""
    # A dropped predicate can otherwise masquerade as part of a longer name.
    # Require an independent boundary for an unusually long inferred span.
    if b - a > max(3, len(target)) and not re.match(_ZH_TITLE, right):
        return ""
    if letters[b-1][0] in "的了是正又也着把都就很在还和":
        return ""
    return _replace_mention(old, (letters[a][1], letters[b-1][1]+1), mention)


def _plate_evidence(rows, locations, terms, *, conflicts_only):
    """Independent speeches from one event page, portrait and declared speaker."""
    protected = set(terms) if isinstance(terms, dict) else {t["source"] for t in terms or ()}
    for name, turns, collision in _quoted_plates(rows, conflicts_only=conflicts_only):
        actors = {(loc["file"], loc.get("id")) for loc in locations.get(name, ()) if _label(loc)}
        if collision or len(actors) > 1 or name in protected:
            continue
        votes = defaultdict(lambda: defaultdict(list))
        for row, label, speech in turns:
            if (row.get("status") not in ("translated", "needs_review")
                    or set(row.get("warnings", ())) - {"同页署名不一致"}
                    or any(row.get(k) for k in ("contextual","speaker","locked","pinned","global_locked","note"))
                    or not local_qwen.same_game_controls(row["source"], row["translation"])):
                continue
            votes[_plate_identity(row)][label].append((row, speech))
        for identity, labels in votes.items():
            yield name, identity, labels


def second_plates(rows, locations, editable, terms=()):
    """Allow one near spelling across branches only with three distinct matching turns."""
    updates = {}
    for _, _, labels in _plate_evidence(rows, locations, terms, conflicts_only=True):
        if len(labels) != 2:
            continue
        common, other = sorted(labels, key=lambda k: len(labels[k]), reverse=True)
        speeches = {s for _, s in labels[common]}
        if (len(speeches) < 3 or len(labels[other]) != 1 or len(common) != len(other)
                or sum(a != b for a, b in zip(common, other)) != 1):
            continue
        row, speech = labels[other][0]
        if row["id"] in editable and speech not in speeches:
            title, body = row["translation"].split("\n", 1)
            updates[row["id"]] = title.replace(other, common, 1) + "\n" + body
    return updates


def second_labels(rows, locations, editable, terms=()):
    """Keep a corroborated plain nameplate local when retrying a blank dialogue."""
    labels = {}
    for name, identity, votes in _plate_evidence(rows, locations, terms, conflicts_only=False):
        if len(votes) == 1:
            label, evidence = next(iter(votes.items()))
            if len({speech for _, speech in evidence}) >= 2:
                labels[identity, name] = label
    candidates = {}
    for row in rows:
        if (row["id"] not in editable or row["kind"] != "message" or row["translation"]
                or row.get("status") == "kept" or row.get("locked") or row.get("global_locked")):
            continue
        title, _, body = row["source"].partition("\n")
        label = labels.get((_plate_identity(row), title))
        if label and re.fullmatch(r"「.+」|『.+』|“.+”", local_qwen._CODE_RE.sub("", body).strip(), re.S):
            candidates[row["id"]] = label
    return candidates


def _resolve_plate_run(run, editable, updates):
    labels = defaultdict(list)
    for row, label, speech in run:
        if row["source"] not in editable or row.get("contextual") or row.get("speaker"):
            return
        labels[label].append((row, speech))
    if len(labels) != 2:
        return
    common, other = sorted(labels, key=lambda k: len(labels[k]), reverse=True)
    if (len(labels[other]) != 1 or len({s for _, s in labels[common]}) < 3
            or len(common) != len(other) or sum(a != b for a,b in zip(common,other)) != 1):
        return
    row, speech = labels[other][0]
    if any(s == speech for _, s in labels[common]):
        return
    head, body = row["translation"].split("\n", 1)
    updates[row["id"]] = head.replace(other, common, 1) + "\n" + body


def speaker_candidates(items, locations, quality, protected):
    """Repair only an echoed plate, corroborated by different turns, never prose or another field."""
    targets, bodies = defaultdict(set), defaultdict(set)
    owners = defaultdict(set)
    def plate(src, value):
        if src in protected or not value or "\n" not in src or "\n" not in value:
            return None
        rows = locations.get(src)
        if not rows or not all(r.get("kind") == "message" for r in rows):
            return None
        head, body = src.split("\n", 1)
        title, rendered = value.split("\n", 1)
        a, b = _PLATE.fullmatch(head), _PLATE.fullmatch(title)
        if (not a or not b or not re.fullmatch(r"[ァ-ヺー]{3,10}", a[1])
                or not (rm_embed.visible_kana(body) or re.search(r"[一-鿿][！？」]", body))
                or rm_embed.visible_kana(rendered)
                or not local_qwen._HAN_RE.search(rendered) or not local_qwen.same_game_controls(head, title)
                or not local_qwen.same_game_controls(body, rendered)):
            return None
        return a[1], b[1], local_qwen._CODE_RE.sub("", body).strip()

    for src, value in items.items():
        info = plate(src, value)
        if info and _ZH.fullmatch(info[1]):
            name, label, body = info
            targets[name].add(label)
            owners[label].add(name)
            bodies[name].add(body)
    for row in quality:
        if row["reason"] != "invalid":
            continue
        src, value = row["source"], row["translation"]
        info = plate(src, value)
        if not info:
            continue
        name, label, body = info
        if name != label or len(targets[name]) != 1 or len(bodies[name] - {body}) < 2:
            continue
        expected = next(iter(targets[name]))
        if owners[expected] == {name}:
            yield row, value.replace(name, expected, 1)


def _normal(text):
    # Orthographic variants inside a Han name, never within a loanword.
    return re.sub("(?<=[一-鿿])ヶ(?=[一-鿿])", "ケ", text)


def _label(row):
    return row.get("kind") == "speaker" or (
        row.get("kind") == "db" and row.get("file") in ("Actors.json", "Enemies.json")
        and row.get("field") == "name")


def _related(left, right):
    """Reject accidental first lines, predicates, nested names and short words."""
    if min(len(left), len(right)) < 3 or left in right or right in left:
        return False
    small, large = sorted((left, right), key=len)
    if len(small) == len(large):
        return sum(a != b for a, b in zip(small, large)) == 1
    return (len(large) == len(small)+1 and small[0] == large[0] and small[-1] == large[-1]
            and any(large[:i] + large[i+1:] == small for i in range(1, len(large)-1)))


def reconcile(items, locations, *, protected=(), glossary=(), variants=None):
    """Return proposed changes and warnings by source, without touching the table."""
    protected = set(protected)
    terms = defaultdict(set)
    explicit = glossary.items() if isinstance(glossary, dict) else (
        (t["source"], t["target"]) for t in glossary or ())
    for s, t in explicit:
        if _NAME.fullmatch(s) and _ZH.fullmatch(t):
            terms[_normal(s)].add(t)
    anchors = defaultdict(set)
    mentions = defaultdict(set)
    headers = defaultdict(set)
    ambiguous = {k for k, v in terms.items() if len(v) > 1}
    def records():
        for src, rows in locations.items():
            yield src, src, items.get(src) or "", rows
        for key, (src, text) in (variants or {}).items():
            yield key, src, text, locations[src]

    for key, src, value, rows in records():
        if key == src and _NAME.fullmatch(src) and any(map(_label, rows)):
            name = _normal(src)
            ids = {(r.get("file"), r.get("id")) for r in rows if _label(r) and r.get("kind") == "db"}
            if len(ids) > 1:
                ambiguous.add(name)
            anchors[name]  # Even an untranslated name can collide with another spelling.
            if _ZH.fullmatch(value):
                anchors[name].add(value)
        if "\n" in src and "\n" in value and any(r.get("kind") == "message" for r in rows):
            head = _normal(src.split("\n", 1)[0])
            title = value.split("\n", 1)[0]
            if _NAME.fullmatch(head) and _ZH.fullmatch(title):
                headers[head].add(title)
    owners = defaultdict(set)
    for name, targets in anchors.items():
        for label in targets | {name}:
            owners[label].add(name)
        if len(targets) > 1:
            ambiguous.add(name)
        # Derive a short form only when an actual address corroborates the split.
        for i in range(2, len(name)-1):
            if _ZH.fullmatch(name[i:]):
                mentions[name[:i]].add(name)
    rules = {}
    for name, labels in headers.items():
        if name not in anchors or name in ambiguous:
            continue
        targets = terms.get(name) or anchors[name]
        if len(targets) != 1:
            continue
        expected = next(iter(targets))
        for alt in labels - {expected}:
            if (not _related(expected, alt) or owners[alt] - {name} or owners[expected] - {name}):
                continue
            rules[name, alt] = (expected, re.compile(_LEFT + re.escape(name) + _RIGHT))
            for i in range(2, len(name)-1):
                short, tail = name[:i], name[i:]
                if (mentions[short] != {name} or short in anchors or short in ambiguous
                        or expected[-len(tail):] != alt[-len(tail):]):
                    continue
                old, new = alt[:-len(tail)], expected[:-len(tail)]
                if (min(len(old),len(new)) < 2 or old == new or owners[old] or owners[new]
                        or terms.get(short) and terms[short] != {new}):
                    continue
                call = re.compile(_LEFT + re.escape(short) + _TITLE)
                if any(call.search(_normal(s)) for s in locations):
                    # Bare possessives can also refer to places. Only use them
                    # when the same short form also acts as an identified subject.
                    subject = re.compile(_LEFT + re.escape(short) + r"[はが]")
                    possessive = "|の" if any(subject.search(_normal(s)) and old in v
                                               for s,v in items.items() if v) else ""
                    rules[short, old] = (new, re.compile(_LEFT + re.escape(short) + r"(?=" + _TITLE
                                                         + r"|は|が" + possessive + ")"))
    updates, warnings = {}, {}
    for key, src, value, rows in records():
        if not value or not any(r.get("kind") in rm_embed.DISPLAY_TEXT for r in rows):
            continue
        text = _normal(_FIELD.sub(" ", src))
        title, sep, _ = text.partition("\n")
        if (any(n in text for n in ambiguous) or sep and title in anchors and anchors[title]
                and value.split("\n", 1)[0] not in (terms.get(title) or anchors[title])):
            warnings[key] = "姓名写法待核"
        candidates = []
        for (name, old), (new, pattern) in rules.items():
            if old not in value or not pattern.search(text):
                continue
            if (src in protected or value.count(old) != 1 or new in value or len(pattern.findall(text)) != 1
                    or old in text or any(old in token for token in _FIELD.findall(value))
                    or not local_qwen.same_game_controls(src,value)):
                warnings[key] = "姓名写法待核"
                continue
            candidates.append(value.replace(old, new, 1))
        if len(set(candidates)) == 1 and src not in protected:
            updates[key] = candidates[0]
            warnings.pop(key, None)
        elif candidates:
            warnings[key] = "姓名写法待核"
    return updates, warnings

