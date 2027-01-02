"""Private desktop layout acceptance for the registered Local AI client."""
from pathlib import Path
import argparse, ctypes, errno, json, os, time, traceback, tempfile, shutil, uuid, hashlib
from ctypes import wintypes
import win32service as svc, win32process as proc, win32event as event, win32con as con, win32gui as gui
import pywintypes
import socket, re
import geometry

u=ctypes.windll.user32
u.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
HERE=Path(__file__).resolve().parent
HOOK=HERE/'bin/Release/net10.0-windows10.0.26100.0/WorkspaceWindowProbe.dll'
MODES={
 'chat':('ChatModeItem','ChatTaskStatusSurface','TranscriptShell','ChatComposerSurface','ChatCommandSurface','SendButton'),
 'video':('VideoModeItem','VideoTaskStatusSurface','VideoPreviewSurface','VideoComposerSurface','VideoCommandSurface','StartVideoButton'),
 'hanhua':('HanhuaModeItem','HanhuaTaskStatusSurface','HanhuaPrimarySurface','HanhuaComposerSurface','HanhuaCommandSurface','HanhuaComposerStartButton')}
COMPOSER_INNER={
 'chat':('MessageInput','SendButton'),
 'video':('VideoPromptInput','StartVideoButton'),
 'hanhua':('HanhuaPickFolderSurface','HanhuaComposerStartButton')}
COMPOSER_TOOLS={
 'chat':'ChatComposerTools',
 'video':'VideoComposerTools',
 'hanhua':'HanhuaSubmitActions'}
COMPOSER_TOOL_ITEMS={
 'chat':('AttachChatFileButton','ExpandChatInputButton','ChatInputInfoButton'),
 'video':('VideoConditioningMode','VideoJobParametersExpander','ExpandVideoInputButton',
          'InsertVideoPromptTemplateButton','VideoComposerMoreButton'),
 'hanhua':('HanhuaComposerMoreButton','HanhuaComposerInfoButton')}


def composer_tools(mode, bounds):
    tools = {"tools": bounds.get(COMPOSER_TOOLS[mode])}
    if mode == "hanhua":
        tools["toolItems"] = [bounds[key] for key in COMPOSER_TOOL_ITEMS[mode] if key in bounds]
    return tools


def put(f,obj):
    f.write_text(json.dumps(obj,ensure_ascii=False,indent=2),encoding='utf-8')
def get(f):return json.loads(f.read_text(encoding='utf-8'))


def retryable_reply_lock(error):
    """Recognize Windows sharing violations normalized by Python's CRT layer."""
    return isinstance(error, PermissionError) and (
        getattr(error, 'winerror', None) in (32, 33)
        or (error.errno == errno.EACCES and getattr(error, 'winerror', None) is None)
    )


def await_reply(reply, ensure_running, *, context, timeout_seconds=14, interval_seconds=.035):
    """Consume one already-published reply without replaying its UI request."""
    deadline = time.monotonic() + timeout_seconds
    while time.monotonic() < deadline:
        if reply.exists():
            try:
                result = get(reply)
                reply.unlink()
                return result
            except PermissionError as error:
                if not retryable_reply_lock(error):
                    raise
        ensure_running()
        time.sleep(interval_seconds)
    raise TimeoutError(f'{context}: timed out waiting for an unlocked reply')


def sha(exe):
    names=['QwenLocalChat.WinUI.dll','QwenLocalChat.Core.dll','resources.pri','Assets/AppIcon.ico',
           'Assets/LocalAiSignature.png','Assets/AppIconMark.png']
    names.extend(path.relative_to(exe.parent).as_posix()
                 for pattern in ('Brand*.png','Conversation*.png') for path in sorted((exe.parent/'Assets').glob(pattern)))
    return {name:hashlib.sha256((exe.parent/name).read_bytes()).hexdigest() for name in names}


def picker_root(directory):
    """Use the same long path as the Windows picker even when TEMP contains an 8.3 alias."""
    return Path(directory).resolve(strict=True)


def _picker_text(hwnd):
    # GetWindowText cannot read a child edit in the picker process.
    buffer = ctypes.create_unicode_buffer(32768)
    gui.SendMessage(hwnd, con.WM_GETTEXT, len(buffer), ctypes.addressof(buffer))
    return buffer.value


def _type_save_path(dialog, edit, path):
    # WM_SETTEXT can read back correctly while the shell still accepts its
    # default name. Use the edit's input path, scoped to this private dialog.
    gui.SendMessage(dialog, con.WM_NEXTDLGCTL, edit, 1)
    gui.SendMessage(edit, con.EM_SETSEL, 0, -1)
    units = memoryview(str(path).encode("utf-16-le")).cast("H")
    for unit in units:
        gui.SendMessage(edit, con.WM_CHAR, unit, 1)


def _owns_picker(client, window):
    # The hosted Shell desktop can contain dialogs outside this test process.
    if getattr(client, "dname", None) != "Default":
        return True
    return (proc.GetWindowThreadProcessId(window)[1] == proc.GetWindowThreadProcessId(client.hwnd)[1]
            or gui.GetAncestor(window, con.GA_ROOTOWNER) == client.hwnd)


def check_save_destination(path):
    """A private desktop still shares Windows' error and overwrite sounds."""
    target = Path(path).absolute()
    if not target.parent.is_dir():
        raise FileNotFoundError(target.parent)
    if not target.suffix or target.name.endswith((" ", ".")):
        raise ValueError(f"Specify a complete filename including its extension: {target}")
    # Ask about the entry itself, including dangling links. Other I/O errors
    # must stop the probe too, rather than treating an inaccessible name as free.
    try:
        target.lstat()
    except FileNotFoundError:
        return target
    raise FileExistsError(f"Use a new test output path: {target}")


def check_open_file(path):
    source = Path(path).absolute()
    if not source.is_file():
        raise FileNotFoundError(source)
    return source


def drive_native_file_picker(client, file_path=None, *, saving=False, seconds=10):
    """Select an existing input or a new output, or cancel the test client's picker."""
    check = check_save_destination if saving else check_open_file
    if file_path is not None:
        file_path = check(file_path)
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        for window in client.desk.EnumDesktopWindows():
            try:
                if (gui.GetClassName(window) != "#32770" or not gui.IsWindowVisible(window)
                        or not _owns_picker(client, window)):
                    continue
            except pywintypes.error as error:
                if error.winerror != 1400:
                    raise
                continue
            if file_path is None:
                gui.PostMessage(window, con.WM_CLOSE, 0, 0)
                return "cancelled"
            edits = []
            gui.EnumChildWindows(window, lambda hwnd, _: edits.append(hwnd)
                                 if gui.GetClassName(hwnd) == "Edit" and gui.IsWindowVisible(hwnd) else None, None)
            if not edits:
                continue
            gui.SendMessage(edits[-1], con.WM_SETTEXT, 0, str(file_path))
            check(file_path)
            gui.PostMessage(gui.GetDlgItem(window, 1), con.BM_CLICK, 0, 0)
            return "selected"
        time.sleep(.05)
    raise RuntimeError("Native file picker was unavailable")


def drive_native_folder_picker(client, path=None):
    """Drive the native picker on the probe's isolated desktop."""
    # This legacy entry also drives Markdown exports and model selection.
    # An existing .md file is still a save collision. A folder named *.md is valid.
    saving = path is not None and Path(path).suffix.lower() == '.md' and not Path(path).is_dir()
    if saving:
        path = check_save_destination(path)
    elif path is not None:
        path = Path(path).absolute()
        if not path.exists():
            raise FileNotFoundError(path)
    filename_edit = None
    confirmed = False
    deadline=time.monotonic()+10
    while time.monotonic()<deadline:
        for window in client.desk.EnumDesktopWindows():
            try:
                is_dialog = (gui.GetClassName(window)=='#32770' and gui.IsWindowVisible(window)
                             and _owns_picker(client, window))
            except pywintypes.error as error:
                if error.winerror != 1400:
                    raise
                continue  # A transient window closed after EnumDesktopWindows.
            if not is_dialog:
                continue
            if path is None:
                gui.PostMessage(window,con.WM_CLOSE,0,0)
                return 'cancelled'
            edits=[]
            def find_edit(hwnd, found):
                if gui.GetClassName(hwnd)=='Edit' and gui.IsWindowVisible(hwnd):
                    parent=gui.GetClassName(gui.GetParent(hwnd))
                    found.append((hwnd,parent))
            gui.EnumChildWindows(window,find_edit,edits)
            if not edits: continue
            if saving:
                # Other edits (e.g. search) can be visible before the save name is initialized.
                # Find the actual suggested name rather than relying on class or enumeration order.
                handles = [hwnd for hwnd, _ in edits]
                if filename_edit not in handles:
                    matches = [hwnd for hwnd in handles if re.fullmatch(
                        r'local-ai-(?:reply|chat|draft)-\d{8}-\d{6}(?:\.md)?', _picker_text(hwnd), re.I)]
                    if len(matches) != 1:
                        continue
                    filename_edit, = matches
                    confirmed = False
                if _picker_text(filename_edit) != str(path):
                    _type_save_path(window, filename_edit, path)
                    confirmed = False
                    continue
                # Let the dialog process its pending initialization before committing the path.
                if not confirmed:
                    confirmed = True
                    continue
                check_save_destination(path)
                gui.PostMessage(gui.GetDlgItem(window, 1), con.BM_CLICK, 0, 0)
                return 'selected'
            preferred=next((field for field in edits if field[1] in ('ComboBox','ComboBoxEx32')),edits[0])
            gui.SendMessage(preferred[0],con.WM_SETTEXT,0,str(path))
            if not path.exists():
                raise FileNotFoundError(path)
            gui.PostMessage(gui.GetDlgItem(window,1),con.BM_CLICK,0,0)
            return 'selected'
        time.sleep(.05)
    if saving:
        raise RuntimeError('Native save picker did not retain the requested full filename')
    raise RuntimeError('Native folder picker was unavailable')


