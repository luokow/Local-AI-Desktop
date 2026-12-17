"""Review and repair dialogue in one existing translation. No chat or cloud calls."""
from __future__ import annotations

from contextlib import contextmanager, nullcontext
import queue
import threading
import tkinter as tk
from tkinter import ttk,messagebox

import story_review as sr
import story_names
import story_runtime
import story_changes as changes
from memory_window import place
from vision_service import Cancelled


def open_window(owner,request=""):
    if owner.busy:
        owner.status.set("请先等当前任务结束。")
        return
    owner.keep_draft()
    if owner.drafts or owner.note_drafts:
        owner.status.set("请先保存编辑中的改译和理由。")
        return
    owner.story_dialog=StoryWindow(owner,request)
    return owner.story_dialog


def _one(text):
    return "  /  ".join(str(text or "").splitlines())


def _speaker(row):
    who=row["speaker"]
    return (row["label"] or who or ("选项" if row["kind"]=="choice" else "未署名"))+(" · 同名待核" if row["ambiguous_voice"] else "")


def needs_priority(row):
    return sr.sc.priority(row)


def _label(row,answer):
    if row["protected"]:
        if row.get("protected_alert"):
            return "待核·已保护"
        return "用词待核·保护" if row.get("ui_hint") else "已保护"
    if answer:
        return dict(keep="已核对",error="需重试",uncertain="待判断",change="有改译建议")[answer["verdict"]]
    return "优先核对" if row["flags"] else "未审校"


def _context(row):
    blocks=[]
    if row.get("global_text"):
        blocks.append(("共享译文","同一句在多处共用。缺少场景顺序，无法从词典推断前后句。"))
    def add(label,key):
        for item in row[key]:
            blocks.append((label+"  ·  "+(item["speaker"] or "未署名"),item["source"]+
                           ("\n"+item["translation"] if item["translation"] else "")))
    if bridge:=row.get("bridge"):
        blocks.append(("换场前的提问  ·  "+bridge["place"],bridge["source"]))
    add("上句","previous")
    blocks.append(("原文  ·  "+_speaker(row),row["source"]))
    if row.get("character_mentions") and row.get("role_terms"):
        blocks.append(("本作角色译名  ·  仅作对照","、".join(f"{s} → {t}" for s,t in row["role_terms"].items())))
    add("下句","following")
    if row["action_label"]:
        blocks.append(("分支动作",row["action_label"]+"  "+row["action_reason"]))
    if row.get("after"):
        blocks.append(("随后选项","  /  ".join(str(x) for x in row["after"])))
    if row["voice"] and not row["ambiguous_voice"]:
        blocks.append(("说话习惯",row["voice"]))
    if fact:=row.get("continuity"):
        blocks.append(("人物依据  ·  "+fact["place"],fact["source"]))
    if hint:=row.get("reference_hint"):
        blocks.append(("原作指代线索  ·  "+hint["place"],hint["reason"]))
    elif row.get("name_hints"):
        blocks.append(("角色名线索","\n".join(story_names.notes(row,locations=True))))
    if row.get("forms"):
        blocks.append(("本作称呼"," · ".join(f"{k} {n} 次" for k,n in row["forms"].items())))
    return blocks


def _translation(row,answer):
    blocks=[("现译",row["translation"] or "尚无译文")]
    if evidence:=row.get("parallel_reading"):
        blocks.append(("同句另译  ·  "+evidence["place"],evidence["text"]))
    if row.get("ui_hint"):
        blocks.append(("界面用词建议  ·  请核对用途",row["ui_hint"]+"\n"+row["ui_reason"]))
    if row["protected"]:
        blocks.append(("已跳过",row["protection"]))
    elif answer:
        if answer["proposal"]:
            blocks.append(("建议改为",answer["proposal"]))
        blocks.append((_label(row,answer),answer["reason"]))
    if row["flags"]:
        blocks.append(("原句提示","  ·  ".join(row["flags"])))
    if syntax:=sr.sc.fact(row["source"]):
        blocks.append(("句法线索",syntax))
    return blocks


def _where(loc):
    if isinstance(loc,str):
        return _one(loc)  # Script adapters already include file, label and source line.
    return f"{loc.get('file','')}  ·  {loc.get('owner','')}  ·  指令 {loc.get('index','')}"


