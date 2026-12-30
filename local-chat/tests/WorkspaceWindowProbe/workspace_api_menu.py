"""Check first opening, tight slots and saved profiles by ID without contacting any server."""
from pathlib import Path
import argparse
import tempfile
import time

from image_generation import run, pressed, until, wait_for_workspace, normal_close
from workspace_api_flow import dialog, proof, active, TARGETS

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
            button=("ImageCompactMenu" if width<680 else "ImageModelMenu") if kind=="image" else "WorkspaceModelMenu"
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
            c.set_value("WorkspaceApiAddress","https://example.invalid/account-"+str(number)+"/v1")
            assert c.req("fixture-chat-api-key","WorkspaceApiKey","B" if number else "A") is True
            c.set_value("WorkspaceApiModel","model-with-a-long-name-same-id")
            proof(c,out/kind, "service-"+str(number))
            dialog(c)
        def scope(kind):
            return active(data,kind).get("ApiScopeId" if kind=="hanhua" else "apiScopeId")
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
