"""Teach a form of address from a selected game message or an actual screenshot."""
import json
from queue import Queue, Empty
import re
import threading
import tkinter as tk
from tkinter import filedialog, ttk

from memory_window import compact, place
from player_address import address_evidence, exchanges, parts, titles


class PlayerWindow:
    def __init__(self, owner):
        self.owner, self.state = owner, owner.state
        self.rows = {r["id"]: r for r in self.state.rows() if r["kind"] == "message"}
        exchanges(list(self.rows.values()))
        try:
            actors=json.loads((self.state.dest_data/"Actors.json").read_text("utf-8-sig"))
            self.names={str(i):r["name"] for i,r in enumerate(actors)
                        if isinstance(r,dict) and isinstance(r.get("name"),str) and r["name"]}
        except (OSError,ValueError,TypeError):
            self.names={}
        self.win = w = tk.Toplevel(owner.root)
        w.title("教它改称呼  ·  " + self.state.dest.name)
        w.transient(owner.root)
        w.minsize(770, 510)
        w.geometry(f"{min(1040,w.winfo_screenwidth()-60)}x{min(640,w.winfo_screenheight()-85)}")
        w.grab_set()
        box = ttk.Frame(w, padding=(16,12))
        box.pack(fill="both", expand=True)
        box.columnconfigure(0, weight=1)
        box.rowconfigure(5, weight=1)
        header = ttk.Frame(box)
        header.grid(row=0, column=0, sticky="ew")
        self.read = ttk.Button(header, text="从截图找对白", command=self.browse)
        self.read.pack(side="left")
        self.pick = ttk.Combobox(header, state="readonly", width=30)
        self.pick.pack(side="left", fill="x", expand=True, padx=8)
        self.pick.bind("<<ComboboxSelected>>", lambda _: self.select())
        self.undo = ttk.Button(header, text="撤回上批称呼", command=self.revert)
        self.undo.pack(side="right")
        self.undo.configure(state="normal" if self.state.state.get("last_address") else "disabled")
        self.text = tk.StringVar()
        ttk.Label(box,textvariable=self.text, width=1, anchor="w", wraplength=710,
                  foreground=owner.theme["accent_ink"]).grid(row=1,column=0,sticky="ew",pady=(8,4))
        fields = ttk.Frame(box)
        fields.grid(row=2, column=0, sticky="ew")
        ttk.Label(fields,text="你的改法").pack(side="left")
        self.request = tk.StringVar()
        self.entry = ttk.Entry(fields, textvariable=self.request, width=23)
        self.entry.pack(side="left", fill="x", expand=True, padx=6)
        self.entry.bind("<Return>",lambda _:self.preview())
        ttk.Label(fields, text="对应原词").pack(side="left")
        self.word = tk.StringVar()
        self.token = ttk.Combobox(fields, textvariable=self.word, width=13)
        self.token.pack(side="left",padx=6)
        self.show = ttk.Button(fields,text="预览修改",command=self.preview)
        self.show.pack(side="right")
        ttk.Label(box,text="例如  把“主人”改成“少爷”    ·    对象只显示本作对白线索，未确认时不会统一建议。",
                  foreground=owner.theme["muted"]).grid(row=3,column=0,sticky="w",pady=4)
        self.summary = tk.StringVar()
        ttk.Label(box,textvariable=self.summary).grid(row=4,column=0,sticky="w",pady=(4,5))
        body=ttk.Frame(box)
        body.grid(row=5,column=0,sticky="nsew")
        tree=self.tree=ttk.Treeview(body, columns=("use","where","object","before","after"), show="headings",
                                    selectmode="browse",height=5)
        scroll=ttk.Scrollbar(body,command=tree.yview)
        tree.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right",fill="y")
        tree.pack(fill="both",expand=True)
        for name,title,width in (("use","范围",138),("where","位置",128),("object","对象/线索",240),("before","现译",300),("after","改后",300)):
            tree.heading(name,text=title,anchor="w")
            tree.column(name,width=width,minwidth=90,anchor="w")
        tree.bind("<ButtonRelease-1>",self.clicked)
        tree.bind("<space>",lambda _:self.toggle(tree.focus()))
        tree.bind("<<TreeviewSelect>>",lambda _:self.detail())
        c=owner.theme
        self.details=tk.Text(box,width=1,height=5,wrap="word",font=("Microsoft YaHei UI",10),
                             bg=c["surface"],fg=c["ink"],relief="flat",padx=8,pady=4,state="disabled")
        self.details.grid(row=6,column=0,sticky="ew",pady=6)
        bottom=ttk.Frame(box)
        bottom.grid(row=7,column=0,sticky="ew")
        self.remember=tk.BooleanVar()
        self.memory=ttk.Checkbutton(bottom,text="记住本作称呼，新句提示我",variable=self.remember)
        self.memory.pack(side="left")
        self.same_target=tk.BooleanVar()
        self.same=ttk.Checkbutton(bottom,text="我确认勾选项称呼同一对象",variable=self.same_target)
        self.same.pack(side="left",padx=8)
        self.commit=ttk.Button(bottom,text="确认所选",command=self.confirm,style="Save.TButton")
        self.commit.pack(side="right")
        self.one=ttk.Button(bottom,text="仅改此处",command=lambda:self.confirm(True))
        self.one.pack(side="right",padx=6)
        self.status=tk.StringVar()
        ttk.Label(box,textvariable=self.status,width=1,anchor="w",wraplength=715).grid(row=8,column=0,sticky="ew",pady=(5,0))
        self.request.trace_add("write",self.invalidate)
        self.word.trace_add("write",self.invalidate)
        self.same_target.trace_add("write",self.manual_target_changed)
        self.shot=None
        self.busy=False
        self.queue=Queue()
        self.keys=[r["id"] for r in owner.selected() if r["id"] in self.rows]
        self.install_choices()
        self.entry.focus_set()

    def readable(self,text):
        text=re.sub(r"\\[Nn]\[(\d+)\]",lambda m:self.names.get(m[1],m[0]),text or "")
        return re.sub(r"\\(?:msgev|c)\[\d+\]","",text,flags=re.I)

    def line(self,row,field="translation"):
        body=parts(row,field)[1]
        if field=="source":
            return compact(re.sub(r"\\(?:msgev|c)\[\d+\]","",body,flags=re.I))
        return compact(self.readable(body))

    def clue(self, row, word=""):
        evidence = address_evidence(row, word)
        actor = evidence.get("actor_id")
        if actor:
            name = self.names.get(actor, "")
            shown = f"角色 #{actor}" + (f"（{name}）" if name else "")
            return f"称呼对象：{shown}（原文直接呼语；本作角色编号）"
        return evidence["text"]

    def where(self,row):
        loc=row["location"]
        if str(loc.get("owner","")).startswith("common:"):
            return f"公共事件 {loc['owner'][7:]} · {loc.get('index')}"
        return place(row)

    def install_choices(self):
        self.pick.configure(values=[f"{self.where(self.rows[k])}   {self.line(self.rows[k])[:52]}"
                                   for k in self.keys])
        self.pick.set("")
        if self.keys:
            self.pick.current(0)
        self.select()

    def select(self):
        i=self.pick.current()
        self.key=self.keys[i] if i>=0 else None
        self.request.set("")
        self.word.set("")
        if not self.key:
            self.text.set("先选择游戏截图，或返回正文选中一条对白。")
            return
        row=self.rows[self.key]
        words=titles(row)
        self.token.configure(values=words)
        self.word.set(words[0] if len(words)==1 else "")
        who=self.readable(parts(row)[0])
        self.text.set((who or "无可靠署名")+"    "+self.line(row)[:110]+"\n"+
                      self.clue(row, self.word.get().strip()))
        hint=row.get("address_hint")
        if hint:
            self.word.set(hint["word"])
            self.request.set(f"把{hint['old']}改成{hint['new']}")
            if not row["translation"] or row["translation"] == row["source"]:
                self.status.set(f"这里还没有译文。本作记住的称呼是“{hint['new']}”，请先返回正文翻译此句。")
            elif hint.get("target") == "unknown":
                self.status.set("本作有一条对象未知的称呼偏好。请先核对本句对象；不会自动改写。")
            else:
                self.status.set("本作已记住这条称呼。请核对说话对象与现译，再预览。")

    def invalidate(self,*_):
        self.plan=None
        if self.key:
            row=self.rows[self.key]
            self.display("原文    "+self.line(row,"source")+"\n现译    "+self.line(row))
        else:
            self.display("")
        self.tree.delete(*self.tree.get_children())
        self.summary.set("预览后，逐条勾选确实在称呼同一人的对白。")
        self.remember.set(False)
        self.same_target.set(False)
        for widget in (self.one,self.commit,self.memory,self.same):
            widget.configure(state="disabled")
        self.status.set("确认后先保存复核记录，返回正文点“写回中文副本”才生效。")

    def browse(self):
        path=filedialog.askopenfilename(parent=self.win,title="选择游戏截图",
                                         filetypes=[("游戏截图","*.png *.jpg *.jpeg *.webp *.bmp")])
        if path:
            self.locate(path)

    def locate(self,path):
        self.keys=[]
        self.shot=None
        self.install_choices()
        self.display("")
        self.busy=True
        self.read.configure(state="disabled")
        self.status.set("正在本机识别截图…")
        def worker():
            try:
                from player_screen import locate
                result=locate(path,list(self.rows.values()))
            except Exception as err:
                result=str(err)
            self.queue.put(result)
        threading.Thread(target=worker,daemon=True).start()
        self.win.after(90,self.poll)

    def poll(self):
        try:
            result=self.queue.get_nowait()
        except Empty:
            self.win.after(90,self.poll)
            return
        self.busy=False
        self.read.configure(state="normal")
        if isinstance(result,str):
            self.status.set(result)
            return
        self.shot,hits,ranked=result
        self.keys=[item[0] for item in ranked]
        self.install_choices()
        self.status.set("已找到一处可能的对白。核对后，在“你的改法”里输入想换的称呼。"
                        if ranked else "没有足够文字定位。请换一张截图，或返回正文选中这句。")
        if len(ranked)>1:
            self.pick.set("")
            self.select()
            self.display("截图识别    "+"  ".join(h["text"] for h in hits))
            self.status.set(f"有 {len(ranked)} 处可能匹配，请从上方列表选择，不能仅凭同句确定位置。")

    def preview(self):
        self.invalidate()
        if not self.key:
            self.status.set("请先选中一条对白。")
            return
        try:
            if self.shot:
                self.shot.check_current()
            p=self.state.player_preview(self.key,self.request.get(),self.word.get().strip())
        except (ValueError,OSError) as e:
            self.status.set(str(e))
            return
        self.plan=p
        self.checked={self.key}
        for k in dict.fromkeys([self.key,*p["edits"],*p["skipped"]]):
            row=self.rows[k]
            before=self.line(row)
            after=self.line(dict(row,translation=p["edits"].get(k,"")))
            label = ("当前句" if k == self.key else p["skipped"].get(
                k, "☐ 已核实同一对象才选" if not p["can_link"] else "☐ 待确认"))
            clue=self.clue(row, p["rule"]["word"])
            self.tree.insert("","end",iid=k,values=(label,self.where(row),clue,before,after))
        self.tree.selection_set(self.key)
        self.one.configure(state="normal")
        if p["can_link"]:
            self.memory.configure(state="normal")
            self.commit.configure(state="normal")
        elif p["manual_target"] and len(p["edits"]) > 1:
            self.same.configure(state="normal")
            self.commit.configure(state="normal")
        self.update_count()
        if p["can_link"]:
            self.status.set("请逐句确认称呼对象。点击候选行第一列或按空格勾选，未勾选的保持原样。")
        elif len(p["edits"]) > 1:
            self.status.set("称呼对象尚未确认：可逐句勾选已核实同一对象的对白；勾选“我确认…”后才可记住，未来句仍只提示待确认。")
        else:
            self.status.set("仅当前句可改，未启用称呼记忆。")

    def display(self,text):
        self.details.configure(state="normal")
        self.details.delete("1.0","end")
        self.details.insert("1.0",text)
        self.details.configure(state="disabled")

    def detail(self):
        if self.plan and self.tree.selection():
            k=self.tree.selection()[0]
            row=self.rows[k]
            proposed=self.plan["edits"].get(k)
            result=self.line(dict(row,translation=proposed)) if proposed else self.plan["skipped"].get(k,"")
            clue=self.clue(row, self.plan["rule"]["word"])
            self.display("说话人    "+(self.readable(parts(row)[0]) or "待核对")+"    ·    "+place(row)+
                         "\n"+clue+
                         "\n原文    "+self.line(row,"source")+"\n现译    "+self.line(row)+"\n预览    "+result)

    def clicked(self,event):
        if self.tree.identify_column(event.x)=="#1":
            self.toggle(self.tree.identify_row(event.y))

    def toggle(self,k):
        if self.plan and k!=self.key and k in self.plan["edits"]:
            self.checked.symmetric_difference_update({k})
            self.tree.set(k,"use","☑ 一起改" if k in self.checked else "☐ 待确认")
            self.update_count()

    def update_count(self):
        self.summary.set(f"当前 1 处    另有 {len(self.plan['edits'])-1} 处可选    跳过 {len(self.plan['skipped'])} 处    已选 {len(self.checked)} 处")

    def manual_target_changed(self, *_):
        if not getattr(self, "plan", None) or not self.plan.get("manual_target"):
            return
        self.memory.configure(state="normal" if self.same_target.get() else "disabled")
        if not self.same_target.get():
            self.remember.set(False)

    def confirm(self,one=False):
        try:
            if self.shot:
                self.shot.check_current()
            count=self.state.player_confirm(self.plan,[self.key] if one else self.checked,
                                             remember=not one and self.remember.get(),
                                             same_target=not one and self.same_target.get())
        except (OSError,ValueError) as e:
            self.status.set(str(e))
            return
        self.finish(f"保存了 {count} 处称呼改译"+("，已记住本作偏好" if not one and self.remember.get() else ""))

    def revert(self):
        try:
            count=self.state.player_undo()
        except (OSError,ValueError) as e:
            self.status.set(str(e))
            return
        self.finish(f"已撤回 {count} 处及该批记忆")

    def finish(self,info):
        self.win.destroy()
        self.owner.memory_changed(info+"。请点“写回中文副本”，再重新进入游戏。")
