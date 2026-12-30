"""Private desktop test for the real review controls in a completed image or RPG job."""
import argparse
from pathlib import Path
import shutil
import sys
import time

import run
from operations import wait_for_workspace
from hanhua_queue import wait_until
from image_single_file_export import _dialog, wait_for_export


CHILD = r'''
import json, hashlib, traceback, os, runpy, time, ctypes
from pathlib import Path
from tkinter import ttk, messagebox
def fail(*a,**kw): raise AssertionError(a)
messagebox.showerror=messagebox.showwarning=messagebox.showinfo=fail
messagebox.askyesno=messagebox.askokcancel=messagebox.askyesnocancel=fail
import sys
import win32gui, win32ui
from PIL import Image
toolroot=Path(toolroot)
sys.path.insert(0,str(toolroot))
rootdir=Path.cwd()
import rm_ui_appearance
rm_ui_appearance._active_workspace=lambda:rootdir.parent/"local-chat"
result=rootdir/"result.json"
proof={"kind":kind, "args":sys.argv[1:], "background":True}
def save(name, root):
    root.update_idletasks()
    hwnd=win32gui.GetParent(root.winfo_id())
    l,t,r,b=win32gui.GetWindowRect(hwnd)
    w,h=r-l,b-t
    dc=win32gui.GetWindowDC(hwnd)
    src=win32ui.CreateDCFromHandle(dc)
    mem=src.CreateCompatibleDC()
    bitmap=win32ui.CreateBitmap()
    bitmap.CreateCompatibleBitmap(src,w,h)
    mem.SelectObject(bitmap)
    try:
        if ctypes.windll.user32.PrintWindow(hwnd,mem.GetSafeHdc(),2):
            im=Image.frombuffer("RGB",(w,h),bitmap.GetBitmapBits(True),"raw","BGRX",0,1)
            im.save(rootdir/name)
    finally:
        win32gui.DeleteObject(bitmap.GetHandle())
        mem.DeleteDC();src.DeleteDC();win32gui.ReleaseDC(hwnd,dc)
def walk(widget):
    for w in widget.winfo_children():
        yield w
        yield from walk(w)
def wait(root,check,secs=30):
    end=time.monotonic()+secs
    while not check():
        root.update()
        if time.monotonic()>end:raise TimeoutError(proof)
        time.sleep(.05)
def check_bounds(win):
    win.update()
    buttons=[w for w in walk(win) if isinstance(w,ttk.Button) and w.winfo_toplevel()==win]
    for b in buttons:
        assert b.winfo_ismapped() and b.winfo_width()>10 and b.winfo_rootx()+b.winfo_width()<=win.winfo_rootx()+win.winfo_width()+1,(b.cget("text"),b.winfo_geometry(),win.winfo_geometry())
        assert b.winfo_rooty()+b.winfo_height()<=win.winfo_rooty()+win.winfo_height()+1,b.cget("text")
    return {x.cget("text"):x for x in buttons}
def inspect(self):
    main=self.root
    main.report_callback_exception=lambda t,e,b:proof.update(callback_error="".join(traceback.format_exception(t,e,b)))
    try:
        proof["theme"]=self.theme["id"]
        assert os.getenv("HANHUA_REVIEW_PREPARE")=="1"
        for w,h in [(825,585),(1130,730)]:
            main.geometry(f"{w}x{h}")
            main.update()
            buttons=check_bounds(main)
        proof["buttons"]=list(buttons)
        if kind=="game":
            self.mode.set("选项动作")
            main.update()
            keys=list(self.tree.get_children())
            expected=["打开技能树","选择角色","确认强化"]+(["打开技能树"] if repeat_event else [])
            assert [self.displayed[k]["action"] for k in keys]==expected
            self.tree.selection_set(keys[0]);main.update()
            buttons["填入动作"].invoke()
            assert self.editor.get("1.0","end-1c")=="打开技能树"
            self.note.set("写明这一步")
            buttons["只改此处"].invoke();main.update()
            buttons["建议同类"].invoke();main.update()
            dlg=self.memory_dialog
            proof["rejected"]=[r["reason"] for r in dlg.entries.values() if not r["eligible"]]
            assert len(proof["rejected"])==2
            if repeat_event:
                accepted=[key for key,row in dlg.entries.items() if row["eligible"]]
                assert accepted==[keys[3]] and not dlg.checked and dlg.confirm.instate(["disabled"])
                def click_checkbox(key):
                    x,y,w,h=dlg.tree.bbox(key,"choose")
                    for event in ("<ButtonPress-1>","<ButtonRelease-1>"):
                        dlg.tree.event_generate(event,x=x+w//2,y=y+h//2)
                        main.update()
                click_checkbox(keys[1])
                assert not dlg.checked and dlg.confirm.instate(["disabled"])
                click_checkbox(keys[3])
                assert dlg.checked=={keys[3]} and dlg.confirm.instate(["!disabled"])
                proof["batch_summary"]=dlg.notice.get()
                save("selection.png",dlg.win)
                dlg.confirm.invoke();main.update()
                def values():
                    return [self.displayed[key]["translation"] for key in keys]
                proof["batch_applied"]=values()
                assert values()==["打开技能树","是","是","打开技能树"]
                self.tree.selection_set(keys[0]);main.update()
                buttons["建议同类"].invoke();main.update()
                check_bounds(self.memory_dialog.win)["撤回上批"].invoke();main.update()
                proof["batch_undone"]=values()
                assert values()==["打开技能树","是","是","是"]
                self.tree.selection_set(keys[3]);main.update()
                buttons["本作记忆"].invoke();main.update()
                dlg=self.memory_dialog
                wait(main,lambda:"正在" not in dlg.notice.get())
                assert len(dlg.entries)==1 and dlg.confirm.instate(["!disabled"])
                dlg.confirm.invoke();main.update()
                proof["reference_only"]=self.editor.get("1.0","end-1c")
                assert proof["reference_only"]=="打开技能树" and values()[-1]=="是"
                self.editor.delete("1.0","end");self.editor.insert("1.0","是")
            else:
                assert len(dlg.entries)==2
                dlg.win.destroy()
            self.tree.selection_set(keys[1]);main.update()
        else:
            assert len(self.displayed)==4 and self.page.get().endswith(".png")
            key=next(k for k,r in self.displayed.items() if r["source"]=="はい")
            main.update()
            x,y,r,b=self.displayed[key]["box"]
            self.canvas.event_generate("<Button-1>",x=int(self.ox+(x+r)*self.scale/2),y=int(self.oy+(y+b)*self.scale/2))
            main.update()
            assert self.editing["id"]==key
            self.editor.delete("1.0","end");self.editor.insert("1.0","打开")
            self.note.set("这里进入技能树")
            buttons["只改此处"].invoke();main.update()
            assert self.displayed[key]["translation"]=="打开"
            assert self.state.pending(self.page.get())
            others=[k for k,r in self.displayed.items() if r["source"]=="いいえ"]
            self.tree.selection_set(others[0]);main.update()
        save("review.png",main)
        buttons["本作记忆"].invoke();main.update()
        dlg=self.memory_dialog
        wait(main,lambda:"正在" not in dlg.notice.get())
        proof["recall"]=dlg.notice.get()
        assert "MemOS" in proof["recall"] and "未就绪" not in proof["recall"]
        for w,h in [(745,415),(935,550)]:
            dlg.win.geometry(f"{w}x{h}");check_bounds(dlg.win)
        if kind=="game":
            assert len(dlg.entries)==1 and dlg.confirm.instate(["disabled"])
            save("memory.png",dlg.win)
        dlg.win.destroy()
        main.update()
        if kind=="game":
            buttons["写回中文副本"].invoke()
            main.update()
            ev=json.loads((self.state.dest/"data/Map001.json").read_text("utf-8-sig"))["events"]
            labels=[next(c for c in ev[i]["pages"][0]["list"] if c["code"]==102)["parameters"][0] for i in (5,6,8)]
            assert labels==[["打开技能树","否"],["是","否"],["是","否"]], labels
            proof["choices"]=labels
        elif render:
            if local_retry:
                # Use a body line, not the manual override, for the on-demand model request.
                body_key=next(k for k,r in self.displayed.items() if "スキルツリー" in r["source"])
                self.tree.selection_set(body_key);main.update()
                prior=self.state.review_path.read_bytes()
                original_text=self.editing["translation"]
                buttons["本地重译"].invoke()
                wait(main,lambda:not self.busy,140)
                main.update()
                proof["retry"]={"source":self.editing["source"],"candidate":self.editor.get("1.0","end-1c"),"status":self.status.get()}
                assert "候选" in self.status.get() and self.state.review_path.read_bytes()==prior,proof["retry"]
                self.editor.delete("1.0","end")
                self.editor.insert("1.0",original_text)
                self.tree.selection_set(key);main.update()
            page=self.state.pages[self.page.get()]
            digest=lambda:hashlib.sha256(page["dest"].read_bytes()).hexdigest()
            start=digest()
            before=time.monotonic()
            buttons["预览重绘"].invoke()
            main.update()
            proof["preview_feedback"]=self.status.get()
            proof["feedback_seconds"]=time.monotonic()-before
            assert self.busy and digest()==start
            wait(main,lambda:not self.busy,180)
            proof["elapsed"]=time.monotonic()-before
            assert self.preview is not None,(self.status.get(),proof)
            assert digest()==start and self.view.get()=="预览"
            proof["matched"]=self.preview.evidence
            buttons["写入这页"].invoke()
            main.update()
            assert digest()!=start and self.view.get()=="成品"
            proof["new_hash"]=digest()
            proof["old_hash"]=start
            proof["output"]=str(page["dest"])
        assert "callback_error" not in proof,proof
        proof["result"]="PASS"
    except BaseException:
        proof["error"]=traceback.format_exc()
    finally:
        result.write_text(json.dumps(proof,ensure_ascii=False,indent=2),"utf8")
        main.destroy()
try:
    if kind=="game":
        from rm_text_window import ReviewWindow as Window
    else:
        from image_text_window import ImageWindow as Window
    original=Window.__init__
    def observe(self,*a,**kw):
        original(self,*a,**kw)
        self.root.after(300,lambda:inspect(self))
    Window.__init__=observe
    runpy.run_path(str(toolroot/("rm_text_review.py" if kind=="game" else "image_text_review.py")),run_name="__main__")
except Exception:
    result.write_text(json.dumps({"error":traceback.format_exc()}),"utf8")
'''


