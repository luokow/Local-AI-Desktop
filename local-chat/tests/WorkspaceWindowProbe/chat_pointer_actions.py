"""Exercise chat copy actions with a separately gated real-pointer experiment.

This probe is deliberately separate from private-desktop acceptance. WinUI pointer
enter/leave events require the input desktop, while the test process uses an
isolated LOCAL_AI_FRAME_TEST root and the StartupHook captures copy text before it
can reach the user's clipboard. It never sends a model request.

Every pointer movement first proves that the temporary Local AI window owns the
target screen point and that the foreground is stable. A foreground or cursor change that
was not made by this probe stops the run immediately. If the user did not
intervene, cleanup restores the original pointer position and foreground window.
"""

import argparse
import contextlib
import ctypes
import subprocess
import sys
import tempfile
import time
import traceback
from pathlib import Path
from ctypes import wintypes

import win32api
import win32con as con
import win32gui as gui
import win32process as proc
import win32service as svc
import pywintypes
import chat_message_copy as messages
import run


# This action must already be visible at the current reading position.  The
# optional physical experiment may inspect normal hover affordance, but it must
# never create copy availability through a prose-edge or hidden-gutter gesture.
ACTION_ID = "TranscriptVisibleMessageCopyAction"
INPUT_ID = "MessageInput"
UOI_NAME = 2
DWMWA_CLOAKED = 14
USER32 = ctypes.windll.user32
KERNEL32 = ctypes.windll.kernel32
USER32.GetThreadDesktop.argtypes = [wintypes.DWORD]
USER32.GetThreadDesktop.restype = wintypes.HANDLE
USER32.SetThreadDesktop.argtypes = [wintypes.HANDLE]
USER32.SetThreadDesktop.restype = wintypes.BOOL
USER32.SwitchDesktop.argtypes = [wintypes.HANDLE]
USER32.SwitchDesktop.restype = wintypes.BOOL
USER32.SendInput.argtypes = [ctypes.c_uint, ctypes.c_void_p, ctypes.c_int]
USER32.SendInput.restype = ctypes.c_uint
KERNEL32.GetCurrentThreadId.restype = wintypes.DWORD


class MOUSEINPUT(ctypes.Structure):
    _fields_ = [
        ("dx", ctypes.c_long), ("dy", ctypes.c_long), ("mouseData", wintypes.DWORD),
        ("dwFlags", wintypes.DWORD), ("time", wintypes.DWORD), ("dwExtraInfo", ctypes.c_void_p),
    ]


class INPUTUNION(ctypes.Union):
    _fields_ = [("mi", MOUSEINPUT)]


class INPUT(ctypes.Structure):
    _fields_ = [("type", wintypes.DWORD), ("union", INPUTUNION)]


def desktop_name(desktop):
    return svc.GetUserObjectInformation(desktop, UOI_NAME)


def dwm_cloaked(hwnd):
    value = ctypes.c_int()
    result = ctypes.windll.dwmapi.DwmGetWindowAttribute(
        hwnd, DWMWA_CLOAKED, ctypes.byref(value), ctypes.sizeof(value))
    return {"hresult": int(result), "value": value.value}


def switch_desktop(desktop, stage):
    if not USER32.SwitchDesktop(int(desktop)):
        raise RuntimeError(f"{stage}: SwitchDesktop failed: {ctypes.WinError(ctypes.get_last_error())}")


def set_thread_desktop(desktop, stage):
    if not USER32.SetThreadDesktop(int(desktop)):
        raise RuntimeError(f"{stage}: SetThreadDesktop failed: {ctypes.WinError(ctypes.get_last_error())}")


def start_restore_watchdog(original_name, held, ready, done):
    command = [sys.executable, str(Path(__file__).resolve()), "--restore-watchdog",
               "--original-desktop", original_name, "--held", str(held),
               "--ready", str(ready), "--done", str(done)]
    startup = subprocess.STARTUPINFO()
    startup.dwFlags |= subprocess.STARTF_USESHOWWINDOW
    startup.wShowWindow = con.SW_HIDE
    return subprocess.Popen(command, close_fds=True, startupinfo=startup,
                            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))


