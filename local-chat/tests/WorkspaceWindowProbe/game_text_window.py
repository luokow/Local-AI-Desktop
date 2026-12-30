"""Open the real RPG review from an isolated WinUI session and exercise its Tk controls."""
import argparse
import json
from pathlib import Path
import shutil
import sys

import run
from operations import wait_for_workspace
from hanhua_queue import wait_until

CHILD = r'''
import sys,os,runpy,json,traceback
from pathlib import Path
toolroot = Path(sys.argv.pop(1))
sys.path.insert(0, str(toolroot))
from tkinter import ttk, messagebox
def fail(*msg,**kw): raise AssertionError(msg)
messagebox.showerror=messagebox.showwarning=messagebox.showinfo=fail
messagebox.askyesno=messagebox.askokcancel=messagebox.askyesnocancel=fail
import rm_text_window as window
result = Path("review-receipt.json")
real = window.ReviewWindow.__init__
def inspect(self):
    proof = {"engine":self.engine, "args":sys.argv[1:], "theme":self.theme["id"]}
    main = self.root
    def walk(widget):
        for x in widget.winfo_children():
            yield x
            yield from walk(x)
    def lines(path):
        data=json.loads((path/"data"/"Map001.json").read_text(encoding="utf-8-sig"))
        return [c["parameters"][0] for c in data["events"][1]["pages"][0]["list"] if c["code"]==401]
    try:
        buttons = {x.cget("text"):x for x in walk(main) if isinstance(x,ttk.Button)}
        main.report_callback_exception=lambda t,e,b:proof.update(callback_error="".join(traceback.format_exception(t,e,b)))
        for width,height in [(820,570),(1150,730)]:
            main.geometry(f"{width}x{height}")
            main.update()
            assert all(b.winfo_ismapped() and b.winfo_rootx()+b.winfo_width()<=main.winfo_rootx()+main.winfo_width() for b in buttons.values())
        proof["buttons"]=list(buttons)
        assert os.getenv("HANHUA_REVIEW_PREPARE")=="1"
        assert self.engine=="local"
        self.search.set("ミルノア")
        self.refresh()
        main.update()
        ids=list(self.tree.get_children())
        assert len(ids)==2, ids
        self.tree.selection_set(ids[1])
        main.update()
        assert "リコ" in self.info.get(),self.info.get()
        self.editor.delete("1.0","end")
        self.editor.insert("1.0","米露诺娅，请留步。")
        buttons["只改此处"].invoke()
        main.update()
        buttons["写回中文副本"].invoke()
        main.update()
        proof["edited"]=lines(self.state.dest)
        assert proof["edited"]==["请等一等。","米露诺娅，请留步。"], proof["edited"]
        buttons["撤回此处"].invoke()
        buttons["写回中文副本"].invoke()
        proof["reverted"]=lines(self.state.dest)
        assert proof["reverted"]==["请等一等。"]*2
        assert lines(self.state.source)==["ミルノア、待って。"]*2
        assert "callback_error" not in proof,proof
        proof["result"]="PASS"
    except BaseException:
        proof["error"]=traceback.format_exc()
    finally:
        result.write_text(json.dumps(proof,ensure_ascii=False,indent=2),encoding="utf-8")
        main.destroy()
def observe(self,*args,**kw):
    real(self,*args,**kw)
    self.root.after(250,lambda:inspect(self))
window.ReviewWindow.__init__=observe
try:
    runpy.run_path(str(toolroot/"rm_text_review.py"),run_name="__main__")
except Exception:
    result.write_text(json.dumps({"error":traceback.format_exc()}),encoding="utf-8")
'''

def prepare(root, tools):
    sys.path.insert(0,str(tools))
    import rm_embed, rm_text_review
    source = root / "原作"
    data = source / "data"
    data.mkdir(parents=True)
    actions = []
    for speaker in ["アヤ", "リコ"]:
        actions += [dict(code=101,indent=0,parameters=["",0,0,2,speaker]),
                    dict(code=401,indent=0,parameters=["ミルノア、待って。"])]
    run.put(data / "System.json", {"gameTitle": "舞台"})
    run.put(data / "Map001.json", {"events":[None,{"id":1,"pages":[{"list":actions}]}]})
    pack = root / "pack"
    dest = pack / "舞台-简中"
    shutil.copytree(source, dest)
    work = pack / "work" / dest.name
    work.mkdir(parents=True)
    (work/"source.txt").write_text(str(source),encoding="utf-8")
    (dest/"来源.txt").write_text(str(source),encoding="utf-8")
    table,loc=rm_embed.extract_game(data)
    table.update({"ミルノア、待って。":"请等一等。"})
    run.put(work/"ManualTransFile.json",table)
    run.put(work/"locations.json",dict(locations=loc))
    rm_text_review.publish(source,dest,work)
    (pack/"tools").mkdir()
    script="import sys\nsys.argv.insert(1,"+repr(str(tools))+")\n"+CHILD
    (pack/"tools/rm_text_review.py").write_text(script, encoding="utf-8")
    settings_path=root/"local-chat/data/settings.json"
    settings=run.get(settings_path)
    settings.update(hanhua_pack_root=str(pack), hanhua_python_exe=sys.executable, hanhua_engine="local")
    run.put(settings_path,settings)
    saved = dict(id="rpg",title="舞台",sourcePath=str(source),jobId="old",
                 kind="game",engine="localQwen",updatedAt="2026-12-10T00:00:00+08:00",
                 resultStatus="succeeded",resultOutputPath=str(dest),resultMessage="Ready")
    run.put(settings_path.parent/"hanhua-sessions.json",dict(version=1,active_id="rpg",sessions=[saved],queue=[]))

def main(exe,out,tools):
    out.mkdir(parents=True,exist_ok=False)
    root=out/"private"
    client=run.Client(exe,root,False)
    try:
        client.start(configure=lambda r:prepare(r,tools))
        wait_for_workspace(client)
        client.resize(900,710)
        client.click("HanhuaModeItem")
        client.click("HanhuaReviewButton")
        result=root/"pack"/"review-receipt.json"
        wait_until(result.is_file,seconds=22)
        data=run.get(result)
        run.put(out/"receipt.json",data)
        assert data.get("result")=="PASS",data
    finally:
        client.stop()

if __name__=="__main__":
    p=argparse.ArgumentParser()
    for name in ("exe","out","tools"):
        p.add_argument("--"+name,type=Path,required=True)
    args=p.parse_args()
    main(args.exe,args.out,args.tools.resolve())
