"""Local review of RPG Maker graphics. Only explicit choices authorize a write.

Artwork and decisions live outside the game. The static scan report is not a
write manifest. An accepted image can be replayed only against the original
bytes of the same resource in the same copy.
"""

from __future__ import annotations

import io
import json
import os
import re
import subprocess
import sys
import tempfile
import uuid
from pathlib import Path

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent))

from game_texture_files import linked, replace_texture_bytes, texture_access
from game_texture_local import (
    RPGMV_HEADER,
    decode_image,
    encode_image,
    encryption_key,
    safe_relative_path,
    sha256,
)
from ui_assets import _game_layout

_LABEL = re.compile("[ぁ-んァ-ヺ一-鿿]")
_HASH = re.compile("[0-9a-f]{64}")


def check(ok, message):
    if not ok:
        raise ValueError(message)


def _atomic(path, data):
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
        tmp = Path(f.name)
        try:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        except BaseException:
            f.close()
            tmp.unlink(missing_ok=True)
            raise
    try:
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def _save(path, value):
    _atomic(
        path,
        json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode("utf8"),
    )


def _read(path):
    check(not linked(path), "工作记录指向了其他目录，请重新开始汉化。")
    return json.loads(path.read_text(encoding="utf-8-sig"))


def _owned(path, root):
    check(
        path.resolve().is_relative_to(root.resolve()) and not linked(path),
        "文件超出本次复核目录。",
    )
    return path


def _asset(name):
    rel = safe_relative_path(name)
    check(
        rel.as_posix() == name
        and rel.suffix.lower() in (".png", ".png_", ".rpgmvp")
        and all(":" not in part and part.rstrip(" .") == part for part in rel.parts),
        "图片路径无效。",
    )
    return rel


def _owner(path):
    return Path(path.read_text(encoding="utf-8-sig").strip()).resolve(strict=True)