def prepare(root,args):
    sys.path.insert(0,str(args.tools))
    pack=root/"pack"
    scripts=pack/"tools"
    scripts.mkdir(parents=True)
    entry="rm_text_review.py" if args.kind=="game" else "image_text_review.py"
    (scripts/entry).write_text("toolroot="+repr(str(args.tools))+"\nkind="+repr(args.kind)+"\nrender="+repr(args.render)+"\nlocal_retry="+repr(bool(args.model))+"\nrepeat_event="+repr(args.repeat_event)+"\n"+CHILD,"utf8")
    data=root/"local-chat/data"
    settings=run.get(data/"settings.json")
    settings.update(hanhua_pack_root=str(pack),hanhua_python_exe=sys.executable,hanhua_mit_root=str(args.mit),hanhua_engine="local")
    if args.model:
        assert args.server and args.render and args.kind=="image"
        profile_path=root/"runtime/model-profiles.json"
        profiles=run.get(profile_path)
        fill=next(p for p in profiles["profiles"] if p["id"]=="sakura-galtransl-7b-v3-7")
        fill["service"].update(server_executable=str(args.server),model_path=str(args.model),gpu_layers=22,
            context_size=4096,parallel_slots=1,use_jinja=True,auto_start_on_demand=True)
        settings["hanhua_fill_profile_id"]=fill["id"]
        run.put(profile_path,profiles)
    run.put(data/"settings.json",settings)
    run.put(data/"appearance.json",dict(paletteId=args.theme))
    if args.kind=="game":
        import rm_embed, rm_text_review
        source=root/"原作"
        dest=pack/"简中"
        work=pack/"work"/dest.name
        work.mkdir(parents=True)
        shutil.copytree(args.sample/"data",source/"data")
        if args.repeat_event:
            import copy
            map_file=source/"data/Map001.json"
            level=run.get(map_file)
            duplicate=copy.deepcopy(level["events"][5])
            duplicate["id"]=len(level["events"])
            level["events"].append(duplicate)
            run.put(map_file,level)
        shutil.copytree(source,dest)
        items,loc=rm_embed.extract_game(source/"data")
        items.update({"はい":"是","いいえ":"否"})
        run.put(work/"ManualTransFile.json",items)
        run.put(work/"locations.json",{"locations":loc})
        (work/"source.txt").write_text(str(source),"utf8")
        (dest/"来源.txt").write_text(str(source),"utf8")
        rm_text_review.publish(source,dest,work)
    else:
        work=pack/"work/_local_ai/active"
        shutil.copytree(args.sample,work)
        source=next((work/"typeset_in").glob("*.png"))
        dest=work/"out"
    now="2026-12-12T00:00:00+08:00"
    saved=dict(id="completed", title="Review", sourcePath=str(source),jobId="example",kind=args.kind,engine="localQwen",
               updatedAt=now,resultStatus="succeeded",resultOutputPath=str(dest),resultMessage="Ready")
    run.put(data/"hanhua-sessions.json",dict(version=1,active_id="completed",sessions=[saved],queue=[]))


