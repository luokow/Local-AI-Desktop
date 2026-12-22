"""The same confirmation and counterexample controls in both review windows."""
import threading
import tkinter as tk
from queue import Empty, Queue
from tkinter import messagebox, ttk


def compact(s):
    return " / ".join(str(s or "").splitlines())


def place(row):
    loc = row["location"]
    if row.get("box"):
        if "box_number" in row:
            number = row["box_number"]
            label = f"框 {number}" if number is not None else "无原框号"
            if row.get("ocr_record"):
                label += f" · 记录 {row['ocr_record']}"
            return f"{row['file']} · {label}"
        return f"{row['file']} · 第 {row['ordinal']+1} 框"
    label = " · ".join(str(x) for x in (row["file"], loc.get("owner"), loc.get("index", loc.get("field"))) if x is not None)
    if loc.get("kind") == "plugin_text":
        label += " · 插件文字 " + loc["field"]
    return label


def describe(row):
    return "    ".join(filter(None, [row.get("speaker"), row.get("action_label") or row.get("action"),
        "上文 " + compact(row["before"][-1]) if row.get("before") else "",
        "下文 " + compact(row["after"][0]) if row.get("after") else "", row.get("note")]))


def configure_style(root, c):
    root.configure(bg=c["canvas"])
    if c.get("icon"):
        root._brand = tk.PhotoImage(file=c["icon"])
        root.iconphoto(True, root._brand)
    style = ttk.Style(root)
    style.theme_use("clam")
    font = ("Microsoft YaHei UI", 10)
    style.configure(".", font=font, background=c["canvas"], foreground=c["ink"],
                    bordercolor=c["border"], focuscolor=c["accent_ink"], fieldbackground=c["surface"])
    style.configure("Treeview", rowheight=32, background=c["surface"], foreground=c["ink"])
    style.map("Treeview", background=[("selected", c["selection"])], foreground=[("selected", c["selection_text"])])
    style.configure("Treeview.Heading", padding=(6, 6), background=c["raised"], foreground=c["muted"])
    style.configure("TButton", padding=(9, 6), borderwidth=1, background=c["surface"], width=-4)
    style.configure("Save.TButton", background=c["accent"], foreground=c["accent_text"])
    style.map("TButton", background=[("disabled", c["raised"]), ("active", c["raised"])],
              foreground=[("disabled", c["muted"]), ("active", c["accent_ink"])])
    style.map("Save.TButton", background=[("disabled", c["raised"]), ("active", c["accent_ink"])],
              foreground=[("disabled", c["muted"]), ("active", c["accent_text"])])
    style.map("TCombobox", fieldbackground=[("readonly", c["surface"])], foreground=[("readonly", c["ink"])])
    style.configure("TEntry", insertcolor=c["ink"], padding=5)
    root.option_add("*TCombobox*Listbox.background", c["surface"])
    root.option_add("*TCombobox*Listbox.foreground", c["ink"])


