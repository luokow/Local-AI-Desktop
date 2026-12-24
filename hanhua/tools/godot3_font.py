"""Install a generic Godot 3 CJK fallback only in translated v1 PCK copies."""
from __future__ import annotations

import re
from pathlib import Path

import godot_pck

_FONT_NAME = ".local_ai_hanhua/NotoSansCJKsc-Regular.otf"
_SCRIPT_NAME = ".local_ai_hanhua/godot3_cjk_fallback.gd"
_LICENSE_NAME = ".local_ai_hanhua/NotoSansCJKsc-OFL-LICENSE"
_AUTOLOAD_BASE = "LocalAIHanhuaCjkFallback"
_FONT_SOURCE = Path(__file__).parent / "vendor" / "noto-cjk" / "NotoSansCJKsc-Regular.otf"
_LICENSE_SOURCE = Path(__file__).parent / "vendor" / "noto-cjk" / "LICENSE"
_SCRIPT = '''extends Node

const CJK_DATA = preload("res://.local_ai_hanhua/NotoSansCJKsc-Regular.otf")
var patched_fonts = {}

func _ready():
	get_tree().connect("node_added", self, "_node_added")
	call_deferred("_patch_initial_tree", get_tree().root)

func _node_added(node):
	if node is Label or node is Button or node is RichTextLabel:
		call_deferred("_patch_control", node)

func _patch_initial_tree(node):
	_patch_control(node)
	for child in node.get_children():
		_patch_initial_tree(child)

func _patch_control(node):
	if node is RichTextLabel:
		for key in ["normal_font", "bold_font", "italics_font", "bold_italics_font", "mono_font"]:
			_patch_font(node, key, false)
	elif node is Label or node is Button:
		if _has_cjk(node):
			_patch_font(node, "font", false)

func _has_cjk(control):
	var value = control.bbcode_text if control is RichTextLabel and control.bbcode_enabled else control.text
	for character in value:
		if ord(character) >= 0x4e00 and ord(character) <= 0x9fff:
			return true
	return false

func _patch_font(control, key, rich_text):
	var original = control.get_font(key)
	if original is DynamicFont:
		var id = original.get_instance_id()
		if not patched_fonts.has(id):
			var probe = DynamicFont.new()
			probe.font_data = CJK_DATA
			probe.size = original.size
			original.extra_spacing_top = max(original.extra_spacing_top, int(ceil(probe.get_ascent() - original.get_ascent())))
			original.extra_spacing_bottom = max(original.extra_spacing_bottom, int(ceil(probe.get_descent() - original.get_descent())))
			original.add_fallback(CJK_DATA)
			patched_fonts[id] = true
		return
	var replacement = DynamicFont.new()
	replacement.font_data = CJK_DATA
	if original:
		replacement.size = max(12, original.get_height())
	else:
		replacement.size = 16
	control.add_font_override(key, replacement)
'''.encode("utf-8")


def _merge_autoload(path: Path) -> None:
    text = path.read_text(encoding="utf-8-sig") if path.exists() else ""
    candidate = _AUTOLOAD_BASE
    suffix = 2
    while re.search(rf"(?m)^{re.escape(candidate)}\s*=", text):
        candidate = f"{_AUTOLOAD_BASE}{suffix}"
        suffix += 1
    line = f'{candidate}="*res://{_SCRIPT_NAME}"\n'
    section = re.search(r"(?m)^\[autoload\]\s*$", text)
    if section:
        next_section = re.search(r"(?m)^\[.+\]\s*$", text[section.end():])
        point = section.end() + (next_section.start() if next_section else len(text) - section.end())
        text = text[:point] + ("" if text[:point].endswith("\n") else "\n") + line + text[point:]
    else:
        text += ("" if not text or text.endswith("\n") else "\n") + "\n[autoload]\n" + line
    path.write_text(text, encoding="utf-8")


def install_fallback(root: Path) -> None:
    """Add a self-contained Noto fallback and an autoload without changing author fonts."""
    font = _FONT_SOURCE.read_bytes()
    if not font.startswith(b"OTTO"):
        raise ValueError("内置 Noto CJK 字体不完整。")
    godot_pck.add_v1_resources(root, {_FONT_NAME: font, _SCRIPT_NAME: _SCRIPT,
                                      _LICENSE_NAME: _LICENSE_SOURCE.read_bytes()})
    _merge_autoload(root / "override.cfg")
