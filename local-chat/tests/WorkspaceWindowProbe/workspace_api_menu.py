"""Check first opening, tight slots and saved profiles by ID without contacting any server."""
from pathlib import Path
import argparse
import tempfile
import time

from image_generation import run, pressed, until, wait_for_workspace, normal_close
from workspace_api_flow import dialog, proof, active, TARGETS
from chat_api_quick import deny_replace

SETTINGS, FIRST, SECOND, LOCAL = ["QuickWorkspaceApi_"+key for key in ("Settings","0","1","Local")]


def verify(exe,out,language):
    out.mkdir(parents=True,exist_ok=True)
    log={}
    with tempfile.TemporaryDirectory(prefix="menu-workspace-") as folder:
        root=Path(folder)
        data=root/"local-chat/data"
        def setup(_):
            run.put(data/"reading-layout.json",dict(NavigationDock="top", InterfaceMotion=False,
                Workspaces=dict(RecentCount=0)))
            (data/"ui-language.txt").write_text(language,encoding="utf-8")
            if language=="en-US":
                run.put(data/"appearance.json",dict(PaletteId="lemon",ArtworkId="lemon"))
        c=run.Client(exe,root,False,history=True)
        c.extra_env["LOCAL_AI_USER_ROOT"]=str(root/"test-user")
        c.preserve_reading=True
        ids=lambda:c.req("interactive-rects")["bounds"]
        def opened(kind, choose, width=1080, expected=()):
            c.resize(width,820)
            button="WorkspaceModelMenu"
            until(lambda:button in c.req("rects")["bounds"])
            pressed(c,button)
            rows=until(lambda:[p["menuItemIds"] for p in c.req("open-tooltips")["popups"]
                if p["isOpen"] and p["childType"]=="MenuFlyoutPresenter"])
            assert len(rows)==1 and choose in rows[0] and "IFlyoutBaseMethods.ShowAt" not in c.diagnostic_tail(),rows
            for key in expected:
                assert key in rows[0] and rows[0].count(key)==1
            log.setdefault(kind,[]).append([width,choose,rows[0]])
            c.click(choose)
            if choose==SETTINGS:
                until(lambda:c.req("dialog-surface","count")["count"]==1)
                time.sleep(.2)
            else:
                until(lambda:choose not in ids())
        def create(kind, number):
            if number:
                c.click("WorkspaceApiNew")
            c.set_value("WorkspaceApiName","Studio")
            url="https://example.invalid/account-"+str(number)+"/v1"
            if number and kind == "image":
                c.set_value("WorkspaceApiAddress",url+"/draft")
                assert c.req("fixture-chat-api-key","WorkspaceApiKey","A")
            c.set_value("WorkspaceApiAddress",url)
            if number and kind == "image":
                until(lambda:"WorkspaceApiMessage" in ids())
                change=c.req("value","WorkspaceApiMessage")["value"]
                assert ("重新输入密钥" in change or "Enter a key for this destination" in change),change
                log["keyClearedNotice"]=change
            assert c.req("fixture-chat-api-key","WorkspaceApiKey","B" if number else "A") is True
            c.set_value("WorkspaceApiModel","model-with-a-long-name-same-id")
            proof(c,out/kind, "service-"+str(number))
            if number and kind == "image":
                retry_selection(kind)
            else:
                dialog(c)
        def scope(kind):
            return active(data,kind).get("ApiScopeId" if kind=="hanhua" else "apiScopeId")
        def retry_selection(kind):
            old = scope(kind)
            catalog = data / (kind+"-api.bin")
            before = catalog.read_bytes()
            with deny_replace(data / (kind+"-sessions.json")):
                # Keep the dialog open on a failed selection, so don't wait for its Closed event.
                c.click("PrimaryButton")
                until(lambda: catalog.read_bytes() != before)
                saved = catalog.read_bytes()
                def visible_warning():
                    rects = ids()
                    frame, text = rects.get("WorkspaceApiForm"), rects.get("WorkspaceApiMessage")
                    if not frame or not text or text["h"] <= 0:
                        return None
                    if frame["y"] - 1 <= text["y"] and text["y"] + text["h"] <= frame["y"] + frame["h"] + 1:
                        return dict(frame=frame, text=text)
                log.setdefault("visibleWarnings", {})[kind] = until(visible_warning)
                proof(c,out/kind,"saved-not-applied")
                status = c.req("value","WorkspaceApiMessage")["value"]
                assert ("已保存连接" in status or "Saved, but" in status) and scope(kind)==old, status
                target = c.req("selected","WorkspaceApiSaved")["id"]
                assert target and target != old, "editor did not return to the committed model"
                assert c.req("value","WorkspaceApiMessage")["value"]==status
                if kind == "hanhua":
                    guidance = "请检查文件是否被占用及磁盘空间" if language == "zh-CN" else "Check file access and free disk space"
                    assert guidance in status, status
                log.setdefault("selectionWarnings", {})[kind] = status
                log["savedNotApplied"]=status
            dialog(c)
            until(lambda: scope(kind)==target)
            assert catalog.read_bytes()==saved, "selection retry rewrote or duplicated the saved connection"
            log.setdefault("selectionRetry",[]).append(kind)
        try:
            c.start(configure=setup)
            wait_for_workspace(c)
            for kind,(mode,_) in TARGETS.items():
                print(kind, "switch",flush=True)
                (out/kind).mkdir()
                c.resize(1080,820)
                pressed(c,mode)
                assert "WorkspaceContinueShortcut" not in ids()
                assert "ResumeRecentChat" not in ids()
                opened(kind,SETTINGS,470)
                create(kind,0)
                a=scope(kind)
                assert a
                c.shot(out/kind/"compact.png")
                print(kind,"second",flush=True)
                opened(kind,SETTINGS,1080,[FIRST,LOCAL])
                create(kind,1)
                b=scope(kind)
                assert b and a!=b
                opened(kind,FIRST,470,[FIRST,SECOND,LOCAL])
                until(lambda:scope(kind)==a)
                opened(kind,SETTINGS,1080,[FIRST,SECOND])
                c.click("WorkspaceApiAddModel")
                assert not c.info("WorkspaceApiAddress")["enabled"]
                c.set_value("WorkspaceApiModel","second-model")
                if kind in ("video","hanhua"):
                    retry_selection(kind)
                else:
                    dialog(c)
                new=scope(kind)
                assert new not in (a,b,None)
                print(kind,"delete",flush=True)
                opened(kind,SETTINGS,470,[FIRST,SECOND,"QuickWorkspaceApi_2"])
                c.click("WorkspaceApiRemoveModel")
                dialog(c,"cancel")
                assert scope(kind)==new
                opened(kind,SETTINGS,470,[FIRST,SECOND,"QuickWorkspaceApi_2"])
                c.click("WorkspaceApiRemoveModel")
                dialog(c)
                until(lambda:not scope(kind))
                opened(kind,FIRST,470,[FIRST,SECOND])
                until(lambda:scope(kind)==a)
                opened(kind,LOCAL,470,[FIRST,SECOND])
                until(lambda:not scope(kind))
                opened(kind,SECOND,1080,[FIRST,SECOND])
                until(lambda:scope(kind)==b)
                c.shot(out/kind/"second.png")
                opened(kind,SETTINGS,1080)
                assert "account-1" in c.req("value","WorkspaceApiAddress")["value"]
                c.click("WorkspaceApiRemoveService")
                dialog(c)
                until(lambda:not scope(kind))
                opened(kind,FIRST,1080,[FIRST])
                until(lambda:scope(kind)==a)
                opened(kind,LOCAL,1080,[FIRST])
                until(lambda:not scope(kind))
                assert "IFlyoutBaseMethods.ShowAt" not in c.diagnostic_tail()
            normal_close(c)
            log["status"]="PASS"
        except Exception:
            try:
                c.shot(out/"unexpected.png")
                if c.req("dialog-surface","count")["count"]:
                    proof(c,out,"unexpected-dialog")
            except Exception:
                pass
            raise
        finally:
            run.put(out/"receipt.json",log)
            if c.process or int(c.desk):
                c.stop()
    print(language,log["status"])


if __name__=="__main__":
    args=argparse.ArgumentParser()
    args.add_argument("--exe",type=Path,required=True)
    args.add_argument("--out",type=Path,required=True)
    args.add_argument("--language",choices=("en-US","zh-CN","all"),default="all")
    opts=args.parse_args()
    for language in (["en-US","zh-CN"] if opts.language=="all" else [opts.language]):
        verify(opts.exe.resolve(strict=True),opts.out/language,language)
