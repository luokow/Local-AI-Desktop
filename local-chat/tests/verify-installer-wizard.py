"""Walk the Chinese installer on a private desktop. Only CI may complete installation."""
import argparse
import ctypes
import json
import os
import re
import subprocess
import tempfile
import time
import uuid
from pathlib import Path

import win32con as con
import pywintypes
import win32event
import win32gui as gui
import win32job
import win32process
import win32service
import win32ui
from PIL import Image, ImageChops


def wait_for(probe, description, timeout=20):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        result = probe()
        if result:
            return result
        time.sleep(0.1)
    raise AssertionError(f"Timed out waiting for {description}")


def controls(window):
    found = []
    def visit(child, _):
        if gui.IsWindowVisible(child):
            found.append(child)
    gui.EnumChildWindows(window, visit, None)
    return found


def caption(control):
    buffer = ctypes.create_unicode_buffer(4096)
    ctypes.windll.user32.SendMessageW(ctypes.c_void_p(control), con.WM_GETTEXT, len(buffer), buffer)
    return buffer.value


def click(window, label):
    def button():
        for control in controls(window):
            title = re.sub(r"\(&[a-zA-Z]\)", "", caption(control)).replace("&", "")
            if "Button" in gui.GetClassName(control) and label in title and gui.IsWindowEnabled(control):
                return control
    gui.PostMessage(wait_for(button, label), con.BM_CLICK, 0, 0)


