"""Follow one Explorer launch on a disposable Local AI desktop, never the user's shell."""
import base64
from contextlib import contextmanager
import ctypes
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile
import time

import win32con
import win32event
import win32gui
import win32process
import pywintypes


class ExplorerError(AssertionError):
    """An asynchronous Shell operation has not been proven safe to clean up."""


@contextmanager
def workspace(prefix):
    # A late Explorer launch must not find a deleted directory, even on timeout.
    directory = tempfile.TemporaryDirectory(prefix=prefix, delete=False, ignore_cleanup_errors=True)
    try:
        yield directory.name
    except ExplorerError as exc:
        raise ExplorerError(f"{exc}. Kept test data at {directory.name}") from exc
    except BaseException:
        directory.cleanup()
        raise
    else:
        directory.cleanup()


def selected_files(observation):
    selected = observation["selected"]
    classic = observation.get("classic", [])
    if classic and (len(classic) != 1 or not classic[0] or (selected and selected != classic)):
        return []
    return selected or classic


def matches(observation, folder, target):
    # Compare the path, not just the title. The drive and the shell's own root
    # can have localized names. The generated test directory is unique.
    names = [part.casefold() for part in folder.parts[1:]]
    crumbs = [part.casefold() for part in observation["folder"]]
    if observation["errors"] or not names or crumbs[-len(names):] != names:
        return False
    # Windows can localize the drive label but still exposes "(D:)".
    if len(crumbs) > len(names):
        drive = re.search(r"([a-z]:)\)?$", crumbs[-len(names) - 1])
        if drive and drive[1] != folder.drive.casefold():
            return False
    if target is not None and target.parent != folder:
        return False
    if target is None:
        return True
    selected = selected_files(observation)
    if selected == [target.name]:
        return True
    # Explorer may hide a known extension. Never guess between two same-stem files.
    return selected == [target.stem] and [
        p for p in folder.iterdir() if p.stem.casefold() == target.stem.casefold()
    ] == [target]


# UI Automation cannot reliably read a window on a different desktop.
# Run this read-only query on the same private desktop without switching to it.
_OBSERVE = r"""
$ErrorActionPreference = 'Stop'
try {
Add-Type -AssemblyName UIAutomationClient,UIAutomationTypes
$n = [System.Windows.Automation.AutomationElement]::FromHandle([IntPtr][long]$env:PROBE_HWND)
if ($n.Current.ProcessId -ne [int]$env:PROBE_PID -or $n.Current.ClassName -ne 'CabinetWClass' -or
    (Get-Process -Id $n.Current.ProcessId).Path -ne (Join-Path $env:WINDIR 'explorer.exe')) {
    throw 'Unexpected window identity'
}
$folder = @()
$selected = @()
$views = @()
$classic = @()
$itemCount = 0
$nodes = $n.FindAll([System.Windows.Automation.TreeScope]::Descendants,
                    [System.Windows.Automation.Condition]::TrueCondition)
foreach ($node in $nodes) {
    $item = $node.Current
    if ($item.ClassName -eq 'FileExplorerExtensions.BreadcrumbBarItemControl') {
        $folder += $item.Name
    } elseif ($item.ClassName -eq 'UIItemsView') {
        $views += $node
    } elseif ($item.ClassName -eq 'SysListView32' -and $item.NativeWindowHandle -and
              $item.ProcessId -eq $n.Current.ProcessId -and -not $item.IsOffscreen) {
        $classic += [IntPtr]$item.NativeWindowHandle
    } elseif ($item.ClassName -eq 'UIItem') {
        $itemCount++
        $pattern = $null
        if ($node.TryGetCurrentPattern([System.Windows.Automation.SelectionItemPattern]::Pattern,
                                       [ref]$pattern) -and $pattern.Current.IsSelected) {
            $selected += $item.Name
        }
    }
}
$result = @{folder=$folder; selected=$selected; items=$itemCount; views=$views.Count; lists=$classic.Count}
if ($selected.Count -eq 0 -and $views.Count -eq 1) {
    $pattern = $null
    if ($views[0].TryGetCurrentPattern([System.Windows.Automation.SelectionPattern]::Pattern, [ref]$pattern)) {
        $result.selected = @($pattern.Current.GetSelection() | ForEach-Object { $_.Current.Name })
    }
}
# A classic Explorer list can appear as a pane with no UIA item children.
# Read its single selection directly. Never infer selection from focus or the folder.
if ($classic.Count -eq 1 -and $views.Count -eq 0) {
    Add-Type -AssemblyName Accessibility
    Add-Type -ReferencedAssemblies Accessibility -TypeDefinition @'
using System;
using System.Runtime.InteropServices;
using Accessibility;
public static class ClassicSelection {
    [DllImport("oleacc.dll")]
    static extern int AccessibleObjectFromWindow(IntPtr hwnd, uint id, ref Guid iid,
        [MarshalAs(UnmanagedType.Interface)] out IAccessible view);
    public static string Read(IntPtr hwnd) {
        Guid iid = typeof(IAccessible).GUID;
        IAccessible view;
        Marshal.ThrowExceptionForHR(AccessibleObjectFromWindow(hwnd, 0xFFFFFFFC, ref iid, out view));
        object item = view.accSelection;
        // No selection and enumerators for multi-selection cannot prove a unique file.
        return item is int && (int)item > 0 ? view.get_accName(item) : null;
    }
}
'@
    $result.classic = @([ClassicSelection]::Read($classic[0]))
}
} catch {
    $result = @{queryError=$_.Exception.Message; at=$_.InvocationInfo.ScriptLineNumber}
}
$result | ConvertTo-Json -Compress |
    Set-Content -LiteralPath $env:PROBE_RESULT -Encoding utf8
"""


