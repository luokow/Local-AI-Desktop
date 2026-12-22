"""Resolve an omitted action only inside an evidenced pair of RPG Maker choices."""
from __future__ import annotations

import re

import local_qwen
import position_translation
import rm_choice_review
import rm_embed

# Only bare postponements. A transitive statement about stopping someone else,
# an ordinary "no" or a question about an action cannot be filled this way.
_DEFER = re.compile(r"(?:今は|いまは|今回は|今度は|ひとまず|一旦|とりあえず)?"
                    r"(?:やめ|止め|見送っ|控え)てお(?:く|きます)[。！!…]*")
# Sibling action, positive translation, already adequate refusal, branch command.
_ACTIONS = (
    (r"(?:[一-鿿ァ-ヺー]{1,10}(?:い?を|に))?(?:挑む|挑戦する)|(?:戦|闘)う|勝負する",
     r"(?:発起|发起|开始|进行)?(?:挑战(?:战斗)?|战斗|对战|决斗|一决胜负)", r"挑战|战斗|打|交手|迎战", "挑战", 301),
    (r"(?:[一-鿿ァ-ヺー]{1,10}を)?(?:買う|購入する)|買い物をする",
     r"(?:购买|购物|买入|买)", r"买|购", "购买", 302),
    (r"休む|休憩する|一休みする", r"休息(?:一下)?|歇息", r"休息|歇", "休息", None),
    (r"話す|話しかける|会話する", r"交谈|谈话|对话|聊天|说话", r"谈|说|聊|对话", "交谈", None),
    (r"セーブする|保存する", r"存档|保存(?:游戏)?", r"存档|保存", "存档", 352),
)
_BRANCH = {301, 302, 351, 352, 354, 201, 303, 103, 104}
_PUNCT = "。！!…"
_ANNOTATION = re.compile(r"[（(\[【][^）)\]】\r\n]{1,30}[）)\]】]")
_UNSPECIFIC_ACTIONS = {"继续选择", "移动到另一地点"}


def _matches_branch(commands, loc, expected):
    """Check the siblings at this command's indent, not an unrelated nested choice."""
    i, index = loc["index"], loc["choice"]
    if not commands or not 0 <= i < len(commands) or commands[i].get("code") != 102:
        return False
    level = commands[i].get("indent", 0)
    branches = {}
    current = None
    for step in commands[i+1:]:
        code, indent = step.get("code"), step.get("indent", 0)
        if indent < level or indent == level and code == 404:
            break
        if indent == level:
            args = step.get("parameters") or []
            if (code != 402 or len(args) < 2 or args[0] not in (0,1) or args[0] in branches
                    or args[1] != loc["after"][args[0]]):
                return False
            current = args[0]
            branches[current] = set()
        elif indent == level + 1 and current is not None and code in _BRANCH:
            branches[current].add(code)
    return (len(branches) == 2 and not branches[index]
            and (not branches[1-index] or branches[1-index] == {expected}))


def review(items, locations, editable, *, protected=(), data_dir=None):
    """Return machine decisions and review flags keyed by the actual location."""
    decisions, warnings, cache = {}, {}, {}
    for source, rows in locations.items():
        if not _DEFER.fullmatch(source) or source in protected:
            continue
        base = items.get(source, "")
        if not base or base == source or not re.fullmatch(r"[一-鿿]{1,16}[。！!…]*", base):
            continue
        for row in rows:
            if row.get("kind") != "choice" or not rm_choice_review._automatic_term_row(row):
                continue
            loc = row.get("location", row)
            key = position_translation.game_key(source, loc)
            choices = loc.get("after", [])
            warnings[key] = "选项动作待核"
            n = loc.get("choice")
            if (n not in (0,1) or len(choices) != 2 or choices[n] != source
                    or not isinstance(choices[1-n], str) or choices[1-n] in protected):
                continue
            positive = choices[1-n]
            sibling = items.get(positive, "")
            for pattern, target, adequate, verb, expected in _ACTIONS:
                if not re.fullmatch(pattern, positive.rstrip(_PUNCT)) or not re.fullmatch(target, sibling.rstrip(_PUNCT)):
                    continue
                if data_dir is not None:
                    owner = loc.get("file"), loc.get("owner")
                    if owner not in cache:
                        cache[owner] = rm_choice_review._owner_commands(data_dir, *owner)
                    if loc.get("branch") in (None, "outdated") or not _matches_branch(cache[owner],loc,expected):
                        break
                if (re.search(r"不|没|别|稍后|再说",base) and re.search(adequate,base)
                        or re.fullmatch(r"(?:这次|今天|现在)?(?:先)?(?:算了|不了|下次吧|以后再说|先等等)[。！!…]*",base)):
                    warnings.pop(key)
                elif source in editable:
                    decisions[key] = {"origin": "rm_scene_deferred_action", "base":base, "translation":"暂不"+verb}
                    warnings.pop(key)
                break
    return decisions, warnings


def safe_retry(source, candidate, terms=()):
    """A translated aside alone is never a translation of the button action."""
    if not isinstance(candidate, str) or not local_qwen.translation_ok(source, candidate, structured_game_text=True):
        return False
    original, value = (local_qwen._CODE_RE.sub("", s) for s in (source, candidate))
    if (not local_qwen._HAN_RE.search(value) or rm_embed.visible_kana(value)
            or len(_ANNOTATION.findall(original)) != len(_ANNOTATION.findall(value))):
        return False
    if (rm_embed.visible_kana(_ANNOTATION.sub("", original))
            and not local_qwen._HAN_RE.search(_ANNOTATION.sub("", value))):
        return False
    return all(t["target"] in candidate for t in local_qwen.matched_terms(source, terms))


def second_choices(rows, locations, editable, terms=(), data_dir=None):
    """Return high-confidence second-pass repairs keyed by review-row id.

    Only an actual RPG Maker event branch may identify the action behind a
    generic button.  The result is positional, so a shared source phrase does
    not alter a different occurrence.  Human changes, locks, existing first
    pass contextual decisions, plugin-bound lists and every non-generic choice
    remain outside this automatic pass.
    """
    if data_dir is None:
        return {}
    actions = rm_choice_review.inspect_choices(data_dir, locations)
    protected = rm_choice_review.button_bound_locations(data_dir, locations)
    updates = {}
    for row in rows:
        location = row.get("location")
        source = row.get("source")
        key = row.get("id")
        if (key not in editable or row.get("kind") != "choice" or not isinstance(location, dict)
                or not isinstance(source, str) or not rm_choice_review._automatic_term_row(row)
                or row.get("contextual")
                or position_translation.game_key(source, location) in protected):
            continue
        action, _ = actions.get(id(location), ("", ""))
        if (not action or action in _UNSPECIFIC_ACTIONS
                or source.lower().strip() not in rm_choice_review._GENERIC
                or not row.get("action_key") or row["action_key"] != location.get("branch")):
            continue
        expected, _ = rm_choice_review.action_wording(action, location.get("before"), terms)
        current = row.get("translation") or ""
        # Do not replace a usable, semantically neutral answer.  A rewrite is
        # allowed only for leftover Japanese or a provably different action.
        wrong = rm_choice_review.check_action(action, current, terms)
        residual = not current.strip() or rm_embed.visible_kana(local_qwen._CODE_RE.sub("", current))
        if residual or wrong:
            updates[key] = expected
    return updates

