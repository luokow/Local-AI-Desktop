"""Verify that the close prompt dims native caption buttons on a private desktop."""
import argparse
import ctypes
import json
from pathlib import Path
import queue
import threading
import tempfile
import time
from ctypes import wintypes

from PIL import Image
import win32con as con
import win32gui as gui
import win32process as proc
import win32service as svc
import win32ui

import run
from interaction_checks import require_caption
from operations import wait_for_workspace


PW_RENDERFULLCONTENT = 2

user32 = ctypes.windll.user32
kernel32 = ctypes.windll.kernel32
user32.GetThreadDesktop.argtypes = [wintypes.DWORD]
user32.GetThreadDesktop.restype = wintypes.HANDLE
user32.SetThreadDesktop.argtypes = [wintypes.HANDLE]
user32.SetThreadDesktop.restype = wintypes.BOOL
kernel32.GetCurrentThreadId.restype = wintypes.DWORD


class GUITHREADINFO(ctypes.Structure):
    _fields_ = [
        ("cbSize", ctypes.c_uint),
        ("flags", ctypes.c_uint),
        ("hwndActive", ctypes.c_void_p),
        ("hwndFocus", ctypes.c_void_p),
        ("hwndCapture", ctypes.c_void_p),
        ("hwndMenuOwner", ctypes.c_void_p),
        ("hwndMoveSize", ctypes.c_void_p),
        ("hwndCaret", ctypes.c_void_p),
        ("rcCaret", ctypes.c_long * 4),
    ]


def gui_thread_state(thread_id):
    state = GUITHREADINFO()
    state.cbSize = ctypes.sizeof(state)
    if not user32.GetGUIThreadInfo(thread_id, ctypes.byref(state)):
        raise ctypes.WinError(ctypes.get_last_error())
    return {"active": int(state.hwndActive or 0), "focus": int(state.hwndFocus or 0)}