def _observe(client, window, pid):
    startup = win32process.STARTUPINFO()
    startup.lpDesktop = client.dname
    ps = str(Path(os.environ["WINDIR"]) / "System32/WindowsPowerShell/v1.0/powershell.exe")
    command = base64.b64encode(_OBSERVE.encode("utf-16-le")).decode("ascii")
    args = [ps, "-NoProfile", "-NonInteractive", "-EncodedCommand", command]
    with tempfile.TemporaryDirectory(prefix="localai-shell-") as tmp:
        path = Path(tmp) / "observed.json"
        env = dict(os.environ, PROBE_RESULT=str(path), PROBE_HWND=str(window), PROBE_PID=str(pid))
        process, thread, _, _ = win32process.CreateProcess(
            ps, subprocess.list2cmdline(args), None, None, False,
            win32con.CREATE_UNICODE_ENVIRONMENT | subprocess.CREATE_NO_WINDOW, env, tmp, startup)
        try:
            if win32event.WaitForSingleObject(process, 8000) == win32event.WAIT_TIMEOUT:
                win32process.TerminateProcess(process, 1)
                win32event.WaitForSingleObject(process, 2000)
                raise ExplorerError("Explorer accessibility query timed out")
            if not path.exists() or win32process.GetExitCodeProcess(process):
                return None  # The view may have been replaced while loading.
            return json.loads(path.read_text(encoding="utf-8-sig"))
        finally:
            thread.Close()
            process.Close()


def windows(client, *, include_hidden=False):
    name = ctypes.create_unicode_buffer(256)
    if not ctypes.windll.user32.GetUserObjectInformationW(
            ctypes.c_void_p(int(client.desk)), 2, name, ctypes.sizeof(name), None
    ) or name.value != client.dname or not re.fullmatch(
            r"(?:ChatContinuity|LocalAIExport|LocalAIOperations|LocalAIFooter)[0-9a-f]{8}", name.value):
        raise ExplorerError("Not a private test desktop")
    result = {}
    for handle in client.desk.EnumDesktopWindows():
        try:
            cls = win32gui.GetClassName(handle)
            if cls in ("CabinetWClass", "#32770") and (include_hidden or win32gui.IsWindowVisible(handle)):
                pid = win32process.GetWindowThreadProcessId(handle)[1]
                result[int(handle), pid, cls] = win32gui.GetWindowText(handle)
        except pywintypes.error as exc:
            if exc.winerror != 1400:
                raise
    return result


def finish(client, before, directory, target=None):
    """Prove navigation and selection, close only the new view and verify its exit."""
    folder = Path(directory).resolve(strict=True)
    target = target.resolve(strict=True) if target is not None else None
    deadline = time.monotonic() + 16
    observed = None
    closing = None
    while time.monotonic() < deadline:
        current = windows(client)
        new = current.keys() - before.keys()
        errors = [current[key] for key in new if key[2] == "#32770"]
        if errors:
            raise ExplorerError(f"Unexpected dialog on {client.dname}: {errors}")
        if closing is not None:
            if not new and closing not in windows(client, include_hidden=True):
                result = dict(directory=str(folder), explorerWindowObserved=True, closed=True,
                              desktop=client.dname, pid=closing[1], selected=selected_files(observed),
                              itemCount=observed.get("items"), classicLists=observed.get("lists"))
                print("Explorer verified: " + json.dumps(result), flush=True)
                return result
        elif len(new) == 1:
            key, = new
            hwnd, pid, _ = key
            observed = _observe(client, hwnd, pid)
            if observed is not None and "queryError" not in observed:
                observed["errors"] = errors
                if matches(observed, folder, target) and windows(client).keys() - before.keys() == {key}:
                    win32gui.PostMessage(hwnd, win32con.WM_CLOSE, 0, 0)
                    closing = key
        time.sleep(.08)
    raise ExplorerError(f"Unconfirmed Explorer navigation/close on {client.dname}: "
                        f"{folder}, {observed}, closing={closing}, windows={current}")
