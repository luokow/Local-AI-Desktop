"""Repeat an ordinary launch on one private desktop. Exercise real window handles and persistent drafts."""
from pathlib import Path
import argparse, json, time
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

    def target(self,index):
        windows=self.req('windows',str(index))['windows']
        self.hwnd=windows[index]['hwnd']
        return windows

def exercise(exe,out):
    out.mkdir(parents=True)
    evidence=[]
    for order in ((1,0),(0,1)):
        fixture=out/('first-'+str(order[0]))
        fixture.mkdir()
        c=WindowsClient(exe,fixture,False,True)
        c.extra_env={'LOCAL_AI_USER_ROOT':str(fixture/'user')}
        try:
            c.start()
            operations.wait_for_workspace(c)
            c.req('set','MessageInput','窗口一 独立草稿 A')
            c.relaunch()
            for step in range(35):
                windows=c.req('windows')['windows']
                if len(windows)==2 and all(v['visible'] for v in windows):break
                time.sleep(.12)
            entry={'windows':windows,'order':order}
            evidence.append(entry)
            run.put(out/'receipt.json',evidence)
            assert len(windows)==2 and len({v['hwnd'] for v in windows})==2,windows
            c.target(1)
            assert not c.req('value','MessageInput')['value']
            c.req('set','MessageInput','窗口二 独立草稿 B')
            b=c.req('rects')['bounds']
            if 'SessionPicker' in b:c.req('select','SessionPicker','chat-draft')
            else:
                if 'BrowseRecentChats' in b:c.click('BrowseRecentChats')
                else:
                    c.click('MoreActionsButton')
                    c.click('ChatHistoryMenu')
                c.click('BrowseChat_chat-draft')
            time.sleep(.3)
            assert c.req('value','MessageInput')['value']=='窗口二 独立草稿 B'
            c.target(0)
            assert c.req('value','MessageInput')['value']=='窗口一 独立草稿 A'
            c.target(1)
            c.click('VideoModeItem')
            time.sleep(.35)
            c.target(0)
            b=c.req('rects')['bounds']
            entry.update(primary=[i for i in b if i.startswith(('Video','Studio','ChatComposer','Hanhua'))][:22])
            c.shot(out/f'primary-{order[0]}.png')
            run.put(out/'receipt.json',evidence)
            if 'StudioHomeCard' in b:
                import overlay_theme
                overlay_theme.enter_video_studio(c)
            assert 'VideoComposerSurface' in c.req('rects')['bounds']
            c.click('ChatModeItem')
            assert c.req('value','MessageInput')['value']=='窗口一 独立草稿 A'
            entry.update(sameChatKept=True,studio=True)
            c.target(order[0])
            run.gui.PostMessage(c.hwnd,run.con.WM_CLOSE,0,0)
            time.sleep(.55)
            remaining=c.req('windows','0')['windows']
            visible=[i for i,w in enumerate(remaining) if w['visible']]
            assert len(visible)==1,remaining
            c.target(visible[0])
            survivor='窗口一 独立草稿 A' if order[1]==0 else '窗口二 独立草稿 B'
            assert c.req('value','MessageInput')['value']==survivor
            c.req('set','MessageInput',survivor+' 继续')
            normal_close(c)
            result=run.get(fixture/'local-chat/data/sessions.json')
            stored=json.dumps(result,ensure_ascii=False)
            assert '窗口一 独立草稿 A' in stored and '窗口二 独立草稿 B' in stored and survivor+' 继续' in stored
            active=next(s for s in result["sessions"] if s['id']==result['activeId'])
            assert active["draftInput"]==survivor+' 继续'
            entry.update(draftsPersisted=True,remainingWindowUsable=True,lastChatRestored=True)
            run.put(out/'receipt.json',evidence)
        finally:
            if c.process is not None:c.stop()

def ongoing(exe,out):
    from chat_continuity import wait_json
    folder=out/'jobs'
    folder.mkdir(parents=True)
    c=WindowsClient(exe,folder,False,True)
    c.extra_env={'LOCAL_AI_USER_ROOT':str(folder/'user')}
    doc=folder/'local-chat/data/sessions.json'
    try:
        c.start(operations.prepare_services)
        operations.wait_for_workspace(c)
        c.set_value('MessageInput','主窗口留稿 local-A')
        c.click('MoreActionsButton')
        c.click('NewWindowFromComposer')
        for _ in range(50):
            if len(c.req('windows')['windows'])==2:break
            time.sleep(.1)
        c.target(1)
        c.set_value('MessageInput','仅属于副窗口 runnable-B')
        c.click('SendButton')
        req=wait_json(folder/'chat-request-body.json',lambda r:bool(r.get('messages')))
        assert 'runnable-B' in str(req) and 'local-A' not in str(req)
        c.target(0)
        assert c.req('value','MessageInput')['value']=='主窗口留稿 local-A'
        c.set_value('MessageInput','主窗口再编辑 after-C')
        assert not c.req('contains','private-window-ok')['contains']
        (folder/'reply-to-chat').touch()
        saved=wait_json(doc,lambda d:'private-window-ok' in str(d))
        assert len([s for s in saved['sessions'] if 'private-window-ok' in str(s)])==1
        assert any('runnable-B' in str(s) and 'private-window-ok' in str(s) for s in saved['sessions'])
        assert c.req('value','MessageInput')['value']=='主窗口再编辑 after-C'
        assert not c.req('contains','private-window-ok')['contains']
        c.target(1)
        assert c.req('contains','private-window-ok')['contains']
        run.put(out/'jobs.json',dict(secondaryTurn=True,primaryDraftKept=True,isolatedReply=True))
    finally:
        (folder/'reply-to-chat').touch()
        (folder/'enable-model-fixture').unlink(missing_ok=True)
        for pid in folder.glob("listener-*.pid"):
            (folder/("exit-fixture-"+pid.read_text().strip())).touch()
        c.stop()

if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('--exe',type=Path,required=True)
    parser.add_argument('--out',type=Path,required=True)
    args=parser.parse_args()
    exercise(args.exe,args.out)
    ongoing(args.exe,args.out)