def checkbox_mark(image, scale, x, y):
    """Measure the native 20 DIP indicator's interior, independent of its label."""
    square = round(20 * scale)
    pixels = image.crop((x, y, x + square, y + square))
    # Four DIP excludes the checked/unchecked outline itself. The visual
    # contract concerns the interior tick, so an empty outlined box is blank.
    inset = max(1, round(4 * scale))
    inner = pixels.crop((inset, inset, square - inset, square - inset))
    colors = inner.getcolors(maxcolors=inner.width * inner.height)
    fill = max(colors, key=lambda entry: entry[0])[1]
    mark = []
    for row in range(inset, square - inset):
        for column in range(inset, square - inset):
            color = pixels.getpixel((column, row))
            if sum(abs(channel - base) for channel, base in zip(color, fill)) > 70:
                mark.append((column, row))
    if not mark:
        return {"count": 0, "width": 0, "height": 0, "widthDip": 0, "heightDip": 0, "scale": scale}
    xs, ys = zip(*mark)
    return {
        "count": len(mark),
        "width": max(xs) - min(xs) + 1,
        "height": max(ys) - min(ys) + 1,
        "widthDip": (max(xs) - min(xs) + 1) / scale,
        "heightDip": (max(ys) - min(ys) + 1) / scale,
        "scale": scale,
    }


def wait_value(client, identifier, expected, seconds=4):
    deadline=time.monotonic()+seconds
    while time.monotonic()<deadline:
        if identifier in client.req('rects')['bounds']:
            actual=client.req('value',identifier).get('value')
            if actual==expected:return actual
        time.sleep(.06)
    raise AssertionError(f'{identifier} did not become {expected!r}')


def normalized_text(value):
    return (value or '').replace('\r\n','\n').replace('\r','\n')


def choose_and_cancel_again(client, identifier, folder):
    client.click('HanhuaPickFolderSurface')
    selected=drive_native_folder_picker(client,folder)
    chosen=wait_value(client,identifier,str(folder))
    client.click('HanhuaPickFolderSurface')
    cancelled=drive_native_folder_picker(client)
    after_cancel=wait_value(client,identifier,chosen)
    return dict(select=selected,selectedPath=chosen,cancelAfterSelect=cancelled,
                afterCancel=after_cancel)


def close_desktop(desktop):
    """Release this probe's handle exactly once, even across nested fixtures."""
    if not int(desktop):
        return
    desktop.CloseDesktop()
    # Some PyHDESK versions leave a closed handle on the wrapper. If Windows
    # reuses that value, finalizing this object can close the next desktop.
    if int(desktop):
        desktop.Detach()


