"""Confirmed forms of address belong to an individual game and dialogue location."""
from __future__ import annotations

from copy import deepcopy
from collections import Counter
import os
import re

import local_qwen
import translation_memory as tm
from player_request import parse_request

_TAG = re.compile(r"^(?:\\[cC]\[\d+\])?【([^】\n]+)】(?:\\[cC]\[\d+\])?\s*")
_CODE = re.compile(r"\\[a-zA-Z]+\[\d+\]")
_TITLE = re.compile(
    r"(?:ご|御)?主人(?:さま|様)?|お(?:父|母|兄|姉|爺|婆)(?:さん|ちゃん|様|さま)|"
    r"(?:[ァ-ヺー]{2,16}|[一-鿿]{1,5})(?:ちゃん|さん|くん|さま|様|君|殿)|"
    r"お嬢様|坊ちゃま|先生|先輩|隊長|師匠|陛下|兄貴|姉貴|旦那様"
)
_DYNAMIC_TITLE = re.compile(r"\\[nN]\[(\d+)](さん|くん|君|様|さま|ちゃん|殿)")
_DYNAMIC_CHINESE_TITLE = re.compile(r"\\[nN]\[(\d+)](先生|小姐|女士)")
_UNKNOWN_SPEAKER = re.compile(r"(?:[?？…。・\s]+|不明(?:な人物)?|unknown)", re.I)


def parts(row, field="source"):
    text = row[field] or ""
    match = _TAG.match(text)
    speaker = (row.get("speaker") or "").strip()
    if match:
        tag = match[1].strip()
        if field == "source":
            speaker = tag if not speaker or speaker == tag else ""
        text = text[match.end():]
    return speaker, text


def titles(row):
    text = parts(row)[1]
    return list(dict.fromkeys([*_TITLE.findall(text),
                               *(m.group(0) for m in _DYNAMIC_TITLE.finditer(text))]))


def exchanges(rows):
    import story_context
    names = Counter(r["source"] for r in rows if r["kind"] == "db" and
                    r["file"] == "Actors.json" and r["location"].get("field") == "name")
    by_id = {r["id"]:r for r in rows}
    for turn in story_context.scene_rows(rows):
        if turn["kind"] != "message":
            continue
        r = by_id[turn["id"]]
        who = parts(r)[0]
        r["uncertain_speaker"] = turn["ambiguous"] or names[who] > 1
        if turn["previous"]:
            previous = turn["previous"][0]
            name = parts(previous)[0]
            if name and name != who and not _UNKNOWN_SPEAKER.fullmatch(name) and not previous.get("uncertain_speaker"):
                r["other_speaker"] = name


def identity(row):
    speaker, _ = parts(row)
    return ["" if row.get("uncertain_speaker") or _UNKNOWN_SPEAKER.fullmatch(speaker) else speaker,
            list(row["location"].get("face") or []), row.get("other_speaker", "")]


def speaker_identity(row):
    """Identity of the person speaking, deliberately excluding the addressee."""
    speaker, _ = parts(row)
    return ["" if row.get("uncertain_speaker") or _UNKNOWN_SPEAKER.fullmatch(speaker) else speaker,
            list(row["location"].get("face") or [])]


def address_evidence(row, word=""):
    """Return a visible, weak addressee clue from this game's existing dialogue.

    A preceding named speaker can be useful for grouping a turn, but it does
    not prove who is being addressed.  It is therefore never promoted to a
    character relation or silently shared across a different clue.
    """
    dynamic = _DYNAMIC_TITLE.fullmatch(word or "")
    if dynamic:
        actor = dynamic.group(1)
        return dict(key="actor:" + actor, actor_id=actor,
                    text=f"称呼对象：\\N[{actor}]（原文直接呼语；本作角色编号）")
    other = (row.get("other_speaker") or "").strip()
    if other:
        return dict(key="previous:" + other,
                    text=f"可能对象线索：前一句由 {other} 发言（仍需逐句确认）")
    return dict(key="", text="称呼对象：未能从现有对白确认（候选需由玩家逐句确认）")


def direct(text, word):
    if not word or text.count(word) != 1:
        return False
    left, right = text.split(word)
    # A mention with a particle, possessive, compound or another named
    # addressee is not evidence that the speaker is addressing this person.
    if re.search(r"\\[nN]\[\d+\]", left):
        return False
    left = _CODE.sub("", left).rstrip()
    right = _CODE.sub("", right).lstrip()
    if left and left[-1] not in "、，,？！!?。…「『":
        return False
    return (not right or right[0] in "、，,。！？!?…～〜」』"
            or bool(re.match(r"(?:っ[！!？?♥]|[一-鿿][ぁ-ゖ]+[？?])", right)))


