"""Injected into a private test pack by hanhua_vision_probe. The sample is the public game demo."""
import hashlib
import json
import os
from pathlib import Path
import runpy
import sys
import time
from tkinter import messagebox, ttk
import traceback
import win32gui
import win32ui
from PIL import Image

toolroot=Path(cfg["toolroot"])
sys.path.insert(0,str(toolroot))
import vision_window

rootdir=Path.cwd()
result=rootdir/"vision-result.json"
proof={"engine":"local","warnings":[],"confirmation_prompts":[]}
kind=cfg["kind"]
def digest(path):return hashlib.sha256(path.read_bytes()).hexdigest()

def save(name,w):
    w.update_idletasks()
    hwnd=win32gui.GetParent(w.winfo_id())
    l,t,r,b=win32gui.GetWindowRect(hwnd)
    width,height=r-l,b-t
    dc=win32gui.GetWindowDC(hwnd)
    src=win32ui.CreateDCFromHandle(dc)
    mem=src.CreateCompatibleDC()
    bmp=win32ui.CreateBitmap()
    bmp.CreateCompatibleBitmap(src,width,height)
    mem.SelectObject(bmp)
    try:
        assert __import__("ctypes").windll.user32.PrintWindow(hwnd,mem.GetSafeHdc(),2)
        img=Image.frombuffer("RGB",(width,height),bmp.GetBitmapBits(True),"raw","BGRX",0,1)
        img.save(rootdir/name)
    finally:
        win32gui.DeleteObject(bmp.GetHandle())
        mem.DeleteDC()
        src.DeleteDC()
        win32gui.ReleaseDC(hwnd,dc)

def walk(w):
    for child in w.winfo_children():
        yield child
        yield from walk(child)

def bounds(win):
    win.update_idletasks()
    buttons={}
    for b in walk(win):
        if isinstance(b,ttk.Button) and b.winfo_toplevel()==win and b.winfo_ismapped():
            name=b.cget("text")
            assert b.winfo_width()>12 and b.winfo_rootx()+b.winfo_width()<=win.winfo_rootx()+win.winfo_width()+1,(name,b.winfo_geometry())
            assert b.winfo_rooty()+b.winfo_height()<=win.winfo_rooty()+win.winfo_height()+1,name
            buttons[name]=b
    return buttons

def wait(w,condition,seconds=190):
    deadline=time.monotonic()+seconds
    while not condition():
        w.update()
        if "callback_error" in proof:
            raise AssertionError(proof["callback_error"])
        if time.monotonic()>deadline:
            raise TimeoutError("UI did not reach the expected state")
        time.sleep(.03)
    w.update()

def fail(*args,**kwargs):
    proof["confirmation_prompts"].append(str(args))
    raise AssertionError(args)

def finish(win):
    out=result.with_suffix(".part")
    out.write_text(json.dumps(proof,ensure_ascii=False,indent=2),"utf8")
    out.replace(result)
    win.destroy()

def error(t,e,b):
    proof["callback_error"]="".join(traceback.format_exception(t,e,b))
    (rootdir/"callback.txt").write_text(proof["callback_error"],"utf8")

