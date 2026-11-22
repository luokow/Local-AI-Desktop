"""Conservative native Unity font-source patching.

Only an embedded legacy ``Font.m_FontData`` proven to be the source of a TMP
font asset can be extended.  Existing glyph IDs, cmap entries, metrics and
outlines remain intact.  The caller supplies an isolated game copy and a
pre-existing backup directory.  Cross-file links and unknown TMP layouts are
reported unsupported.
"""
from __future__ import annotations

import hashlib
import gc
import json
import os
import shutil
import struct
import tempfile
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Iterable


class NativeFontError(RuntimeError):
    pass


@dataclass(frozen=True)
class FontSourceLink:
    tmp_font_asset_id: int
    tmp_font_asset_name: str
    source_font_id: int
    source_font_name: str
    source_font_sha256: str
    verification: str


@dataclass(frozen=True)
class NativeFontPatchResult:
    asset: str
    backup: str
    source_font_ids: tuple[int, ...]
    tmp_font_asset_ids: tuple[int, ...]
    original_sha256: str
    output_sha256: str
    donor_sha256: str


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _already_covered(asset_path: Path, tmp_font_asset_ids: Iterable[int], original: bytes, donor: bytes) -> NativeFontPatchResult:
    """Return a true no-op result without creating files or touching mtimes."""
    digest = _sha256(original)
    return NativeFontPatchResult(str(asset_path), "", (), tuple(int(value) for value in tmp_font_asset_ids), digest, digest, _sha256(donor))


def _write_recovery_manifest(backup_dir: Path, asset_path: Path, result: NativeFontPatchResult, appended_by_source: dict[int, tuple[str, ...]]) -> None:
    """Durably publish the expected input/output SHA pair before asset replace."""
    manifest = backup_dir / f"{asset_path.name}.{result.original_sha256[:16]}.font-patch.json"
    payload = json.dumps({**asdict(result), "appended_characters": {str(key): "".join(value) for key, value in appended_by_source.items()}}, ensure_ascii=False, indent=2).encode("utf-8")
    fd, temporary = tempfile.mkstemp(prefix=f"{manifest.name}.", suffix=".tmp", dir=backup_dir)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(payload)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, manifest)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def _normal_name(value: str) -> str:
    value = " ".join(str(value or "").replace("_", " ").split()).casefold()
    for suffix in (" sdf", " font asset", " atlas"):
        if value.endswith(suffix):
            value = value[: -len(suffix)]
    return value


def _pptr(value: Any) -> tuple[int, int] | None:
    if isinstance(value, dict):
        file_id, path_id = value.get("m_FileID"), value.get("m_PathID")
    else:
        file_id, path_id = getattr(value, "m_FileID", None), getattr(value, "m_PathID", None)
    try:
        return int(file_id), int(path_id)
    except (TypeError, ValueError):
        return None


def _typed_tmp_font(obj: Any) -> tuple[str, int] | None:
    """Require a decoded, empty dynamic TMP source pointer.

    A nonempty dynamic atlas already contains glyph rectangles made from its
    original font.  Replacing its source file would leave those persisted atlas
    indices pointing at different artwork, so it is intentionally rejected.
    """
    if getattr(getattr(obj, "type", None), "name", None) != "MonoBehaviour":
        return None
    try:
        tree = obj.read_typetree()
    except Exception:
        return None
    if not isinstance(tree, dict) or "m_AtlasPopulationMode" not in tree:
        return None
    try:
        dynamic = int(tree["m_AtlasPopulationMode"]) == 1
    except (TypeError, ValueError):
        dynamic = str(tree["m_AtlasPopulationMode"]).casefold() == "dynamic"
    source = _pptr(tree.get("m_SourceFontFile"))
    characters, glyphs = tree.get("m_CharacterTable"), tree.get("m_GlyphTable")
    if not dynamic or source is None or source[0] != 0 or source[1] == 0:
        return None
    if not isinstance(characters, list) or not isinstance(glyphs, list) or characters or glyphs:
        return None
    return str(tree.get("m_Name") or ""), source[1]


def _read_serialized_string(raw: bytes, offset: int) -> tuple[str, int] | None:
    try:
        length = struct.unpack_from("<I", raw, offset)[0]
        end = offset + 4 + length
        if length > 512 or end > len(raw):
            return None
        return raw[offset + 4:end].decode("utf-8"), (end + 3) & ~3
    except (UnicodeDecodeError, struct.error):
        return None


