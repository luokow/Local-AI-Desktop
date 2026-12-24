"""Read-only, work-local inspection of the files people actually open."""
from __future__ import annotations

from collections import Counter, defaultdict
import json
import os
import re
from pathlib import Path

import local_qwen
import translation_memory as tm


class Report:
    def __init__(self, pages, rows):
        self.issues = []
        self.seen = set()
        self.pages = pages
        self.positions = len(rows)
        self.kept = sum(r["status"] == "kept" for r in rows)
        self.verified = 0
        self.translated_positions = 0

    def add(self, kind, file, row=None, detail="", *, level="review", actual=None, box=None, ref=None, source=None,
            tags=(), priority=None):
        row = row or {}
        key = row.get("id")
        box = box or row.get("box")
        stamp = (kind, file, key, detail, ref, tuple(box or ()), source)
        if stamp in self.seen:
            return
        self.seen.add(stamp)
        loc = row.get("location") or {}
        address = row.get("box_number")
        if address is not None:
            address = f"框 {address}"
        elif loc.get("owner"):
            address = str(loc["owner"]) + f" · 指令 {loc.get('index', '—')}"
            if loc.get("choice") is not None:
                address += f" · 选项 {int(loc['choice'])+1}"
        else:
            address = " · ".join(str(loc[k]) for k in ("eventId","id","field","group","key","index") if k in loc)
        self.issues.append(dict(kind=kind, file=file, id=key, level=level, detail=detail, actual=actual,
                                address=address, tags=list(tags),
                                priority=level == "error" if priority is None else priority,
                                box=box, ref=ref, source=source or row.get("source", ""),
                                translation=row.get("translation", "")))

    def result(self):
        self.issues.sort(key=lambda i: ({"error": 0, "review": 1, "info": 2}[i["level"]],
                                       not i["priority"], i["file"] or ""))
        return dict(pages=self.pages, positions=self.positions, kept=self.kept, verified=self.verified,
                    counts=dict(Counter(i["kind"] for i in self.issues)), issues=self.issues)


def glossary(terms=None):
    if terms is None:
        terms = os.getenv("HANHUA_GLOSSARY", "")
    if isinstance(terms, str):
        return local_qwen.local_terms(terms)
    if isinstance(terms, dict):
        terms = [dict(source=k, target=v) for k, v in terms.items()]
    return sorted((r for r in terms if r.get("source") and r.get("target")),
                  key=lambda r: -len(r["source"]))


def missing_terms(source, translated, terms):
    """Prefer a full skill/item name to its overlapping short form. Keep separate occurrences."""
    return [(t["source"], t["target"]) for t in local_qwen.matched_terms(source, terms)
            if t["target"] not in translated]


def row_missing_terms(row, text, terms):
    missing = missing_terms(row["source"], text, terms)
    # A neutral “yes” need not repeat the question. Only flag an old action label.
    pair = row.get("action_term")
    if (pair and text.strip(" 。！!…") == row.get("action") and row.get("action_label") != row["action"]
            and pair not in missing):
        missing.append(pair)
    return missing


def _check_text(report, row, text, terms, *, actual=False):
    from rm_text_review import validate_translation
    from rm_choice_review import check_action
    source, file = row["source"], row["file"]
    if row["status"] == "kept" or row.get("kind") == "repair":
        return
    def issue(kind, detail="", level="review"):
        report.add(kind, file, row, detail, level=level, actual=text if actual else None)

    flags = tm.warnings(source, text) + check_action(row.get("action"), text, terms) if actual else row["warnings"]
    for flag in flags:
        if flag == "名称与用途待核":
            issue(flag, row.get("object_context", "核对原始用途与图标。"))
            continue
        if row.get("kind") in ("message","choice","scroll"):
            from story_context import hint
            if hint(flag):
                issue(flag,hint(flag))
                continue
        if flag == "同形短词":
            issue(flag, "译表与原词相同。请按语境判断是否需要改译。","info")
            continue
        details = [detail for kind, detail in row.get("character_issues", ()) if kind == flag]
        issue(flag, "  ".join(details))
    if not text.strip():
        return
    if "\ufffd" in text or "\x00" in text or re.search(r"@@RPG\d+@@|__LOCALAI_[A-Za-z0-9_]+__", text):
        issue("乱码或占位符残留", level="error")
    try:
        validate_translation(source, text)
    except ValueError:
        issue("控制码变化", "核对变量、格式标记或控制码。", "error")
    if missing := row_missing_terms(row, text, terms):
        issue("术语待核", "、".join(f"{a} → {b}" for a,b in missing))
    if row["kind"] == "choice" and "\n" in text.strip():
        issue("选项含换行")
    if row["kind"] == "message" and len(text.splitlines()) > 4:
        issue("对话将分页", "请在游戏中核对翻页和说话人。", "info")


