"""Compare a previous RPG Maker edition. Keep staged text and actual image writes separate."""
import os
from pathlib import Path
from queue import Empty,Queue
import threading
import tkinter as tk
from tkinter import filedialog,messagebox,ttk

import rm_texture_transfer as transfer
from game_texture_files import linked

TEXT={"safe":"人工决定","moved":"手改可迁移","characters":"角色档案可迁移","review":"需复核",
      "common":"普通旧译",
      "character_review":"角色标记待核","protected":"已保护","new":"本版新增","removed":"旧版独有"}
IMAGES={"reuse":"可沿用","inherited":"已沿用","changed":"原图已变","copy_changed":"副本外改",
        "existing":"已有决定","invalid":"旧版证据不全","different_project":"归属待核","conflict":"本版术语冲突"}
CANDIDATES={"safe","moved","characters","reuse"}


def source_work(path):
    path=Path(path)
    if linked(path) or not path.is_dir():
        raise ValueError("请选择有效的旧版中文副本或工作目录。")
    if not (path/"locations.json").is_file():
        candidate=path.parent/"work"/path.name
        if not candidate.is_dir() and len(path.name)>80:candidate=candidate.with_name(path.name[:80])
        if not (path/"来源.txt").is_file() or not (candidate/"source.txt").is_file():
            raise ValueError("找不到旧版对应的工作记录，请直接选择工作目录。")
        def recorded(p):
            return Path(p.read_text("utf-8-sig").strip()).resolve(strict=True)
        if recorded(path/"来源.txt")!=recorded(candidate/"source.txt"):
            raise ValueError("副本和工作目录的原件记录不一致。")
        path=candidate
    if linked(path) or linked(path.parent) or not (path/"locations.json").is_file():
        raise ValueError("工作目录包含链接或缺少位置记录。")
    return path.resolve()


def open_window(owner,previous=""):
    old=previous or filedialog.askdirectory(parent=owner.root,initialdir=str(owner.state.dest.parent),
                                             title="选择上一版的中文副本，或对应的工作目录")
    if not old:return
    try:
        path=source_work(old)
        if path==owner.state.work:
            raise ValueError("请选择另一版的中文副本或工作目录。")
    except (ValueError,OSError) as exc:
        messagebox.showinfo("对比旧版",str(exc),parent=owner.root)
        return
    return VersionWindow(owner,path)


def preview(state,path):
    state.check_review_inputs()
    plan=state._inheritance_plan(path)
    old=plan["_translations"]
    decisions=plan["_decisions"]
    records=[]
    for key in TEXT:
        for source in plan.get(key,()):
            group=key
            if key.startswith("character"):
                role=decisions.get("characters",{}).get(source,{})
                row=(role.get("source",source),role.get("target",""),role.get("style",""))
            else:
                local=plan["_edits"].get(source,[])
                whole=source in plan["_whole"] and key!="moved"
                parts=[]
                if whole:
                    parts.append("整句保留原文" if source in decisions.get("kept",[]) else "通用  "+old.get(source,""))
                if local:
                    scope="单处" if len(local)==1 else f"{len(local)} 处"
                    parts.append(scope+"  "+" / ".join(str(v.get("translation","")) for v in local))
                if not parts and key=="safe":
                    group="common"
                value="  ·  ".join(parts) or old.get(source,"")
                row=(source,value,state.translations.get(source,""))
            records.append((group,source,(TEXT[group],*row)))
    # Keep a handful of confirmed edits visible ahead of long ordinary tables.
    order={key:i for i,key in enumerate(TEXT)}
    records.sort(key=lambda x:order[x[0]])
    return records,plan["_stamp"]


