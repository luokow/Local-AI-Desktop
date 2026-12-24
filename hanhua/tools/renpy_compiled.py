"""Translate released Ren'Py games whose story is only available as .rpyc.

The reader never unpickles or executes game data. It reads the documented RPYC2
slot directory, inflates each slot, and interprets a deliberately small,
data-only pickle subset into inert nodes. It reads Say, Menu, English
TranslateString and static Screen Language text controls. Translation uses a
source .rpy overlay in a copied game.
"""
from __future__ import annotations

import ast
import json
import hashlib
import pickletools
import re
import struct
import shutil
import zlib
from pathlib import Path

RPYC2 = b"RENPY RPC2"
# Native releases normally contain English, while Japanese releases contain
# kana.  Do not treat Chinese-only text as a source candidate: that is often
# an already-localized release rather than text requiring Chinese translation.
SOURCE_LANGUAGE = re.compile(r"[A-Za-z\u3040-\u30ff]")
CJK = re.compile(r"[\u4e00-\u9fff]")
CJK_RUN = re.compile(r"[\u3000-\u303f\u3400-\u9fff\uff00-\uffef]+")
VENDOR_FONT = Path(__file__).with_name("vendor") / "noto-cjk" / "NotoSansCJKsc-Regular.otf"
VENDOR_LICENSE = VENDOR_FONT.with_name("LICENSE")
CONTROL = re.compile(r"(?:^\s*(?:renpy\.|config\.|voice |play |show |scene |call |jump |return\b)|res://|\.(?:png|jpg|jpeg|webm|ogg|wav|mp3)$)", re.I)
TAG = re.compile(r"\{[^}]+\}|\[[^\]]+\]")
METADATA = {"version", "key", "unlocked", "deferred_parse_errors", "block", "language", "english", "old", "new", "name", "filename", "linenumber", "next", "priority", "items", "expression", "script/source"}
CHINESE_LAYERS = {"chinese", "schinese", "simplified_chinese", "zh_hans", "zh-cn"}


def _game(path: Path | str) -> Path | None:
    root = Path(path).resolve()
    if root.is_file():
        root = root.parent
    for candidate in (root, root / "game"):
        if candidate.is_dir() and (any(candidate.glob("*.rpyc")) or any(candidate.glob("*.rpa"))):
            return candidate
    return None


def _slots_from_bytes(raw: bytes, label: str) -> list[bytes]:
    chunks: list[bytes] = []
    if raw.startswith(RPYC2):
        position = len(RPYC2)
        while position + 12 <= len(raw):
            slot, start, length = struct.unpack_from("<III", raw, position)
            position += 12
            if slot == 0:
                break
            if not start or not length or start + length > len(raw):
                raise ValueError(f"{label} 的 RPYC2 数据范围无效。")
            chunks.append(zlib.decompress(raw[start:start + length]))
    else:
        chunks.append(zlib.decompress(raw))
    return chunks


def _slots(path: Path) -> list[bytes]:
    return _slots_from_bytes(path.read_bytes(), path.name)


def _strings_bytes(raw: bytes, label: str) -> list[str]:
    values: list[str] = []
    for payload in _slots_from_bytes(raw, label):
        values.extend(_dialogue_from_pickle(payload))
    return values


def _strings(path: Path) -> list[str]:
    return _strings_bytes(path.read_bytes(), path.name)


class _Node:
    def __init__(self, cls: str, args: tuple[object, ...] = ()) -> None:
        self.cls = cls
        self.args = args
        self.state: object = {}
        self.mapping: dict[object, object] = {}


_MARK = object()


def _pop_mark(stack: list[object]) -> list[object]:
    index = len(stack) - 1
    while index >= 0 and stack[index] is not _MARK:
        index -= 1
    if index < 0:
        raise ValueError("Ren'Py 编译数据的容器边界无效。")
    values = stack[index + 1:]
    del stack[index:]
    return values


