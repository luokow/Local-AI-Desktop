"""Conservative Unreal IoStore FText reader.

Read native text from the temporary legacy view emitted by retoc. Companion
Pak resources provide mount configuration and external project font faces.
The translated game copy receives a LocRes Pak with its matching IoStore pair.
"""
from __future__ import annotations

import shutil
import subprocess
import tempfile
import re
import json
from collections import Counter
from pathlib import Path, PurePosixPath
from typing import NamedTuple

import unreal_ftext
import unreal_iostore_fonts
import unreal_iostore_version
import unreal_pak
import unreal_text


_CACHE: dict[Path, tuple[tuple[tuple[str, int, int], ...], "_View"]] = {}
_MAX_FULL_CONVERSION_BYTES = 512 * 1024 * 1024
_VISIBLE_DIR_WORDS = ("ui", "umg", "widget", "dialog", "narrative", "story", "menu", "hud", "gamemode", "objective", "inventory", "quest")


class Record(NamedTuple):
    namespace: str
    key: str
    source: str
    asset: str


class _View:
    def __init__(self, paks: Path, project: str, containers, rows, fonts, dynamic_fonts):
        self.paks, self.project, self.containers, self.rows = paks, project, containers, rows
        self.fonts = fonts
        self.dynamic_fonts = dynamic_fonts
        self.faces = {}
        self.font_skipped = 0


def _retoc() -> Path:
    here = Path(__file__).resolve().parent
    for base in (here / "vendor" / "retoc", here):
        for name in ("retoc.exe", "retoc"):
            candidate = base / name
            if candidate.is_file():
                return candidate
    found = shutil.which("retoc")
    if found:
        return Path(found)
    raise ValueError("未找到 IoStore 读取器 retoc，无法读取 .utoc/.ucas。")


def _paks(root: Path) -> Path:
    choices = [item for item in (root / "Content/Paks", *root.glob("*/Content/Paks")) if item.is_dir()]
    if len(choices) != 1:
        raise ValueError("IoStore 目录必须唯一且符合 <项目>/Content/Paks 结构。")
    return choices[0]


def _containers(paks: Path) -> tuple[Path, ...]:
    if list(paks.glob("*.sig")):
        raise ValueError("发现带签名的 IoStore，当前不能安全生成覆盖包。")
    if any((paks / ("local-ai-hanhua_999_P" + ext)).exists() for ext in (".utoc", ".ucas")):
        raise ValueError("此副本已有 Local AI 中文补丁，请选择原游戏目录。")
    if any(not index.with_suffix(".ucas").is_file() for index in paks.glob("*.utoc")):
        raise ValueError("IoStore 缺少与索引配套的 .ucas 数据文件。")
    values = tuple(sorted(item for item in paks.glob("*.utoc") if item.with_suffix(".ucas").is_file()
                          and item.stem.casefold() != "global"))
    if not values:
        raise ValueError("未找到可配对的非全局 .utoc/.ucas。")
    return values


def _run(*args: str, cwd: Path) -> bytes:
    done = subprocess.run([str(_retoc()), *args], cwd=cwd, capture_output=True, timeout=180)
    if done.returncode:
        detail = done.stderr.decode("utf-8", "replace").strip() or done.stdout.decode("utf-8", "replace").strip()
        raise ValueError(f"IoStore 读取器未能读取该容器。{detail}")
    return done.stdout


def _mount_context(root: Path) -> tuple[Path, tuple[Path, ...], str]:
    paks = _paks(root)
    containers = _containers(paks)
    versions = set()
    for container in containers:
        report = _run("info", str(container), cwd=root).decode("utf-8", "replace")
        flags = next((line for line in report.splitlines() if "container_flags" in line.casefold()), "")
        if not flags or re.search(r"\b(encrypted|signed)\b", flags, re.IGNORECASE):
            raise ValueError("IoStore 容器标志未知，或使用了加密、签名。")
        version = next((line.strip() for line in report.splitlines() if line.strip().startswith("version:")), "")
        header = next((line.strip() for line in report.splitlines() if "container_header_version:" in line), "")
        if not version:
            raise ValueError("IoStore 容器版本未能确认。")
        versions.add((version, header))
    if len(versions) != 1:
        raise ValueError("IoStore 容器版本不一致或未能确认。")
    return paks, containers, report