class Client:
    def __init__(self,exe,dir,dense,history=False,desktop=None):
        self.dir=dir
        self.process=self.thread=None
        self.owns_desk=desktop is None
        self.dname=desktop[0] if desktop else 'LayoutQA'+uuid.uuid4().hex[:8]
        self.desk=desktop[1] if desktop else svc.CreateDesktop(self.dname,0,con.MAXIMUM_ALLOWED,None)
        self.exe=exe
        self.dense=dense
        self.history=history
        self.preserve_reading=False
        self.extra_env={}
    def prepare_fixture(self, configure=None, *, preserve_settings=False):
        d=self.dir/'local-chat/data'
        d.mkdir(parents=True,exist_ok=True)
        runtime=self.dir/'runtime'
        runtime.mkdir(exist_ok=True)
        mapping={}
        for port in ('18135','18136','8188'):
            with socket.socket() as s:
                s.bind(('127.0.0.1',0))
                mapping[port]=str(s.getsockname()[1])
        for f in (HERE/'fixtures').glob('*.json'):
            raw=f.read_text(encoding='utf-8')
            # The profile loader checks file presence. Inert placeholders keep these
            # UI fixtures independent of installed models and never run inference.
            for leaf in re.findall('__FIXTURE__/([^"/]+)"',raw):
                if Path(leaf).name!=leaf: raise ValueError(leaf)
                (self.dir/leaf).touch()
            # Rewrite original endpoints once. A newly assigned port (e.g.
            # 58188) or directory name can itself contain a fixture port.
            raw = re.sub(r'("port"\s*:\s*|"BaseUri"\s*:\s*"http://127\.0\.0\.1:)(\d+)\b',
                         lambda m: m[1] + mapping.get(m[2], m[2]), raw)
            raw=raw.replace('__FIXTURE__',self.dir.as_posix())
            (runtime/f.name).write_text(raw,encoding='utf-8')
        # Loading the video workspace validates the workflow even with its service stopped.
        for profile in get(runtime/'video-model-profiles.json')['profiles']:
            workflow=Path(profile['WorkflowPath'])
            (self.dir/workflow).parent.mkdir(parents=True,exist_ok=True)
            shutil.copyfile(HERE.parents[2]/workflow,self.dir/workflow)
        if self.history:
            for f in (HERE/'fixtures'/'history').glob('*.json'):
                shutil.copyfile(f,d/f.name)
        if not preserve_settings or not (d/'settings.json').exists():
            put(d/'settings.json',dict(startup_model='none', startup_page='chat',use_memos=False,save_chat_logs=False))
        if not (d/'appearance.json').exists():put(d/'appearance.json',dict(PaletteId='orbit',ArtworkId='orbit'))
        reading=d/'reading-layout.json'
        if not self.preserve_reading or not reading.exists():
            put(reading,dict(CompactDensity=self.dense, **getattr(self,'ratios',{})))
        if configure is not None:
            configure(self.dir)
        env=dict(os.environ, LOCAL_AI_FRAME_TEST=str(self.dir), QWEN_LOCAL_CHAT_ROOT=str(d.parent),DOTNET_STARTUP_HOOKS=str(HOOK))
        env.update(self.extra_env)
        return env
    def start(self, configure=None, *, preserve_settings=False):
        from probe_payload import check_launch
        # A Debug bin folder may have AppxManifest.xml without any package
        # identity. Only the dedicated package runner supplies that identity.
        length = wintypes.UINT()
        status = ctypes.windll.kernel32.GetCurrentPackageFullName(ctypes.byref(length), None)
        check_launch(self.exe, packaged=(status == 122 and length.value > 0))
        env=self.prepare_fixture(configure, preserve_settings=preserve_settings)
        st=proc.STARTUPINFO();st.lpDesktop=self.dname
        self.process,self.thread,pid,_=proc.CreateProcess(str(self.exe),f'"{self.exe}"',None,None,False,con.CREATE_UNICODE_ENVIRONMENT,env,str(self.exe.parent),st)
        for _ in range(160):
            self.ensure_running()
            try: wins=self.desk.EnumDesktopWindows()
            except pywintypes.error:wins=[]
            for w in wins:
                if (proc.GetWindowThreadProcessId(w)[1]==pid and gui.GetClassName(w)=='WinUIDesktopWin32WindowClass'
                        and gui.IsWindowVisible(w)):
                    self.hwnd=int(w)
                    self.dpi=u.GetDpiForWindow(self.hwnd)
                    time.sleep(.9)
                    return
            time.sleep(.1)
        raise TimeoutError('Window did not open')
    def ensure_running(self):
        err=self.dir/'error.txt'
        if err.exists():raise RuntimeError(err.read_text(encoding='utf-8'))
        if proc.GetExitCodeProcess(self.process)!=259:
            raise RuntimeError(f'Client exited, code {proc.GetExitCodeProcess(self.process)}{self.diagnostic_tail()}')
    def diagnostic_tail(self):
        path=self.dir/'initialization-exceptions.jsonl'
        if not path.exists():return ''
        try:
            lines=path.read_text(encoding='utf-8').splitlines()[-20:]
            return '\ninitialization exceptions:\n'+'\n'.join(lines) if lines else ''
        except OSError:return ''
    def stop(self):
        if self.process:
            if proc.GetExitCodeProcess(self.process)==259:
                proc.TerminateProcess(self.process,0);event.WaitForSingleObject(self.process,5000)
            self.thread.Close();self.process.Close();self.thread=self.process=None
        if self.owns_desk:close_desktop(self.desk)
    def req(self,action,id='',value=None):
        f=self.dir/'reply.json'
        temp=self.dir/'req.tmp'
        put(temp,dict(action=action,id=id,value=value) if value is not None else dict(action=action,id=id))
        temp.replace(self.dir/'request.json')
        result=await_reply(f,self.ensure_running,context=f'{action} {id}')
        if isinstance(result,dict) and 'error' in result:
            observed=result.get('observed') or []
            init_errors=result.get('initializationExceptions') or []
            details=[]
            if result.get('historyFailure') is not None:
                details.append('history at failure: '+json.dumps(result['historyFailure'],ensure_ascii=False))
            if observed:details.append('observed UI: '+json.dumps(observed,ensure_ascii=False))
            if init_errors:details.append('initialization exceptions: '+'\n'.join(init_errors))
            suffix='\n'+'\n'.join(details) if details else self.diagnostic_tail()
            raise RuntimeError(f'{action} {id}: {result["error"]}{suffix}')
        return result
    def _input_site(self):
        # Address only this fixture's WinUI input window. Never send system-wide keys.
        sites = []
        pid = proc.GetProcessId(self.process)
        def collect(hwnd, _):
            if gui.GetClassName(hwnd) == "InputSiteWindowClass" and proc.GetWindowThreadProcessId(hwnd)[1] == pid:
                sites.append(hwnd)
            return True
        gui.EnumChildWindows(self.hwnd, collect, None)
        if len(sites) != 1:
            raise AssertionError(f"Expected one WinUI input site in fixture {pid}, got {len(sites)}")
        return sites[0]
    def window_key(self, key):
        import win32api
        site = self._input_site()
        flags = 1 | (win32api.MapVirtualKey(key, 0) << 16) | (0x1000000 if 0x21 <= key <= 0x2e else 0)
        gui.PostMessage(site, con.WM_KEYDOWN, key, flags)
        gui.PostMessage(site, con.WM_KEYUP, key, flags | 0xC0000000)
    def window_text(self, text):
        site = self._input_site()
        for char in text:
            gui.PostMessage(site, con.WM_CHAR, ord(char), 1)
    def expose_chat_menu_item(self, item):
        """Follow the visible grouped route, or the direct route on an older build.

        The caller has already opened More. Never reopen it or suppress a failed
        expansion; a missing/disabled target remains a failure at the caller.
        """
        groups = {
            "ChatReferencesGroup": {"ReferenceHistoryButton", "ChatDocumentLibrary", "ChatWebReadMenu", "ClipsFromComposer"},
            "ChatWritingGroup": {"ChatProgressMenuButton", "ChatRuleMenuButton", "MemorySourcesMenu"},
            "ChatSessionGroup": {"TemporaryChatMenu", "NewChatFromComposer", "ChatHistoryMenu", "DeleteChatFromComposer", "ApiReviewPreviousParametersItem", "ApiContextPreviewItem", "ChatApiMenu", "SaveLatestReplyButton", "ExportConversationButton", "ClearConversationButton"},
            "ChatVoiceGroup": {"VoiceDictate", "VoiceUndo", "VoiceReadInput"},
        }
        bounds = self.req('interactive-rects')['bounds']
        if item in bounds:
            return 'direct'
        group = next((key for key, members in groups.items() if item in members), None)
        if group and group in bounds:
            self.expand(group)
            if item not in self.req('interactive-rects')['bounds']:
                raise AssertionError(f"{item} was not exposed by {group}")
            return group
        raise AssertionError(f"Neither direct {item} nor its group is visible")

    def click(self,id):
        home_actions={'NewSessionButton':'NewChatFromComposer','DeleteSessionButton':'DeleteChatFromComposer',
                      'OpenClipsButton':'ClipsFromComposer'}
        if id in ('NewSessionButton','DeleteImageSessionButton','DeleteVideoSessionButton','DeleteHanhuaSessionButton','HanhuaPickFolderSurface'):
            bounds=self.req('rects')['bounds']
            if id not in bounds and 'ImageHomeMore' in bounds and id in ('NewSessionButton','DeleteImageSessionButton'):
                self.click('ImageHomeMore')
                id='StudioHomeNew' if id=='NewSessionButton' else 'StudioHomeDelete'
            if id not in bounds and 'StudioHomeCard' in bounds:
                if id=='HanhuaPickFolderSurface' and 'BeginHanhuaStudio' in bounds:
                    id='BeginHanhuaStudio'
                elif id!='HanhuaPickFolderSurface':
                    self.click('StudioHomeMore')
                    id='StudioHomeNew' if id=='NewSessionButton' else 'StudioHomeDelete'
        if id=='ExpandVideoInputButton':
            bounds=self.req('rects')['bounds']
            if id not in bounds and 'StudioExpandPrompt' in bounds:
                id='StudioExpandPrompt'
        if id in home_actions:
            bounds=self.req('rects')['bounds']
            if id not in bounds and 'ChatEmptyState' in bounds and 'MoreActionsButton' in bounds:
                self.click('MoreActionsButton')
                id=home_actions[id]
                self.expose_chat_menu_item(id)
        result=self.req('click',id);time.sleep(.28);return result
    def edit_video_draft(self, seconds=15):
        """Enter the editor only for checks that actually operate on the draft."""
        from footer_actions import wait_until
        def visible(key):
            return key in self.req("rects")["bounds"]
        wait_until(self, lambda: visible("VideoPromptInput") or visible("VideoEditDraft"), seconds=seconds)
        if not visible("VideoPromptInput"):
            self.click("VideoEditDraft")
        wait_until(self, lambda: visible("VideoPromptInput"), seconds=seconds)

    def expose_clip_action(self, key, seconds=6):
        """Follow the current toolbar or flyout. Never invoke a hidden command."""
        from footer_actions import wait_until
        def visible():
            return self.req("interactive-rects")["bounds"]
        wait_until(self, lambda: key in visible() or "ClipMenuButton" in visible(), seconds=seconds)
        if key not in visible():
            self.click("ClipMenuButton")
        wait_until(self, lambda: key in visible() and self.info(key)["enabled"], seconds=seconds)

    def click_clip_action(self, key, seconds=6):
        self.expose_clip_action(key, seconds)
        return self.click(key)

    def clip_metadata(self):
        from footer_actions import wait_until
        name, detail = "VideoResultNameText", "VideoResultDetailText"
        def ready():
            bounds = self.req("interactive-rects")["bounds"]
            return name in bounds and detail in bounds
        opened = not ready()
        if opened:
            self.click("ClipMenuButton")
        try:
            wait_until(self, ready)
            return self.req("value", name)["value"], self.req("value", detail)["value"]
        finally:
            if opened:
                self.req("close-flyout", "ClipMenuButton")
                wait_until(self, lambda: not ready())

    def open_hanhua_glossary(self):
        """Open the one glossary entry reachable in the current layout."""
        bounds=self.req('rects')['bounds']
        if 'HanhuaGlossaryQuickButton' in bounds:
            self.click('HanhuaGlossaryQuickButton')
        elif 'HanhuaComposerMoreButton' in bounds:
            self.click('HanhuaComposerMoreButton')
            self.click('HanhuaMoreGlossaryItem')
        elif 'HanhuaMoreButton' in bounds:
            self.click('HanhuaMoreButton')
            self.click('HanhuaMoreGlossaryItem')
        else:
            raise AssertionError('No reachable task glossary entry')
        return self.req('rects')['bounds']
    def toggle(self,id):
        result=self.req('toggle',id);time.sleep(.28);return result
    def toggle_state(self,id):
        return self.req('toggle-state',id)
    def toggle_track_colors(self,id):
        """Read the realized native ToggleSwitch tracks, rather than resource tokens."""
        return self.req('toggle-track-colors',id)
    def text_selection_colors(self,id):
        """Read the realized selection brush applied to a visible text input."""
        return self.req('text-selection-colors',id)
    def rich_text_selection_colors(self):
        """Read every realized selectable markdown/text reading surface."""
        return self.req('rich-text-selection-colors')
    def select_text(self,id):
        """Use the control's native SelectAll route before a selection screenshot."""
        return self.req('select-text',id)
    def selector_active_indicator(self,id):
        return self.req('selector-active-indicator',id)
    def set_value(self,id,value):
        self.req('set',id,value);time.sleep(.15)
    def resize_composer(self,id,delta):
        return self.req('resize',id,str(delta))
    def restore_automatic(self,id):
        return dict(route='uia-invoke-reset-button',result=self.click(id))
    def info(self,id):
        return self.req('info',id)
    def focus(self,id):
        """Move keyboard focus through the production control's native focus route."""
        return self.req('focus',id)
    def move_focus(self,direction='next'):
        """Exercise XAML focus traversal without claiming to inject a physical key."""
        return self.req('move-focus','',direction)
    def expand(self,id):
        self.req('expand',id);time.sleep(.15)
    def select(self,id,value):
        if id in ('VideoSessionPicker','HanhuaSessionPicker','ImageHistory'):
            bounds=self.req('rects')['bounds']
            if ('StudioHomeCard' in bounds or 'ImageIntroduction' in bounds) and id not in bounds:
                if 'BrowseRecentChats' in bounds:
                    self.click('BrowseRecentChats')
                else:
                    self.click('ImageHomeMore' if id=='ImageHistory' else 'StudioHomeMore')
                    self.click('StudioHomeHistory')
                prefix={'VideoSessionPicker':'BrowseVideo_', 'HanhuaSessionPicker':'BrowseHanhua_', 'ImageHistory':'BrowseImage_'}[id]
                self.click(prefix+value)
                selected=self.req('selected',id)
                if selected['id']!=value:
                    raise AssertionError(f'History requested {value}, got {selected}')
                return
        if id in ('HanhuaKind','HanhuaEngine'):
            choices={('HanhuaKind','game'):'HanhuaGameSegment',('HanhuaKind','image'):'HanhuaImageSegment',
                     ('HanhuaEngine','local'):'HanhuaLocalSegment',('HanhuaEngine','aliyun'):'HanhuaCloudSegment'}
            target=choices.get((id,value))
            if target and target in self.req('rects')['bounds']:
                self.click(target)
                selected=self.req('selected',id)
                if selected['id']!=value:
                    raise AssertionError(f'Segment {target} did not select {value}: {selected}')
                return
        if id=='SessionPicker':
            bounds=self.req('rects')['bounds']
            if 'ChatEmptyState' in bounds and id not in bounds:
                if 'BrowseRecentChats' in bounds:
                    self.click('BrowseRecentChats')
                else:
                    self.click('MoreActionsButton')
                    self.expose_chat_menu_item('ChatHistoryMenu')
                    self.click('ChatHistoryMenu')
                self.click('BrowseChat_'+value)
                selected=self.req('selected',id)
                if selected['id']!=value:
                    raise AssertionError(f'Browse chat requested {value}, got {selected}')
                return
        self.req('select',id,value);time.sleep(.28)
    def popup_select(self,id,value):
        """Choose through the opened ComboBox popup's UIA item, not SelectedItem."""
        result=self.req('popup-select',id,value);time.sleep(.28);return result
    def resize(self,width,height,*,allow_offscreen=False):
        if width=='maximize':gui.ShowWindow(self.hwnd,con.SW_MAXIMIZE)
        elif width=='restore':gui.ShowWindow(self.hwnd,con.SW_RESTORE)
        else:
            flags = con.SWP_NOACTIVATE | con.SWP_NOZORDER
            if allow_offscreen:
                # Exercise a real XAML viewport wider than a headless runner's
                # desktop without changing its display mode or maximize behavior.
                flags |= con.SWP_NOSENDCHANGING
            gui.SetWindowPos(self.hwnd,0,20,20,round(width*self.dpi/96),round(height*self.dpi/96),flags)
        time.sleep(.46)
    def shot(self,path):
        self.req('capture')
        shutil.copyfile(self.dir/'frame.png',path)
    def caption(self,top,scale):
        # DWM returns window-relative physical coordinates, XAML is client-relative DIP.
        rect=wintypes.RECT()
        result=ctypes.windll.dwmapi.DwmGetWindowAttribute(self.hwnd,5,ctypes.byref(rect),ctypes.sizeof(rect))
        _,client_top=gui.ClientToScreen(self.hwnd,(0,0))
        wx,wy,_,_=gui.GetWindowRect(self.hwnd)
        native=(rect.bottom+wy-client_top)/scale if not result and rect.right>rect.left and 0<rect.bottom<200 else None
        return dict(xaml=top,native=native,safe=max(top,native or 0))
    def hit(self,x,y,scale):
        px,py=gui.ClientToScreen(self.hwnd,(round(x*scale),round(y*scale)))
        return gui.SendMessage(self.hwnd,con.WM_NCHITTEST,0,(px&0xffff)|((py&0xffff)<<16))
    def move_pointer(self,x,y,scale):
        """Attempt the native window mouse route on the probe's private desktop.

        Some private-desktop WinUI surfaces do not promote this message to a
        PointerEntered event.  Callers record that outcome separately from the
        production keyboard-focus route instead of treating it as a hover proof.
        """
        px,py=round(x*scale),round(y*scale)
        try:
            # WinUI's pointer source usually lives below the top-level HWND in a
            # DesktopChildSiteBridge/InputSite child. Route the native message to
            # the deepest child under the requested client point, in coordinates
            # that belong to that child.
            screen=gui.ClientToScreen(self.hwnd,(px,py))
            target=self.hwnd
            chain=[]
            flags=con.CWP_SKIPINVISIBLE | con.CWP_SKIPDISABLED | con.CWP_SKIPTRANSPARENT
            while True:
                local=gui.ScreenToClient(target,screen)
                child=gui.ChildWindowFromPointEx(target,local,flags)
                if not child or child == target:
                    break
                target=child
                chain.append(dict(hwnd=target,className=gui.GetClassName(target)))
            local=gui.ScreenToClient(target,screen)
            lparam=(local[0]&0xffff)|((local[1]&0xffff)<<16)
            gui.SendMessage(target,con.WM_MOUSEMOVE,0,lparam)
            time.sleep(.28)
            return dict(route='child-window-mousemove',x=x,y=y,targetClass=gui.GetClassName(target),chain=chain)
        except Exception as error:
            return dict(route='child-window-mousemove-error',x=x,y=y,error=str(error))
    def click_close_top_edge(self,close,scale):
        """Try the top edge through the real window message route before peer fallback."""
        x=close['x']+close['w']/2
        y=close['y']+min(2,close['h']/2)
        hit=self.hit(x,y,scale)
        if hit != geometry.HTCLIENT:
            return dict(method='peer-fallback-nonclient',hitTest=hit)
        try:
            cx,cy=round(x*scale),round(y*scale)
            lparam=(cx&0xffff)|((cy&0xffff)<<16)
            gui.SendMessage(self.hwnd,con.WM_MOUSEMOVE,0,lparam)
            gui.SendMessage(self.hwnd,con.WM_LBUTTONDOWN,con.MK_LBUTTON,lparam)
            gui.SendMessage(self.hwnd,con.WM_LBUTTONUP,0,lparam)
            time.sleep(.28)
            return dict(method='window-message-top-edge',hitTest=hit)
        except Exception as error:
            return dict(method='peer-fallback-message-error',hitTest=hit,error=str(error))

