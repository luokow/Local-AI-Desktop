"""Sample only the test process's native window, without rendering its XAML tree."""
import argparse, ctypes, os, subprocess, sys, tempfile, time
from pathlib import Path
import pywintypes, win32api, win32con, win32event, win32gui, win32process, win32ui
from win32com.shell import shell, shellcon
from PIL import Image
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'WorkspaceWindowProbe'))
import run


def shell_launch(link, work):
    # Run inside the disposable desktop, passing the actual shortcut to the shell.
    assert Path(os.environ['LOCAL_AI_FRAME_TEST']) == work
    assert Path(os.environ['QWEN_LOCAL_CHAT_ROOT']) == work / 'local-chat'
    started=time.perf_counter()
    started_wall=time.time()
    handle = shell.ShellExecuteEx(fMask=shellcon.SEE_MASK_NOCLOSEPROCESS | shellcon.SEE_MASK_FLAG_DDEWAIT | shellcon.SEE_MASK_FLAG_NO_UI,
                                 lpVerb='open', lpFile=str(link), nShow=win32con.SW_SHOWNORMAL)['hProcess']
    (work/'launched.pid').write_text(str(win32process.GetProcessId(handle)))
    (work/'started.txt').write_text(str(started))
    (work/'started-wall.txt').write_text(str(started_wall))
    handle.Close()


def process_created_after_launch(process, started, started_wall):
    """Return the creation offset on the launch clock, or None when clocks disagree.

    Process creation is a Windows wall-clock value while the existing startup
    timings use a monotonic clock. A nearby pair sampled before CreateProcess
    makes the conversion useful, provided the wall clock did not change.
    """
    try:
        created = win32process.GetProcessTimes(process)['CreationTime'].timestamp()
        monotonic_elapsed = time.perf_counter() - started
        wall_elapsed = time.time() - started_wall
        created_offset = (created - started_wall) * 1000
        if (abs(wall_elapsed - monotonic_elapsed) > .2
                or created_offset < -250
                or created_offset > monotonic_elapsed * 1000 + 250):
            return None
        return round(created_offset)
    except pywintypes.error:
        return None


def app_cloaked(hwnd):
    flags=ctypes.c_uint()
    hr=ctypes.windll.dwmapi.DwmGetWindowAttribute(ctypes.c_void_p(int(hwnd)),14,ctypes.byref(flags),ctypes.sizeof(flags))
    if hr != 0:
        raise RuntimeError(f'DwmGetWindowAttribute failed ({hr})')
    return bool(flags.value & 1)  # DWM_CLOAKED_APP; the test desktop itself can be inactive


def frame(hwnd):
    x,y,right,bottom=win32gui.GetWindowRect(hwnd)
    w,h=right-x,bottom-y
    dc=win32gui.GetWindowDC(hwnd)
    src=win32ui.CreateDCFromHandle(dc)
    dst=src.CreateCompatibleDC()
    bm=win32ui.CreateBitmap()
    bm.CreateCompatibleBitmap(src,w,h)
    old=dst.SelectObject(bm)
    try:
        if not ctypes.windll.user32.PrintWindow(ctypes.c_void_p(int(hwnd)),ctypes.c_void_p(int(dst.GetSafeHdc())),2):
            raise RuntimeError("PrintWindow failed")
        return Image.frombytes('RGB',(w,h),bm.GetBitmapBits(True),'raw','BGRX',0,1)
    finally:
        dst.SelectObject(old)
        win32gui.DeleteObject(bm.GetHandle())
        dst.DeleteDC()
        src.DeleteDC()
        win32gui.ReleaseDC(hwnd,dc)


def occupancy(image, box):
    """Return visible content coverage within a fixed test-fixture region."""
    region=image.crop(box)
    colors=region.getcolors(region.width*region.height)
    background=max(colors)[1]
    foreground=sum(
        count for count, color in colors
        if max(abs(color[index]-background[index]) for index in range(3))>10)
    return foreground/(region.width*region.height)


def complete_shell(image):
    """Recognize the complete Folio shell without reading text or UI Automation.

    The private fixture is fixed to 1440x1110 at 144 DPI and Folio. Before
    deferred chrome is created, its dark rail contains only the brand and its
    canvas has no top command strip. A real side rail and top strip produce
    stable foreground coverage in both regions. These thresholds deliberately
    leave a wide gap to the known partial frame.
    """
    width,height=image.size
    rail=occupancy(image,(0,round(.15*height),round(.205*width),round(.60*height)))
    top=occupancy(image,(round(.205*width),0,width,round(.12*height)))
    return rail>=.12 and top>=.05,dict(railContentRatio=round(rail,4),topContentRatio=round(top,4))