def verify_brand(image, sidebar):
    """Find the shell icon's gold corner, indigo L and white speech bubble in the page itself."""
    w, h = image.size
    box = (0, h // 8, w // 3, h * 7 // 8) if sidebar else (w * 3 // 4, h // 16, w, h // 3)
    area = image.crop(box)
    master = Path(__file__).resolve().parents[1] / "src/QwenLocalChat.WinUI/Assets/AppIcon.ico"
    with Image.open(master) as ico:
        reference = ico.ico.getimage((256, 256)).convert("RGB")
    gold = reference.getpixel((180, 78))
    channels = [channel.point(lambda v, key=key: 255 if abs(v - key) < 15 else 0)
                for channel, key in zip(area.split(), gold)]
    mask = ImageChops.multiply(ImageChops.multiply(*channels[:2]), channels[2])
    # ClearType edges can have isolated amber pixels on a low-DPI display.
    # Measure connected pixels from the gold dot rather than all amber pixels on the page.
    pixels = {(n % area.width, n // area.width) for n, value in enumerate(mask.tobytes()) if value}
    dots = []
    while pixels:
        group = [pixels.pop()]
        for x, y in group:
            for neighbor in ((x - 1, y), (x + 1, y), (x, y - 1), (x, y + 1)):
                if neighbor in pixels:
                    pixels.remove(neighbor)
                    group.append(neighbor)
        dots.append(group)
    assert dots, "Shell icon gold detail missing from wizard"
    xs, ys = zip(*max(dots, key=len))
    diameter_px = max(xs) - min(xs) + 1
    cx, cy = (max(xs) + min(xs)) / 2, (max(ys) + min(ys)) / 2
    # At small display scales antialiasing can trim a pixel from the gold dot.
    for diameter in range(max(1, diameter_px - 2), diameter_px + 4):
        scale = diameter / 17
        for_ref = [(110, 115), (141, 141), (78, 110), (143, 108), (120, 45)]
        for x, y in for_ref:
            a, b = round(cx + (x - 180) * scale), round(cy + (y - 78) * scale)
            if not (0 <= a < area.width and 0 <= b < area.height):
                break
            actual, expected = area.getpixel((a, b)), reference.getpixel((x, y))
            if max(abs(i - j) for i, j in zip(actual, expected)) > 38:
                break
        else:
            return
    raise AssertionError("The wizard artwork does not match the shell icon")


def screenshot(window, path):
    left, top, right, bottom = gui.GetWindowRect(window)
    width, height = right - left, bottom - top
    dc = gui.GetWindowDC(window)
    source = win32ui.CreateDCFromHandle(dc)
    memory = source.CreateCompatibleDC()
    bitmap = win32ui.CreateBitmap()
    bitmap.CreateCompatibleBitmap(source, width, height)
    previous = memory.SelectObject(bitmap)
    try:
        if not ctypes.windll.user32.PrintWindow(ctypes.c_void_p(int(window)),
                                                ctypes.c_void_p(memory.GetSafeHdc()), 2):
            raise AssertionError("Could not capture the actual wizard")
        image = Image.frombytes("RGB", (width, height), bitmap.GetBitmapBits(True), "raw", "BGRX", 0, 1)
        image.save(path)
        if len(image.getcolors(width * height)) < 32:
            raise AssertionError("Wizard screenshot did not render")
        if path.name != "failure.png":
            verify_brand(image, path.name in ("welcome.png", "finished.png"))
    finally:
        memory.SelectObject(previous)
        gui.DeleteObject(bitmap.GetHandle())
        memory.DeleteDC()
        source.DeleteDC()
        gui.ReleaseDC(window, dc)


def verify(installer, expected, output, install):
    if install and (os.environ.get("RUNNER_ENVIRONMENT"), os.environ.get("GITHUB_ACTIONS")) != ("github-hosted", "true"):
        raise ValueError("Only a disposable GitHub Windows runner may install and uninstall this fixture")
    ctypes.windll.user32.SetProcessDPIAware()
    output.mkdir(parents=True, exist_ok=True)
    name = "LocalAISetup" + uuid.uuid4().hex[:12]
    desktop = win32service.CreateDesktop(name, 0, con.MAXIMUM_ALLOWED, None)
    info = win32process.STARTUPINFO()
    info.lpDesktop = name
    job = win32job.CreateJobObject(None, name)
    limits = win32job.QueryInformationJobObject(job, win32job.JobObjectExtendedLimitInformation)
    limits["BasicLimitInformation"]["LimitFlags"] |= win32job.JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
    win32job.SetInformationJobObject(job, win32job.JobObjectExtendedLimitInformation, limits)
    process = None
    try:
        cmd = subprocess.list2cmdline([str(installer), "/CURRENTUSER", "/SP-", "/NORESTART",
                                      "/LOG=" + str((output / "setup.log").resolve())])
        environment = dict(os.environ, LOCAL_AI_USER_ROOT=str(output / "isolated-user-data")) if install else None
        process, thread, _, _ = win32process.CreateProcess(str(installer), cmd, None, None,
            False, con.CREATE_SUSPENDED, environment, str(installer.parent), info)
        win32job.AssignProcessToJobObject(job, process)
        win32process.ResumeThread(thread)
        thread.Close()
        def window_by_class(class_name):
            try:
                windows = desktop.EnumDesktopWindows()
            except pywintypes.error as error:
                if error.winerror == 0:
                    return None   # Nothing has created a window on this desktop yet.
                raise
            return next((hwnd for hwnd in windows
                         if gui.IsWindowVisible(hwnd) and gui.GetClassName(hwnd) == class_name), None)
        window = wait_for(lambda: window_by_class("TWizardForm"), "the installer")
        wait_for(lambda: any("欢迎" in caption(c) for c in controls(window)), "Chinese welcome page")
        screenshot(window, output / "welcome.png")
        click(window, "下一步")
        def directory_input():
            return next((c for c in controls(window) if gui.GetClassName(c).endswith("Edit")
                         and caption(c)), None)
        field = wait_for(directory_input, "the destination page")
        actual = Path(caption(field))
        assert actual == expected, (actual, expected)
        assert any("浏览" in caption(c) for c in controls(window)), "Directory browser unavailable"
        screenshot(window, output / "directory.png")
        with tempfile.TemporaryDirectory() as temporary:
            chosen = str(Path(temporary) / "自选目录" / "Local AI")
            gui.SendMessage(field, con.WM_SETTEXT, 0, chosen)
            click(window, "下一步")
            wait_for(lambda: any("附加任务" in caption(c) for c in controls(window)), "Chinese tasks page")
            click(window, "下一步")
            wait_for(lambda: any(chosen in caption(c) for c in controls(window)), "custom path on the ready page")
            screenshot(window, output / "ready.png")
            if install:
                click(window, "安装")
                def finished():
                    dialog = window_by_class("TTaskDialogForm") or window_by_class("#32770")
                    if dialog:
                        raise AssertionError("Setup reported: " + ascii([caption(c) for c in controls(dialog)
                                                                      if caption(c)]))
                    return any(caption(c).strip() == "Local AI 已安装" for c in controls(window))
                wait_for(finished, "Chinese completion page", timeout=180)
                screenshot(window, output / "finished.png")
                # The only post-install task is Launch Local AI; clear its native checkbox.
                launch = next(c for c in controls(window) if gui.GetClassName(c) == "TNewCheckListBox")
                gui.SendMessage(launch, con.WM_LBUTTONDOWN, con.MK_LBUTTON, 10 | (10 << 16))
                gui.SendMessage(launch, con.WM_LBUTTONUP, 0, 10 | (10 << 16))
                click(window, "完成")
            else:
                click(window, "取消")
                def exit_button():
                    for dialog in desktop.EnumDesktopWindows():
                        if dialog != window and gui.IsWindowVisible(dialog):
                            for button in controls(dialog):
                                if "Button" in gui.GetClassName(button) and (
                                    gui.GetDlgCtrlID(button) == con.IDYES or
                                    re.match(r"^(是|Yes|退出)", caption(button), re.I)
                                ):
                                    return button
                    return None
                gui.PostMessage(wait_for(exit_button, "exit confirmation"), con.BM_CLICK, 0, 0)
            assert win32event.WaitForSingleObject(process, 10000) == 0, "Setup did not exit"
            if install:
                assert (Path(chosen) / "QwenLocalChat.WinUI.exe").is_file()
                uninstaller, = Path(chosen).glob("unins*.exe")
                subprocess.run([str(uninstaller), "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART"],
                               check=True, timeout=180)
                wait_for(lambda: not (Path(chosen) / "QwenLocalChat.WinUI.exe").exists(), "uninstall")
            else:
                assert not Path(chosen).exists(), "Cancelled wizard installed files"
        (output / "receipt.json").write_text(json.dumps({"status": "PASS",
            "suggestedDirectory": str(actual), "customPathOnReadyPage": True,
            "installedAndUninstalled": install, "language": "zh-CN"}, ensure_ascii=False, indent=2), encoding="utf-8")
    except Exception:
        if "window" in locals() and gui.IsWindow(window):
            screenshot(window, output / "failure.png")
            for form in desktop.EnumDesktopWindows():
                if gui.IsWindowVisible(form):
                    print(gui.GetClassName(form), ascii([(gui.GetClassName(c), caption(c)[:160])
                                                       for c in controls(form)]))
        raise
    finally:
        if process:
            process.Close()
        job.Close()
        desktop.CloseDesktop()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--installer", required=True, type=Path)
    parser.add_argument("--expected-dir", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--install-in-disposable-profile", action="store_true")
    args = parser.parse_args()
    verify(args.installer.resolve(), args.expected_dir, args.out, args.install_in_disposable_profile)