right=geometry.right
bottom=geometry.bottom
contains=geometry.contains
def settings_snapshot(client,r):
    b=r['bounds']
    close=b['CloseSettingsButton']
    title=client.caption(bottom(b['AppTitleBar']),r['scale'])
    hits=[client.hit(close['x']+close['w']/2,close['y']+y,r['scale']) for y in [2,close['h']/2]]
    return dict(close=close,titleBar=title,clearanceDip=close['y']-title['safe'],hitTest=hits)

def inspect_directory_entry(client, out):
    """Cancel on the empty home first, then select and cancel a replacement."""
    def home_state():
        bounds = client.req('rects')['bounds']
        return dict(entry=client.info('BeginHanhuaStudio'),
                    hint=client.req('value','SourceHint')['value'],
                    session=client.req('selected','HanhuaSessionPicker')['id'],
                    hasStart='HanhuaComposerStartButton' in bounds,
                    hasSource='HanhuaSourcePath' in bounds)

    before = home_state()
    client.shot(out/'ordinary-hanhua-home.png')
    client.click('BeginHanhuaStudio')
    cancelled = drive_native_folder_picker(client)
    after = home_state()
    folder = picker_root(client.dir)/'汉化目录选择验收'
    folder.mkdir(exist_ok=True)
    selected = choose_and_cancel_again(client, 'HanhuaSourcePath', folder)
    return dict(homeBefore=before, homeAfterCancel=after,
                nativePicker=dict(initialCancel=cancelled, before=before['hint'],
                                  afterInitialCancel=after['hint'], **selected))