def classify(image,scale):
    w,h=image.size
    canvas=image.getpixel((int(.75*w),int(.5*h)))
    rail=image.getpixel((int(.04*w),int(.55*h)))
    def region(x1,y1,x2,y2):
        return image.crop((round(w/2+x1*scale),round(h/2+y1*scale),
                           round(w/2+x2*scale),round(h/2+y2*scale)))
    # The folio fixture uses a light canvas, a dark rail and a centered
    # 80-DIP brand followed by a 20-DIP gap and a 24-DIP progress ring.
    center=region(-44,-65,44,21)
    count=len(center.getcolors(center.width*center.height))
    ring=region(-18,31,18,68)
    ink=sum(n for n,rgb in ring.getcolors(ring.width*ring.height)
            if max(abs(x-y) for x,y in zip(rgb,canvas))>32)
    if rail==(54,49,46) and canvas==(246,240,228):
        state='workspace'
    elif rail==canvas==(246,240,228) and count>=32 and ink>0:
        state='launch'
    else:
        state='empty'
    complete, shell=complete_shell(image) if state=='workspace' else (False,{})
    return state,canvas,rail,count,ink,complete,shell


def visible_windows(desktop):
    try:
        # EnumDesktopWindows can report an empty desktop without setting a new
        # error code. Don't propagate the caller's last file lookup error.
        ctypes.windll.kernel32.SetLastError(0)
        return desktop.EnumDesktopWindows()
    except pywintypes.error as error:
        if error.winerror in (0,18): return []
        raise


def window_identity(hwnd):
    """Read a desktop window that may disappear between enumeration and lookup."""
    try:
        thread,pid=win32process.GetWindowThreadProcessId(hwnd)
        return win32gui.GetClassName(hwnd),bool(win32gui.IsWindowVisible(hwnd)),thread,pid
    except pywintypes.error:
        return None


def mark_state(desktop, started, expected_pid=None):
    """Find the optional startup marker without sampling the main window."""
    candidates=[]
    for hwnd in visible_windows(desktop):
        identity=window_identity(hwnd)
        if identity is None: continue
        class_name,visible,_,pid=identity
        if class_name!='LocalAI.StartupMark' or not visible:
            continue
        if expected_pid is None or pid==expected_pid:
            candidates.append((int(hwnd),pid))
    if len(candidates)>1:
        raise RuntimeError(f'Multiple startup marks on the private desktop: {candidates}')
    if not candidates: return None
    hwnd,pid=candidates[0]
    try:
        style=win32gui.GetWindowLong(hwnd,win32con.GWL_EXSTYLE)
    except pywintypes.error:
        if not win32gui.IsWindow(hwnd): return None
        raise
    required=win32con.WS_EX_LAYERED|win32con.WS_EX_TOOLWINDOW|win32con.WS_EX_NOACTIVATE
    observed=time.perf_counter()
    return dict(hwnd=hwnd,pid=pid,observedAt=observed,visibleMs=round((observed-started)*1000),
                extendedStyle=style, layered=bool(style&win32con.WS_EX_LAYERED),
                toolWindow=bool(style&win32con.WS_EX_TOOLWINDOW),
                noActivate=bool(style&win32con.WS_EX_NOACTIVATE),
                taskbarWindow=bool(style&win32con.WS_EX_APPWINDOW),
                validStyle=(style&required)==required and not bool(style&win32con.WS_EX_APPWINDOW))


