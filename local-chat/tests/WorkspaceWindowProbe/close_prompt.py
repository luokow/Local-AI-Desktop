"""Verify that the close prompt dims native caption buttons on a private desktop."""
import argparse
import ctypes
import json
from pathlib import Path
import tempfile
import time

from PIL import Image
import win32con as con
import win32gui as gui
import win32ui

import run
from operations import wait_for_workspace


PW_RENDERFULLCONTENT = 2


def write_receipt(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")


def capture_window(hwnd, path):
    left, top, right, bottom = gui.GetWindowRect(hwnd)
    width, height = right - left, bottom - top
    if width < 320 or height < 240:
        raise AssertionError(f"Unexpected PrintWindow bounds: {width}x{height}")
    window_dc = gui.GetWindowDC(hwnd)
    source = win32ui.CreateDCFromHandle(window_dc)
    target = source.CreateCompatibleDC()
    bitmap = win32ui.CreateBitmap()
    bitmap.CreateCompatibleBitmap(source, width, height)
    original = target.SelectObject(bitmap)
    try:
        if not ctypes.windll.user32.PrintWindow(hwnd, target.GetSafeHdc(), PW_RENDERFULLCONTENT):
            raise AssertionError("PrintWindow did not capture the native caption layer")
        image = Image.frombytes("RGB", (width, height), bitmap.GetBitmapBits(True), "raw", "BGRX", 0, 1)
        if len(image.getcolors(width * height)) < 32:
            raise AssertionError("PrintWindow returned an empty or uniform frame")
        image.save(path)
        return image
    finally:
        target.SelectObject(original)
        gui.DeleteObject(bitmap.GetHandle())
        target.DeleteDC()
        source.DeleteDC()
        gui.ReleaseDC(hwnd, window_dc)


def luminance(color):
    return .2126 * color[0] + .7152 * color[1] + .0722 * color[2]


def patch_mean(image, x, y, radius=3):
    pixels = [image.getpixel((sample_x, sample_y))
              for sample_y in range(max(0, y - radius), min(image.height, y + radius + 1))
              for sample_x in range(max(0, x - radius), min(image.width, x + radius + 1))]
    return tuple(round(sum(pixel[index] for pixel in pixels) / len(pixels)) for index in range(3))


def caption_metrics(hwnd, image, frame):
    title_bar = frame["bounds"].get("AppTitleBar")
    button_area = frame.get("titleBarRightInset")
    if title_bar is None or button_area is None:
        raise AssertionError("Probe rects response lacks actual title-bar metrics")
    window_left, window_top, _, _ = gui.GetWindowRect(hwnd)
    client_left, client_top = gui.ClientToScreen(hwnd, (0, 0))
    xaml_left = client_left - window_left
    xaml_top = client_top - window_top
    caption_right = xaml_left + round((title_bar["x"] + title_bar["w"]) * frame["scale"])
    caption_top = xaml_top + round(title_bar["y"] * frame["scale"])
    caption_height = round(title_bar["h"] * frame["scale"])
    # AppWindowTitleBar inset values are physical pixels. They map directly onto
    # PrintWindow's physical bitmap, unlike the XAML title-bar bounds above.
    button_area = round(button_area)
    if button_area < 48 or caption_height < 16 or caption_right > image.width + 2:
        raise AssertionError(f"Invalid title-bar metrics: right={caption_right}, area={button_area}, height={caption_height}")
    button_width = button_area // 3
    if button_width < 16:
        raise AssertionError(f"Title-bar right inset is too narrow for three native buttons: {button_area}")
    sample_y = max(caption_top + 3, min(caption_top + caption_height // 4, image.height - 4))
    rects = {}
    for label, offset in (("close", 0), ("maximize", 1), ("minimize", 2)):
        right = caption_right - button_width * offset
        rects[label] = (right - button_width, caption_top, right, caption_top + caption_height)
    adjacent = (caption_right - button_area - button_width // 2, sample_y)
    return rects, adjacent, sample_y


def glyph_contrast(image, rect):
    left, top, right, bottom = rect
    width, height = right - left, bottom - top
    colors = [luminance(image.getpixel((x, y)))
              for y in range(top + height // 4, top + height * 3 // 4)
              for x in range(left + width // 5, left + width * 4 // 5)]
    return round(max(colors) - min(colors), 1)


def same_color(first, second, limit=5):
    return max(abs(left - right) for left, right in zip(first, second)) <= limit


def inspect_frames(hwnd, normal, prompt, restored, frame):
    button_rects, adjacent_point, sample_y = caption_metrics(hwnd, normal, frame)
    if prompt.size != normal.size or restored.size != normal.size:
        raise AssertionError("PrintWindow frame size changed while the close prompt was open")
    adjacent_before, adjacent_prompt, adjacent_restored = (patch_mean(image, *adjacent_point) for image in (normal, prompt, restored))
    if luminance(adjacent_before) - luminance(adjacent_prompt) < 8:
        raise AssertionError(f"Upper page-adjacent surface was not dimmed: {adjacent_before} -> {adjacent_prompt}")
    if not same_color(adjacent_before, adjacent_restored):
        raise AssertionError("Upper page-adjacent surface did not recover after cancel")

    samples = []
    for label in ("close", "maximize", "minimize"):
        left, top, right, bottom = button_rects[label]
        point = (left + (right - left) // 4, sample_y)
        before, during, after = (patch_mean(image, *point) for image in (normal, prompt, restored))
        if luminance(before) < 18 or luminance(before) - luminance(during) < 8 or luminance(during) > luminance(before) * .55:
            raise AssertionError(f"{label} caption background was not dimmed: {before} -> {during}")
        if not same_color(before, after):
            raise AssertionError(f"{label} caption background did not recover after cancel: {before} -> {after}")
        if not same_color(during, adjacent_prompt, limit=7):
            raise AssertionError(f"{label} caption background does not match its dimmed adjacent surface: {during} vs {adjacent_prompt}")
        samples.append({"button": label, "normal": before, "prompt": during, "restored": after})

    dialog = patch_mean(prompt, prompt.width // 2, prompt.height // 2)
    masked_client = patch_mean(prompt, prompt.width // 2, max(max(rect[3] for rect in button_rects.values()) + 24, prompt.height // 4))
    if luminance(dialog) - luminance(masked_client) < 14:
        raise AssertionError(f"Close prompt card is not visibly raised above its scrim: {dialog} vs {masked_client}")

    glyphs = []
    for label in ("close", "maximize", "minimize"):
        contrast = glyph_contrast(normal, button_rects[label])
        if contrast < 18:
            raise AssertionError(f"{label} native caption glyph is absent from the PrintWindow frame: contrast {contrast}")
        glyphs.append({"button": label, "contrast": contrast})
    return {"nativeCaptionRects": button_rects, "buttons": samples, "adjacent": {"normal": adjacent_before, "prompt": adjacent_prompt, "restored": adjacent_restored},
            "dialog": dialog, "maskedClient": masked_client, "glyphs": glyphs}


def wait_for_close_prompt(client):
    deadline = time.monotonic() + 6
    while time.monotonic() < deadline:
        if "CloseCancelButton" in client.req("rects")["bounds"]:
            return
        time.sleep(.08)
    raise AssertionError("Close prompt did not appear")


def inspect_state(client, output, label):
    normal = capture_window(client.hwnd, output / f"{label}-normal.png")
    gui.PostMessage(client.hwnd, con.WM_CLOSE, 0, 0)
    wait_for_close_prompt(client)
    time.sleep(.18)
    prompt = capture_window(client.hwnd, output / f"{label}-prompt.png")
    client.click("CloseCancelButton")
    if "CloseCancelButton" in client.req("rects")["bounds"]:
        raise AssertionError("Close prompt remained visible after cancel")
    time.sleep(.18)
    restored = capture_window(client.hwnd, output / f"{label}-restored.png")
    return inspect_frames(client.hwnd, normal, prompt, restored, client.req("rects"))


def inspect_theme(executable, output, palette):
    with tempfile.TemporaryDirectory(prefix="local-ai-close-prompt-") as temporary:
        client = run.Client(executable, Path(temporary), False)
        try:
            def configure(root):
                run.put(root / "local-chat/data/appearance.json", {"PaletteId": palette, "ArtworkId": palette, "IconId": palette})
            client.start(configure=configure)
            wait_for_workspace(client)
            client.resize(960, 740)
            ordinary = inspect_state(client, output, f"{palette}-ordinary")
            client.resize("maximize", None)
            maximized = inspect_state(client, output, f"{palette}-maximized")
            return {"dpi": client.dpi, "ordinary": ordinary, "maximized": maximized}
        finally:
            client.stop()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--exe", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    receipt = {"status": "FAIL", "executable": str(args.exe), "themes": {}}
    try:
        for palette in ("folio", "orbit"):
            receipt["themes"][palette] = inspect_theme(args.exe, args.out, palette)
        receipt["status"] = "PASS"
    except Exception as error:
        receipt["error"] = str(error)
        raise
    finally:
        write_receipt(args.out / "receipt.json", receipt)
    print(json.dumps(receipt, ensure_ascii=False))


if __name__ == "__main__":
    main()