def main(args):
    args.out.mkdir(parents=True,exist_ok=False)
    private=args.out/"private"
    client=run.Client(args.exe,private,False)
    try:
        client.start(configure=lambda root:prepare(root,args))
        client.resize(955,710)
        wait_for_workspace(client)
        client.click("HanhuaModeItem")
        panel=client.req("rects")["bounds"]
        proof={k:panel[k] for k in ("OpenHanhuaOutputButton","HanhuaReviewButton","HanhuaMoreButton")}
        if args.kind=="image":
            proof["HanhuaSaveImageButton"]=panel["HanhuaSaveImageButton"]
        assert client.info("HanhuaReviewButton")["enabled"]
        client.click("HanhuaReviewButton")
        receipt=private/"pack/result.json"
        wait_until(receipt.is_file,seconds=360 if args.render else 60)
        result=run.get(receipt)
        result["controls"]=proof
        result["dpi"]=client.dpi
        run.put(args.out/"receipt.json",result)
        assert result.get("result")=="PASS",result
        wait_until(lambda:client.info("HanhuaReviewButton")["enabled"])
        if args.kind=="image" and args.render:
            saved=args.out/"导出的译图.png"
            client.click("HanhuaSaveImageButton")
            _dialog(client,saved,saving=True)
            result["exported"]=wait_for_export(client, saved, result["new_hash"])
            run.put(args.out/"receipt.json",result)
        for path in (private/"pack").glob("*.png"):
            shutil.copy2(path,args.out/path.name)
    finally:
        client.stop()


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    for name in ("exe","out","tools","sample","mit"):
        parser.add_argument("--"+name,type=Path,required=True)
    parser.add_argument("--kind",choices=["image","game"],default="image")
    parser.add_argument("--theme",default="pine")
    parser.add_argument("--render",action="store_true")
    parser.add_argument("--repeat-event",action="store_true")
    parser.add_argument("--model",type=Path)
    parser.add_argument("--server",type=Path)
    main(parser.parse_args())
