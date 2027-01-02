"""Repeat an ordinary launch on one private desktop. Exercise real window handles and persistent drafts."""
from pathlib import Path
import argparse, time, tempfile
import run, operations
from window_layout import normal_close

class WindowsClient(run.Client):
    def prepare_fixture(self,*args,**kwargs):
        self.launch_environment=super().prepare_fixture(*args,**kwargs)
        return self.launch_environment

    def relaunch(self):
        env = self.launch_environment.copy()
        env.pop('DOTNET_STARTUP_HOOKS', None)
        st=run.proc.STARTUPINFO()
        st.lpDesktop=self.dname
        process, thread, _, _=run.proc.CreateProcess(str(self.exe),f'"{self.exe}"',None,None,False,
            run.con.CREATE_UNICODE_ENVIRONMENT,env,str(self.exe.parent),st)
        try:
            assert run.event.WaitForSingleObject(process,13000)==0
            status=run.proc.GetExitCodeProcess(process)
            assert status==0,(status,hex(status),self.req("windows"))
        finally:
            if run.proc.GetExitCodeProcess(process)==259:
                run.proc.TerminateProcess(process,0)
                run.event.WaitForSingleObject(process,5000)
            thread.Close()
            process.Close()


def native_workspace_windows(client):
    # The app may no longer maintain a window registry. Count the desktop's
    # actual WinUI top-level windows, including any mistakenly hidden owner.
    pid = run.proc.GetWindowThreadProcessId(client.hwnd)[1]
    return sorted(int(hwnd) for hwnd in client.desk.EnumDesktopWindows()
                  if run.proc.GetWindowThreadProcessId(hwnd)[1] == pid
                  and run.gui.GetClassName(hwnd) == "WinUIDesktopWin32WindowClass")


def recall(client):
    hwnd = int(client.hwnd)
    before = native_workspace_windows(client)
    assert before == [hwnd] and run.gui.IsWindowVisible(hwnd), before
    run.gui.ShowWindow(hwnd, run.con.SW_MINIMIZE)
    assert run.gui.IsIconic(hwnd), hwnd
    WindowsClient.relaunch(client)
    deadline = time.monotonic() + 6
    while run.gui.IsIconic(hwnd) and time.monotonic() < deadline:
        time.sleep(.08)
    client.ensure_running()
    after = native_workspace_windows(client)
    assert after == before and run.gui.IsWindowVisible(hwnd) and not run.gui.IsIconic(hwnd), (before, after)
    return hwnd


def exercise(exe, folder, evidence):
    c = WindowsClient(exe, folder, False, True)
    c.extra_env = {"LOCAL_AI_USER_ROOT": str(folder / "user")}
    try:
        c.start()
        operations.wait_for_workspace(c)
        c.set_value("MessageInput", "重复启动时保留的未发送草稿")
        c.click("MoreActionsButton")
        # A restored draft has Clips on the session bar. Home puts the
        # same command inside More. Prove the flyout really opened before
        # checking that it offers no second window.
        visible = c.req("interactive-rects")["bounds"]
        if "ChatReferencesGroup" in visible:
            c.expand("ChatReferencesGroup")
            visible.update(c.req("interactive-rects")["bounds"])
        assert "ReferenceHistoryButton" in visible
        clips = {"OpenClipsButton", "ClipsFromComposer"}.intersection(visible)
        assert len(clips) == 1, clips
        route = next(iter(clips))
        assert c.info(route)["enabled"]
        try:
            c.info("NewWindowFromComposer")
        except RuntimeError as error:
            assert "No interactive element has id NewWindowFromComposer." in str(error), error
        else:
            raise AssertionError("The composer still offers a second window")
        c.req("close-flyout", "MoreActionsButton")
        hwnd = recall(c)
        assert c.req("value", "MessageInput")["value"] == "重复启动时保留的未发送草稿"
        c.click("VideoModeItem")
        assert recall(c) == hwnd
        assert {"VideoComposerSurface", "StudioHomeCard"} & c.req("rects")["bounds"].keys()
        c.click("ChatModeItem")
        assert c.req("value", "MessageInput")["value"] == "重复启动时保留的未发送草稿"
        run.gui.PostMessage(hwnd, run.con.WM_CLOSE, 0, 0)
        from close_prompt import wait_for_close_prompt
        wait_for_close_prompt(c)
        assert recall(c) == hwnd
        wait_for_close_prompt(c)
        c.click("CloseCancelButton")
        assert recall(c) == hwnd
        assert c.req("value", "MessageInput")["value"] == "重复启动时保留的未发送草稿"
        c.set_value("MessageInput", "唤回后继续修改")
        normal_close(c)
        saved = run.get(folder / "local-chat/data/sessions.json")
        active = next(s for s in saved["sessions"] if s["id"] == saved["activeId"])
        assert active["draftInput"] == "唤回后继续修改"
        evidence.update(originalWindow=hwnd, nativeWindowCount=1, minimizedRestored=True, videoKept=True,
                        noWindowMenu=True, clipsControl=route, closeCancelledAndRecalled=True, lastDraftSaved=True)
    finally:
        if c.process is not None:
            c.stop()


def ongoing(exe, folder, evidence):
    from chat_continuity import wait_json
    c = WindowsClient(exe, folder, False, True)
    c.extra_env = {"LOCAL_AI_USER_ROOT": str(folder / "user")}
    doc = folder / "local-chat/data/sessions.json"
    try:
        c.start(operations.prepare_services)
        operations.wait_for_workspace(c)
        c.set_value("MessageInput", "同一会话的请求 runnable-B")
        c.click("SendButton")
        req = wait_json(folder / "chat-request-body.json", lambda r: bool(r.get("messages")))
        assert "runnable-B" in str(req)
        c.set_value("MessageInput", "等待回复时的下一条 after-C")
        hwnd = recall(c)
        assert c.req("value", "MessageInput")["value"] == "等待回复时的下一条 after-C"
        (folder / "reply-to-chat").touch()
        saved = wait_json(doc, lambda d: "private-window-ok" in str(d))
        owners = [s for s in saved["sessions"] if "private-window-ok" in str(s)]
        assert len(owners) == 1 and "runnable-B" in str(owners[0])
        assert c.req("contains", "private-window-ok")["contains"]
        assert c.req("value", "MessageInput")["value"] == "等待回复时的下一条 after-C"
        assert native_workspace_windows(c) == [hwnd] and run.gui.IsWindowVisible(hwnd)
        evidence.update(singleReply=True, nextDraftKept=True)
    finally:
        (folder / "reply-to-chat").touch()
        (folder / "enable-model-fixture").unlink(missing_ok=True)
        for pid in folder.glob("listener-*.pid"):
            (folder / ("exit-fixture-" + pid.read_text().strip())).touch()
        c.stop()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--exe", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    args.out.mkdir(parents=True)
    result = dict(status="FAIL", sha=run.sha(args.exe))
    try:
        for sequence in (exercise, ongoing):
            with tempfile.TemporaryDirectory(dir=args.out, ignore_cleanup_errors=True) as folder:
                sequence(args.exe, Path(folder), result)
        result["status"] = "PASS"
    finally:
        run.put(args.out / "receipt.json", result)
