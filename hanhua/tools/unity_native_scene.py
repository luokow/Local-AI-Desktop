"""Conservative native scene-dialogue writer for Unity serialized objects.

The normal XUnity dictionary remains the display and automatic catch-up path.
This module supplies an offline path for a narrow, auditable shape that XUnity
cannot reach: adjacent English and Japanese serialized UTF-8 fields in a
MonoBehaviour. It never guesses a field from a raw Japanese byte run.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import struct
import tempfile
import gc
import re
from collections import defaultdict
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Iterable

import unity_xuat


MANIFEST_NAME = "00_native_scene_sources.json"
BACKUP_DIRECTORY = ".localai-native-backup"
PENDING_NAME = ".localai-native-pending.json"
SCHEMA = 2
MAX_FIELD_BYTES = 3200
FUNGUS_STRING_DATA_ORDINAL = -1
# These tokens affect what Unity's rich-text renderer shows.  They belong to
# the source contract just as much as a ``{0}`` format slot does; accepting a
# translation that drops a closing tag or changes CRLF can corrupt a dialogue
# box even when ``format_signature`` happens to agree.
DISPLAY_TOKENS = re.compile(r"(https?://[^\s<>{}|]+|<[^<>\r\n]+>|\{[^{}\r\n]+\}|\\[nrt]|\r\n|[\r\n\t|])")


@dataclass(frozen=True)
class Utf8Field:
    ordinal: int
    offset: int
    end: int
    aligned_end: int
    text: str


@dataclass(frozen=True)
class SceneRecord:
    container: str
    container_sha256: str
    object_path_id: int
    object_sha256: str
    source_ordinal: int
    target_ordinal: int
    source: str
    target: str
    source_language: str = "ja"


def _sha256(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def _aligned(value: int) -> int:
    return (value + 3) & ~3


def aligned_utf8_fields(raw: bytes) -> list[Utf8Field]:
    """Return non-overlapping, aligned Unity string fields.

    Requiring a valid length, UTF-8 payload and zero alignment bytes prevents
    free text that happens to occur in a native script payload from becoming a
    writable target.
    """
    fields: list[Utf8Field] = []
    cursor = 0
    for offset in range(0, len(raw) - 3, 4):
        if offset < cursor:
            continue
        size = struct.unpack_from("<I", raw, offset)[0]
        start = offset + 4
        end = start + size
        aligned_end = _aligned(end)
        if not 1 <= size <= MAX_FIELD_BYTES or aligned_end > len(raw):
            continue
        if any(raw[end:aligned_end]):
            continue
        try:
            text = raw[start:end].decode("utf-8")
        except UnicodeDecodeError:
            continue
        if any(ord(char) < 32 and char not in "\r\n\t" for char in text):
            continue
        fields.append(Utf8Field(len(fields), offset, end, aligned_end, text))
        cursor = aligned_end
    return fields


def _is_english_dialogue(text: str) -> bool:
    compact = text.strip()
    return (
        4 <= len(compact) <= 800
        and sum(char.isascii() and char.isalpha() for char in compact) >= 3
        and (any(char.isspace() for char in compact) or any(char in ".,!?;:'\"" for char in compact))
        and not any(ord(char) < 32 and char not in "\r\n\t" for char in compact)
        and "\\" not in compact
        and "://" not in compact
        and not compact.startswith(("/", "Assets/"))
    )


def _is_fungus_display_text(text: str) -> bool:
    """Fungus StringData is already a named visible command field.

    Choices such as "Yes" and one-character replies must remain eligible;
    general raw-field scanning keeps the stricter prose filter above.
    """
    return (
        bool(text.strip())
        and len(text) <= MAX_FIELD_BYTES
        and "\x00" not in text
        and not any(ord(char) < 32 and char not in "\r\n\t" for char in text)
    )


def _fungus_source_language(text: str) -> str | None:
    """Classify a verified visible Fungus field without treating code as text."""
    if not _is_fungus_display_text(text):
        return None
    compact = text.strip()
    if compact.startswith("{$") or compact.startswith("${"):
        return None
    if unity_xuat.HIRA_RE.search(compact) or unity_xuat.KATA_RE.search(compact):
        return "ja"
    if unity_xuat.HAN_RE.search(compact):
        return None
    # Remove display markup before checking letters, so {b} alone is not a
    # sentence but [Setting] and <b>Hello</b> are.
    visible = re.sub(r"<[^<>\r\n]+>|\{/?[A-Za-z]+\}", "", compact)
    return "en" if any(char.isascii() and char.isalpha() for char in visible) else None


def _is_japanese_dialogue(text: str) -> bool:
    return unity_xuat.freeform_dump_looks_jp(text) and bool(
        unity_xuat.HIRA_RE.search(text) or unity_xuat.KATA_RE.search(text)
    )


def bilingual_pairs(raw: bytes) -> list[tuple[Utf8Field, Utf8Field]]:
    """Find adjacent English display fields with their Japanese source field."""
    fields = aligned_utf8_fields(raw)
    pairs: list[tuple[Utf8Field, Utf8Field]] = []
    for left, right in zip(fields, fields[1:]):
        if left.aligned_end != right.offset:
            continue
        if _is_english_dialogue(left.text) and _is_japanese_dialogue(right.text):
            pairs.append((right, left))
        elif _is_japanese_dialogue(left.text) and _is_english_dialogue(right.text):
            pairs.append((left, right))
    return pairs


def monolingual_english_fields(raw: bytes, excluded: set[int]) -> list[Utf8Field]:
    """Return explicit prose fields for dialogue scripts without Japanese text."""
    return [
        field for field in aligned_utf8_fields(raw)
        if field.ordinal not in excluded and _is_english_dialogue(field.text)
    ]


def _objects(env: Any) -> Iterable[Any]:
    value = getattr(env, "objects", None)
    if value is None:
        value = getattr(getattr(env, "file", None), "objects", ())
    return value.values() if isinstance(value, dict) else value


def _close_read_environment(env: Any) -> None:
    """Release UnityPy's path-backed readers before any later Windows replace."""
    stream = getattr(env, "_localai_xor_stream", None)
    if stream is not None:
        try:
            stream.close()
        except (OSError, ValueError):
            pass
    for owner in (env, getattr(env, "file", None)):
        reader = getattr(owner, "reader", None)
        close = getattr(reader, "close", None)
        if callable(close):
            try:
                close()
            except (OSError, ValueError):
                pass


