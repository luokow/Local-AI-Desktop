"""Coordinate cold Unity asset writes with the live translation dictionary."""
from __future__ import annotations

import gc
import json
import os
import re
import subprocess
from pathlib import Path

import unity_native_scene as scene
import unity_native_font as fonts
import unity_xuat as xuat

ENGLISH_DICTIONARY = "03_native_english.txt"
REPORT = "native-preparation.json"


def read_manifest(root: Path) -> dict:
    path = xuat.text_dir(root) / scene.MANIFEST_NAME
    if not path.is_file():
        return {}
    return json.loads(path.read_text("utf-8"))


def english_sources(manifest: dict) -> list[str]:
    return list(dict.fromkeys(record["source"] for record in manifest.get("records", [])
                              if record.get("source_language") == "en"))


def english_prose(value: str) -> bool:
    """Only called for text displayed by a game identified as English."""
    if not 0 < len(value) <= 3200 or xuat.looks_jp(value):
        return False
    visible = scene.DISPLAY_TOKENS.sub(" ", value).strip()
    return (not re.search(r"[\x00-\x08\x0b\x0c\x0e-\x1f]|[/\\]\w+[/\\]", visible)
            and (len(re.findall(r"\b[A-Za-z]+(?:'[A-Za-z]+)?\b", visible)) >= 2
                 or bool(re.fullmatch(r"(?:[A-Z]?[a-z]+|[A-Z]{2,24})[.!?…]*", visible))))


def english_translation(source: str, value: str) -> bool:
    return bool(value and xuat.format_signature(source) is not None
                and scene._safe_translation(source, value, "en"))


def has_live_player(root: Path) -> bool:
    exe = xuat.find_game_exe(root)
    if exe is None:
        return False
    # The auto-launcher lock covers its own process. Also detect a player opened
    # from Explorer. Two games in different directories may have the same name.
    env = {**os.environ, "LOCALAI_CHECK_UNITY_EXE": str(exe.resolve())}
    script = (
        "$p=$env:LOCALAI_CHECK_UNITY_EXE; "
        "$n=[IO.Path]::GetFileNameWithoutExtension($p); "
        "$players=Get-Process -Name ([WildcardPattern]::Escape($n)) -ErrorAction SilentlyContinue; "
        "foreach($game in $players){if(!$game.Path -or $game.Path -eq $p){exit 10}}; exit 0"
    )
    result = subprocess.run(
        ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", script],
        env=env, capture_output=True, timeout=15, creationflags=subprocess.CREATE_NO_WINDOW,
    )
    return result.returncode != 0


def stage(root: Path, *, playing: bool) -> dict:
    if not playing:
        scene.discover(root)
    manifest = read_manifest(root)
    languages = {record.get("source_language") for record in manifest.get("records", [])}
    config = root / "BepInEx/config/AutoTranslatorConfig.ini"
    if not playing and languages == {"en"} and config.is_file():
        xuat.set_ini_key(config, "General", "FromLanguage", "en")
    return manifest


def publish(root: Path, manifest: dict, *, playing: bool) -> str:
    records = manifest.get("records", [])
    if not records:
        return ""
    if playing or has_live_player(root):
        return "游玩中的新译文先存入词库，退出游戏后自动写回已识别的场景。"
    folder = xuat.text_dir(root)
    translated = xuat.load_all_maps(folder)
    translated.update(xuat.parse_xuat(folder / ENGLISH_DICTIONARY))
    # UnityPy's file readers and serialized objects keep cyclic references.
    # On Windows an otherwise unreachable reader still prevents os.replace.
    gc.collect()
    result = scene.apply(root, translated)
    current = read_manifest(root)["records"]
    covered = [r for r in current if scene._safe_translation(r["source"], r["target"], r["source_language"])]
    result.update(recognized=len(records), covered=len(covered),
                  unique_covered=len({r["source"] for r in covered}))
    text = {record["source"]: record["target"] for record in covered}
    if text:
        try:
            result["fonts"] = fonts.prepare_game_fonts(root, sorted({r["container"] for r in records}), text)
            if result["fonts"]["applied_source_font_count"]:
                scene.reconcile_font_container_revisions(root)
        except fonts.NativeFontError as exc:
            result["fonts"] = {"applied_source_font_count": 0, "results": [], "reason": str(exc)}
    xuat.write_utf8_atomic(folder / REPORT, json.dumps(result, ensure_ascii=False, indent=2))
    message = f"已识别的 {len(records)} 处剧情和选项中，{len(covered)} 处已有中文，本次写回 {result['lines']} 处。"
    if text:
        message += (f"字体准备未完成：{result['fonts']['reason']}。" if result["fonts"].get("reason")
                    else f"本次为 {result['fonts']['applied_source_font_count']} 个源字体补入字形。")
    return message
