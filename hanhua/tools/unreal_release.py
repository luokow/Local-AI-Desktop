"""Route a packaged Unreal game with IoStore and optional companion Pak localization."""
from __future__ import annotations

import subprocess
from pathlib import Path

import unreal_iostore
import unreal_pak
import unreal_text


def _layout(root: Path, slot: str, files: list, mount: dict):
    """Project LocRes takes precedence for identities already localized by the game."""
    canonical = ["content", "localization", "game", slot, "game.locres"]
    matching = [entry for _, entry, _ in files if entry.casefold().split("/")[1:] == canonical]
    entry = matching[0] if len(matching) == 1 else None
    # Native FText can only augment a slot we know how to mount. Other
    # project/plugin targets still retain their normal Pak behavior.
    if mount["outcome"] == "existing_pak_only":
        return entry, [], mount["message"]
    if not entry or not slot.startswith("en"):
        return entry, [], "当前语言槽仅处理 Pak 内已注册的文本。"
    occupied = {(ns, key) for _, _, file in files for ns, key, _ in unreal_text.Table.read(file).refs}
    try:
        rows = [row for row in unreal_iostore.records(root) if (row[0], row[1]) not in occupied]
    except (ValueError, OSError, subprocess.SubprocessError) as exc:
        return entry, [], f"仅从 Pak 语言表提取。IoStore 提示：{exc}"
    return entry, rows, ""


def _select(root: Path, mapping: dict | None = None):
    _, loose_source, loose_zh = unreal_text._slot_files(root)
    if loose_source or loose_zh:
        raise ValueError("游戏还使用松散的本地化语言表，当前无法确认与发行包的加载顺序。")
    slot, files, chinese, work = unreal_pak._read(root)
    with work:
        if not files:
            if chinese:
                raise ValueError("伴随 Pak 已包含简中语言资源，请先在游戏中选择中文。")
            if any(entry.casefold().endswith("/game.locres") for _, entry in unreal_pak._entries(root)):
                raise ValueError("伴随 Pak 中已有 Game 语言表，未找到可安全合并的源语言槽。")
            if mapping is not None:
                return unreal_iostore.write_translation(root, mapping)
            return unreal_iostore.inspect(root), None
        mount = unreal_iostore.validate_mount(root)
        if mount["outcome"] == "unsupported" and not chinese:
            raise ValueError(mount["message"])
        entry, rows, note = _layout(root, slot, files, mount)
        if chinese:
            if mapping is not None:
                raise ValueError("伴随 Pak 已包含简中语言资源。")
            report = unreal_pak.inspect(root)
            if rows and report["outcome"] == "already_zh":
                report = {"outcome": "unsupported", "source_count": 0,
                          "message": "伴随 Pak 已有简中语言槽，尚未确认其中是否覆盖 IoStore 的其他文本。请先在游戏中选择中文。"}
            return report, []
        unreal_pak._overlay_layout(root, files)
        pak_sources = unreal_pak._strings(files)
        sources = list(dict.fromkeys([*pak_sources, *(source for _, _, source, _ in rows)]))
        if mapping is not None:
            extra_files = unreal_iostore.mapped_font_payloads(root, mapping) if rows else {}
            written = unreal_pak.write_translation(root, mapping, extra_entry=entry, extra_rows=rows, extra_files=extra_files)
            if mount["outcome"] == "ready":
                target = files[0][0].parent / "local-ai-hanhua_999_P.pak"
                unreal_iostore.finalize_overlay(root, target)
            return written
        return {"outcome": "ready" if sources else "unsupported", "source_count": len(sources), "locale": slot,
                "message": f"伴随 Pak 的 {slot} 语言表有 {len(pak_sources)} 条原文，IoStore 另补充 {len(sources)-len(pak_sources)} 条。{note}"}, sources


def inspect(root: Path) -> dict:
    try:
        report, _ = _select(root)
        return report
    except (ValueError, OSError, subprocess.SubprocessError) as exc:
        return {"outcome": "unsupported", "source_count": 0, "message": str(exc)}


def visible_sources(root: Path) -> list[str]:
    report, sources = _select(root)
    if report["outcome"] != "ready":
        return []
    return sources if sources is not None else unreal_iostore.visible_sources(root)


def write_translation(root: Path, mapping: dict[str, str]) -> int:
    return _select(root, mapping)