def _pickle_data(payload: bytes) -> object:
    """Interpret the data-only subset Ren'Py uses, without calling pickle APIs."""
    stack: list[object] = []
    memo: dict[int, object] = {}
    for opcode, argument, position in pickletools.genops(payload):
        name = opcode.name
        if name in {"PROTO", "FRAME"}:
            continue
        if name == "STOP":
            if len(stack) != 1:
                raise ValueError("Ren'Py 编译数据的栈未收束。")
            return stack[0]
        if name == "MARK": stack.append(_MARK)
        elif name == "NONE": stack.append(None)
        elif name == "NEWTRUE": stack.append(True)
        elif name == "NEWFALSE": stack.append(False)
        elif name in {"BININT", "BININT1", "BININT2", "INT", "LONG", "LONG1", "LONG4", "FLOAT", "BINFLOAT", "BINUNICODE", "SHORT_BINUNICODE", "UNICODE", "STRING", "BINSTRING", "SHORT_BINSTRING", "BINBYTES", "SHORT_BINBYTES"}: stack.append(argument)
        elif name == "EMPTY_LIST": stack.append([])
        elif name == "EMPTY_DICT": stack.append({})
        elif name == "EMPTY_TUPLE": stack.append(())
        elif name == "GLOBAL": stack.append("global:" + argument.replace(" ", ".", 1))
        elif name in {"BINPUT", "LONG_BINPUT", "PUT"}: memo[int(argument)] = stack[-1]
        elif name == "MEMOIZE": memo[len(memo)] = stack[-1]
        elif name in {"BINGET", "LONG_BINGET", "GET"}: stack.append(memo[int(argument)])
        elif name == "TUPLE": stack.append(tuple(_pop_mark(stack)))
        elif name == "TUPLE1": stack[-1:] = [(stack[-1],)]
        elif name == "TUPLE2": stack[-2:] = [(stack[-2], stack[-1])]
        elif name == "TUPLE3": stack[-3:] = [(stack[-3], stack[-2], stack[-1])]
        elif name == "APPEND": stack[-2].append(stack.pop())  # type: ignore[union-attr]
        elif name == "APPENDS":
            values = _pop_mark(stack); target = stack[-1]
            if not isinstance(target, list):
                raise ValueError("Ren'Py 编译数据的列表无效。")
            target.extend(values)
        elif name == "SETITEMS":
            pairs = _pop_mark(stack); target = stack[-1]
            if len(pairs) % 2 or not isinstance(target, (dict, _Node)):
                raise ValueError(f"Ren'Py 编译数据的字典无效（opcode 偏移 {position}，目标 {type(target).__name__}）。")
            (target.mapping if isinstance(target, _Node) else target).update(zip(pairs[::2], pairs[1::2]))
        elif name == "SETITEM":
            value = stack.pop(); key = stack.pop(); target = stack[-1]
            if not isinstance(target, (dict, _Node)):
                raise ValueError(f"Ren'Py 编译数据的字典无效（opcode 偏移 {position}）。")
            (target.mapping if isinstance(target, _Node) else target)[key] = value
        elif name == "NEWOBJ":
            cls, args = stack[-2:]
            if not isinstance(cls, str) or not cls.startswith("global:") or not isinstance(args, tuple):
                raise ValueError("Ren'Py 编译数据包含不受支持的对象构造。")
            stack[-2:] = [_Node(cls[7:], args)]
        elif name == "REDUCE":
            cls, args = stack[-2:]
            if not isinstance(cls, str) or not cls.startswith("global:") or not isinstance(args, tuple):
                raise ValueError("Ren'Py 编译数据包含不受支持的归约。")
            stack[-2:] = [_Node(cls[7:], args)]
        elif name == "BUILD":
            state = stack.pop(); target = stack[-1]
            if not isinstance(target, _Node):
                raise ValueError("Ren'Py 编译数据对象状态无效。")
            target.state = state
        else:
            raise ValueError(f"Ren'Py 编译数据包含不支持的 {name} 操作。")
    raise ValueError("Ren'Py 编译数据缺少结束标记。")


