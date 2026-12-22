"""Verify text selection follows Local AI's saved appearance palette.

The check intentionally reads a realized MessageInput instead of only looking
at App.xaml.  That catches the native fallback path that previously left the
Windows violet selection color in an otherwise recolored workspace.
"""
import argparse
import tempfile
import traceback
from pathlib import Path

from PIL import Image
import run
from footer_actions import reveal_preset


INPUT = "MessageInput"
SESSION = "selection-markdown"


def contrast_with_white(color: str) -> float:
    def channel(value: int) -> float:
        normalized = value / 255
        return normalized / 12.92 if normalized <= .04045 else ((normalized + .055) / 1.055) ** 2.4
    rgb = tuple(int(color[index:index + 2], 16) for index in (1, 3, 5))
    luminance = .2126 * channel(rgb[0]) + .7152 * channel(rgb[1]) + .0722 * channel(rgb[2])
    return 1.05 / (luminance + .05)


def observe_selected_input_pixels(client, screenshot: Path, selection: str) -> dict:
    """Confirm the captured native selection paint and selected white glyphs.

    The private desktop screenshot is passive.  It is captured after SelectAll
    through the control's own route, so this observes the rendered WinUI state
    without bringing a visible desktop window to the user's session.
    """
    bounds = client.req("rects")["bounds"][INPUT]
    scale = client.dpi / 96
    image = Image.open(screenshot).convert("RGB")
    left = max(0, round(bounds["x"] * scale))
    top = max(0, round(bounds["y"] * scale))
    right = min(image.width, round((bounds["x"] + bounds["w"]) * scale))
    bottom = min(image.height, round((bounds["y"] + bounds["h"]) * scale))
    pixels = list(image.crop((left, top, right, bottom)).get_flattened_data())
    expected = tuple(int(selection[index:index + 2], 16) for index in (1, 3, 5))
    selection_pixels = sum(pixel == expected for pixel in pixels)
    white_glyph_pixels = sum(min(pixel) >= 240 for pixel in pixels)
    if selection_pixels < 48:
        raise AssertionError(
            f"selection screenshot did not contain the realized native tint {selection}: "
            f"pixels={selection_pixels}, bounds={bounds}")
    if white_glyph_pixels < 12:
        raise AssertionError(
            f"selection screenshot did not contain readable selected text: "
            f"whitePixels={white_glyph_pixels}, bounds={bounds}")
    return {"selectionPixels": selection_pixels, "whiteGlyphPixels": white_glyph_pixels,
            "bounds": bounds, "scale": scale}


def seed_custom_palette(root: Path):
    run.put(root / "local-chat" / "data" / "appearance.json", {
        "PaletteId": "custom", "ArtworkId": "pine", "IconId": "pine",
        "CustomColors": {"Rail": "#2F2738", "Canvas": "#F7F1E6", "Accent": "#B34279"},
    })
    sessions_path = root / "local-chat" / "data" / "sessions.json"
    sessions = run.get(sessions_path)
    sessions["sessions"].append({
        "id": SESSION,
        "title": "选区主题验收",
        "createdAt": "2026-12-07T12:00:00+08:00",
        "updatedAt": "2026-12-07T12:00:00+08:00",
        "history": [
            {"role": "user", "content": "给一段带代码和表格的说明。"},
            {"role": "assistant", "content": "# 主题选区\n\n```csharp\nvar accent = \"主题色\";\n```\n\n| 区域 | 状态 |\n| --- | --- |\n| 正文 | 可选中 |"},
        ],
        "transcript": [
            {"label": "你", "text": "给一段带代码和表格的说明。"},
            {"label": "Qwen", "text": "# 主题选区\n\n```csharp\nvar accent = \"主题色\";\n```\n\n| 区域 | 状态 |\n| --- | --- |\n| 正文 | 可选中 |"},
        ],
    })
    run.put(sessions_path, sessions)


def read_realized_selection(client, screenshot: Path | None = None):
    # Keep the inspected input nonempty.  The session fixture exercises reading
    # surfaces while this draft makes the native selection pixels observable.
    client.set_value(INPUT, "验证输入框选区随主题变化")
    client.focus(INPUT)
    sample = client.text_selection_colors(INPUT)
    resources = sample["resources"]
    selection = sample["selectionHighlight"]
    if not selection:
        raise AssertionError(f"realized input has no SelectionHighlightColor: {sample}")
    if selection == "#FF0078D4":
        raise AssertionError(f"selection retained a Windows fallback blue: {sample}")
    if selection == "#FF8B5CF6":
        raise AssertionError(f"selection retained a Windows fallback violet: {sample}")
    if contrast_with_white(selection) < 4.5:
        raise AssertionError(f"selected text would be unreadable on the realized selection tint: {sample}")
    rich_text = client.rich_text_selection_colors()["text"]
    if len(rich_text) < 3:
        raise AssertionError(f"markdown, code, and table selection surfaces were not all realized: {rich_text}")
    unexpected = [item for item in rich_text
                  if item["selectionHighlight"] != selection]
    if unexpected:
        raise AssertionError(
            "a realized selectable Markdown/RichTextBlock bypassed the focused selection resource: "
            f"{unexpected}")
    sample["richTextBlocks"] = rich_text
    selected = client.select_text(INPUT)
    if selected["length"] == 0 or selected["selectedLength"] != selected["length"]:
        raise AssertionError(f"input SelectAll did not create a real text selection: {selected}")
    if screenshot:
        client.shot(screenshot)
        sample["screenshotObservation"] = observe_selected_input_pixels(client, screenshot, selection)
    sample["selectAll"] = selected
    return sample


def apply_preset(client, preset: str, screenshot: Path | None = None):
    client.click("SettingsButton")
    client.click("AppearanceSettingsSectionItem")
    identifier = "AppearancePreset" + preset.capitalize()
    reveal_preset(client, identifier)
    client.req("scroll-into-view", identifier, "center")
    client.click(identifier)
    client.click("CloseSettingsButton")
    return read_realized_selection(client, screenshot)


def verify(client, out: Path):
    observed = {"custom": read_realized_selection(client, out / "selection-custom.png")}
    observed["coast"] = apply_preset(client, "coast", out / "selection-coast.png")
    observed["lemon"] = apply_preset(client, "lemon", out / "selection-lemon.png")
    observed["gilt"] = apply_preset(client, "gilt", out / "selection-gilt.png")
    observed["orbit"] = apply_preset(client, "orbit", out / "selection-orbit.png")
    if len({item["selectionHighlight"] for item in observed.values()}) != len(observed):
        raise AssertionError(f"selection tint did not change across palettes: {observed}")
    return {
        "input": INPUT,
        "focusedSelection": {name: item["selectionHighlight"] for name, item in observed.items()},
        "coverage": ["custom", "same-light", "light-to-dark"],
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--exe", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    receipt = {"status": "RUNNING", "sha256": run.sha(args.exe)}
    run.put(args.out / "receipt.json", receipt)
    with tempfile.TemporaryDirectory(prefix="localai-selection-theme-", ignore_cleanup_errors=True) as temp:
        client = None
        try:
            client = run.Client(args.exe, Path(temp), False)
            client.history = True
            client.start(configure=seed_custom_palette)
            client.resize(960, 740)
            client.select("SessionPicker", SESSION)
            receipt["checks"] = verify(client, args.out)
            receipt["status"] = "PASS"
        except Exception:
            receipt.update(status="FAIL", exception=traceback.format_exc())
        finally:
            if client:
                client.stop()
            run.put(args.out / "receipt.json", receipt)
    return 0 if receipt["status"] == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