def _player_asset(entry: str) -> bool:
    """Trust the converted package path, not the name of a copied game root."""
    parts = PurePosixPath(entry).parts
    return (len(parts) >= 3 and parts[0].casefold() != "engine" and parts[1].casefold() == "content"
            and entry.casefold().endswith(".uexp"))


def _manifest_filters(root: Path, paks: Path, work: Path) -> list[str]:
    """Return literal path substrings accepted by retoc v0.1.5's filter."""
    work.mkdir(parents=True, exist_ok=True)
    _run("manifest", str(paks), cwd=work)
    document = json.loads((work / "pakstore.json").read_text(encoding="utf-8"))
    paths: set[str] = set()
    for entry in document.get("oplog", {}).get("entries", []):
        for data in entry.get("packagedata", []):
            filename = data.get("filename", "").replace("\\", "/")
            parts = PurePosixPath(filename).parts
            folded = [part.casefold() for part in parts]
            if "content" not in folded or not filename.endswith(".uasset"):
                continue
            at = folded.index("content")
            if at == 0 or folded[at - 1] == "engine":
                continue
            for index in range(at + 1, len(parts) - 1):
                if any(word in folded[index] for word in _VISIBLE_DIR_WORDS):
                    paths.add("/".join(parts[:index + 1]) + "/")
                    break
            else:
                name = PurePosixPath(filename).stem.casefold()
                if any(word in name for word in _VISIBLE_DIR_WORDS) or name.startswith(("wbp_", "w_")):
                    # Literal file name is also a valid retoc substring and
                    # covers projects whose user-visible assets live in a
                    # custom/Chinese-named directory.
                    paths.add(PurePosixPath(filename).stem)
    return sorted(paths)


def _view(root: Path) -> _View:
    root = root.resolve()
    paks, containers, _ = _mount_context(root)
    dependencies = sorted(p for p in paks.iterdir() if p.suffix.lower() in {".utoc", ".ucas", ".pak"})
    fingerprint = tuple((str(p), p.stat().st_size, p.stat().st_mtime_ns) for p in dependencies)
    cached = _CACHE.get(root)
    if cached and cached[0] == fingerprint:
        return cached[1]
    with tempfile.TemporaryDirectory(prefix="local-ai-iostore-") as temporary:
        output = Path(temporary)
        rows: list[Record] = []
        fonts = {}
        dynamic_fonts = set()
        seen: set[tuple[str, str, str]] = set()
        def collect(folder: Path) -> None:
            for asset in folder.rglob("*.uexp"):
                entry = asset.relative_to(folder).as_posix()
                if not _player_asset(entry):
                    continue
                raw = asset.read_bytes()
                items = list(unreal_ftext._items(raw, entry))
                header = asset.with_suffix(".uasset")
                if header.is_file():
                    bindings, dynamic = unreal_iostore_fonts.widget_fonts({entry[:-5] + ".uasset": header.read_bytes(), entry: raw})
                    dynamic_fonts.update(dynamic)
                    for identity, family in bindings.items():
                        fonts.setdefault(identity, set()).add(family)
                for namespace, key, source, source_asset in items:
                    identity = (namespace, key, source)
                    if identity not in seen:
                        seen.add(identity)
                        rows.append(Record(namespace, key, source, source_asset))
        # retoc v0.1.5 uses literal `package_path.contains(filter)`, not glob
        # matching.  Derive exact directory substrings from its manifest.
        patterns = _manifest_filters(root, paks, output)
        for number, pattern in enumerate(patterns):
            part = output / str(number)
            # A UE5 project container can refer to ScriptObjects held by its
            # sibling global.utoc.  retoc accepts a Paks directory precisely
            # for that relationship and only discovers IoStore containers
            # there; it does not read the companion .pak.
            _run("to-legacy", "--no-shaders", "--filter", pattern, str(paks), str(part), cwd=root)
            collect(part)
        if not rows:
            size = sum(container.with_suffix(".ucas").stat().st_size for container in containers)
            if size > _MAX_FULL_CONVERSION_BYTES:
                raise ValueError("IoStore 未命中常见可见资产名，且容器超过 512 MiB；拒绝展开大型游戏。")
            all_assets = output / "all"
            _run("to-legacy", "--no-shaders", str(paks), str(all_assets), cwd=root)
            collect(all_assets)
        if not rows:
            raise ValueError("IoStore 未找到可核实的菜单、对话或叙事 Base FText；未读取旁边 Pak。")
        by_key: dict[tuple[str, str], str] = {}
        for row in rows:
            prior = by_key.setdefault((row.namespace, row.key), row.source)
            if prior != row.source:
                raise ValueError("IoStore FText 中同一命名空间和键对应了不同原文。")
        projects = {PurePosixPath(row.asset).parts[0] for row in rows}
        if len(projects) != 1:
            raise ValueError("IoStore 导出的 FText 分属多个项目根目录，拒绝生成覆盖包。")
        view = _View(paks, projects.pop(), containers, rows, fonts, dynamic_fonts)
        if fonts or dynamic_fonts:
            families = dynamic_fonts.union(*fonts.values())
            view.faces = _resolve_font_faces(root, view, families)
            excluded = {identity for identity, required in fonts.items() if not required.issubset(view.faces)}
            view.rows = [row for row in rows if (row.namespace, row.key) not in excluded]
            view.font_skipped = len(excluded)
            if not view.rows:
                raise ValueError("识别出的控件全部使用尚不能补中文字形的项目字体。")
        _CACHE[root] = (fingerprint, view)
        return view