def _tmp11_source_font(obj: Any, font_trees: dict[int, dict[str, Any]]) -> tuple[str, int] | None:
    """Recognize the narrow TMP 1.1 build layout used by older IL2CPP games.

    The fixed MonoBehaviour header is verified by two serialized strings, the
    script class and the 1.1.0 version marker.  A matching source Font PPtr is
    accepted only in the first 2 KiB before glyph tables, so font index values
    later in the asset cannot impersonate a source reference.
    """
    try:
        header = obj.parse_monobehaviour_head()
        script = header.m_Script.read()
        if (script.m_Namespace, script.m_ClassName) != ("TMPro", "TMP_FontAsset"):
            return None
        raw = obj.get_raw_data()
        name = _read_serialized_string(raw, 28)
        if name is None or name[0] != str(header.m_Name or ""):
            return None
        version = _read_serialized_string(raw, name[1])
        if version is None or version[0] != "1.1.0":
            return None
    except Exception:
        return None
    candidates = []
    for font_id, tree in font_trees.items():
        if _normal_name(str(tree.get("m_Name"))) != _normal_name(name[0]):
            continue
        needle = struct.pack("<iq", 0, font_id)
        positions = [at for at in range(version[1], min(len(raw) - len(needle) + 1, 2048), 4) if raw[at:at + len(needle)] == needle]
        if len(positions) == 1:
            candidates.append(font_id)
    return (name[0], candidates[0]) if len(candidates) == 1 else None


def _font_tree(obj: Any) -> dict[str, Any] | None:
    if getattr(getattr(obj, "type", None), "name", None) != "Font":
        return None
    try:
        tree = obj.read_typetree()
    except Exception:
        return None
    data = tree.get("m_FontData") if isinstance(tree, dict) else None
    if isinstance(data, (bytes, bytearray)):
        return tree
    # UnityPy decodes byte arrays as a Python list for some serialized formats.
    if isinstance(data, list) and all(isinstance(value, int) and 0 <= value <= 255 for value in data):
        tree["m_FontData"] = bytes(data)
        return tree
    return None


def _cmap_glyph(ttf: bytes, codepoint: int) -> int:
    """Small SFNT cmap reader for Unicode format 4 and 12 subtables."""
    try:
        num_tables = struct.unpack_from(">H", ttf, 4)[0]
        tables: dict[bytes, tuple[int, int]] = {}
        for index in range(num_tables):
            tag, _checksum, offset, length = struct.unpack_from(">4sIII", ttf, 12 + index * 16)
            if offset + length <= len(ttf):
                tables[tag] = (offset, length)
        cmap, cmap_size = tables[b"cmap"]
        sub_count = struct.unpack_from(">H", ttf, cmap + 2)[0]
        if cmap_size < 4:
            return 0
        subs = []
        for index in range(sub_count):
            platform, _encoding, offset = struct.unpack_from(">HHI", ttf, cmap + 4 + index * 8)
            at = cmap + offset
            fmt = struct.unpack_from(">H", ttf, at)[0]
            subs.append((0 if fmt == 12 and platform in (0, 3) else 1 if fmt == 4 else 2, fmt, at))
    except (KeyError, struct.error):
        return 0
    for _rank, fmt, at in sorted(subs):
        try:
            if fmt == 12:
                count = struct.unpack_from(">I", ttf, at + 12)[0]
                for index in range(count):
                    first, last, glyph = struct.unpack_from(">III", ttf, at + 16 + index * 12)
                    if first <= codepoint <= last:
                        return glyph + codepoint - first
            if fmt == 4 and codepoint <= 0xFFFF:
                count = struct.unpack_from(">H", ttf, at + 6)[0] // 2
                end = at + 14
                start = end + 2 * count + 2
                delta = start + 2 * count
                offset = delta + 2 * count
                for index in range(count):
                    last = struct.unpack_from(">H", ttf, end + 2 * index)[0]
                    first = struct.unpack_from(">H", ttf, start + 2 * index)[0]
                    if first <= codepoint <= last:
                        adjustment = struct.unpack_from(">h", ttf, delta + 2 * index)[0]
                        range_offset = struct.unpack_from(">H", ttf, offset + 2 * index)[0]
                        if not range_offset:
                            return (codepoint + adjustment) & 0xFFFF
                        glyph_at = offset + 2 * index + range_offset + 2 * (codepoint - first)
                        glyph = struct.unpack_from(">H", ttf, glyph_at)[0]
                        return (glyph + adjustment) & 0xFFFF if glyph else 0
        except struct.error:
            continue
    return 0


