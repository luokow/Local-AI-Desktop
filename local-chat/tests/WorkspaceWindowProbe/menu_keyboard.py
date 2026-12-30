"""One isolated video landing comparison, outside the release groups.

Run beside WorkspaceWindowProbe/run.py or supply --probe-dir. Use a fresh
--out per invocation. Compare invoke and space with the same --focus setting.
Only the opener changes. Space is addressed to the fixture's WinUI input site.
"""

from __future__ import annotations

import argparse
import hashlib
import math
from pathlib import Path
import sys
import tempfile
import time
import traceback


BUTTON = "BrowseRecentChats"
PICKER = "VideoSessionPicker"
PREFIX = "BrowseVideo_"
HISTORY = "local-chat/data/video-sessions.json"
PAGES = ["ChatModeItem", "VideoModeItem", "HanhuaModeItem", "VideoModeItem"]
IDS = ["video-empty", "old-en", "old-busy", "old-busy-en", "old-deleted",
       "old-deleted-en", "old-cleared", "old-cleared-en", "old-idle",
       "old-idle-en", "external-status"]


def history(data):
    return {"activeId": data["activeId"], "ids": sorted(s["id"] for s in data["sessions"]),
            "status": {s["id"]: s.get("lastStatus") for s in data["sessions"]},
            "errors": {s["id"]: s.get("lastError") for s in data["sessions"] if s.get("lastError")}}


def require(condition, message):
    if not condition:
        raise AssertionError(message)


def check_saved(initial, saved, wanted):
    require(saved["ids"] == initial["ids"], f"{wanted}: fixture IDs changed on disk")
    require(saved["activeId"] == wanted, f"{wanted}: saved activeId is {saved['activeId']}")
    require(saved["errors"] == initial["errors"], f"{wanted}: saved video errors changed")
    for key in ("video-history", "external-status"):
        require(saved["status"][key] == initial["status"][key], f"{wanted}: lost status for {key}")


def menu_popups(popups):
    # A keyboard tooltip may appear independently of the history menu.
    return [p["childType"] for p in popups if p["isOpen"]
            and (p["childType"] == "MenuFlyoutPresenter" or p.get("tooltipIsOpen") is None)]


def show_at_error(log):
    return "IFlyoutBaseMethods.ShowAt" in log