def records(root: Path) -> list[Record]:
    """Return verified FText identities from IoStore only, without packaging."""
    return list(_view(root).rows)


def visible_sources(root: Path) -> list[str]:
    return list(dict.fromkeys(row.source for row in records(root)))


def inspect(root: Path) -> dict:
    try:
        view = _view(root)
        _overlay_contract(root, view)
        _zen_version(root, view.containers)
        values = list(dict.fromkeys(row.source for row in view.rows))
        font_note = f" 已保留 {view.font_skipped} 个无法确认中文字形的控件原文。" if view.font_skipped else ""
        substitution = any(mode == "substitute" for faces in view.faces.values() for _, _, mode in faces)
        if substitution:
            font_note += " 使用签名字体的控件缺少中文字形时，副本会改用 Noto 中文字体。"
        return {"outcome": "ready", "source_count": len(values), "locale": "en",
                "font_substitution": substitution,
                "message": f"从 Unreal IoStore 的菜单/对话 FText 中读取到 {len(values)} 条可写回原文。{font_note}"}
    except (OSError, ValueError, UnicodeError, subprocess.SubprocessError) as exc:
        return {"outcome": "unsupported", "source_count": 0, "message": str(exc)}


def validate_mount(root: Path) -> dict:
    """Preflight the verified native mount path without writing any files."""
    try:
        paks, containers, report = _mount_context(root)
        companions = [pak for pak in paks.glob("*.pak") if pak.is_file() and not pak.name.startswith("local-ai-hanhua_")]
        if len(companions) != 1:
            raise ValueError("无法唯一确认 IoStore 游戏的兼容 Pak 版本。")
        mount, version = unreal_pak._pack_info(root, companions[0])
        target = paks / "local-ai-hanhua_999_P.pak"
        if "version: ReplaceIoChunkHashWithIoHash" in report:
            return {"outcome": "ready", "target_pak": str(target), "mount": mount, "pak_version": version, "zen_version": "UE5_5"}
        if unreal_iostore_version.matches_ue51(root, report):
            return {"outcome": "ready", "target_pak": str(target), "mount": mount, "pak_version": version, "zen_version": "UE5_1"}
        if "version: PerfectHashWithOverflow" in report:
            return {"outcome": "existing_pak_only", "target_pak": str(target), "mount": mount, "pak_version": version,
                    "message": "旧 TOC 仅保留既有 Pak 本地化；native pair 尚未验证。"}
        return {"outcome": "unsupported", "message": "该 IoStore TOC 版本尚未验证 native 挂载。"}
    except (OSError, ValueError, UnicodeError, subprocess.SubprocessError) as exc:
        return {"outcome": "unsupported", "message": str(exc)}