def _walk(value: object, seen: set[int] | None = None):
    seen = seen if seen is not None else set()
    # Pickle memo entries can make AST next-pointers cyclic. Traversal is over
    # inert objects only, but still must not recurse forever on those cycles.
    if isinstance(value, (_Node, dict, list, tuple)):
        identity = id(value)
        if identity in seen:
            return
        seen.add(identity)
    if isinstance(value, _Node):
        yield value
        yield from _walk(value.args, seen)
        yield from _walk(value.state, seen)
        yield from _walk(value.mapping, seen)
    elif isinstance(value, dict):
        for key, item in value.items():
            yield from _walk(key, seen); yield from _walk(item, seen)
    elif isinstance(value, (list, tuple)):
        for item in value: yield from _walk(item, seen)


def _field(node: _Node, name: str) -> object | None:
    state = node.state
    if isinstance(state, dict):
        return state.get(name)
    if isinstance(state, tuple):
        for item in state:
            if isinstance(item, dict) and name in item:
                return item[name]
    return None


def _screen_literal(expression: object) -> str | None:
    """Return a static Screen Language string or ``_(...)`` string literal."""
    if not isinstance(expression, str):
        return None
    candidate = expression.strip()
    if candidate.startswith("_(") and candidate.endswith(")"):
        candidate = candidate[2:-1].strip()
    try:
        value = ast.literal_eval(candidate)
    except (SyntaxError, ValueError):
        return None
    return value if isinstance(value, str) else None


def _screen_strings_from_pickle(payload: bytes) -> list[str]:
    """Read only static captions from Ren'Py Screen Language 2 controls."""
    result: list[str] = []
    for node in _walk(_pickle_data(payload)):
        if node.cls != "renpy.sl2.slast.SLDisplayable" or _field(node, "name") not in {"textbutton", "text"}:
            continue
        positional = _field(node, "positional")
        if not isinstance(positional, list):
            continue
        for argument in positional:
            if not isinstance(argument, _Node) or argument.cls != "renpy.ast.PyExpr" or not argument.args:
                continue
            value = _screen_literal(argument.args[0])
            if value is not None:
                if _visible(value):
                    result.append(value)
                break
    return result


def _dialogue_from_pickle(payload: bytes) -> list[str]:
    result: list[str] = []
    root = _pickle_data(payload)
    for node in _walk(root):
        if node.cls == "renpy.ast.Say":
            what = _field(node, "what")
            if isinstance(what, str) and _visible(what): result.append(what)
        elif node.cls == "renpy.ast.Menu":
            items = _field(node, "items")
            if isinstance(items, list):
                for item in items:
                    if isinstance(item, tuple) and item and isinstance(item[0], str) and _visible(item[0]): result.append(item[0])
        elif node.cls == "renpy.ast.TranslateString" and _field(node, "language") == "english":
            value = _field(node, "new")
            if isinstance(value, str) and _visible(value): result.append(value)
    result.extend(_screen_strings_from_pickle(payload))
    return result


def _ui_strings_from_pickle(payload: bytes) -> list[str]:
    """Read only confirmed ``translate english strings`` destinations."""
    result: list[str] = []
    for node in _walk(_pickle_data(payload)):
        if node.cls == "renpy.ast.TranslateString" and _field(node, "language") == "english":
            value = _field(node, "new")
            if isinstance(value, str) and _visible(value):
                result.append(value)
    result.extend(_screen_strings_from_pickle(payload))
    return result


def _english_layer_has_chinese_ui(payload: bytes) -> bool:
    """Detect Chinese UI in an English layer without claiming story coverage.

    A shared UI can contain pure Han strings in an otherwise Japanese game, so
    this is deliberately only an ambiguity guard, never proof that the whole
    game is already Chinese.
    """
    for node in _walk(_pickle_data(payload)):
        if node.cls == "renpy.ast.TranslateString" and _field(node, "language") == "english":
            old = _field(node, "old")
            if isinstance(old, str) and CJK.search(old):
                return True
    return False