def _walk_field_names(value: Any, found: set[str], depth: int = 0) -> None:
    if depth > 18:
        return
    if isinstance(value, dict):
        for key, child in value.items():
            found.add(str(key).casefold())
            _walk_field_names(child, found, depth + 1)
    elif isinstance(value, (tuple, list)):
        for child in value:
            _walk_field_names(child, found, depth + 1)


def _has_fungus_say_layout(raw: bytes) -> bool:
    """Recognize the verified stripped Fungus.Say / CustomSay layout."""
    fields = aligned_utf8_fields(raw)
    return any(
        4 <= len(field.text.strip()) <= 800
        and fields[index + 1].text in {"\x00", "\x01"}
        and fields[index + 2].text in {"\x00", "\x01"}
        for index, field in enumerate(fields[:-2])
    )


def _fungus_string_data_field(raw: bytes) -> Utf8Field | None:
    """Read the verified Fungus StringData.stringValue at offset 0x28."""
    if len(raw) < 44:
        return None
    size = struct.unpack_from("<I", raw, 0x28)[0]
    end = 0x2C + size
    aligned_end = _aligned(end)
    if not 1 <= size <= MAX_FIELD_BYTES or aligned_end > len(raw) or any(raw[end:aligned_end]):
        return None
    try:
        value = raw[0x2C:end].decode("utf-8")
    except UnicodeDecodeError:
        return None
    # Do not route this through aligned_utf8_fields: a stripped command may
    # have a PPtr byte pattern at 0x24 that masquerades as a one-byte string
    # at 0x24/0x28 and consumes the real string.  The proven StringData
    # offsets are a distinct, stable field layout.
    return Utf8Field(FUNGUS_STRING_DATA_ORDINAL, 0x28, end, aligned_end, value)


def _fungus_command(obj: Any) -> bool:
    try:
        script = obj.parse_monobehaviour_head().m_Script.read()
        namespace = str(getattr(script, "m_Namespace", "")).casefold()
        class_name = str(getattr(script, "m_ClassName", "")).casefold()
        return ((namespace == "fungus" and class_name in {"say", "menu"})
                or (not namespace and class_name == "customsay"))
    except Exception:
        return False


def _has_display_field(value: Any) -> bool:
    names: set[str] = set()
    _walk_field_names(value, names)
    return any(
        name in {"text", "storytext", "dialoguetext", "subtitletext", "menutext", "message"}
        or name.endswith(("_text", "_storytext", "_dialoguetext", "_subtitletext", "_menutext"))
        for name in names
    )