def missing_glyphs(ttf: bytes, text: str) -> tuple[str, ...]:
    return tuple(ch for ch in dict.fromkeys(text) if not ch.isspace() and not _cmap_glyph(ttf, ord(ch)))


def extend_truetype_font(source: bytes, donor: bytes, text: str) -> tuple[bytes, tuple[str, ...]]:
    """Append only missing BMP glyphs while preserving every source glyph ID.

    TMP's existing atlas continues to point at the same glyph IDs and outlines.
    New glyphs are appended at the end of the TrueType glyph order, with donor
    outlines scaled to the source units-per-em.  CFF and bitmap/color sources
    are rejected because this operation cannot preserve their structures.
    """
    try:
        from fontTools.pens.recordingPen import DecomposingRecordingPen
        from fontTools.pens.transformPen import TransformPen
        from fontTools.pens.ttGlyphPen import TTGlyphPen
        from fontTools.pens.t2CharStringPen import T2CharStringPen
        from fontTools.ttLib import TTFont
    except ImportError as error:  # pragma: no cover
        raise NativeFontError("fonttools is required for native dynamic font extension") from error
    from io import BytesIO
    try:
        target, donor_font = TTFont(BytesIO(source)), TTFont(BytesIO(donor))
        required = tuple(ch for ch in dict.fromkeys(text) if not ch.isspace())
        current, donor_cmap = target.getBestCmap(), donor_font.getBestCmap()
        missing = tuple(ch for ch in required if ord(ch) not in current)
        if not missing:
            return source, ()
        unavailable = tuple(ch for ch in missing if ord(ch) not in donor_cmap)
        if unavailable:
            raise NativeFontError(f"donor misses {''.join(unavailable)!r}")
        for font in (target, donor_font):
            if "hmtx" not in font or "head" not in font or "hhea" not in font:
                raise NativeFontError("font lacks horizontal metrics required for glyph extension")
        target_is_glyf = "glyf" in target
        target_is_cff = "CFF " in target
        if not target_is_glyf and not target_is_cff:
            raise NativeFontError("font has neither TrueType nor CFF outlines")
        original_order = list(target.getGlyphOrder())
        original_glyph_ids = {codepoint: target.getGlyphID(name) for codepoint, name in current.items()}
        target_names = set(original_order)
        target_upm = target["head"].unitsPerEm
        scale = target_upm / donor_font["head"].unitsPerEm
        donor_set = donor_font.getGlyphSet()
        for ch in missing:
            codepoint, donor_name = ord(ch), donor_cmap[ord(ch)]
            recording = DecomposingRecordingPen(donor_set)
            donor_set[donor_name].draw(recording)
            name = f"localai_u{codepoint:04x}"
            suffix = 1
            while name in target_names:
                suffix += 1
                name = f"localai_u{codepoint:04x}_{suffix}"
            advance, lsb = donor_font["hmtx"].metrics[donor_name]
            if target_is_glyf:
                pen = TTGlyphPen(None)
                recording.replay(TransformPen(pen, (scale, 0, 0, scale, 0, 0)))
                target["glyf"][name] = pen.glyph()
            else:
                pen = T2CharStringPen(round(advance * scale), None)
                recording.replay(TransformPen(pen, (scale, 0, 0, scale, 0, 0)))
                top_dict = target["CFF "].cff.topDictIndex[0]
                character_string = pen.getCharString(private=top_dict.Private, globalSubrs=target["CFF "].cff.GlobalSubrs)
                top_dict.CharStrings.charStringsIndex.append(character_string)
                top_dict.CharStrings.charStrings[name] = len(top_dict.CharStrings.charStringsIndex) - 1
                top_dict.charset.append(name)
            target["hmtx"].metrics[name] = (round(advance * scale), round(lsb * scale))
            original_order.append(name)
            target_names.add(name)
            for table in target["cmap"].tables:
                if table.isUnicode():
                    table.cmap[codepoint] = name
        target.setGlyphOrder(original_order)
        target["maxp"].numGlyphs = len(original_order)
        target["hhea"].numberOfHMetrics = len(original_order)
        stream = BytesIO()
        target.save(stream)
        output = stream.getvalue()
        check = TTFont(BytesIO(output))
        if check.getGlyphOrder()[:len(original_order) - len(missing)] != original_order[:len(original_order) - len(missing)]:
            raise NativeFontError("TrueType save renumbered existing glyphs")
        for codepoint, glyph_id in original_glyph_ids.items():
            name = check.getBestCmap().get(codepoint)
            if name is None or check.getGlyphID(name) != glyph_id:
                raise NativeFontError("TrueType save changed an existing cmap glyph index")
        if missing_glyphs(output, "".join(missing)):
            raise NativeFontError("extended TrueType does not expose all appended glyphs")
        return output, missing
    except NativeFontError:
        raise
    except Exception as error:
        raise NativeFontError(f"cannot preserve the embedded TrueType: {type(error).__name__}: {error}") from error