class _Store:
    def __init__(self, source, dest, work, *, create=True):
        self.source = Path(source).resolve(strict=True)
        self.dest = Path(dest).resolve(strict=True)
        self.work = Path(work).resolve(strict=True)
        self.identity = {"source": str(self.source), "dest": str(self.dest)}
        check(
            self.work.parent.name == "work"
            and self.work.parent.parent == self.dest.parent
            and self.work.name in (self.dest.name, self.dest.name[:80])
            and self.dest.parent != self.source
            and not linked(Path(work))
            and not linked(Path(dest))
            and not self.dest.is_relative_to(self.source)
            and not self.source.is_relative_to(self.dest)
            and not self.work.is_relative_to(self.source)
            and not self.work.is_relative_to(self.dest),
            "原件、中文副本和工作目录必须相互独立。",
        )
        self.validate()
        self.state = _owned(self.work / "ui-decisions", self.work)
        if create:
            self.state.mkdir(exist_ok=True)
        self.book = self.state / "decisions.json"
        self.current = self.state / "current.json"
        self.journal = self.state / "writing.json"

    def validate(self):
        check(
            _owner(self.work / "source.txt") == self.source
            and _owner(self.dest / "来源.txt") == self.source
            and self.dest.resolve() == self.dest
            and self.work.resolve() == self.work,
            "副本或原件的来源记录已改变，请重新打开当前任务。",
        )
        if hasattr(self, "state"):
            _owned(self.state, self.work)

    def read(self):
        self.validate()
        data = (
            _read(self.book) if self.book.exists() else {**self.identity, "choices": {}}
        )
        check(
            all(data.get(k) == v for k, v in self.identity.items()),
            "已有记录属于另一个游戏，未沿用。",
        )
        choices = data["choices"]
        if self.journal.exists():
            pending = _read(self.journal)
            check(pending["owner"] == self.identity, "未完成的写入不属于这个副本。")
            name = pending["path"]
            target, _, _, _ = self.locate(name, pending["original"])
            now = sha256(target.read_bytes())
            if now == pending["after"]:
                self.record(choices, name, pending["decision"])
            else:
                check(
                    now == pending["before"],
                    "上次写入中断后文件被改过，已停止自动操作。",
                )
            self.journal.unlink()
        return choices

    def record(self, choices, name, decision):
        if decision is None:
            choices.pop(name, None)
        else:
            choices[name] = decision
        _save(self.book, {**self.identity, "choices": choices})

    def store_png(self, raw):
        path = self.state / (sha256(raw) + ".png")
        if not path.exists():
            _atomic(path, raw)
        check(
            not linked(path) and path.read_bytes() == raw,
            "复核缓存异常，请重新生成预览。",
        )
        return path

    def png(self, digest):
        check(_HASH.fullmatch(digest), "无效的预览摘要。")
        path = _owned(self.state / (digest + ".png"), self.state)
        check(sha256(path.read_bytes()) == digest, "已确认的图片发生变化，已停止写回。")
        return path

    def locate(self, name, expected):
        rel = _asset(name)
        original = _game_layout(self.source)
        copied = _game_layout(self.dest)
        check(original and copied, "游戏图片或数据目录不可用。")
        src, src_data = original
        dst, dst_data = copied
        a, b = src / rel, dst / rel
        check(
            a.resolve().is_relative_to(self.source)
            and not linked(a)
            and (b.resolve().is_relative_to(self.dest) or b.resolve() == a.resolve()),
            "贴图链接不属于原件或中文副本。",
        )
        for folder in b.parents:
            if folder == self.dest:
                break
            if linked(folder):
                counterpart = self.source / folder.relative_to(self.dest)
                check(
                    folder.resolve() == counterpart.resolve(),
                    "图片目录指向了其他游戏。",
                )
        raw = a.read_bytes()
        encrypted = raw.startswith(RPGMV_HEADER)
        key = encryption_key(src_data) if encrypted else None
        if encrypted:
            check(encryption_key(dst_data) == key, "副本的图片密钥已改变。")
        png, _ = decode_image(a, key)
        check(
            sha256(png) == expected and encode_image(png, encrypted, key) == raw,
            "原图已经更新，请重新运行汉化。",
        )
        return b, raw, png, key

    def replace(self, choices, name, digest, target, before, after, decision):
        # Durable intent lets the next open finish either side of an interrupted
        # replace, including an undo. No image can be selected by the journal.
        check(before != after, "新旧图片相同，未执行写入。")
        _save(
            self.journal,
            dict(
                owner=self.identity,
                path=name,
                original=digest,
                before=sha256(before),
                after=sha256(after),
                decision=decision,
            ),
        )
        try:
            replace_texture_bytes(self.dest, target, before, after)
        except Exception:
            if target.is_file() and target.read_bytes() == before:
                self.journal.unlink(missing_ok=True)
            raise
        check(target.read_bytes() == after, "写入后校验失败，已保留恢复记录。")
        self.record(choices, name, decision)
        self.journal.unlink()


def prepare(source, dest, work):
    """Restore previously approved bytes if the copy was rebuilt. Never guess."""
    info = {
        "applied": 0,
        "kept": 0,
        "restored": 0,
        "skipped": 0,
        "resolved": {},
        "terms": {},
    }
    if not (work / "ui-decisions").exists():
        return info
    store = _Store(source, dest, work)
    terms = {}
    with texture_access(store.dest):
        choices = store.read()
        for name, rec in list(choices.items()):
            try:
                digest = rec["sha256"]
                target, raw, _, key = store.locate(name, digest)
                check(sha256(raw) == rec["source_raw"], "原图封装已改变。")
                now = target.read_bytes()
                if rec["status"] == "applied":
                    edited = store.png(rec["approved"]).read_bytes()
                    replacement = encode_image(edited, key is not None, key)
                    check(
                        sha256(replacement) == rec["written"], "已确认的图片不能重建。"
                    )
                    if now == raw:
                        store.replace(
                            choices, name, digest, target, raw, replacement, rec
                        )
                        info["restored"] += 1
                    else:
                        check(now == replacement, "保留用户修改。")
                    for row in rec["rows"]:
                        if row.get("status") == "draft" and row.get("target"):
                            terms.setdefault(row["text"], set()).add(row["target"])
                else:
                    check(rec["status"] == "kept" and now == raw, "保留现有图片。")
                info[rec["status"]] += 1
                info["resolved"][name] = {"sha256": digest, "status": rec["status"]}
            except (OSError, ValueError, KeyError, RuntimeError):
                if store.journal.exists():
                    raise
                info["skipped"] += 1
    info["terms"] = {s: next(iter(t)) for s, t in terms.items() if len(t) == 1}
    return info