def _has_dialogue_semantics(obj: Any, raw: bytes | None = None) -> bool:
    """Require a declared display field or a verified standard command layout."""
    try:
        head = obj.parse_monobehaviour_head()
        script = head.m_Script.read()
        class_name = str(getattr(script, "m_ClassName", "")).casefold()
        namespace = str(getattr(script, "m_Namespace", "")).casefold()
    except Exception:
        return False
    if class_name in {"say", "customsay"} and (namespace == "fungus" or not namespace):
        return raw is not None and _fungus_string_data_field(raw) is not None
    # Adjacent bilingual fields bind their source and display target directly.
    # A named narrative command is enough evidence even when an IL2CPP build
    # stripped its type tree, as in a TitleIntroSequence.
    if raw is not None and bilingual_pairs(raw) and any(
        token in class_name for token in ("dialog", "subtitle", "narrat", "scenario", "conversation", "story", "intro", "cue")
    ):
        return True
    try:
        parsed = obj.parse_as_dict()
    except Exception:
        if namespace == "fungus" and class_name == "menu":
            return raw is not None and _fungus_string_data_field(raw) is not None
        return False
    if namespace == "fungus" and class_name == "menu":
        # Menu's verified StringData field is a visible choice label even in
        # releases that expose an incomplete TypeTree.  This is deliberately
        # limited to the resolved Fungus.Menu command, not a generic [] scan.
        return raw is not None and _fungus_string_data_field(raw) is not None
    semantic = {"dialogue", "subtitle", "narration", "conversation", "storytext", "message", "line"}
    return class_name in semantic and _has_display_field(parsed)


def _native_writable_container(root: Path, path: Path) -> bool:
    """Allow only direct serialized game resources, never bundles or catalogs."""
    try:
        resolved = path.resolve()
        if not resolved.is_relative_to(root):
            return False
    except (OSError, ValueError):
        return False
    data_roots = [item for item in root.glob("*_Data") if item.is_dir()]
    data = next((item for item in data_roots if resolved.parent == item.resolve()), None)
    if data is None:
        return False
    name = resolved.name.casefold()
    return (
        name.startswith("level")
        or name in {"resources.assets", "globalgamemanagers", "globalgamemanagers.assets"}
        or (name.startswith("sharedassets") and name.endswith(".assets"))
    )


def _manifest_path(root: Path) -> Path:
    return unity_xuat.text_dir(root) / MANIFEST_NAME


def _read_manifest(root: Path) -> dict[str, Any]:
    path = _manifest_path(root)
    try:
        result = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise RuntimeError("没有可写回的原生场景清单，请先执行一键汉化的预抽。") from exc
    if result.get("schema") not in {1, SCHEMA} or not isinstance(result.get("records"), list):
        raise RuntimeError("原生场景清单格式无效，拒绝写回。")
    return result


def _write_manifest(root: Path, manifest: dict[str, Any]) -> Path:
    path = _manifest_path(root)
    unity_xuat.write_utf8_atomic(path, json.dumps(manifest, ensure_ascii=False, indent=2) + "\n")
    return path


def _pending_path(root: Path) -> Path:
    return root / PENDING_NAME


def _recover_pending(root: Path) -> None:
    """Finish or safely refuse an interrupted single-container publish."""
    path = _pending_path(root)
    if not path.is_file():
        return
    try:
        pending = json.loads(path.read_text(encoding="utf-8"))
        relative = pending["container"]
        before_digest = pending["before_sha256"]
        saved_digest = pending["saved_sha256"]
        records = pending["records"]
    except (OSError, KeyError, TypeError, json.JSONDecodeError) as exc:
        raise RuntimeError("原生写回留下无法识别的中断记录，拒绝继续。") from exc
    target = root / relative
    if not _native_writable_container(root, target) or not target.is_file():
        raise RuntimeError("原生写回中断记录的目标无效，拒绝继续。")
    actual = _sha256(target.read_bytes())
    if actual == before_digest:
        # The atomic replacement never happened. The old manifest is still
        # valid, and the pre-existing verified backup can remain for retry.
        path.unlink()
        return
    if actual != saved_digest:
        raise RuntimeError(
            "原生写回中断后资源又发生改变，拒绝覆盖。"
            f"可从 {BACKUP_DIRECTORY} 中的校验备份恢复。"
        )
    manifest = _read_manifest(root)
    manifest["records"] = [
        record for record in manifest["records"]
        if record.get("container") != relative
    ] + records
    chain = manifest.setdefault("container_sha_chain", {})
    chain.setdefault(relative, []).append({
        "stage": "native_scene_recovered",
        "input_sha256": before_digest,
        "output_sha256": saved_digest,
    })
    _write_manifest(root, manifest)
    path.unlink()