def _load(asset_path: Path):
    try:
        import UnityPy
    except ImportError as error:  # pragma: no cover
        raise NativeFontError("UnityPy is unavailable") from error
    return UnityPy, UnityPy.load(str(asset_path))


def _script_type(obj: Any) -> tuple[str, str] | None:
    try:
        header = obj.parse_monobehaviour_head()
        script = header.m_Script.read()
        return str(script.m_Namespace), str(script.m_ClassName)
    except Exception:
        return None


def discover_legacy_ui_font_ids(asset_path: Path) -> tuple[int, ...]:
    """Find unambiguous UnityEngine.UI.Text Font PPtrs without field offsets.

    The UGUI type tree is often stripped, therefore each candidate is verified
    by the component's script class and by exactly one same-file PPtr to a
    readable legacy Font object.  Controls with several font-like PPtrs are
    skipped instead of selecting an arbitrary material or fallback.
    """
    asset_path = Path(asset_path).resolve()
    _UnityPy, environment = _load(asset_path)
    objects = {obj.path_id: obj for obj in environment.objects}
    fonts = {path_id for path_id, obj in objects.items() if _font_tree(obj) is not None}
    found: set[int] = set()
    for obj in environment.objects:
        if _script_type(obj) != ("UnityEngine.UI", "Text"):
            continue
        raw = obj.get_raw_data()
        candidates = [font_id for font_id in fonts if raw.count(struct.pack("<iq", 0, font_id)) == 1]
        if len(candidates) == 1:
            found.add(candidates[0])
    return tuple(sorted(found))


def _apply_source_font_ids(asset_path: Path, source_ids: Iterable[int], text: str, donor_font: Path, backup_dir: Path) -> NativeFontPatchResult:
    """Shared mutation core for TMP and verified UGUI source fonts."""
    asset_path, backup_dir = Path(asset_path).resolve(), Path(backup_dir).resolve()
    if not backup_dir.is_dir():
        raise NativeFontError("backup_dir must already exist")
    donor = Path(donor_font).resolve().read_bytes()
    if missing_glyphs(donor, text):
        raise NativeFontError("Chinese donor misses requested glyphs")
    original = asset_path.read_bytes()
    _UnityPy, environment = _load_bytes(original)
    before = {obj.path_id: _sha256(obj.get_raw_data()) for obj in environment.objects}
    source_ids = tuple(sorted(set(int(value) for value in source_ids)))
    appended_by_source: dict[int, tuple[str, ...]] = {}
    for source_id in source_ids:
        obj = next((obj for obj in environment.objects if obj.path_id == source_id), None)
        tree = _font_tree(obj)
        if tree is None:
            raise NativeFontError(f"source Font {source_id} became unreadable")
        extended, appended = extend_truetype_font(bytes(tree["m_FontData"]), donor, text)
        if appended:
            tree["m_FontData"] = extended
            obj.save_typetree(tree)
        appended_by_source[source_id] = appended
    if not any(appended_by_source.values()):
        return _already_covered(asset_path, (), original, donor)
    saved = environment.file.save()
    del environment
    gc.collect()
    _u, restored_env = _load_bytes(saved)
    after = {obj.path_id: _sha256(obj.get_raw_data()) for obj in restored_env.objects}
    expected = tuple(source_id for source_id in source_ids if appended_by_source[source_id])
    changed = tuple(path_id for path_id in before if before[path_id] != after.get(path_id))
    if changed != expected:
        raise NativeFontError(f"serializer changed unexpected objects: {changed}")
    if any(missing_glyphs(bytes(_font_tree(next(obj for obj in restored_env.objects if obj.path_id == source_id))["m_FontData"]), text) for source_id in expected):
        raise NativeFontError("read-back source Font misses a requested glyph")
    backup = backup_dir / f"{asset_path.name}.{_sha256(original)[:16]}.bak"
    if not backup.exists():
        shutil.copy2(asset_path, backup)
    if backup.read_bytes() != original:
        raise NativeFontError("backup differs from the current isolated asset")
    result = NativeFontPatchResult(str(asset_path), str(backup), expected, (), _sha256(original), _sha256(saved), _sha256(donor))
    _write_recovery_manifest(backup_dir, asset_path, result, appended_by_source)
    fd, temporary = tempfile.mkstemp(prefix=f"{asset_path.name}.", suffix=".tmp", dir=asset_path.parent)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(saved)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, asset_path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)
    return result