def _image_pair(report, name, state, page, dest):
    from PIL import Image
    from image_text_review import _guard
    baseline = state.state["baseline"][name]
    if page["ambiguous"]:
        report.add("页面重名或重复", name, level="error")
    if not dest:
        report.add("尚未出图", name, level="error")
    try:
        state.check_visual_input(name)
        if baseline["input"] != page["hash"]:
            report.add("原图已改变", name, level="error")
            return None
        with Image.open(page["path"]) as im:
            original = im.convert("RGBA")
    except (OSError, ValueError, Image.DecompressionBombError) as exc:
        report.add("原图或记录已变化", name, detail=str(exc), level="error")
        return None
    if not dest:
        return None
    try:
        _guard(state.work, dest, write=True)
        output = tm.file_revision(dest)
        if output != baseline["output"] or page["dest"] != dest:
            report.add("成品有外部修改", name, level="error")
        with Image.open(dest) as im:
            if im.size != original.size:
                report.add("成品尺寸不符", name, level="error")
                return None
            if getattr(im, "is_animated", False):
                report.add("多帧图片待核", name)
                return None
            target = im.convert("RGBA")
        if tm.file_revision(dest) != output:
            report.add("检查期间成品已改变", name, level="error")
            return None
    except (OSError, ValueError, Image.DecompressionBombError):
        report.add("成品无法读取", name, level="error")
        return None
    return original, target


def inspect_images(state, terms=None, *, progress=None, scan=False, checkpoint=lambda: None):
    from vision_ocr import BatchReader
    with BatchReader() as reader:
        return _inspect_images(state, terms, progress, reader if scan else None, checkpoint)