def _safe_legacy_record(obj: Any, raw: bytes, item: dict[str, Any]) -> bool:
    """Keep a schema-1 record only when its current field is still provable."""
    try:
        source_ordinal = int(item["source_ordinal"])
        target_ordinal = int(item["target_ordinal"])
        fields = aligned_utf8_fields(raw)
        source, target = fields[source_ordinal], fields[target_ordinal]
    except (KeyError, TypeError, ValueError, IndexError):
        return False
    if target.text != item.get("target"):
        return False
    if source_ordinal == target_ordinal:
        direct = _fungus_string_data_field(raw) if _fungus_command(obj) else None
        return direct is not None and direct.ordinal == target_ordinal
    if source.text != item.get("source") or not _has_dialogue_semantics(obj, raw):
        return False
    direct = _fungus_string_data_field(raw) if _fungus_command(obj) else None
    return direct is None or direct.ordinal == target_ordinal


def discover(root: Path) -> dict[str, Any]:
    """Discover only provable bilingual scene fields and stage their JP keys.

    Discovery does not alter Unity assets. The manifest binds every prospective
    write to the exact original file and MonoBehaviour payload hashes.
    """
    root = Path(root).resolve()
    try:
        import UnityPy
    except ImportError as exc:
        raise RuntimeError("UnityPy 不可用，无法读取 Unity 场景资源。") from exc

    try:
        prior = _read_manifest(root)
    except RuntimeError:
        prior = {"schema": SCHEMA, "records": []}
    needs_schema_upgrade = prior.get("schema") != SCHEMA
    prior_by_container: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for item in prior.get("records", []):
        if isinstance(item, dict) and isinstance(item.get("container"), str):
            prior_by_container[item["container"]].append(item)

    records: list[SceneRecord] = []
    errors: list[dict[str, str]] = []
    for path in unity_xuat.iter_unity_asset_files(root):
        if not _native_writable_container(root, path):
            continue
        relative = str(path.relative_to(root)).replace("\\", "/")
        payload = path.read_bytes()
        # A previously written container retains the prior manifest rather than
        # being reinterpreted after English display fields became Chinese.
        if prior_by_container.get(relative):
            expected = {item.get("container_sha256") for item in prior_by_container[relative]}
            if expected == {_sha256(payload)} and not needs_schema_upgrade:
                records.extend(SceneRecord(**item) for item in prior_by_container[relative])
                continue
            if expected != {_sha256(payload)}:
                errors.append({"container": relative, "error": "existing manifest does not match current resource"})
                records.extend(SceneRecord(**item) for item in prior_by_container[relative])
                continue
        try:
            env, _signature = unity_xuat.unitypy_load_path(UnityPy, path)
            try:
                scanned: dict[int, tuple[Any, bytes]] = {}
                for obj in _objects(env):
                    if getattr(getattr(obj, "type", None), "name", "") != "MonoBehaviour":
                        continue
                    raw = obj.get_raw_data()
                    scanned[int(obj.path_id)] = (obj, raw)
                    if not _has_dialogue_semantics(obj, raw):
                        continue
                    pairs = bilingual_pairs(raw)
                    for source, target in pairs:
                        records.append(SceneRecord(
                            relative, _sha256(payload), int(obj.path_id), _sha256(raw),
                            source.ordinal, target.ordinal, source.text, target.text, "ja",
                        ))
                    paired_english = {target.ordinal for _source, target in pairs}
                    fungus_field = _fungus_string_data_field(raw) if _fungus_command(obj) else None
                    fungus_language = _fungus_source_language(fungus_field.text) if fungus_field else None
                    language_fields = (
                        [(fungus_field, fungus_language)] if fungus_field is not None and fungus_language else
                        [(field, "en") for field in monolingual_english_fields(raw, paired_english)]
                    )
                    for source, source_language in language_fields:
                        records.append(SceneRecord(
                            relative, _sha256(payload), int(obj.path_id), _sha256(raw),
                            source.ordinal, source.ordinal, source.text, source.text, source_language,
                        ))
                if needs_schema_upgrade:
                    for item in prior_by_container.get(relative, []):
                        value = scanned.get(int(item.get("object_path_id", -1)))
                        if value is not None and _safe_legacy_record(value[0], value[1], item):
                            records.append(SceneRecord(**item))
            finally:
                _close_read_environment(env)
                del env
                gc.collect()
        except Exception as exc:
            errors.append({"container": relative, "error": f"{type(exc).__name__}: {exc}"[:300]})

    # A repeated source is fine, but duplicate locations must be stable and
    # unambiguous before its dictionary key is staged.
    unique: dict[tuple[str, int, int, int], SceneRecord] = {}
    for record in records:
        key = (record.container, record.object_path_id, record.source_ordinal, record.target_ordinal)
        if key in unique and unique[key] != record:
            raise RuntimeError("同一原生场景字段得到冲突识别，拒绝写回。")
        unique[key] = record
    records = sorted(unique.values(), key=lambda value: (
        value.container.casefold(), value.object_path_id, value.target_ordinal,
    ))

    folder = unity_xuat.text_dir(root)
    staged = unity_xuat.parse_xuat(folder / "00_native_scene.txt")
    before = dict(staged)
    for record in records:
        if record.source_language == "ja":
            staged.setdefault(record.source, record.source)
    if staged != before or not (folder / "00_native_scene.txt").is_file():
        unity_xuat.write_xuat(folder / "00_native_scene.txt", staged, list(staged))

    manifest = {
        "schema": SCHEMA,
        "records": [asdict(record) for record in records],
        "errors": errors,
        "staged_sources": len(staged),
        "english_sources": sorted({item.source for item in records if item.source_language == "en"}),
        "font_targets": "unavailable_from_serialized_dialogue",
        "write_mode": "cold-start-only",
        "container_sha_chain": prior.get("container_sha_chain", {}),
    }
    _write_manifest(root, manifest)
    return {
        "records": len(records),
        "sources": len({item.source for item in records}),
        "english_sources": sorted({item.source for item in records if item.source_language == "en"}),
        "errors": errors,
    }