class MenuTrace:
    """Mixin over run.Client, keeping its select, click and both 280 ms waits."""

    def trace(self, run, report):
        self.run = run
        self.report = report
        self.progress = report["upgrade"]
        self.step = None
        self.started = time.monotonic()

    def ms(self):
        return round((time.monotonic() - self.started) * 1000, 2)

    def window(self, hwnd):
        thread, pid = self.run.proc.GetWindowThreadProcessId(hwnd)
        return {"hwnd": int(hwnd), "pid": pid, "thread": thread,
                "class": self.run.gui.GetClassName(hwnd)}

    def _input_site(self):
        # Called by the original window_key immediately before its two posts.
        site = super()._input_site()
        self.step["keyWindow"] = self.window(site)
        require(self.step["keyWindow"] == self.step["inputWindow"], "input site changed before Space")
        return site

    def observe(self, dest, phase):
        dest["ms"] = self.ms()
        dest["popups"] = super().req("open-tooltips")["popups"]
        # Bracket the existing hook request. Its scale is the workspace XamlRoot's,
        # not an independent measurement of a popup HWND or of the ShowAt instant.
        hwnd = self.hwnd
        dpi_before = self.run.u.GetDpiForWindow(hwnd)
        frame = super().req("interactive-rects")
        dpi = self.run.u.GetDpiForWindow(hwnd)
        bounds = frame["bounds"]
        dest["layout"] = {"hwnd": hwnd, "dpiBefore": dpi_before, "dpi": dpi,
                          "scale": frame.get("scale"), "width": frame.get("width"),
                          "height": frame.get("height"), "opener": bounds.get(BUTTON),
                          "historyOpenError": bounds.get("HistoryOpenError")}
        dest["items"] = sorted(k[len(PREFIX):] for k in bounds if k.startswith(PREFIX))
        dest["selected"] = super().req("selected", PICKER)["id"]
        dest["focus"] = super().req("focused")
        if phase == "afterFailure":
            return  # Preserve the original failure even when the error is still visible.
        label = f"turn {len(self.report['steps'])} {phase}"
        require("HistoryOpenError" not in bounds, f"{label}: HistoryOpenError is visible")
        required = self.report["requiredDpi"]
        if required is None:
            return
        layout = dest["layout"]
        require(self.window(hwnd) == self.report["mainWindow"]
                and hwnd == self.report["hookWindow"]["hwnd"], f"{label}: different window")
        require(dpi_before == dpi == required, f"{label}: expected {required} DPI, got {dpi_before} then {dpi}")
        for key in ("scale", "width", "height"):
            value = layout[key]
            require(type(value) in (float, int) and math.isfinite(value) and value > 0,
                    f"{label}: missing or invalid XAML {key}: {value}")
        require(math.isclose(layout["scale"] * 96, required, abs_tol=0.001),
                f"{label}: XAML scale {layout['scale']} does not match {required} DPI")
        if phase == "before" and self.report["focus"] == "natural":
            require(dest["focus"].get("id") == BUTTON, f"{label}: natural focus must be on {BUTTON}")

    def open_menu(self):
        step = self.step
        require("before" not in step, "repeated menu open")
        before = step["before"] = {}
        self.observe(before, "before")
        step["mainWindow"] = self.window(self.hwnd)
        step["inputWindow"] = self.window(super()._input_site())
        require(step["mainWindow"]["pid"] == step["inputWindow"]["pid"]
                == self.run.proc.GetProcessId(self.process), "window outside private client")
        require(before["selected"] == step["prior"], "selection changed before opening")
        require(not before["items"] and not menu_popups(before["popups"]), "popup before opening")
        if self.report["focus"] == "set":
            step["setFocus"] = self.focus(BUTTON)
            step["dispatchFocus"] = super().req("focused")
            require(step["setFocus"]["focused"] and step["dispatchFocus"]["id"] == BUTTON,
                    "explicit keyboard focus did not reach BrowseRecentChats")
        else:
            step["dispatchFocus"] = before["focus"]
        if self.report["open"] == "space":
            require(step["dispatchFocus"]["id"] == BUTTON,
                    "natural focus is elsewhere, no Space sent. Use a separate --focus set comparison")
            step["dispatchMs"] = self.ms()
            self.window_key(self.run.con.VK_SPACE)
            step["spacePosted"] = True
            return True
        step["dispatchMs"] = self.ms()
        step["invokeReply"] = super().req("click", BUTTON)
        return step["invokeReply"]

    def choose(self, target):
        step = self.step
        require("dispatchMs" in step and "opened" not in step, "missing or repeated open/select")
        opened = step["opened"] = {}
        self.observe(opened, "opened")
        require(menu_popups(opened["popups"]) == ["MenuFlyoutPresenter"]
                and opened["items"] == self.report["fixture"]["ids"],
                "open popup did not expose exactly the fixture video menu items")
        # Geometry merges duplicate IDs and only includes visible video entries.
        # Compare every presenter row as well, independent of the display order.
        rows = next(p.get("menuItemIds") for p in opened["popups"]
                    if p["isOpen"] and p["childType"] == "MenuFlyoutPresenter")
        require(isinstance(rows, list) and all(isinstance(key, str) for key in rows)
                and sorted(rows) == [PREFIX + key for key in self.report["fixture"]["ids"]],
                "presenter rows did not match the fixture video IDs exactly once")
        require(opened["selected"] == step["prior"], "opening alone changed selection")
        step["choice"] = target
        step["chooseMs"] = self.ms()
        step["choiceReply"] = super().req("click", target)
        return step["choiceReply"]

    def req(self, action, id="", value=None):
        # Intercept the two requests *inside* Client.click. Refuse its alternate
        # home menu or direct picker route if the original entry is unavailable.
        if action in ("select", "popup-select", "click-point"):
            raise AssertionError(f"unexpected fallback {action} {id}")
        if action == "click":
            if self.step is not None:
                if id == BUTTON:
                    return self.open_menu()
                require(id == PREFIX + self.step["pending"], f"unexpected menu command {id}")
                return self.choose(id)
            pages = self.report["pages"]
            require(len(pages) < len(PAGES) and PAGES[len(pages)] == id, f"unexpected page command {id}")
            pages.append(id)
        result = super().req(action, id, value)
        if action == "selected" and id == PICKER and self.step is not None:
            # Client.select may raise on this very reply, before the landing
            # loop can append the value or a later observation can see it.
            self.step["selectionReply"] = result
        # Capture the same status reads used by _upgrade_landing, including
        # the initial record for which no menu is opened.
        selected = self.progress.get("selected", [])
        if action == "rects" and selected and not self.progress["pending"]:
            bounds = result["bounds"]
            self.report["states"].append({"id": selected[-1],
                "surface": "VideoTaskStatusSurface" in bounds,
                "errorDetails": "VideoErrorDetailsButton" in bounds, "text": ""})
        elif action == "value" and id == "VideoJobStatus":
            self.report["states"][-1]["text"] = result.get("value", "")
        return result

    def select(self, id, value):
        selected = self.progress["selected"]
        require(id == PICKER and value == self.progress["pending"] == IDS[len(selected)],
                f"unexpected selection {id} {value}")
        step = self.step = {"prior": selected[-1], "pending": value}
        self.report["steps"].append(step)
        super().select(id, value)
        require("choiceReply" in step, "did not invoke a history item")
        closed = step["closed"] = {}
        self.observe(closed, "closed")
        step["saved"] = history(self.run.get(self.dir / HISTORY))
        require(not closed["items"] and not menu_popups(closed["popups"]), "menu still open after choice")
        require(closed["selected"] == value, f"selection did not stay on {value}")
        check_saved(self.report["fixture"], step["saved"], value)
        self.step = None