def people(report,query=""):
    """Source-linked observations, without asserting a family tree or overwriting a role."""
    data=[]
    labels={r["speaker"]:r["label"] for r in report["rows"] if r["speaker"] and not r["ambiguous_voice"]}
    groups={}
    for rel in report["relations"]:
        groups.setdefault(rel["speaker"],[]).append(rel)
    for voice in report["voices"]:
        who=voice["speaker"]
        name=labels.get(who)
        title=who+(f"  /  {name}" if name and name!=who else "")
        notes=[f"有明确署名的对白 {voice['count']} 处"]
        for key,caption in (("self_forms","自称"),("register","语气")):
            if voice[key]:
                notes.append(caption+"  "+"  ·  ".join(f"{k} {v} 次" for k,v in voice[key].items()))
        for rel in groups.get(who,[]):
            names="  ·  ".join(f"{k} {v} 次" for k,v in rel["translations"].items())
            notes.append("称呼「"+rel["form"]+f"」{rel['count']} 次"+("  →  "+names if names else ""))
            item=rel["examples"][0]
            notes.append("    "+_one(item["text"])+"    "+_where(item["location"]))
        if who not in groups:
            item=voice["examples"][0]
            notes.append(_one(item["text"])+"    "+_where(item["location"]))
        if query.strip().casefold() in (title+"\n"+"\n".join(notes)).casefold():
            data.append((title,"\n".join(notes)))
    return data or [("没有匹配的明确署名","未署名、重名和头像冲突的角色不合并统计。")]


def _pane(parent,c):
    frame=ttk.Frame(parent)
    frame.columnconfigure(0,weight=1)
    frame.rowconfigure(0,weight=1)
    box=tk.Text(frame,wrap="char",height=5,width=1,padx=10,pady=7,font=("Microsoft YaHei UI",10),
          bg=c["surface"],fg=c["ink"],relief="flat",highlightthickness=1,highlightbackground=c["border"],
          highlightcolor=c["accent_ink"],selectbackground=c["selection"],selectforeground=c["selection_text"])
    box.grid(row=0,column=0,sticky="nsew")
    bar=ttk.Scrollbar(frame,command=box.yview)
    bar.grid(row=0,column=1,sticky="ns")
    box.configure(yscrollcommand=bar.set,state="disabled")
    box.tag_configure("heading",foreground=c["accent_ink"],font=("Microsoft YaHei UI",10,"bold"))
    return frame,box


def _fill(box,blocks):
    box.configure(state="normal")
    box.delete("1.0","end")
    for i,(label,value) in enumerate(blocks):
        if i:
            box.insert("end","\n\n")
        box.insert("end",label+"\n","heading")
        box.insert("end",value)
    box.yview_moveto(0)
    box.configure(state="disabled")


def _audit(state):
    # The optional export cannot roll back a completed, verified transaction.
    try:
        from one_click_rm import check_game_copy
        _,ok=check_game_copy(state.source,state.dest,state.work)
        return "" if ok else "  请在批量质检中复核其余位置。"
    except Exception:
        return "  报告未能刷新，可重新执行批量质检。"