def _shortcut(store):
    """An isolated Python process, no shell, no game scripts, no network listener."""
    import pythoncom
    from win32com.shell import shell

    exe = Path(sys.executable).with_name("pythonw.exe").resolve(strict=True)
    from local_qwen import launcher_path
    script = launcher_path(Path(__file__))
    args = subprocess.list2cmdline(
        ["-I", "-B", "-X", "utf8", str(script), str(store.work)]
    )
    link = shell.CLSID_ShellLink
    shortcut = pythoncom.CoCreateInstance(
        link, None, pythoncom.CLSCTX_INPROC_SERVER, shell.IID_IShellLink
    )
    shortcut.SetPath(str(exe))
    shortcut.SetArguments(args)
    shortcut.SetWorkingDirectory(str(script.parent))
    shortcut.SetDescription("Local AI 游戏贴图复核")
    previous = store.state / "shortcut.json"
    known = _read(previous) if previous.exists() else {}
    for suffix in ("", "（Local AI）", "（" + uuid.uuid4().hex[:8] + "）"):
        path = store.dest / f"复核游戏贴图{suffix}.lnk"
        if linked(path):
            continue
        if path.exists() and (
            path.name != known.get("name")
            or not path.is_file()
            or sha256(path.read_bytes()) != known.get("sha256")
        ):
            continue
        temp = store.state / (uuid.uuid4().hex + ".lnk")
        try:
            shortcut.QueryInterface(pythoncom.IID_IPersistFile).Save(str(temp), 0)
            raw = temp.read_bytes()
            _atomic(path, raw)
            _save(previous, {"name": path.name, "sha256": sha256(raw)})
            return path.name
        finally:
            temp.unlink(missing_ok=True)
    raise ValueError("未能创建复核入口。")


def publish(source, dest, work, report):
    store = _Store(source, dest, work)
    base = _owned(store.work / "ui-review", store.work)
    report = _owned(Path(report), base)
    check(
        report.name == "report.json" and report.parent.parent == base,
        "无效的扫描报告。",
    )
    with texture_access(store.dest):
        choices = store.read()
        snapshots = {}
        # Keep the verified rows and preview of skipped images available for
        # immediate editing after undo, even on a later launch of this report.
        for item in _read(report)["items"]:
            if not item.get("resolved"):
                continue
            name = item["path"]
            old = choices.get(name)
            if old and old["sha256"] == item["sha256"]:
                snapshots[name] = dict(
                    path=name,
                    sha256=old["sha256"],
                    rows=old["rows"],
                    cached=True,
                    draft_sha256=old.get("preview"),
                )
        record = {
            **store.identity,
            "folder": report.parent.name,
            "report": sha256(report.read_bytes()),
            "id": uuid.uuid4().hex,
            "prior": snapshots,
        }
        _save(store.current, record)
        return _shortcut(store)


def _recommend(item):
    if item.get("tentative") or item.get("quality", {}).get("priority"):
        return False
    draft = [r for r in item["rows"] if r.get("status") == "draft"]
    if (
        item.get("candidate_class")
        not in {"alpha_label", "panel_label", "surface_label"}
        or len(draft) != 1
    ):
        return False
    row = draft[0]
    return (
        not row.get("reasons")
        and not row.get("contrast_reading")
        and row.get("recheck") != "conflict"
        and bool(row.get("verified_readback"))
        and any(
            proof.get("kind")
            in {
                "glossary",
                "game_menu",
                "paired_id",
                "map_display_name",
                "review_memory",
            }
            for proof in row.get("term_evidence", [])
        )
        and not row.get("alpha_changes")
        and len(item["rows"]) == 1
        and row.get("confidence", 0) >= 0.94
    )


