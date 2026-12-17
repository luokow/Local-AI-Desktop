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


def fingerprint(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True).encode("utf8")).hexdigest()


def file_revision(path):
    return hashlib.sha256(path.read_bytes()).hexdigest() if path.is_file() else None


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
    if anchor["kind"] == "choice":
        if not anchor.get("action") or not other.get("action"):
            return False, "操作待确认"
        if (anchor["action"] != other["action"] or not anchor.get("action_key")
                or anchor["action_key"] != other.get("action_key")):
            return False, "下一步操作不同"
        if sorted(anchor.get("after", [])) != sorted(other.get("after", [])):
            return False, "同组选项不同"
    if (anchor.get("before", [])[-1:] != other.get("before", [])[-1:]
            or (anchor["kind"] != "choice" and anchor.get("after", [])[:1] != other.get("after", [])[:1])):
        return False, "相邻内容不同，请逐处核对"
    if anchor["kind"] == "bubble" and not (anchor["before"] or anchor["after"]):
        return False, "缺少相邻文字"
    if other.get("ambiguous") or anchor.get("ambiguous"):
        return False, "位置待确认"
    if anchor["translation"] == other["translation"]:
        return False, "译文已一致"
    return True, "同一操作与语境" if anchor.get("action") else "说话人与近邻一致" if anchor.get("speaker") else "同原文与相邻内容"


class WorkMemory:
    """Mix-in for game and image review. Nothing here writes a game or an image."""
    def check_current(self):
        if file_revision(self.review_path) != self._revision:
            raise ValueError("复核记录在另一窗口发生了变化，请重新打开后再修改。")

    def _current_rows(self):
        return {r["id"]: r for r in self.rows()}

    def memory_records(self, rows=None):
        active = []
        globals_seen = set()
        for row in self.rows() if rows is None else rows:
            edit = self.state["overrides"].get(row["id"])
            if row["status"] == "kept" or not row["translation"] or row["translation"] == row["source"]:
                continue
            if edit:
                if not edit.get("remember", True) or not edit.get("locked"):
                    continue
            elif row.get("global_locked") and row["source"] not in globals_seen:
                if row["source"] in self.state.get("forgotten_global", []):
                    continue
                globals_seen.add(row["source"])
                row = dict(row, global_example=True, speaker="", action="", before=[], after=[], note="本作同原文")
            else:
                continue
            active.append(row)
        return active

    def recall(self, key):
        self.check_current()
        rows = self._current_rows()
        if key not in rows:
            raise ValueError("位置已变化，请重新打开。")
        query = rows[key]
        examples = self.memory_records(rows.values())
        scores, meta, engine = {}, {}, "local"
        if examples or (self.work / ".translation-memory/memos.db").is_file():
            try:
                scores, meta = _search(self.work, query, examples)
                engine = "memos"
            except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError):
                pass  # The authoritative record is local. Never fall back to network or chat.
        hits = []
        for row in examples:
            if row["id"] == key and not row.get("global_example"):
                continue
            exact = row["source"] == query["source"]
            same_speaker = bool(row.get("speaker")) and row["speaker"] == query.get("speaker")
            same_action = bool(row.get("action")) and row["action"] == query.get("action")
            score = scores.get(row["id"], 0)
            if not exact and score < 0.55:
                continue
            can, reason = _relation(row, query)
            if row.get("global_example"):
                can, reason = False, "本作曾确认整句，仅供参考"
            elif not exact:
                can, reason = False, "MemOS 相近例句，仅供参考"
            rank = (int(exact), int(can), int(same_action), int(same_speaker), score)
            hits.append(dict(row, eligible=can, reason=reason, rank=rank))
        self.check_current()
        hits.sort(key=lambda row: row["rank"], reverse=True)
        return {"engine": engine, "hits": hits[:24], "count": len(examples), **meta}

    def forget_example(self, key):
        self.check_current()
        row = self._current_rows().get(key)
        if not row:
            raise ValueError("该位置已失效。")
        if key in self.state["overrides"]:
            self.state["overrides"][key]["remember"] = False
        elif row.get("global_locked"):
            blocked = self.state.setdefault("forgotten_global", [])
            if row["source"] not in blocked:
                blocked.append(row["source"])
        else:
            raise ValueError("此处没有已确认的译例。")
        self.save()

    def protect_here(self, key):
        """Lock current Chinese without promoting a machine suggestion to memory."""
        self.check_current()
        row = self._current_rows().get(key)
        if (not row or row.get("ambiguous") or row.get("action_key") == "outdated" or not row.get("translation")
                or row["translation"] == row["source"] or row["status"] == "kept"):
            raise ValueError("该位置没有可保留的现有译文。")
        edit = self.make_edit(row, row["translation"], note=row["note"])
        edit.update(remember=False, pinned=True)
        self.state["overrides"][key] = edit
        self.save()

    def similar(self, key):
        rows = self._current_rows()
        anchor = rows[key]
        result = []
        for row in rows.values():
            if row["id"] == key or row["source"] != anchor["source"]:
                continue
            can, reason = _relation(anchor, row)
            result.append(dict(row, eligible=can, reason=reason))
        return sorted(result, key=lambda row: not row["eligible"])

    def adopt_similar(self, key, selected):
        self.check_current()
        chosen = set(selected)
        rows = self._current_rows()
        anchor = rows.get(key)
        if not chosen or not anchor or not anchor["locked"] or anchor["status"] == "kept":
            raise ValueError("请先单独确认一处译文，再选择同类位置。")
        if any(k == key or k not in rows or not _relation(anchor, rows[k])[0] for k in chosen):
            raise ValueError("所选项包含疑似反例或受保护位置，未修改。")
        before, after = {}, {}
        for k in chosen:
            row = rows[k]
            before[k] = copy.deepcopy(self.state["overrides"].get(k))
            after[k] = self.make_edit(row, anchor["translation"], note=anchor.get("note", ""))
            after[k]["inherited_from"] = key
        self.state["overrides"].update(after)
        self.state["last_batch"] = {"before": before, "after": copy.deepcopy(after)}
        self.save()
        return len(chosen)

    def undo_batch(self):
        self.check_current()
        batch = self.state.get("last_batch")
        if not batch:
            raise ValueError("没有可撤回的同类改译。")
        if any(self.state["overrides"].get(k) != v for k, v in batch["after"].items()):
            raise ValueError("有位置已移动或又被编辑过，为保护新决定，未整批撤回。")
        for k, value in batch["before"].items():
            if value is None:
                self.state["overrides"].pop(k, None)
            else:
                self.state["overrides"][k] = value
        del self.state["last_batch"]
        self.save()
        return len(batch["before"])

    def make_edit(self, row, text, *, note="", lock=True, keep=False):
        if not keep:
            self.validate(row["source"], text)
        return {"source": row["source"], "translation": text, "locked": bool(lock),
                "evidence": self._location_evidence(row["location"]), "note": str(note).strip()[:300],
                "previous": row["translation"], "keep": keep, "remember": not keep,
                "edited": datetime.now().isoformat(timespec="seconds"), "decision": uuid4().hex}
