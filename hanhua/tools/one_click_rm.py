# One-click RPG Maker MV/MZ embed: copy -> extract -> translate -> inject.
# Default translator is Aliyun qwen-mt-plus. Pass --local for Local AI chat Qwen.
# Does not open Translator++ / LinguaGacha / MTool. Never prints API keys.
from __future__ import annotations

import hashlib
import json
import os
import shutil
import sys
import traceback
from glob import escape as glob_escape
from pathlib import Path

TOOLS = Path(__file__).resolve().parent
PACK = TOOLS.parent
DEFAULT_PACK = PACK
sys.path.insert(0, str(TOOLS))

import local_qwen  # noqa: E402
import position_translation  # noqa: E402
import rm_choice_review  # noqa: E402
import rm_embed  # noqa: E402
import translate_direct  # noqa: E402

WIN_BAD = '<>:"/\\|?*'
MTOOL_MARKERS = (
    "ManualTransFile.json",
    "lastLoadedTrsFile",
    "与工具一同启动.bat",
    "StartWithTool.bat",
)
MTOOL_ALWAYS = (
    "ManualTransFile.json",
    "lastLoadedTrsFile",
    "与工具一同启动.bat",
    "StartWithTool.bat",
    "injectPath",
    "LocaleEmulator.dll",
    "LELoaderDll.dll",
    "MTool_Game.exe",
    "MTool_Config.exe",
)
MTOOL_DLL_IF_MARKED = ("winmm.dll", "version.dll")
COPY_IGNORE = {"Thumbs.db", "desktop.ini", "debug.log"}
MEDIA_DIR_NAMES = frozenset(
    {
        "audio",
        "img",
        "movies",
        "movie",
        "video",
        "videos",
        "bgm",
        "bgs",
        "me",
        "se",
        "pictures",
        "graphics",
    }
)


def log(msg: str) -> None:
    local_qwen.log(msg)


def apply_game_textures(game_root: Path, *, source_root: Path, inspect_only: bool = False):
    """Apply only hash-verified, profile-backed embedded texture updates.

    Keep this import lazy so an ordinary RPG-Maker text inspection can still
    explain a missing optional texture component instead of failing at process
    startup.  A real write failure deliberately propagates: callers must not
    announce a completed game when an eligible image could not be made safe.
    """
    try:
        from game_texture_local import apply_game_textures as apply_verified_textures
    except ImportError as exc:
        raise RuntimeError("工具包缺少游戏贴图汉化组件 game_texture_local.py。") from exc
    return apply_verified_textures(
        game_root,
        source_root=source_root,
        inspect_only=inspect_only,
    )


def texture_result_message(receipt) -> str:
    """A stable, human-readable receipt for the normal game entry point."""
    return (
        "贴图：匹配 "
        f"{getattr(receipt, 'eligible', 0)}，更新 {getattr(receipt, 'updated', 0)}，"
        f"已是当前版本 {getattr(receipt, 'already_current', 0)}，"
        f"跳过 {getattr(receipt, 'skipped', 0)}，"
        f"保留未知/自定义 {getattr(receipt, 'custom_or_unknown', 0)}。"
    )


def inherit_textures(previous,work,dest):
    if not previous or os.environ.get("HANHUA_INHERIT_TEXTURES")!="1":
        return ""
    import rm_texture_transfer as transfer
    local_qwen.emit("phase","inject",message="正在比较新旧原图、已确认的贴图和本版决定。")
    try:
        plan=transfer.assess(previous,work,dest)
        result=transfer.transfer(previous,work,dest,expected=plan["tokens"])
        skipped=sum(len(v) for k,v in plan["groups"].items() if k!="reuse")
        text=f"旧版贴图已沿用 {len(result['applied'])} 张，保留原图 {len(result['kept'])} 张。"
        if skipped:
            text+=f"{skipped} 项未沿用，请在对比旧版中查看。"
    except (OSError,ValueError,RuntimeError,KeyError,TypeError) as exc:
        text="贴图迁移未全部完成，请在对比旧版中复查。"+str(exc)[:130]
    local_qwen.emit("phase","inject",message=text)
    return text


def review_game_ui(source: Path, dest: Path, work: Path, *, ready: bool = False) -> str:
    """Reapply exact decisions first. Discovery only generates new previews."""
    def progress(line):
        fields = line.split()
        if len(fields) == 2 and fields[0].isdigit() and fields[1] == "scan":
            line = f"正在本机识别第 {fields[0]} 张游戏贴图"
        elif len(fields) == 3 and fields[0].isdigit() and fields[1] == "translate":
            line = f"正在翻译贴图文字 {fields[0]}/{fields[2]}"
        elif not line.startswith("正在"):
            return
        local_qwen.emit("phase", "inject", message=line)

    if source.resolve() == dest.resolve():
        return "找不到独立原件，已跳过贴图预检。"
    try:
        import rm_ui_autoflow
        import rm_ui_session
        info = rm_ui_session.prepare(source, dest, work)
        reused = ""
        if info["resolved"]:
            reused = f"沿用已采用 {info['applied']} 张，保留原图 {info['kept']} 张。"
        if info["skipped"]:
            reused += f"{info['skipped']} 条旧决定与当前文件不符，未覆盖。"
        # No changes to game data or textures after this boundary. Discovery only
        # produces reports, previews and a shortcut. Keep it in the cancellable job.
        if ready and (dest / "Game.exe").is_file():
            local_qwen.emit("phase", "inject", outcome="game_ready", output=str(dest),
                            message="正文已写入，可以启动汉化版。正在后台检查贴图。")
        result = rm_ui_autoflow.run_review(source, dest, work, progress=progress, decisions=info)
        if result["status"] not in {"ok", "partial"}:
            return reused + result["message"]
        summary = result["summary"]
        report = Path(result["report"]).resolve()
        index = report.with_name("index.html")
        if not report.is_relative_to(work.resolve()) or not index.is_file():
            raise ValueError("缺少本轮复核页")
        log(f"贴图复核页：{index}")
        entry = rm_ui_autoflow.publish_link(dest, index)
        text = reused + (
            f"扫描贴图 {summary['total']} 张，候选 {summary['with_candidates']} 张，"
            f"预览 {summary['draft_images']} 张。未核准贴图保留原样。"
        )
        if summary.get("tentative"):
            text += f"其中 {summary['tentative']} 张译法有分歧，请单独确认。"
        if summary.get("errors"):
            text += f"{summary['errors']} 项读取或处理失败。"
        if summary.get("translation_errors"):
            text += f"{summary['translation_errors']} 行未获得译文。"
        if summary["with_candidates"] or info["resolved"] or summary.get("errors"):
            try:
                link = rm_ui_session.publish(source, dest, work, report)
                text += f"可在中文副本中双击「{Path(link).stem}」校对或撤销。"
            except Exception as exc:
                log(f"未能生成复核入口：{type(exc).__name__}: {exc}")
                text += "未生成编辑入口。"
        return text + f"详见{entry.name}。"
    except Exception as exc:
        # Do not discard already translated body text on an optional OCR failure.
        log(f"贴图预检未完成：{type(exc).__name__}: {exc}")
        return "贴图预检未完成，未核准贴图保留原样。"