def _pack_field(text: str) -> bytes:
    encoded = text.encode("utf-8")
    return struct.pack("<I", len(encoded)) + encoded + bytes((-len(encoded)) % 4)


def _safe_translation(source: str, destination: str, source_language: str) -> bool:
    if not isinstance(destination, str) or not destination.strip() or "\x00" in destination:
        return False
    if destination == source or unity_xuat.HIRA_RE.search(destination) or unity_xuat.KATA_RE.search(destination):
        return False
    if source_language == "en" and not unity_xuat.HAN_RE.search(destination):
        return False
    leading = source[:len(source) - len(source.lstrip())]
    trailing = source[len(source.rstrip()):]
    source_bracketed = source.strip().startswith("[") and source.strip().endswith("]")
    destination_bracketed = destination.strip().startswith("[") and destination.strip().endswith("]")
    return (
        destination.startswith(leading)
        and destination.endswith(trailing)
        and source_bracketed == destination_bracketed
        and DISPLAY_TOKENS.findall(source) == DISPLAY_TOKENS.findall(destination)
        and unity_xuat.format_signature(source) == unity_xuat.format_signature(destination)
    )


def _rewrite_object(raw: bytes, records: list[dict[str, Any]], translations: dict[str, str]) -> tuple[bytes, int]:
    fields = aligned_utf8_fields(raw)
    writes: list[tuple[Utf8Field, str]] = []
    for record in records:
        source_ordinal, target_ordinal = record["source_ordinal"], record["target_ordinal"]
        if source_ordinal == target_ordinal == FUNGUS_STRING_DATA_ORDINAL:
            source = target = _fungus_string_data_field(raw)
            if source is None:
                raise RuntimeError("Fungus 剧情字段结构已改变，拒绝使用陈旧定位写回。")
        else:
            if (source_ordinal < 0 or target_ordinal < 0
                    or source_ordinal >= len(fields) or target_ordinal >= len(fields)):
                raise RuntimeError("场景字段结构已改变，拒绝使用陈旧定位写回。")
            source, target = fields[source_ordinal], fields[target_ordinal]
        # Single-language Fungus commands use one field for both the immutable
        # dictionary key and the displayed value. After the first write that
        # field contains Chinese, so validate it against the last recorded
        # target while retaining the original English key in the manifest.
        source_matches = (
            source.text == record["source"]
            if source_ordinal != target_ordinal else target.text == record["target"]
        )
        if not source_matches or target.text != record["target"]:
            raise RuntimeError("场景字段内容已改变，拒绝覆盖游戏更新或人工修改。")
        dictionary_source = record["source"]
        destination = translations.get(dictionary_source, "")
        if _safe_translation(dictionary_source, destination, record.get("source_language", "ja")) and destination != target.text:
            writes.append((target, destination))
    for field, destination in reversed(writes):
        raw = raw[:field.offset] + _pack_field(destination) + raw[field.aligned_end:]
    return raw, len(writes)