def _validate_mapping(rows: list[Record], mapping: dict[str, str]) -> None:
    sources = {row.source for row in rows}
    if not mapping or set(mapping) - sources:
        raise ValueError("译表为空或含有未识别的 IoStore FText 原文。")
    for source, target in mapping.items():
        if (not isinstance(target, str) or not target.strip() or target == source or "\0" in target
                or Counter(unreal_text.PLACEHOLDER.findall(source)) != Counter(unreal_text.PLACEHOLDER.findall(target))):
            raise ValueError("译文未变化、为空、含空字符或改变了占位符。")


def _overlay_contract(root: Path, view: _View) -> tuple[Path, str, str]:
    target = view.paks / "local-ai-hanhua_999_P.pak"
    if target.exists() or target.with_suffix(".utoc").exists() or target.with_suffix(".ucas").exists():
        raise ValueError("汉化副本已包含同名 IoStore 覆盖，请由现有 LocRes 写入器合并 IoStore FText。")
    companions = [pak for pak in view.paks.glob("*.pak") if pak.is_file()]
    if len(companions) != 1:
        raise ValueError("无法唯一确认 IoStore 游戏的兼容 Pak 版本，拒绝生成覆盖包。")
    mount, version = unreal_pak._pack_info(root, companions[0])
    unreal_pak._stage_entry(f"{view.project}/Content/Localization/Game/en/Game.locres", mount)
    configs = ("Engine/Config/BaseGame.ini", f"{view.project}/Config/DefaultGame.ini")
    base, game = (unreal_pak._run(root, "get", str(companions[0]), path).decode("utf-8-sig", "replace")
                  for path in configs)
    if not unreal_ftext._configured(base, game):
        raise ValueError("无法确认该游戏会加载英语 Game 语言表。")
    return target, mount, version


def _zen_version(root: Path, containers: tuple[Path, ...]) -> str:
    report = _run("info", str(containers[0]), cwd=root).decode("utf-8", "replace")
    if "version: ReplaceIoChunkHashWithIoHash" in report:
        return "UE5_5"
    if unreal_iostore_version.matches_ue51(root, report):
        return "UE5_1"
    raise ValueError("该 IoStore TOC 版本尚未验证可生成可挂载的 native 汉化补丁。")


def _resolve_font_faces(root: Path, view: _View, families: set[str]) -> dict[str, list[tuple[str, bytes, str]]]:
    """Confirm independently which bound families can render translated text."""
    from unreal_font_glyphs import face_mode
    from fontTools.ttLib import TTLibError
    companions = unreal_pak._paks(root)
    if len(companions) != 1:
        return {}
    companion = companions[0]
    entries = set(unreal_pak._run(root, "list", str(companion)).decode("utf-8").splitlines())
    faces = {}
    with tempfile.TemporaryDirectory(prefix="local-ai-iostore-font-") as temporary:
        for index, family in enumerate(sorted(families)):
            if not family.startswith("/Game/"):
                continue
            package = unreal_pak._safe_entry(view.project + "/Content/" + family[6:])
            out = Path(temporary) / str(index)
            try:
                _run("to-legacy", "--no-shaders", "--filter", package, str(view.paks), str(out), cwd=root)
                header = (out / (package + ".uasset")).read_bytes()
            except (OSError, ValueError, subprocess.SubprocessError):
                continue
            if b"Default__Font\x00" not in header or b"FontFace\x00" not in header:
                continue
            referenced = set(re.findall(rb"/Game/([^\x00\r\n]{1,512})\x00", header))
            candidates = {unreal_pak._safe_entry(view.project + "/Content/" + ref.decode("utf-8") + ".ufont")
                          for ref in referenced if ref != family[6:].encode("utf-8")}
            if not candidates or not candidates.issubset(entries):
                continue
            styles = []
            try:
                for entry in sorted(candidates):
                    raw = unreal_pak._run(root, "get", str(companion), entry)
                    styles.append((entry, raw, face_mode(raw)))
            except (OSError, ValueError, TTLibError):
                continue
            faces[family] = styles
    return faces


