"""Private, recoverable writes in RPG Maker copies whose media directories may be junctions."""
from __future__ import annotations

import errno
import hashlib
import json
import os
import shutil
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path


SWAP = ".localai-texture-swap-v1"


def linked(path: Path) -> bool:
    return path.is_symlink() or getattr(os.path, "isjunction", lambda _: False)(path)


def _child(root: Path, relative: str) -> Path:
    path = Path(relative)
    if path.anchor or ".." in path.parts or not path.parts:
        raise ValueError("贴图路径超出副本")
    return root / path


def _remove_link(path: Path) -> None:
    if path.is_symlink():
        path.unlink()
    elif linked(path):
        path.rmdir()
    else:
        raise RuntimeError(f"目录状态有变，保留现场：{path}")


def _finish_swap(root: Path) -> None:
    swap = root / SWAP
    if not swap.exists():
        return
    if linked(swap) or not (swap / "target.json").is_file():
        raise RuntimeError(f"无法确认贴图恢复记录：{swap}")
    if set(item.name for item in swap.iterdir()) - {"target.json", "branch", "original-link"}:
        raise RuntimeError(f"贴图恢复目录存在未知文件：{swap}")
    relative = json.loads((swap / "target.json").read_text(encoding="utf-8"))
    target = _child(root, relative)
    if not target.parent.resolve().is_relative_to(root):
        raise RuntimeError("贴图恢复目标的上级目录已移动")
    previous = swap / "original-link"
    if os.path.lexists(previous):
        if not linked(previous):
            raise RuntimeError("贴图恢复记录与原联接不符")
        if os.path.lexists(target):
            if linked(target) or not target.is_dir():
                raise RuntimeError("贴图恢复目标已由其他文件占用")
            _remove_link(previous)
        else:
            previous.rename(target)
    # Only this tool creates this private transaction layout. rmtree on
    # Python 3.8+ unlinks a directory junction without traversing its target.
    shutil.rmtree(swap)


@contextmanager
def texture_access(game_root: Path, *, inspect_only: bool = False):
    root = Path(game_root).resolve()
    identity = hashlib.sha256(os.fsencode(os.path.normcase(str(root)))).hexdigest()
    locks = Path(tempfile.gettempdir()) / "localai-texture-locks"
    locks.mkdir(exist_ok=True)
    with (locks / identity).open("a+b") as lock:
        if os.name == "nt":
            import msvcrt
            # Windows can lock byte zero even before the file has content.
            # Seeding it first could write into the other job's locked range.
            lock.seek(0)
            while True:
                try:
                    msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
                    break
                except OSError as exc:
                    if exc.errno != errno.EACCES:
                        raise
                    time.sleep(.1)
        else:
            import fcntl
            fcntl.flock(lock, fcntl.LOCK_EX)
        # Closing the file also releases the process lock after an exception.
        if inspect_only and (root / SWAP).exists():
            raise RuntimeError("该副本上次写回中断，重新开始汉化可恢复")
        if not inspect_only:
            _finish_swap(root)
        yield


def _link_dir(source: Path, target: Path) -> None:
    if os.name == "nt":
        import _winapi
        _winapi.CreateJunction(str(source.resolve()), str(target))
    else:
        target.symlink_to(source.resolve(), target_is_directory=True)


def _prepare_branch(source: Path, branch: Path, parts: tuple[str, ...]) -> None:
    branch.mkdir()
    next_dir = parts[0] if len(parts) > 1 else None
    for child in source.iterdir():
        dest = branch / child.name
        if next_dir and os.path.normcase(child.name) == os.path.normcase(next_dir):
            _prepare_branch(child.resolve(), dest, parts[1:])
        elif child.is_dir():
            _link_dir(child, dest)
        else:
            shutil.copy2(child, dest, follow_symlinks=False)


def _detach(root: Path, link: Path, target: Path) -> None:
    swap = root / SWAP
    # Publish the journal before starting the potentially large copy. After a
    # killed process, a retry can clean a partially prepared branch safely.
    with tempfile.TemporaryDirectory(prefix=".localai-texture-prepare-", dir=root) as temporary:
        prep = Path(temporary)
        (prep / "target.json").write_text(json.dumps(str(link.relative_to(root))), encoding="utf-8")
        prep.rename(swap)
    try:
        _prepare_branch(link.resolve(), swap / "branch", target.relative_to(link).parts)
        link.rename(swap / "original-link")
        (swap / "branch").rename(link)
    finally:
        _finish_swap(root)


def replace_texture_bytes(game_root: Path, target: Path, expected: bytes, replacement: bytes) -> None:
    """Caller holds texture_access for this game across matching and writing."""
    root = Path(game_root).resolve()
    path = _child(root, str(target.relative_to(root)))
    for parent in reversed(path.parents):
        if parent.is_relative_to(root) and parent != root and linked(parent):
            _detach(root, parent, path)
            break
    if not path.parent.resolve().is_relative_to(root):
        raise RuntimeError(f"贴图写入目标仍指向副本之外：{path}")
    if path.read_bytes() != expected:
        raise RuntimeError(f"贴图在识别后发生变化，保留现有文件：{path.name}")
    # Replacing the name also detaches a hard link or a file-level symlink.
    with tempfile.NamedTemporaryFile(dir=path.parent, prefix=".localai-texture-", delete=False) as stream:
        temporary = Path(stream.name)
        try:
            stream.write(replacement)
            stream.flush()
            os.fsync(stream.fileno())
        except BaseException:
            stream.close()
            temporary.unlink(missing_ok=True)
            raise
    try:
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)
