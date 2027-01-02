"""Identify supported Electron layouts and localize a separate game copy."""
from __future__ import annotations

import argparse
import ast
import json
import re
import shutil
import stat
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

TOOLS = Path(__file__).resolve().parent
sys.path.insert(0, str(TOOLS))
import local_qwen  # noqa: E402
import hinano_asar_inspect as hinano  # noqa: E402
import translate_direct  # noqa: E402

GAME = Path("resources") / "app" / "game"
I18N = GAME / "src" / "i18n.js"
VN = GAME / "content" / "vn"
ZH = re.compile(r"[\u4e00-\u9fff]")
JP = re.compile(r"[\u3040-\u30ff]")
CHAPTERS = tuple(f"ch{number}.json" for number in range(1, 7))


@dataclass(frozen=True)
class MenuEntry:
    values: tuple[str, str, str]


def emit(phase: str, **data: Any) -> None:
    local_qwen.emit("progress", phase, **data)


def resolve_root(path: Path) -> Path | None:
    root = path.resolve()
    if root.is_file(): root = root.parent
    if not root.is_dir(): return None
    def candidate(item: Path) -> bool:
        return ((item / I18N).is_file() and (item / VN).is_dir()
                or (item / "resources" / "app.asar").is_file())
    if candidate(root): return root
    hits = [item for item in root.iterdir() if item.is_dir() and candidate(item)]
    return hits[0] if len(hits) == 1 else None


def _string(text: str, offset: int) -> tuple[str, int] | None:
    if offset >= len(text) or text[offset] not in "\"'": return None
    quote, index, parts = text[offset], offset + 1, []
    while index < len(text):
        char = text[index]
        if char == "\\" and index + 1 < len(text): parts.append(text[index:index + 2]); index += 2; continue
        if char == quote:
            try:
                raw = text[offset:index + 1]
                if quote == '"': return json.loads(raw), index + 1
                return ast.literal_eval(raw), index + 1
            except (SyntaxError, ValueError): return None
        parts.append(char); index += 1
    return None


def _str_object_end(text: str) -> int | None:
    match = re.search(r"\bconst\s+STR\s*=\s*\{", text)
    if match is None: return None
    depth, index, quote, comment = 1, match.end(), "", ""
    while index < len(text):
        char = text[index]
        pair = text[index:index + 2]
        if comment == "line":
            if char in "\r\n": comment = ""
            index += 1; continue
        if comment == "block":
            if pair == "*/": comment = ""; index += 2; continue
            index += 1; continue
        if quote:
            if char == "\\": index += 2; continue
            if char == quote: quote = ""
            index += 1; continue
        if pair == "//": comment = "line"; index += 2; continue
        if pair == "/*": comment = "block"; index += 2; continue
        if char in "\"'": quote = char
        elif char == "{": depth += 1
        elif char == "}":
            depth -= 1
            if depth == 0: return index
        index += 1
    return None


def _without_comments(text: str) -> str:
    out, index, quote, comment = list(text), 0, "", ""
    while index < len(text):
        pair, char = text[index:index + 2], text[index]
        if comment == "line":
            if char in "\r\n": comment = ""
            else: out[index] = " "
            index += 1; continue
        if comment == "block":
            out[index] = " "
            if pair == "*/": out[index + 1] = " "; comment = ""; index += 2; continue
            index += 1; continue
        if quote:
            if char == "\\": index += 2; continue
            if char == quote: quote = ""
            index += 1; continue
        if pair == "//": out[index] = out[index + 1] = " "; comment = "line"; index += 2; continue
        if pair == "/*": out[index] = out[index + 1] = " "; comment = "block"; index += 2; continue
        if char in "\"'": quote = char
        index += 1
    return "".join(out)