def win_legal_name(name: str) -> str:
    cleaned = "".join("_" if c in WIN_BAD else c for c in name).strip(" .")
    return cleaned[:80] or "game"


def pick_folder() -> Path | None:
    try:
        import tkinter as tk
        from tkinter import filedialog
    except ImportError:
        return None
    root = tk.Tk()
    root.withdraw()
    try:
        root.attributes("-topmost", True)
    except tk.TclError:
        pass
    chosen = filedialog.askdirectory(title="选择要汉化的游戏文件夹（有 Game.exe 的那一层）")
    root.destroy()
    return Path(chosen) if chosen else None


def detect_other_engine(root: Path) -> str | None:
    if (root / "UnityPlayer.dll").exists() or any(root.glob("*_Data")):
        return "Unity"
    if (root / "renpy").is_dir() or ((root / "game").is_dir() and list(root.glob("*.py"))):
        return "RenPy"
    if (root / "Game.dat").exists() or (root / "Data.wolf").exists() or (root / "data.wolf").exists():
        return "WOLF RPG Editor"
    return None


def find_game_root(path: Path) -> Path | None:
    path = path.expanduser()
    if path.is_file():
        path = path.parent
    if not path.is_dir():
        return None
    path = path.resolve()
    if rm_embed.find_data_dir(path) is not None:
        return path
    hits: list[Path] = []
    try:
        children = list(path.iterdir())
    except OSError:
        return None
    for child in children:
        if child.is_dir() and rm_embed.find_data_dir(child) is not None:
            hits.append(child)
        if len(hits) > 2:
            break
    if len(hits) == 1:
        return hits[0]
    return None


def source_identity(path: Path | str) -> str:
    """Compare recorded source paths even after their original folder moved offline."""
    return os.path.normcase(os.path.normpath(os.path.abspath(os.path.expanduser(str(path)))))


def read_source_record(path: Path) -> str | None:
    try:
        value = path.read_text(encoding="utf-8-sig", errors="replace").strip()
    except OSError:
        return None
    return value or None


def state_folder(state_dir: str, dest: Path) -> Path:
    """New state is one-to-one with the output name; old state was truncated."""
    return PACK / state_dir / dest.name


def legacy_state_folder(state_dir: str, dest: Path) -> Path:
    return PACK / state_dir / win_legal_name(dest.name)


def source_records(dest: Path, *, legacy: bool = True) -> list[str]:
    """Read current records plus the pre-one-to-one state layout when needed."""
    records = [dest / "来源.txt"]
    for state_dir in ("work", "output"):
        records.append(state_folder(state_dir, dest) / "source.txt")
        old = legacy_state_folder(state_dir, dest) / "source.txt"
        if legacy and old != records[-1]:
            records.append(old)
    return [value for record in records if (value := read_source_record(record))]


def recorded_sources(dest: Path, *, legacy: bool = True) -> set[str]:
    return {source_identity(value) for value in source_records(dest, legacy=legacy)}


def source_owner(dest: Path, fallback: Path) -> Path:
    """Keep the original owner when resuming an output whose source is offline."""
    # Do not adopt a truncated legacy work directory here: a different long
    # output can share that directory name.  It is only compatibility evidence
    # after the caller's source identity has already matched it.
    records = source_records(dest, legacy=False)
    identities = {source_identity(value) for value in records}
    if len(identities) == 1 and records:
        return Path(records[0])
    return fallback


def work_folder(dest: Path, owner: Path) -> Path:
    current = state_folder("work", dest)
    old = legacy_state_folder("work", dest)
    if current.exists() or old == current:
        return current
    if old.exists() and recorded_sources(dest, legacy=True) == {source_identity(owner)}:
        return old
    return current


def candidate_owners(dest: Path) -> tuple[set[str], set[str]]:
    """Separate exact state from a colliding truncated legacy state."""
    current = recorded_sources(dest, legacy=False)
    old: set[str] = set()
    for state_dir in ("work", "output"):
        if legacy_state_folder(state_dir, dest) != state_folder(state_dir, dest):
            record = read_source_record(legacy_state_folder(state_dir, dest) / "source.txt")
            if record:
                old.add(source_identity(record))
    return current, old


def destination_candidate(name: str, source: Path) -> Path:
    """Choose a non-destructive output name, retaining old state ownership."""
    digest = hashlib.md5(source_identity(source).encode("utf-8")).hexdigest()[:6]
    owner = source_identity(source)

    # An older Windows build used the case-preserving resolved path for its
    # digest.  Discover owned suffixes by their source record instead of trying
    # to reconstruct that legacy hash.
    for candidate in sorted(PACK.glob(glob_escape(f"{name}-cn-") + "*")):
        current, old = candidate_owners(candidate)
        if (current or old) == {owner}:
            return candidate

    for suffix in ("", f"-{digest}"):
        candidate = PACK / (name + "-cn" + suffix)
        current, old = candidate_owners(candidate)
        if current == {owner} or not current and old == {owner}:
            return candidate
        # A different legacy state may share this truncated name.  New output
        # state uses the full candidate name, so it is safe to allocate here.
        if not candidate.exists() and not current:
            return candidate
    number = 2
    while True:
        candidate = PACK / f"{name}-cn-{digest}-{number}"
        current, old = candidate_owners(candidate)
        if current == {owner} or not current and old == {owner}:
            return candidate
        if not candidate.exists() and not current:
            return candidate
        number += 1