def inspect(dlg):
    main=dlg.owner.root if dlg.owner else dlg.win
    main.report_callback_exception=error
    window=dlg.win
    owner=dlg.owner
    try:
        assert os.getenv("HANHUA_REVIEW_PREPARE")=="1"
        proof["theme_id"]=dlg.c["id"]
        descriptor=os.getenv("HANHUA_REVIEW_VISION")
        proof["can_start"]=bool(descriptor and descriptor!="off")
        assert proof["can_start"]==(cfg["vision"] and not cfg["legacy"]),descriptor
        proof["feedback_seconds"]=round(time.monotonic()-dlg.started,3)
        proof["first_visible"]=dlg.status.get()
        proof["initial_clock"]=dlg.counter.get()
        before=owner.state.review_path.read_bytes() if owner else None
        if owner:
            memory=owner.state.memory_records()
            for size in ("825x585","1130x730"):
                main.geometry(size)
                main.update()
                buttons=bounds(main)
            assert ("疑难框复核" if kind=="image" else "截图查漏译") in buttons
        for size in ("785x526","1140x742"):
            window.geometry(size)
            window.update()
            controls=bounds(window)
            assert "暂停" in controls and "取消" in controls,controls.keys()
            if owner:
                assert "填入编辑框" in controls
        proof["bounds"]="PASS"
        assert dlg.busy and dlg.status.get() and dlg.counter.get()
        if cfg["cancel"]:
            wait(window,lambda:"核对本机模型" in dlg.status.get() or "等待首字" in dlg.status.get(),40)
            entered=time.monotonic()
            dlg.stop.invoke()
            wait(window,lambda:not dlg.busy,20)
            proof["cancel_seconds"]=round(time.monotonic()-entered,3)
            proof["cancel_status"]=dlg.status.get()
            assert not dlg.reports and dlg.pending and not dlg.fill.instate(["!disabled"])
            assert owner is None or before==owner.state.review_path.read_bytes()
            dlg.pause_button.invoke()
            assert dlg.busy
        if kind=="game":
            dlg.pause_button.invoke()
            assert dlg.paused
            wait(window,lambda:dlg.phase=="已暂停" or not dlg.busy,45)
            assert dlg.busy and dlg.paused and not dlg.reports
            proof["paused"]=dlg.status.get()
            dlg.pause_button.invoke()
        stamps=[]
        while dlg.busy:
            window.update()
            elapsed=round(time.monotonic()-dlg.started,2)
            state=dlg.status.get()
            if kind=="game" and getattr(dlg,"early_ocr",None) and "ocr_preview_seconds" not in proof:
                proof["ocr_preview_seconds"]=elapsed
                proof["preview_summary"]=dlg.summary.get()
                assert not dlg.reports and dlg.rows and all(not r.can_fill and not r.binding for r in dlg.rows)
                assert dlg.fill.instate(["disabled"]) and "初识别" in proof["preview_summary"]
                dlg.tree.selection_set(str(len(dlg.rows)-1))
                window.update()
                assert dlg.selected() is dlg.rows[-1]
                proof["preview_selectable"]=True
            if not stamps or state!=stamps[-1][1] or elapsed-stamps[-1][0]>=4:
                stamps.append([elapsed,state,dlg.counter.get()])
                (rootdir/"progress.json").write_text(json.dumps(stamps,ensure_ascii=False),"utf8")
            if "callback_error" in proof or elapsed>230:
                raise AssertionError(proof.get("callback_error",state))
            time.sleep(.03)
        proof["stages"]=stamps
        proof["review_seconds"]=round(time.monotonic()-dlg.started,3)
        if cfg["vision"] and kind=="game" and not cfg["legacy"]:
            assert proof.get("preview_selectable"), "no selectable read-only result before the visual check completed"
        proof["summary"]=dlg.summary.get()
        proof["end_status"]=dlg.status.get()
        assert not dlg.failures and dlg.rows,(dlg.failures,dlg.status.get())
        proof["results"]=[dict(kind=r.kind,ocr=r.ocr,vision=r.vision,suspect=r.suspect,candidate=r.candidate,
                                notes=r.notes,can_fill=r.can_fill) for r in dlg.rows]
        if cfg["vision"]:
            assert any(s[0]>1 and "0.0 秒" not in s[2] for s in stamps)
            assert any("已收到首字" in s[1] for s in stamps)
        if owner:
            assert owner.state.review_path.read_bytes()==before
            assert owner.state.memory_records()==memory
        row=None
        if not cfg["vision"] or kind=="standalone":
            assert not any(r.can_fill for r in dlg.rows)
            assert any(r.ocr for r in dlg.rows)
        elif kind=="game":
            assert [r.vision for r in dlg.rows if r.suspect]==["ねこみみの少女","はい","いいえ"]
            row=next(r for r in dlg.rows if r.vision=="はい")
            assert row.can_fill and row.binding["location"]["owner"]=="event:5:page:0"
            assert row.candidate=="是"
        else:
            row=dlg.rows[0]
            assert row.can_fill and row.binding["box_number"]==3
        if row:
            dlg.tree.selection_set(str(dlg.rows.index(row)))
            window.update()
            assert dlg.fill.instate(["!disabled"])
        for size,suffix in (("785x526","small"),("1140x742","normal")):
            window.geometry(size)
            window.update()
            bounds(window)
            wait(window,lambda:dlg.paint_timer is None,3)
            if dlg.bitmap is not None:
                assert dlg.canvas.winfo_width()>=dlg.photo.width() and dlg.canvas.winfo_height()>=dlg.photo.height()
                if not dlg.focused.get():
                    assert 0<=dlg.ox<=dlg.canvas.winfo_width()-dlg.photo.width()
                    assert 0<=dlg.oy<=dlg.canvas.winfo_height()-dlg.photo.height()
            save(kind+"-"+suffix+".png",window)
        if row:
            start=time.monotonic()
            dlg.run.invoke()
            wait(window,lambda:not dlg.busy,12)
            proof["cached_seconds"]=round(time.monotonic()-start,3)
            proof["cache_hits"]=dlg.session.hits
            assert dlg.session.hits>=2
            row=next(r for r in dlg.rows if r.target_id==row.target_id)
            dlg.tree.selection_set(str(dlg.rows.index(row)))
            window.update()
            dlg.fill.invoke()
            main.update()
            assert owner.vision_dialog is None,dlg.status.get()
            key=row.target_id
            assert owner.tree.selection()==(key,)
            assert owner.editor.get("1.0","end-1c")==row.candidate
            assert owner.state.review_path.read_bytes()==before
            assert owner.state.memory_records()==memory
            proof["draft_only"]=True
            if kind=="game":
                game_check(owner,buttons,row)
            else:
                image_check(owner,buttons,row)
        elif owner:
            dlg.back.invoke()
            main.update()
            assert not owner.busy and owner.state.review_path.read_bytes()==before
            proof["read_only"]=True
        assert "callback_error" not in proof and not proof["confirmation_prompts"],proof
        proof["result"]="PASS"
    except BaseException:
        proof["error"]=traceback.format_exc()
    finally:
        finish(main)