def inspect(client,out,record,label,dense,baseline=False):
    from footer_actions import enter_studio
    import sys
    label=('dense-' if dense else '')+label
    state=dict(label=label,pages={})
    record['states'].append(state)
    def check(test,msg):
        if not test:record['errors'].append(f'{label}: {msg}')
    def read():
        r=client.req('rects')
        put(out/'last-bounds.json',r)
        return r
    ordinary = label=='ordinary' and not dense and not baseline
    for mode,(mid,*ids) in MODES.items():
        client.click(mid)
        directory = {}
        if mode=='hanhua' and ordinary:
            directory = inspect_directory_entry(client, out)
        elif mode in ('video','hanhua') and 'StudioHomeCard' in client.req('rects')['bounds']:
            enter_studio(sys.modules[__name__], client, mode)
        r=read()
        b=r['bounds']
        state.update(width=r['width'],height=r['height'],dpi=client.dpi)
        panel={s:b.get(id) for s,id in zip(('status','primary','composer','footer','action'),ids)}
        content_id, action_id = COMPOSER_INNER[mode]
        panel['inner']=dict(content=b.get(content_id),action=b.get(action_id),
                            **composer_tools(mode, b),
                            outerScroller='HanhuaComposerScrollViewer' in b if mode=='hanhua' else False)
        for k,id in [('workspace','WorkspaceLayoutHost'),('toolbar','WorkspaceModeToolbar'),('rail','WorkspaceRail'),('title','ChapterTitle'),('art','ChapterArtwork'),('label','SectionLabel')]:
            panel[k]=b.get(id)
        state['pages'][mode]=panel
        home=mode=='chat' and 'ChatEmptyState' in b
        studio = 'VideoStudioHeader' in b or 'HanhuaInspectorHeader' in b
        stacked = studio and panel['workspace'] and panel['workspace']['w'] < geometry.WIDE_SPLIT_MINIMUM
        split = mode!='chat' and not stacked and (studio or
            (panel['primary'] and panel['composer'] and right(panel['primary']) <= panel['composer']['x']+1))
        panel.update(welcome=home,split=bool(split),stacked=bool(stacked))
        required=['workspace','composer','action','primary','rail']
        if not home: required+=['toolbar']
        if not home and not split and not stacked and mode!='video':
            if mode=='hanhua' and not panel['footer']:
                check(any(k in b for k in COMPOSER_TOOL_ITEMS[mode]),'hanhua lost task controls with the footer hidden')
            else: required+=['footer']
        for key in required:
            check(panel[key] is not None,mode+' missing '+key)
        if home:
            check('TranscriptQuestionNavigator' not in b, 'empty chat still has transcript navigation')
            check(not panel['toolbar'] and not panel['footer'],'redundant chat controls above or below the welcome page')
            check('MoreActionsButton' in b,'welcome page lost session actions')
        check(panel.get('status') is None,mode+' idle workspace still has task status')
        client.shot(out/f'{label}-{mode}.png')
        if any(not panel[k] for k in required):continue
        workspace,card,foot,action=[panel[k] for k in ('workspace','composer','footer','action')]
        if stacked:
            check(contains(workspace,panel['primary']) and bottom(panel['primary'])<=card['y']+1,
                  mode+' compact preview is clipped or overlaps settings')
        if split:
            check(right(panel['primary'])<=card['x']+1 and bottom(panel['primary'])>card['y']+48,mode+' should have its own left work area and right settings')
            if mode=='video':
                check('VideoPreviewTimelineSurface' in b and contains(panel['primary'],b['VideoPreviewTimelineSurface']),'missing preview timeline')
        if panel.get('title'):
            check(contains(workspace,panel['title']) and (split or bottom(panel['title'])<=card['y']+1),mode+' heading clipped')
            if panel.get('art'):
                check(bottom(panel['art'])<=panel['title']['y']+1,mode+' heading overlaps artwork')
            if 'SecondRecentChat' in b and 'ResumeRecentChat' in b:
                a,z=b['ResumeRecentChat'],b['SecondRecentChat']
                check(4<=z['x']-right(a)<=26 and abs(a['w']-z['w'])<=1,'recent chats are not adjacent equal-width actions')
        hanhua_choices=['HanhuaGameSegment','HanhuaImageSegment','HanhuaLocalSegment','HanhuaCloudSegment'] if 'HanhuaGameSegment' in b else ['HanhuaKind','HanhuaEngine']
        ids={'hanhua':hanhua_choices+['HanhuaPickFolderSurface'],
             'chat':['AttachChatFileButton','ExpandChatInputButton'], 'video':['VideoPromptInput']}[mode]
        for id in ids: check(id in b and contains(card,b[id]),mode+' '+id+' clipped')
        if label.endswith('narrow') and panel['inner']['tools']:
            for id in COMPOSER_TOOL_ITEMS[mode]:
                if id in b:
                    row=b.get('ChatSubmitActions') if id=='ExpandChatInputButton' else panel['inner']['tools']
                    if mode=='video' and 'VideoStudioHeader' in b and id in ('VideoConditioningMode','VideoComposerMoreButton'):
                        row=b['VideoStudioHeader']
                    check(row and contains(row,b[id]),mode+' narrow tool '+id+' leaves its tools row')
        check(contains(card,action),mode+' primary action clipped')
        for key in ('toolbar','composer','footer'):
            if panel[key]:check(contains(workspace,panel[key]),mode+' '+key+' clipped by workspace')
        if foot:check(bottom(card)<=foot['y']+1,mode+' composer overlaps footer')
        if panel['toolbar']:check(bottom(panel['toolbar'])<=card['y']+1,mode+' composer overlaps toolbar')
        if mode=='hanhua':
            check('HanhuaComposerScrollViewer' not in b,
                  'hanhua composer retains an outer transparent scroll rail')
            if 'HanhuaPickFolderSurface' not in b:
                check(False,'hanhua full directory action is missing')
            else:
                picker=client.info('HanhuaPickFolderSurface')
                source=client.info('HanhuaSourcePath') if 'HanhuaSourcePath' in b else None
                start=client.info('HanhuaComposerStartButton')
                directory.update(source=source,picker=picker)
                panel['directoryPicker']=directory
                check(source is not None and source.get('control')=='TextBlock',
                      'hanhua selected source is missing or looks editable')
                check(picker.get('control')=='Button' and picker.get('enabled') is True,
                      'hanhua directory action is not an enabled button')
                check(start.get('enabled') is True,
                      'hanhua start action did not enable after a directory was selected')
            if ordinary and 'HanhuaPickFolderSurface' in b:
                native=directory['nativePicker']
                selected_session=client.req('selected','HanhuaSessionPicker')
                client.click('NewSessionButton')
                new_session=client.req('selected','HanhuaSessionPicker')
                check(new_session.get('id')!=selected_session.get('id'),
                      'hanhua new task reused selected directory task')
                client.click('ChatModeItem')
                client.click('VideoModeItem')
                client.click('HanhuaModeItem')
                client.select('HanhuaSessionPicker',selected_session.get('id'))
                restored_after_switch=wait_value(client,'HanhuaSourcePath',native['selectedPath'])
                client.select('HanhuaSessionPicker',new_session.get('id'))
                native.update(priorSession=selected_session, newSession=new_session,
                              restoredAfterWorkspaceSwitch=restored_after_switch,
                              startAfterSelect=start)
    if ordinary:
        chat_text='第一段在聊天编辑框内。\n第二段用于检查长文本切换后仍可继续编辑。'
        video_text='镜头从雨后的石阶缓慢推近。\n保留环境声与停顿，检查视频提示词切换后仍可输入。'
        client.click('ChatModeItem')
        client.set_value('MessageInput',chat_text)
        client.click('VideoModeItem')
        if 'BeginVideoStudio' in client.req('rects')['bounds']:
            enter_studio(sys.modules[__name__], client, 'video')
        client.set_value('VideoPromptInput',video_text)
        client.click('ChatModeItem')
        restored_chat=client.req('value','MessageInput').get('value')
        client.click('VideoModeItem')
        restored_video=client.req('value','VideoPromptInput').get('value')
        state['editorRoundTrip']=dict(chat=restored_chat,video=restored_video)
        check(normalized_text(restored_chat)==chat_text,'chat editor lost long text after workspace switch')
        check(normalized_text(restored_video)==video_text,'video editor lost long text after workspace switch')
        client.set_value('VideoPromptInput','')
        client.click('ChatModeItem')
        client.set_value('MessageInput','')
    def open_reading_settings():
        client.click('ChatModeItem')
        client.click('SettingsButton')
        client.click('ReadingSettingsSectionItem')

    def capture_density_snapshot(expected_on):
        r=read()
        snapshot=settings_snapshot(client,r)
        check(not geometry.settings_errors(snapshot,r['width']),
              'settings close is unsafe after density change')
        actual=client.toggle_state('CompactDensitySetting')
        check(actual.get('isOn') is expected_on,
              f'compact-density state did not become {expected_on}')
        snapshot['compactDensity']=actual.get('isOn')
        snapshot['width']=r['width']
        return snapshot,r

    def close_by_top_edge(snapshot,r,phase):
        activation=client.click_close_top_edge(snapshot['close'],r['scale'])
        after=read()['bounds']
        if 'CloseSettingsButton' in after:
            # Private desktops can ignore synthetic pointer messages.  The probe's
            # UIA peer is a distinct fallback and its use stays visible in receipt.
            peer=client.click('CloseSettingsButton')
            activation['method']='peer-fallback-after-'+activation['method']
            activation['peerResult']=peer
            after=read()['bounds']
        check('CloseSettingsButton' not in after,phase+' settings close did not activate')
        return activation

    if label == 'ordinary':
        open_reading_settings()
        initial=client.toggle_state('CompactDensitySetting')
        normalization=None
        if initial.get('isOn'):
            normalization=client.toggle('CompactDensitySetting')
            check(normalization.get('isOn') is False,'could not normalize compact density before the dynamic check')
        compact_toggle=client.toggle('CompactDensitySetting')
        check(compact_toggle.get('isOn') is True,'compact-density toggle did not turn on')
        compact_snapshot,compact_rects=capture_density_snapshot(True)
        compact_activation=close_by_top_edge(compact_snapshot,compact_rects,'compact')

        open_reading_settings()
        persisted_compact=client.toggle_state('CompactDensitySetting')
        check(persisted_compact.get('isOn') is True,'compact-density change was not retained while settings reopened')
        standard_toggle=client.toggle('CompactDensitySetting')
        check(standard_toggle.get('isOn') is False,'compact-density toggle did not turn back off')
        standard_snapshot,standard_rects=capture_density_snapshot(False)
        client.shot(out/f'{label}-settings.png')
        standard_activation=close_by_top_edge(standard_snapshot,standard_rects,'standard')
        state['settings']=standard_snapshot
        state['densityChange']=dict(
            initial=initial,
            normalization=normalization,
            compact=dict(toggle=compact_toggle,settings=compact_snapshot,closeActivation=compact_activation),
            standard=dict(toggle=standard_toggle,settings=standard_snapshot,closeActivation=standard_activation))
        check(compact_snapshot['compactDensity'] is not standard_snapshot['compactDensity'],
              'density check repeated the same state instead of compact then standard')
    else:
        # Do not change density during the dense sequence. Later resizes must
        # still be measured with the persisted value originally under test.
        client.click('ChatModeItem')
        client.click('SettingsButton')
        standard_rects=read()
        state['settings']=settings_snapshot(client,standard_rects)
        client.shot(out/f'{label}-settings.png')
        client.click('CloseSettingsButton')
        check('CloseSettingsButton' not in read()['bounds'],'settings did not close')
    b=standard_rects['bounds']
    tabs=b['SettingsSectionSelector']
    for ident in ['StarterSettingsSectionItem','AppearanceSettingsSectionItem','ImageSettingsSectionItem']:
        check(ident in b and contains(tabs,b[ident]),ident+' clipped')
    for error in geometry.state_errors(state):
        check(False,error)
    for error in geometry.composer_errors(state['pages'],common_vertical=True):
        check(False,error)
    directory = state['pages'].get('hanhua', {}).get('directoryPicker')
    # The ordinary profile also checks cancellation and session recovery.
    if ordinary:
        for error in geometry.directory_action_errors(directory or {}):
            check(False,error)