def restore_watchdog(original_name, held, ready, done):
    """Independent fail-safe that owns a handle to the original input desktop."""
    original = svc.OpenDesktop(original_name, 0, False, con.MAXIMUM_ALLOWED)
    try:
        held.touch()
        deadline = time.monotonic() + 20
        while not ready.exists() and time.monotonic() < deadline:
            time.sleep(.05)
        # A missing done marker means the parent may have crashed after switching.
        while not done.exists() and time.monotonic() < deadline:
            time.sleep(.05)
        if not done.exists():
            switch_desktop(original, "watchdog restore")
    finally:
        original.CloseDesktop()


def send_absolute_pointer_move(point):
    """Emit only a same-point physical pointer move, never a click or key input."""
    left = win32api.GetSystemMetrics(con.SM_XVIRTUALSCREEN)
    top = win32api.GetSystemMetrics(con.SM_YVIRTUALSCREEN)
    width = win32api.GetSystemMetrics(con.SM_CXVIRTUALSCREEN)
    height = win32api.GetSystemMetrics(con.SM_CYVIRTUALSCREEN)
    if width <= 1 or height <= 1:
        raise RuntimeError(f"invalid virtual-screen bounds {left},{top} {width}x{height}")
    x = round((point[0] - left) * 65535 / (width - 1))
    y = round((point[1] - top) * 65535 / (height - 1))
    item = INPUT(0, INPUTUNION(MOUSEINPUT(
        x, y, 0, con.MOUSEEVENTF_MOVE | con.MOUSEEVENTF_ABSOLUTE | con.MOUSEEVENTF_VIRTUALDESK,
        0, None)))
    sent = USER32.SendInput(1, ctypes.byref(item), ctypes.sizeof(item))
    if sent != 1:
        raise RuntimeError(f"SendInput pointer move failed: {ctypes.WinError(ctypes.get_last_error())}")
    return {"route": "sendinput-absolute-move", "virtualScreen": [left, top, width, height],
            "absolute": [x, y]}


class PointerSafetyStop(RuntimeError):
    """A user or another window changed the live desktop while the probe ran."""