class VersionWindow:
    def __init__(self,owner,path):
        self.owner,self.state,self.path=owner,owner.state,path
        self.win=win=tk.Toplevel(owner.root)
        win.title("对比旧版  ·  "+path.name)
        win.transient(owner.root)
        win.geometry(f"{min(970,win.winfo_screenwidth()-65)}x{min(610,win.winfo_screenheight()-95)}")
        win.minsize(738,440)
        c=owner.theme
        win.configure(bg=c["canvas"])
        self.records=[]
        self.index={}
        self.tokens={}
        self.last=[]
        self.preview_id=""
        self.running=False
        self.events=Queue()
        self.after_close=None
        self.search=tk.StringVar()
        self.kind=tk.StringVar(value="全部")
        self.mode=tk.StringVar(value="文字和角色")
        self.summary=tk.StringVar()
        self.detail=tk.StringVar()
        self.status=tk.StringVar()
        self.query_after=None
        page=ttk.Frame(win,padding=(14,12))
        page.pack(fill="both",expand=True)
        page.columnconfigure(0,weight=1)
        page.rowconfigure(2,weight=1)
        title=ttk.Frame(page)
        title.grid(row=0,column=0,sticky="ew")
        ttk.Label(title,text="对比旧版",font=("Microsoft YaHei UI",15,"bold")).pack(side="left")
        ttk.Label(title,textvariable=self.summary,foreground=c["muted"],width=1).pack(side="left",fill="x",expand=True,padx=12)
        self.switch=ttk.Button(title,text="对比贴图",command=self.switch_mode)
        self.switch.pack(side="right")
        filters=ttk.Frame(page)
        filters.grid(row=1,column=0,sticky="ew",pady=9)
        self.scope=ttk.Combobox(filters,textvariable=self.kind,state="readonly",width=14)
        self.scope.pack(side="left")
        ttk.Label(filters,text="查找").pack(side="left",padx=(14,5))
        ttk.Entry(filters,textvariable=self.search).pack(side="left",fill="x",expand=True)
        self.select_all=ttk.Button(filters,text="选中可沿用项",command=lambda:self.tree.selection_set(
            [i for i,(group,_) in self.index.items() if self.available(group)]))
        self.select_all.pack(side="right",padx=(10,0))
        area=ttk.Frame(page)
        area.grid(row=2,column=0,sticky="nsew")
        area.columnconfigure(0,weight=1)
        area.rowconfigure(0,weight=1)
        self.tree=tree=ttk.Treeview(area,columns=("state","source","old","new"),show="headings",selectmode="extended")
        for key,width in zip(("state","source","old","new"),(132,218,180,170)):
            tree.column(key,width=width,minwidth=85,stretch=key!="state")
        tree.grid(row=0,column=0,sticky="nsew")
        scroll=ttk.Scrollbar(area,orient="vertical",command=tree.yview)
        tree.configure(yscrollcommand=scroll.set)
        scroll.grid(row=0,column=1,sticky="ns")
        ttk.Label(page,textvariable=self.detail,width=1,foreground=c["muted"]).grid(row=3,column=0,sticky="ew",pady=7)
        line=ttk.Frame(page)
        line.grid(row=4,column=0,sticky="ew")
        self.undo=ttk.Button(line,command=self.revert)
        self.undo.pack(side="left")
        self.apply=ttk.Button(line,style="Save.TButton",command=self.confirm)
        self.apply.pack(side="right")
        self.back=ttk.Button(line,text="返回正文",command=self.close)
        self.back.pack(side="right",padx=7)
        self.notice=ttk.Label(page,textvariable=self.status,width=1,anchor="w")
        self.notice.grid(row=5,column=0,sticky="ew",pady=(8,0))
        self.search.trace_add("write",self.schedule)
        self.kind.trace_add("write",self.schedule)
        tree.bind("<<TreeviewSelect>>",self.select)
        win.protocol("WM_DELETE_WINDOW",self.close)
        win.grab_set()
        self.load("贴图" if "贴图" in os.getenv("HANHUA_GAME_REQUEST","") else "文字和角色")

    def switch_mode(self):
        self.load("贴图" if self.mode.get()=="文字和角色" else "文字和角色")

    def load(self,mode,note=""):
        if self.running:return
        self.mode.set(mode)
        images=mode=="贴图"
        self.tree.delete(*self.tree.get_children())
        self.records=[]
        self.index.clear()
        self.summary.set("正在核对"+mode+"…")
        self.search.set("")
        self.kind.set("全部")
        self.detail.set("旧版  "+str(self.path))
        self.switch.configure(text="对比文字和角色" if images else "对比贴图")
        self.undo.configure(text="撤回上次贴图沿用" if images else "撤回上次文字沿用")
        self.apply.configure(text="沿用所选贴图" if images else "沿用所选文字或角色")
        labels=("判断","图片路径","旧版决定","本版状态") if images else ("判断","原文或人物","旧版决定","本版译文")
        for col,label in zip(self.tree["columns"],labels):self.tree.heading(col,text=label,anchor="w")
        self.scope.configure(values=("全部",*(IMAGES if images else TEXT).values()))
        self.status.set(note or ("正在复验两版原图、成品和贴图记录。" if images else "正在核对事件、分支、人物和已有决定。"))
        self._start("load",[],note)

    def _start(self,action,items,note=""):
        self.running=True
        self.scope.state(["disabled"])
        for button in (self.switch,self.select_all,self.undo,self.apply,self.back):button.state(["disabled"])
        threading.Thread(target=self.worker,args=(self.mode.get(),action,items,note),daemon=True).start()
        self.win.after(65,self.poll)

    def worker(self,mode,action,items,note):
        try:
            if mode=="贴图":
                args=self.path,self.state.work,self.state.dest
                if action=="apply":
                    result=transfer.transfer(*args,expected={s:self.tokens[s] for _,s in items})
                    note=f"贴图写回并复验 {len(result['applied'])} 张，沿用保留原图 {len(result['kept'])} 张。"
                elif action=="undo":
                    note=f"已撤回并核对 {len(transfer.undo(self.state.work,self.state.dest))} 条贴图决定。"
                last=transfer.last_batch(self.state.work,self.state.dest)
                plan=transfer.assess(*args)
                rows=[]
                for group,label in IMAGES.items():
                    for name in plan["groups"].get(group,[]):
                        rows.append((group,name,(label,name,plan["captions"].get(name,""),
                                    "可写回" if group=="reuse" else "已沿用" if group=="inherited" else "不覆盖")))
                data=rows,plan["tokens"],last,""
            else:
                if action=="apply":
                    text=[s for group,s in items if group in ("safe","moved","common")]
                    people=[s for group,s in items if group=="characters"]
                    self.state.accept_inheritance(self.path,text,character_ids=people,expected=self.preview_id)
                    note=f"已沿用 {len(items)} 项，请复核后写回中文副本。"
                elif action=="undo":
                    self.state.undo_inheritance()
                    note="已撤回上次文字或角色沿用。请复核后写回副本。"
                rows,identity=preview(self.state,self.path)
                data=rows,{},self.state.state.get("last_inheritance"),identity
            self.events.put((data,note,action,items))
        except Exception as exc:
            self.events.put((None,(note+"  " if note else "")+str(exc)[:200],action,items))

    def poll(self):
        try:
            data,note,action,items=self.events.get_nowait()
        except Empty:
            self.win.after(75,self.poll)
            return
        self.running=False
        self.scope.state(["!disabled","readonly"])
        for button in (self.switch,self.select_all,self.back):button.state(["!disabled"])
        images=self.mode.get()=="贴图"
        if action!="load":
            self.owner.editing=None
            if not images:
                sources={s for group,s in items}
                for key,row in list(self.owner.displayed.items()):
                    if row["source"] in sources:self.owner.candidates.pop(key,None)
                self.owner.refresh()
            self.owner.status.set(note)
        if data is None:
            self.records,self.tokens,self.last,self.preview_id=[],{},[],""
            self.status.set(note)
        else:
            self.records,self.tokens,self.last,self.preview_id=data
            self.status.set(note or ("仅写回已核验的旧版决定，保留本版改动。可单独撤回上批贴图。" if images else
                               "默认只沿用人工决定。普通旧译可单独筛选。返回正文并点“写回中文副本”后生效。"))
        self.undo.state(["!disabled"] if self.last else ["disabled"])
        self.refresh()

    def schedule(self,*_):
        if self.query_after:self.win.after_cancel(self.query_after)
        self.apply.state(["disabled"])
        self.select_all.state(["disabled"])
        self.query_after=self.win.after(160,self.refresh)

    def available(self,group):
        return group in CANDIDATES or (group=="common" and self.kind.get()==TEXT["common"])

    def refresh(self):
        if self.query_after:self.win.after_cancel(self.query_after)
        self.query_after=None
        if self.running:return
        self.tree.delete(*self.tree.get_children())
        self.index={}
        query=self.search.get().strip().casefold()
        scope=self.kind.get()
        for group,source,row in self.records:
            if scope!="全部" and scope!=row[0]:continue
            if query and query not in " ".join(str(x) for x in row).casefold():continue
            iid=self.tree.insert("","end",values=tuple(" / ".join(str(x or "").splitlines()) for x in row))
            self.index[iid]=(group,source)
        count=sum(self.available(g) for g,s in self.index.values())
        self.summary.set(f"{self.mode.get()}    显示 {len(self.index)}/{len(self.records)} 项    可沿用 {count} 项")
        self.select_all.state(["!disabled"] if count else ["disabled"])
        self.select()

    def select(self,*_):
        if self.running or self.query_after:return
        selection=[k for k in self.tree.selection() if k in self.index]
        count=sum(self.available(self.index[k][0]) for k in selection)
        self.apply.state(["!disabled"] if count and count==len(selection) else ["disabled"])
        if selection and any(self.index[k][0]=="common" for k in selection) and self.kind.get()!=TEXT["common"]:
            self.detail.set("这类旧译没有人工决定。如需沿用，请先将筛选改为“普通旧译”。")
        elif count!=len(selection):
            self.detail.set("选择中有不可沿用的条目，请先取消这些条目。")
        else:
            self.detail.set((f"已选可沿用 {count} 项    "+self.index[selection[0]][1]) if selection else "旧版  "+str(self.path))

    def confirm(self):
        if self.running or self.query_after:return
        items=[self.index[k] for k in self.tree.selection() if k in self.index and self.available(self.index[k][0])]
        if not items or len(items)!=len(self.tree.selection()):return
        if any(group=="common" for group,_ in items) and not messagebox.askokcancel("沿用普通旧译",
                f"这 {len(items)} 项没有已确认的人工决定。确定将旧版通用译文填入本版复核记录？",parent=self.win):return
        if self.mode.get()=="贴图" and not messagebox.askokcancel("沿用旧版贴图",
                f"立即将所选 {len(items)} 项决定应用到本版中文副本，逐张读回。原游戏不变。",parent=self.win):
            return
        self.status.set("正在重新核验选择并沿用…")
        self._start("apply",items)

    def revert(self):
        if self.running or not self.last:return
        if not messagebox.askokcancel("撤回上次沿用","只撤回上批"+self.mode.get()+"决定，遇到后续修改会停止。",parent=self.win):return
        self.status.set("正在核对并撤回…")
        self._start("undo",[])

    def close(self):
        if self.running:return
        if self.query_after:self.win.after_cancel(self.query_after)
        self.win.destroy()
        if self.after_close:self.owner.root.after_idle(self.after_close)