def inspect_history(client,out,record):
    """Exercise restore by stable ID, including deliberately duplicated titles."""
    state=dict(label='history',pages={})
    record['states'].append(state)
    cases=(
        ('chat','ChatModeItem','ChatComposerSurface','contains','SessionPicker','new-chat',
            [('chat-history','先读四十分钟'),('chat-same-title','白色咖啡店')]),
        ('video','VideoModeItem','VideoComposerSurface','value','VideoSessionPicker','video-empty',
            [('video-history','雨后河面上一艘木船缓慢经过，远景，安静环境声。'),('video-same-title','晨雾里的旧码头，固定镜头，只有水声。')]),
        ('hanhua','HanhuaModeItem','HanhuaComposerSurface','value','HanhuaSessionPicker','hanhua-empty',
            [('hanhua-history',r'D:\fixtures\汉化验收游戏'),('hanhua-same-title',r'D:\fixtures\同名汉化验收游戏')]))
    for name,mode,surface,read_action,picker,empty_id,records in cases:
        client.click(mode)
        before=client.req('rects')['bounds']
        from design_parity import recent_route_errors
        record['errors'].extend(recent_route_errors(name, before))
        prefix='RailHistory_'+name.title()+'_'
        if any(id.startswith('RailHistory_') and not id.startswith(prefix) for id in before):
            record['errors'].append(f'history: {name} displays entries from another workspace')
        empty_entry=prefix+empty_id
        if empty_entry in before:
            record['errors'].append(f'history: {name} empty session entered recent history')
        page=dict(records=[])
        state['pages'][name]=page
        order=[]
        for session_id,expected in records:
            entry=prefix+session_id
            if entry not in before:
                record['errors'].append(f'history: {name} rail entry missing: {entry}')
                continue
            order.append(before[entry]['y'])
            client.click(entry)
            after=client.req('rects')['bounds']
            target='VideoPromptInput' if name=='video' else 'HanhuaSourcePath' if name=='hanhua' else expected
            restored=client.req(read_action,target)
            actual=restored.get('value') if read_action=='value' else restored.get('contains')
            selected=client.req('selected',picker)
            page['records'].append(dict(id=session_id,entry=entry,restored=actual,selectedId=selected.get('id')))
            if surface not in after:
                record['errors'].append(f'history: {name} entry did not return to {surface}')
            matched = actual == expected if read_action == 'value' else actual is True
            if not matched:
                record['errors'].append(f'history: {name} {session_id} restored different content: {actual!r}')
            if selected.get('id') != session_id:
                record['errors'].append(f'history: {name} {session_id} picked {selected.get("id")!r}')
        if order != sorted(order):
            record['errors'].append(f'history: {name} records are not newest first: {order}')
        client.click('NewSessionButton')
        new_selected=client.req('selected',picker)
        page['newSelected']=new_selected
        if new_selected.get('id') in {session_id for session_id,_ in records}:
            record['errors'].append(f'history: {name} New reused a real record')
        if new_selected.get('id') == empty_id:
            # Fixture starts with this id already active, so a new command must not leave it selected.
            record['errors'].append(f'history: {name} New did not create a distinct empty session')
        client.click(prefix+records[0][0])
        entries=[key for key in client.req('rects')['bounds'] if key.startswith(prefix)]
        if empty_entry in entries:
            record['errors'].append(f'history: new empty {name} session appeared: {entries}')
        from theme_sweep import rail_pair, rail_selection
        shot=out/f'history-{name}.png'
        frame=client.req('rects')
        client.shot(shot)
        page['railSelection']=rail_selection(shot,frame,name)
        page['railPair']=rail_pair(shot,frame,name,prefix+records[0][0])
        from related_controls import compare
        page['peerGroups'], issues = compare({name:client.req('visual-peers')})
        record['errors'].extend(issues)
        selected=client.req('selected',picker)
        client.resize(460,675)
        if picker not in client.req('rects')['bounds'] or client.req('selected',picker)!=selected:
            record['errors'].append(f'history: {name} picker lost active session in narrow layout')
        # A duplicate title must still switch by its persistent id in the compact picker.
        compact_id, compact_expected = records[1]
        client.select(picker, compact_id)
        target='VideoPromptInput' if name=='video' else 'HanhuaSourcePath' if name=='hanhua' else compact_expected
        compact=client.req(read_action,target)
        compact_actual=compact.get('value') if read_action=='value' else compact.get('contains')
        compact_selected=client.req('selected',picker)
        page['compactPicker']=dict(id=compact_id,restored=compact_actual,selectedId=compact_selected.get('id'))
        compact_matches=compact_actual == compact_expected if read_action=='value' else compact_actual is True
        if not compact_matches or compact_selected.get('id') != compact_id:
            record['errors'].append(f'history: {name} compact picker did not restore {compact_id}')
        client.resize(960,740)


def inspect_rail_guidance(client, record):
    """Check progressive disclosure in the real rail at both layout breakpoints."""
    state = dict(label='rail-guidance', widths=[])
    record['states'].append(state)
    expected = {
        'ChatModeItem': ('对话', 'Ctrl+1'),
        'VideoModeItem': ('视频', 'Ctrl+2'),
        'HanhuaModeItem': ('汉化', 'Ctrl+3'),
        'ImageDockButton': ('生图', 'Ctrl+4'),
    }
    expected_history = {
        'RailHistory_Hanhua_hanhua-history': ('汉化验收游戏', False),
        'RailHistory_Hanhua_hanhua-older': ('较早的汉化任务：这是用于验证侧栏标题被截断后才显示全文的长名称', True),
    }
    for label, width, height, compact in (
        ('wide', 960, 740, False),
        ('compact', 460, 675, True),
        ('wide-return', 960, 740, False),
    ):
        client.resize(width, height)
        observed = client.req('rail-guidance')
        state['widths'].append(dict(label=label, width=width, modes=observed['modes'], history=observed['history']))
        if [mode['id'] for mode in observed['modes']] != list(expected):
            record['errors'].append(f'rail guidance: {label} order is {[mode["id"] for mode in observed["modes"]]!r}')
        for mode in observed['modes']:
            if mode['id'] not in expected:
                record['errors'].append(f'rail guidance: {label} has unknown entry {mode["id"]!r}')
                continue
            name, accelerator = expected[mode['id']]
            captions = mode['captions']
            visible_guidance = [caption for caption in captions if caption in (name, accelerator)]
            if compact:
                if visible_guidance:
                    record['errors'].append(f'rail guidance: {label} {mode["id"]} exposes captions {visible_guidance!r}')
            else:
                if name not in captions:
                    record['errors'].append(f'rail guidance: {label} {mode["id"]} loses its visible name')
                if accelerator in captions:
                    record['errors'].append(f'rail guidance: {label} {mode["id"]} repeats {accelerator} in the rail')
            if not mode['visible'] or mode['accessibleName'] != name:
                record['errors'].append(f'rail guidance: {label} {mode["id"]} loses its accessible navigation entry')
            if ' '.join((mode['tooltip'] or '').split()) != f'{name} {accelerator}':
                record['errors'].append(f'rail guidance: {label} {mode["id"]} tooltip is {mode["tooltip"]!r}')
            if mode['acceleratorKey'] != accelerator:
                record['errors'].append(f'rail guidance: {label} {mode["id"]} accelerator key is {mode["acceleratorKey"]!r}')
        for history in observed['history']:
            if bool(history['titleIsTrimmed']) != bool(history['tooltip']):
                record['errors'].append(
                    f'rail guidance: {label} {history["id"]} trim={history["titleIsTrimmed"]!r} tooltip={history["tooltip"]!r}')
            if history['id'] in expected_history and (history['title'], history['titleIsTrimmed']) != expected_history[history['id']]:
                record['errors'].append(
                    f'rail guidance: {label} {history["id"]} reads title {history["title"]!r}, trimmed={history["titleIsTrimmed"]}')
            if history['titleIsTrimmed'] and history['tooltip'] != history['title']:
                record['errors'].append(
                    f'rail guidance: {label} {history["id"]} tooltip does not preserve its full title')
        if not compact:
            ids = {item['id'] for item in observed['history']}
            for history_id in expected_history:
                if history_id not in ids:
                    record['errors'].append(f'rail guidance: {label} history item {history_id} is missing')


HEIGHT_BARS={
    'chat':('ChatModeItem','ChatInputResizeHandle','ChatInputResizeReset','ChatComposerSurface'),
    'video':('VideoModeItem','StudioHomeResizeHandle','StudioHomeResizeReset','StudioHomeCard'),
    'hanhua':('HanhuaModeItem','StudioHomeResizeHandle','StudioHomeResizeReset','StudioHomeCard'),
    'image':('ImageDockButton','ImageInputResizeHandle','ImageInputResizeReset','ImageComposerSurface'),
}


