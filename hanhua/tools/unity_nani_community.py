"""Safe Naninovel community-localization output.

This is deliberately separate from the generic Unity extractor.  Naninovel
already provides a supported runtime override: its ejected localization files
carry stable compiled statement IDs, so replacing build assets or guessing text
at display time is neither needed nor safe.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
from dataclasses import dataclass
from pathlib import Path

import unity_naninovel as naninovel
import unity_nani_managed as managed

STATE_NAME = ".local-ai-naninovel-community.json"
STAGED_NAME = "00_naninovel.txt"
AUTHOR = "Local AI"
FONT_NAME = "NotoSansSC-VF.ttf"
SCENARIO_RE = re.compile(
    r"^;\s*.+?<[^>]+>\s+to\s+.+?<ja(?:-[A-Za-z0-9]+)?>\s+localization\s+document\s+for\s+'(?P<path>[^']+)'\s+Naninovel\s+scenario\s+script\s*$",
    re.I,
)
KANA_RE = re.compile(r"[\u3040-\u30ff]")
CJK_RE = re.compile(r"[\u3400-\u9fff\uf900-\ufaff]")
TMP_MISSING_GLYPH_RE = re.compile(
    r"Unicode value\s+\\u(?P<code>[0-9A-Fa-f]{4,6})\s+was not found in the\s+\[(?P<font>[^\]]+)\]\s+font asset",
    re.I,
)


@dataclass(frozen=True)
class ScenarioRecord:
    scenario: str
    record_ids: tuple[str, ...]
    source: str
    asset_path: str
    path_id: int | str
    english_fallback: bool = False


@dataclass(frozen=True)
class ManagedDocumentSource:
    document: managed.ManagedTextDocument
    asset_path: str
    path_id: int | str


def _sha(text: str | bytes) -> str:
    data = text.encode("utf-8") if isinstance(text, str) else text
    return hashlib.sha256(data).hexdigest()


def _safe_scenario_path(value: str) -> Path | None:
    # Scenario names originate in the game document, not user input.  Still do
    # not let a malformed asset escape Text/Scripts.
    value = value.replace("\\", "/").strip("/")
    if not value or ".." in value.split("/") or any(c in value for c in ':*?"<>|'):
        return None
    return Path(*value.split("/")).with_suffix(".txt")


def _read_textasset_payload(obj) -> bytes | None:
    """Read only raw TextAsset bytes; never rewrite source game assets."""
    try:
        import unity_l10n_tables as l10n

        parsed = obj.parse_as_dict()
        name = parsed.get("m_Name") if isinstance(parsed, dict) else None
        return l10n.textasset_script_bytes(obj.get_raw_data(), name if isinstance(name, str) else None)
    except (AttributeError, TypeError, ValueError):
        return None


def _asset_signature(game_root: Path) -> list[list[str | int]]:
    """Cheap invalidation key: names, sizes and mtimes, never bundle bytes."""
    import unity_xuat
    signature = []
    for path in unity_xuat.iter_unity_asset_files(game_root):
        stat = path.stat()
        signature.append([str(path.relative_to(game_root)).replace("\\", "/"), stat.st_size, stat.st_mtime_ns])
    return signature


def asset_signature(game_root: Path) -> list[list[str | int]]:
    """Public cheap invalidation key for launch/watch code (no bundle unpack)."""
    return _asset_signature(game_root)


def _manifest_path(game_root: Path) -> Path:
    import unity_xuat
    return unity_xuat.text_dir(game_root) / "00_naninovel_sources.json"


def _records_from_manifest(game_root: Path, signature: list[list[str | int]]) -> list[ScenarioRecord] | None:
    try:
        data = json.loads(_manifest_path(game_root).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    if data.get("schema") != 3 or data.get("asset_signature") != signature:
        return None
    raw = data.get("records")
    if not isinstance(raw, list):
        return None
    try:
        return [ScenarioRecord(
            scenario=str(item["scenario"]), record_ids=tuple(item["ids"]), source=str(item["source"]),
            asset_path=str(item["asset"]), path_id=item["path_id"], english_fallback=bool(item.get("english_fallback", False)),
        ) for item in raw]
    except (KeyError, TypeError):
        return None


def collect_records(game_root: Path, *, use_cache: bool = True) -> list[ScenarioRecord]:
    """Find declared Japanese Naninovel TextAssets with their source location."""
    import unity_xuat
    signature = _asset_signature(game_root)
    if use_cache:
        cached = _records_from_manifest(game_root, signature)
        if cached is not None:
            return cached
    try:
        import UnityPy
    except ImportError:
        return []
    records: list[ScenarioRecord] = []
    for asset in unity_xuat.iter_unity_asset_files(game_root):
        try:
            environment, _signature = unity_xuat.unitypy_load_path(UnityPy, asset)
        except Exception:
            continue
        try:
            for obj in unity_xuat._objects_with_xor_stream_closed(environment):
                if obj.type.name != "TextAsset":
                    continue
                payload = _read_textasset_payload(obj)
                if payload is None:
                    continue
                try:
                    text = payload.decode("utf-8-sig")
                except UnicodeDecodeError:
                    continue
                if not naninovel.is_japanese_localization_document(text):
                    continue
                first = text.splitlines()[0] if text.splitlines() else ""
                matched = SCENARIO_RE.fullmatch(first)
                if not matched:
                    continue
                scenario = matched.group("path")
                if _safe_scenario_path(scenario) is None:
                    continue
                for record in naninovel.read_japanese_localization_records(payload):
                    records.append(ScenarioRecord(
                        scenario=scenario, record_ids=record.record_ids, source=record.text,
                        asset_path=str(asset.relative_to(game_root)).replace("\\", "/"),
                        path_id=getattr(obj, "path_id", "?"),
                    ))
                for record in naninovel.read_empty_japanese_english_fallback_records(payload):
                    records.append(ScenarioRecord(
                        scenario=scenario, record_ids=record.record_ids, source=record.text,
                        asset_path=str(asset.relative_to(game_root)).replace("\\", "/"),
                        path_id=getattr(obj, "path_id", "?"), english_fallback=True,
                    ))
        finally:
            stream = getattr(environment, "_localai_xor_stream", None)
            if stream is not None:
                stream.close()
    return records


def _managed_manifest_path(game_root: Path) -> Path:
    import unity_xuat
    return unity_xuat.text_dir(game_root) / "00_naninovel_managed_sources.json"


def collect_managed_documents(game_root: Path) -> list[ManagedDocumentSource]:
    """Read declared Japanese managed-text documents; cache after first scan."""
    import unity_xuat
    signature = _asset_signature(game_root)
    try:
        cached = json.loads(_managed_manifest_path(game_root).read_text(encoding="utf-8"))
        if cached.get("schema") == 2 and cached.get("asset_signature") == signature:
            out = []
            for item in cached["documents"]:
                entries = tuple(managed.ManagedTextEntry(e["key"], e["value"], e["line"], e.get("comment", "")) for e in item["entries"])
                out.append(ManagedDocumentSource(managed.ManagedTextDocument(item["name"], tuple(item["lines"]), entries), item["asset"], item["path_id"]))
            return out
    except (OSError, ValueError, KeyError, TypeError):
        pass
    try:
        import UnityPy
    except ImportError:
        return []
    out: list[ManagedDocumentSource] = []
    names: set[str] = set()
    for asset in unity_xuat.iter_unity_asset_files(game_root):
        try:
            env, _ = unity_xuat.unitypy_load_path(UnityPy, asset)
        except Exception:
            continue
        try:
            for obj in unity_xuat._objects_with_xor_stream_closed(env):
                if obj.type.name != "TextAsset":
                    continue
                payload = _read_textasset_payload(obj)
                if payload is None:
                    continue
                document = managed.parse_japanese_managed_document(payload)
                if document is None or document.name in names:
                    continue
                names.add(document.name)
                out.append(ManagedDocumentSource(document, str(asset.relative_to(game_root)).replace("\\", "/"), getattr(obj, "path_id", "?")))
        finally:
            stream = getattr(env, "_localai_xor_stream", None)
            if stream is not None:
                stream.close()
    payload = {"schema": 2, "asset_signature": signature, "documents": [
        {"name": item.document.name, "lines": list(item.document.lines),
         "entries": [{"key": e.key, "value": e.value, "line": e.line_index, "comment": e.comment} for e in item.document.entries],
         "asset": item.asset_path, "path_id": item.path_id} for item in out
    ]}
    manifest_path = _managed_manifest_path(game_root)
    manifest_path.parent.mkdir(parents=True, exist_ok=True)
    manifest_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return out


def _xuat_escape(value: str) -> str:
    import unity_xuat
    return unity_xuat.xuat_escape(value)


def stage_records(game_root: Path) -> dict:
    """Add complete Naninovel display keys to the normal prefill queue.

    Identity destinations are intentional: ``fill_dump`` recognizes them as
    pending. The file sorts before ``01_filled.txt``, so completed translations
    keep their normal precedence and no renderer heuristic is introduced.
    """
    import unity_xuat
    signature = _asset_signature(game_root)
    records = _records_from_manifest(game_root, signature)
    if records is None:
        records = collect_records(game_root, use_cache=False)
    folder = unity_xuat.text_dir(game_root)
    path = folder / STAGED_NAME
    old = unity_xuat.parse_xuat(path)
    mapping = dict(old)
    added = 0
    for record in records:
        if record.english_fallback:
            continue
        if record.source not in mapping:
            mapping[record.source] = record.source
            added += 1
    if records:
        unity_xuat.write_xuat(path, mapping, list(mapping))
    english_path = folder / "00_naninovel_english.txt"
    english = unity_xuat.parse_xuat(english_path)
    english_added = 0
    for record in records:
        if record.english_fallback and record.source not in english:
            english[record.source] = record.source
            english_added += 1
    if english:
        unity_xuat.write_xuat(english_path, english, list(english))
    manifest = {
        "schema": 3,
        "asset_signature": signature,
        "records": [
            {"scenario": r.scenario, "ids": list(r.record_ids), "source": r.source,
             "asset": r.asset_path, "path_id": r.path_id, "english_fallback": r.english_fallback}
            for r in records
        ],
    }
    # Only pure-Han scenario values can be legitimately identical in Chinese.
    # They still need a stable compiled statement ID and an explicit model
    # same-form response before the generic fill lifecycle accepts them.
    manifest["same_form_sources"] = {
        record.source: [f"{record.asset_path}#path_id={record.path_id}#naninovel_record={'|'.join(record.record_ids)}"]
        for record in records if not KANA_RE.search(record.source)
    }
    manifest.setdefault("same_form_accepted", [])
    manifest_path = _manifest_path(game_root)
    manifest_path.parent.mkdir(parents=True, exist_ok=True)
    manifest_path.write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    return {"records": len(records), "unique": len({r.source for r in records}), "staged": added,
            "english_records": [r for r in records if r.english_fallback], "english_staged": english_added,
            "path": str(path), "manifest": manifest, "record_objects": records}


def stage_managed_records(game_root: Path) -> dict:
    """Add formal Naninovel UI/name keys to the same normal prefill queue."""
    import unity_xuat
    documents = collect_managed_documents(game_root)
    records = [record for item in documents for record in managed.managed_locale_records(
        item.document, asset_path=item.asset_path, path_id=str(item.path_id)
    )]
    folder = unity_xuat.text_dir(game_root)
    path = folder / "00_naninovel_managed.txt"
    mapping = unity_xuat.parse_xuat(path)
    added = 0
    for record in records:
        if record.source not in mapping:
            mapping[record.source] = record.source
            added += 1
    if records:
        unity_xuat.write_xuat(path, mapping, list(mapping))
    # Give unity_xuat's pending/fill lifecycle a formally declared, ID-backed
    # source set for model-approved same-form values. This is metadata only;
    # it never promotes arbitrary loose Japanese text.
    manifest_path = _managed_manifest_path(game_root)
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        manifest = {"schema": 2, "asset_signature": _asset_signature(game_root), "documents": []}
    manifest["same_form_sources"] = {
        record.source: [f"{record.asset_path}#path_id={record.path_id}#naninovel_managed={record.document}:{record.record_id}"]
        for record in records if managed.is_managed_value_translatable(record.source)
    }
    manifest.setdefault("same_form_accepted", [])
    manifest_path.parent.mkdir(parents=True, exist_ok=True)
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return {"documents": documents, "records": records, "unique": len({r.source for r in records}), "staged": added}


def _candidate_community_roots(game_root: Path) -> list[Path]:
    configured = os.environ.get("HANHUA_NANINOVEL_LOCALIZATION", "").strip()
    if configured:
        return [Path(configured)]
    # LOCALAPPDATA is normally .../AppData/Local; Unity's persistent-data
    # parent is the sibling .../AppData/LocalLow, not Local/Low.
    local_app_data = Path(os.environ.get("LOCALAPPDATA", ""))
    local_low = local_app_data.parent / "LocalLow"
    if not local_low.is_dir():
        return []
    app_info = next(iter(game_root.glob("*_Data/app.info")), None)
    if app_info is None:
        return []
    try:
        company, product = app_info.read_text(encoding="utf-8-sig").splitlines()[:2]
    except (OSError, ValueError):
        return []
    # app.info is a build-authored company/product identity.  It is the same
    # pair Unity uses for persistentDataPath, unlike guessing from an EXE name.
    return [local_low / company / product / "Localization"]


def managed_ui_missing_cjk_diagnostics(game_root: Path, community_root: Path) -> list[dict[str, str]]:
    """Read actual TMP missing-glyph evidence without changing game state."""
    # ``Player-prev.log`` can belong to a build before a game update.  Retain
    # diagnostics already saved for this exact game identity, but do not seed a
    # newly changed build from that stale file.
    candidates = [game_root / "BepInEx" / "LogOutput.log", community_root.parent / "Player.log"]
    seen: set[tuple[str, str]] = set()
    found: list[dict[str, str]] = []
    for path in candidates:
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        for match in TMP_MISSING_GLYPH_RE.finditer(text):
            code = match.group("code").upper()
            try:
                char = chr(int(code, 16))
            except ValueError:
                continue
            if not CJK_RE.fullmatch(char):
                continue
            key = (match.group("font"), code)
            if key not in seen:
                seen.add(key)
                found.append({"font": key[0], "unicode": code, "path": str(path)})
    return found


def _remembered_managed_ui_missing_glyphs(state: dict, game_root: Path, observed: list[dict[str, str]]) -> dict[str, set[str]]:
    """Merge observed TMP gaps with this game's owned, asset-bound state."""
    remembered = state.get("managed_ui_missing_glyphs", {}) if state.get("game_identity") == _game_identity(game_root) else {}
    merged: dict[str, set[str]] = {}
    if isinstance(remembered, dict):
        for font, values in remembered.items():
            if isinstance(font, str) and isinstance(values, list):
                merged[font] = {str(code).upper() for code in values if re.fullmatch(r"[0-9A-Fa-f]{4,6}", str(code))}
    for item in observed:
        merged.setdefault(item["font"], set()).add(item["unicode"])
    return merged