def _has_chinese_ui(game: Path, scripts: list[Path], archived: list[tuple[str, bytes]], prefer_english: bool) -> bool:
    if not prefer_english:
        return False
    for script in scripts:
        try:
            for payload in _slots(script):
                if _english_layer_has_chinese_ui(payload):
                    return True
        except (OSError, ValueError, zlib.error):
            continue
    for label, raw in archived:
        try:
            for payload in _slots_from_bytes(raw, label):
                if _english_layer_has_chinese_ui(payload):
                    return True
        except (OSError, ValueError, zlib.error):
            continue
    return False


def _native_story_is_readable(game: Path) -> bool:
    """True only when native story Say/Menu text is safely decoded.

    This differentiates a Japanese native story with shared Chinese UI from an
    opaque native script whose story language cannot be established.
    """
    native = [path for path in game.rglob("*.rpyc")
              if path.name != "common.rpyc" and "tl" not in {part.lower() for part in path.relative_to(game).parts}]
    try:
        for script in native:
            if _strings(script):
                return True
        for label, raw in _archive_scripts(game, False):
            if _strings_bytes(raw, label):
                return True
    except (OSError, ValueError, zlib.error):
        return False
    return False


def _visible(value: str) -> bool:
    plain = TAG.sub("", value).strip()
    return bool(
        2 <= len(plain) <= 600
        and plain.lower() not in METADATA
        and SOURCE_LANGUAGE.search(plain)
        and not CONTROL.search(plain)
        and "\\" not in plain
        and not plain.startswith(("game/", "store", "Image(", "Movie(", "script/"))
    )


def _compiled_scripts(game: Path) -> tuple[list[Path], bool]:
    """Select an English layer when present, otherwise native game scripts.

    A release can have its complete English story at ``game/script.rpyc`` or
    inside ``archive.rpa`` and no ``tl/english`` directory at all.  Prefer the
    explicit English translation layer, because the native bytecode may be in
    another encoding; otherwise use only non-``tl`` game scripts.  Engine-wide
    ``common.rpyc`` is deliberately excluded in both cases.
    """
    english = game / "tl" / "english"
    if english.is_dir():
        scripts = sorted(path for path in english.rglob("*.rpyc") if path.name != "common.rpyc")
        if scripts:
            return scripts, True
    scripts = [path for path in sorted(game.rglob("*.rpyc"))
               if path.name != "common.rpyc" and "tl" not in {part.lower() for part in path.relative_to(game).parts}]
    return scripts, False


def _registered_chinese_layer(game: Path) -> bool:
    for folder in (game / "tl").iterdir() if (game / "tl").is_dir() else ():
        if folder.name.lower() not in CHINESE_LAYERS:
            continue
        for script in folder.rglob("*.rpyc"):
            if script.name == "common.rpyc":
                continue
            try:
                for payload in _slots(script):
                    for node in _walk(_pickle_data(payload)):
                        for field in ("what", "new"):
                            value = _field(node, field)
                            if isinstance(value, str) and CJK.search(value):
                                return True
            except (OSError, ValueError, zlib.error):
                continue
    try:
        for label, raw in _archive_scripts(game, False, layers=CHINESE_LAYERS):
            for payload in _slots_from_bytes(raw, label):
                for node in _walk(_pickle_data(payload)):
                    for field in ("what", "new"):
                        value = _field(node, field)
                        if isinstance(value, str) and CJK.search(value):
                            return True
    except (OSError, ValueError, zlib.error):
        pass
    return False