def discover_font_sources(asset_path: Path, tmp_font_asset_ids: Iterable[int]) -> tuple[FontSourceLink, ...]:
    """Resolve requested dynamic TMP font IDs to same-file legacy Font sources.

    The TMP source PPtr and dynamic atlas mode must both come from a decoded
    type tree.  If a released IL2CPP build stripped it, this returns a precise
    refusal instead of treating an arbitrary byte pattern as an object link.
    """
    asset_path = Path(asset_path).resolve()
    if not asset_path.is_file():
        raise NativeFontError(f"asset does not exist: {asset_path}")
    _UnityPy, environment = _load(asset_path)
    objects = {obj.path_id: obj for obj in environment.objects}
    wanted = tuple(dict.fromkeys(int(value) for value in tmp_font_asset_ids))
    if not wanted:
        raise NativeFontError("no TMP font asset IDs were supplied")
    font_trees = {path_id: tree for path_id, obj in objects.items() if (tree := _font_tree(obj)) is not None}
    links: list[FontSourceLink] = []
    for tmp_id in wanted:
        typed = _typed_tmp_font(objects.get(tmp_id))
        verification = "typed-dynamic"
        if typed is None:
            typed = _tmp11_source_font(objects.get(tmp_id), font_trees)
            verification = "tmp-1.1-serialized-source"
        if typed is None:
            raise NativeFontError(f"TMP font {tmp_id} lacks a readable dynamic or verified TMP-1.1 source-font layout")
        tmp_name, font_id = typed
        if font_id not in font_trees:
            raise NativeFontError(f"TMP font {tmp_id} source Font {font_id} is not a readable same-file Font")
        if _normal_name(str(font_trees[font_id].get("m_Name"))) != _normal_name(tmp_name):
            raise NativeFontError(f"TMP font {tmp_id} source name does not match its Font asset")
        source = bytes(font_trees[font_id]["m_FontData"])
        if not source or not _cmap_glyph(source, ord("A")):
            raise NativeFontError(f"source Font {font_id} has no usable SFNT cmap")
        links.append(FontSourceLink(tmp_id, tmp_name, font_id, str(font_trees[font_id].get("m_Name")), _sha256(source), verification))
    return tuple(links)


def plan_font_patch(asset_path: Path, tmp_font_asset_ids: Iterable[int], text: str, donor_font: Path) -> dict[str, Any]:
    """Validate a native font patch without modifying an asset."""
    donor_font = Path(donor_font).resolve()
    if not donor_font.is_file():
        raise NativeFontError(f"Chinese font does not exist: {donor_font}")
    donor = donor_font.read_bytes()
    missing = missing_glyphs(donor, text)
    if missing:
        raise NativeFontError(f"Chinese font misses {''.join(missing)!r}")
    links = discover_font_sources(asset_path, tmp_font_asset_ids)
    return {"asset": str(Path(asset_path).resolve()), "tmp_font_asset_ids": [x.tmp_font_asset_id for x in links],
            "source_font_ids": sorted({x.source_font_id for x in links}), "links": [asdict(x) for x in links],
            "required_characters": "".join(dict.fromkeys(text)), "donor_font": str(donor_font),
            "donor_sha256": _sha256(donor)}


def _text_component_font(tree: dict[str, Any], translations: dict[str, str]) -> tuple[str, tuple[int, int]] | None:
    """Recognize a serialized TMP component whose stored text is being translated."""
    source = tree.get("m_text")
    if not isinstance(source, str) or source not in translations:
        return None
    pointer = _pptr(tree.get("m_fontAsset"))
    if pointer is None or pointer[1] == 0:
        return None
    return translations[source], pointer


def _external_asset(scene_path: Path, environment: Any, pointer: tuple[int, int]) -> Path | None:
    """Resolve a component PPtr without guessing filenames or accepting escapes."""
    file_id, _path_id = pointer
    if file_id == 0:
        return scene_path
    try:
        external = environment.file.externals[file_id - 1]
        name = Path(str(external.path)).name
    except (AttributeError, IndexError, TypeError):
        return None
    # Unity's external paths are relative to the Data folder.  A basename match
    # keeps this read-only discovery from following a crafted external path.
    candidates = [path for path in scene_path.parent.glob(name) if path.is_file()]
    return candidates[0].resolve() if len(candidates) == 1 else None