def _template_info(path: Path) -> bool:
    try:
        lines = path.read_text(encoding="utf-8-sig").splitlines()
    except OSError:
        return False
    return lines[:2] == ["Author", "Font"]


def _load_state(root: Path) -> dict:
    try:
        data = json.loads((root / STATE_NAME).read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, json.JSONDecodeError):
        return {}


def _owned_hash_matches(path: Path, expected: str) -> bool:
    """Accept the pre-fix LF manifest only when CRLF is its sole difference."""
    data = path.read_bytes()
    if _sha(data) == expected:
        return True
    # Older output used a text-mode atomic writer but recorded logical LF text.
    # This narrowly migrates that exact representation; any substantive user
    # edit still differs after normalization and remains protected.
    return _sha(data.replace(b"\r\n", b"\n")) == expected


def _game_identity(game_root: Path) -> str:
    """Bind owned native files to a stable app identity, not volatile mtimes."""
    app_info = next(iter(game_root.glob("*_Data/app.info")), None)
    app_bytes = app_info.read_bytes() if app_info is not None and app_info.is_file() else b""
    layout = "|".join(sorted(path.name for path in game_root.glob("*_Data")))
    engine = "il2cpp" if (game_root / "GameAssembly.dll").is_file() else "mono_or_unknown"
    return _sha(app_bytes + f"\0{layout}\0{engine}".encode("utf-8"))