class PointerGuard:
    def __init__(self, client, original_foreground, original_cursor, expected_foreground):
        self.client = client
        self.pid = proc.GetWindowThreadProcessId(client.hwnd)[1]
        self.original_foreground = int(original_foreground or 0)
        self.expected_foreground = expected_foreground
        self.original_cursor = tuple(original_cursor)
        self.expected_cursor = None
        self.intervened = False
        self.samples = []
        self.geometry = []

    def _owner(self, point):
        hwnd = int(gui.WindowFromPoint(point) or 0)
        pid = proc.GetWindowThreadProcessId(hwnd)[1] if hwnd else 0
        return hwnd, pid

    def check(self, stage, point=None):
        foreground = int(gui.GetForegroundWindow() or 0)
        cursor = tuple(win32api.GetCursorPos())
        observed = {"stage": stage, "foreground": foreground, "cursor": cursor}
        if point is not None:
            hit, pid = self._owner(point)
            observed.update({"point": point, "windowFromPoint": hit, "windowFromPointPid": pid})
        self.samples.append(observed)

        if foreground != self.expected_foreground:
            self.intervened = True
            raise PointerSafetyStop(
                f"{stage}: foreground changed from {self.expected_foreground} "
                f"to {foreground}; stopped before pointer input")
        if self.expected_cursor is not None and cursor != self.expected_cursor:
            self.intervened = True
            raise PointerSafetyStop(
                f"{stage}: cursor changed from {self.expected_cursor} to {cursor}; "
                "stopped because the user may have moved it")
        if point is not None and pid != self.pid:
            raise PointerSafetyStop(
                f"{stage}: WindowFromPoint{point} belongs to pid {pid}, expected temporary client pid {self.pid}")
        return observed

    def move(self, stage, point):
        point = (round(point[0]), round(point[1]))
        # Check the destination before moving. If an unexpected window covers it,
        # leave the user's pointer where it was.
        self.check(stage + " before move", point)
        send = send_absolute_pointer_move(point)
        self.expected_cursor = point
        time.sleep(.12)
        checked = self.check(stage + " after move", point)
        return {"safety": checked, "sendInput": send}

    def restore_if_uninterrupted(self, *, skip_live_cursor_check=False):
        if self.intervened:
            return {"restored": False, "reason": "user-or-foreground-intervened"}
        # Do not treat a late cursor move as an opportunity to overwrite a user
        # choice during cleanup.
        current = tuple(win32api.GetCursorPos())
        if (not skip_live_cursor_check and self.expected_cursor is not None
                and current != self.expected_cursor):
            self.intervened = True
            return {"restored": False, "reason": "cursor-changed-during-cleanup", "cursor": current}
        try:
            win32api.SetCursorPos(self.original_cursor)
        except pywintypes.error as error:
            return {"restored": False, "reason": "restore-cursor-failed", "error": str(error)}
        deadline = time.monotonic() + .8
        while time.monotonic() < deadline:
            if tuple(win32api.GetCursorPos()) == self.original_cursor:
                break
            time.sleep(.03)
        restored_cursor = tuple(win32api.GetCursorPos()) == self.original_cursor
        if not restored_cursor:
            return {"restored": False, "reason": "restore-cursor-readback-mismatch",
                    "expectedCursor": self.original_cursor, "cursor": tuple(win32api.GetCursorPos())}
        restored_foreground = False
        if self.original_foreground and gui.IsWindow(self.original_foreground):
            if gui.GetForegroundWindow() != self.original_foreground:
                try:
                    gui.SetForegroundWindow(self.original_foreground)
                except pywintypes.error:
                    pass
            deadline = time.monotonic() + 1.2
            while time.monotonic() < deadline:
                if gui.GetForegroundWindow() == self.original_foreground:
                    restored_foreground = True
                    break
                time.sleep(.03)
        return {
            "restored": restored_cursor,
            "cursor": tuple(win32api.GetCursorPos()),
            "foreground": int(gui.GetForegroundWindow() or 0),
            "foregroundRestored": restored_foreground,
        }


def rect_center_screen(client, rect, scale):
    client_point = (round((rect["x"] + rect["w"] / 2) * scale),
                    round((rect["y"] + rect["h"] / 2) * scale))
    return gui.ClientToScreen(client.hwnd, client_point)


def visible_body_point(client, marker, offset_fraction):
    state = client.req("transcript-scroll-state")
    assert state["maximum"] > 0, state
    client.req("scroll-transcript-offset", value=str(state["maximum"] * offset_fraction))
    rects = client.req("rects")
    marker_bounds = client.req("text-bounds", value=marker)
    assert marker_bounds["found"], (marker, marker_bounds)
    viewport = rects["bounds"]["TranscriptList"]
    # TextBlock/RichTextBlock bounds can span several lines. Pick the centre of
    # its visible intersection so WindowFromPoint verifies a real content point.
    top = max(marker_bounds["y"], viewport["y"] + 8)
    bottom = min(marker_bounds["y"] + marker_bounds["h"], viewport["y"] + viewport["h"] - 8)
    assert bottom > top, {"marker": marker_bounds, "viewport": viewport, "scroll": state}
    return {
        "scroll": client.req("transcript-scroll-state"),
        "marker": marker_bounds,
        "viewport": viewport,
        "point": (marker_bounds["x"] + min(marker_bounds["w"] / 2, 90), (top + bottom) / 2),
        "scale": rects["scale"],
    }