def composer_heights(client, out=None, phase=None):
    """Read the cards after normal page navigation, not injected ratios."""
    assert tuple(HEIGHT_BARS) == geometry.HEIGHT_WORKSPACES
    values={}
    for mode,(tab,_,_,surface) in HEIGHT_BARS.items():
        client.click(tab)
        rects=client.req('rects')['bounds']
        card=rects.get(surface)
        if card is None: raise AssertionError(f'{mode} missing {surface}')
        values[mode]=card['h']
        # Retain one representative manual, restart and restore frame. The
        # numeric receipt carries every origin-specific pass.
        if out is not None and phase in ('chat-manual','restart-manual','restored-automatic'):
            client.shot(out/f'height-{phase}-{mode}.png')
    return values


def require_shared_height(record, phase, values, tolerance=2):
    spread=max(values.values())-min(values.values())
    record['heightSync']['phases'][phase]=dict(heights=values,spreadDip=spread)
    # Automatic composition follows the actual contents of each surface.
    # A manual ratio remains a shared user choice in the stacked layout.
    if any(h < 40 for h in values.values()):
        record['errors'].append(f'height: {phase} missing usable editor: {values}')
    if phase=='restart-automatic':
        initial=record['heightSync']['phases']['initial']['heights']
        if any(abs(initial[k]-v)>tolerance for k,v in values.items()):
            record['errors'].append(f'height: automatic layout did not recover after restart: {initial} -> {values}')
    if ('manual' in phase or 'grown' in phase) and spread>tolerance:
        record['errors'].append(f'height: {phase} cards are not synchronized: {values}')


def require_shared_card_geometry(client, record, phase, tolerance=2):
    """Measure outer card and primary-action geometry after normal tab changes."""
    cards={}
    for mode,(tab,_,_,surface) in HEIGHT_BARS.items():
        client.click(tab)
        bounds=client.req('rects')['bounds']
        card=bounds.get(surface)
        action=bounds.get({'chat':'SendButton','video':'BeginVideoStudio','hanhua':'BeginHanhuaStudio','image':'ImageSubmit'}[mode])
        if not card or not action:
            record['errors'].append(f'height: {phase} {mode} is missing its card or primary action')
            continue
        cards[mode]=dict(card=card,action=action)
        if not contains(card,action):
            record['errors'].append(f'height: {phase} {mode} primary action is clipped')
    record['heightSync']['phases'][phase]['geometry']=cards
    if len(cards)!=len(HEIGHT_BARS): return
    for mode,measurements in cards.items():
        item=measurements['card']
        action=measurements['action']
        if bottom(item)-bottom(action)>46:
            record['errors'].append(f'height: {phase} {mode} primary action does not follow the editor bottom')


def wait_reading_layout(client, expected_manual, seconds=3):
    path=client.dir/'local-chat/data/reading-layout.json'
    deadline=time.monotonic()+seconds
    while time.monotonic()<deadline:
        try:
            data=get(path)
        except (OSError,json.JSONDecodeError):
            time.sleep(.06);continue
        manual=any(data.get(key) is not None for key in
                   ('ManualInputRatio','VideoInputRatio','HanhuaInputRatio'))
        if manual is expected_manual:
            return data
        time.sleep(.06)
    raise AssertionError(f'reading layout did not reach manual={expected_manual}')


def inspect_home_resize(client, record):
    """Cross both edges of the compact recents row in each direction."""
    _, handle, reset, card = HEIGHT_BARS['chat']
    samples = record['heightSync']['homeResize'] = []
    bounds = client.req('rects')['bounds']
    room = bounds['WorkspaceLayoutHost']['h'] - bounds[card]['h']
    # Sample either side of the former jumps, including the picture disappearing
    # before the last recent item folded. The same size must work in reverse.
    steps = [422, 418, 374, 370, 352, 351, 350, 348, 316, 312, 310, 304, 302, 300, 229, 225, 190]
    for target in steps + steps[-2::-1]:
        client.resize_composer(handle, room - target)
        room = target
        b = client.req('rects')['bounds']
        art = b.get('ChapterArtwork', {})
        current = dict(room=target, card=b[card]['h'], grip=b[handle]['y'], title=b['ChapterTitle']['h'],
                       art=art.get('h', 0), width=art.get('w', 0))
        # The visible line sits in the middle of the taller pointer target.
        if current['title'] > 60 or bottom(b['ChapterTitle']) >= current['grip'] + b[handle]['h'] / 2:
            record['errors'].append(f'height: default title wrapped or clipped at {target}: {current}')
        if samples:
            prev = samples[-1]
            delta = prev['room'] - target
            # Allow layout rounding at both ends. A taller card must not move
            # the grip down, enlarge the picture, or consume more than its delta.
            for key, scale in (('grip', 1), ('art', 1), ('width', 2)):
                change = (prev[key] - current[key]) / scale
                if not min(0, delta) - 1.5 <= change <= max(0, delta) + 1.5:
                    record['errors'].append(f'height: {key} jumped {prev} -> {current}')
            if abs(current['card'] - prev['card'] - delta) > 1.5:
                record['errors'].append(f'height: resize did not reach {target}: {current}')
        samples.append(current)
    if samples[0]['art'] < 90 or samples[0]['art'] - min(s['art'] for s in samples) < 50:
        record['errors'].append('height: expected a visible illustration that shrinks on drag')
    client.restore_automatic(reset)
    wait_reading_layout(client, False)


def inspect_shared_height(client,out,record):
    """Exercise the same routed resize behavior from every workspace.

    A private desktop does not reliably deliver physical pointer input to WinUI.
    The hook explicitly invokes the event subscribed by each Thumb's DragDelta
    handler and records that fallback route. Window/page navigation and all
    subsequent measurements occur normally in the real packaged client.
    """
    record['heightSync']=dict(mechanism='test-hook-resize-event',
                              physicalPointer='not reliable on private desktop',phases={})
    client.resize(880,740)
    inspect_home_resize(client,record)
    initial=composer_heights(client,out,'initial')
    require_shared_height(record,'initial',initial)
    require_shared_card_geometry(client,record,'initial')
    for index,(mode,(tab,handle,reset,_)) in enumerate(HEIGHT_BARS.items()):
        # Start each origin from automatic layout. Reset through a different
        # workspace so global behavior cannot be faked as a local reset.
        if index:
            other=next(name for name in HEIGHT_BARS if name != mode)
            client.click(HEIGHT_BARS[other][0])
            reset_result=client.restore_automatic(HEIGHT_BARS[other][2])
            time.sleep(.42)
            auto=composer_heights(client,out,f'{mode}-auto-before')
            require_shared_height(record,f'{mode}-auto-before',auto)
            require_shared_card_geometry(client,record,f'{mode}-auto-before')
            record['heightSync']['phases'][f'{mode}-auto-before']['restoreRoute']=reset_result
        client.click(tab)
        before=client.req('rects')['bounds'][HEIGHT_BARS[mode][3]]['h']
        grow=client.resize_composer(handle,96)
        time.sleep(.42)
        grown=client.req('rects')['bounds'][HEIGHT_BARS[mode][3]]['h']
        # A large upward move exercises the constrained-tail branch: before
        # shrinking, leave the originating page and verify that the expanded
        # card is already common to every workspace.
        if index==0:
            grown_values=composer_heights(client,out,f'{mode}-grown')
            require_shared_height(record,f'{mode}-grown',grown_values)
            require_shared_card_geometry(client,record,f'{mode}-grown')
            initial_top=record['heightSync']['phases']['initial']['geometry'][mode]['card']['y']
            grown_top=record['heightSync']['phases'][f'{mode}-grown']['geometry'][mode]['card']['y']
            if initial_top-grown_top <= 24:
                record['errors'].append(
                    f'height: {mode} +96 did not move the card top upward enough '
                    f'({initial_top:.2f} -> {grown_top:.2f})')
            # composer_heights ends on the last tab; return to the actual origin so
            # the following DragDelta calls stay on the same gesture path.
            client.click(tab)
            extra_grow=client.resize_composer(handle,64)
            time.sleep(.42)
            expanded=client.req('rects')['bounds'][HEIGHT_BARS[mode][3]]['h']
            expanded_values=composer_heights(client,out,f'{mode}-grown-160')
            require_shared_height(record,f'{mode}-grown-160',expanded_values)
            require_shared_card_geometry(client,record,f'{mode}-grown-160')
            record['heightSync']['phases'][f'{mode}-grown-160'].update(
                grownDip=grown,expandedDip=expanded,extraGrowRoute=extra_grow)
            client.click(tab)
            backoff=client.resize_composer(handle,-64)
            time.sleep(.42)
            record['heightSync']['phases'][f'{mode}-grown-160']['backoffRoute']=backoff
        shrink=client.resize_composer(handle,-48)
        time.sleep(.42)
        final=client.req('rects')['bounds'][HEIGHT_BARS[mode][3]]['h']
        if grown < before+36:
            record['errors'].append(f'height: {mode} +96 did not grow the card ({before:.2f} -> {grown:.2f})')
        if final > grown-18:
            record['errors'].append(f'height: {mode} -48 did not lower the card ({grown:.2f} -> {final:.2f})')
        values=composer_heights(client,out,f'{mode}-manual')
        require_shared_height(record,f'{mode}-manual',values)
        require_shared_card_geometry(client,record,f'{mode}-manual')
        layout=wait_reading_layout(client,True)
        record['heightSync']['phases'][f'{mode}-manual'].update(
            beforeDip=before,grownDip=grown,finalDip=final,growRoute=grow,shrinkRoute=shrink,
            savedLayout=layout)
        if layout.get('VideoInputRatio') is not None or layout.get('HanhuaInputRatio') is not None:
            record['errors'].append(f'height: {mode} wrote legacy per-page ratios: {layout}')

    # Restart against exactly the stored private data. Client.start has an
    # explicit preserve flag so it never replaces the preference under test.
    client.stop()
    restarted=None
    try:
        restarted=Client(client.exe,client.dir,client.dense,desktop=(client.dname,client.desk))
        restarted.preserve_reading=True
        restarted.start();restarted.resize(880,740)
        after_restart=composer_heights(restarted,out,'restart-manual')
        require_shared_height(record,'restart-manual',after_restart)
        require_shared_card_geometry(restarted,record,'restart-manual')
        record['heightSync']['phases']['restart-manual']['savedLayout']=wait_reading_layout(restarted,True)

        # Restore from another workspace, so this cannot be a local-only reset.
        restore_mode='chat' if mode != 'chat' else 'video'
        restarted.click(HEIGHT_BARS[restore_mode][0])
        restored=restarted.restore_automatic(HEIGHT_BARS[restore_mode][2])
        time.sleep(.42)
        automatic=composer_heights(restarted,out,'restored-automatic')
        require_shared_height(record,'restored-automatic',automatic)
        require_shared_card_geometry(restarted,record,'restored-automatic')
        stored_auto=wait_reading_layout(restarted,False)
        record['heightSync']['phases']['restored-automatic'].update(restoreRoute=restored,savedLayout=stored_auto)
        if any(stored_auto.get(key) is not None for key in ('ManualInputRatio','VideoInputRatio','HanhuaInputRatio')):
            record['errors'].append(f'height: restore automatic left a manual ratio: {stored_auto}')
    finally:
        if restarted: restarted.stop()

    after_auto_restart=None
    try:
        after_auto_restart=Client(client.exe,client.dir,client.dense,desktop=(client.dname,client.desk))
        after_auto_restart.preserve_reading=True
        after_auto_restart.start();after_auto_restart.resize(880,740)
        auto_restart=composer_heights(after_auto_restart,out,'restart-automatic')
        require_shared_height(record,'restart-automatic',auto_restart)
        require_shared_card_geometry(after_auto_restart,record,'restart-automatic')
        record['heightSync']['phases']['restart-automatic']['savedLayout']=wait_reading_layout(after_auto_restart,False)
    finally:
        if after_auto_restart: after_auto_restart.stop()
    for error in geometry.shared_height_errors(record['heightSync']['phases']):
        record['errors'].append(f'height: {error}')

