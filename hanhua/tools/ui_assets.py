"""Read-only inventory for RPG Maker MV/MZ image assets.

The caller supplies the existing hanhua/tools directory on ``sys.path`` so
``game_texture_local`` remains the one authority for RPG Maker image decoding.
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from pathlib import Path

from game_texture_local import TextureApplyError, decode_image, encryption_key

Asset = tuple[str, bytes | None, str | None]
_GAME_SUFFIXES = {".png", ".png_", ".rpgmvp"}
_SYSTEM_IMAGES = {
    "battleback1Name": "battlebacks1",
    "battleback2Name": "battlebacks2",
    "battlerName": "enemies",
    "title1Name": "titles1",
    "title2Name": "titles2",
}
_VEHICLES = ("airship", "boat", "ship")
_SHEETS = frozenset(
    {
        "animations",
        "battlebacks1",
        "battlebacks2",
        "characters",
        "enemies",
        "faces",
        "parallaxes",
        "sv_actors",
        "sv_enemies",
        "tilesets",
    }
)


def _game_layout(source: Path) -> tuple[Path, Path] | None:
    """Return (img, data), accepting a game root or its img directory."""
    source = source.resolve()
    if source.name.lower() == "img":
        parent = source.parent
        data = parent / "data"
        if (data / "System.json").is_file():
            return source, data
        if parent.name.lower() == "www" and (parent / "data" / "System.json").is_file():
            return source, parent / "data"
    for img, data in (
        (source / "www" / "img", source / "www" / "data"),
        (source / "img", source / "data"),
    ):
        if img.is_dir() and (data / "System.json").is_file():
            return img, data
    return None


def _asset_path(img_root: Path, folder: str, stem: str) -> Path | None:
    """Resolve only the documented RPG Maker image filename variants."""
    if not stem or Path(stem).name != stem:
        return None
    for suffix in (".png", ".png_", ".rpgmvp"):
        candidate = img_root / folder / f"{stem}{suffix}"
        if candidate.is_file():
            return candidate
    return None


def _walk_commands(value: object) -> Iterator[dict]:
    if isinstance(value, dict):
        if value.get("code") == 231 and isinstance(value.get("parameters"), list):
            yield value
        for child in value.values():
            yield from _walk_commands(child)
    elif isinstance(value, list):
        for child in value:
            yield from _walk_commands(child)


def _event_paths(img_root: Path, data_root: Path) -> tuple[set[Path], list[str]]:
    """Collect exact Show Picture and System.json image references."""
    paths: set[Path] = set()
    errors: list[str] = []
    for data_file in sorted(data_root.glob("*.json"), key=lambda p: p.name.casefold()):
        try:
            data = json.loads(data_file.read_text(encoding="utf-8-sig"))
        except (OSError, UnicodeError, json.JSONDecodeError) as exc:
            errors.append(f"{data_file.name}: {exc}")
            continue
        for command in _walk_commands(data):
            params = command["parameters"]
            # RPG Maker's documented Show Picture layout puts the filename at
            # parameter 1.  Do not hunt arbitrary matching strings elsewhere.
            if len(params) > 1 and isinstance(params[1], str):
                found = _asset_path(img_root, "pictures", params[1])
                if found is not None:
                    paths.add(found)
    system_path = data_root / "System.json"
    try:
        system = json.loads(system_path.read_text(encoding="utf-8-sig"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        errors.append(f"System.json: {exc}")
        return paths, errors
    if isinstance(system, dict):
        for field, folder in _SYSTEM_IMAGES.items():
            value = system.get(field)
            if isinstance(value, str):
                found = _asset_path(img_root, folder, value)
                if found is not None:
                    paths.add(found)
        for vehicle in _VEHICLES:
            value = system.get(vehicle)
            if isinstance(value, dict) and isinstance(value.get("characterName"), str):
                found = _asset_path(img_root, "characters", value["characterName"])
                if found is not None:
                    paths.add(found)
    return paths, errors


def _decode(path: Path, relative: str, key: bytes | None) -> Asset:
    try:
        data, _encrypted = decode_image(path, key)
        return relative, data, None
    except (OSError, TextureApplyError) as exc:
        return relative, None, str(exc)


def iter_assets(source: Path, scope: str = "all") -> Iterator[Asset]:
    """Yield ``(relative_path, decoded_png_bytes, error)`` in stable order.

    ``source`` is either an RPG Maker MV/MZ root (including MV's ``www/img``)
    or a normal folder of PNG files.  ``events`` is only meaningful for a
    recognized game and follows actual event command 231/System fields.
    """
    if scope not in {"all", "events", "ui"}:
        raise ValueError("scope must be 'all', 'ui' or 'events'")
    source = Path(source)
    if not source.is_dir():
        raise ValueError(f"source is not a directory: {source}")
    layout = _game_layout(source)
    if layout is None:
        if scope != "all":
            raise ValueError(
                f"{scope} scope requires an RPG Maker MV/MZ game directory"
            )
        for path in sorted(
            source.rglob("*.png"),
            key=lambda p: p.relative_to(source).as_posix().casefold(),
        ):
            yield _decode(path, path.relative_to(source).as_posix(), None)
        return

    img_root, data_root = layout
    data_errors: list[str] = []
    if scope == "events":
        paths, data_errors = _event_paths(img_root, data_root)
    else:
        paths = {
            path
            for path in img_root.rglob("*")
            if path.is_file()
            and path.suffix.lower() in _GAME_SUFFIXES
            and (
                scope != "ui"
                or path.relative_to(img_root).parts[0].casefold() not in _SHEETS
            )
            and path.resolve().is_relative_to(img_root.resolve())
        }
    # A broken data JSON is metadata failure, not an image; expose it as a
    # per-entry diagnostic without inventing an asset path.
    for error in data_errors:
        yield "", None, error
    key: bytes | None = None
    for path in sorted(
        paths, key=lambda p: p.relative_to(img_root).as_posix().casefold()
    ):
        if path.suffix.lower() in {".png_", ".rpgmvp"} and key is None:
            try:
                key = encryption_key(data_root)
            except (OSError, TextureApplyError) as exc:
                yield path.relative_to(img_root).as_posix(), None, str(exc)
                continue
        yield _decode(path, path.relative_to(img_root).as_posix(), key)