def wait_for_context_action(client, guard, expected, stage):
    deadline = time.monotonic() + 2.2
    last_error = None
    while time.monotonic() < deadline:
        guard.check(stage + " waiting")
        try:
            info = client.info(ACTION_ID)
            if info.get("textArgument") == expected:
                return info
            last_error = f"bound to {info.get('textArgument')!r}, expected {expected!r}"
        except RuntimeError as error:
            last_error = str(error)
        time.sleep(.06)
    raise AssertionError(f"{stage}: visible reading action was not available: {last_error}")


def tooltip_texts(client):
    return [text for popup in client.req("open-tooltips")["popups"] if popup.get("isOpen")
            for text in ([popup.get("tooltipContent")] + (popup.get("text") or [])) if text]


def wait_for_tooltip(client, guard, expected, stage, *, present):
    if not present:
        # WinUI's key-hint popup is delayed. Sample after its ordinary opening
        # window so an initially empty popup collection cannot mask leakage.
        time.sleep(.9)
        guard.check(stage + " tooltip delay")
        observed = tooltip_texts(client)
        if any(expected in text for text in observed):
            raise AssertionError(f"{stage}: {expected!r} unexpectedly appeared, observed {observed!r}")
        return observed
    deadline = time.monotonic() + 1.2
    observed = []
    while time.monotonic() < deadline:
        guard.check(stage + " tooltip wait")
        observed = tooltip_texts(client)
        has_expected = any(expected in text for text in observed)
        if has_expected == present:
            return observed
        time.sleep(.07)
    expectation = "appear" if present else "remain absent"
    raise AssertionError(f"{stage}: {expected!r} did not {expectation}, observed {observed!r}")


def shortcut_scope_and_invocation(client, guard, report, output):
    """Check that Ctrl+1 belongs to the rail and still works from the composer."""
    client.select("SessionPicker", "single")
    rects = client.req("rects")
    scale = rects["scale"]
    body = client.req("text-bounds", value=messages.SHORT_REPLY)
    assert body["found"], body
    body_point = rect_center_screen(client, {"x": body["x"] + body["w"] / 2,
                                              "y": body["y"] + body["h"] / 2, "w": 1, "h": 1}, scale)
    body_move = guard.move("shortcut tooltip prose", body_point)
    prose_tooltips = wait_for_tooltip(client, guard, "Ctrl+1", "shortcut tooltip prose", present=False)

    input_rect = rects["bounds"][INPUT_ID]
    input_move = guard.move("shortcut tooltip input", rect_center_screen(client, input_rect, scale))
    input_tooltips = wait_for_tooltip(client, guard, "Ctrl+1", "shortcut tooltip input", present=False)

    rail_rect = client.req("rects")["bounds"]["ChatModeItem"]
    rail_move = guard.move("shortcut tooltip rail", rect_center_screen(client, rail_rect, scale))
    rail_tooltips = wait_for_tooltip(client, guard, "Ctrl+1", "shortcut tooltip rail", present=True)

    focus = client.focus(INPUT_ID)
    if report["desktopMode"] != "isolated-input":
        report["shortcutInvocation"] = {"skipped": "physical key input requires isolated input desktop"}
    else:
        # The current private desktop belongs solely to this temporary app. Send
        # the actual key chord while focus remains in the composer.
        win32api.keybd_event(con.VK_CONTROL, 0, 0, 0)
        win32api.keybd_event(ord("2"), 0, 0, 0)
        win32api.keybd_event(ord("2"), 0, con.KEYEVENTF_KEYUP, 0)
        win32api.keybd_event(con.VK_CONTROL, 0, con.KEYEVENTF_KEYUP, 0)
        deadline = time.monotonic() + 1.0
        while time.monotonic() < deadline:
            if client.req("selected", "ModeSelector").get("selectedElementId") == "VideoModeItem":
                break
            time.sleep(.05)
        else:
            raise AssertionError("Ctrl+2 did not switch workspace while composer retained focus")
        report["shortcutInvocation"] = {"focus": focus, "selected": client.req("selected", "ModeSelector")}
        client.click("ChatModeItem")

    report["shortcutTooltipScope"] = {
        "proseMove": body_move, "proseTooltips": prose_tooltips,
        "inputMove": input_move, "inputTooltips": input_tooltips,
        "railMove": rail_move, "railTooltips": rail_tooltips,
    }