class MemoryWindow:
    """Retrieval cannot apply changes. The only batch action is a checked allow-list."""
    def __init__(self, owner, row, mode="查看译例"):
        self.owner = owner
        self.row, self.state, self.c = row, owner.state, owner.theme
        self.win = win = tk.Toplevel(owner.root)
        win.title("本作记忆  ·  " + compact(row["source"])[:30])
        win.transient(owner.root)
        win.configure(bg=self.c["canvas"])
        win.minsize(740, 410)
        win.geometry(f"{min(1000,win.winfo_screenwidth()-80)}x{min(585,win.winfo_screenheight()-105)}")
        win.grab_set()
        win.bind("<Escape>", lambda _e: win.destroy())
        self.mode = tk.StringVar(value=mode)
        self.notice, self.detail = tk.StringVar(), tk.StringVar()
        self.entries, self.checked, self.results = {}, set(), Queue()
        self.refresh_id = 0
        body = ttk.Frame(win, padding=(18, 14))
        body.pack(fill="both", expand=True)
        body.columnconfigure(0, weight=1)
        body.rowconfigure(3, weight=1)
        tabs = ttk.Frame(body)
        tabs.grid(row=0, column=0, sticky="ew")
        for label in ("查看译例", "建议同类", "管理记忆"):
            ttk.Radiobutton(tabs, text=label, variable=self.mode, value=label,
                            command=self.refresh).pack(side="left", padx=(0,20))
        ttk.Button(tabs, text="撤回上批", command=self.undo).pack(side="right")
        self.header = ttk.Label(body, text=f"{compact(row['source'])}   →   {compact(row['translation'])}",
                                foreground=self.c["accent_ink"],font=("Microsoft YaHei UI",12,"bold"),width=1)
        self.header.grid(row=1,column=0,sticky="ew",pady=(13,4))
        ttk.Label(body,textvariable=self.notice,width=1,foreground=self.c["muted"]).grid(row=2,column=0,sticky="ew",pady=(0,10))
        area=ttk.Frame(body)
        area.grid(row=3,column=0,sticky="nsew")
        tree=self.tree=ttk.Treeview(area, columns=("choose","src","dst","who","why","where"),show="headings",selectmode="browse")
        for key, title, width in (("choose","选择",52),("src","原文",154),("dst","译文",156),("who","角色",98),
                                  ("why","判断",170),("where","位置",204)):
            tree.heading(key,text=title,anchor="w")
            tree.column(key,width=width,minwidth=48,anchor="w",stretch=key!="choose")
        sb=ttk.Scrollbar(area,orient="vertical",command=tree.yview)
        tree.configure(yscrollcommand=sb.set)
        sb.pack(side="right",fill="y")
        tree.pack(fill="both",expand=True)
        tree.bind("<<TreeviewSelect>>",self.select)
        tree.bind("<ButtonRelease-1>",self.toggle)
        tree.bind("<space>",self.toggle)
        tree.tag_configure("excluded", foreground=self.c["muted"])
        info=ttk.Label(body,textvariable=self.detail,anchor="nw",width=1,wraplength=830)
        info.grid(row=4,column=0,sticky="ew",pady=(10,4))
        info.bind("<Configure>", lambda e:info.configure(wraplength=max(200,e.width-6)))
        footer=ttk.Frame(body)
        footer.grid(row=5,column=0,sticky="ew",pady=(6,0))
        ttk.Button(footer,text="关闭",command=win.destroy).pack(side="right")
        self.confirm=ttk.Button(footer,style="Save.TButton",command=self.act)
        self.confirm.pack(side="right",padx=8)
        ttk.Label(footer,text="只在本作内使用。不会更改其他作品或聊天。", foreground=self.c["muted"]).pack(side="left")
        self.refresh()

    def refresh(self):
        self.refresh_id += 1
        token = self.refresh_id
        self.checked.clear()
        self.entries.clear()
        self.tree.delete(*self.tree.get_children())
        self.detail.set("")
        self.confirm.state(["disabled"])
        mode=self.mode.get()
        self.confirm.configure(text={"建议同类":"应用勾选项","查看译例":"填入编辑框","管理记忆":"不再推荐此例"}[mode])
        if mode=="建议同类":
            rows=self.state.similar(self.row["id"])
            count=sum(1 for r in rows if r["eligible"])
            if not self.row["locked"] or self.row["status"]=="kept":
                self.notice.set("请先在主窗口确认一处改译，再选择相似位置。")
            else:
                self.notice.set(f"可勾选 {count} 处，排除 {len(rows)-count} 处。点第一列勾选，其他位置不变。")
            self.populate(rows)
        elif mode=="管理记忆":
            rows=self.state.memory_records()
            self.notice.set(f"共 {len(rows)} 条已确认译例。取消推荐只移出记忆，保留原有改译。")
            self.populate(rows)
        else:
            self.notice.set("正在本机查找已确认的译例…")
            def search():
                try:
                    self.results.put((token, self.state.recall(self.row["id"])))
                except Exception as error:
                    self.results.put((token, str(error)))
            threading.Thread(target=search,daemon=True).start()
            self.win.after(90,lambda:self.poll(token))

    def poll(self,token):
        if self.refresh_id != token:
            return
        try:
            stamp, result=self.results.get_nowait()
        except Empty:
            self.win.after(90,lambda:self.poll(token))
            return
        if stamp!=token:
            self.win.after(70,lambda:self.poll(token))
            return
        if isinstance(result,str):
            self.notice.set(result)
            return
        engine="MemOS 离线检索" if result["engine"]=="memos" else "本地同句比对 · MemOS 未就绪"
        self.notice.set((f"{engine}    已确认 {result['count']} 条，找到 {len(result['hits'])} 个参考。不同说话人或场景请单独改译。")
                        if result["count"] else "这项任务还没有译例。在主窗口确认改译，就会记在本作里。")
        self.populate(result["hits"])

    def populate(self, rows):
        for r in rows:
            batch=self.mode.get()=="建议同类"
            eligible=self.row["locked"] and self.row["status"]!="kept" and r.get("eligible")
            check=("□" if eligible else "—") if batch else ""
            self.entries[r["id"]]=r
            self.tree.insert("","end",iid=r["id"],values=(check,compact(r["source"]),compact(r["translation"]),
                r.get("speaker") or "—", r.get("reason",r.get("note") or "已确认"), place(r)),
                tags=("excluded",) if batch and not eligible else ())
        if rows:
            self.tree.selection_set(rows[0]["id"])
            self.select()

    def select(self,_event=None):
        keys=self.tree.selection()
        if not keys or keys[0] not in self.entries:
            self.confirm.state(["disabled"])
            return
        r=self.entries[keys[0]]
        context=describe(r)
        self.detail.set(f"{compact(r['source'])}   →   {compact(r['translation'])}\n" + (context or place(r)))
        mode=self.mode.get()
        if mode=="查看译例":
            enabled=r["eligible"]
        elif mode=="建议同类":
            enabled=bool(self.checked)
        else:
            enabled=True
        self.confirm.state(["!disabled" if enabled else "disabled"])

    def toggle(self, event):
        if self.mode.get()!="建议同类" or not self.row["locked"] or self.row["status"]=="kept":
            return
        if event.keysym=="space":
            key=next(iter(self.tree.selection()),None)
        elif self.tree.identify_column(event.x)=="#1":
            key=self.tree.identify_row(event.y)
        else:
            return
        if key not in self.entries or not self.entries[key]["eligible"]:
            return
        if key in self.checked: self.checked.remove(key)
        else: self.checked.add(key)
        self.tree.set(key,"choose","☑" if key in self.checked else "□")
        self.confirm.configure(text=f"应用勾选项（{len(self.checked)}）")
        self.select()

    def act(self):
        selection=self.tree.selection()
        if not selection:return
        r=self.entries[selection[0]]
        try:
            if self.mode.get()=="管理记忆":
                self.state.forget_example(r["id"])
                self.refresh()
                return
            if self.mode.get()=="查看译例":
                if not r["eligible"]:return
                self.owner.fill_example(r["translation"])
            else:
                if not self.checked:return
                count=self.state.adopt_similar(self.row["id"], self.checked)
                self.owner.memory_changed(f"已保存 {count} 处改译。可在本作记忆中撤回上批。")
            self.win.destroy()
        except (ValueError,OSError) as error:
            messagebox.showerror("未应用",str(error),parent=self.win)

    def undo(self):
        try:
            count=self.state.undo_batch()
            self.owner.memory_changed(f"已撤回上批 {count} 处，成品需重新写回。")
            self.win.destroy()
        except (ValueError,OSError) as error:
            self.notice.set(str(error))