def _record_target_text(raw: bytes, ordinal: int) -> str:
    if ordinal == FUNGUS_STRING_DATA_ORDINAL:
        field = _fungus_string_data_field(raw)
        if field is None:
            raise RuntimeError("Fungus 剧情字段结构已改变，拒绝更新清单。")
        return field.text
    fields = aligned_utf8_fields(raw)
    if ordinal < 0 or ordinal >= len(fields):
        raise RuntimeError("场景字段结构已改变，拒绝更新清单。")
    return fields[ordinal].text


def _backup(root: Path, relative: str, source: Path, digest: str) -> Path:
    backup = root / BACKUP_DIRECTORY / digest / Path(relative)
    if backup.is_file():
        if _sha256(backup.read_bytes()) != digest:
            raise RuntimeError("原生资源备份校验失败，拒绝写回。")
        return backup
    backup.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(source, backup)
    if _sha256(backup.read_bytes()) != digest:
        raise RuntimeError("原生资源备份不完整，拒绝写回。")
    return backup


def _save_atomically(path: Path, payload: bytes) -> None:
    handle, temporary_name = tempfile.mkstemp(dir=path.parent, suffix=".localai.tmp")
    temporary = Path(temporary_name)
    try:
        with os.fdopen(handle, "wb") as stream:
            stream.write(payload)
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def accept_font_container_revision(
    root: Path,
    relative: str,
    *,
    input_sha256: str,
    output_sha256: str,
    source_font_ids: Iterable[int],
) -> None:
    """Advance scene records after a verified native-font write.

    Native font replacement is deliberately a separate serialize/save pass.
    It may share a ``sharedassets*.assets`` container with story objects, so
    its output hash must become the next scene-write base.  This function is
    intentionally font-specific: callers must pass the font writer's
    input/output attestations and its exact changed Font path IDs.  The scene
    objects themselves are re-read and must still match their recorded raw
    hashes; otherwise this does not turn an arbitrary external asset edit into
    an accepted scene manifest.
    """
    root = Path(root).resolve()
    target = root / relative
    if not _native_writable_container(root, target) or not target.is_file():
        raise RuntimeError(f"字体写回清单指向不可写的资源，拒绝接收：{relative}")
    font_ids = tuple(source_font_ids)
    if not all(isinstance(value, int) and value >= 0 for value in font_ids):
        raise RuntimeError("字体写回未提供有效的 Font 对象 ID，拒绝接收。")
    font_ids = sorted(set(font_ids))
    if not font_ids:
        raise RuntimeError("字体写回未报告变更的 Font 对象，拒绝接收。")
    manifest = _read_manifest(root)
    records = [item for item in manifest["records"] if item.get("container") == relative]
    if not records:
        return
    if any(item.get("container_sha256") != input_sha256 for item in records):
        raise RuntimeError("字体写回输入版本与场景清单不一致，拒绝接收。")
    if _sha256(target.read_bytes()) != output_sha256:
        raise RuntimeError("字体写回输出版本不在磁盘上，拒绝接收。")
    try:
        import UnityPy
    except ImportError as exc:
        raise RuntimeError("UnityPy 不可用，无法核验字体后的剧情对象。") from exc
    env = UnityPy.load(target.read_bytes())
    try:
        objects = {int(obj.path_id): obj for obj in _objects(env)}
        for record in records:
            object_id = int(record["object_path_id"])
            obj = objects.get(object_id)
            if obj is None or _sha256(obj.get_raw_data()) != record["object_sha256"]:
                raise RuntimeError("字体写回同时改变了剧情对象，拒绝接收。")
    finally:
        _close_read_environment(env)
        del env
        gc.collect()
    for record in records:
        record["container_sha256"] = output_sha256
    chain = manifest.setdefault("container_sha_chain", {})
    chain.setdefault(relative, []).append({
        "stage": "native_font",
        "input_sha256": input_sha256,
        "output_sha256": output_sha256,
        "source_font_ids": font_ids,
    })
    _write_manifest(root, manifest)