def _available_font() -> Path | None:
    fonts = Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts"
    for name in (FONT_NAME, "Deng.ttf"):
        preferred = fonts / name
        if preferred.is_file():
            return preferred
    return None


def _render_document(items: list[ScenarioRecord], translations: dict[str, str], accepted_same_form: set[str]) -> str:
    lines: list[str] = []
    for record in items:
        translated = translations.get(record.source, "").strip()
        # A missing/invalid model answer falls back to the original Japanese;
        # the engine remains valid and the runtime catch-up path can improve it.
        is_safe = (_english_fallback_is_safe(record.source, translated) if record.english_fallback
                   else _translation_is_safe(record.source, translated, accepted_same_form))
        if not is_safe:
            translated = record.source
        lines.extend((f"# {'|'.join(record.record_ids)}", f"; {record.source}", translated, ""))
    return "\n".join(lines)


def _translation_is_safe(source: str, translated: str, accepted_same_form: set[str] | None = None) -> bool:
    """Reject incomplete model replies before they reach a statement ID."""
    if not translated:
        return False
    if translated == source:
        return source in (accepted_same_form or set())
    # Pipes are Naninovel's placeholders for inline commands/expressions;
    # literal newlines and rich-text tags are likewise renderer syntax.
    if source.count("|") != translated.count("|") or source.count("\\n") != translated.count("\\n"):
        return False
    tags = re.findall(r"<[^>]+>", source)
    return all(translated.count(tag) >= tags.count(tag) for tag in set(tags))