def _tmp_asset_name(obj: Any) -> str | None:
    if _script_type(obj) != ("TMPro", "TMP_FontAsset"):
        return None
    try:
        return str(obj.parse_monobehaviour_head().m_Name or "")
    except Exception:
        return None


def discover_scene_tmp_font_links(scene_path: Path) -> dict[Path, tuple[int, ...]]:
    """Trace TMP UI controls to their external FontAsset PPtrs without offsets.

    Each link requires a known TMP UI component script plus exactly one PPtr to
    a TMP_FontAsset in the referenced serialized file.  It supports the common
    case where all story is in ``level*`` while the actual fonts live in
    ``resources.assets`` or a shared-assets file.
    """
    scene_path = Path(scene_path).resolve()
    _UnityPy, environment = _load(scene_path)
    target_cache: dict[Path, set[int]] = {}
    links: dict[Path, set[int]] = {}
    for component in environment.objects:
        if _script_type(component) not in {("TMPro", "TextMeshProUGUI"), ("TMPro", "TextMeshPro")}:
            continue
        raw = component.get_raw_data()
        for file_id in range(0, len(getattr(environment.file, "externals", ())) + 1):
            asset = _external_asset(scene_path, environment, (file_id, 1))
            if asset is None:
                continue
            if asset not in target_cache:
                try:
                    _u, target = _load(asset)
                    target_cache[asset] = {obj.path_id for obj in target.objects if _tmp_asset_name(obj)}
                except Exception:
                    target_cache[asset] = set()
            candidates = [path_id for path_id in target_cache[asset] if raw.count(struct.pack("<iq", file_id, path_id)) == 1]
            if len(candidates) == 1:
                links.setdefault(asset, set()).add(candidates[0])
    return {asset: tuple(sorted(ids)) for asset, ids in links.items()}


def _font_scan_containers(game_root: Path, scene_containers: Iterable[Path]) -> tuple[Path, ...]:
    """Select only standard UI-bearing companion containers in the same Data dir."""
    selected: set[Path] = set()
    data_dirs: set[Path] = set()
    for value in scene_containers:
        path = Path(value)
        path = (game_root / path).resolve() if not path.is_absolute() else path.resolve()
        if path.is_file() and path.is_relative_to(game_root):
            selected.add(path)
            data_dirs.add(path.parent)
    for data_dir in data_dirs:
        resources = data_dir / "resources.assets"
        if resources.is_file():
            selected.add(resources)
        selected.update(path.resolve() for path in data_dir.glob("sharedassets*.assets") if path.is_file())
    return tuple(sorted(selected))


def plan_game_font_patch(game_root: Path, scene_containers: Iterable[Path], translations: dict[str, str], donor_font: Path) -> dict[str, Any]:
    """Discover safe native TMP font patches from scenes and translation pairs.

    This high-level API has no object-ID argument.  It returns an empty
    ``patches`` list with per-scene reasons for dynamic runtime text, stripped
    type trees, static atlases and unsupported external references.  The caller
    can use that report to retain the normal runtime fallback instead of
    silently changing a global shared font.
    """
    game_root = Path(game_root).resolve()
    if not game_root.is_dir():
        raise NativeFontError(f"game root does not exist: {game_root}")
    clean = {str(src): str(dst) for src, dst in translations.items() if src and dst}
    if not clean:
        raise NativeFontError("no translated source strings were supplied")
    resolved_scenes = []
    for value in scene_containers:
        path = Path(value)
        path = (game_root / path).resolve() if not path.is_absolute() else path.resolve()
        if path.is_file() and path.is_relative_to(game_root):
            resolved_scenes.append(path)
    if not resolved_scenes:
        raise NativeFontError("no scene containers under game_root were supplied")
    groups: dict[Path, dict[int, list[str]]] = {}
    skipped: list[dict[str, str]] = []
    for scene in resolved_scenes:
        try:
            _UnityPy, environment = _load(scene)
        except Exception as error:
            skipped.append({"scene": str(scene), "reason": f"load failed: {type(error).__name__}"})
            continue
        found = 0
        for obj in environment.objects:
            if getattr(getattr(obj, "type", None), "name", None) != "MonoBehaviour":
                continue
            try:
                tree = obj.read_typetree()
            except Exception:
                continue
            if not isinstance(tree, dict):
                continue
            hit = _text_component_font(tree, clean)
            if hit is None:
                continue
            translated, pointer = hit
            asset = _external_asset(scene, environment, pointer)
            if asset is None:
                skipped.append({"scene": str(scene), "reason": f"TMP object {obj.path_id} has unsupported font external"})
                continue
            groups.setdefault(asset, {}).setdefault(pointer[1], []).append(translated)
            found += 1
        if found == 0:
            skipped.append({"scene": str(scene), "reason": "no readable stored TMP text matched translation sources"})
    patches = []
    for asset, fonts in groups.items():
        ids = sorted(fonts)
        text = "".join(part for values in fonts.values() for part in values)
        try:
            patches.append(plan_font_patch(asset, ids, text, donor_font))
        except NativeFontError as error:
            skipped.append({"scene": str(asset), "reason": str(error)})
    return {"game_root": str(game_root), "patches": patches, "skipped": skipped,
            "matched_translations": sum(len(values) for fonts in groups.values() for values in fonts.values())}