def _archive_scripts(game: Path, prefer_english: bool, *, layers: set[str] | None = None) -> list[tuple[str, bytes]]:
    """Read candidate RPA bytecode from a v3 index without unpickling it."""
    scripts: list[tuple[str, bytes]] = []
    for archive in game.glob("*.rpa"):
        size_on_disk = archive.stat().st_size
        with archive.open("rb") as handle:
            header = handle.read(40)
        if not header.startswith(b"RPA-3.0 ") or size_on_disk < 40:
            continue
        index_offset = int(header[8:24], 16)
        key = int(header[25:33], 16)
        if not 40 <= index_offset < size_on_disk:
            raise ValueError(f"{archive.name} 的 RPA 索引偏移无效。")
        with archive.open("rb") as handle:
            handle.seek(index_offset)
            index = _pickle_data(zlib.decompress(handle.read()))
        if not isinstance(index, dict):
            raise ValueError(f"{archive.name} 的 RPA 索引不是文件映射。")
        for name, entries in index.items():
            if isinstance(name, bytes):
                name = name.decode("utf-8", "strict")
            if not isinstance(name, str):
                continue
            normalized = name.removeprefix("game/")
            is_english = normalized.startswith("tl/english/")
            is_native = "tl/" not in normalized.lower()
            is_requested_layer = any(normalized.lower().startswith(f"tl/{layer}/") for layer in layers) if layers else False
            wanted = is_requested_layer if layers is not None else (is_english if prefer_english else is_native)
            if not normalized.endswith(".rpyc") or normalized.endswith("common.rpyc") or not wanted:
                continue
            if not isinstance(entries, list) or len(entries) != 1 or not isinstance(entries[0], tuple) or len(entries[0]) < 2:
                raise ValueError(f"{archive.name} 的 {name} 资源分段不受支持。")
            offset, size, *prefix = entries[0]
            if not isinstance(offset, int) or not isinstance(size, int):
                raise ValueError(f"{archive.name} 的 {name} 资源索引无效。")
            offset ^= key; size ^= key
            if offset < 0 or size < 0 or offset + size > index_offset:
                raise ValueError(f"{archive.name} 的 {name} 资源范围无效。")
            with archive.open("rb") as handle:
                handle.seek(offset)
                payload = handle.read(size)
            if len(payload) != size:
                raise ValueError(f"{archive.name} 的 {name} 资源读取不完整。")
            if prefix and isinstance(prefix[0], bytes):
                payload = prefix[0] + payload
            scripts.append((f"{archive.name}:{normalized}", payload))
    return scripts


def _available_scripts(game: Path) -> tuple[list[Path], list[tuple[str, bytes]], bool]:
    """Resolve loose/archive candidates with the same English-first policy."""
    scripts, prefer_english = _compiled_scripts(game)
    english_archive = _archive_scripts(game, True)
    has_english = prefer_english or bool(english_archive)
    if not has_english:
        return scripts, _archive_scripts(game, False), False
    english_scripts = scripts if prefer_english else []
    english_paths = {
        path.relative_to(game / "tl" / "english").as_posix()
        for path in english_scripts
    }
    english_paths.update(_language_relative(label.split(":", 1)[1], "english") for label, _ in english_archive)
    native = [path for path in sorted(game.rglob("*.rpyc"))
              if path.name != "common.rpyc" and "tl" not in {part.lower() for part in path.relative_to(game).parts}
              and path.relative_to(game).as_posix() not in english_paths]
    native_archive = [(label, payload) for label, payload in _archive_scripts(game, False)
                      if label.split(":", 1)[1] not in english_paths]
    return [*english_scripts, *native], [*english_archive, *native_archive], True


def _script_stem(label: str) -> str:
    """Return the source-file stem for a loose or archived language script."""
    relative = label.split(":", 1)[-1]
    return Path(relative).stem


def _language_relative(path: str, language: str) -> str:
    """Map a translation-layer path to the original game's relative path."""
    prefix = f"tl/{language.lower()}/"
    normalized = path.removeprefix("game/")
    return normalized[len(prefix):] if normalized.lower().startswith(prefix) else normalized