class PrivateDesktopActivator:
    """A native helper window that never leaves the test desktop."""

    def __init__(self, client):
        self.client = client
        self._commands = queue.Queue()
        self._ready = threading.Event()
        self._thread = threading.Thread(target=self._run, name="LocalAiCaptionActivation", daemon=True)
        self._failure = None
        self._window = 0
        self._window_thread = 0

    def start(self):
        self._thread.start()
        if not self._ready.wait(8):
            raise AssertionError("The private-desktop activation helper did not start")
        if self._failure:
            raise self._failure

    def _run(self):
        desktop = None
        original_desktop = int(user32.GetThreadDesktop(kernel32.GetCurrentThreadId()) or 0)
        try:
            desktop = svc.OpenDesktop(self.client.dname, 0, False, con.MAXIMUM_ALLOWED)
            if not user32.SetThreadDesktop(int(desktop)):
                raise ctypes.WinError(ctypes.get_last_error())
            self._window = user32.CreateWindowExW(
                0, "STATIC", "Local AI private activation helper",
                con.WS_OVERLAPPEDWINDOW | con.WS_VISIBLE,
                40, 40, 220, 140, 0, 0, 0, None)
            if not self._window:
                raise ctypes.WinError(ctypes.get_last_error())
            user32.ShowWindow(self._window, con.SW_SHOW)
            self._window_thread = kernel32.GetCurrentThreadId()
        except Exception as error:
            self._failure = error
            self._ready.set()
            if desktop:
                if original_desktop:
                    user32.SetThreadDesktop(original_desktop)
                run.close_desktop(desktop)
            return

        self._ready.set()
        message = wintypes.MSG()
        try:
            while True:
                while user32.PeekMessageW(ctypes.byref(message), 0, 0, 0, con.PM_REMOVE):
                    user32.TranslateMessage(ctypes.byref(message))
                    user32.DispatchMessageW(ctypes.byref(message))
                try:
                    action, completion, result = self._commands.get(timeout=.03)
                except queue.Empty:
                    continue
                if action == "stop":
                    completion.set()
                    return
                target = self._window if action == "helper" else self.client.hwnd
                target_thread = proc.GetWindowThreadProcessId(target)[0]
                attached = user32.AttachThreadInput(self._window_thread, target_thread, True)
                try:
                    user32.BringWindowToTop(target)
                    user32.SetForegroundWindow(target)
                    user32.SetActiveWindow(target)
                    user32.SetFocus(target)
                    time.sleep(.08)
                    result.update(
                        foreground=int(user32.GetForegroundWindow() or 0),
                        helper=gui_thread_state(self._window_thread),
                        target=gui_thread_state(target_thread))
                finally:
                    if attached:
                        user32.AttachThreadInput(self._window_thread, target_thread, False)
                completion.set()
        finally:
            if self._window:
                user32.DestroyWindow(self._window)
            # A desktop cannot be closed while this thread is still assigned to it.
            # Restore the thread first, then release only the handle opened above.
            if desktop:
                if original_desktop and not user32.SetThreadDesktop(original_desktop):
                    raise ctypes.WinError(ctypes.get_last_error())
                run.close_desktop(desktop)

    def activate_helper(self):
        return self._activate("helper", self._window)

    def activate_app(self):
        return self._activate("app", self.client.hwnd)

    def _activate(self, action, target):
        completion = threading.Event()
        result = {}
        self._commands.put((action, completion, result))
        if not completion.wait(4):
            raise AssertionError(f"The activation helper timed out while activating {action}")
        if result.get("target", {}).get("active") != target:
            raise AssertionError(f"The private desktop did not activate {action}: {result}")
        return result

    def close(self):
        if not self._thread.is_alive():
            return
        completion = threading.Event()
        self._commands.put(("stop", completion, {}))
        completion.wait(2)
        self._thread.join(4)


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
        # A just-created private-desktop window can report a successful
        # PrintWindow call before DWM has supplied its first composed frame.
        # Retry only that objectively blank result; all subsequent visual
        # assertions still inspect the actual caption, scrim, and dialog.
        deadline = time.monotonic() + 3
        attempts = 0
        while True:
            attempts += 1
            if not ctypes.windll.user32.PrintWindow(hwnd, target.GetSafeHdc(), PW_RENDERFULLCONTENT):
                raise AssertionError("PrintWindow did not capture the native caption layer")
            image = Image.frombytes("RGB", (width, height), bitmap.GetBitmapBits(True), "raw", "BGRX", 0, 1)
            if len(image.getcolors(width * height)) >= 32:
                image.save(path)
                return image
            if time.monotonic() >= deadline:
                raise AssertionError(f"PrintWindow remained empty or uniform after {attempts} frames")
            time.sleep(.12)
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


def inspect_state(client, output, label, *, check_prompt_inactive=False):
    normal = capture_window(client.hwnd, output / f"{label}-normal.png")
    gui.PostMessage(client.hwnd, con.WM_CLOSE, 0, 0)
    wait_for_close_prompt(client)
    time.sleep(.18)
    prompt = capture_window(client.hwnd, output / f"{label}-prompt.png")
    if check_prompt_inactive:
        with_prompt = inspect_inactive_caption(client, output, f"{label}-prompt", prompt_open=True)
    client.click("CloseCancelButton")
    if "CloseCancelButton" in client.req("rects")["bounds"]:
        raise AssertionError("Close prompt remained visible after cancel")
    time.sleep(.18)
    restored = capture_window(client.hwnd, output / f"{label}-restored.png")
    result = inspect_frames(client.hwnd, normal, prompt, restored, client.req("rects"))
    if check_prompt_inactive:
        result["inactiveWithPrompt"] = with_prompt
    return result