def _inspect_images(state, terms, progress, reader, checkpoint):
    import texture_quality as tq
    from image_regions import overlaps, valid_box
    from image_text_review import _output_groups
    state.check_current()
    terms = glossary(terms)
    rows = state.rows()
    report = Report(len(state.pages), rows)
    groups = defaultdict(list)
    for row in rows:
        groups[row["file"]].append(row)
    outputs = _output_groups(state.work)
    for index, (name, page) in enumerate(state.pages.items(), 1):
        checkpoint()
        if progress:
            progress(index-1, report.pages, name)
        files = outputs.get(page["path"].stem.casefold(), [])
        if len(files)>1:
            report.add("同一页面有多个成品", name, level="error")
            pair = None
        else:
            pair = _image_pair(report, name, state, page, next(iter(files),None))
        opts = state.region_options(name)
        if page["empty"] and not opts:
            report.add("无定位文字", name, detail="可能是无字页或艺术字，可按需用本机找框。", level="info")
        def suggestion(kind, hit, prefix=""):
            text, box = hit["source"], hit["box"]
            clue = tq.candidate(text, hit.get("confidence"), recheck=hit.get("recheck"),
                                reasons=hit.get("reasons",()), reading=hit.get("local_reading"),
                                contrast=hit.get("contrast_reading"),complex_art=bool(
                                    pair and tq.complex_background(pair[0],box)))
            title = kind or ("其他识字候选" if clue["reference"] else "本机找到新框")
            report.add(title, name, detail=prefix + clue["detail"], ref=hit.get("ref"),
                       box=box,source=text,level="info" if not kind and clue["reference"] else "review",
                       priority=clue["priority"],tags=clue["tags"])

        for opt in opts:
            flag = "缺少坐标" if opt["kind"] == "unlocated" else "补检待核"
            suggestion(flag, opt, f"记录 {opt['index']}，")
        if state.pending(name):
            report.add("尚未写入", name, detail="复核决定与当前成品不同，先预览这页。")
        if state._lost_on_page(page["hash"]):
            report.add("手动区域待核", name, level="error")
        if reader:
            try:
                for hit in state.detect_regions(name, checkpoint=checkpoint, detector=reader):
                    if not any(o["box"] and overlaps(o["box"], hit["box"]) for o in opts):
                        suggestion(None,hit)
            except InterruptedError:
                raise
            except (OSError, ValueError) as exc:
                report.add("本机找框未完成", name, detail=str(exc), level="error")
        published = state.state["published"].get(page["hash"], {})
        localized = []
        for row in groups[name]:
            key = row["id"]
            _check_text(report, row, row["translation"], terms)
            if row.get("style") and row["style"].get("size") in (8, 9):
                report.add("字号偏小", name, row)
            if not pair or row["status"] == "kept" or row["kind"] == "repair" or not row["translation"]:
                continue
            edit = state.state["overrides"].get(key, {})
            if edit.get("decision") != published.get(key) and not row.get("pinned"):
                continue
            if row["translation"] == row["source"]:
                continue
            issues = tq.region(*pair, row["box"])
            for issue in issues:
                report.add(issue["kind"],name,row,issue["detail"],level=issue["level"],priority=True)
            if not issues:
                report.verified += 1
                if (reader and not re.search("[ぁ-ゖァ-ヺ]",row["translation"]) and
                        (re.search("[ぁ-ゖァ-ヺ]",row["source"]) or re.fullmatch("[一-鿿]{2,6}",row["translation"]))):
                    localized.append(row)
        if pair and localized and hasattr(reader, "read_output"):
            try:
                checkpoint()
                hits = reader.read_output(pair[1],checkpoint,[r["box"] for r in localized])
                for row in localized:
                    here = [h for h in hits if valid_box(h.get("box"),page["size"]) and tq.same_area(h["box"],row["box"])]
                    for hit in here:
                        note = tq.readback_issue(row["source"],row["translation"],hit.get("text"),hit.get("confidence"),
                                                 hit.get("recheck"),parts=len(here))
                        if note:
                            report.add(note["kind"],name,row,note["detail"],actual=hit["text"],priority=True)
                            break
            except InterruptedError:
                raise
            except (OSError,ValueError) as exc:
                report.add("成品回读未完成",name,detail=str(exc),level="error")
        if (pair and groups[name] and not opts and not page["ambiguous"] and not state.pending(name)
                and page["path"].suffix.lower()==".png" and page["dest"] and page["dest"].suffix.lower()==".png"):
            area = tq.outside_art(*pair,[r.get("box") for r in groups[name]])
            if area:
                report.add("框外画面待核",name,detail="离所有文字框较远的地方也有明显变化，请对照原画。",
                           box=area,priority=True)
        if pair and reader:
            state.check_visual_input(name)
            if tm.file_revision(page["dest"]) != state.state["baseline"][name]["output"]:
                report.add("成品有外部修改",name,level="error")
        del pair
    for key, item in state.unmatched.items():
        name = next((n for n, p in state.pages.items() if p["hash"] == item["evidence"]["page"]), "")
        report.add("旧位置待核", name, source=item.get("source"), detail="旧决定未自动套用。", ref=key)
    checkpoint()
    state.check_current()
    for issue in report.issues:
        if issue["kind"] in {"待翻译","角色译名待核","角色称呼待核","术语待核","字号偏小","疑似漏否定"}:
            issue["priority"] = True
    return report.result()


def _by_id(items, wanted):
    if isinstance(items, list) and isinstance(wanted, int) and 0 <= wanted < len(items):
        item = items[wanted]
        if item and item.get("id") == wanted:
            return item
    return next(item for item in items if item and item.get("id") == wanted)


