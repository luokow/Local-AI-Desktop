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
sys.path.insert(0, str(TOOLS))

import local_qwen  # noqa: E402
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


def translate_one(src_arg: Path, *, dry_run: bool, engine: str = "mt") -> int:
    src_arg = src_arg.expanduser()
    if not src_arg.exists():
        log(f"找不到路径: {src_arg}")
        return 1

    other = detect_other_engine(src_arg if src_arg.is_dir() else src_arg.parent)
    root = find_game_root(src_arg)
    if root is None:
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
        items, _locations = rm_embed.extract_game(extract_data, require_kana=require_kana)
        log(f"预检：能抽出 {len(items)} 句日文。没有改任何文件。")
        return 0

    local_qwen.emit("phase", "copy", message="正在复制游戏")
    copy_game(root, dest)
    strip_mtool(dest)
    dest_data = rm_embed.find_data_dir(dest)
    if dest_data is None:
        log("复制之后找不到 data，停。")
        return 1

    work.mkdir(parents=True, exist_ok=True)
    (work / "source.txt").write_text(str(owner), encoding="utf-8")
    if dest.resolve() != extract_root.resolve():
        (dest / "来源.txt").write_text(str(extract_root), encoding="utf-8")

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
    actors = dest_data / "Actors.json"
    if actors.exists():
        shutil.copy2(actors, work / "Actors.json")
    log(f"抽出 {len(extracted_keys)} 句。")

    empty = sum(1 for k in extracted_keys if not items.get(k) or items[k] == k)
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
        translate_direct.translate_mapping(
            items, trans_path, engine=engine, eligible_keys=extracted_keys
        )

    log("正在写回游戏文件…")
    local_qwen.emit("phase", "inject", message="正在写回游戏文件")
    trans = json.loads(trans_path.read_text(encoding="utf-8-sig"))
    writeback = rm_embed.inject_game(dest_data, trans, return_receipt=True)
    empty_after = sum(1 for key in extracted_keys if not trans.get(key))
    unchanged = sum(1 for key in extracted_keys if trans.get(key) == key)
    filled = len(writeback.keys)
    written_locations = writeback.locations
    write_open_bat(dest)
    result_message = f"已写入 {filled} 条译文，覆盖游戏中 {written_locations} 处。"
    if unchanged:
        result_message += f"{unchanged} 条与原文相同。"
    if empty_after:
        result_message += f"{empty_after} 条未获得译文。"
    log(result_message)
    local_qwen.emit(
        "done",
        "inject",
        done=filled,
        total=len(extracted_keys),
        empty=empty_after,
        output=str(dest),
        outcome="writeback_complete",
        message=result_message,
    )
    log("")
    log("可以玩了。打开：")
    log(str(dest / "点我打开中文版.bat"))
    return 0


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    dry_run = False
    engine = "mt"
    argv, jsonl = local_qwen.take_flag(argv, "--progress-jsonl")
    local_qwen.enable_progress(jsonl)
    if "--dry-run" in argv:
        dry_run = True
        argv = [a for a in argv if a != "--dry-run"]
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
            one_rc = translate_one(Path(raw), dry_run=dry_run, engine=engine)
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
