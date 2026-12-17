"""Read-only old edition comparison. The story window owns all writes and undo."""
from collections import Counter
from pathlib import Path
from queue import Queue,Empty
import threading
import tkinter as tk
from tkinter import filedialog,messagebox,ttk

from story_window import _fill,_one,_pane

LABELS={"ready":"可沿用","review":"需复核","protected":"已保护","same":"译文相同","missing":"未找到"}


def open_window(owner):
    hint=("旧版游戏目录，包含简中词典" if owner.state.engine=="unity" else "旧版原作或旧版简中副本")
    path=filedialog.askdirectory(parent=owner.win,title="选择"+hint,initialdir=str(owner.state.source.parent),
                                 mustexist=True)
    return EditionWindow(owner,Path(path)) if path else None


class EditionWindow:
    def __init__(self,owner,path):
        self.owner,self.state,self.path=owner,owner.state,path
        self.win=win=tk.Toplevel(owner.win)
        win.title("对比旧版  ·  "+path.name)
        win.transient(owner.win)
        win.minsize(712,450)
        win.geometry(f"{min(1000,win.winfo_screenwidth()-65)}x{min(655,win.winfo_screenheight()-95)}")
        c=owner.owner.theme
        win.configure(bg=c["canvas"])
        self.events=Queue()
        self.pending=None
        self.plan=None
        self.rows={}
        self.query=tk.StringVar(win)
        self.kind=tk.StringVar(win,"全部")
        self.summary=tk.StringVar(win,"正在核对作品、旧版记录和现有译文…")
        self.status=tk.StringVar(win,"只读取旧版，未写入。")
        page=ttk.Frame(win,padding=(14,12))
        page.pack(fill="both",expand=True)
        page.columnconfigure(0,weight=1)
        page.rowconfigure(2,weight=2)
        page.rowconfigure(3,weight=2)
        header=ttk.Frame(page)
        header.grid(row=0,column=0,sticky="ew")
        ttk.Label(header,text="旧版人工改译与角色档案",font=("Microsoft YaHei UI",15,"bold")).pack(side="left")
        ttk.Label(header,textvariable=self.summary,width=1,foreground=c["muted"]).pack(side="left",fill="x",expand=True,padx=12)
        tools=ttk.Frame(page)
        tools.grid(row=1,column=0,sticky="ew",pady=10)
        ttk.Combobox(tools,state="readonly",textvariable=self.kind,values=("全部","角色档案","对白改译",*LABELS.values()),width=12).pack(side="left")
        ttk.Label(tools,text="查找").pack(side="left",padx=(12,6))
        ttk.Entry(tools,textvariable=self.query).pack(side="left",fill="x",expand=True)
        self.select_all=ttk.Button(tools,text="选中可沿用项",command=self.select_ready,state="disabled")
        self.select_all.pack(side="right",padx=(10,0))
        area=ttk.Frame(page)
        area.grid(row=2,column=0,sticky="nsew")
        area.columnconfigure(0,weight=1)
        area.rowconfigure(0,weight=1)
        self.tree=tree=ttk.Treeview(area,columns=("status","source","target","current"),show="headings",
                                   height=5,selectmode="extended")
        for key,caption in zip(tree["columns"],("判断","原文","旧版手改","本版现译")):
            tree.heading(key,text=caption,anchor="w")
            tree.column(key,anchor="w",width=95 if key=="status" else 180,minwidth=80,stretch=key!="status")
        tree.grid(row=0,column=0,sticky="nsew")
        scroll=ttk.Scrollbar(area,command=tree.yview)
        scroll.grid(row=0,column=1,sticky="ns")
        tree.configure(yscrollcommand=scroll.set)
        details=ttk.Frame(page)
        details.grid(row=3,column=0,sticky="nsew",pady=(9,0))
        details.columnconfigure((0,1),weight=1,uniform="editions")
        details.rowconfigure(0,weight=1)
        left,self.detail=_pane(details,c)
        right,self.current=_pane(details,c)
        left.grid(row=0,column=0,sticky="nsew",padx=(0,4))
        right.grid(row=0,column=1,sticky="nsew",padx=(4,0))
        _fill(self.detail,[("旧版",str(path))])
        _fill(self.current,[("本版",str(self.state.dest))])
        bottom=ttk.Frame(page)
        bottom.grid(row=4,column=0,sticky="ew",pady=(11,0))
        self.apply=ttk.Button(bottom,text="沿用所选",style="Save.TButton",command=self.confirm,state="disabled")
        self.apply.pack(side="right")
        ttk.Button(bottom,text="返回审校",command=self.close).pack(side="right",padx=8)
        ttk.Label(bottom,textvariable=self.status,width=1,anchor="w").pack(side="left",fill="x",expand=True)
        self.kind.trace_add("write",self.filter)
        self.query.trace_add("write",self.filter)
        tree.bind("<<TreeviewSelect>>",self.select)
        win.bind("<Escape>",self.close)
        win.protocol("WM_DELETE_WINDOW",self.close)
        win.grab_set()
        threading.Thread(target=self.worker,daemon=True).start()
        win.after(60,self.poll)

    def worker(self):
        try:
            self.events.put((self.state.compare_edition(self.path),""))
        except Exception as exc:
            self.events.put((None,str(exc)[:480]))

    def poll(self):
        try:
            self.plan,problem=self.events.get_nowait()
        except Empty:
            self.win.after(80,self.poll)
            return
        if not self.plan:
            self.summary.set("未完成对比")
            self.status.set("请返回审校核对目录，两版均未修改。")
            _fill(self.detail,[("无法对比",problem),("旧版",str(self.path))])
            return
        counts=Counter(row["status"] for row in self.plan["rows"])
        self.summary.set("    ".join(f"{label} {counts[k]}" for k,label in LABELS.items() if counts[k]) or "暂无记录")
        self.refresh()

    def filter(self,*_):
        self.apply.state(["disabled"])
        self.select_all.state(["disabled"])
        if self.pending:self.win.after_cancel(self.pending)
        self.pending=self.win.after(120,self.refresh)

    def refresh(self):
        self.pending=None
        if not self.plan:return
        self.tree.delete(*self.tree.get_children())
        self.rows.clear()
        query=self.query.get().strip().casefold()
        for r in self.plan["rows"]:
            status=LABELS[r["status"]]
            category="角色档案" if r.get("kind")=="character" else "对白改译"
            if self.kind.get() not in ("全部",status,category):continue
            if query and query not in " ".join(r[k] for k in ("source","target","current","previous","place","reason")).casefold():
                continue
            prefix="【角色】" if category=="角色档案" else ""
            values=(status,prefix+_one(r["source"]),_one(r["target"]),_one(r["current"]) or "—")
            self.rows[self.tree.insert("","end",values=values)]=r
        ready=any(r["status"]=="ready" for r in self.rows.values())
        self.select_all.state(["!disabled"] if ready else ["disabled"])
        self.select()

    def select_ready(self):
        if not self.pending:
            self.tree.selection_set([k for k,r in self.rows.items() if r["status"]=="ready"])

    def selected(self):
        return [self.rows[k] for k in self.tree.selection() if k in self.rows]

    def select(self,*_):
        if self.pending or not self.plan:return
        entries=self.selected()
        kinds={r.get("kind","text") for r in entries}
        can_apply=entries and all(r["status"]=="ready" for r in entries) and len(kinds)==1
        self.apply.state(["!disabled"] if can_apply else ["disabled"])
        if not entries:
            hint=("没有已确认的人工改译。建议和自动修复不参与沿用。" if not self.plan["rows"] else
                  "没有符合筛选条件的改译。" if not self.rows else
                  "选择一条查看详情，按 Ctrl 可多选。")
            self.status.set(hint)
            _fill(self.detail,[(self.plan["title"]+"  ·  旧版",str(self.path))])
            _fill(self.current,[("本版",str(self.state.dest))])
            return
        r=entries[0]
        shared=sum(row["shared"] for row in entries)
        if kinds=={"character"}:
            notice=f"已选 {len(entries)} 份角色档案。译名、称呼、身份和语气会沿用，旧版的位置标记不会带入。"
        else:
            notice=f"已选 {len(entries)} 条" + (f"，其中 {shared} 条影响全部同文位置。" if shared else "，只改所选位置。")
        self.status.set(notice if can_apply else "请只选择同一种标为“可沿用”的项目写回。")
        detail=[("旧版手改  ·  "+r["previous"],r["target"]),("原文",r["source"])]
        if card:=r.get("details"):
            detail.extend((label,card[key]) for key,label in
                          (("previous","旧译名"),("forms","别名和称呼"),("style","说话习惯")) if card[key])
        _fill(self.detail,detail)
        blocks=[]
        if r["place"]:blocks.append(("本版现译  ·  "+r["place"],r["current"]))
        blocks.append((LABELS[r["status"]],r["reason"]))
        for place,speaker,text in r.get("candidates",[]):
            blocks.append(("待核位置  ·  "+place+"  "+speaker,text))
        _fill(self.current,blocks)

    def confirm(self):
        entries=self.selected()
        if self.pending or not entries or any(r["status"]!="ready" for r in entries):return
        characters=all(r.get("kind")=="character" for r in entries)
        if not characters and any(r.get("kind")=="character" for r in entries):return
        shared=sum(r["shared"] for r in entries)
        scope=("\n沿用译名、称呼、身份和语气。旧版的说话人和提及位置需要在新版重新确认。"
               if characters else (f"\n其中 {shared} 条是共享译文，影响所有相同原文的位置。"
                                   if shared else "\n只改核对过的对应位置。"))
        target="本版角色档案" if characters else ("本版 Unity 简中词典" if self.state.engine=="unity" else "本版简中副本")
        title="沿用旧版角色档案" if characters else "沿用旧版人工改译"
        if not messagebox.askokcancel(title,
                f"将所选 {len(entries)} 项写入{target}？"+scope+"\n将重新读取并核对，可撤回上批。",parent=self.win):
            return
        self.close()
        self.owner.status.set("正在重新核对两版并写回所选改译…")
        self.owner._launch("edition",(self.path,entries,self.plan["stamp"]))

    def close(self,*_):
        if self.pending:self.win.after_cancel(self.pending)
        self.win.destroy()
        self.owner.editions=None