def _field(data, loc):
    kind = loc["kind"]
    if kind in ("displayName", "system"):
        return data[loc.get("field", "displayName")]
    if kind == "eventName":
        return _by_id(data["events"], loc["eventId"])["name"]
    if kind == "ceName":
        return _by_id(data, loc["eventId"])["name"]
    if kind == "db":
        return _by_id(data, loc["id"])[loc["field"]]
    if kind == "terms":
        return data["terms"][loc["group"]][int(loc["index"])]
    if kind == "termMessage":
        return data["terms"]["messages"][loc["key"]]
    raise ValueError("此类位置未支持")


def _commands(data, owner):
    if owner.startswith("common:"):
        return _by_id(data, int(owner.split(":")[1]))["list"]
    if owner.startswith("event:"):
        _, eid, _, page = owner.split(":")
        return _by_id(data["events"], int(eid))["pages"][int(page)]["list"]
    raise ValueError("无法确定事件")


def _block(commands, i):
    code = commands[i]["code"]
    line = {101: 401, 105: 405}.get(code)
    pos = i+1
    lines = []
    if line:
        while pos < len(commands) and commands[pos].get("code") == line:
            lines.append(commands[pos]["parameters"][0])
            pos += 1
    return pos, lines


def _align(original, output, expected):
    """Map source command offsets onto actual output, including 101 headers added by wrapping."""
    from rm_embed import MAX_DIALOG_LINE
    i = j = 0
    positions = {}
    while i < len(original) and j < len(output):
        left, right = original[i], output[j]
        code = left.get("code")
        if code != right.get("code") or left.get("indent", 0) != right.get("indent", 0):
            break
        a, b = left.get("parameters", []), right.get("parameters", [])
        if code == 101 and a[:4] != b[:4]:
            break
        if code == 102 and (a[1:] != b[1:] or len(a[0]) != len(b[0])):
            break
        if code in (320, 324, 325) and a[0] != b[0]:
            break
        if code not in (101, 102, 320, 324, 325) and a != b:
            break
        ni, src_lines = _block(original, i)
        nj, dst_lines = _block(output, j)
        if code == 101:
            # Do not consume the next conversation simply because its speaker is the same.
            wanted = expected.get(i, "").replace("\r", "").split("\n")
            while (len(dst_lines) < len(wanted) and len(dst_lines) % MAX_DIALOG_LINE == 0
                   and dst_lines and nj < len(output) and output[nj] == right
                   and dst_lines == wanted[:len(dst_lines)]):
                end, more = _block(output, nj)
                if not more or more != wanted[len(dst_lines):len(dst_lines)+len(more)]:
                    break
                dst_lines.extend(more)
                nj = end
        positions[i] = (left, right, src_lines, dst_lines)
        i, j = ni, nj
    return positions


def _command_text(row, positions):
    loc, kind = row["location"], row["kind"]
    left, right, src_lines, dst_lines = positions[int(loc["index"])]
    if kind in {"message", "scroll"} and left["code"] == {"message": 101, "scroll": 105}[kind]:
        return "\n".join(src_lines), "\n".join(dst_lines)
    if kind == "speaker" and left["code"] == 101:
        return left["parameters"][4], right["parameters"][4]
    if kind == "choice" and left["code"] == 102:
        k = int(loc["choice"])
        return left["parameters"][0][k], right["parameters"][0][k]
    if kind == "actor_field" and left["code"] in (320, 324, 325):
        return left["parameters"][1], right["parameters"][1]
    raise ValueError("命令已变化")


_BAD = (KeyError, TypeError, ValueError, IndexError, StopIteration, AttributeError)