def _quality(png, draft, rows, status):
    from PIL import Image
    from texture_quality import inspect_texture

    def load(data):
        with Image.open(io.BytesIO(data), formats=("PNG",)) as im:
            check(im.width * im.height <= 16_000_000 and not getattr(im, "is_animated", False),
                  "图片过大或为多帧，无法核对。")
            return im.convert("RGBA")

    return inspect_texture(load(png), load(draft) if draft else None, rows, status=status)


def _present_quality(item, quality):
    item["quality"] = quality
    if quality["priority"]:
        item["recommended"] = False
    for i,r in enumerate(item["rows"]):
        base = r.setdefault("base_reason", r["reason"])
        notes = [f'{q["kind"]} · {q["detail"]}' for q in quality["issues"] if q["row"] == i]
        r["reason"] = "\n".join([*([base] if base else []),*notes])
    shared = [q["detail"] for q in quality["issues"] if q["row"] is None]
    if quality["block"] and item["status"] == "pending":
        item["message"] = "图像异常，请重新预览或保留原图。"
    if shared and item["rows"]:
        first = item["rows"][0]
        first["reason"] = "\n".join([*shared,first["reason"]]).strip()


class Session:
    def __init__(self, work):
        work = Path(work).resolve(strict=True)
        pointer = _owned(work / "ui-decisions/current.json", work)
        record = _read(pointer)
        self.store = _Store(record["source"], record["dest"], work)
        self.title = self.store.dest.name
        self.binding = record
        self.report = _owned(
            work / "ui-review" / record["folder"] / "report.json", work
        )
        self.items = []
        self._records = []
        self._choices = []
        with texture_access(self.store.dest):
            self._fresh()
            choices = self.store.read()
            for item in _read(self.report)["items"]:
                if not item.get("path") or not (
                    item.get("error")
                    or item.get("resolved")
                    or any(_LABEL.search(r.get("text", "")) for r in item["rows"])
                ):
                    continue
                decision = choices.get(item["path"])
                if decision and decision["sha256"] != item.get("sha256"):
                    decision = None
                if item.get("resolved"):
                    item = record["prior"].get(item["path"], item)
                self._choices.append(decision)
                self._records.append(item)
                self.items.append(self._view(item, decision))

    def _fresh(self):
        self.store.validate()
        check(
            _read(self.store.current) == self.binding
            and sha256(self.report.read_bytes()) == self.binding["report"],
            "已有新任务或报告发生变化，请重新打开复核窗口。",
        )

    def _image(self, rec, field, digest):
        rel = safe_relative_path(rec[field])
        check(
            rel.parts[0] == "images" and len(rel.parts) == 2 and rel.suffix == ".png",
            "预览路径无效。",
        )
        path = _owned(self.report.parent / rel, self.report.parent)
        check(sha256(path.read_bytes()) == digest, "图片已变化，请重新生成预览。")
        return path

    def _view(self, rec, decision):
        from game_ui_review import REASONS
        from rm_ui_redraw import editable

        item = dict(
            path=rec["path"],
            status="pending",
            message="待确认，仅修改中文副本。",
            original=None,
            draft=None,
            recommended=False,
            rows=[],
        )
        try:
            check(not rec.get("error"), rec.get("error", "图片读取失败。"))
            target, raw, png, key = self.store.locate(rec["path"], rec["sha256"])
            current = target.read_bytes()
            result_png = None
            if decision:
                check(sha256(raw) == decision["source_raw"], "原件封装已变化。")
                item["original"] = self.store.png(rec["sha256"])
                item["status"] = decision["status"]
                if decision["status"] == "applied":
                    item["draft"] = self.store.png(decision["approved"])
                    check(
                        sha256(current) == decision["written"],
                        "已采用的贴图发生变化，保留现有版本。",
                    )
                    result_png, _ = decode_image(target, key)
                    check(sha256(result_png) == decision["approved"], "写入的图片与采用的预览不同。")
                    item["message"] = "已写入中文副本。撤销可恢复原图。"
                else:
                    check(current == raw, "副本已有其他改动，保留现有版本。")
                    item["message"] = "已保留原图。撤销后可重新选择。"
                rows = decision["rows"]
            else:
                check(not rec.get("resolved"), "原决定已撤销，请重新运行汉化刷新预览。")
                item["original"] = (
                    self.store.png(rec["sha256"])
                    if rec.get("cached")
                    else self._image(rec, "original", rec["sha256"])
                )
                check(current == raw, "副本已有核准图或其他修改，不会覆盖。")
                if rec.get("cached") and rec.get("draft_sha256"):
                    item["draft"] = self.store.png(rec["draft_sha256"])
                elif rec.get("draft"):
                    item["draft"] = self._image(rec, "draft", rec["draft_sha256"])
                    item["recommended"] = _recommend(rec)
                rows = rec["rows"]
                if item["draft"]:
                    result_png = item["draft"].read_bytes()
                    check(sha256(result_png) == rec["draft_sha256"], "预览内容已改变，请重新打开。")
            for row in rows:
                item["rows"].append(
                    dict(
                        text=row["text"],
                        target=row.get("target", ""),
                        contrast_reading=row.get("contrast_reading",""),
                        alternatives=row.get("alternatives", []),
                        editable=editable(row) and not decision,
                        reason="、".join(
                            REASONS.get(k, k) for k in row.get("reasons", [])
                        ),
                    )
                )
            if not decision and not item["draft"]:
                item["message"] = (
                    "请核对原文和译文再生成预览。"
                    if any(r["editable"] for r in item["rows"])
                    else "位置或背景不可靠，可选择保留原图。"
                )
            if not decision and item["draft"] and not item["recommended"]:
                item["message"] = "请核对字形、专名和图案边缘后再采用。"
                if any("translation_conflict" in r.get("reasons", []) for r in rows):
                    item["message"] = (
                        "两次译法不同，请从下拉框选择或手动校对。这张图只可单独采用。"
                        if any(len(r.get("alternatives", [])) > 1 for r in rows)
                        else "两次译法不同，只有一种可供试排。请核对后单独采用。"
                    )
            _present_quality(item, _quality(png, result_png, rows, item["status"]))
        except (OSError, ValueError, KeyError, RuntimeError) as ex:
            item.update(
                status="blocked", message=str(ex), recommended=False, draft=None
            )
        return item

    def _checked(self, index):
        self._fresh()
        check(
            0 <= index < len(self.items) and self.items[index]["status"] != "blocked",
            "该图当前不可修改。",
        )
        choices = self.store.read()
        rec = self._records[index]
        decision = choices.get(rec["path"])
        if decision and decision["sha256"] != rec.get("sha256"):
            decision = None
        check(decision == self._choices[index], "其他窗口已修改此图，请重新打开。")
        return choices, rec, decision

    def preview(self, index, edits):
        from rm_ui_redraw import redraw

        with texture_access(self.store.dest):
            _, rec, decision = self._checked(index)
            check(not decision, "请先撤销原决定。")
            target, raw, png, _ = self.store.locate(rec["path"], rec["sha256"])
            check(target.read_bytes() == raw, "副本中的图片已有改动。")
            initial = rec.get("initial", rec["rows"])
            new, rows = redraw(png, initial, edits)
            # The scanner's readback belongs only to the old image.
            for row in rows:
                for key in ("readback", "verified_readback", "recheck", "local_reading", "contrast_reading"):
                    row.pop(key, None)
            quality = _quality(png, new, rows, "pending")
            self.store.store_png(png)
            draft = self.store.store_png(new)
            updated = {
                **rec,
                "rows": rows,
                "initial": initial,
                "draft_sha256": sha256(new),
                "cached": True,
                "candidate_class": None,
            }
            self._records[index] = updated
            view = self.items[index]
            view.update(
                draft=draft, recommended=False, message="校对预览已生成，尚未写入。"
            )
            for r, edited in zip(view["rows"], rows):
                if r["editable"]:
                    r.update(text=edited["text"], target=edited["target"], reason="", base_reason="",contrast_reading="")
            _present_quality(view,quality)
            return view["message"]

    def _choose(self, index, status):
        from PIL import Image

        with texture_access(self.store.dest):
            choices, rec, old = self._checked(index)
            check(not old, "这张图已经处理过，请先撤销。")
            name = rec["path"]
            target, raw, png, key = self.store.locate(name, rec["sha256"])
            check(target.read_bytes() == raw, "该图片已经修改，不会覆盖。")
            self.store.store_png(png)
            record = dict(
                sha256=rec["sha256"],
                source_raw=sha256(raw),
                status=status,
                rows=rec["rows"],
            )
            if self.items[index]["draft"] is not None:
                draft = (
                    self.store.png(rec["draft_sha256"])
                    if rec.get("cached")
                    else self._image(rec, "draft", rec["draft_sha256"])
                )
                data = draft.read_bytes()
                check(sha256(data) == rec["draft_sha256"] and data != png, "预览无效。")
                self.store.store_png(data)
                record["preview"] = sha256(data)
            if status == "applied":
                check(self.items[index]["draft"] is not None, "请先生成有效预览。")
                with (
                    Image.open(io.BytesIO(png)) as source,
                    Image.open(io.BytesIO(data)) as result,
                ):
                    check(
                        result.format == "PNG"
                        and result.size == source.size
                        and not getattr(result, "is_animated", False),
                        "预览格式或尺寸已改变。",
                    )
                    result.verify()
                quality = _quality(png,data,rec["rows"],"pending")
                check(not quality["block"],"预览存在字区外改动、空白或图层异常，已保留副本。请重新生成预览。")
                after = encode_image(data, key is not None, key)
                record.update(approved=sha256(data), written=sha256(after))
                self.store.replace(
                    choices, name, rec["sha256"], target, raw, after, record
                )
            else:
                self.store.record(choices, name, record)
            self._choices[index] = record
            self.items[index] = self._view(rec, record)
            return self.items[index]["message"]

    def apply(self, index):
        return self._choose(index, "applied")

    def keep(self, index):
        return self._choose(index, "kept")

    def undo(self, index):
        with texture_access(self.store.dest):
            choices, rec, old = self._checked(index)
            check(old is not None, "此图没有可撤销的决定。")
            name = rec["path"]
            target, raw, png, key = self.store.locate(name, rec["sha256"])
            check(sha256(raw) == old["source_raw"], "原图发生变化，不能撤销。")
            before = target.read_bytes()
            if old["status"] == "applied":
                check(sha256(before) == old["written"], "发现新的修改，不能覆盖。")
                self.store.replace(
                    choices, name, rec["sha256"], target, before, raw, None
                )
            else:
                check(before == raw, "副本已有新修改。")
                self.store.record(choices, name, None)
            self._choices[index] = None
            self.items[index] = self._view(rec, None)
            return "已撤销，后续汉化不再自动沿用这项决定。"

    def apply_recommended(self):
        selected = [
            i
            for i, rec in enumerate(self._records)
            if self.items[i]["recommended"]
            and self.items[i]["status"] == "pending"
            and _recommend(rec)
        ]
        done = 0
        for i in selected:
            try:
                self.apply(i)
                done += 1
            except (ValueError, OSError, RuntimeError) as exc:
                raise ValueError(f"已采用 {done} 张，其余未继续。{exc}") from exc
        return f"已采用 {done} 张推荐预览。"


if __name__ == "__main__":
    try:
        import rm_ui_editor

        rm_ui_editor.show(Session(Path(sys.argv[1])))
    except Exception as exc:
        from tkinter import messagebox

        messagebox.showerror("贴图复核", f"无法打开本次复核。{exc}")
        raise SystemExit(1) from exc