def _english_fallback_is_safe(source: str, translated: str) -> bool:
    return _translation_is_safe(source, translated) and bool(re.search(r"[\u3400-\u9fff]", translated))


def _community_translations(game_root: Path) -> dict[str, str]:
    """Load ordinary XUnity maps, then the isolated verified-English queue.

    Generic pre-extraction can legitimately contain an identical English key
    with its original value.  The dedicated queue is more specific evidence,
    so it deliberately wins only for Naninovel's reader-verified fallbacks.
    """
    import unity_xuat

    folder = unity_xuat.text_dir(game_root)
    translations = unity_xuat.load_all_maps(folder)
    translations.update(unity_xuat.parse_xuat(folder / "00_naninovel_english.txt"))
    return translations


def _managed_translation_is_safe(source: str, translated: str, accepted_same_form: set[str] | None = None) -> bool:
    if not managed.translation_is_compatible(source, translated):
        return False
    if translated == source:
        # Only the existing, ID-backed Japanese StringTable mechanism may
        # explicitly accept a same-glyph model result; a random managed value
        # could be a character name or scene prose and must remain pending.
        return source in (accepted_same_form or set())
    # Native UI/name output is Chinese; residual kana means a partial/mixed
    # model answer. Rich-text tags are exempt because they are renderer syntax.
    visible = re.sub(r"<[^>]+>", "", translated)
    return not bool(re.search(r"[\u3040-\u30ff]", visible))


