"""Work-scoped catalogue and cancellable, local model review for RPG Maker."""
from __future__ import annotations

import os
import queue
import threading
import tkinter as tk
from tkinter import ttk
from contextlib import contextmanager

import game_advisor as advisor


def open_window(owner, request=""):
    if owner.busy:
        owner.status.set("请先等当前任务结束。")
        return
    owner.keep_draft()
    if owner.drafts or owner.note_drafts:
        owner.status.set("请先保存编辑中的改译和理由。")
        return
    owner.advisor_dialog = AdvisorWindow(owner,request)
    return owner.advisor_dialog


class AdvisorWindow:
    def __init__(self,owner,request):
        self.owner = owner
        self.state = owner.state
        self.win = win = tk.Toplevel(owner.root)
        win.title("本作词表与核译  ·  " + owner.state.dest.name)
        win.transient(owner.root)
        win.minsize(756,485)
        win.geometry(f"{min(1000,win.winfo_screenwidth()-65)}x{min(675,win.winfo_screenheight()-95)}")
        win.configure(bg=owner.theme["canvas"])
        self.running = False
        self.session = None
        self.answers = {}
        self.events = queue.Queue()
        self.stop = threading.Event()
        self.cache = {}
        self.query = tk.StringVar()
        self.group = tk.StringVar(value="全部")
        self.summary = tk.StringVar()
        self.detail = tk.StringVar()
        self.answer = tk.StringVar()
        self.status = tk.StringVar()
        body = ttk.Frame(win,padding=(16,12))
        body.pack(fill="both",expand=True)
        body.columnconfigure(0,weight=1)
        body.rowconfigure(2,weight=1)
        heading = ttk.Frame(body)
        heading.grid(row=0,column=0,columnspan=2,sticky="ew")
        ttk.Label(heading,text="本作词表",font=("Microsoft YaHei UI",15,"bold")).pack(side="left")
        ttk.Label(heading,textvariable=self.summary,foreground=owner.theme["muted"]).pack(side="left",padx=12)
        self.scope = ttk.Combobox(heading,width=11,textvariable=self.group,state="readonly",
            values=("全部","优先核对","装备与道具","技能","角色","有改译建议","已保护"))
        self.scope.pack(side="right")
        ttk.Entry(heading,textvariable=self.query,width=21).pack(side="right",padx=8)
        ttk.Label(heading,text="查找").pack(side="right")
        ttk.Label(body,text="按原始编号核对说明、效果和图标。模型建议只在此窗口暂存，采用后仍须写回中文副本。",
                  foreground=owner.theme["muted"]).grid(row=1,column=0,columnspan=2,sticky="w",pady=(4,10))
        self.tree=tree=ttk.Treeview(body,columns=("type","source","current","suggest","status"),
                                 show="headings",height=6,selectmode="extended")
        for key,title,w in (("type","类别与编号",115),("source","原名",200),("current","当前译名",170),
                            ("suggest","核译建议",165),("status","状态",155)):
            tree.heading(key,text=title,anchor="w")
            tree.column(key,width=w,minwidth=82,anchor="w")
        tree.grid(row=2,column=0,sticky="nsew")
        scroll=ttk.Scrollbar(body,orient="vertical",command=tree.yview)
        scroll.grid(row=2,column=1,sticky="ns")
        tree.configure(yscrollcommand=scroll.set)
        area=ttk.Frame(body,padding=(0,8,0,6))
        area.grid(row=3,column=0,columnspan=2,sticky="ew")
        area.columnconfigure(1,weight=1)
        self.icon=ttk.Label(area)
        self.icon.grid(row=0,column=0,rowspan=2,sticky="nw",padx=(0,9))
        for i,var in enumerate([self.detail,self.answer]):
            label=ttk.Label(area,textvariable=var,justify="left",anchor="w",width=1,wraplength=610)
            label.grid(row=i,column=1,sticky="ew",pady=2)
            label.bind("<Configure>",lambda event,l=label:l.configure(wraplength=max(200,event.width-5)))
        bar=ttk.Frame(body)
        bar.grid(row=4,column=0,columnspan=2,sticky="ew")
        self.controls=[]
        for title,cmd in [("核译所选",self.start),("核译优先项",lambda:self.start(True)),("定位到正文",self.jump)]:
            btn=ttk.Button(bar,text=title,command=cmd)
            btn.pack(side="left",padx=(0,6))
            self.controls.append(btn)
        self.cancel=ttk.Button(bar,text="停止",command=self.cancel_run,state="disabled")
        self.cancel.pack(side="left")
        self.save=ttk.Button(bar,text="采用这一处",style="Save.TButton",command=self.accept)
        self.save.pack(side="right")
        ttk.Button(bar,text="返回正文",command=self.close).pack(side="right",padx=6)
        ttk.Label(body,textvariable=self.status,width=1,anchor="w").grid(row=5,column=0,columnspan=2,sticky="ew",pady=(7,0))
        self.data={r["id"]:r for r in advisor.entries(self.state)}
        if request:
            self.group.set("技能" if "技能" in request and not any(k in request for k in ("装备","道具")) else
                           "装备与道具" if "技能" not in request and any(k in request for k in ("装备","道具")) else "全部")
            for r in self.data.values():
                if any(len(s)>=2 and s in request for s in (r["source"],r["translation"])):
                    self.query.set(r["source"])
                    self.group.set("全部")
                    break
        self.query.trace_add("write",self.refresh)
        self.group.trace_add("write",self.refresh)
        self.status.set("优先核对项来自规则筛选。选中其他名称，也可单独交给本机模型。")
        tree.bind("<<TreeviewSelect>>",self.show)
        tree.bind("<Double-1>",lambda _:self.jump())
        win.protocol("WM_DELETE_WINDOW",self.close)
        win.bind("<Escape>",lambda _:self.close())
        self.refresh()
        win.grab_set()
        from game_assistant import view_only
        if request and not view_only(request):
            win.after_idle(lambda:self.start(not self.query.get()))

    def refresh(self,*_):
        tree=self.tree
        selected=tree.selection()
        tree.delete(*tree.get_children())
        high=0
        for key,r in self.data.items():
            answer=self.answers.get(key,{})
            priority=advisor.NOTICE in r["warnings"] and r["editable"]
            high+=int(priority)
            if not {"全部":True,"优先核对":priority,"装备与道具":r["file"] in advisor.NAME_TABLES-{"Skills.json"},
                    "技能":r["file"]=="Skills.json","角色":r["file"]=="Actors.json","有改译建议":bool(answer.get("proposal")),
                    "已保护":not r["editable"]}[self.group.get()]:
                continue
            if self.query.get().strip().casefold() not in " ".join([r["source"],r["translation"],r["context"]]).casefold():
                continue
            status=("已保护" if not r["editable"] else
                    {"keep":"建议保留","change":"有改译建议","uncertain":"依据不足","error":"未完成"}.get(
                        answer.get("verdict"),r["warnings"][0] if priority else "待抽查"))
            tree.insert("","end",iid=key,values=(f"{r['kind']}  {r['dbid']}",r["source"],r["translation"],answer.get("proposal",""),status))
        visible=tree.get_children()
        self.summary.set(f"显示 {len(visible)} / {len(self.data)}  ·  优先 {high}")
        restore=[k for k in selected if k in visible] or visible[:1]
        if restore:
            tree.selection_set(restore)
            tree.see(restore[0])
        self.show()

    def show(self,*_):
        self.save.state(["disabled"])
        self.icon.configure(image="")
        self.photo=None
        self.answer.set("")
        if not self.tree.selection():
            self.detail.set("没有符合当前筛选条件的名称。")
            return
        key=self.tree.selection()[0]
        r=self.data[key]
        image=advisor.icon_png(self.state,r)
        if image:
            from PIL import Image,ImageTk
            import io
            self.photo=ImageTk.PhotoImage(Image.open(io.BytesIO(image)).resize((62,62)),master=self.win)
            self.icon.configure(image=self.photo)
        self.detail.set(r["context"][:195]+("  ·  共用图标" if image and r["shared"] else ""))
        answer=self.answers.get(key)
        self.answer.set(answer["reason"] if answer else
                        ("此处已有人工决定或任务词表，保持原样。" if not r["editable"] else
                         "可核对用途和实际图标，判断是否适合当前语境。"))
        if not self.running and len(self.tree.selection())==1 and answer and answer.get("proposal"):
            self.save.state(["!disabled"])

    def start(self,priority=False):
        if self.running:
            return
        keys=self.tree.get_children() if priority else self.tree.selection()
        rows=[self.data[k] for k in keys if self.data[k]["editable"] and
              (not priority or advisor.NOTICE in self.data[k]["warnings"] and k not in self.answers)]
        if not rows:
            self.status.set("当前没有可核译的优先项。可选中普通名称，再点“核译所选”。")
            return
        try:
            self.state.check_review_inputs()
        except (OSError,ValueError) as exc:
            self.status.set(str(exc))
            return
        self.stop.clear()
        self.running=True
        self.cancel.state(["!disabled"])
        for b in self.controls+[self.save]:
            b.state(["disabled"])
        self.status.set(f"准备本机核译，共 {len(rows)} 处。")
        threading.Thread(target=self.worker,args=(rows,),daemon=True).start()
        self.win.after(100,self.poll)

    @contextmanager
    def model(self,report):
        if os.getenv("HANHUA_REVIEW_PREPARE")=="1":
            from vision_service import for_review
            yield for_review(self.cache,report)
        else:
            from game_local_session import visual
            with visual(report,self.stop) as session:
                yield session

    def worker(self,rows):
        from vision_service import Cancelled
        done=0
        try:
            index=1
            def report(msg):
                self.events.put(("status",f"{index}/{len(rows)}  ·  {msg}"))
            with self.model(report) as session:
                self.session=session
                for index,entry in enumerate(rows,1):
                    if self.stop.is_set():
                        raise Cancelled()
                    try:
                        suggestion=advisor.review_one(self.state,entry,session)
                    except ValueError as exc:
                        session.reject_last()
                        suggestion=dict(entry,proposal="",verdict="error",reason=str(exc))
                        self.events.put(("reply",suggestion))
                        if "服务" in str(exc) or "连接" in str(exc):
                            raise
                        continue
                    self.events.put(("reply",suggestion))
                    done+=1
            msg=f"已完成 {done}/{len(rows)} 处。请核对建议，再逐处采用。"
        except Cancelled:
            msg="已停止核译。已收到的建议仍可查看。"
        except Exception as exc:
            msg="核译未完成，保留原译。"+str(exc)[:130]
        finally:
            self.session=None
            self.events.put(("done",msg if not self.stop.is_set() else "已停止核译，保留原译。"))

    def poll(self):
        while not self.events.empty():
            kind,value=self.events.get_nowait()
            if kind=="reply":
                self.answers[value["id"]]=value
                self.refresh()
            else:
                self.status.set(value)
                if kind=="done":
                    self.running=False
                    for b in self.controls:
                        b.state(["!disabled"])
                    self.cancel.state(["disabled"])
                    self.show()
        if self.running:
            self.win.after(100,self.poll)

    def cancel_run(self):
        self.stop.set()
        session=self.session
        if session:
            session.cancel()
        self.status.set("正在停止本机核译…")

    def accept(self):
        if self.running or len(self.tree.selection())!=1:
            return
        key=self.tree.selection()[0]
        try:
            advisor.accept(self.state,self.answers[key])
            self.answers.pop(key)
            self.owner.candidates.pop(key,None)
            self.data={r["id"]:r for r in advisor.entries(self.state)}
            self.refresh()
            self.owner.refresh()
            self.status.set("已保存这一处。返回正文后可写回中文副本或撤回此处。")
        except (ValueError,OSError,KeyError) as exc:
            self.status.set("未采用。"+str(exc))

    def jump(self):
        if self.running or not self.tree.selection():
            return
        key=self.tree.selection()[0]
        self.close()
        self.owner.mode.set("全部")
        self.owner.search.set("")
        self.owner.refresh()
        self.owner.tree.selection_set(key)
        self.owner.tree.see(key)
        self.owner.select()

    def close(self):
        if self.running:
            self.cancel_run()
            return
        self.win.destroy()