def dest_folder(src_root: Path) -> Path:
    # A generated copy is also a valid "continue this translation" input.  In
    # particular, hashed names must not gain another -cn suffix on retry.
    if src_root.parent.resolve() == PACK.resolve() and (src_root / "来源.txt").is_file():
        return src_root
    name = win_legal_name(src_root.name)
    if name.lower().endswith("-cn"):
        dest = PACK / name
    else:
        dest = PACK / (name + "-cn")
    if src_root.resolve() == dest.resolve():
        return dest
    return destination_candidate(name[:-3] if name.lower().endswith("-cn") else name, src_root)


def ignore_copy(_dir: str, names: list[str]) -> list[str]:
    ignored = [n for n in names if n in COPY_IGNORE]
    for name in names:
        if name.lower() in MEDIA_DIR_NAMES and (Path(_dir) / name).is_dir():
            ignored.append(name)
    return ignored


def link_media_dir(src_dir: Path, dest_dir: Path) -> None:
    dest_dir.parent.mkdir(parents=True, exist_ok=True)
    if dest_dir.exists():
        return
    try:
        if os.name == "nt":
            import _winapi

            _winapi.CreateJunction(str(src_dir), str(dest_dir))
        else:
            os.symlink(src_dir, dest_dir, target_is_directory=True)
        log(f"联接媒体目录: {dest_dir.name}")
    except OSError as exc:
        log(f"联接失败，改为复制 {src_dir.name}: {exc}")
        shutil.copytree(src_dir, dest_dir, ignore=ignore_copy)


def junction_media_dirs(src: Path, dest: Path) -> None:
    for dirpath, dirnames, _filenames in os.walk(src):
        rel = Path(dirpath).relative_to(src)
        for name in list(dirnames):
            if name.lower() not in MEDIA_DIR_NAMES:
                continue
            src_dir = Path(dirpath) / name
            dest_dir = dest / rel / name
            link_media_dir(src_dir, dest_dir)
            dirnames.remove(name)


def copy_game(src: Path, dest: Path) -> None:
    if dest.exists():
        log(f"中文副本已存在，接着往下做（不覆盖）: {dest}")
        return
    log(f"正在复制游戏到: {dest}")
    log("文件多的话会等一会儿，不要关窗口。")
    shutil.copytree(src, dest, ignore=ignore_copy)
    junction_media_dirs(src, dest)
    log("复制完成。")


def strip_mtool(dest: Path) -> None:
    marked = any((dest / name).exists() for name in MTOOL_MARKERS)
    names = list(MTOOL_ALWAYS)
    if marked:
        names.extend(MTOOL_DLL_IF_MARKED)
    removed = []
    for name in names:
        path = dest / name
        if path.is_file():
            try:
                path.unlink()
                removed.append(name)
            except OSError as exc:
                log(f"没法删 {name}: {exc}")
    if removed:
        log("已去掉 MTool 浮窗残留: " + ", ".join(removed))


def write_open_bat(dest: Path) -> None:
    text = (
        "@echo off\r\n"
        'cd /d "%~dp0"\r\n'
        'if exist "Game.exe" (\r\n'
        '  start "" "%~dp0Game.exe"\r\n'
        "  goto :eof\r\n"
        ")\r\n"
        "echo Game.exe not found\r\n"
        "pause\r\n"
    )
    (dest / "点我打开中文版.bat").write_bytes(text.encode("ascii"))


def publish_text_review(source: Path, dest: Path, work: Path, *, engine: str = "local") -> str:
    """Expose the body-review entry after the durable translation files exist."""
    try:
        import rm_text_review
        entry = rm_text_review.publish(source, dest, work, engine=engine)
        return f"可在中文副本中双击「{entry.stem}」复核正文。"
    except Exception as exc:
        log(f"未能生成正文复核入口：{type(exc).__name__}: {exc}")
        return "未生成正文复核入口。"


def check_game_copy(source: Path, dest: Path, work: Path, echoed_labels=(), *, notices=None) -> tuple[str, bool]:
    """Audit the written data, without editing it or starting another model."""
    try:
        import review_quality
        import rm_text_review
        state = rm_text_review.load(source, dest, work)
        report = review_quality.inspect_game(state, echoed_labels=echoed_labels)
        import game_advisor
        size, suspects = game_advisor.export(state)
        report["catalog"] = {"names": size, "priority": suspects}
        try:
            import story_review
            report["story"] = story_review.publish(state)
        except (OSError, ValueError, TypeError, KeyError) as exc:
            log(f"剧情线索未导出：{type(exc).__name__}: {exc}")
        rm_text_review._atomic_json(work / "正文自动质检.json", report)
        counts = report["counts"]
        text = f"正文核对 {report['verified']}/{report['positions']} 处，其中 {report['translated_positions']} 处为译文。"
        if report.get("kana_positions"):
            notice = f"副本中还有 {report['kana_positions']} 处正文或选项含假名，请到「复核正文 → 待复核」检查。"
            text += notice
            if notices is not None:
                notices.append(notice)
        if suspects:
            text+=f"有 {suspects} 处译名建议查看“复核正文 → 本作词表与核译”。"
        story=report.get("story",{})
        if story.get("total"):
            text+=f"已整理 {story['total']} 处剧情和选项，其中 {story['priority']} 处可在“复核正文 → 剧情审校”优先核对。"
        if counts:
            text += "、".join(f"{kind} {count}" for kind, count in counts.items()) + "。"
        # A rejected cached translation may remain in the review table while the
        # original text is still intact in the copy. Gate on the actual result.
        unreadable = {"缺少成品文件", "成品无法读取", "原游戏位置已变化", "检查期间成品已改变", "成品有外部修改"}
        return text, (report["translated_positions"] > 0 and not report["unsafe_positions"]
                      and not unreadable.intersection(counts))
    except Exception as exc:
        log(f"正文核对未完成：{type(exc).__name__}: {exc}")
        return "正文核对未完成，仍可从复核正文检查。", False


