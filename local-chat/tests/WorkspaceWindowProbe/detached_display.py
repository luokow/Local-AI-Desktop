"""Continue an existing WorkspaceWindowProbe fixture without changing any display."""

import win32api

import run
from operations import wait_for_workspace
from window_layout import normal_close, work_area


def reopen_after_disconnect(client, checks):
    """The caller owns the temporary root, private desktop, receipt and final cleanup."""
    if client.owns_desk or client.history:
        raise ValueError("Reuse an explicit private desktop without reseeding history on restart")
    path = client.dir / "local-chat/data/window-placement.json"
    if path.resolve() != client.dir.resolve() / "local-chat/data/window-placement.json":
        raise ValueError("Window placement must be inside the private fixture")

    def window_state():
        pid = run.proc.GetWindowThreadProcessId(client.hwnd)[1]
        if pid != run.proc.GetProcessId(client.process):
            raise AssertionError("Fixture no longer owns this window")
        return dict(pid=pid, hwnd=client.hwnd, rect=run.gui.GetWindowRect(client.hwnd),
                    show=run.gui.GetWindowPlacement(client.hwnd)[1])

    checks["before"] = window_state()
    client.resize("maximize", None)
    checks["closing"] = window_state()
    if checks["closing"]["show"] != run.con.SW_SHOWMAXIMIZED:
        raise AssertionError("Could not maximize before normal exit")
    normal_close(client)
    saved = checks["saved"] = run.get(path)
    if saved["IsMaximized"] is not True:
        raise AssertionError("The maximized state was not saved on normal exit")

    # Move only this fixture's stored X beyond every display. Keep all other
    # persisted fields, including the app's own normal size and presenter state.
    width = win32api.GetSystemMetrics(run.con.SM_CXVIRTUALSCREEN)
    if width <= 0:
        raise AssertionError("Could not determine the virtual screen width")
    right = win32api.GetSystemMetrics(run.con.SM_XVIRTUALSCREEN) + width
    checks["virtualRight"] = right
    run.put(path, dict(saved, X=right + 80))
    checks["detached"] = run.get(path)
    if checks["detached"] != dict(saved, X=right + 80) or saved["X"] >= right:
        raise AssertionError("The fixture did not transition from attached to detached")

    client.start(preserve_settings=True)
    wait_for_workspace(client)
    checks["reopened"] = window_state()
    work = checks["workArea"] = work_area(client.hwnd)
    dpi = checks["dpi"] = client.dpi
    client.resize("restore", None)
    checks["restored"] = window_state()
    w = min(work[2] - work[0], round(960 * dpi / 96))
    h = min(work[3] - work[1], round(740 * dpi / 96))
    x, y = (work[0] + work[2] - w) // 2, (work[1] + work[3] - h) // 2
    expected = checks["expectedNormal"] = (x, y, x + w, y + h)
    if checks["reopened"]["show"] != run.con.SW_SHOWMAXIMIZED:
        raise AssertionError("Maximized state lost when the stored display was unavailable")
    if checks["restored"]["show"] != run.con.SW_SHOWNORMAL:
        raise AssertionError("The reopened window did not restore to normal")
    actual = checks["restored"]["rect"]
    if max(abs(a - b) for a, b in zip(actual, expected)) > 3:
        raise AssertionError(f"Expected centered normal bounds {expected}, got {actual}")