def inspect_inactive_caption(client, output, label, *, prompt_open=False):
    activator = PrivateDesktopActivator(client)
    try:
        activator.start()
        initial_activation = activator.activate_app()
        time.sleep(.2)
        active = capture_window(client.hwnd, output / f"{label}-active.png")
        active_frame = client.req("rects")
        inactive_activation = activator.activate_helper()
        time.sleep(.2)
        inactive = capture_window(client.hwnd, output / f"{label}-inactive.png")
        inactive_frame = client.req("rects")
        active_activation = activator.activate_app()
        time.sleep(.2)
        restored = capture_window(client.hwnd, output / f"{label}-reactivated.png")
        restored_frame = client.req("rects")
    finally:
        activator.close()

    frames = {"active": active_frame, "inactive": inactive_frame, "reactivated": restored_frame}
    observed_prompt = {phase: "CloseCancelButton" in frame["bounds"] for phase, frame in frames.items()}
    if not all(value == prompt_open for value in observed_prompt.values()):
        raise AssertionError(f"{label} expected prompt={prompt_open} throughout activation: {observed_prompt}")
    rects, adjacent_point, sample_y = caption_metrics(client.hwnd, active, client.req("rects"))
    adjacent = [patch_mean(image, *adjacent_point) for image in (active, inactive, restored)]
    buttons = {}
    for label, rect in rects.items():
        point = (rect[0] + (rect[2] - rect[0]) // 4, sample_y)
        colors = [patch_mean(image, *point) for image in (active, inactive, restored)]
        require_caption(label, colors[1], adjacent[1])
        if not same_color(colors[0], colors[2]):
            raise AssertionError(
                f"{label} caption background did not recover after reactivation: "
                f"{colors[0]} vs {colors[2]}")
        buttons[label] = {"active": colors[0], "inactive": colors[1], "reactivated": colors[2]}

    title_bar_states = {phase: frame["titleBarColors"] for phase, frame in frames.items()}
    for phase, colors in title_bar_states.items():
        for state_key, normal_key in (("inactiveBackground", "background"), ("inactiveForeground", "foreground"),
                                      ("buttonInactiveBackground", "buttonBackground"),
                                      ("buttonInactiveForeground", "buttonForeground")):
            if colors.get(state_key) != colors.get(normal_key):
                raise AssertionError(
                    f"{phase} title-bar {state_key} must match {normal_key}: "
                    f"{colors.get(state_key)} vs {colors.get(normal_key)}")
    return {"nativeCaptionRects": rects, "adjacent": {"active": adjacent[0], "inactive": adjacent[1], "reactivated": adjacent[2]},
            "buttons": buttons, "activation": {"initial": initial_activation, "inactive": inactive_activation, "reactivated": active_activation},
            "titleBarColors": title_bar_states, "promptOpen": observed_prompt}


def inspect_escape(client):
    # Send a real key only to the input site of this private window.
    draft = "退出确认取消后要保留的草稿"
    client.set_value("MessageInput", draft)
    client.focus("MessageInput")
    before = client.req("focused")["id"]
    assert before == "MessageInput", before
    gui.PostMessage(client.hwnd, con.WM_CLOSE, 0, 0)
    wait_for_close_prompt(client)
    client.window_key(con.VK_ESCAPE)
    deadline = time.monotonic() + 5
    while "CloseCancelButton" in client.req("rects")["bounds"]:
        if time.monotonic() >= deadline:
            raise AssertionError("Escape left the close prompt open")
        time.sleep(.08)
    client.ensure_running()
    after = client.req("focused")["id"]
    assert after == before and client.req("value", before)["value"] == draft, after
    return {"draftKept": True, "restoredFocus": after, "running": True}


def inspect_theme(executable, output, palette):
    with tempfile.TemporaryDirectory(prefix="local-ai-close-prompt-") as temporary:
        client = run.Client(executable, Path(temporary), False)
        try:
            def configure(root):
                run.put(root / "local-chat/data/appearance.json", {"PaletteId": palette, "ArtworkId": palette, "IconId": palette})
            client.start(configure=configure)
            wait_for_workspace(client)
            client.resize(960, 740)
            ordinary = inspect_state(client, output, f"{palette}-ordinary", check_prompt_inactive=True)
            inactive = inspect_inactive_caption(client, output, f"{palette}-inactive")
            client.resize("maximize", None)
            maximized = inspect_state(client, output, f"{palette}-maximized")
            escape = inspect_escape(client)
            return {"dpi": client.dpi, "ordinary": ordinary, "inactive": inactive, "maximized": maximized, "escape": escape}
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
    print(json.dumps(receipt))


if __name__ == "__main__":
    main()