def subscribe_pointer_trace(client):
    """Start hook tracing before any real pointer movement can create events."""
    try:
        return client.req("trace-pointer", "start")
    except RuntimeError as error:
        return {"unavailable": str(error)}


def read_pointer_trace(client, screen_point, scale):
    """Retain hook diagnostics even if the contextual action never appears."""
    client_point = gui.ScreenToClient(client.hwnd, screen_point)
    value = f"{client_point[0] / scale:.3f},{client_point[1] / scale:.3f}"
    trace = {"screenPoint": screen_point, "clientDip": value}
    for action, request_value in (("pointer-trace-state", None), ("hit-test-point", value)):
        try:
            trace[action] = (client.req(action) if request_value is None
                             else client.req(action, value=request_value))
        except RuntimeError as error:
            trace[action] = {"unavailable": str(error)}
    return trace


def capture_window(output, filename, client, guard):
    guard.check(filename + " before XAML capture")
    path = output / filename
    # The hook captures this application's XAML root only. It never grabs the
    # desktop, neighbouring windows, or a system-owned tooltip surface.
    client.shot(path)
    return path.name


def invoke_copy_without_mouse_click(client, guard, expected, stage):
    """Invoke through the hook after the real pointer established target identity."""
    guard.check(stage + " before invoke")
    # `click` invokes the production UIA button. It does not focus the target,
    # click the physical desktop, or write to the system clipboard.
    result = client.click(ACTION_ID)
    deadline = time.monotonic() + 1.5
    while time.monotonic() < deadline:
        guard.check(stage + " waiting for captured copy")
        captured = client.req("captured-message-copy").get("text")
        if captured == expected:
            return {"route": "uia-invoke-after-real-pointer", "result": result, "length": len(captured)}
        time.sleep(.04)
    raise AssertionError(f"{stage}: UIA invoke did not deliver the pointer-bound expected copy text")


def move_to_action(client, guard, info, scale, stage):
    rects = client.req("rects")["bounds"]
    action = rects.get(ACTION_ID)
    assert action is not None, f"{stage}: context action has no realized rectangle"
    sample = guard.move(stage + " into action", rect_center_screen(client, action, scale))
    # Let the native tooltip delay elapse before checking the control's semantic
    # tooltip metadata and any actual, target-process tooltip windows.
    time.sleep(.62)
    guard.check(stage + " tooltip delay")
    after = client.info(ACTION_ID)
    assert after.get("textArgument") == info.get("textArgument"), (stage, after, info)
    opened_tooltips = []
    if stage == "short reply":
        deadline = time.monotonic() + 1.5
        while time.monotonic() < deadline:
            guard.check("reading the open copy tooltip")
            opened_tooltips = client.req("open-tooltips")["popups"]
            if any(popup.get("isOpen") and
                   (info["tooltip"] == popup.get("tooltipContent") or info["tooltip"] in (popup.get("text") or []))
                   for popup in opened_tooltips):
                break
            time.sleep(.08)
        else:
            raise AssertionError(("copy tooltip did not open on real hover", opened_tooltips))
    tooltip_windows = []
    def collect_tooltip(hwnd, _):
        try:
            if hwnd == client.hwnd:
                return
            if not gui.IsWindowVisible(hwnd):
                return
            if proc.GetWindowThreadProcessId(hwnd)[1] != guard.pid:
                return
            text = gui.GetWindowText(hwnd)
            if text:
                tooltip_windows.append({"className": gui.GetClassName(hwnd), "text": text})
        except pywintypes.error:
            return
    gui.EnumWindows(collect_tooltip, None)
    return {"action": action, "safety": sample, "openTooltips": opened_tooltips,
            "targetProcessPopupTexts": tooltip_windows}