def parse_menu(text: str) -> list[MenuEntry]:
    """Only accepts literal `key: ["en", "zh", "ja"]` menu triples."""
    start = re.search(r"\bconst\s+STR\s*=\s*\{", text)
    end = _str_object_end(text)
    if start is None or end is None: return []
    entries: list[MenuEntry] = []
    code = _without_comments(text)
    for match in re.finditer(r"(?:^|[,{\n])\s*[A-Za-z_$][\w$]*\s*:\s*\[", code):
        if match.end() <= start.end() or match.start() >= end: continue
        index = match.end(); values = []
        for number in range(3):
            while index < len(text) and text[index].isspace(): index += 1
            parsed = _string(text, index)
            if parsed is None: break
            value, index = parsed; values.append(value)
            while index < len(text) and text[index].isspace(): index += 1
            if number < 2:
                if index >= len(text) or text[index] != ',': break
                index += 1
        while index < len(text) and text[index].isspace(): index += 1
        if len(values) == 3 and index < len(text) and text[index] == ']': entries.append(MenuEntry(tuple(values)))
    return entries


def story_values(document: dict[str, Any]) -> list[str]:
    result: list[str] = []
    if isinstance(document.get("title"), str): result.append(document["title"])
    if isinstance(document.get("characters"), dict):
        result += [item["name"] for item in document["characters"].values() if isinstance(item, dict) and isinstance(item.get("name"), str)]
    if isinstance(document.get("labels"), dict):
        for commands in document["labels"].values():
            if isinstance(commands, list):
                result += [item["text"] for item in commands if isinstance(item, dict) and item.get("type") == "say" and isinstance(item.get("text"), str)]
    return result


def load_chapters(root: Path) -> list[list[str]]:
    chapters: list[list[str]] = []
    for name in CHAPTERS:
        try: document = json.loads((root / VN / name).read_text(encoding="utf-8-sig"))
        except (OSError, json.JSONDecodeError): continue
        if isinstance(document, dict): chapters.append(story_values(document))
    return chapters