def annotate_title_conflicts(rows):
    """Flag explicit dynamic-name title conflicts without inferring an identity.

    This is deliberately a review annotation only.  A dynamic actor reference
    is useful evidence only when it is one direct vocative in both source and
    translation; mentions, repeated references, protected rows and any name
    lookup are kept out of the decision.
    """
    grouped = {}
    for row in rows:
        if (row.get("kind") != "message" or row.get("locked") or row.get("global_locked")
                or row.get("pinned") or row.get("status") == "kept"):
            continue
        source = parts(row)[1]
        translated = parts(row, "translation")[1]
        originals = list(_DYNAMIC_TITLE.finditer(source))
        chinese = list(_DYNAMIC_CHINESE_TITLE.finditer(translated))
        if len(originals) != 1 or len(chinese) != 1:
            continue
        original, rendered = originals[0], chinese[0]
        if (original.group(1) != rendered.group(1)
                or not direct(source, original.group(0))
                or not direct(translated, rendered.group(0))):
            continue
        kind = "male" if rendered.group(2) == "先生" else "female"
        grouped.setdefault((original.group(1), original.group(2)), {}).setdefault(kind, []).append(row)
    for variants in grouped.values():
        if set(variants) >= {"male", "female"}:
            for row in [*variants["male"], *variants["female"]]:
                warnings = row.setdefault("warnings", [])
                if "角色称呼冲突待核" not in warnings:
                    warnings.append("角色称呼冲突待核")
                row["status"] = "needs_review"


def protected(state, r, terms, *, hint=False):
    s = r["source"]
    if (r["locked"] or r["global_locked"] or r["pinned"] or r["status"] == "kept"
            or r["id"] in state["overrides"] or s in state.get("global_previous", {})
            or any(x.get("source") == s for x in state.get("unmatched", {}).values())):
        return "已保护或有手改"
    if any(local_qwen.matched_terms(s, terms)) or r.get("character_issues"):
        return "本作术语或角色决定"
    if not hint and (not r["translation"] or r["translation"] == s):
        return "尚无译文"
    return ""


def replacement(r, old, new, *, single=False):
    text = r["translation"]
    _, body = parts(r, "translation")
    if text.count(old) != 1 or body.count(old) != 1 or old not in _CODE.sub("", body):
        return ""
    at = text.index(old)
    prefix = _CODE.sub("", body.split(old, 1)[0]).rstrip()
    if ((prefix and prefix[-1] not in "、，,？！!?。…「『“‘～~：:"
            and not (single and prefix[-1] in "的是向给跟让找叫问见"))
            or text[at + len(old):].startswith(("们", "們"))
            or any(m.start() < at + len(old) and at < m.end() for m in _CODE.finditer(text))):
        return ""
    return text.replace(old, new, 1)


def matches(rule, r):
    target = rule.get("target", "")
    clue = address_evidence(r, rule["word"])["key"]
    same_target = (target == "unknown" and not clue) or clue == target
    return (r["kind"] == "message" and target and speaker_identity(r) == rule["who"]
            and same_target
            and direct(parts(r)[1], rule["word"]))


def memories(state, rows):
    """Only an extant, unchanged confirmation can teach future lines."""
    rules = {}
    for r in rows:
        edit = state["overrides"].get(r["id"], {})
        rule = edit.get("address")
        # Earlier records carried an invisible third identity element.  Keep
        # them useful only as review hints after upgrading, never as a broad
        # automatic relation.
        if rule and "target" not in rule and len(rule.get("who", [])) >= 2:
            prior = rule["who"]
            rule = dict(rule, who=prior[:2],
                        target=("previous:" + prior[2] if len(prior) > 2 and prior[2]
                                else "unknown"), legacy=True)
        if rule and edit.get("locked") and matches(rule, r):
            k = tm.fingerprint([rule["who"], rule["target"], rule["word"]])
            if k in rules and rules[k] != rule:
                rules[k] = None
            else:
                rules[k] = rule
    return [v for v in rules.values() if v]


def annotate(state, rows, terms):
    exchanges(rows)
    for rule in memories(state, rows):
        for r in rows:
            translation = r["translation"] or ""
            if (matches(rule, r) and not protected(state, r, terms, hint=True)
                    and rule["new"] not in translation
                    and (not translation or translation == r["source"] or
                         replacement(r, rule["old"], rule["new"]))):
                r["address_hint"] = rule
                r["warnings"].append("称呼待确认")
                if rule["target"] == "unknown":
                    r["warnings"].append("称呼对象未知，待确认")
                r["status"] = "needs_review"