def observe(exe,link,out,history,no_hook,require_mark=False):
    out.mkdir(parents=True,exist_ok=False)
    if link:
        import win32com.client
        target=win32com.client.Dispatch('WScript.Shell').CreateShortcut(str(link)).TargetPath
        if Path(target).resolve()!=exe or exe.name!='QwenLocalChat.WinUI.exe':
            raise RuntimeError("Unexpected shortcut target")
    with tempfile.TemporaryDirectory(prefix='localai-shortcut-') as tmp:
        work=Path(tmp)
        client=run.Client(exe,work,False,history=history)
        owned=None
        launcher=None
        try:
            def configure(folder):
                run.put(folder/'local-chat/data/appearance.json',dict(PaletteId='folio',ArtworkId='folio',IconId='folio'))
                run.put(folder/'local-chat/data/window-placement.json',dict(X=560,Y=209,Width=1440,Height=1110,Dpi=144,IsMaximized=False,HasUsableNormalBounds=True))
            env=client.prepare_fixture(configure)
            env['LOCAL_AI_USER_ROOT']=str(work)
            if no_hook:
                env.pop('DOTNET_STARTUP_HOOKS',None)
            else:
                env['DOTNET_STARTUP_HOOKS']=str(next((Path(__file__).parent/'bin/Release').glob('*/FirstFrameAcceptance.dll')))
            info=win32process.STARTUPINFO()
            info.lpDesktop=client.dname
            args=[sys.executable,'-B',str(Path(__file__).resolve()),'--shell',str(link),str(work)] if link else [str(exe)]
            started=time.perf_counter()
            started_wall=time.time()
            launcher,thread,pid,_=win32process.CreateProcess(args[0],subprocess.list2cmdline(args),None,None,False,
                  win32con.CREATE_UNICODE_ENVIRONMENT | win32con.CREATE_NO_WINDOW,env,str(exe.parent),info)
            thread.Close()
            expected_pid=None if link else pid
            marker=None
            marker_gone=None
            marker_state_last=None
            window=None
            shown=None
            deadline=time.perf_counter()+15
            while time.perf_counter()<deadline:
                # The shell helper can still be returning while Local AI already
                # owns the marker. Never wait for it before sampling the marker.
                launched=work/'launched.pid'
                if link and expected_pid is None and launched.exists():
                    try:
                        expected_pid=int(launched.read_text())
                        started=float((work/'started.txt').read_text())
                        started_wall=float((work/'started-wall.txt').read_text())
                    except (ValueError,OSError):
                        pass
                current_mark=mark_state(client.desk,started,expected_pid)
                if current_mark is not None:
                    if marker is None:
                        marker=current_mark
                        if expected_pid is None: expected_pid=marker['pid']
                    elif current_mark['hwnd']!=marker['hwnd']:
                        raise RuntimeError('Startup mark window changed during one launch')
                elif marker is not None and marker_gone is None:
                    marker_gone=time.perf_counter()
                candidates=[]
                for hwnd in visible_windows(client.desk):
                    identity=window_identity(hwnd)
                    if identity is None: continue
                    class_name,visible,_,owner_pid=identity
                    if class_name=='WinUIDesktopWin32WindowClass' and visible and (expected_pid is None or owner_pid==expected_pid):
                        candidates.append(int(hwnd))
                if len(candidates)>1:
                    raise RuntimeError(f'Multiple main windows on the private desktop: {candidates}')
                if candidates:
                    window=candidates[0]
                    if expected_pid is None: expected_pid=win32process.GetWindowThreadProcessId(window)[1]
                    shown=time.perf_counter()
                    break
                if not link and win32process.GetExitCodeProcess(launcher)!=259:
                    raise RuntimeError('Launch exited before showing a window')
                if link and win32process.GetExitCodeProcess(launcher)!=259 and not launched.exists():
                    raise RuntimeError('Desktop shortcut launch exited before returning its process')
                time.sleep(.002)
            if not window or shown is None:
                raise RuntimeError('No matching window on the test desktop')
            if link:
                launched=work/'launched.pid'
                until=time.perf_counter()+3
                while not launched.exists() and time.perf_counter()<until: time.sleep(.002)
                if not launched.exists(): raise RuntimeError('Desktop shortcut did not return its process')
                shell_pid=int(launched.read_text())
                if shell_pid!=expected_pid: raise RuntimeError(f'Shortcut returned {shell_pid}, observed {expected_pid}')
                started=float((work/'started.txt').read_text())
                started_wall=float((work/'started-wall.txt').read_text())
                owned=win32api.OpenProcess(0x1000|win32con.SYNCHRONIZE|win32con.PROCESS_TERMINATE, False,expected_pid)
            else:
                owned=launcher
            created_ms=process_created_after_launch(owned, started, started_wall)
            while app_cloaked(window):
                if time.perf_counter()-shown>3:raise RuntimeError('Workspace is still hidden')
                current_mark=mark_state(client.desk,started,expected_pid)
                if current_mark is None and marker is not None and marker_gone is None:
                    marker_gone=time.perf_counter()
                time.sleep(.002)
            presented=time.perf_counter()
            # This is deliberately a no-capture loop: PrintWindow is much slower
            # than checking the marker and would blur the close timing.
            mark_close_deadline=presented+.75
            while marker is not None and marker_gone is None and time.perf_counter()<mark_close_deadline:
                if mark_state(client.desk,started,expected_pid) is None:
                    marker_gone=time.perf_counter()
                    break
                time.sleep(.002)
            marker_state_last=mark_state(client.desk,started,expected_pid)
            begin=time.perf_counter()
            scale=run.u.GetDpiForWindow(int(window))/96
            rows=[]
            samples={}
            strongest_ring=0
            while time.perf_counter()-begin<7:
                start=round((time.perf_counter()-begin)*1000)
                image=frame(window)
                end=round((time.perf_counter()-begin)*1000)
                state,canvas,rail,colors,ink,complete,shell_metrics=classify(image,scale)
                rows.append(dict(start=start,end=end,state=state,canvas=canvas,rail=rail,colors=colors,
                                 ringPixels=ink,completeShell=complete,**shell_metrics))
                samples.setdefault(state,image)
                if state=='launch' and ink>strongest_ring:
                    strongest_ring=ink
                    samples[state]=image
                if state=='workspace' and complete and end>400:break
                time.sleep(.035)
            for key,im in samples.items():im.save(out/(key+'.png'))
            trace=work/'startup-timing.txt'
            if not no_hook:
                limit=time.perf_counter()+3
                while not trace.exists() and time.perf_counter()<limit:time.sleep(.05)
            states=list(samples)
            launch=[row for row in rows if row['state']=='launch']
            changing_ring=len({row['ringPixels'] for row in launch})>1
            home=next((row for row in rows if row['state']=='workspace' and row['completeShell']),None)
            visible_ms=round((presented-started)*1000)
            sample_offset=round((begin-presented)*1000)
            # A fast launch graphic, a partial shell, or a later complete shell
            # cannot pass for a useful first visible application frame.
            mark_receipt=None if marker is None else dict(
                **{key:value for key,value in marker.items() if key not in ('observedAt','visibleMs')},
                visibleMs=round((marker['observedAt']-started)*1000),
                goneMs=None if marker_gone is None else round((marker_gone-started)*1000),
                goneAfterPresentationMs=None if marker_gone is None else round((marker_gone-presented)*1000),
                residual=marker_state_last is not None)
            mark_ok=(marker is not None and marker['validStyle'] and marker['observedAt']<=shown
                     and marker_gone is not None and marker_gone>=presented
                     and marker_gone-presented<=.75 and marker_state_last is None)
            success=rows[0]['state']=='workspace' and rows[0]['completeShell'] and not launch and (not require_mark or mark_ok)
            result=dict(status='PASS' if success else 'FAIL',source='PrintWindow, private desktop',exe=str(exe),link=str(link),scale=scale,
                        nativeShowMs=round((shown-started)*1000),hiddenMs=round((presented-shown)*1000),
                        processCreatedMs=created_ms,
                        processToNativeShowMs=round((shown-started)*1000)-created_ms if created_ms is not None else None,
                        visibleMs=visible_ms,workspaceMs=visible_ms+sample_offset+home['end'] if home else None,
                        visibleToWorkspaceMs=sample_offset+home['end'] if home else None, sampleOffsetMs=sample_offset,
                        changingRing=changing_ring, firstLaunchSampleMs=launch[0]['end'] if launch else None,
                        history=history,hook=not no_hook,requireMark=require_mark,mark=mark_receipt,markAccepted=mark_ok,
                        frames=rows,
                        trace=trace.read_text(encoding='utf-8').splitlines() if trace.exists() else [])
            run.put(out/'receipt.json',result)
            print(result['status'],states,[(r['start'],r['end'],r['state']) for r in rows][:18],result['trace'])
            return success
        finally:
            if owned is not None:
                if win32process.GetExitCodeProcess(owned)==259:
                    win32process.TerminateProcess(owned,0)
                    win32event.WaitForSingleObject(owned,5000)
                owned.Close()
            client.stop()
            if launcher is not None and launcher!=owned:
                launcher.Close()


if __name__=='__main__':
    if sys.argv[1:2]==['--shell']:
        shell_launch(Path(sys.argv[2]),Path(sys.argv[3]))
    else:
        parser=argparse.ArgumentParser()
        parser.add_argument('--exe',type=Path,required=True)
        parser.add_argument('--link',type=Path)
        parser.add_argument('--out',type=Path,required=True)
        parser.add_argument('--history',action='store_true')
        parser.add_argument('--no-hook',action='store_true')
        parser.add_argument('--require-mark',action='store_true',help='Require the app startup mark before the complete shell.')
        args=parser.parse_args()
        if not observe(args.exe.resolve(),args.link.resolve() if args.link else None,args.out.resolve(),args.history,args.no_hook,args.require_mark):
            raise SystemExit(1)
