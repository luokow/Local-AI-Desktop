"""Read the Local AI appearance contract for local review surfaces.

This module is deliberately read-only.  It accepts only the active Local AI
workspace's ``data/appearance.json`` (or an explicit QA file) and exposes
colors, never user artwork or icon-gallery paths.
"""

from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Any


PRESETS = ("pine", "coast", "lemon", "orbit", "folio", "cinema", "gilt", "monotype")
_SNAPSHOTS = {
    "pine": ("#183C35", "#F8F6EF", "#24624F"),
    "coast": ("#183954", "#F2F7FA", "#27648B"),
    "lemon": ("#F3BD30", "#FFFBEC", "#694309"),
    "orbit": ("#16192B", "#1D2136", "#BDACEB"),
    "folio": ("#36312E", "#F6F0E4", "#C96B45"),
    "cinema": ("#171717", "#252525", "#E45A4E"),
    "gilt": ("#151514", "#242321", "#F4CB75"),
    "monotype": ("#151515", "#FAFAFA", "#202020"),
}
_BRAND_FILES = {key: "Brand" + key.title() + ".png" for key in PRESETS}
_LEGACY = {"apricot": "lemon", "tempo": "gilt"}
_HEX = re.compile(r"^#[0-9a-fA-F]{6}$")
_SOURCE_PRESET = re.compile(
    r'new\("(?P<id>[a-z]+)"\s*,\s*"[^"]*"\s*,\s*"[^"]*"\s*,\s*'
    r'new\("(?P<rail>#[0-9A-Fa-f]{6})"\s*,\s*"(?P<canvas>#[0-9A-Fa-f]{6})"\s*,\s*"(?P<accent>#[0-9A-Fa-f]{6})"\)',
    re.DOTALL,
)


def _rgb(value: str) -> tuple[int, int, int]:
    return tuple(int(value[index : index + 2], 16) for index in (1, 3, 5))  # type: ignore[return-value]


def _hex(rgb: tuple[float, float, float]) -> str:
    return "#{:02X}{:02X}{:02X}".format(
        *(round(max(0, min(255, value))) for value in rgb)
    )


def _mix(source: str, target: str, amount: float) -> str:
    a, b = _rgb(source), _rgb(target)
    return _hex(tuple(left + (right - left) * amount for left, right in zip(a, b)))


def _linear(value: int) -> float:
    channel = value / 255.0
    return channel / 12.92 if channel <= 0.04045 else ((channel + 0.055) / 1.055) ** 2.4


def _luminance(value: str) -> float:
    red, green, blue = _rgb(value)
    return 0.2126 * _linear(red) + 0.7152 * _linear(green) + 0.0722 * _linear(blue)


def contrast(first: str, second: str) -> float:
    """WCAG contrast ratio, exported for consumers' own visual checks."""
    a, b = _luminance(first) + 0.05, _luminance(second) + 0.05
    return max(a, b) / min(a, b)


def _ink(background: str) -> str:
    base = "#1C1C1C" if len(set(_rgb(background))) == 1 else "#1C2328"
    return (
        "#FFFFFF"
        if _luminance(background) < 0.179
        else base
        if contrast(base, background) >= 4.5
        else "#000000"
    )


def _subtle(ink: str, background: str, amount: float, surface: str) -> str:
    while amount > 0:
        value = _mix(ink, background, amount)
        if contrast(value, background) >= 4.5 and contrast(value, surface) >= 4.5:
            return value
        amount -= 0.02
    return ink


def _selection(accent: str) -> str:
    amount = 0.0
    while amount <= 0.80:
        value = _mix(accent, "#000000", amount)
        if contrast("#FFFFFF", value) >= 4.5:
            return value
        amount += 0.04
    return "#000000"


def _colors(value: object) -> tuple[str, str, str] | None:
    if not isinstance(value, dict):
        return None
    lower = {str(key).lower(): item for key, item in value.items()}
    colors = tuple(
        str(lower.get(key, "")).upper() for key in ("rail", "canvas", "accent")
    )
    return colors if all(_HEX.fullmatch(item) for item in colors) else None


def _active_workspace() -> Path | None:
    try:
        # Match AppPaths.Discover. An isolated review must never inherit another user's theme.
        override = os.environ.get("QWEN_LOCAL_CHAT_ROOT", "").strip()
        if override:
            root = Path(override)
            return root.resolve(strict=True) if root.is_absolute() and root.is_dir() else None
        user = os.environ.get("LOCAL_AI_USER_ROOT", "").strip()
        folder = Path(user) if user else Path(os.environ.get("LOCALAPPDATA", "")) / "Local AI"
        pointer = folder / "workspace.txt"
        if user and not pointer.is_file():
            return (folder / "local-chat").resolve(strict=True)
        value = Path(pointer.read_text(encoding="utf-8-sig").strip())
        return value.resolve(strict=True) if value.is_dir() else None
    except (OSError, ValueError):
        return None


