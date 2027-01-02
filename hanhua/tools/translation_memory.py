"""Work-local translation decisions and optional, offline MemOS example search."""
from __future__ import annotations

import copy
from datetime import datetime
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import unicodedata
from uuid import uuid4

import context_terms


def fingerprint(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True).encode("utf8")).hexdigest()


def file_revision(path):
    return hashlib.sha256(path.read_bytes()).hexdigest() if path.is_file() else None


def source_file(name):
    """A display label, never a path from which to open an example."""
    if (isinstance(name, str) and name not in (".", "..")
            and not re.search(r'[\\/:\x00-\x1f]', name)):
        return name
    return ""


def revision_id(value):
    return value if isinstance(value, str) and re.fullmatch("[a-f0-9]{64}", value) else ""


_COUNT_DIGITS = str.maketrans("一二两三四五六七八九", "1223456789")
_COUNT_PREFIX = r"(?<![零〇一二两三四五六七八九十百千万亿\d.])"
_JP_COUNT = re.compile(_COUNT_PREFIX + r"([1-9])\s*(ターン|回(?!復)|本)")
_ZH_COUNT = re.compile(_COUNT_PREFIX + r"([1-9一二两三四五六七八九])\s*(回合|次|根)")
_COUNT_UNITS = {"ターン":"回合", "回":"次", "本":"根"}
_JP_LEVEL_UP = re.compile(r"レベルを\s*([1-9])\s*上げ")
_ZH_LEVEL_UP = re.compile(r"(?:提升|上升|提高|升)\s*([1-9一二两三四五六七八九])\s*级")


def _same_counts(src, dst):
    """Normalize one-digit counters only when both quantity and unit agree."""
    levels = sorted(_JP_LEVEL_UP.findall(src))
    if levels != sorted(n.translate(_COUNT_DIGITS) for n in _ZH_LEVEL_UP.findall(dst)):
        return False
    src, dst = _JP_LEVEL_UP.sub(" ", src), _ZH_LEVEL_UP.sub(" ", dst)
    counts = sorted((n, _COUNT_UNITS[u]) for n,u in _JP_COUNT.findall(src))
    values = sorted((n.translate(_COUNT_DIGITS),u) for n,u in _ZH_COUNT.findall(dst))
    if not (counts or levels) or counts != values:
        return False
    return sorted(re.findall(r"\d+(?:\.\d+)?", _JP_COUNT.sub(" ", src))) == sorted(
        re.findall(r"\d+(?:\.\d+)?", _ZH_COUNT.sub(" ", dst)))


def warnings(source, translated):
    if translated and source == translated:
        from translate_direct import ambiguous_label
        if ambiguous_label({"source":source,"reason":"echo"}):
            return ["同形短词"]
    if not translated or source == translated:
        return ["待翻译"]
    problems = []
    from local_qwen import payload_problem
    if payload_problem(source, translated):
        problems.append("译文异常")
    src, dst = [unicodedata.normalize("NFKC", value) for value in (source, translated)]
    if re.search(r"[ぁ-んァ-ヺ]", dst):
        problems.append("残留假名")
    numbers = lambda s: sorted(re.findall(r"\d+(?:\.\d+)?", s))
    if numbers(src) != numbers(dst) and not _same_counts(src, dst):
        problems.append("数字变化")
    # Remove just a confirmed expression of obligation. A second sentence
    # may contain a real prohibition or negative statement.
    if re.search(r"必须|务必|须要|需要|得(?:先|去|要|再|把|赶|回|到|找|做|走)|一定要|非.{1,16}不可|有必要|不得不",dst):
        src=re.sub(r"(?:なければ|なくては|ないと)(?:いけない|ならない|なりません|いけません)", "",src)
    if (re.search(r"(?:できない|できません|しない|しません|ませんでした|なかった|いけない|ならない|禁止|不可|無効)", src)
            and not re.search(r"不|没|無|无|未|勿|禁止|别|莫|难以|不得|禁用|失效|拒绝", dst)):
        problems.append("疑似漏否定")
    return problems


def _home():
    configured = os.environ.get("LOCALAI_MEMOS_HOME")
    if configured:
        return Path(configured).resolve()
    here = Path(__file__).resolve().parents[2]
    if (here / "node_modules/@memtensor/memos-local-plugin").is_dir():
        return here
    pointer = Path(os.environ.get("LOCALAPPDATA", "")) / "Local AI/workspace.txt"
    if pointer.is_file():
        project = Path(pointer.read_text("utf-8-sig").strip())
        if project.is_absolute() and project.name == "local-chat":
            return project.resolve().parent
    return here