def visible_sources(path: Path | str, *, skip_stems: set[str] | None = None) -> list[str]:
    game = _game(path)
    if game is None:
        return []
    scripts, archived, prefer_english = _available_scripts(game)
    source: list[str] = []
    excluded = skip_stems or set()
    for script in scripts:
        if script.stem in excluded:
            continue
        try:
            source.extend(value for value in _strings(script) if _visible(value))
        except (ValueError, zlib.error):
            continue
    loose_names = {script.relative_to(game).as_posix() for script in scripts if script.stem not in excluded}
    for label, raw in archived:
        entry_name = label.split(":", 1)[1]
        if _script_stem(entry_name) not in excluded and entry_name not in loose_names:
            try:
                source.extend(value for value in _strings_bytes(raw, label) if _visible(value))
            except (ValueError, zlib.error):
                continue
    return list(dict.fromkeys(source))


def _ui_sources(game: Path, skip_stems: set[str] | None = None) -> set[str]:
    scripts, archived, _ = _available_scripts(game)
    excluded = skip_stems or set()
    result: set[str] = set()
    for script in scripts:
        if script.stem not in excluded:
            try:
                for payload in _slots(script):
                    result.update(_ui_strings_from_pickle(payload))
            except (OSError, ValueError, zlib.error):
                continue
    loose_names = {script.relative_to(game).as_posix() for script in scripts if script.stem not in excluded}
    for label, raw in archived:
        entry_name = label.split(":", 1)[1]
        if _script_stem(entry_name) not in excluded and entry_name not in loose_names:
            try:
                for payload in _slots_from_bytes(raw, label):
                    result.update(_ui_strings_from_pickle(payload))
            except (OSError, ValueError, zlib.error):
                continue
    return result


def inspect(path: Path | str) -> dict:
    game = _game(path)
    if game is None:
        return {"outcome": "unsupported", "source_count": 0, "message": "未识别到 Ren'Py 编译版游戏目录。"}
    try:
        scripts, archived, prefer_english = _available_scripts(game)
    except (OSError, ValueError, zlib.error) as error:
        return {"outcome": "unsupported", "source_count": 0, "message": f"无法安全读取 Ren'Py RPA 索引。{error}"}
    if not scripts and not archived:
        return {"outcome": "unsupported", "source_count": 0,
                "message": "找到 Ren'Py 编译脚本，但未找到可安全识别的语言层或原生剧情脚本。"}
    try:
        source = visible_sources(game)
    except (OSError, ValueError, zlib.error) as error:
        return {"outcome": "unsupported", "source_count": 0, "message": f"无法安全读取 Ren'Py 编译文本。{error}"}
    chinese_ui = _has_chinese_ui(game, scripts, archived, prefer_english)
    if _registered_chinese_layer(game):
        return {"outcome": "unsupported", "source_count": 0,
                "message": "检测到已注册简中语言层且含中文文本；请先核对已有简中覆盖，未声称全作已汉化。",
                "language_layer": "english" if prefer_english else "native", "compiled_scripts": len(scripts) + len(archived)}
    if chinese_ui and not _native_story_is_readable(game):
        return {"outcome": "unsupported", "source_count": 0,
                "message": "检测到中文菜单，但未核实剧情覆盖；请先核对游戏语言。",
                "language_layer": "english", "compiled_scripts": len(scripts) + len(archived)}
    layer = "english" if prefer_english else "native"
    return {"outcome": "ready" if source else "unsupported", "source_count": len(source),
            "message": f"从 Ren'Py 编译版的{'英语语言层' if prefer_english else '原生剧情脚本'}静态读取到 {len(source)} 条可见文本。",
            "language_layer": layer, "locale": "en" if prefer_english else None,
            "compiled_scripts": len(scripts) + len(archived)}