def game_check(owner,buttons,row):
    state=owner.state
    source=state.source_data/"Map001.json"
    dest=state.dest_data/"Map001.json"
    before=digest(source)
    def values():
        level=json.loads(dest.read_text("utf-8-sig"))
        return [next(c for c in level["events"][i]["pages"][0]["list"] if c["code"]==102)["parameters"][0] for i in (5,6,8)]
    buttons["只改此处"].invoke()
    owner.root.update()
    assert owner.displayed[row.target_id]["locked"]
    buttons["写回中文副本"].invoke()
    owner.root.update()
    proof["written"]=values()
    assert proof["written"]==[["是","不要"],["可以","不要"],["可以","不要"]]
    assert digest(source)==before
    buttons["撤回此处"].invoke()
    owner.root.update()
    buttons["写回中文副本"].invoke()
    owner.root.update()
    proof["reverted"]=values()
    assert proof["reverted"]==[["可以","不要"]]*3 and digest(source)==before
    proof["original_unchanged"]=True

def image_check(owner,buttons,row):
    state=owner.state
    page=state.pages[owner.page.get()]
    source=page["path"]
    dest=page["dest"]
    before=digest(dest)
    original=digest(source)
    buttons["只改此处"].invoke()
    owner.root.update()
    assert owner.displayed[row.target_id]["locked"] and digest(dest)==before
    assert [r["id"] for r in state.rows() if r["locked"]]==[row.target_id]
    if cfg["render"]:
        start=time.monotonic()
        buttons["预览重绘"].invoke()
        wait(owner.root,lambda:not owner.busy,180)
        proof["preview_seconds"]=round(time.monotonic()-start,3)
        assert owner.preview and digest(dest)==before,owner.status.get()
        assert owner.view.get()=="预览"
        buttons["写入这页"].invoke()
        owner.root.update()
        proof["preview_saved"]=digest(dest)!=before
        assert proof["preview_saved"]
        import shutil
        shutil.copy2(dest,rootdir/"confirmed.png")
    buttons["撤回此处"].invoke()
    owner.root.update()
    if cfg["render"]:
        buttons["预览重绘"].invoke()
        wait(owner.root,lambda:not owner.busy,180)
        assert owner.preview,owner.status.get()
        buttons["写入这页"].invoke()
        owner.root.update()
    assert digest(dest)==before and digest(source)==original
    assert not any(r["locked"] for r in state.rows())
    proof["reverted_unchanged"]=proof["original_unchanged"]=True

def observe():
    messagebox.showerror=messagebox.showwarning=messagebox.showinfo=fail
    messagebox.askyesno=messagebox.askokcancel=messagebox.askyesnocancel=fail
    real=vision_window.VisionWindow.__init__
    def init(dlg,*args,**kwargs):
        real(dlg,*args,**kwargs)
        dlg.win.after(85,lambda:inspect(dlg))
    vision_window.VisionWindow.__init__=init
    if kind=="standalone":
        vision_window.standalone()
        return
    if kind=="game":
        from rm_text_window import ReviewWindow as Window
    else:
        from image_text_window import ImageWindow as Window
    old=Window.__init__
    def click(owner):
        if kind=="image":
            key=next(k for k,v in owner.displayed.items() if v["box_number"]==3)
            owner.tree.selection_set(key)
            owner.root.update()
        else:
            owner.search.set("不存在的筛选词")
            owner.refresh()
        owner.vision_button.invoke()
    def init_owner(owner,*args,**kwargs):
        old(owner,*args,**kwargs)
        owner.root.report_callback_exception=error
        if not cfg["menu"]:
            owner.root.after(220,lambda:click(owner))
    Window.__init__=init_owner
    runpy.run_path(str(toolroot/("rm_text_review.py" if kind=="game" else "image_text_review.py")),run_name="__main__")

try:
    observe()
except Exception:
    result.write_text(json.dumps({"error":traceback.format_exc()}),"utf8")
    raise