def _source_presets(workspace: Path | None) -> dict[str, tuple[str, str, str]]:
    """Use only the active workspace's checked-in catalog; snapshots cover installers."""
    if workspace is None:
        return {}
    source = workspace / "src/QwenLocalChat.Core/AppearancePreferences.cs"
    try:
        text = source.read_text(encoding="utf-8-sig")
    except OSError:
        return {}
    found = {
        match["id"]: tuple(match[key].upper() for key in ("rail", "canvas", "accent"))
        for match in _SOURCE_PRESET.finditer(text)
    }
    return {key: value for key, value in found.items() if key in PRESETS}


def _trusted_icon(icon_id: object) -> str:
    if not isinstance(icon_id, str) or icon_id not in _BRAND_FILES:
        return ""
    root = Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "Local AI" / "Assets"
    candidate = root / _BRAND_FILES[icon_id]
    try:
        resolved = candidate.resolve(strict=True)
        if resolved.parent == root.resolve(strict=True) and resolved.is_file():
            return str(resolved)
    except OSError:
        pass
    return ""


def _config_path(path: Path | None) -> tuple[Path | None, Path | None]:
    if path is not None:
        return Path(path), None
    workspace = _active_workspace()
    return (workspace / "data/appearance.json" if workspace else None), workspace


def read_theme(path: Path | None = None) -> dict[str, str]:
    """Return the effective Local AI palette in ``#RRGGBB`` form.

    ``path`` exists solely for QA injection.  It is read as an appearance JSON
    file and never grants access to its adjacent artwork or icon folders.
    """
    config_path, workspace = _config_path(path)
    data: dict[str, Any] = {}
    if config_path is not None:
        try:
            parsed = json.loads(config_path.read_text(encoding="utf-8-sig"))
            if isinstance(parsed, dict):
                data = parsed
        except (OSError, ValueError, json.JSONDecodeError):
            pass
    fields = {str(key).lower(): value for key, value in data.items()}
    selected = fields.get("paletteid", "pine")
    selected = selected.lower() if isinstance(selected, str) else "pine"
    selected = _LEGACY.get(selected, selected)
    saved = fields.get("saved", [])
    saved_entry = (
        next(
            (
                item
                for item in saved
                if isinstance(item, dict)
                and str(item.get("id", "")).lower() == selected
            ),
            None,
        )
        if isinstance(saved, list)
        else None
    )
    saved_fields = (
        {str(key).lower(): value for key, value in saved_entry.items()}
        if isinstance(saved_entry, dict)
        else {}
    )
    source = _source_presets(workspace)
    colors = _colors(saved_fields.get("colors"))
    if colors is None and selected == "custom":
        colors = _colors(fields.get("customcolors"))
    if colors is None and selected in PRESETS:
        colors = source.get(selected, _SNAPSHOTS[selected])
    if colors is None:
        selected, colors = "pine", source.get("pine", _SNAPSHOTS["pine"])
    rail, canvas, accent = colors
    dark = _luminance(canvas) < 0.179
    ink = _ink(canvas)
    surface = (
        _mix(canvas, "#FFFFFF", 0.06)
        if dark and contrast("#FFFFFF", _mix(canvas, "#FFFFFF", 0.06)) >= 4.5
        else (_mix(canvas, "#000000", 0.06) if dark else _mix(canvas, "#FFFFFF", 0.60))
    )
    raised = (
        _mix(canvas, "#FFFFFF", 0.09)
        if dark and contrast("#FFFFFF", _mix(canvas, "#FFFFFF", 0.09)) >= 4.5
        else (_mix(canvas, "#000000", 0.09) if dark else _mix(canvas, "#FFFFFF", 0.76))
    )
    muted = _subtle(ink, canvas, 0.40 if dark else 0.36, raised)
    rail_text = _ink(rail)
    grayscale = (
        len(set(_rgb(rail))) == len(set(_rgb(canvas))) == len(set(_rgb(accent))) == 1
    )
    rail_selected = (
        _mix(rail, rail_text, 0.18) if grayscale else _mix(accent, rail, 0.78)
    )
    if contrast(rail_text, rail_selected) < 4.5:
        rail_selected = rail
    rail_muted = _subtle(rail_text, rail, 0.24, rail_selected)
    icon_id = saved_fields.get("iconid") if saved_entry else fields.get("iconid")
    if not icon_id or icon_id == "auto":
        icon_id = selected if selected in PRESETS else ""
    return {
        "id": selected,
        "rail": rail,
        "canvas": canvas,
        "accent": accent,
        "ink": ink,
        "muted": muted,
        "surface": surface,
        "raised": raised,
        "border": _mix(ink, canvas, 0.84 if dark else 0.87),
        "rail_text": rail_text,
        "rail_muted": rail_muted,
        "rail_selected": rail_selected,
        "accent_text": _ink(accent),
        "accent_ink": accent if contrast(accent, canvas) >= 4.5 else ink,
        "selection": _selection(accent),
        "selection_text": "#FFFFFF",
        "icon": _trusted_icon(icon_id),
    }