def community_pending(
    game_root: Path, records: list[ScenarioRecord] | None = None,
    managed_documents: list[ManagedDocumentSource] | None = None,
) -> list[str]:
    """Return scenario and managed native keys still unsafe for output."""
    import unity_xuat
    records = records if records is not None else collect_records(game_root)
    managed_documents = managed_documents if managed_documents is not None else collect_managed_documents(game_root)
    translations = _community_translations(game_root)
    _table_keys, accepted_same_form = unity_xuat.japanese_string_table_review(unity_xuat.text_dir(game_root))
    pending = [
        r.source for r in records
        if not (_english_fallback_is_safe(r.source, translations.get(r.source, "")) if r.english_fallback
                else _translation_is_safe(r.source, translations.get(r.source, ""), accepted_same_form))
    ]
    for document in managed_documents:
        title_fallbacks = managed.standard_title_menu_translations(document.document)
        for record in managed.managed_locale_records(document.document, asset_path=document.asset_path, path_id=str(document.path_id)):
            if record.record_id in title_fallbacks:
                continue
            if not _managed_translation_is_safe(record.source, translations.get(record.source, ""), accepted_same_form):
                pending.append(record.source)
    return list(dict.fromkeys(pending))


def requeue_unsafe_records(
    game_root: Path, records: list[ScenarioRecord], managed_documents: list[ManagedDocumentSource] | None = None,
) -> int:
    """Remove only generated bad entries so normal fill can translate them again.

    User glossaries and third-party dictionaries are intentionally untouched.
    The staged Naninovel identity file remains underneath these generated maps,
    turning each removed destination back into a normal pending fill key.
    """
    import unity_xuat
    pending = set(community_pending(game_root, records, managed_documents))
    if not pending:
        return 0
    folder = unity_xuat.text_dir(game_root)
    removed = 0
    for name in ("00_preextract.txt", "01_filled.txt"):
        path = folder / name
        mapping = unity_xuat.parse_xuat(path)
        changed = [source for source in pending if source in mapping]
        if not changed:
            continue
        for source in changed:
            mapping.pop(source, None)
        unity_xuat.write_xuat(path, mapping, list(mapping))
        removed += len(changed)
    return removed