def _scene_decisions(state, rows, pending, protected, terms, decisions, choice_decisions):
    """Only fresh translations may acquire new wording. Keep old values available for review."""
    import rm_name_consistency
    import rm_scene_choice
    import rm_text_review

    table = state.translations
    editable = pending - protected
    saved = state.state.get("initial_context", {})
    variants = {}
    for row in rows:
        if decisions and row["source"] in editable and row["kind"] == "message":
            key = position_translation.game_key(row["source"],row["location"])
            decision = decisions.get(key, {})
            if decision.get("translation") and not decision.get("origin"):
                variants[key] = (row["source"], decision["translation"])
    names, name_flags = rm_name_consistency.reconcile(
        table, state.locations, protected=table.keys() - editable, glossary=terms, variants=variants)
    for key, (source, _) in variants.items():
        if key in names and rm_text_review.writable(source,names[key]):
            decisions[key]["translation"] = names[key]
        elif key in name_flags:
            decisions[key]["warning"] = name_flags[key]
    choices, choice_flags = rm_scene_choice.review(
        table, state.locations, editable, protected=protected, data_dir=state.source_data)
    plate_rows = []
    for row in rows:
        if row["kind"] != "message":
            continue
        if variants and row["source"] in editable:
            key = position_translation.game_key(row["source"], row["location"])
            if key in variants:
                row = {**row,"translation":decisions[key]["translation"]}
        plate_rows.append(row)
    plates = rm_name_consistency.consecutive_plates(plate_rows, state.locations, editable)
    results = {}
    for row in rows:
        source, loc = row["source"], row["location"]
        if (row["kind"] not in rm_embed.DISPLAY_TEXT or source in protected or not table.get(source)
                or row["status"] == "kept" or not rm_text_review.writable(source, table[source])):
            continue
        key = position_translation.game_key(source, loc)
        if (key in variants and row["id"] in plates and rm_text_review.writable(source, plates[row["id"]])):
            decisions[key]["translation"] = plates[row["id"]]
        if key in decisions or key in choice_decisions or saved.get(key, {}).get("translation"):
            continue
        proposal = choices.get(key)
        if (row["kind"] == "choice" and source in editable
                and translate_direct.missing_choice_action(source, table[source], terms)):
            # A shared source can also be narration. Never blank or overwrite
            # the unrelated occurrences to protect this one button.
            proposal = {"origin":"rm_choice_missing_action", "base":table[source],
                        "translation":source, "warning":"选项只剩括注"}
        elif row["id"] in plates:
            proposal = {"origin":"rm_name", "base":table[source], "translation":plates[row["id"]]}
        elif source in names and source in editable:
            proposal = {"origin":"rm_name", "base":table[source], "translation":names[source]}
        if proposal and rm_text_review.writable(source, proposal["translation"]):
            results[key] = proposal
        elif flag := name_flags.get(source) or choice_flags.get(key):
            results[key] = {"origin":"rm_review", "base":table[source], "warning":flag}
    return results


def fill_project_names(items, locations, eligible, prior_review):
    """An explicit whole label is authoritative only for otherwise untranslated names."""
    terms = local_qwen.local_terms(os.environ.get("HANHUA_GLOSSARY", ""))
    if not terms:
        return 0
    import rm_text_review
    protected = set()
    if prior_review:
        state = prior_review.state
        protected.update(state["global_locks"])
        protected.update(state["global_previous"])
        protected.update(r.get("source") for r in state["overrides"].values())
    filled = 0
    for term in terms:
        src, dst = term["source"], term["target"]
        if src not in eligible or src in protected or items[src] or src == dst:
            continue
        rows = locations.get(src, [])
        if not rows or not all(row.get("kind") in ("speaker", "terms", "system")
                               or row.get("kind") == "db" and row.get("field") in ("name", "nickname")
                               for row in rows):
            continue
        if rm_text_review.preserves_controls(src, dst) and local_qwen.translation_ok(src, dst):
            items[src] = dst
            filled += 1
    return filled


def read_old_trans(trans_path: Path) -> dict[str, str]:
    if not trans_path.is_file():
        return {}
    try:
        old = json.loads(trans_path.read_text(encoding="utf-8-sig"))
    except json.JSONDecodeError:
        return {}
    if not isinstance(old, dict):
        return {}
    return {key: value for key, value in old.items() if isinstance(key, str) and isinstance(value, str)}


def merge_old_trans(items: dict[str, str], trans_path: Path, *, keep_unextracted: bool = False) -> int:
    old = read_old_trans(trans_path)
    reused = 0
    for key, val in old.items():
        if key in items and val and val != key and not items[key]:
            items[key] = val
            reused += 1
        elif keep_unextracted:
            # A resumed Chinese output contains only residual kana, so extracting
            # it cannot reproduce already-written Japanese keys.  Do not replace
            # its durable translation table with that partial (or empty) view.
            items.setdefault(key, val)
    return reused