def reconcile_font_container_revisions(root: Path) -> dict[str, int]:
    """Recover completed font passes whose process stopped before SHA handoff.

    ``unity_native_font`` leaves a sidecar beside its verified backup only
    after it has read back the serialized result.  We use those attestations
    solely to bridge an unbroken per-container SHA chain from the manifest to
    the current on-disk asset, then independently re-check every scene object
    against its recorded raw hash.  A missing, forked, stale, or externally
    changed chain fails closed instead of silently adopting a game update.
    """
    root = Path(root).resolve()
    backup_dir = root / ".localai-native-font-backup"
    if not backup_dir.is_dir():
        return {"containers": 0, "revisions": 0}
    manifest = _read_manifest(root)
    groups: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for record in manifest["records"]:
        groups[str(record.get("container", ""))].append(record)
    sidecars: list[dict[str, Any]] = []
    for sidecar in backup_dir.glob("*.font-patch.json"):
        try:
            value = json.loads(sidecar.read_text(encoding="utf-8"))
            asset = Path(value["asset"]).resolve()
            original = value["original_sha256"]
            output = value["output_sha256"]
            font_ids = value["source_font_ids"]
            backup = Path(value["backup"]).resolve()
            if (not isinstance(original, str) or not isinstance(output, str)
                    or len(original) != 64 or len(output) != 64
                    or not isinstance(font_ids, list)
                    or not all(isinstance(item, int) and item >= 0 for item in font_ids)
                    or not backup.is_file() or _sha256(backup.read_bytes()) != original):
                continue
            sidecars.append({"asset": asset, "input": original, "output": output,
                             "font_ids": tuple(font_ids), "sidecar": sidecar})
        except (OSError, KeyError, TypeError, ValueError, json.JSONDecodeError):
            continue
    try:
        import UnityPy
    except ImportError as exc:
        raise RuntimeError("UnityPy 不可用，无法恢复字体后的场景清单。") from exc

    recovered_containers = recovered_revisions = 0
    for relative, records in groups.items():
        target = root / relative
        if not _native_writable_container(root, target) or not target.is_file():
            raise RuntimeError(f"场景清单指向不可写的资源，拒绝恢复字体链：{relative}")
        expected_values = {item.get("container_sha256") for item in records}
        if len(expected_values) != 1:
            raise RuntimeError("同一资源的场景定位版本不一致，拒绝恢复字体链。")
        start = expected_values.pop()
        current = _sha256(target.read_bytes())
        if current == start:
            continue
        candidates = [item for item in sidecars if item["asset"] == target.resolve()]
        chain: list[dict[str, Any]] = []
        digest = start
        while True:
            next_items = [item for item in candidates if item["input"] == digest]
            if not next_items:
                break
            if len(next_items) != 1 or next_items[0]["output"] == digest:
                raise RuntimeError(f"字体补丁链分叉或无效，拒绝恢复：{relative}")
            item = next_items[0]
            chain.append(item)
            digest = item["output"]
        if not chain or digest != current:
            raise RuntimeError(f"资源已在字体写回之外改变，拒绝恢复场景清单：{relative}")
        env = UnityPy.load(target.read_bytes())
        try:
            objects = {int(obj.path_id): obj for obj in _objects(env)}
            for record in records:
                obj = objects.get(int(record["object_path_id"]))
                if obj is None or _sha256(obj.get_raw_data()) != record["object_sha256"]:
                    raise RuntimeError("字体恢复链中的剧情对象已改变，拒绝接收。")
        finally:
            _close_read_environment(env)
            del env
            gc.collect()
        for record in records:
            record["container_sha256"] = current
        history = manifest.setdefault("container_sha_chain", {}).setdefault(relative, [])
        for item in chain:
            history.append({
                "stage": "native_font_recovered",
                "input_sha256": item["input"],
                "output_sha256": item["output"],
                "source_font_ids": sorted(set(item["font_ids"])),
            })
        recovered_containers += 1
        recovered_revisions += len(chain)
    if recovered_containers:
        _write_manifest(root, manifest)
    return {"containers": recovered_containers, "revisions": recovered_revisions}