def new_report(opening, focus, required_dpi=None):
    return {"status": "RUNNING", "open": opening, "focus": focus, "expected": IDS,
            "requiredDpi": required_dpi,
            "pages": [], "steps": [], "states": [], "upgrade": {}, "errors": []}


def exercise(run, landing, client, out, report):
    required = report["requiredDpi"]
    if required is not None:
        require(report["dpi"] == required, f"expected {required} DPI at startup, got {report['dpi']}")
    landing._upgrade_landing(run, client, out, report["upgrade"])
    require(report["pages"] == PAGES, "incomplete landing navigation")
    require(report["upgrade"]["selected"] == IDS and report["upgrade"]["pending"] is None,
            "incomplete or out-of-order video selection")
    require([step["pending"] for step in report["steps"]] == IDS[1:], "wrong menu sequence")
    require([state["id"] for state in report["states"]] == IDS, "missing status observations")
    report["saved"] = history(run.get(client.dir / HISTORY))
    check_saved(report["fixture"], report["saved"], IDS[-1])


def capture_failure(client, report, exc):
    report["errors"].append(f"{type(exc).__name__}: {exc}")
    report["traceback"] = traceback.format_exc()
    after = report["afterFailure"] = {}
    # No more requests on a timed-out channel. A late reply has no request ID.
    if isinstance(exc, TimeoutError) or not hasattr(client, "hwnd"):
        after["unavailable"] = "channel timeout or no fixture window"
        return
    try:
        client.ensure_running()
        client.observe(after, "afterFailure")
    except Exception as error:
        after["inspectionError"] = f"{type(error).__name__}: {error}"


def identity(run, exe):
    return {"exe": str(exe), "exeSha256": hashlib.sha256(exe.read_bytes()).hexdigest(),
            "sha256": run.sha(exe), "hook": str(run.HOOK),
            "hookSha256": hashlib.sha256(run.HOOK.read_bytes()).hexdigest()}


