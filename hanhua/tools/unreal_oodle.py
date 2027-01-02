"""Resolve Unreal readers without giving a selected data pack executable search priority."""
from __future__ import annotations

import hashlib
import os
import re
import shutil
import stat
import subprocess
import tempfile
from pathlib import Path
from typing import Iterator

# repak 0.2.3 and retoc 0.1.5 embed this name followed by the same SHA-256.
# Bound reads to the size of the matching Windows redistributable.
_DLL = "oo2core_9_win64.dll"
_DLL_SHA256 = "6f5d41a7892ea6b2db420f2458dad2f84a63901c9a93ce9497337b16c195f457"
_DLL_SIZE = 637952


def _check_directory(path: Path) -> None:
    # Check from the root down, before opening files or creating children.
    if not path.is_absolute() or ".." in path.parts or path.drive.startswith("\\\\"):
        raise ValueError(f"Unreal 读取器需要本地绝对路径：{path}")
    for part in (*reversed(path.parents), path):
        try:
            info = part.lstat()
        except FileNotFoundError:
            break
        if not stat.S_ISDIR(info.st_mode) or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
            raise ValueError(f"Unreal 读取器目录不是独立目录：{part}")


def _read(path: Path, limit: int | None = None) -> bytes | None:
    try:
        info = path.lstat()
    except FileNotFoundError:
        return None
    if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1
            or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT):
        raise ValueError(f"Unreal 读取器文件不是独立文件：{path}")
    if limit is not None and info.st_size > limit:
        return None
    with path.open("rb") as stream:
        return stream.read() if limit is None else stream.read(limit + 1)


def _decoder(path: Path) -> bytes | None:
    data = _read(path, _DLL_SIZE)
    return data if data and hashlib.sha256(data).hexdigest() == _DLL_SHA256 else None


def _sources(here: Path, pack: Path, name: str, folder: Path) -> Iterator[Path]:
    # These are decoder sources only. Never run an executable from a peer
    # cache, even when the previous release has the same decoder pin.
    bases = (pack / "tools", here) if pack.is_absolute() else (here,)
    for base in bases:
        for tool in (name, "retoc" if name == "repak" else "repak"):
            yield base / "vendor" / tool
    if folder.parent.is_dir():
        for prior in folder.parent.iterdir():
            if prior != folder and re.fullmatch(r"(repak|retoc)-[0-9a-f]{64}", prior.name):
                yield prior


def _stage(path: Path, data: bytes) -> None:
    def matches() -> bool:
        return _read(path, len(data)) == data

    if matches():
        return
    # Concurrent FText extraction can start several repak processes at once.
    # Publish complete files only and leave other processes' readers intact.
    with tempfile.TemporaryDirectory(dir=path.parent.parent) as tmp:
        staged = Path(tmp) / path.name
        staged.write_bytes(data)
        try:
            staged.replace(path)
        except OSError:
            if not matches():
                raise
    if not matches():
        raise ValueError(f"Unreal 读取器缓存校验失败：{path.name}")


def reader(script: str, name: str, missing: str) -> Path:
    here = Path(script).absolute().parent
    pack = os.environ.get("HANHUA_PACK_ROOT", "").strip()
    installed = here.parent.name.lower() == "hanhua" and here.parent.parent.name.lower() == "resources"
    if not pack and not installed:
        # Standalone tools retain the historical local and PATH fallbacks.
        here = here.resolve()
        for base in (here / "vendor" / name, here):
            for filename in (name + ".exe", name):
                if (base / filename).is_file():
                    return base / filename
        found = shutil.which(name)
        if found:
            return Path(found)
        raise ValueError(missing)

    vendor = here / "vendor" / name
    source = vendor / (name + ".exe")
    _check_directory(vendor)
    data = _read(source)
    if not data:
        raise ValueError(missing)
    local = Path(os.environ.get("LOCALAPPDATA", ""))
    if not local.is_absolute():
        raise ValueError("找不到 Unreal 读取器的用户缓存目录。")
    # The selected pack and work directory can contain arbitrary third-party
    # code. Keep the executable cache separate from both and from Resources.
    folder = local / "Local AI/Cache/Unreal" / (name + "-" + hashlib.sha256(data).hexdigest())
    _check_directory(folder)
    app = here.parents[2] if installed else here.parent
    if folder.resolve().is_relative_to(app.resolve()):
        raise ValueError("Unreal 读取器缓存不能位于程序目录内。")
    decoder = _decoder(folder / _DLL)
    unverified = (folder / _DLL).exists() and decoder is None
    if decoder is None:
        for old in _sources(here, Path(pack), name, folder):
            try:
                _check_directory(old)
                decoder = _decoder(old / _DLL)
                unverified |= decoder is None and (old / _DLL).exists()
            except (OSError, ValueError):
                continue
            if decoder:
                break
    if decoder is None and unverified:
        folder = folder.with_name(folder.name + "-plain")
        _check_directory(folder)
    folder.mkdir(parents=True, exist_ok=True)
    exe = folder / source.name
    if any(item.name not in {source.name, _DLL} for item in folder.iterdir()):
        raise ValueError(f"Unreal 读取器缓存含有未知文件：{folder}")
    if decoder is not None:
        _stage(folder / _DLL, decoder)
    elif unverified:
        # Keep questionable files away from both readers. With no prior DLL,
        # leave the path free for their normal on-demand, digest-checked fetch.
        guard = folder / _DLL
        _check_directory(guard)
        guard.mkdir(exist_ok=True)
    _stage(exe, data)
    return exe


def run(exe: Path, args: tuple[str, ...], cwd: Path, timeout: int, failure: str) -> bytes:
    done = subprocess.run([str(exe), *args], cwd=cwd, capture_output=True, timeout=timeout)
    if done.returncode:
        detail = done.stderr.decode("utf-8", "replace").strip() or done.stdout.decode("utf-8", "replace").strip()
        oodle = _DLL in detail.lower() or re.search(r"\boodle(?:\b|_loader|lz_)", detail, re.I)
        if oodle and not (exe.parent / _DLL).is_file():
            detail = (f"找不到通过校验的 Oodle 解码库 {_DLL}。"
                      f"请检查原工具包的 tools/vendor/repak 或 tools/vendor/retoc 目录。{detail}")
        raise ValueError(failure + detail)
    return done.stdout