def _compare_game(report, file, source, output, rows, terms, checkpoint):
    owners = defaultdict(list)
    for row in rows:
        owners[row["location"].get("owner", "")].append(row)
    for owner, group in owners.items():
        checkpoint()
        positions = {}
        if owner:
            try:
                expected = {int(r["location"]["index"]): r["translation"] for r in group if r["kind"]=="message"}
                positions = _align(_commands(source, owner), _commands(output, owner), expected)
            except _BAD:
                pass
        for row in group:
            try:
                if owner:
                    src, actual = _command_text(row, positions)
                else:
                    src, actual = _field(source, row["location"]), _field(output, row["location"])
                if src != row["source"] or not isinstance(actual, str) or row.get("action_key") == "outdated":
                    raise ValueError("原文或分支已变化")
            except _BAD:
                report.add("位置待核", file, row, "未找到唯一对应的位置，不能确认已写回。")
                continue
            wanted = (row["translation"] or row["source"]).replace("\r", "")
            if actual.replace("\r", "") != wanted:
                report.add("成品与译文不同", file, row, "可能尚未写入，或此处已有其他改动。", actual=actual)
                _check_text(report, row, actual, terms, actual=True)
            else:
                report.verified += 1
                if actual.replace("\r", "") != src.replace("\r", ""):
                    report.translated_positions += 1


def _game_current(state):
    from rm_text_review import _read_json
    state.check_current()
    if (tm.file_revision(state.locations_path) != state._locations_revision
            or _read_json(state.translation_path, {}) != state.translations):
        raise ValueError("译表或位置已变化，请重开复核后检查。")


def _is_game_label(row):
    loc = row["location"]
    return (row["kind"] == "terms"
            or row["kind"] == "db" and loc.get("field") == "name"
            or row["kind"] == "termMessage" and loc.get("file") == "System.json"
            and loc.get("key") in {"bgmVolume","bgsVolume","meVolume","seVolume"})


def inspect_game(state, terms=None, *, progress=None, checkpoint=lambda: None, echoed_labels=()):
    _game_current(state)
    terms = glossary(terms)
    rows = state.rows(terms=terms)
    groups = defaultdict(list)
    for row in rows:
        groups[row.get("file") or ""].append(row)
    baseline = dict(state.state.get("dest_hashes") or {})
    files = sorted(set(groups) | set(state._source_revision) | set(baseline)
                   | {p.name for p in state.dest_data.glob("*.json")})
    report = Report(len(files), rows)
    for index, file in enumerate(files, 1):
        checkpoint()
        if progress:
            progress(index-1, len(files), file)
        for row in groups[file]:
            if (not row["translation"] and row["source"] in echoed_labels and row["warnings"] == ["待翻译"]
                    and _is_game_label(row)
                    and not any(local_qwen.matched_terms(row["source"], terms))):
                report.add("同形短词", file, row, "模型返回原词，未确认译文，仍可重译。", level="info")
                continue
            _check_text(report, row, row["translation"], terms)
        try:
            dest = state._safe_destination_file(file)
            original = state.source_data / file
            if not original.resolve().is_relative_to(state.source_data.resolve()) or original.is_symlink():
                raise ValueError("原游戏位置不明确。")
            if not dest.is_file():
                report.add("缺少成品文件", file, level="error")
                continue
            revision = tm.file_revision(dest)
            if revision != baseline.get(file):
                report.add("成品有外部修改", file, level="error")
            if not original.is_file() or tm.file_revision(original) != state._source_revision.get(file):
                report.add("原游戏位置已变化", file, level="error")
                continue
            if not groups[file]:
                # No source positions to compare. Still check that a JSON file did not turn into junk.
                if revision != state._source_revision.get(file):
                    json.loads(dest.read_text(encoding="utf-8-sig"))
                continue
            output = json.loads(dest.read_text(encoding="utf-8-sig"))
            source = json.loads(original.read_text(encoding="utf-8-sig"))
            if not isinstance(output, type(source)):
                raise ValueError("根节点类型错误")
        except (ValueError, OSError):
            report.add("成品无法读取", file, level="error")
            continue
        if revision != tm.file_revision(dest):
            report.add("检查期间成品已改变", file, level="error")
            continue
        _compare_game(report, file, source, output, groups[file], terms, checkpoint)
    for key, item in state.state.get("unmatched", {}).items():
        report.add("旧位置待核", item.get("evidence", {}).get("file", ""), ref=key, source=item.get("source"),
                   detail="旧版记录未自动套用。")
    checkpoint()
    _game_current(state)
    return {**report.result(), "translated_positions": report.translated_positions}