def _embedding_text(row):
    # Put original first, so long context cannot displace it.
    return "\n".join(str(s)[:180] for s in (
        row["source"], row.get("speaker"), row.get("action"),
        *row.get("before", [])[-2:], *row.get("after", [])[:2],
    ) if s)


def _search(work, query, records):
    home = _home()
    script = Path(__file__).resolve().with_name("memos_lookup.mjs")
    node = shutil.which("node.exe" if os.name == "nt" else "node")
    index = work / ".translation-memory"
    if not node or not script.is_file() or not (home / "runtime/transformers-cache").is_dir():
        raise OSError("缺少本地检索组件")
    if not index.resolve().is_relative_to(work.resolve()) or index.is_symlink():
        raise ValueError("检索目录指向工作目录外")
    if index.is_dir():
        for file in index.glob("memos.db*"):
            if file.is_symlink() or not file.is_file() or file.stat().st_nlink > 1:
                raise ValueError("检索索引路径异常")
    keys = {fingerprint([row["id"], row["source"], row["location"]]): row for row in records}
    request = {"directory": str(index), "query": _embedding_text(query),
               "items": [{"id": key, "text": _embedding_text(row)} for key, row in keys.items()]}
    env = {k: v for k, v in os.environ.items() if k.upper() in
           {"PATH", "SYSTEMROOT", "WINDIR", "HOMEDRIVE", "HOMEPATH", "USERPROFILE", "APPDATA",
            "LOCALAPPDATA", "TEMP", "TMP", "PROGRAMFILES", "PROGRAMDATA", "PATHEXT"}}
    env.update(HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1", HF_HUB_DISABLE_TELEMETRY="1")
    result = subprocess.run([node, str(script), str(home)], cwd=home, env=env,
                            input=json.dumps(request, ensure_ascii=False).encode("utf8"),
                            capture_output=True, timeout=45, check=True,
                            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    raw = next((s for s in reversed(result.stdout.decode("utf8").splitlines())
                if s.startswith("LOCALAI_MEMORY ")), "")
    data = json.loads(raw.removeprefix("LOCALAI_MEMORY "))
    scores = {keys[hit["id"]]["id"]: hit["score"] for hit in data.pop("hits") if hit["id"] in keys}
    return scores, data


def _relation(anchor, other):
    if other["status"] == "kept":
        return False, "已保留原文"
    if other.get("locked") or other.get("global_locked"):
        return False, "已有锁定译文"
    if anchor["source"] != other["source"]:
        return False, "不同原文，仅供参考"
    if anchor["kind"] != other["kind"]:
        return False, "文字用途不同"
    if (anchor.get("speaker") != other.get("speaker")
            or anchor.get("character_id") != other.get("character_id")):
        return False, "说话人不同"
    if anchor["kind"] == "message" and anchor.get("after", []) != other.get("after", []):
        return False, "同组选项不同"
    if anchor["kind"] == "choice":
        if not anchor.get("action") or not other.get("action"):
            return False, "操作待确认"
        if (anchor["action"] != other["action"] or not anchor.get("action_key")
                or anchor["action_key"] != other.get("action_key")):
            return False, "下一步操作不同"
        if sorted(anchor.get("after", [])) != sorted(other.get("after", [])):
            return False, "同组选项不同"
    if (anchor.get("before", [])[-1:] != other.get("before", [])[-1:]
            or (anchor["kind"] == "message" and anchor.get("following", []) != other.get("following", []))
            or (anchor["kind"] not in ("message", "choice") and anchor.get("after", [])[:1] != other.get("after", [])[:1])):
        return False, "相邻内容不同，请逐处核对"
    if anchor["kind"] == "bubble" and not (anchor["before"] or anchor["after"]):
        return False, "缺少相邻文字"
    if other.get("ambiguous") or anchor.get("ambiguous"):
        return False, "位置待确认"
    if anchor["translation"] == other["translation"]:
        return False, "译文已一致"
    return True, "同一操作与语境" if anchor.get("action") else "说话人与近邻一致" if anchor.get("speaker") else "同原文与相邻内容"


def _position(loc):
    return loc.get("file"), loc.get("owner"), loc.get("index")


def _dialogue_context(review, source):
    """Collect immediate turns and enclosing choices once for an exact-source comparison."""
    from itertools import groupby
    import rm_choice_review
    import rm_version_bridge
    import story_context

    points = [p for p in review.locations[source] if p.get("kind") == "message"]
    routes = rm_choice_review.inspect_choices(review.source_data, {source: points}, include_dialogue_branches=True)
    # A change of speaker clears the model's history. The preceding question
    # still matters to the player, as does the reply of the next speaker.
    pages = {_position(p)[:2] for p in points}
    scenes = story_context.scene_rows(
        dict(id=_position(p), source=s, location=p) for s, entries in review.locations.items() for p in entries
        if p.get("kind") == "message" and _position(p)[:2] in pages)
    turns = {r["id"]: (r["speaker"], r["source"]) for r in scenes}
    result = {}
    matches = (r for r in scenes if r["source"] == source)
    for _, rows in groupby(matches, key=lambda r: r["file"]):
        files = {}  # A common reply can occur on many maps. Retain just this map.
        for r in rows:
            # Older locations omitted the portrait. Read the original command
            # without upgrading the record or changing its saved identity.
            loc = r["location"]
            face = rm_version_bridge.portrait(review.source_data, loc, files)
            neighbors = tuple(tuple(turns[t["id"]] for t in r[k]) for k in ("previous", "following"))
            result[r["id"]] = face, routes.get(id(loc)), neighbors
    return result


class WorkMemory:
    """Mix-in for game and image review. Nothing here writes a game or an image."""
    def check_current(self):
        if file_revision(self.review_path) != self._revision:
            raise ValueError("复核记录在另一窗口发生了变化，请重新打开后再修改。")

    def _current_rows(self):
        return {r["id"]: r for r in self.rows()}

    def _comparison(self, row):
        context = None

        def compare(anchor, other):
            nonlocal context
            can, reason = _relation(anchor, other)
            if can and context_terms.applied(self, other):
                return False, "已保留原文" if other["translation"] == other["source"] else "术语不一致"
            if not can or row["kind"] != "message":
                return can, reason
            if context is None:
                context = _dialogue_context(self, row["source"])
            face, branch, neighbors = context[_position(anchor["location"])]
            target_face, target_branch, target_neighbors = context[_position(other["location"])]
            if face is None or target_face is None or (face != target_face and not anchor.get("character_id")):
                return False, "位置待确认"
            if branch != target_branch:
                return False, "下一步操作不同"
            if neighbors != target_neighbors:
                return False, "相邻内容不同，请逐处核对"
            if not (anchor.get("speaker") or anchor.get("character_id") or face or branch
                    or any(neighbors) or anchor.get("before") or anchor.get("following") or anchor.get("after")):
                return False, "缺少相邻文字"
            return can, reason
        return compare

    def _example(self, row, edit, *, detached=False):
        # Matching evidence may be rebound during an upgrade. The confirmation
        # belongs to the original line, even if its current owner has changed.
        saved = edit.get("example_origin")
        saved = saved if isinstance(saved, dict) else {}
        origin = self._read_origin(row, edit, saved, detached)
        for field in ("character_id", "character_name", "character_label"):
            if isinstance(saved.get(field), str):
                origin[field] = saved[field]
        if not detached and not row.get("global_example"):
            origin["voice_changed"] = any(origin.get(k) != row.get(k) for k in ("character_id", "character_name"))
        return dict(row, origin=origin, detached=detached)

    @staticmethod
    def _remembered(edit):
        return (edit.get("locked") and edit.get("remember", True)
                and not any(edit.get(k) for k in ("automatic", "pinned", "keep")))

    @staticmethod
    def _same_text(edit, source, translation):
        # A lock can survive an independent change to the table or the edit.
        # Never attribute that change to the old confirmation.
        saved = edit.get("example_origin")
        return (not isinstance(saved, dict) or "text" not in saved
                or saved["text"] == fingerprint([source, translation]))

    def memory_records(self, rows=None, *, unverified=None):
        active = []
        globals_seen = set()
        for row in self.rows() if rows is None else rows:
            edit = self.state["overrides"].get(row["id"])
            if row["status"] == "kept" or not row["translation"] or row["translation"] == row["source"]:
                continue
            if edit:
                if not self._remembered(edit) or not row.get("locked"):
                    continue
                if edit.get("source") != row["source"] or edit.get("translation") != row["translation"]:
                    if unverified is not None:
                        unverified.add(row["id"])
                    continue
            elif row.get("global_locked") and row["source"] not in globals_seen:
                if row["source"] in self.state.get("forgotten_global", []):
                    continue
                globals_seen.add(row["source"])
                row = dict(row, global_example=True, speaker="", character_name="", character_id=None,
                           action="", action_label="", before=[], after=[], note="", file="", location={})
                edit = {"example_origin": self.state.get("global_origins", {}).get(row["source"])}
            else:
                continue
            if not self._same_text(edit, row["source"], row["translation"]):
                if unverified is not None:
                    unverified.add(row["id"])
                continue
            example = self._example(row, edit)
            if reason := self._reference_reason(example):
                example["reason"] = reason
            active.append(example)
        return active

    def _detached_examples(self, source, unverified):
        # Never index unbound decisions or let them participate in a batch.
        unmatched = getattr(self, "unmatched", self.state.get("unmatched", {}))
        for key, edit in unmatched.items():
            text = edit.get("translation")
            if (edit.get("source") != source or not self._remembered(edit)
                    or not isinstance(text, str) or not text.strip() or text == source):
                continue
            if not self._same_text(edit, source, text):
                unverified.add(key)
                continue
            row = dict(id="previous-" + fingerprint(key), source=source, translation=text, location={},
                       note=edit.get("note", ""), file="", before=[], after=[], speaker=None)
            yield self._example(row, edit, detached=True)

    @staticmethod
    def _reference_reason(row):
        origin = row["origin"]
        if row.get("global_example"):
            return "本作曾确认整句，仅供参考"
        if row.get("detached"):
            return "原位置未匹配，仅供参考"
        if origin.get("version") and origin.get("current_version") and origin["version"] != origin["current_version"]:
            return "来源版本不同，仅供参考"
        if not origin.get("verified"):
            return "来源未核实，仅供参考"
        if origin.get("voice_changed"):
            return "角色标记已变化，仅供参考"
        return ""

    def recall(self, key):
        self.check_current()
        rows = self._current_rows()
        if key not in rows:
            raise ValueError("位置已变化，请重新打开。")
        query = rows[key]
        unverified = set()
        examples = self.memory_records(rows.values(), unverified=unverified)
        scores, meta, engine = {}, {}, "local"
        if examples or (self.work / ".translation-memory/memos.db").is_file():
            try:
                scores, meta = _search(self.work, query, examples)
                engine = "memos"
            except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError):
                pass  # The authoritative record is local. Never fall back to network or chat.
        examples.extend(self._detached_examples(query["source"], unverified))
        hits = []
        compare = self._comparison(query)
        for row in examples:
            restricted = self._reference_reason(row)
            if (row["id"] == key and not restricted and not row["origin"].get("moved")
                    and not row["origin"].get("inherited")):
                continue
            exact = row["source"] == query["source"]
            same_speaker = bool(row.get("speaker")) and row["speaker"] == query.get("speaker")
            same_action = bool(row.get("action")) and row["action"] == query.get("action")
            score = scores.get(row["id"], 0)
            if not exact and score < 0.55:
                continue
            if restricted:
                can, reason = False, restricted
            elif not exact:
                can, reason = False, "MemOS 相近例句，仅供参考"
            else:
                can, reason = compare(row, query)
            rank = (int(exact), int(can), int(same_action), int(same_speaker), score)
            hits.append(dict(row, eligible=can, reason=reason, rank=rank))
        hits.sort(key=lambda row: row["rank"], reverse=True)
        hits = hits[:24]
        # Check only the visible matches, grouped by source file. The user can
        # leave this window open, so actions still validate again at click time.
        live = [r for r in hits if r["origin"].get("verified")]
        if live:
            invalid = self._invalid_example_ids([query, *live])
            for hit in live:
                if key in invalid or hit["id"] in invalid:
                    hit.update(eligible=False, reason="文件或位置有变化或无法核实，仅供参考")
                if hit["id"] in invalid:
                    hit["origin"].update(verified=False, stale=True)
        self.check_current()
        return {"engine": engine, "hits": hits, "count": len(examples), "unverified": len(unverified), **meta}

    def check_example_inputs(self, rows):
        if self._invalid_example_ids(rows):
            raise ValueError("文件或位置已变化，无法核实。请重新打开复核。")

    def check_example_fill(self, query, example):
        """A hit is a preview, never authorization to fill a different draft."""
        self.check_current()
        compare = self._comparison(query)
        if not example.get("eligible") or self._reference_reason(example) or not compare(example, query)[0]:
            raise ValueError("此例仅供参考。")
        self.check_example_inputs([query, example])

    def _save_examples(self, edits, **changes):
        """Failed confirmations must not appear in recall or leak into the next save."""
        previous = self.state
        overrides = previous["overrides"].copy()
        for key, edit in edits.items():
            if edit is None:
                overrides.pop(key, None)
            else:
                overrides[key] = edit
        self.state = dict(previous, overrides=overrides, **changes)
        if "last_batch" in changes and changes["last_batch"] is None:
            self.state.pop("last_batch")
        try:
            self.save()
        except BaseException:
            self.state = previous
            raise

    def forget_example(self, key):
        self.check_current()
        row = self._current_rows().get(key)
        if not row:
            raise ValueError("该位置已失效。")
        if key in self.state["overrides"]:
            self._save_examples({key: dict(self.state["overrides"][key], remember=False)})
        elif row.get("global_locked"):
            blocked = list(self.state.get("forgotten_global", []))
            if row["source"] not in blocked:
                blocked.append(row["source"])
            self._save_examples({}, forgotten_global=blocked)
        else:
            raise ValueError("此处没有已确认的译例。")

    def protect_here(self, key):
        """Lock current Chinese without promoting a machine suggestion to memory."""
        self.check_current()
        row = self._current_rows().get(key)
        if (not row or row.get("ambiguous") or row.get("action_key") == "outdated" or not row.get("translation")
                or row["translation"] == row["source"] or row["status"] == "kept"):
            raise ValueError("该位置没有可保留的现有译文。")
        edit = self.make_edit(row, row["translation"], note=row["note"])
        edit.update(remember=False, pinned=True)
        self._save_examples({key: edit})

    def similar(self, key):
        rows = self._current_rows()
        anchor = rows[key]
        blocked = self._anchor_restriction(anchor)
        compare = self._comparison(anchor)
        result = []
        for row in rows.values():
            if row["id"] == key or row["source"] != anchor["source"]:
                continue
            can, reason = (False, blocked) if blocked else compare(anchor, row)
            result.append(dict(row, eligible=can, reason=reason))
        return sorted(result, key=lambda row: not row["eligible"])

    def _anchor_restriction(self, row):
        edit = self.state["overrides"].get(row["id"])
        if edit and row.get("locked") and not edit.get("keep"):
            if edit.get("source") != row["source"] or not self._same_text(edit, row["source"], row["translation"]):
                return "来源未核实，仅供参考"
            return self._reference_reason(self._example(row, edit))
        return ""

    def adopt_similar(self, key, selected):
        self.check_current()
        chosen = set(selected)
        rows = self._current_rows()
        anchor = rows.get(key)
        if not chosen or not anchor or not anchor["locked"] or anchor["status"] == "kept":
            raise ValueError("请先单独确认一处译文，再选择同类位置。")
        compare = self._comparison(anchor)
        if self._anchor_restriction(anchor) or any(
                k == key or k not in rows or not compare(anchor, rows[k])[0] for k in chosen):
            raise ValueError("所选项包含疑似反例或受保护位置，未修改。")
        self.check_example_inputs([anchor, *(rows[k] for k in chosen)])
        before, after = {}, {}
        for k in chosen:
            row = rows[k]
            before[k] = copy.deepcopy(self.state["overrides"].get(k))
            after[k] = self.make_edit(row, anchor["translation"], note=anchor.get("note", ""))
            after[k]["inherited_from"] = key
        self._save_examples(after, last_batch={"before": before, "after": copy.deepcopy(after)})
        return len(chosen)

    def undo_batch(self):
        self.check_current()
        batch = self.state.get("last_batch")
        if not batch:
            raise ValueError("没有可撤回的同类改译。")
        if any(self.state["overrides"].get(k) != v for k, v in batch["after"].items()):
            raise ValueError("有位置已移动或又被编辑过，为保护新决定，未整批撤回。")
        self._save_examples(batch["before"], last_batch=None)
        return len(batch["before"])

    def make_edit(self, row, text, *, note="", lock=True, keep=False):
        if not keep:
            self.validate(row["source"], text)
        edit = {"source": row["source"], "translation": text, "locked": bool(lock),
                "evidence": self._location_evidence(row["location"]), "note": str(note).strip()[:300],
                "previous": row["translation"], "keep": keep, "remember": not keep,
                "edited": datetime.now().isoformat(timespec="seconds"), "decision": uuid4().hex}
        if lock and not keep and text != row["source"]:
            origin = self._capture_origin(row)
            origin["text"] = fingerprint([row["source"], text])
            if row.get("character_id") and row.get("character_name"):
                person = self.state.get("characters", {}).get(row["character_id"], {})
                origin.update(character_id=row["character_id"], character_name=row["character_name"],
                              character_label=row.get("character_label", person.get("label", "")))
            edit["example_origin"] = origin
        return edit