def hover_message(client, guard, marker, expected, stage, *, offset_fraction=None, tooltip="复制"):
    if offset_fraction is None:
        text = client.req("text-bounds", value=marker)
        assert text["found"], (stage, text)
        scale = client.req("rects")["scale"]
        point = (text["x"] + min(text["w"] / 2, 90), text["y"] + text["h"] / 2)
        geometry = {"marker": text, "point": point, "scale": scale}
    else:
        geometry = visible_body_point(client, marker, offset_fraction)
        point = geometry["point"]
        scale = geometry["scale"]
    screen_point = rect_center_screen(client, {"x": point[0], "y": point[1], "w": 1, "h": 1}, scale)
    subscription = subscribe_pointer_trace(client)
    body_move = guard.move(stage + " prose", screen_point)
    trace = {"subscription": subscription, **read_pointer_trace(client, screen_point, scale)}
    try:
        trace["stop"] = client.req("trace-pointer", "stop")
    except RuntimeError as error:
        trace["stop"] = {"unavailable": str(error)}
    guard.geometry.append({"stage": stage, "geometry": geometry, "bodyMove": body_move,
                           "trace": trace})
    info = wait_for_context_action(client, guard, expected, stage)
    assert info.get("tooltip") == tooltip, (stage, info)
    action = move_to_action(client, guard, info, scale, stage)
    return {"geometry": geometry, "bodyMove": body_move,
            "trace": trace, "action": action, "info": info}


def activate_fixture_window(hwnd, foreground):
    """Activate an authorized fixture across GUI threads, then detach the input queues."""
    current = win32api.GetCurrentThreadId()
    target = proc.GetWindowThreadProcessId(hwnd)[0]
    previous = proc.GetWindowThreadProcessId(foreground)[0] if foreground else current
    attached = []
    try:
        for thread in dict.fromkeys((target, previous)):
            if thread != current and USER32.AttachThreadInput(current, thread, True):
                attached.append(thread)
        if gui.IsIconic(hwnd):
            gui.ShowWindow(hwnd, con.SW_RESTORE)
        for operation in (gui.BringWindowToTop, gui.SetForegroundWindow, gui.SetActiveWindow, gui.SetFocus):
            try:
                operation(hwnd)
            except pywintypes.error:
                # The caller verifies the resulting foreground before sending input.
                continue
    finally:
        for thread in reversed(attached):
            USER32.AttachThreadInput(current, thread, False)


def expose_pointer_target(client, original_foreground, isolated_input_desktop):
    """Return the foreground that must remain stable before pointer movement."""
    observed = int(gui.GetForegroundWindow() or 0)
    if not isolated_input_desktop:
        # On the ordinary desktop this deliberately does not claim foreground or
        # alter z-order. The guard must reject an underlying Chrome or other app.
        if observed not in (client.hwnd, original_foreground):
            raise PointerSafetyStop("foreground changed while the test window was opening")
        return observed
    if observed not in (client.hwnd, 0):
        raise PointerSafetyStop("foreground changed while the test window was opening")
    activate_fixture_window(client.hwnd, observed)
    deadline = time.monotonic() + 1.2
    while time.monotonic() < deadline:
        if gui.GetForegroundWindow() == client.hwnd:
            return client.hwnd
        time.sleep(.03)
    raise PointerSafetyStop("isolated input desktop did not foreground the temporary Local AI window")


def copy_scenario(client, guard, report, output):
    """Inspect the already-visible mid-reply action on a dedicated workstation.

    The normal regression suite runs without input activation.  This optional
    route only checks that a real mouse can hover the action once it is already
    visible; it deliberately has no hidden gutter, leave-to-input, or
    pointer-created-visibility assertions.
    """
    client.req("capture-message-copy")
    client.select("SessionPicker", "long")
    reply_marker = "第 030 段内容用于验证回复末尾的复制入口。"
    long_reply = hover_message(client, guard, reply_marker, messages.LONG_REPLY,
                               "long normal text", offset_fraction=.20)
    report["longReplyMidHover"] = long_reply
    report["longReplyCopy"] = invoke_copy_without_mouse_click(client, guard, messages.LONG_REPLY_PLAIN,
                                                                "long normal text")


