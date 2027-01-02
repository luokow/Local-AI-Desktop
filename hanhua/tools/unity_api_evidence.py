"""Evidence for a Unity dictionary key; no game files are modified."""
import hashlib
from pathlib import Path
from functools import lru_cache


@lru_cache(maxsize=8)
def _sha_cached(path: Path, size: int, modified: int):
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        while block := stream.read(1024 * 1024):
            digest.update(block)
    return digest.hexdigest()


def _sha(path: Path):
    stat = path.stat()
    return _sha_cached(path, stat.st_size, stat.st_mtime_ns)


def capture_many(root: Path, sources):
    import unity_xuat
    root = Path(root).resolve()
    exe = unity_xuat.find_game_exe(root)
    if exe is None or exe.is_symlink() or not exe.resolve().is_relative_to(root):
        return {}
    stems = {p.name[:-5] for p in root.glob("*_Data") if p.is_dir()}
    matching = [p for p in root.glob("*.exe") if p.stem in stems]
    if len(matching) != 1 or matching[0] != exe:
        return {}
    folder = unity_xuat.text_dir(root)
    wanted = set(sources)
    locations = {source: [] for source in wanted}
    for path in unity_xuat.dictionary_paths(folder):
        if path.is_symlink() or not path.resolve().is_relative_to(folder.resolve()):
            return {}
        mapping = unity_xuat.parse_xuat(path)
        for index, source in enumerate(mapping):
            if source in wanted:
                locations[source].append(dict(file=path.name, index=index))
    common = dict(root=hashlib.sha256(str(root).casefold().encode("utf-8")).hexdigest(),
                  executable=exe.name, executable_sha256=_sha(exe))
    return {source: dict(common, location=rows[0]) for source, rows in locations.items() if len(rows) == 1}


def capture(root: Path, source: str):
    return capture_many(root, [source]).get(source)