def prepared_community(
    game_root: Path, records: list[ScenarioRecord] | None = None,
    managed_documents: list[ManagedDocumentSource] | None = None,
) -> dict:
    """Report only a complete, tool-owned native localization, never trust a foreign one."""
    roots = _candidate_community_roots(game_root)
    if len(roots) != 1:
        return {"ready": False, "reason": "no_unique_ejected_localization", "roots": [str(p) for p in roots]}
    root = roots[0]
    state = _load_state(root)
    files = state.get("files") if isinstance(state.get("files"), dict) else None
    if not files:
        return {"ready": False, "reason": "not_tool_owned", "root": str(root)}
    if state.get("game_identity") != _game_identity(game_root):
        return {"ready": False, "reason": "different_game_or_assets", "root": str(root)}
    for rel, expected in files.items():
        path = root / rel
        if not path.is_file() or not _owned_hash_matches(path, expected):
            return {"ready": False, "reason": "owned_file_was_edited", "root": str(root), "file": rel}
    info = root / "Info.txt"
    if not info.is_file() or not info.read_text(encoding="utf-8-sig").startswith(AUTHOR + "\n"):
        return {"ready": False, "reason": "info_not_owned", "root": str(root)}
    return {"ready": True, "root": str(root), "files": sorted(files), "pending": len(community_pending(game_root, records, managed_documents))}