def apply(root: Path, translations: dict[str, str] | None = None) -> dict[str, int]:
    """Apply already-filled JP dictionary values to unchanged native fields.

    Each file is backed up before its first write. Records are updated after a
    verified container save, so a later invocation is incremental and does not
    reapply the same line.
    """
    root = Path(root).resolve()
    _recover_pending(root)
    reconcile_font_container_revisions(root)
    manifest = _read_manifest(root)
    if translations is None:
        translations = unity_xuat.load_all_maps(unity_xuat.text_dir(root))
    groups: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for record in manifest["records"]:
        groups[record["container"]].append(record)
    try:
        import UnityPy
    except ImportError as exc:
        raise RuntimeError("UnityPy 不可用，无法写回 Unity 场景资源。") from exc

    changed_files = changed_lines = 0
    for relative, records in groups.items():
        path = root / relative
        if not _native_writable_container(root, path):
            raise RuntimeError(f"原生清单指向不可写的资源，拒绝写回：{relative}")
        if not path.is_file():
            raise RuntimeError(f"场景资源已丢失，拒绝写回：{relative}")
        expected = records[0]["container_sha256"]
        if any(record["container_sha256"] != expected for record in records):
            raise RuntimeError("同一资源的场景定位版本不一致，拒绝写回。")
        current = path.read_bytes()
        if _sha256(current) != expected:
            raise RuntimeError(f"场景资源已改变，拒绝使用陈旧清单写回：{relative}")
        # A path-backed UnityPy reader retains a Windows file handle. Load this
        # already hash-checked direct serialized file from bytes, so the final
        # atomic replacement cannot fail because the reader still owns it.
        env = UnityPy.load(current)
        objects = {int(obj.path_id): obj for obj in _objects(env)}
        before = {key: _sha256(obj.get_raw_data()) for key, obj in objects.items()}
        modified_ids: set[int] = set()
        file_lines = 0
        by_object: dict[int, list[dict[str, Any]]] = defaultdict(list)
        for record in records:
            by_object[int(record["object_path_id"])].append(record)
        for object_id, object_records in by_object.items():
            obj = objects.get(int(object_id))
            if obj is None or before[int(object_id)] != object_records[0]["object_sha256"]:
                raise RuntimeError("剧情对象已改变，拒绝覆盖游戏更新或人工修改。")
            if any(item["object_sha256"] != object_records[0]["object_sha256"] for item in object_records):
                raise RuntimeError("同一剧情对象的清单版本不一致，拒绝写回。")
            updated, count = _rewrite_object(obj.get_raw_data(), object_records, translations)
            if count:
                obj.set_raw_data(updated)
                modified_ids.add(int(object_id))
                file_lines += count
        if not file_lines:
            continue
        _backup(root, relative, path, _sha256(current))
        saved = env.file.save()
        reloaded = UnityPy.load(saved)
        after_objects = {int(obj.path_id): obj for obj in _objects(reloaded)}
        if before.keys() != after_objects.keys():
            raise RuntimeError("场景写回改变了对象集合，拒绝保存。")
        changed_ids = {key for key in before if before[key] != _sha256(after_objects[key].get_raw_data())}
        if changed_ids != modified_ids:
            raise RuntimeError("场景写回影响了未定位对象，拒绝保存。")
        digest = _sha256(saved)
        next_records: list[dict[str, Any]] = []
        for record in records:
            next_record = dict(record)
            next_record["container_sha256"] = digest
            next_record["object_sha256"] = _sha256(after_objects[int(record["object_path_id"])].get_raw_data())
            next_record["target"] = _record_target_text(
                after_objects[int(record["object_path_id"])].get_raw_data(), record["target_ordinal"]
            )
            next_records.append(next_record)
        # Even byte-backed readers are explicitly released before replacing a
        # real file.  This keeps the path safe on Windows UnityPy versions
        # whose nested reader still owns a Win32 handle.
        _close_read_environment(reloaded)
        _close_read_environment(env)
        del reloaded, env
        gc.collect()
        unity_xuat.write_utf8_atomic(_pending_path(root), json.dumps({
            "schema": SCHEMA,
            "container": relative,
            "before_sha256": _sha256(current),
            "saved_sha256": digest,
            "records": next_records,
        }, ensure_ascii=False, indent=2) + "\n")
        _save_atomically(path, saved)
        manifest["records"] = [
            record for record in manifest["records"]
            if record.get("container") != relative
        ] + next_records
        chain = manifest.setdefault("container_sha_chain", {})
        chain.setdefault(relative, []).append({
            "stage": "native_scene",
            "input_sha256": _sha256(current),
            "output_sha256": digest,
        })
        _write_manifest(root, manifest)
        _pending_path(root).unlink(missing_ok=True)
        changed_files += 1
        changed_lines += file_lines
    return {"files": changed_files, "lines": changed_lines}