def check(run, operations, landing, exe, out, opening, focus, required_dpi=None):
    class Client(MenuTrace, run.Client):
        pass

    report = new_report(opening, focus, required_dpi)
    out.mkdir(parents=True, exist_ok=True)
    if any(out.iterdir()):
        raise FileExistsError(f"Use an empty receipt directory: {out}")
    receipt = out / "receipt.json"
    run.put(receipt, report)

    def prepare(root):
        landing._prepare_upgrade(run, root)
        initial = report["fixture"] = history(run.get(root / HISTORY))
        require(initial["ids"] == sorted([*IDS, "video-history", "video-same-title"])
                and initial["activeId"] == IDS[0], "unexpected video history fixture")

    complete = False
    try:
        report["artifact"] = identity(run, exe)
        with tempfile.TemporaryDirectory(prefix="private-menu-", dir=out) as temp:
            root = Path(temp)
            client = Client(exe, root, False, True)  # owns its own private desktop
            try:
                client.trace(run, report)
                report["desktop"] = client.dname
                client.start(configure=prepare)
                operations.wait_for_workspace(client)
                client.resize(1720, 1026, allow_offscreen=True)
                report["mainWindow"] = client.window(client.hwnd)
                owner = report["hookWindow"] = client.req("foreground-test-window")
                require(owner["hwnd"] == int(client.hwnd), "hook is attached to a different window")
                report["dpi"] = client.dpi
                exercise(run, landing, client, out, report)
                client.ensure_running()
                complete = True
            except Exception as exc:
                capture_failure(client, report, exc)
            finally:
                try:
                    client.stop()
                finally:
                    for name in ("error.txt", "unhandled.txt", "initialization-exceptions.jsonl"):
                        path = root / name
                        if path.is_file():
                            report[name] = path.read_text(encoding="utf-8", errors="replace")
                            if name == "initialization-exceptions.jsonl" and show_at_error(report[name]):
                                report["errors"].append("private client logged a ShowAt exception")
                            if report[name] and name != "initialization-exceptions.jsonl":
                                report["errors"].append(f"private client reported {name}")
                    if (root / HISTORY).is_file():
                        report["atStop"] = history(run.get(root / HISTORY))
        if complete:
            require(report.get("atStop") == report["saved"], "video history changed after the last read")
        require(report["artifact"] == identity(run, exe), "package or startup hook changed")
    except Exception as exc:
        report["errors"].append(f"{type(exc).__name__}: {exc}")
        report["driverTraceback"] = traceback.format_exc()
    finally:
        report["errors"].extend(report["upgrade"].get("errors", []))
        report["status"] = "PASS" if complete and not report["errors"] else "FAIL"
        run.put(receipt, report)
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--probe-dir", type=Path, default=Path(__file__).resolve().parent,
                        help="WorkspaceWindowProbe directory with run.py and its built hook")
    parser.add_argument("--exe", type=Path, required=True, help="isolated candidate executable")
    parser.add_argument("--out", type=Path, required=True, help="new or empty result directory")
    parser.add_argument("--open", choices=["invoke", "space"], required=True)
    parser.add_argument("--require-dpi", type=int, metavar="DPI",
                        help="require startup and sampled main-window DPI plus matching XAML scale. "
                             "With natural focus, require BrowseRecentChats before each open")
    parser.add_argument("--focus", choices=["natural", "set"], default="natural",
                        help="natural never moves focus. set explicitly focuses the opener for each pick")
    args = parser.parse_args()
    if args.require_dpi is not None and args.require_dpi <= 0:
        parser.error("--require-dpi must be positive")
    sys.path.insert(0, str(args.probe_dir.resolve(strict=True)))
    import run
    import operations
    import landing_continuity as landing

    result = check(run, operations, landing, args.exe.resolve(), args.out.resolve(), args.open, args.focus,
                   args.require_dpi)
    print(result["status"], args.out / "receipt.json")
    return 0 if result["status"] == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