def run_physical_experiment(executable, output, *, dedicated_test_workstation=False, configure=messages.prepare, scenario=None):
    if not dedicated_test_workstation:
        raise ValueError("Physical input requires a dedicated test environment.")
    isolated_input_desktop = True
    output.mkdir(parents=True, exist_ok=True)
    report = {"status": "FAIL", "sha256": run.sha(executable),
              "desktopMode": "isolated-input" if isolated_input_desktop else "default-baseline"}
    original_foreground = int(gui.GetForegroundWindow() or 0)
    original_cursor = tuple(win32api.GetCursorPos())
    report["initialCursor"] = original_cursor
    original_input = svc.OpenInputDesktop(0, False, con.MAXIMUM_ALLOWED)
    original_input_name = desktop_name(original_input)
    original_thread = int(USER32.GetThreadDesktop(KERNEL32.GetCurrentThreadId()) or 0)
    private_name = "LocalAIPointer" + run.uuid.uuid4().hex[:8]
    desktop = (svc.CreateDesktop(private_name, 0, con.MAXIMUM_ALLOWED, None)
               if isolated_input_desktop else original_input)
    desktop_label = private_name if isolated_input_desktop else "WinSta0\\Default"
    client = None
    guard = None
    watchdog = None
    watchdog_held = None
    watchdog_ready = None
    watchdog_done = None
    switched = False
    restored_input = not isolated_input_desktop
    try:
        # `Client` supplies a fresh LOCAL_AI_FRAME_TEST root. The input desktop is
        # deliberately explicit because a virtual/private desktop cannot deliver
        # a meaningful real-pointer hover result.
        with (tempfile.TemporaryDirectory(prefix="localai-pointer-actions-", ignore_cleanup_errors=True) as temporary,
              contextlib.ExitStack() as client_cleanup):
            temporary_root = Path(temporary)
            client = run.Client(executable, temporary_root, False, desktop=(desktop_label, desktop))
            # ExitStack leaves before TemporaryDirectory, so the app cannot retain
            # a fixture file when the temporary root is removed.
            client_cleanup.callback(client.stop)
            client.start(configure)
            client.resize(760, 680)
            if isolated_input_desktop:
                watchdog_token = run.uuid.uuid4().hex
                watchdog_held = output / f".pointer-watchdog-{watchdog_token}.held"
                watchdog_ready = output / f".pointer-watchdog-{watchdog_token}.ready"
                watchdog_done = output / f".pointer-watchdog-{watchdog_token}.done"
                for marker in (watchdog_held, watchdog_ready, watchdog_done):
                    marker.unlink(missing_ok=True)
                watchdog = start_restore_watchdog(
                    original_input_name, watchdog_held, watchdog_ready, watchdog_done)
                deadline = time.monotonic() + 2.5
                while not watchdog_held.exists() and time.monotonic() < deadline:
                    if watchdog.poll() is not None:
                        raise RuntimeError("restore watchdog exited before holding the original desktop")
                    time.sleep(.03)
                if not watchdog_held.exists():
                    raise TimeoutError("restore watchdog did not confirm its original-desktop handle")
                # The watchdog holds the original desktop now. It may restore it
                # if this process fails between the next two calls.
                watchdog_ready.touch()
                set_thread_desktop(desktop, "enter isolated desktop")
                switch_desktop(desktop, "enter isolated desktop")
                switched = True
                current_input = svc.OpenInputDesktop(0, False, con.MAXIMUM_ALLOWED)
                try:
                    if desktop_name(current_input) != private_name:
                        raise RuntimeError("isolated input desktop identity did not match its test desktop")
                finally:
                    current_input.CloseDesktop()
            expected_foreground = expose_pointer_target(client, original_foreground, isolated_input_desktop)
            guard = PointerGuard(client, original_foreground, original_cursor, expected_foreground)
            report["window"] = {
                "bounds": gui.GetWindowRect(client.hwnd),
                "clientBounds": gui.GetClientRect(client.hwnd),
                "rasterizationScale": client.req("rects")["scale"],
                "isVisible": bool(gui.IsWindowVisible(client.hwnd)),
                "isIconic": bool(gui.IsIconic(client.hwnd)),
                "dwmCloaked": dwm_cloaked(client.hwnd),
            }
            guard.check("after activation")
            (scenario or copy_scenario)(client, guard, report, output)
            report["status"] = "PASS"
    except PointerSafetyStop as error:
        report.update({"status": "STOPPED", "failureKind": "pointer-safety", "error": str(error)})
        raise
    except Exception as error:
        report.update({"status": "FAIL", "failureKind": "interaction-or-fixture", "error": str(error),
                       "trace": traceback.format_exc()})
        raise
    finally:
        if guard is not None:
            report["pointerSafetySamples"] = guard.samples[-20:]
            report["pointerGeometry"] = guard.geometry
        if client is not None:
            client.stop()
        if isolated_input_desktop:
            try:
                if switched:
                    switch_desktop(original_input, "restore original input desktop")
                set_thread_desktop(original_thread, "restore original thread desktop")
                restored_input = True
            finally:
                if restored_input and watchdog_done is not None:
                    watchdog_done.touch()
        if guard is not None:
            # The private desktop has no user-visible pointer. After returning to
            # the prior desktop, retain the already-observed interruption state
            # but do not mistake that desktop's cursor position for user input.
            report["cleanup"] = guard.restore_if_uninterrupted(
                skip_live_cursor_check=isolated_input_desktop)
        if watchdog is not None:
            try:
                watchdog.wait(timeout=1.5)
            except subprocess.TimeoutExpired:
                if restored_input:
                    watchdog.terminate()
                    watchdog.wait(timeout=1.0)
                else:
                    report["watchdogRecoveryPending"] = True
        if restored_input:
            for marker in (watchdog_held, watchdog_ready, watchdog_done):
                if marker is not None:
                    marker.unlink(missing_ok=True)
        if isolated_input_desktop:
            desktop.CloseDesktop()
        original_input.CloseDesktop()
        run.put(output / "receipt.json", report)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--exe", type=Path)
    parser.add_argument("--out", type=Path)
    parser.add_argument("--isolated-input-desktop", action="store_true",
                        help=argparse.SUPPRESS)
    parser.add_argument("--physical-input-experiment", action="store_true",
                        help="Run real pointer input only on a dedicated test workstation or VM.")
    parser.add_argument("--dedicated-test-workstation", action="store_true")
    parser.add_argument("--shortcuts", action="store_true", help="Check real shortcut invocation and tooltip scope.")
    parser.add_argument("--restore-watchdog", action="store_true")
    parser.add_argument("--original-desktop")
    parser.add_argument("--held", type=Path)
    parser.add_argument("--ready", type=Path)
    parser.add_argument("--done", type=Path)
    args = parser.parse_args()
    if args.restore_watchdog:
        if not (args.original_desktop and args.held and args.ready and args.done):
            parser.error("--restore-watchdog requires --original-desktop, --held, --ready and --done")
        restore_watchdog(args.original_desktop, args.held, args.ready, args.done)
    else:
        if not (args.exe and args.out):
            parser.error("--exe and --out are required for pointer acceptance")
        if args.isolated_input_desktop:
            parser.error("--isolated-input-desktop is retired. Use the explicit physical experiment switches.")
        if args.physical_input_experiment:
            if not args.dedicated_test_workstation:
                parser.error("--physical-input-experiment requires --dedicated-test-workstation")
            run_physical_experiment(args.exe, args.out, dedicated_test_workstation=args.dedicated_test_workstation,
                  scenario=shortcut_scope_and_invocation if args.shortcuts else copy_scenario)
        else:
            # Daily verification stays private and semantic. It checks copy
            # control names, tooltips, focus and writer output without moving
            # the user's pointer or claiming a physical-hover result.
            messages.check(args.exe, args.out)