def _overlay(mapping: dict[str, str], ui_mapping: dict[str, str], *, language: str | None = None) -> str:
    payload = json.dumps(mapping, ensure_ascii=False, separators=(",", ":"))
    ui_payload = json.dumps({source: _with_cjk_font(target) for source, target in ui_mapping.items()}, ensure_ascii=False, separators=(",", ":"))
    ui_block = """\ninit 999 python:
    _localai_language = %r
    _localai_ui = json.loads(%r)
    _localai_existing = renpy.game.script.translator.strings[_localai_language].translations
    for _localai_key, _localai_display in list(_localai_existing.items()):
        if _localai_display in _localai_ui:
            _localai_existing[_localai_key] = _localai_ui[_localai_display]
    for _localai_source, _localai_target in _localai_ui.items():
        if _localai_source not in _localai_existing:
            renpy.translation.add_string_translation(_localai_language, _localai_source, _localai_target, None)
""" % (language, ui_payload) if ui_mapping else ""
    return """# Generated by Local AI. The original .rpyc files are not modified.\ninit -999 python:\n    import json\n    _localai_compiled_map = json.loads(%r)\n    _localai_compiled_say_filter = config.say_menu_text_filter\n    def _localai_compiled_filter(value):\n        if _localai_compiled_say_filter is not None:\n            value = _localai_compiled_say_filter(value)\n        return _localai_compiled_map.get(value, value)\n    config.say_menu_text_filter = _localai_compiled_filter\n""" % payload + ui_block


def _with_cjk_font(value: str) -> str:
    """Tag prose CJK only; leave Ren'Py tags and interpolation untouched."""
    parts = re.split(r"(\{[^}]*\}|\[[^\]]*\])", value)
    for index in range(0, len(parts), 2):
        parts[index] = CJK_RUN.sub(lambda match: "{font=fonts/localai/NotoSansCJKsc-Regular.otf}" + match.group(0) + "{/font}", parts[index])
    return "".join(parts)


def _same_file(left: Path, right: Path) -> bool:
    return left.is_file() and right.is_file() and hashlib.sha256(left.read_bytes()).digest() == hashlib.sha256(right.read_bytes()).digest()


def write_translation(path: Path | str, mapping: dict[str, str], *, skip_stems: set[str] | None = None) -> dict:
    game = _game(path)
    if game is None:
        raise ValueError("未识别到 Ren'Py 编译版游戏目录。")
    allowed = set(visible_sources(game, skip_stems=skip_stems))
    if not mapping or mapping.keys() - allowed:
        raise ValueError("译表为空或包含当前编译语言层未识别的文本。")
    for source, target in mapping.items():
        if not isinstance(target, str) or not target.strip() or target == source:
            raise ValueError("译文为空或与原文相同。")
        if TAG.findall(source) != TAG.findall(target):
            raise ValueError("译文改变了 Ren'Py 文本标签或插值。")
    if not VENDOR_FONT.is_file() or not VENDOR_LICENSE.is_file():
        raise ValueError("缺少可分发 Noto CJK 字体或 OFL 许可证，未写入汉化层。")
    folder = game / "tl" / "localai_compiled"
    folder.mkdir(parents=True, exist_ok=True)
    font_folder = game / "fonts" / "localai"
    font_folder.mkdir(parents=True, exist_ok=True)
    target_font = font_folder / VENDOR_FONT.name
    target_license = font_folder / "LICENSE"
    if not _same_file(VENDOR_FONT, target_font):
        shutil.copyfile(VENDOR_FONT, target_font)
    if not _same_file(VENDOR_LICENSE, target_license):
        shutil.copyfile(VENDOR_LICENSE, target_license)
    overlay = folder / "localai_compiled_filter.rpy"
    ui_sources = _ui_sources(game, skip_stems)
    ui_mapping = {source: target for source, target in mapping.items() if source in ui_sources}
    _, _, prefer_english = _available_scripts(game)
    source = _overlay({key: _with_cjk_font(value) for key, value in mapping.items()}, ui_mapping,
                      language="english" if prefer_english else None)
    overlay.write_text(source, encoding="utf-8")
    if overlay.read_text(encoding="utf-8") != source:
        raise ValueError("Ren'Py 编译版汉化层写回校验失败。")
    return {"translated_count": len(mapping), "overlay": str(overlay), "language_layer": "english" if prefer_english else "native"}
