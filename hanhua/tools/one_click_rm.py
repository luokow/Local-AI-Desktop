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


def review_game_ui(source: Path, dest: Path, work: Path) -> str:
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
    resumed_output = extract_root.resolve() == dest.resolve()
    reused = merge_old_trans(items, trans_path, keep_unextracted=resumed_output)
    if reused:
        log(f"沿用上次译文 {reused} 句。")
    trans_path.write_text(json.dumps(items, ensure_ascii=False, indent=2), encoding="utf-8")
    (work / "locations.json").write_text(
        json.dumps({"count": len(extracted_keys), "locations": locations}, ensure_ascii=False),
        encoding="utf-8",
    )
    eligible = extracted_keys - (set(prior_review.state["kept"]) if prior_review else set())
    pending = {key for key in eligible if not items.get(key) or items[key] == key}
    groups = {}
    if engine == "local" and pending and not resumed_output:
        protected = set(prior_review.state["global_locks"]) if prior_review else set()
        if prior_review:
            protected.update(r.get("source") for r in prior_review.state["overrides"].values())
        groups = position_translation.candidates(
            (source, position_translation.game_key(source, loc), position_translation.dialogue(loc))
            for source, entries in locations.items() if source in pending and source not in protected and len(entries) > 1
            for loc in entries if loc.get("kind") == "message"
        )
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
    (work / "translation-context.json").write_text(
        json.dumps({"version": 1, "contexts": contexts}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    actors = dest_data / "Actors.json"
    if actors.exists():
        shutil.copy2(actors, work / "Actors.json")
    log(f"抽出 {len(extracted_keys)} 句。")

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
                log("云端翻译需要一份含 baseUrl / model 的 JSON 配置。")
                return 1
        log(f"开始翻译 {empty} 句，可以去干别的，别关这个窗口。")
        local_qwen.emit("phase", "translate", done=0, total=empty, message=f"开始翻译 {empty} 句")
        # Only this extraction's keys are eligible, while the complete table is
        # checkpointed after every batch as before.  That keeps archived entries
        # intact even if the process is killed between batches.
        try:
            translate_direct.translate_mapping(
                items, trans_path, engine=engine, eligible_keys=eligible,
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
    decisions = {}
    if groups:
        import rm_text_review
        decisions = position_translation.initial(groups, trans, rm_text_review.validate_translation)
    log("正在写回游戏文件…")
    local_qwen.emit("phase", "inject", message="正在写回游戏文件")
    if prior_review or decisions:
        current = rm_text_review.load(extract_root, dest, work)
        if decisions:
            current.state.setdefault("initial_context", {}).update(decisions)
            current.save()
        receipt = current.apply()
        filled = receipt["changed_keys"]
        written_locations = receipt["changed_locations"]
    else:
        writeback = rm_embed.inject_game(dest_data, trans, return_receipt=True)
        filled = len(writeback.keys)
        written_locations = writeback.locations
    local_qwen.emit("phase", "inject", message="正在写入已验证的游戏贴图")
    texture_receipt = apply_game_textures(dest, source_root=extract_root)
    review_message = review_game_ui(extract_root, dest, work) if engine == "local" else ""
    # The quality ledger distinguishes a model echo from an actually missing
    # response even though both intentionally remain retryable blank entries
    # in ManualTransFile.json.
    empty_after = sum(1 for key in eligible if not trans.get(key))
    unchanged = sum(1 for key in extracted_keys if trans.get(key) == key)
    invalid = 0
    if empty:
        try:
            quality = json.loads((work / "translation-quality.json").read_text(encoding="utf-8-sig"))
            reasons = {
                row.get("source"): row.get("reason")
                for row in quality.get("items", []) if isinstance(row, dict) and row.get("source") in extracted_keys
            }
            historical_unchanged = sum(1 for key in extracted_keys if trans.get(key) == key)
            empty_after = sum(reason == "empty" for reason in reasons.values())
            unchanged = historical_unchanged + sum(reason == "echo" for reason in reasons.values())
            invalid = sum(reason in ("invalid", "placeholder") for reason in reasons.values())
        except (OSError, ValueError, json.JSONDecodeError):
            pass
    write_open_bat(dest)
    text_review_message = publish_text_review(extract_root, dest, work, engine=engine)
    result_message = (
        f"已写入 {filled} 条译文，覆盖游戏中 {written_locations} 处。"
        f"{texture_result_message(texture_receipt)}"
        f"{review_message}{text_review_message}"
    )
    if prior_review and current.state.get("unmatched"):
        result_message += f"{len(current.state['unmatched'])} 处旧改译无法确认位置，未自动套用。"
    if decisions:
        count = sum("translation" in d for d in decisions.values())
        result_message += f"结合语境初译 {count} 处。"
        if count != len(decisions):
            result_message += f"{len(decisions) - count} 处沿用通用译文，请复核。"
    if unchanged:
        result_message += f"{unchanged} 条与原文相同。"
    if empty_after:
        result_message += f"{empty_after} 条未获得译文。"
    if invalid:
        result_message += f"{invalid} 条译文校验未通过，已保留待复核。"
    log(result_message)
    local_qwen.emit(
        "done",
        "inject",
        done=filled,
        total=len(extracted_keys),
        empty=empty_after,
        image_pages=getattr(texture_receipt, "updated", 0),
        output=str(dest),
        outcome="writeback_complete",
        message=result_message,
    )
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