def _default_chinese_font() -> Path:
    windir = Path(os.environ.get("WINDIR") or r"C:\Windows")
    font = windir / "Fonts" / "NotoSansSC-VF.ttf"
    if not font.is_file():
        raise NativeFontError("NotoSansSC-VF.ttf is not installed; native font extension was not attempted")
    return font


def prepare_game_fonts(game_root: Path, scene_containers: Iterable[Path], translations: dict[str, str]) -> dict[str, Any]:
    """Plan and apply all automatically proven native font extensions.

    This is the one-click entry point.  It uses the locally installed Noto Sans
    SC, preserves existing source glyph IDs, writes a per-asset backup under
    the selected game root, and remains idempotent when all requested glyphs
    already exist.  It intentionally returns a readable skipped list for
    runtime-only controls, static/custom TMP layouts, and absent fonts.
    """
    game_root = Path(game_root).resolve()
    donor = _default_chinese_font()
    scene_containers = tuple(scene_containers)
    scan_containers = _font_scan_containers(game_root, scene_containers)
    plan = plan_game_font_patch(game_root, scene_containers, translations, donor)
    backup_dir = game_root / ".localai-native-font-backup"
    results = []
    if plan["patches"]:
        backup_dir.mkdir(parents=True, exist_ok=True)
    for patch in plan["patches"]:
        try:
            result = apply_font_patch(Path(patch["asset"]), patch["tmp_font_asset_ids"], patch["required_characters"], donor, backup_dir)
            results.append({**asdict(result), "status": "applied" if result.source_font_ids else "already-covered"})
        except NativeFontError as error:
            plan["skipped"].append({"scene": patch["asset"], "reason": str(error)})
    # A text component's source sentence is often set at runtime, so it cannot
    # be paired with a translation string from its serialized m_Text field.
    # Its TMP FontAsset PPtr is still an objective link.  Follow that link into
    # resources/sharedassets and extend only the actually referenced source.
    tmp_links: dict[Path, set[int]] = {}
    for scene in scene_containers:
        path = Path(scene)
        path = (game_root / path).resolve() if not path.is_absolute() else path.resolve()
        if not path.is_file() or not path.is_relative_to(game_root):
            continue
        try:
            for asset, ids in discover_scene_tmp_font_links(path).items():
                tmp_links.setdefault(asset, set()).update(ids)
        except NativeFontError as error:
            plan["skipped"].append({"scene": str(path), "reason": f"TMP control discovery: {error}"})
    all_translated_text = "".join(str(value) for value in translations.values() if value)
    for asset, ids in sorted(tmp_links.items(), key=lambda item: str(item[0])):
        try:
            backup_dir.mkdir(parents=True, exist_ok=True)
            result = apply_font_patch(asset, sorted(ids), all_translated_text, donor, backup_dir)
            results.append({**asdict(result), "status": "tmp-link-applied" if result.source_font_ids else "tmp-link-already-covered"})
        except NativeFontError as error:
            plan["skipped"].append({"scene": str(asset), "reason": f"TMP control link: {error}"})
    legacy_seen: set[Path] = set()
    legacy_text = all_translated_text
    for asset in scan_containers:
        if asset in legacy_seen:
            continue
        legacy_seen.add(asset)
        try:
            font_ids = discover_legacy_ui_font_ids(asset)
            if not font_ids:
                continue
            backup_dir.mkdir(parents=True, exist_ok=True)
            result = apply_legacy_ui_font_patch(asset, font_ids, legacy_text, donor, backup_dir)
            results.append({**asdict(result), "status": "legacy-applied" if result.source_font_ids else "legacy-already-covered"})
        except NativeFontError as error:
            plan["skipped"].append({"scene": str(asset), "reason": f"legacy UI.Text: {error}"})
    return {"donor_font": str(donor), "plan": plan, "results": results,
            "applied_source_font_count": sum(len(item["source_font_ids"]) for item in results),
            "remaining_control_count": len(plan["skipped"])}