class StoryWindow:
    def __init__(self,owner,request):
        self.owner,self.state,self.request=owner,owner.state,request
        self.standalone=hasattr(owner,"load_story")
        self.win=win=owner.root if self.standalone else tk.Toplevel(owner.root)
        win.title("剧情审校  ·  "+(owner.dest if self.standalone else self.state.dest).name)
        if not self.standalone:
            win.transient(owner.root)
        win.minsize(758,505)
        win.geometry(f"{min(1090,win.winfo_screenwidth()-65)}x{min(730,win.winfo_screenheight()-95)}")
        c=owner.theme
        win.configure(bg=c["canvas"])
        self.running=self.committing=False
        self.stop=threading.Event()
        self.session=None
        self.after_close=None
        self.events=queue.Queue()
        self.answers={}
        self.data={}
        self.page=0
        self.report={}
        self.filter_after=None
        self.summary=tk.StringVar()
        self.query=tk.StringVar()
        self.filter=tk.StringVar(value="全部剧情")
        self.position=tk.StringVar()
        self.status=tk.StringVar(value="正在读取副本和已完成的审校…")
        self.page_info=tk.StringVar()
        body=ttk.Frame(win,padding=(14,10))
        body.pack(fill="both",expand=True)
        body.columnconfigure(0,weight=1)
        body.rowconfigure(2,weight=3)
        body.rowconfigure(4,weight=2)
        def bar(i,pad=0):
            b=ttk.Frame(body)
            b.grid(row=i,column=0,sticky="ew",pady=pad)
            return b
        header=bar(0)
        ttk.Label(header,text="剧情审校",font=("Microsoft YaHei UI",15,"bold")).pack(side="left")
        ttk.Label(header,textvariable=self.summary,width=1,foreground=c["muted"]).pack(side="left",fill="x",expand=True,padx=13)
        self.cast=ttk.Button(header,text="角色档案与线索" if self.standalone else "人物线索",command=self.show_people)
        self.cast.pack(side="right")
        self.screen=None
        self.screen_keys=set()
        if self.standalone and owner.engine=="unity":
            self.screen=ttk.Button(header,text="核对截图…",command=self.check_screen,state="disabled")
            self.screen.pack(side="right",padx=(0,8))
        self.quick_label=story_runtime.available()
        self.mode=None
        self.fast=False
        if self.quick_label:
            self.mode=ttk.Combobox(header,width=10,state="readonly",values=(self.quick_label,"原模型"))
            self.mode.current(1 if story_runtime.prefer_original(request) else 0)
            self.mode.pack(side="right",padx=(0,8))
            self.mode.bind("<<ComboboxSelected>>",lambda e:self._launch("model",[]))
        tools=bar(1,(7,6))
        filters=("全部剧情","优先核对","未审校","有改译建议","待判断","选项","称呼与指代","已保护")
        if self.screen is not None:
            filters+=("界面用词",)
        self.scope=ttk.Combobox(tools,textvariable=self.filter,width=10,state="readonly",values=filters)
        self.scope.pack(side="left")
        ttk.Label(tools,text="查找").pack(side="left",padx=(12,5))
        ttk.Entry(tools,textvariable=self.query,width=12).pack(side="left",fill="x",expand=True)
        self.next=ttk.Button(tools,text="下一页",width=7,command=lambda:self.move(1))
        self.next.pack(side="right")
        ttk.Label(tools,textvariable=self.page_info).pack(side="right",padx=6)
        self.prev=ttk.Button(tools,text="上一页",width=7,command=lambda:self.move(-1))
        self.prev.pack(side="right",padx=(9,0))
        list_area=ttk.Frame(body)
        list_area.grid(row=2,column=0,sticky="nsew")
        list_area.rowconfigure(0,weight=1)
        list_area.columnconfigure(0,weight=1)
        columns=("who","ja","zh","state")
        tree=self.tree=ttk.Treeview(list_area,show="headings",columns=columns,height=4,selectmode="extended")
        for name,label,width,stretch in zip(columns,("说话人","原文","现译","审校"),(112,210,210,113),(False,True,True,False)):
            tree.column(name,width=width,minwidth=80,stretch=stretch,anchor="w")
            tree.heading(name,text=label,anchor="w")
        tree.grid(row=0,column=0,sticky="nsew")
        vert=ttk.Scrollbar(list_area,command=tree.yview)
        vert.grid(row=0,column=1,sticky="ns")
        tree.configure(yscrollcommand=vert.set)
        tree.bind("<<TreeviewSelect>>",self.show)
        tree.bind("<Double-1>",lambda e:self.jump())
        ttk.Label(body,textvariable=self.position,foreground=c["muted"],width=1).grid(row=3,column=0,sticky="ew",pady=4)
        panes=ttk.Frame(body)
        panes.grid(row=4,column=0,sticky="nsew")
        panes.rowconfigure(0,weight=1)
        panes.columnconfigure((0,1),weight=1,uniform="story")
        left,self.context=_pane(panes,c)
        right,self.advice=_pane(panes,c)
        left.grid(row=0,column=0,sticky="nsew",padx=(0,4))
        right.grid(row=0,column=1,sticky="nsew",padx=(4,0))
        actions=bar(5,(9,3))
        bottom=bar(6,(3,0))
        self.controls=[]
        def button(line,label,command,side="left",style="TButton"):
            b=ttk.Button(line,text=label,command=command,style=style)
            b.pack(side=side,padx=(0,6) if side=="left" else (6,0))
            self.controls.append(b)
            return b
        self.selected=button(actions,"核对所选",lambda:self.start("selected"))
        self.all=button(actions,"审校全部 / 续审",lambda:self.start("all"),style="Save.TButton")
        self.auto=button(actions,"审校并修复",self.confirm_auto)
        self.cancel=ttk.Button(actions,text="停止",command=self.cancel_run,state="disabled")
        self.cancel.pack(side="left")
        self.meter=ttk.Progressbar(actions,length=80,mode="determinate")
        self.meter.pack(side="right",fill="x",expand=True,padx=(12,0))
        self.save=button(bottom,"写回所选建议",self.accept)
        self.undo=button(bottom,"撤回上批",self.revert)
        self.jump_button=button(bottom,"复制位置" if self.standalone else "定位到正文",self.jump)
        self.editions=None
        if self.standalone:
            self.compare_button=button(bottom,"对比旧版…",self.compare_edition)
        self.back=button(bottom,"关闭" if self.standalone else "返回正文",self.close,side="right")
        ttk.Label(body,textvariable=self.status,width=1,anchor="w",foreground=c["muted"]).grid(row=7,column=0,sticky="ew",pady=(7,0))
        self.filter.trace_add("write",self.search)
        self.query.trace_add("write",self.search)
        win.protocol("WM_DELETE_WINDOW",self.close)
        if not self.standalone:
            win.grab_set()
        self._launch("load",[])

    def _launch(self,job,items):
        if self.running:
            return
        self.running=True
        self.reading=job in ("load","model")
        self.close_after_read=False
        self.fast=self.mode is not None and self.mode.current()==0
        self.profile="light" if self.fast else "original"
        self.stop.clear()
        self.committing=job in ("write","undo","edition","profile","edit_profile")
        self.meter.configure(value=0,maximum=100)
        self.enable()
        threading.Thread(target=self.worker,args=(job,items),daemon=True).start()
        self.win.after(65,self.poll)

    def enable(self):
        if self.screen is not None:
            self.screen.state(["!disabled"] if self.report and not self.running else ["disabled"])
        if self.mode is not None:
            self.mode.configure(state="disabled" if self.running else "readonly")
        for button in self.controls:
            button.state(["disabled"] if self.running else ["!disabled"])
        self.cast.state(["!disabled"] if self.report and not self.committing else ["disabled"])
        self.cancel.state(["!disabled"] if self.running and self.report and not self.committing else ["disabled"])
        if self.running:
            return
        if not self.report:
            for button in self.controls:
                button.state(["disabled"])
            self.back.state(["!disabled"])
            return
        selected=self.tree.selection()
        if self.standalone and not self.allow_auto:
            self.auto.state(["disabled"])
        if not changes.can_undo(self.state):
            self.undo.state(["disabled"])
        if not any(not self.data[k]["protected"] for k in selected):
            self.selected.state(["disabled"])
        if not any(self.answers.get(k,{}).get("proposal") for k in selected):
            self.save.state(["disabled"])
        if not selected:
            self.jump_button.state(["disabled"])

    def search(self,*_):
        if self.filter_after:
            self.win.after_cancel(self.filter_after)
        self.page=0
        self.filter_after=self.win.after(130,self.refresh)

    def move(self,delta):
        self.page+=delta
        self.refresh()

    def refresh(self,focus=None):
        self.filter_after=None
        if not self.report:
            return
        current=self.tree.selection()
        mode=self.filter.get()
        query=self.query.get().strip().casefold()
        show=[]
        for k,r in self.data.items():
            a=self.answers.get(k)
            if mode=="有改译建议" and not (a and a["proposal"]):continue
            if mode=="待判断" and not (a and a["verdict"] in ("error","uncertain")):continue
            if mode=="已保护" and not r["protected"]:continue
            if mode=="界面用词" and not r.get("ui_hint"):continue
            if mode=="未审校" and (r["protected"] or a and a["verdict"]!="error"):continue
            if mode=="优先核对" and not needs_priority(r):continue
            if mode=="选项" and r["kind"]!="choice":continue
            if mode=="称呼与指代" and not (r["forms"] or r.get("name_hints") or r.get("bridge")
                    or set(r["flags"])&{sr.sc.FORM,sr.sc.PERSON,sr.sc.ADDRESS,sr.sc.INCONSISTENT,story_names.CHECK_PERSON}):continue
            if query and query not in " ".join((r["source"],r["translation"],r["label"],r["speaker"],r["file"],
                        r["action_label"],(a or {}).get("proposal","")," ".join(r["flags"]),r.get("ui_hint",""),
                        " ".join(r.get("name_hints",{}).values()),r.get("bridge",{}).get("source",""),
                        r.get("continuity",{}).get("source",""))).casefold():continue
            show.append(k)
        if focus in show:
            self.page=show.index(focus)//120
            current=[focus]
        n=max(1,(len(show)+119)//120)
        self.page=max(0,min(n-1,self.page))
        self.page_info.set(f"{len(show)} 处    {self.page+1} / {n}")
        self.prev.state(["disabled"] if self.page==0 else ["!disabled"])
        self.next.state(["disabled"] if self.page==n-1 else ["!disabled"])
        self.tree.delete(*self.tree.get_children())
        visible=show[120*self.page:120*(self.page+1)]
        for key in visible:
            r=self.data[key]
            self.tree.insert("","end",iid=key,values=(_speaker(r),_one(r["source"]),_one(r["translation"]),_label(r,self.answers.get(key))))
        keep=[k for k in current if k in visible] or visible[:1]
        if keep:
            self.tree.selection_set(keep)
            self.tree.see(keep[0])
        counts=self.report["counts"]
        labels=sum(bool(r.get("ui_hint")) for r in self.data.values())
        self.summary.set((f"界面用词待核 {labels}    " if labels else "")+
                         f"共 {len(self.data)} 处    已审 {sum(a['verdict']!='error' for a in self.answers.values())}    建议 {sum(bool(a['proposal']) for a in self.answers.values())}    保护 {counts['protected']}")
        self.show()

    def show(self,*_):
        selected=self.tree.selection()
        self.enable()
        if not selected or selected[0] not in self.data:
            self.position.set("没有匹配的剧情或选项。")
            _fill(self.context,[])
            _fill(self.advice,[])
            return
        k=selected[0]
        r=self.data[k]
        self.position.set((f"已选 {len(selected)} 处    " if len(selected)>1 else "")+
                          (r["place"] if self.standalone else place(r)))
        _fill(self.context,_context(r))
        _fill(self.advice,_translation(r,self.answers.get(k)))

    def check_screen(self):
        if self.running or not self.report or self.screen is None:
            return
        from vision_window import VisionWindow,pick_files
        files=pick_files(self.win)
        if files:
            self.screen_keys={r["source"] for r in self.data.values()}
            VisionWindow(None,root=tk.Toplevel(self.win),files=files,story=self)

    def locate_screen_text(self,text):
        matches=[key for key,r in self.data.items() if text and r["source"]==text]
        if not matches or self.running:
            return False
        self.filter.set("全部剧情")
        self.query.set(text)
        if self.filter_after:
            self.win.after_cancel(self.filter_after)
        self.refresh(focus=matches[0])
        self.tree.focus_set()
        self.status.set(f"找到 {len(matches)} 条同文记录。只定位到文字，贴图需单独核对。")
        return True

    def show_people(self):
        if not self.report:return
        win=self.people_win=tk.Toplevel(self.win)
        win.title("人物线索  ·  "+self.state.dest.name)
        win.transient(self.win)
        win.minsize(530,320)
        win.geometry(f"{min(800,win.winfo_screenwidth()-80)}x{min(555,win.winfo_screenheight()-95)}")
        panel=ttk.Frame(win,padding=(15,12))
        panel.pack(fill="both",expand=True)
        ttk.Label(panel,text="称呼、语气和例句",font=("Microsoft YaHei UI",14,"bold")).pack(anchor="w")
        ttk.Label(panel,text="称呼只反映原句用法。亲属关系和角色设定请结合剧情判断。",foreground=self.owner.theme["muted"]).pack(anchor="w",pady=6)
        search=tk.StringVar()
        ttk.Entry(panel,textvariable=search).pack(fill="x",pady=(0,7))
        frame,box=_pane(panel,self.owner.theme)
        frame.pack(fill="both",expand=True)
        def update(*_):_fill(box,people(self.report,search.get()))
        search.trace_add("write",update)
        def close():
            win.destroy()
            self.win.grab_set()
        ttk.Button(panel,text="返回剧情",command=close).pack(side="right",pady=(8,0))
        if self.standalone:
            cards=self.state.state.get("characters",{})
            self.cards_button=ttk.Button(panel,text=f"管理本作角色档案（{len(cards)}）",
                                         command=lambda:self.edit_profile(win,close))
            self.cards_button.pack(side="left",pady=(8,0))
            if self.running:self.cards_button.state(["disabled"])
        win.protocol("WM_DELETE_WINDOW",close)
        win.grab_set()
        update()

    def edit_profile(self,parent,done):
        """Keep explicitly confirmed spellings separate from inferred voice hints."""
        if self.running:return
        from character_memory import profile
        cards=list(self.state.state.get("characters",{}).values())
        w=self.profile_win=tk.Toplevel(parent)
        w.title("本作角色档案  ·  "+self.state.dest.name)
        w.transient(parent)
        w.minsize(520,420)
        panel=ttk.Frame(w,padding=15)
        panel.pack(fill="both",expand=True)
        panel.columnconfigure(1,weight=1)
        panel.rowconfigure(7,weight=1)
        choices=["＋ 新建角色"]+[f"{p['source']} → {p['target']}  {p['label']}" for p in cards]
        pick=self.card_picker=ttk.Combobox(panel,state="readonly",values=choices,width=48)
        pick.grid(row=0,column=0,columnspan=2,sticky="ew",pady=(0,6))
        fields=self.card_fields={}
        for i,(key,label) in enumerate((("source","原名"),("target","中文译名"),("previous","旧译名"),
                                       ("label","身份或阶段"),("style","说话习惯")),1):
            ttk.Label(panel,text=label).grid(row=i,column=0,sticky="w",padx=(0,15))
            fields[key]=ttk.Entry(panel)
            fields[key].grid(row=i,column=1,sticky="ew",pady=3)
        ttk.Label(panel,text="别名或称呼，每行一条。例如 @ミナ=小美 或 私=我").grid(
            row=6,column=0,columnspan=2,sticky="w",pady=(7,3))
        forms=self.card_forms=tk.Text(panel,height=4,width=42,wrap="word",font=("Microsoft YaHei UI",10))
        forms.grid(row=7,column=0,columnspan=2,sticky="nsew")
        tip=tk.StringVar(w,value="只记在本作。译名供审校对照，保存不会改动游戏对白。")
        ttk.Label(panel,textvariable=tip,wraplength=475).grid(row=8,column=0,columnspan=2,sticky="w",pady=8)
        buttons=ttk.Frame(panel)
        buttons.grid(row=9,column=0,columnspan=2,sticky="ew")
        def close():
            w.destroy()
            parent.grab_set()
        def pick_card(*_):
            i=pick.current()
            card=cards[i-1] if i>0 else {}
            fields["source"].configure(state="normal")
            for key,entry in fields.items():
                entry.delete(0,"end")
                entry.insert(0,card.get(key,""))
            if card:fields["source"].configure(state="readonly")
            forms.delete("1.0","end")
            forms.insert("1.0",card.get("forms",""))
        def save():
            i=pick.current()
            old=cards[i-1] if i>0 else {}
            try:
                card=profile(**{k:v.get() for k,v in fields.items()},forms=forms.get("1.0","end-1c"),
                             id=old.get("id"),auto=old.get("auto",False))
            except ValueError as exc:
                tip.set(str(exc))
                return
            if any(p["id"]!=card["id"] and p["source"]==card["source"] and
                   (not card["label"] or not p["label"] or p["label"]==card["label"]) for p in cards):
                tip.set("已有同名档案。请选已有角色，或为同名的两人分别填写不同身份。")
                return
            close()
            done()
            self.status.set("正在保存本作角色档案…")
            self._launch("edit_profile" if old else "profile",[card])
        pick.bind("<<ComboboxSelected>>",pick_card)
        pick.current(0)
        self.card_save=ttk.Button(buttons,text="保存档案",command=save,style="Save.TButton")
        self.card_save.pack(side="right")
        ttk.Button(buttons,text="取消",command=close).pack(side="right",padx=8)
        w.protocol("WM_DELETE_WINDOW",close)
        w.grab_set()
        fields["source"].focus_set()

    def start(self,mode):
        if self.running or not self.report:
            return
        if mode=="auto" and self.standalone and not self.allow_auto:
            mode="all"
        if mode=="selected":
            ids=[k for k in self.tree.selection() if not self.data[k]["protected"]]
        elif mode=="auto":
            ids=[k for k,r in self.data.items() if not r["protected"]]
        else:
            ids=sr.pending(self.report,self.answers)
        if not ids:
            self.status.set("没有未审校的位置。可选中具体行重新核对，已保护的行始终跳过。")
            return
        self.status.set(f"准备本机核对，共 {len(ids)} 处。可停止并保留分批结果。")
        self._launch(mode,ids)

    def confirm_auto(self):
        if not self.running and messagebox.askokcancel("审校并修复",
                "重新审校全作可处理的对白和选项。只有能核实的错义会写回中文副本并逐处读回，其余留作建议。\n"
                "会跳过人工决定。完成后可用“撤回上批”恢复。",parent=self.win):
            self.start("auto")

    def accept(self):
        if self.running:return
        items=[self.answers[k] for k in self.tree.selection() if self.answers.get(k,{}).get("proposal")]
        if not items:return
        text="\n".join(_one(self.data[a["id"]]["translation"])[:48]+" → "+_one(a["proposal"])[:48] for a in items[:4])
        if len(items)>4:
            text+="\n…"
        warning=""
        if any(self.data[a["id"]].get("global_text") for a in items):
            target="Unity 简中词典" if self.owner.engine=="unity" else "简中副本翻译层"
            warning=f"将更新{target}，所有同文位置都会受影响。请先退出游戏。\n"
        if messagebox.askokcancel("写回所选建议",warning+f"只写回所选的 {len(items)} 处改译并锁定这些位置。\n\n"+text,parent=self.win):
            self.status.set("正在备份并写回所选位置…")
            self._launch("write",items)

    def revert(self):
        if self.running or not changes.can_undo(self.state):return
        job=self.state.state["story_undo"][-1]
        question=(f"撤回上次保存的 {len(job['after_profiles'])} 份角色档案，游戏译文保持不变。"
                  if job.get("kind")=="characters" else f"恢复上次剧情写回前的 {len(job['items'])} 处译文。")
        if messagebox.askokcancel("撤回上批",question+"检测到后续修改时会停止。",parent=self.win):
            self.status.set("正在核对备份并恢复…")
            self._launch("undo",[])

    @contextmanager
    def model(self,report):
        with story_runtime.open_review(report,self.stop,fast=self.fast) as session:
            yield session

    def checkpoint(self):
        if self.stop.is_set():raise Cancelled()

    def worker(self,job,items):
        done=0
        final=""
        modified=[]
        fresh=None
        msg="没有写回。"
        try:
            def report(message):
                self.events.put(("status",f"{done}/{len(items)}  ·  "+str(message)))
            def progress(group,n,total):
                nonlocal done
                sr.save_results(self.state,self.report,group,model=self.profile)
                done=n
                self.events.put(("reply",(group,n,total)))
            if job=="load":
                if self.standalone:
                    self.state=self.owner.load_story()
                    msg=("Unity 共享词典没有剧情顺序。仅手动确认后更新词典，影响所有同文位置。"
                         if self.owner.engine=="unity" else
                         "只改简中副本。共享译文逐条确认，原作和存档不改动。")
                else:
                    msg="按模型分开保存进度。仅“写回所选建议”和“审校并修复”会更改中文副本。"
            elif job=="model":
                msg="已切换审校模型。各自保存进度，可继续审校或核对所选。"
            elif job in ("all","auto","selected"):
                needs_model=any(not sr.rule_suggestion(self.data[k]) for k in items)
                with self.model(report) if needs_model else nullcontext(None) as session:
                    self.session=session
                    self.checkpoint()
                    answers=sr.review(self.state,self.report,session,ids=items,progress=progress,checkpoint=self.checkpoint)
                self.session=None
                self.checkpoint()
                errors=sum(a["verdict"]=="error" for a in answers)
                proposals=[a for a in answers if a["proposal"]]
                eligible=[a for a in proposals if a["auto"]]
                msg=f"本次审校 {done-errors}/{len(items)} 处，建议改译 {len(proposals)} 处。"
                if errors:
                    msg+=f"{errors} 处答复异常，可续审。没有写回。"
                elif job=="auto" and eligible:
                    self.committing=True
                    self.checkpoint()
                    self.events.put(("commit",f"正在备份、写入并读回 {len(eligible)} 处…"))
                    result=changes.write(self.state,eligible,automatic=True)
                    modified=[a["id"] for a in eligible]
                    msg+=f"已自动修复并读回 {result['verified']} 处。"
                elif job=="auto":
                    msg+="没有符合自动修复条件的位置。"
                else:
                    msg+="没有写回。"
            elif job=="write":
                result=changes.write(self.state,items)
                modified=[a["id"] for a in items]
                msg=f"已写回并读回 {result['verified']} 处，可撤回上批。"
            elif job in ("profile","edit_profile"):
                result=self.state.save_character_profiles(items,replace=job=="edit_profile")
                modified=result["profiles"]
                msg="本作角色档案已保存，可撤回上批。游戏译文保持不变。"
            elif job=="edition":
                previous,selected,stamp=items
                result=self.state.accept_edition(previous,[r["id"] for r in selected],expected=stamp)
                modified=result.get("profiles") or [r["key"] for r in selected]
                unit="份角色档案" if result.get("profiles") else "条旧版人工改译"
                msg=f"已沿用并读回 {result['verified']} {unit}，可撤回上批。"
            elif job=="undo":
                batch=self.state.state["story_undo"][-1]
                affected=list(batch.get("after_profiles") or batch["items"])
                result=changes.undo(self.state)
                modified=affected
                msg=("已撤回角色档案变更。游戏译文保持不变。" if result.get("profiles")
                     else f"已恢复并核对 {result['verified']} 处。")
            if modified and not self.standalone:
                msg+=_audit(self.state)
            if modified or job in ("load","model"):
                if self.close_after_read:
                    self.checkpoint()
                scan=sr.analyze(self.state)
                if self.close_after_read:
                    self.checkpoint()
                fresh=(scan,sr.saved(self.state,scan,model=self.profile))
        except Cancelled:
            msg=f"已停止，已保存本轮 {done} 处结果。未写回，可继续审校。"
        except Exception as exc:
            final=("  列表未刷新，请重新打开复核。" if modified else "审校未完成。")+str(exc)[:180]
            if not modified:msg=""
        finally:
            self.session=None
            self.events.put(("done",(msg+final,fresh,modified,job)))

    def poll(self):
        changed=False
        while True:
            try:kind,value=self.events.get_nowait()
            except queue.Empty:break
            if kind=="reply":
                group,n,total=value
                self.answers.update((a["id"],a) for a in group)
                self.meter.configure(value=n,maximum=total)
                self.status.set(f"本轮已保存 {n}/{total} 处审校结果。")
                changed=True
            elif kind=="done":
                msg,fresh,modified,job=value
                self.running=self.committing=False
                # WM_CLOSE can arrive before a large dictionary is ready.
                # Finish the reader before tearing down Tk, and do not start
                # a queued review or publish a stale scan after that request.
                if self.close_after_read and job in ("load","model"):
                    self.close()
                    return
                if fresh:
                    self.report,self.answers=fresh
                    self.data={r["id"]:r for r in self.report["rows"]}
                    self.allow_auto=any(r.get("auto_allowed",True) and not r["protected"] for r in self.data.values())
                    if self.standalone and not self.allow_auto and job=="load" and self.request:
                        from game_assistant import story_mode
                        if story_mode(self.request)=="auto":
                            msg+=" 当前译文只支持手动确认。"
                elif job=="model":
                    self.report,self.data,self.answers={},{},{}
                    self.tree.delete(*self.tree.get_children())
                if modified and not self.standalone:
                    self.owner.editing=None
                    for k in modified:
                        self.owner.candidates.pop(k,None)
                    self.owner.quality.clear()
                    self.owner.refresh()
                    self.owner.status.set(msg)
                self.status.set(msg)
                self.enable()
                changed=True
                if job=="load" and fresh and self.request:
                    from game_assistant import classify,compare_story_request,story_mode
                    mode=story_mode(self.request)
                    if self.standalone and classify(self.request)=="inherit" and compare_story_request(self.request):
                        self.win.after_idle(self.compare_edition)
                    elif mode!="view":
                        self.win.after_idle(lambda:self.start("auto" if mode=="auto" else "all"))
                    elif any(word in self.request for word in ("关系","称呼","语气","口吻")):
                        self.win.after_idle(self.show_people)
            elif kind=="commit":
                self.cancel.state(["disabled"])
                self.status.set(value)
            elif kind=="status" and not self.stop.is_set():
                self.status.set(value)
        if changed:self.refresh()
        if self.running:self.win.after(100,self.poll)

    def cancel_run(self):
        if self.committing or not self.running:
            return
        self.stop.set()
        self.cancel.state(["disabled"])
        session=self.session
        if session:session.cancel()
        self.status.set("正在停止，已完成的批次会保留。")

    def compare_edition(self):
        if self.running or not self.report or self.editions is not None:return
        from story_edition_window import open_window
        self.editions=open_window(self)

    def jump(self):
        if self.running or not self.tree.selection():return
        key=self.tree.selection()[0]
        if self.standalone:
            self.win.clipboard_clear()
            self.win.clipboard_append(self.data[key]["place"])
            self.status.set("已复制译文位置。")
            return
        self.after_close=None
        self.close()
        self.owner.mode.set("全部")
        self.owner.search.set("")
        self.owner.refresh()
        if self.owner.tree.exists(key):
            self.owner.tree.selection_set(key)
            self.owner.tree.see(key)
            self.owner.select()

    def close(self):
        if self.running:
            if self.reading and not self.committing:
                self.close_after_read=True
                self.cancel_run()
                self.status.set("正在结束读取，随后自动关闭。")
                return
            self.cancel_run()
            return
        if self.filter_after:
            self.win.after_cancel(self.filter_after)
        self.win.destroy()
        if self.after_close:self.owner.root.after_idle(self.after_close)