def main():
    ap=argparse.ArgumentParser()
    ap.add_argument('--exe',type=Path,required=True)
    ap.add_argument('--out',type=Path,required=True)
    ap.add_argument('--baseline',action='store_true')
    ap.add_argument('--no-history',action='store_true',help='Skip the normally included isolated history recovery pass.')
    ap.add_argument('--composer-only',action='store_true',
                    help='Inspect one ordinary window for card alignment and directory interaction.')
    ap.add_argument('--height-only',action='store_true',
                    help='Exercise cross-workspace manual height, restart, and automatic restore.')
    ap.add_argument('--guidance-only',action='store_true',
                    help='Check responsive navigation and history guidance on the private desktop.')
    ap.add_argument('--landing-only',action='store_true',
                    help='Exercise fresh landing pages through wide, medium and narrow four-dock navigation.')
    ap.add_argument('--related-only',action='store_true',
                    help='Discover related controls and check transitions on the private desktop.')
    ap.add_argument('--change-ledger',type=Path,help='Validate the supplied UI change scope before probing peers.')
    args=ap.parse_args()
    if (args.related_only or args.change_ledger) and (args.guidance_only or args.landing_only or args.height_only or args.composer_only or args.baseline or args.no_history):
        ap.error('related checks require their own run or the full workspace probe')
    out=args.out;out.mkdir(parents=True,exist_ok=True)
    record=dict(status='RUNNING',exe=str(args.exe),states=[],errors=[])
    put(out/'receipt.json',record)
    desktop=None
    try:
        record['geometrySelfTest']=geometry.self_test()
        name='LayoutQA'+uuid.uuid4().hex[:8]
        desktop=(name,svc.CreateDesktop(name,0,con.MAXIMUM_ALLOWED,None))
        record['sha256']=sha(args.exe)
        if args.landing_only:
            import landing_continuity, operations, sys
            record['landing']=landing_continuity.check(sys.modules[__name__], operations, args.exe, out/'landing', desktop)
            record['errors'].extend(record['landing']['errors'])
            record['status']='FAIL' if record['errors'] else 'PASS'
            if record['status'] != 'PASS':
                raise SystemExit(1)
            return
        if not any((args.related_only,args.no_history,args.composer_only,args.height_only,args.guidance_only,args.baseline)):
            import landing_continuity, operations, sys
            record['landing']=landing_continuity.check(sys.modules[__name__], operations, args.exe, out/'landing', desktop)
            record['errors'].extend(record['landing']['errors'])
            put(out/'receipt.json',record)
        if args.related_only or not any((args.no_history,args.composer_only,args.height_only,args.guidance_only,args.baseline)):
            import related_controls, sys
            if args.change_ledger:
                related_controls.require_scope(get(args.change_ledger))
            peers = related_controls.check(sys.modules[__name__],args.exe,out/'related',desktop)
            record['related'] = peers
            record['errors'].extend(related_controls.evidence_errors(peers))
            put(out/'receipt.json',record)
        if not args.related_only and not args.no_history and not args.composer_only and not args.height_only:
            with tempfile.TemporaryDirectory(prefix='localai-history-',ignore_cleanup_errors=True) as tmp:
                app=Client(args.exe,Path(tmp),False,history=True,desktop=desktop)
                # This fixture compares a persistent vertical rail with its compact
                # form. Horizontal docks use the separately tested history drawer.
                app.ratios=dict(NavigationDock='left')
                try:
                    app.start();app.resize(960,740);inspect_history(app,out,record)
                    inspect_rail_guidance(app,record);put(out/'receipt.json',record)
                finally:app.stop()
        run_height = args.height_only or (not args.related_only and not args.baseline and not args.composer_only and not args.guidance_only)
        if run_height:
            with tempfile.TemporaryDirectory(prefix='localai-height-',ignore_cleanup_errors=True) as tmp:
                app=Client(args.exe,Path(tmp),False,desktop=desktop)
                try:
                    app.start();inspect_shared_height(app,out,record);put(out/'receipt.json',record)
                finally:
                    # inspect_shared_height terminates each staged process while
                    # retaining the private desktop for the next launch.
                    app.stop()
        if args.related_only or args.height_only or args.guidance_only or record['errors']:
            profiles=()
        else:
            profiles=('ordinary',) if args.composer_only else (('ordinary','dense') if args.baseline else ('ordinary','dense','manual'))
        for profile in profiles:
            dense=profile=='dense'
            with tempfile.TemporaryDirectory(prefix='localai-frame-',ignore_cleanup_errors=True) as tmp:
                app=Client(args.exe,Path(tmp),dense,desktop=desktop)
                # Reproduce the independently saved user proportions that exposed the
                # Han composer rail, while keeping all test data on the private desktop.
                if profile=='manual':app.ratios=dict(ManualInputRatio=.21156,VideoInputRatio=.15,HanhuaInputRatio=.26021)
                try:
                    app.start()
                    states=[('ordinary',960,740)] if args.composer_only else [('ordinary',960,740),('narrow',460,675)]
                    if profile=='manual':states=[('manual-'+k,w,h) for k,w,h in states]
                    if profile=='ordinary' and not args.baseline and not args.composer_only:
                        states += [('wide',1260,820),('maximized','maximize',0),('restored','restore',0)]
                    for name,w,h in states:
                        app.resize(w,h)
                        inspect(app,out,record,name,dense,args.baseline)
                        put(out/'receipt.json',record)
                finally:app.stop()
        if profiles and not args.baseline and not args.height_only and not args.composer_only:
            states={s['label']:s for s in record['states']}
            maximized,wide,restored=[states[s] for s in ('maximized','wide','restored')]
            if abs(restored['width']-wide['width'])>2 or abs(restored['height']-wide['height'])>2:
                record['errors'].append('restore did not recover the previous size')
            if (maximized['width'],maximized['height'])==(wide['width'],wide['height']):
                record['errors'].append('window size did not change on maximize')
        assert record['sha256']==sha(args.exe),'Package changed during test'
        record['status']='FAIL' if record['errors'] else 'PASS'
    except Exception:record.update(status='FAIL',exception=traceback.format_exc())
    finally:
        try:
            if desktop:close_desktop(desktop[1])
        finally:put(out/'receipt.json',record)
    if record['status'] != 'PASS':
        raise SystemExit(1)

if __name__=='__main__':main()
