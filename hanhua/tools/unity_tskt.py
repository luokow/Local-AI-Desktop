"""Read-only extractor for the TSKT StoryScriptAsset format used by Unity games."""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path
import struct
import re


COMMANDS = (
    "talkAppend", "BG", "Chara", "RemoveChara", "RemoveImage", "Image",
    "FrontendImage", "Sleep", "talk", "NoName", "Wait", "HideWindow",
    "Bgm", "StopBgm", "Sound", "Name", "SetChapter", "AllowInput",
)
TALK = {"talk", "talkAppend"}
JAPANESE_RUBY_RE = re.compile(
    r"\{[\u3400-\u9fff々〆ヶ]+:"
    r"(?P<reading>[\u3041-\u3096\u30a1-\u30fa\u30fc]+)\}"
)


def _i32(raw: bytes, pos: int) -> int:
    if pos + 4 > len(raw):
        raise ValueError("truncated i32")
    return struct.unpack_from("<i", raw, pos)[0]


def _align4(pos: int) -> int:
    return (pos + 3) & ~3


def _string(raw: bytes, pos: int) -> tuple[str, int]:
    size = _i32(raw, pos)
    pos += 4
    if size < 0 or pos + size > len(raw):
        raise ValueError("invalid TSKT string length")
    return raw[pos:pos + size].decode("utf-8"), _align4(pos + size)


def parse_storyscript_asset_raw(raw: bytes) -> list[dict]:
    """Strictly decode Unity's serialized StoryScriptAsset.

    Rejecting both truncated and trailing bytes prevents a coincidental binary
    field from being reported as a story script.
    """
    # MonoBehaviour header: GameObject PPtr(12), enabled/alignment(4), Script
    # PPtr(12), then m_Name.
    _, pos = _string(raw, 28)
    count = _i32(raw, pos)
    pos += 4
    if count < 0 or count > 1_000_000:
        raise ValueError("invalid statement count")

    rows = []
    for index in range(count):
        command_id = _i32(raw, pos)
        pos += 4
        parameter_count = _i32(raw, pos)
        pos += 4
        if not 0 <= command_id < len(COMMANDS):
            raise ValueError("invalid TSKT command")
        if parameter_count < 0 or parameter_count > 10_000:
            raise ValueError("invalid TSKT parameter count")

        values = []
        for _ in range(parameter_count):
            value, pos = _string(raw, pos)
            values.append(value)
        rows.append(
            {
                "index": index,
                "command": COMMANDS[command_id],
                "parameters": values,
            }
        )

    if pos != len(raw):
        raise ValueError("TSKT asset has trailing bytes")
    return rows


def _parameters(values: list[str]) -> dict[str, str]:
    return dict(zip(values[::2], values[1::2]))


def _han_only(text: str) -> bool:
    has_han = any("\u4e00" <= ch <= "\u9fff" for ch in text)
    has_kana = any("\u3040" <= ch <= "\u30ff" for ch in text)
    return has_han and not has_kana


def japanese_ruby_readings(text: str) -> set[str]:
    """Return readings only from the confirmed TSKT Japanese ruby grammar."""
    return {match.group("reading") for match in JAPANESE_RUBY_RE.finditer(text)}


@dataclass
class TsktResult:
    keys: set[str]
    sources: dict[str, set[str]]
    review_keys: dict[str, set[str]]
    ruby_readings: set[str]
    assets: list[dict]


def dump_tskt_story_assets(path: Path, *, unitypy_load) -> TsktResult:
    """Extract only positively identified TSKT assets; never raw-byte scan."""
    import UnityPy

    env, _ = unitypy_load(UnityPy, path)
    keys: set[str] = set()
    sources: dict[str, set[str]] = defaultdict(set)
    review: dict[str, set[str]] = defaultdict(set)
    ruby_readings: set[str] = set()
    assets: list[dict] = []
    try:
        for obj in env.objects:
            if obj.type.name != "MonoBehaviour":
                continue
            try:
                head = obj.parse_monobehaviour_head()
                script = head.m_Script.read()
                identity = (script.m_Namespace, script.m_ClassName)
                if identity != ("TSKT", "StoryScriptAsset"):
                    continue
                rows = parse_storyscript_asset_raw(obj.get_raw_data())
            except Exception:
                continue

            asset = {
                "path_id": str(obj.path_id),
                "name": head.m_Name,
                "statement_count": len(rows),
                "continuations": [],
            }
            current = None
            for row in rows:
                params = _parameters(row["parameters"])
                text = params.get("text")
                if row["command"] not in TALK or not text:
                    continue

                origin = f"{path.name}#path_id={obj.path_id}#statement={row['index']}"
                keys.add(text)
                sources[text].add(origin)
                if _han_only(text):
                    review[text].add(origin)
                ruby_readings.update(japanese_ruby_readings(text))

                if row["command"] == "talk":
                    current = {
                        "statement_indices": [row["index"]],
                        "segment_keys": [text],
                    }
                    asset["continuations"].append(current)
                elif current is not None:
                    current["statement_indices"].append(row["index"])
                    current["segment_keys"].append(text)
            assets.append(asset)
    finally:
        stream = getattr(env, "_localai_xor_stream", None)
        if stream is not None:
            stream.close()
    return TsktResult(keys, dict(sources), dict(review), ruby_readings, assets)