def enough_chinese(values: list[str], japanese: list[str]) -> bool:
    if len(values) < 3 or len(values) != len(japanese): return False
    chinese = [value for value in values if ZH.search(value) and not JP.search(value)]
    changed = sum(left != right for left, right in zip(values, japanese))
    return len(chinese) >= max(3, len(values) * 2 // 3) and changed >= max(3, len(values) * 2 // 3)


def has_zh_mapping(text: str) -> bool:
    code = _without_comments(text)
    default = re.search(r"\bexport\s+let\s+lang\s*=\s*(['\"])zh\1\s*;", code)
    mapping = re.search(r"\bconst\s+LANG_IDX\s*=\s*\{\s*en\s*:\s*0\s*,\s*zh\s*:\s*1\s*,\s*ja\s*:\s*2\s*\}\s*;", code)
    return default is not None and mapping is not None


def finish(status: str, message: str, *, output: str, phase: str = "inspect", **extra: Any) -> int:
    print(json.dumps({"schema": 1, "status": status, "message": message, "output": output, **extra}, ensure_ascii=False))
    success = status in {"already_zh", "ready", "loose_inspect_only", "translated"}
    local_qwen.emit("done" if success else "error", phase, done=int(success), total=1, message=message, output=output, outcome=status)
    return 0 if success else 2


def localize_archive(root: Path, args: argparse.Namespace) -> int:
    archive = root / "resources" / "app.asar"
    info = hinano.inspect(archive)
    if info["outcome"] != "ready":
        return finish("unsupported", "这款 Electron 游戏的文本格式暂不支持。", output="")
    sources = list(dict.fromkeys(hinano.visible_sources(archive)))
    if not sources:
        return finish("unsupported", "未找到该版本可写回的菜单或剧情。", output="")
    if args.inspect_only:
        return finish("ready", f"可翻译的菜单和剧情原文共 {len(sources)} 条。", output="", source_count=len(sources))

    output = (args.output_dir or root.with_name(root.name + "-简中")).resolve()
    if output.exists() or output.is_relative_to(root) or root.is_relative_to(output):
        raise ValueError("请选择原游戏目录以外、尚不存在的副本路径。")
    allowed = set(sources)
    if args.translations:
        mapping = json.loads(args.translations.read_text(encoding="utf-8-sig"))
        if not isinstance(mapping, dict) or not mapping or mapping.keys() - allowed:
            raise ValueError("译表为空，或含有此版本未识别的原文。")
    else:
        from api_translation_work import translation_work, saved_mapping
        with translation_work(root, "electron", sources) as work:
            path = Path(work) / "translations.json"
            mapping = saved_mapping(path, sources)
            translate_direct.translate_mapping(mapping, path, engine="local" if args.local else "mt")
    if any(not isinstance(dst, str) or not dst.strip() or src == dst for src, dst in mapping.items()):
        raise ValueError("有原文尚未取得有效译文，未生成副本。")

    def exclude_archive(directory: str, names: list[str]) -> list[str]:
        folder = Path(directory)
        for name in names:
            path = folder / name
            if path.is_symlink() or getattr(path.lstat(), "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
                raise ValueError("游戏目录中含有外部链接，无法生成独立副本。")
        return ["app.asar"] if folder == archive.parent else []

    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output.parent, prefix=".local-ai-electron-") as work:
        copy = Path(work) / "game"
        emit("copy", message="正在生成独立游戏副本。")
        shutil.copytree(root, copy, ignore=exclude_archive)
        hinano.write_translated_copy(archive, copy / "resources" / "app.asar", mapping)
        copy.rename(output)
    return finish("translated", f"已写回并校验 {len(mapping)}/{len(sources)} 条菜单和剧情原文。", phase="copy",
                  output=str(output), translated_count=len(mapping), source_count=len(sources))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--local", action="store_true")
    parser.add_argument("--progress-jsonl", action="store_true")
    parser.add_argument("--inspect-only", action="store_true")
    parser.add_argument("--translations", type=Path, help="本地校订译表 JSON")
    parser.add_argument("--output-dir", type=Path, help="新游戏副本的目录")
    parser.add_argument("game")
    args = parser.parse_args(argv)
    local_qwen.enable_progress(args.progress_jsonl)
    try:
        root = resolve_root(Path(args.game))
        if root is None: return finish("unsupported", "未识别到受支持的 Electron 游戏目录。", output="")
        if (root / "resources" / "app.asar").is_file():
            return localize_archive(root, args)
    except (OSError, ValueError, KeyError, TypeError, RuntimeError) as error:
        return finish("unsupported" if args.inspect_only else "failed", f"Electron 游戏处理失败。{error}", output="")
    try: menu = parse_menu((root / I18N).read_text(encoding="utf-8-sig", errors="strict")); chapters = load_chapters(root)
    except UnicodeDecodeError: return finish("unsupported", "菜单或剧情不是 UTF-8 文本，未读取或写入。", output="")
    japanese_menu = [entry.values[2] for entry in menu]
    menu_zh = [entry.values[1] for entry in menu]
    story = [value for chapter in chapters for value in chapter]
    ja_chapters = []
    for name in CHAPTERS:
        try:
            document = json.loads((root / VN / "ja" / name).read_text(encoding="utf-8-sig"))
            ja_chapters.append(story_values(document) if isinstance(document, dict) else [])
        except (OSError, UnicodeDecodeError, json.JSONDecodeError): ja_chapters.append([])
    per_chapter = [enough_chinese(chapter, japanese) for chapter, japanese in zip(chapters, ja_chapters)]
    language_mapping = has_zh_mapping((root / I18N).read_text(encoding="utf-8-sig"))
    report = {"menu_entries": len(menu), "chapters": len(chapters), "story_slots": len(story), "language_mapping": language_mapping, "menu_has_chinese": enough_chinese(menu_zh, japanese_menu), "chapter_chinese": per_chapter, "story_has_chinese": len(per_chapter) == 6 and all(per_chapter)}
    emit("inspect", done=len(chapters), total=6, message="已读取 Electron 菜单和剧情结构")
    if len(menu) < 10 or len(chapters) != 6 or not story:
        return finish("unsupported", "菜单或六章剧情不符合已验证格式，未创建副本。", output="", **report)
    if report["language_mapping"] and report["menu_has_chinese"] and report["story_has_chinese"]:
        return finish("already_zh", "游戏已自带简体中文。", output=str(root), **report)
    if args.inspect_only:
        return finish("loose_inspect_only", "已识别解包游戏，但该格式仅支持预检。", output="", **report)
    return finish("unsupported", "Electron 写回尚未实现，未创建副本或修改游戏。", output="", **report)


if __name__ == "__main__":
    # Older desktop builds invoke this script directly for an Electron directory.
    from one_click_game_text import main as dispatch
    raise SystemExit(dispatch())