def _font_payloads(root: Path, view: _View, mapping: dict[str, str]) -> dict[str, bytes]:
    """Extend only faces actually referenced by the selected translated controls."""
    characters = {}
    for ns, key, source, _ in view.rows:
        if source in mapping:
            for family in view.fonts.get((ns, key), ()):
                characters.setdefault(family, set()).update(mapping[source])
    for family in view.dynamic_fonts.intersection(view.faces):
        characters.setdefault(family, set()).update("".join(mapping.values()))
    faces = {}
    for family, chars in characters.items():
        for entry, raw, mode in view.faces[family]:
            faces.setdefault(entry, (raw, mode, set()))[2].update(chars)
    if not faces:
        return {}
    from unreal_font_glyphs import extend_glyphs, substitute_face
    vendor = Path(__file__).resolve().parent / "vendor/noto-cjk"
    result = {}
    for entry, (raw, mode, chars) in faces.items():
        build = substitute_face if mode == "substitute" else extend_glyphs
        data = build(raw, "".join(sorted(chars)), vendor / "NotoSansCJKsc-Regular.otf")
        if raw != data:
            result[entry] = data
    if result:
        result[view.project + "/Content/Localization/LocalAI-Font-OFL.txt"] = (vendor / "LICENSE").read_bytes()
    return result


def mapped_font_payloads(root: Path, mapping: dict[str, str]) -> dict[str, bytes]:
    return _font_payloads(root, _view(root), mapping)


def finalize_overlay(root: Path, target_pak: Path) -> Path:
    """Create a same-stem native mount pair for a finished LocRes Pak."""
    paks, containers, _ = _mount_context(root)
    if target_pak.parent.resolve() != paks.resolve() or not target_pak.is_file():
        raise ValueError("待完成的覆盖 Pak 不在已验证的 Content/Paks 目录。")
    target = target_pak.with_suffix(".utoc")
    if target.exists() or target.with_suffix(".ucas").exists():
        raise ValueError("同名 IoStore native 补丁已存在。")
    _run("to-zen", "--version", _zen_version(root, containers), str(target_pak), str(target), cwd=root)
    report = _run("info", str(target), cwd=root).decode("utf-8", "replace")
    if "container_flags" not in report or not target.with_suffix(".ucas").is_file():
        raise ValueError("IoStore native 补丁未生成完整 .utoc/.ucas 对。")
    return target


def write_translation(root: Path, mapping: dict[str, str]) -> int:
    """Write an isolated English Game.locres overlay when no other patch exists.

    Callers that already own an English Game LocRes should merge ``records``
    into that table instead; replacing it here could hide unrelated entries.
    """
    view = _view(root)
    _validate_mapping(view.rows, mapping)
    target, mount, version = _overlay_contract(root, view)
    payload = unreal_ftext._legacy([(r.namespace, r.key, r.source, r.asset) for r in view.rows], mapping)
    with tempfile.TemporaryDirectory(prefix="local-ai-iostore-overlay-") as temporary:
        stage = Path(temporary) / "overlay"
        entry = f"{view.project}/Content/Localization/Game/en/Game.locres"
        locres = stage / unreal_pak._stage_entry(entry, mount)
        locres.parent.mkdir(parents=True)
        locres.write_bytes(payload)
        fonts = _font_payloads(root, view, mapping)
        for path, data in fonts.items():
            destination = stage / unreal_pak._stage_entry(path, mount)
            destination.parent.mkdir(parents=True, exist_ok=True)
            destination.write_bytes(data)
        if unreal_text.Table.read(locres).version != 0:
            raise ValueError("生成的 IoStore FText LocRes 无法读回。")
        # UE IoStore games normally still mount numbered legacy patch Paks.
        # Use current repak metadata only to create a conventional overlay;
        # no text is read from any companion Pak.
        unreal_pak._run(root, "pack", "--mount-point", mount, "--version", version, str(stage), str(target))
        written = unreal_pak._run(root, "get", str(target), entry)
        if written != payload:
            raise ValueError("IoStore 覆盖 Pak 读回不一致。")
        for path, data in fonts.items():
            if unreal_pak._run(root, "get", str(target), path) != data:
                raise ValueError("IoStore 补丁字体资源读回不一致。")
        finalize_overlay(root, target)
    return len(mapping)