def translate_one(
    src_arg: Path,
    *,
    dry_run: bool,
    engine: str = "mt",
    textures_only: bool = False,
) -> int:
    src_arg = src_arg.expanduser()
    if not src_arg.exists():
        log(f"找不到路径: {src_arg}")
        return 1

    other = detect_other_engine(src_arg if src_arg.is_dir() else src_arg.parent)
    root = find_game_root(src_arg)
    if root is None:
        if textures_only:
            log("--textures-only 只支持 RPG Maker MV/MZ（需要 data\\System.json）。")
            return 1
        # Desktop versions predating the dedicated inspector send non-Unity games here.
        if other != "Unity" and (TOOLS / "one_click_game_text.py").is_file():
            import one_click_game_text
            options = [str(src_arg)]
            if local_qwen.PROGRESS_JSONL:
                options.append("--progress-jsonl")
            if dry_run:
                options.append("--inspect-only")
            if engine == "local":
                options.append("--local")
            return one_click_game_text.main(options)
        if other == "Unity":
            log("这是 Unity 游戏。请把文件夹拖到「点我汉化Unity游戏.bat」。不要用 RPG Maker 一键。")
        elif other:
            log(f"这是 {other} 游戏。现在一键只做 RPG Maker MV/MZ，这类以后再接。")
        else:
            log("没认出 RPG Maker MV/MZ（需要 Game.exe 旁边有 data\\System.json，或 www\\data\\System.json）。")
            log("把文件夹再往里进一层，选到真正有 Game.exe 的目录再试。")
        return 1

    data_dir = rm_embed.find_data_dir(root)
    assert data_dir is not None
    if rm_embed.data_looks_encrypted(data_dir):
        log("文本文件是加密的，一键抽不出来。这种要用 Translator++ 先解密。")
        return 1
    try:
        PACK.resolve().relative_to(root.resolve())
    except ValueError:
        pass
    else:
        log("输出根目录不能放在源游戏目录内（会导致复制递归）。")
        return 1

    dest = dest_folder(root)
    owner = source_owner(dest, root)
    work = work_folder(dest, owner)
    trans_path = work / "ManualTransFile.json"

    extract_root = root
    require_kana = False
    listed_path = dest / "来源.txt"
    if dest.resolve() == root.resolve() and listed_path.is_file():
        listed = Path(listed_path.read_text(encoding="utf-8-sig", errors="replace").strip())
        if listed.exists() and rm_embed.find_data_dir(listed) is not None:
            extract_root = listed
    if dest.resolve() == root.resolve() and extract_root.resolve() == dest.resolve():
        require_kana = True

    extract_data = rm_embed.find_data_dir(extract_root)
    if extract_data is None:
        log("找不到用来抽文本的 data。")
        return 1

    log(f"原版: {extract_root}")
    log(f"中文副本: {dest}")
    log(f"data: {extract_data.relative_to(extract_root)}")
    if require_kana:
        log("在中文副本上接着做，只抽还带假名的日文。")

    if dry_run:
        if not textures_only:
            items, _locations = rm_embed.extract_game(extract_data, require_kana=require_kana)
            log(f"预检：能抽出 {len(items)} 句日文。没有改任何文件。")
        texture_receipt = apply_game_textures(
            extract_root, source_root=extract_root, inspect_only=True
        )
        log(f"预检贴图：{texture_result_message(texture_receipt)}没有改任何贴图。")
        return 0

    local_qwen.emit("phase", "copy", message="正在复制游戏")
    copy_game(root, dest)
    if not textures_only:
        strip_mtool(dest)
    dest_data = rm_embed.find_data_dir(dest)
    if dest_data is None:
        log("复制之后找不到 data，停。")
        return 1

    work.mkdir(parents=True, exist_ok=True)
    (work / "source.txt").write_text(str(owner), encoding="utf-8")
    if dest.resolve() != extract_root.resolve():
        (dest / "来源.txt").write_text(str(extract_root), encoding="utf-8")

    resumed_output = extract_root.resolve() == dest.resolve()
    # A prior text-review run records the exact generated JSON.  Refuse a new
    # translation before it can overwrite user changes made inside the copy.
    review_state = work / "正文复核.json"
    has_review = review_state.is_file() and dest.resolve() != extract_root.resolve()
    prior_review = None
    if has_review and not textures_only:
        try:
            import rm_text_review
            prior_review = rm_text_review.load(extract_root, dest, work)
            prior_review.assert_destination_pristine()
        except ValueError as exc:
            log(f"停止重新翻译：{exc}")
            return 1
    # Resuming an already-written copy cannot rebuild it from the vanished
    # original, but its saved explicit decisions still bound automated repair.
    resumed_protected = set()
    if resumed_output and review_state.is_file():
        try:
            saved_review = json.loads(review_state.read_text(encoding="utf-8-sig"))
            if isinstance(saved_review, dict):
                resumed_protected.update(saved_review.get("kept", ()))
                resumed_protected.update(saved_review.get("global_locks", ()))
                resumed_protected.update((saved_review.get("global_previous") or {}).keys())
                resumed_protected.update(edit.get("source") for edit in (saved_review.get("overrides") or {}).values()
                                        if isinstance(edit, dict) and isinstance(edit.get("source"), str))
        except (OSError, ValueError, json.JSONDecodeError):
            log("旧正文复核记录无法读取；不会把它当作人工保护依据。")

    if textures_only:
        log("只处理已验证贴图；正文不会抽取、翻译或写回。")
        local_qwen.emit("phase", "inject", message="正在写入已验证的游戏贴图")
        texture_receipt = apply_game_textures(dest, source_root=extract_root)
        write_open_bat(dest)
        result_message = f"正文未改动。{texture_result_message(texture_receipt)}"
        log(result_message)
        local_qwen.emit(
            "done",
            "inject",
            done=0,
            total=0,
            empty=0,
            image_pages=getattr(texture_receipt, "updated", 0),
            output=str(dest),
            outcome="texture_writeback_complete",
            message=result_message,
        )
        log("")
        log("可以玩了。打开：")
        log(str(dest / "点我打开中文版.bat"))
        return 0

    log("正在抽文本…")
    local_qwen.emit("phase", "extract", message="正在抽文本")
    items, locations = rm_embed.extract_game(extract_data, require_kana=require_kana)
    extracted_keys = set(items)
    reused = merge_old_trans(items, trans_path, keep_unextracted=resumed_output)
    if reused:
        log(f"沿用上次译文 {reused} 句。")
    protected_names = set(prior_review.state["kept"]) if prior_review else set()
    protected_names.update(resumed_protected)
    if prior_review:
        protected_names.update(prior_review.state["global_locks"])
        protected_names.update(prior_review.state["global_previous"])
        protected_names.update(edit.get("source") for edit in prior_review.state["overrides"].values())
    if engine == "local":
        import actor_names
        terms = local_qwen.local_terms(os.environ.get("HANHUA_GLOSSARY", ""))
        if terms:
            protected_names.update(s for s in items if any(local_qwen.matched_terms(s, terms)))
        if prior_review:
            protected_names.update(v.get("source") for v in prior_review.state.get("characters", {}).values())
        protected_names.update(items.keys() - extracted_keys)
        reopened_names = actor_names.reopen_ambiguous_actor_names(items, locations, protected=protected_names)
        if prior_review or resumed_output or (work / "locations.json").is_file():
            # Saved dialogue can contain deliberate honorifics. Resuming a
            # workspace must not rewrite it before even the first checkpoint.
            flagged_lines = {s for s, v in items.items() if s not in protected_names
                             and actor_names.runtime_actor_text_problem(s, v)}
        else:
            flagged_lines = actor_names.review_cached_actor_texts(items, protected=protected_names)
        if reopened_names:
            log(f"{len(reopened_names)} 个角色名曾被译成人称代词，已列入重译。")
        if flagged_lines:
            log(f"{len(flagged_lines)} 条角色名与相邻称呼需要核对，已保留旧译。")
    eligible = extracted_keys - (set(prior_review.state["kept"]) if prior_review else set())
    names = fill_project_names(items, locations, eligible, prior_review) if engine == "local" else 0
    templates = {}
    stock_filled = 0
    if engine == "local" and not resumed_output:
        import rm_stock_text
        terms = local_qwen.local_terms(os.environ.get("HANHUA_GLOSSARY", ""))
        templates = rm_stock_text.suggestions(locations, terms)
        if prior_review:
            for key in (*prior_review.state["global_locks"], *prior_review.state["global_previous"]):
                templates.pop(key, None)
        for key, value in templates.items():
            if key in eligible and not items.get(key):
                items[key] = value
                stock_filled += 1
    trans_path.write_text(json.dumps(items, ensure_ascii=False, indent=2), encoding="utf-8")
    (work / "locations.json").write_text(
        json.dumps({"count": len(extracted_keys), "locations": locations}, ensure_ascii=False),
        encoding="utf-8",
    )
    previous = os.environ.get("HANHUA_PREVIOUS_WORK","")
    texture_parent=None
    if engine=="local" and previous and not resumed_output and not prior_review:
        import rm_text_review
        import rm_version_prefill
        old = Path(previous).resolve()
        if old not in rm_version_prefill.discover(extract_root,work.parent):
            raise ValueError("旧版项目记录已变化，请重新分析。")
        current = rm_text_review.load(extract_root,dest,work)
        count = rm_version_prefill.prefill(current,old,terms)
        texture_parent=old
        if count:
            items.update(current.translations)
            rm_text_review._atomic_json(trans_path,items)
        log(f"沿用旧版未变化的机译 {count} 条。人工决定请在对比旧版中确认。")
    partial = set()
    if engine == "local" and not resumed_output:
        import rm_second_pass
        # Occurrence-specific repairs are not disposable empty dictionary cells.
        if prior_review:
            covered, partial = rm_second_pass.covered_sources(prior_review, items, locations, terms)
            eligible -= covered
            eligible -= set(prior_review.state["global_previous"]) | set(prior_review.state["global_locks"])
    pending = {key for key in eligible if not items.get(key) or items[key] == key}
    groups = {}
    if engine == "local" and pending and not resumed_output:
        protected = set(prior_review.state["global_locks"]) if prior_review else set()
        if prior_review:
            protected.update(r.get("source") for r in prior_review.state["overrides"].values())
        groups = position_translation.game_candidates(locations, pending - protected)
        if prior_review and prior_review.state.get("characters"):
            from character_memory import Book
            current = rm_text_review.load(extract_root, dest, work)
            fresh = {src for src in pending if not items.get(src) and src not in protected}
            Book(current).initial(groups, fresh)
    contexts = {}
    for source, rows in locations.items():
        if not isinstance(rows, list) or not rows:
            continue
        first = rows[0]
        if source in groups:
            # A meaning specific to the first event must not leak into a
            # neutral fallback, a menu label or a context-free occurrence.
            continue
        contexts[source] = {
            "speaker": first.get("speaker"),
            "previous": list(first.get("before", []))[-2:],
            "following": list(first.get("following", []))[:1],
            "choices": list(first.get("after", []))[:4],
            "location": {key: first[key] for key in ("file", "kind", "owner", "index") if key in first},
        }
    if engine == "local" and not resumed_output:
        import game_advisor
        import game_catalog
        book = game_catalog.build_catalog(extract_data)
        game_advisor.enrich(book, contexts, locations)
        import story_context
        story_context.enrich(contexts, locations,
            ambiguous={name for name,values in book["by_name"].items() if sum(v["kind"]=="角色" for v in values)>1},
            suppressed={p.get("source") for p in prior_review.state.get("characters",{}).values()} if prior_review else ())
        if book["records"]:
            local_qwen.emit("phase", "extract", message=f"已核对 {len(book['by_name'])} 个游戏名称和关联用途。")
    if engine == "local":
        actor_names.enrich_contexts(extract_data, locations, contexts)
    (work / "translation-context.json").write_text(
        json.dumps({"version": 1, "contexts": contexts}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    actors = dest_data / "Actors.json"
    if actors.exists():
        shutil.copy2(actors, work / "Actors.json")
    log(f"抽出 {len(extracted_keys)} 句。")

    speaker_bodies = {}
    empty = len(pending)
    if empty == 0:
        log("没有需要翻的句子（可能已经汉化过）。")
    else:
        if engine == "local":
            log(f"翻译走填字口 127.0.0.1:{local_qwen.LOCAL_PORT}。先开 Local AI，不要同时开 MiniMax H3。")
        else:
            conf = translate_direct.cloud_config_path()
            if not conf.is_file():
                log(f"找不到 API 配置: {conf}")
                log("云端翻译的 JSON 配置须包含 baseUrl、apiKey 和 model。")
                return 1
        log(f"开始翻译 {empty} 句，可以去干别的，别关这个窗口。")
        local_qwen.emit("phase", "translate", done=0, total=empty, message=f"开始翻译 {empty} 句")
        # Only this extraction's keys are eligible, while the complete table is
        # checkpointed after every batch as before.  That keeps archived entries
        # intact even if the process is killed between batches.
        try:
            translate_direct.translate_mapping(
                items, trans_path, engine=engine, eligible_keys=eligible,
                defer_control_errors=(engine == "local"),
                game_locations=locations,
                protected_names=protected_names,
                resuming_game=bool(prior_review and reused),
                speaker_bodies=speaker_bodies if not resumed_output else None,
                contexts=contexts, **({"separate": position_translation.planned_sources(groups)} if groups else {}),
            )
        except RuntimeError as exc:
            report = work / "translation-quality.json"
            message = str(exc)
            if report.is_file() and "translation-quality.json" in message:
                message = message.replace("translation-quality.json", str(report))
            log(message)
            local_qwen.emit("error", "translate", message=message, total=empty,
                             output=str(work) if report.is_file() else "")
            return 1

    trans = json.loads(trans_path.read_text(encoding="utf-8-sig"))
    # Old tables may predate control-order validation. Preserve the user's table and
    # let valid per-location decisions supersede a blocked global translation.
    import rm_text_review
    unsafe = {key for key, value in trans.items() if value and value != key
              and not rm_text_review.writable(key, value)}
    writable = {key: value for key, value in trans.items() if key not in unsafe}
    decisions = {}
    if groups:
        decisions = position_translation.initial(groups, trans, rm_text_review.validate_translation)
    # Never rewrite an old table to rescue a broken control sequence. Use the
    # same per-location first pass as context translations. Hand edits win.
    corrected = unsafe & eligible & templates.keys()
    for key in corrected:
        for loc in locations[key]:
            decisions[position_translation.game_key(key, loc)] = {
                "origin": "rm_template", "base": trans[key], "translation": templates[key]}
    log("正在写回游戏文件…")
    local_qwen.emit("phase", "inject", message="正在写回游戏文件")
    choice_decisions = {}
    scene_decisions = {}
    if engine == "local" and not resumed_output:
        choice_state = rm_text_review.load(extract_root, dest, work)
        # Re-evaluate machine decisions against the current neighbours and
        # glossary, independently of the previous run's suggestions.
        saved = choice_state.state.get("initial_context", {})
        for key in list(saved):
            if saved[key].get("origin") in {"rm_button_bound_choice", "rm_adjacent_choice_term", "rm_review"}:
                saved.pop(key)
        choice_terms = local_qwen.local_terms(os.environ.get("HANHUA_GLOSSARY", ""))
        choice_rows = choice_state.rows(terms=choice_terms)
        choice_suggestions = rm_choice_review.term_consistency_suggestions(choice_rows, terms=choice_terms)
        # Review adds branch fingerprints. Use that same location for the
        # lookup and the saved decision, including on the next write-back.
        button_bound = rm_choice_review.button_bound_locations(extract_data, choice_state.locations)
        for row in choice_rows:
            key = position_translation.game_key(row["source"], row["location"])
            if key in button_bound:
                choice_decisions[key] = {
                    "origin": "rm_button_bound_choice", "base": row["global_translation"], "translation": row["source"],
                }
                continue
            value = choice_suggestions.get(key)
            if value and key not in decisions:
                choice_decisions[key] = {
                    "origin": "rm_adjacent_choice_term", "base": row["global_translation"], "translation": value,
                }
        scene_decisions = _scene_decisions(choice_state, choice_rows, pending, protected_names, choice_terms,
                                           decisions, choice_decisions)
        choice_decisions.update(scene_decisions)
        # The global key remains empty and retryable. A per-position suggestion
        # preserves both the original name and every manual or earlier decision.
        for row in choice_rows:
            src = row["source"]
            if src not in speaker_bodies or src in protected_names or row["kind"] != "message":
                continue
            key = position_translation.game_key(src, row["location"])
            if key in decisions or key in choice_decisions or saved.get(key, {}).get("translation"):
                continue
            choice_decisions[key] = {
                "origin": "rm_speaker_body", "base": row["global_translation"],
                "translation": speaker_bodies[src], "warning": "署名待核，正文已译",
            }
    if prior_review or decisions or choice_decisions:
        current = rm_text_review.load(extract_root, dest, work)
        initial = current.state.get("initial_context", {})
        for key in list(initial):
            if initial[key].get("origin") == "rm_template" or (
                engine == "local" and not resumed_output and initial[key].get("origin") in
                {"rm_button_bound_choice", "rm_adjacent_choice_term", "rm_review"}
            ):
                initial.pop(key)
        if decisions:
            current.state.setdefault("initial_context", {}).update(decisions)
            current.save()
        if choice_decisions:
            current.state.setdefault("initial_context", {}).update(choice_decisions)
            current.save()
        elif prior_review and current.state != prior_review.state:
            current.save()
        if unsafe:
            current.translations = {**writable, **{key: trans[key] for key in corrected}}
            unsafe = {r["source"] for r in current.rows() if r["source"] in unsafe
                      and not r["translation"] and r["status"] != "kept"}
        receipt = current.apply()
        filled = receipt["changed_keys"]
        written_locations = receipt["changed_locations"]
    else:
        writeback = rm_embed.inject_game(dest_data, writable, return_receipt=True)
        filled = len(writeback.keys)
        written_locations = writeback.locations
        rm_embed.sync_window_titles(extract_root, dest)
    local_qwen.emit("phase", "inject", message="正在写入已验证的游戏贴图")
    texture_receipt = apply_game_textures(dest, source_root=extract_root)
    inherited_images=inherit_textures(texture_parent,work,dest)
    write_open_bat(dest)
    text_review_message = publish_text_review(extract_root, dest, work, engine=engine)
    second_notice = ""
    resolved = set()
    if engine == "local" and not resumed_output:
        second_notice, resolved, more_keys, more_locations = rm_second_pass.run(
            extract_root, dest, work, pending | partial, choice_terms)
        filled += more_keys
        written_locations += more_locations
    # The quality ledger distinguishes a model echo from an actually missing
    # response even though both intentionally remain retryable blank entries
    # in ManualTransFile.json.
    empty_after = sum(1 for key in eligible - resolved if not trans.get(key))
    resume_message = ""
    if reused and pending:
        added = sum(key in resolved or bool(trans.get(key)) and trans[key] != key and key not in unsafe for key in pending)
        resume_message = f"本轮续译处理 {len(pending)} 条，新增 {added} 条，未采用 {len(pending) - added} 条。"
    unchanged = sum(1 for key in extracted_keys if trans.get(key) == key)
    invalid = 0
    control_errors = 0
    echoed_labels = set()
    if empty:
        try:
            quality = json.loads((work / "translation-quality.json").read_text(encoding="utf-8-sig"))
            unresolved = extracted_keys - resolved
            reasons = {
                row.get("source"): row.get("reason")
                for row in quality.get("items", []) if isinstance(row, dict) and row.get("source") in unresolved
            }
            echoed_labels = {src for src, reason in reasons.items() if reason == "echo"
                             and translate_direct.ambiguous_label({"source": src, "reason": reason})}
            empty_after = sum(reason == "empty" for reason in reasons.values())
            unchanged += sum(reason == "echo" for reason in reasons.values())
            invalid = sum(reason in ("invalid", "placeholder", "malformed", "actor_name") for reason in reasons.values())
            rejected = {src for src, reason in reasons.items() if reason == "control"}
            control_errors = len(rejected)
            if rejected and (prior_review or decisions):
                # A saved manual or contextual choice may already cover every occurrence.
                control_errors = len({r["source"] for r in current.rows()
                                      if r["source"] in rejected and not r["translation"] and r["status"] != "kept"})
        except (OSError, ValueError, json.JSONDecodeError):
            pass
    audit_message = review_message = ""
    notices = []
    checked = None
    if engine == "local" and not resumed_output:
        local_qwen.emit("phase", "inject", message="正在核对中文副本中的正文、选项和术语。")
        audit_message, checked = check_game_copy(extract_root, dest, work, echoed_labels, notices=notices)
        review_message = review_game_ui(extract_root, dest, work, ready=checked)
    written = f"已写入 {filled} 条译文，覆盖游戏中 {written_locations} 处。"
    if speaker_bodies:
        written += f"其中 {len(speaker_bodies)} 条正文已译，署名待核。"
    texture = texture_result_message(texture_receipt)
    notes = []
    if scene_decisions:
        changed_names = sum(d["origin"] == "rm_name" for d in scene_decisions.values())
        changed_choices = sum(d["origin"] == "rm_scene_deferred_action" for d in scene_decisions.values())
        notes.append(f"按位置统一姓名 {changed_names} 处，结合分支调整选项 {changed_choices} 处。")
    if inherited_images:
        notes.append(inherited_images)
    if names:
        notes.append(f"按本任务术语表填入 {names} 个名称。")
    if stock_filled:
        notes.append(f"沿用标准选项和提示 {stock_filled} 条。")
    if corrected:
        notes.append(f"{len(corrected)} 条旧译的变量不完整，在副本中使用匹配的标准提示，原译表未改。")
    if prior_review and current.state.get("unmatched"):
        notes.append(f"{len(current.state['unmatched'])} 处旧改译无法确认位置，未自动套用。")
    contextual = [d for d in decisions.values() if d.get("origin") != "rm_template"]
    if contextual:
        count = sum("translation" in d for d in contextual)
        notes.append(f"结合语境初译 {count} 处。")
        if count != len(contextual):
            notes.append(f"{len(contextual) - count} 处沿用通用译文，请复核。")
    if unchanged:
        notes.append(f"{unchanged} 条与原文相同。")
    if empty_after:
        notes.append(f"{empty_after} 条未获得译文。")
    control_notice = (f"{control_errors} 条控制符异常，已保留原文。请到「复核正文 → 待复核」查看。"
                      if control_errors else "")
    if invalid:
        notes.append(f"{invalid} 条译文校验未通过，已保留待复核。")
    if unsafe & extracted_keys:
        notes.append(f"{len(unsafe & extracted_keys)} 条旧译文有控制码变化或内容异常，保留原文，旧译仍可复核。")
    # CLI users need the path. The desktop already offers a launch button,
    # a review action and a result folder. Emit a short status once, keeping
    # the detailed counts in the log instead of repeating them on every surface.
    terminal = control_notice + resume_message + written + audit_message + texture + review_message + text_review_message + "".join(notes)
    if local_qwen.PROGRESS_JSONL and checked is not None:
        if not checked:
            terminal = "未能确认中文副本已正确写入。请打开结果目录核对。"
        else:
            terminal = written if written_locations else "已核对现有中文副本。"
        blocked = len(unsafe & extracted_keys)
        if blocked:
            terminal += f"{blocked} 条旧译有控制码或内容异常，已跳过，请复核正文。"
        terminal = control_notice + resume_message + terminal
        terminal += "".join(notices)
        if resume_message and (invalid or empty_after or unchanged):
            terminal += "请到「复核正文」核对未采用的条目。"
        elif invalid or empty_after:
            terminal += f"另有 {invalid + empty_after} 条未获有效译文，保留原文。"
        if "未完成" in review_message:
            terminal += "贴图检查未完成，保留原图。"
        log(audit_message)
        if notes:
            log("".join(notes))
        if review_message:
            log(review_message)
        if texture and (getattr(texture_receipt, "eligible", 0) or getattr(texture_receipt, "custom_or_unknown", 0)):
            log(texture)
        if text_review_message.startswith("未生成"):
            log(text_review_message)
    elif not local_qwen.PROGRESS_JSONL:
        log(terminal)
    local_qwen.emit(
        "done",
        "inject",
        done=filled,
        total=len(extracted_keys),
        empty=empty_after,
        image_pages=getattr(texture_receipt, "updated", 0),
        output=str(dest),
        outcome="writeback_review" if checked is False else "writeback_complete",
        message=terminal + second_notice,
    )
    if not local_qwen.PROGRESS_JSONL and checked is not False:
        log("")
        log("可以玩了。打开：")
        log(str(dest / "点我打开中文版.bat"))
    return 0


def main(argv: list[str] | None = None) -> int:
    global PACK
    PACK = DEFAULT_PACK
    argv = list(sys.argv[1:] if argv is None else argv)
    dry_run = False
    textures_only = False
    engine = "mt"
    argv, jsonl = local_qwen.take_flag(argv, "--progress-jsonl")
    local_qwen.enable_progress(jsonl)
    if "--output-root" in argv:
        index = argv.index("--output-root")
        if index + 1 >= len(argv):
            log("--output-root 后面需要一个输出目录。")
            return 2
        PACK = Path(argv[index + 1]).expanduser()
        del argv[index : index + 2]
    if "--dry-run" in argv:
        dry_run = True
        argv = [a for a in argv if a != "--dry-run"]
    if "--textures-only" in argv:
        textures_only = True
        argv = [a for a in argv if a != "--textures-only"]
    if "--local" in argv:
        engine = "local"
        argv = [a for a in argv if a != "--local"]

    os.environ.setdefault("PYTHONUTF8", "1")

    if not argv:
        picked = pick_folder()
        if picked is None:
            log("用法: 把游戏文件夹拖到「点我翻译游戏.bat」或「点我用本地Qwen翻译游戏.bat」上，或双击后在窗口里选文件夹。")
            return 2
        argv = [str(picked)]

    rc = 0
    for raw in argv:
        log("=" * 60)
        try:
            one_rc = translate_one(
                Path(raw),
                dry_run=dry_run,
                engine=engine,
                textures_only=textures_only,
            )
        except KeyboardInterrupt:
            log("手动停了。已经翻完写进 JSON 的部分还在，下次会接着翻。")
            return 130
        except Exception:
            traceback.print_exc()
            one_rc = 1
        rc = rc or one_rc
    return rc


if __name__ == "__main__":
    raise SystemExit(main())