class PlayerEdits:
    def player_preview(self, key, request, word=""):
        rows = self.rows()
        exchanges(rows)
        anchor = next((r for r in rows if r["id"] == key and r["kind"] == "message"), None)
        if not anchor:
            raise ValueError("请先选中一处游戏对白。")
        old, new, here = parse_request(request, anchor["translation"])
        if not all(re.fullmatch(r"[一-鿿ぁ-ヺーA-Za-z·]{1,16}", t) for t in (old, new)):
            raise ValueError("请只填写称呼，不要包含符号或控制码。")
        terms = local_qwen.local_terms(os.getenv("HANHUA_GLOSSARY", ""))
        why = protected(self.state, anchor, terms)
        if why:
            raise ValueError(why + "，请返回正文核对。")
        tokens = titles(anchor)
        if not word and len(tokens) == 1:
            word = tokens[0]
        valid_word = (re.fullmatch(r"[一-鿿々ぁ-ヺーA-Za-z]{1,24}", word)
                      or _DYNAMIC_TITLE.fullmatch(word))
        if word and (word not in parts(anchor)[1] or not valid_word):
            raise ValueError("请核对原文中的称呼。")
        who = speaker_identity(anchor)
        anchor_evidence = address_evidence(anchor, word)
        target = anchor_evidence["key"]
        manual_target = bool(who[0] and not here and not target)
        rule = dict(who=who, target=target or ("unknown" if manual_target else ""),
                    word=word, old=old, new=new)
        if word and not direct(parts(anchor)[1], word) and not here:
            raise ValueError("可能只是在提及此人。确实要改请在请求前加“只改这句，”。")
        can_link = bool(who[0] and not here and target and matches(rule, anchor))
        if can_link and any(p["who"] == who and p["target"] == target and p["word"] == word and p != rule
                            for p in memories(self.state, rows)):
            raise ValueError("此称呼已有不同偏好，请先撤回旧决定。")
        edits, skipped = {}, {}
        evidence = {r["id"]: address_evidence(r, word) for r in rows
                    if r["kind"] == "message" and word and word in parts(r)[1]}
        for r in rows:
            k = r["id"]
            if k != key:
                if here or r["kind"] != "message" or not word or word not in parts(r)[1]:
                    continue
                why = protected(self.state, r, terms)
                if not why and speaker_identity(r) != who:
                    why = "说话人或头像不同"
                same_unknown_target = (who[0] and not anchor_evidence["key"] and not evidence[k]["key"] and not here
                                       and speaker_identity(r) == who and direct(parts(r)[1], word))
                if not why and (not can_link or not matches(rule, r)) and not same_unknown_target:
                    why = ("称呼对象线索不同，需确认" if evidence[k]["key"]
                           else "称呼对象未能确认")
                if why:
                    skipped[k] = why
                    continue
            proposed = replacement(r, old, new, single=k == key and here)
            if proposed:
                self.validate(r["source"], proposed)
                if set(self.checks(r, proposed)) - set(r["warnings"]):
                    proposed = ""
            if not proposed:
                if k == key:
                    raise ValueError("请核对称呼在正文中的位置和控制码。")
                skipped[k] = "旧称不一致或位置待核"
                continue
            edits[k] = proposed
        return dict(key=key, request=request, rule=rule, edits=edits, skipped=skipped,
                    evidence=evidence, can_link=can_link, manual_target=manual_target,
                    revision=self._revision)

    def player_confirm(self, plan, selected, *, remember=False, same_target=False):
        self.check_review_inputs()
        key, rule = plan["key"], plan["rule"]
        fresh = self.player_preview(key, plan["request"], rule["word"])
        keys = set(selected)
        manual_memory = plan.get("manual_target") and same_target and len(keys) > 1
        if (fresh != plan or key not in keys or keys - plan["edits"].keys()
                or (remember and not (plan["can_link"] or manual_memory))):
            raise ValueError("预览或选择已有变化，请重新预览。")
        rows = self._current_rows()
        exchanges(list(rows.values()))
        after = {}
        for k in keys:
            r = rows[k]
            self.check_screenshot_target(r)
            edit = self.make_edit(r, plan["edits"][k], note=plan["request"])
            edit["address_context"] = identity(r)
            if remember and k == key:
                edit["address"] = deepcopy(rule)
            after[k] = edit
        self._player_store(after, True)
        return len(after)

    def player_undo(self):
        self.check_review_inputs()
        last = self.state.get("last_address")
        changed = (set(self.state["global_locks"]) | set(self.state["kept"])
                   | set(self.state.get("global_previous", {})))
        if not last or any(self.state["overrides"].get(k) != v or v["source"] in changed
                           for k, v in last.items()):
            raise ValueError("没有可撤回的称呼改译，或该处后来又改过。")
        self._player_store(last, False)
        return len(last)

    def _player_store(self, edits, adding):
        prior = self.state
        self.state = deepcopy(prior)
        if adding:
            self.state["last_address"] = deepcopy(edits)
            self.state["overrides"].update(edits)
        else:
            self.state.pop("last_address")
            for key in edits:
                self.state["overrides"].pop(key)
        try:
            self.save()
        except Exception:
            self.state = prior
            raise