def write_community_localization(
    game_root: Path, records: list[ScenarioRecord] | None = None,
    managed_documents: list[ManagedDocumentSource] | None = None,
) -> dict:
    """Write owned community documents only into an already-ejected location.

    Existing third-party localization (or manual edits to our prior files) is a
    hard stop. No saves, game assets, Info.txt with an established author, or
    foreign files are replaced or deleted.
    """
    roots = _candidate_community_roots(game_root)
    if len(roots) != 1:
        return {"status": "skipped", "reason": "no_unique_ejected_localization", "roots": [str(p) for p in roots]}
    root = roots[0]
    info = root / "Info.txt"
    text_root = root / "Text"
    explicit_target = bool(os.environ.get("HANHUA_NANINOVEL_LOCALIZATION", "").strip())
    # A wholly absent path is safe to initialize only after this module has
    # verified Naninovel records and derived the path from app.info. A partial
    # existing directory is somebody else's state and is left untouched.
    if root.exists() and (not info.is_file() or not text_root.is_dir()) and not explicit_target:
        return {"status": "skipped", "reason": "not_ejected", "root": str(root)}
    state = _load_state(root)
    scripts = text_root / "Scripts"
    if scripts.is_dir() and any(path.is_file() for path in scripts.rglob("*")) and not state:
        return {"status": "skipped", "reason": "third_party_scripts_present", "root": str(root)}
    if info.is_file() and not state and not _template_info(info):
        return {"status": "skipped", "reason": "third_party_info_present", "root": str(root)}
    records = records if records is not None else collect_records(game_root)
    if not records:
        return {"status": "skipped", "reason": "no_declared_japanese_naninovel_records", "root": str(root)}
    import unity_xuat
    translations = _community_translations(game_root)
    _table_keys, accepted_same_form = unity_xuat.japanese_string_table_review(unity_xuat.text_dir(game_root))
    managed_documents = managed_documents if managed_documents is not None else collect_managed_documents(game_root)
    observed_managed_font_failures = managed_ui_missing_cjk_diagnostics(game_root, root)
    managed_font_failures = _remembered_managed_ui_missing_glyphs(state, game_root, observed_managed_font_failures)
    missing_ui_codepoints = {code for values in managed_font_failures.values() for code in values}
    managed_ui_ascii_fallbacks = 0
    grouped: dict[str, list[ScenarioRecord]] = {}
    for record in records:
        grouped.setdefault(record.scenario, []).append(record)
    prior = state.get("files", {}) if isinstance(state.get("files"), dict) else {}
    rendered: dict[str, str] = {}
    for scenario, group in grouped.items():
        relative = _safe_scenario_path(scenario)
        assert relative is not None
        destination = scripts / relative
        rel = str(destination.relative_to(root)).replace("\\", "/")
        if destination.exists() and rel not in prior:
            return {"status": "skipped", "reason": "third_party_file_present", "root": str(root), "file": rel}
        if destination.exists() and not _owned_hash_matches(destination, prior.get(rel)):
            return {"status": "skipped", "reason": "owned_file_was_edited", "root": str(root), "file": rel}
        rendered[rel] = _render_document(group, translations, accepted_same_form)
    # Ejected managed documents are `; source` plus `ID: ` blank entries. Do
    # not adopt a third-party UI file: every recognized ID must still be blank.
    for item in managed_documents:
        rel = f"Text/{item.document.name}.txt"
        destination = root / rel
        allowed = {entry.key for entry in item.document.entries}
        if not allowed:
            continue
        if destination.is_file():
            current = destination.read_text(encoding="utf-8-sig")
            values = [match.group("value") for line in current.splitlines()
                      if (match := managed.ENTRY_RE.fullmatch(line))]
            is_owned = rel in prior and _owned_hash_matches(destination, prior[rel])
            if any(match.group("key") not in allowed for line in current.splitlines()
                   if (match := managed.ENTRY_RE.fullmatch(line))):
                continue
            if any(value.strip() for value in values) and not is_owned:
                # Existing translated UI not written by us is a third-party
                # localization; retain it and don't claim ownership.
                continue
        else:
            # First-run native setup: build the same simple ejected managed
            # text layout (comments plus blank ID values) from the declared
            # source document. No manual eject or language selection needed.
            current = "\n".join(f"; {entry.value}\n{entry.key}: " for entry in item.document.entries) + "\n"
        entry_by_id = {entry.key: entry for entry in item.document.entries}
        source_by_id = {entry.key: (entry.value or entry.comment) for entry in item.document.entries}
        title_fallbacks = managed.standard_title_menu_translations(item.document)
        out_lines = []
        for line in current.splitlines():
            match = managed.ENTRY_RE.fullmatch(line)
            if match is None:
                out_lines.append(line)
                continue
            entry = entry_by_id[match.group("key")]
            source = source_by_id[match.group("key")]
            translated = title_fallbacks.get(match.group("key"), translations.get(source, ""))
            using_ui_english_fallback = False
            if item.document.name.casefold().endswith("ui") and CJK_RE.search(translated):
                translation_codes = {f"{ord(char):04X}" for char in translated if CJK_RE.fullmatch(char)}
                if translation_codes.intersection(missing_ui_codepoints):
                    fallback = managed.ascii_ui_english_fallback(entry)
                    if fallback is not None:
                        translated = fallback
                        using_ui_english_fallback = True
                        managed_ui_ascii_fallbacks += 1
            # Preserve the ejected file's comments, IDs and whitespace; only a
            # compatible localized value replaces a confirmed blank template.
            old_value = match.group("value")
            # Empty title rows are officially paired with the immediate ASCII
            # English annotation rather than a Japanese value.  When an exact
            # missing-glyph diagnostic selected that annotation, it is itself
            # the verified render-safe source and must not be rejected by the
            # Japanese-source guard below.
            value = translated if (using_ui_english_fallback or _managed_translation_is_safe(source, translated, accepted_same_form)) else old_value
            out_lines.append(f"{match.group('key')}:{match.group('space')}{value}")
        rendered[rel] = "\n".join(out_lines) + "\n"
    # All collision checks happen before the first write. An explicitly
    # supplied empty target is an opt-in first-install path; an auto-detected
    # target must have been created from the build-authored app.info identity.
    root.mkdir(parents=True, exist_ok=True)
    text_root.mkdir(parents=True, exist_ok=True)
    if not info.exists():
        info.write_text("Author\nFont\n", encoding="utf-8", newline="\n")
    scripts.mkdir(parents=True, exist_ok=True)
    files: dict[str, str] = {}
    for rel, content in rendered.items():
        target = root / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        # Avoid a partial document while Naninovel reloads scripts, and avoid
        # touching an unchanged owned file (important for manual save reloads).
        current = target.read_text(encoding="utf-8") if target.is_file() else None
        if current != content:
            unity_xuat.write_utf8_atomic(target, content)
        # Hash physical bytes: the atomic writer may use platform newline
        # conversion, and ownership checks must compare like with like.
        files[rel] = _sha(target.read_bytes())
    font = _available_font()
    if _template_info(info) and font is not None:
        target_font = root / font.name
        if not target_font.exists():
            shutil.copy2(font, target_font)
        unity_xuat.write_utf8_atomic(info, f"{AUTHOR}\n{font.name}\n")
    elif _template_info(info):
        return {"status": "partial", "reason": "no_cjk_ttf", "root": str(root), "files": len(files)}
    unity_xuat.write_utf8_atomic(
        root / STATE_NAME,
        json.dumps({"schema": 3, "game_identity": _game_identity(game_root), "files": files,
                    "managed_ui_missing_glyphs": {font: sorted(values) for font, values in managed_font_failures.items()}}, ensure_ascii=False, indent=2) + "\n",
    )
    translated = sum(1 for r in records if (translations.get(r.source) or "").strip() not in {"", r.source})
    return {"status": "written", "root": str(root), "files": len(files), "records": len(records), "translated": translated,
            "managed_ui_ascii_fallback": managed_ui_ascii_fallbacks,
            "managed_ui_missing_glyphs": sum(len(values) for values in managed_font_failures.values())}