def apply_font_patch(asset_path: Path, tmp_font_asset_ids: Iterable[int], text: str, donor_font: Path, backup_dir: Path) -> NativeFontPatchResult:
    """Write an isolated asset only after object-level read-back succeeds."""
    asset_path = Path(asset_path).resolve()
    backup_dir = Path(backup_dir).resolve()
    if not backup_dir.is_dir():
        raise NativeFontError("backup_dir must already exist")
    plan = plan_font_patch(asset_path, tmp_font_asset_ids, text, donor_font)
    gc.collect()
    donor = Path(plan["donor_font"]).read_bytes()
    original = asset_path.read_bytes()
    _UnityPy, environment = _load_bytes(original)
    before = {obj.path_id: _sha256(obj.get_raw_data()) for obj in environment.objects}
    source_ids = tuple(plan["source_font_ids"])
    appended_by_source: dict[int, tuple[str, ...]] = {}
    for source_id in source_ids:
        obj = next(obj for obj in environment.objects if obj.path_id == source_id)
        tree = _font_tree(obj)
        if tree is None:
            raise NativeFontError(f"source Font {source_id} became unreadable")
        extended, appended = extend_truetype_font(bytes(tree["m_FontData"]), donor, text)
        if appended:
            tree["m_FontData"] = extended
            obj.save_typetree(tree)
        appended_by_source[source_id] = appended
    # A common exit-time call will find the requested characters already in
    # the embedded source.  Do not serialize (or even make a backup) in that
    # case: UnityPy can rewrite unrelated bytes and large assets are costly.
    if not any(appended_by_source.values()):
        return _already_covered(asset_path, plan["tmp_font_asset_ids"], original, donor)
    saved = environment.file.save()
    # UnityPy's path loader can retain a Windows handle through an external
    # Script reference. This mutation uses bytes, then releases it before the
    # atomic replacement below.
    del environment
    gc.collect()
    _u, restored_env = _load_bytes(saved)
    after = {obj.path_id: _sha256(obj.get_raw_data()) for obj in restored_env.objects}
    changed = tuple(path_id for path_id in before if before[path_id] != after.get(path_id))
    expected_changed = tuple(source_id for source_id in source_ids if appended_by_source[source_id])
    if changed != expected_changed:
        raise NativeFontError(f"serializer changed unexpected objects: {changed}")
    for source_id in expected_changed:
        obj = next(obj for obj in restored_env.objects if obj.path_id == source_id)
        tree = _font_tree(obj)
        if tree is None or missing_glyphs(bytes(tree["m_FontData"]), text):
            raise NativeFontError(f"Font {source_id} did not retain all requested glyphs")
    backup = backup_dir / f"{asset_path.name}.{_sha256(original)[:16]}.bak"
    if not backup.exists():
        shutil.copy2(asset_path, backup)
    if backup.read_bytes() != original:
        raise NativeFontError("backup differs from the current isolated asset")
    result = NativeFontPatchResult(str(asset_path), str(backup), expected_changed, tuple(plan["tmp_font_asset_ids"]),
                                   _sha256(original), _sha256(saved), _sha256(donor))
    # Publish the recovery record before the asset is atomically replaced.
    # A power loss after this point leaves an inspectable input/output pair;
    # a power loss before this point leaves the original asset untouched.
    _write_recovery_manifest(backup_dir, asset_path, result, appended_by_source)
    fd, temporary = tempfile.mkstemp(prefix=f"{asset_path.name}.", suffix=".tmp", dir=asset_path.parent)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(saved)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, asset_path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)
    return result


def apply_legacy_ui_font_patch(asset_path: Path, font_ids: Iterable[int], text: str, donor_font: Path, backup_dir: Path) -> NativeFontPatchResult:
    """Extend only legacy fonts proven to be used by UGUI Text controls."""
    return _apply_source_font_ids(asset_path, font_ids, text, donor_font, backup_dir)


def _load_bytes(data: bytes):
    try:
        import UnityPy
    except ImportError as error:  # pragma: no cover
        raise NativeFontError("UnityPy is unavailable") from error
    return UnityPy, UnityPy.load(data)
