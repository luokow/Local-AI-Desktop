"""RPG Maker text review, opened from the game result or its copy."""
from __future__ import annotations

import json
import os
from pathlib import Path
from queue import Empty, Queue
import threading
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

import local_qwen
from rm_ui_appearance import read_theme


def one_line(text):
    return "  /  ".join(str(text or "").splitlines())


class ReviewWindow:
    def __init__(self, root, state, engine):
        self.root, self.state, self.engine = root, state, engine
        self.busy = False
        self.results = Queue()
        self.displayed = {}
        self.candidates = {}
        self.drafts = {}
        self.editing = None
        self.mode, self.search = tk.StringVar(value="全部"), tk.StringVar()
        self.status, self.info, self.count = tk.StringVar(), tk.StringVar(), tk.StringVar()
        self.terms = local_qwen.glossary_terms(os.environ.get("HANHUA_GLOSSARY", ""))
        self.quality = {}
        self.unmatched = {}
        for edit in state.state.get("unmatched", {}).values():
            self.unmatched.setdefault(edit.get("source"), []).append(edit.get("translation", ""))
        report = state.work / "translation-quality.json"
        if report.is_file():
            try:
                for item in json.loads(report.read_text(encoding="utf-8-sig"))["items"]:
                    self.quality[item["source"]] = item.get("reason", "")
            except (OSError, KeyError, TypeError, ValueError):
                self.quality.clear()
        root.title("正文复核  ·  " + state.dest.name)
        self.theme = c = read_theme()
        root.configure(bg=c["canvas"])
        root.minsize(790, 530)
        root.geometry(f"{min(1160, root.winfo_screenwidth()-60)}x{min(765, root.winfo_screenheight()-95)}")
        if c.get("icon"):
            self.icon = tk.PhotoImage(file=c["icon"])
            root.iconphoto(True, self.icon)
        style = ttk.Style(root)
        style.theme_use("clam")
        font = ("Microsoft YaHei UI", 10)
        style.configure(".", font=font, background=c["canvas"], foreground=c["ink"],
                        bordercolor=c["border"], focuscolor=c["accent_ink"], fieldbackground=c["surface"])
        style.configure("Treeview", rowheight=32, background=c["surface"], foreground=c["ink"])
        style.map("Treeview", background=[("selected", c["selection"])], foreground=[("selected", c["selection_text"])])
        style.configure("Treeview.Heading", padding=(8, 6), background=c["raised"], foreground=c["muted"])
        style.configure("TButton", padding=(9, 6), borderwidth=1, background=c["surface"], width=-4)
        style.configure("Save.TButton", background=c["accent"], foreground=c["accent_text"])
        style.map("TButton", background=[("active", c["raised"])], foreground=[("active", c["accent_ink"])])
        style.map("TCombobox", fieldbackground=[("readonly", c["surface"])], foreground=[("readonly", c["ink"])])
        style.configure("TEntry", insertcolor=c["ink"], padding=5)
        root.option_add("*TCombobox*Listbox.background", c["surface"])
        root.option_add("*TCombobox*Listbox.foreground", c["ink"])
        page = ttk.Frame(root, padding=(18, 12))
        page.pack(fill="both", expand=True)
        page.columnconfigure(0, weight=1)
        page.rowconfigure(1, weight=1)
        top = ttk.Frame(page)
        top.grid(row=0, column=0, sticky="ew", pady=(0, 10))
        ttk.Label(top, text="正文复核", font=(font[0], 15, "bold")).pack(side="left")
        ttk.Label(top, textvariable=self.count, foreground=c["muted"]).pack(side="left", padx=12)
        ttk.Button(top, text="对比旧版", command=self.inherit).pack(side="right")
        modes = ["全部", "待复核", "已锁定", "保留原文", "术语不一致", "已有候选"]
        ttk.Combobox(top, width=10, textvariable=self.mode, values=modes, state="readonly").pack(side="right", padx=8)
        self.find = ttk.Entry(top, width=24, textvariable=self.search)
        self.find.pack(side="right")
        ttk.Label(top, text="查找").pack(side="right", padx=6)
        self.tree = tree = ttk.Treeview(page, columns=("source", "text", "speaker", "place", "status"),
                                        show="headings", selectmode="extended", height=5)
        for key, label, width in (("source","原文",250),("text","当前译文",250),("speaker","人物",100),
                                  ("place","位置",165),("status","状态",115)):
            tree.heading(key, text=label, anchor="w")
            tree.column(key, width=width, minwidth=74, stretch=True, anchor="w")
        tree.grid(row=1, column=0, sticky="nsew")
        scroll = ttk.Scrollbar(page, orient="vertical", command=tree.yview)
        scroll.grid(row=1, column=1, sticky="ns")
        tree.configure(yscrollcommand=scroll.set)
        ttk.Label(page, textvariable=self.info, foreground=c["muted"], anchor="w").grid(
            row=2, column=0, sticky="ew", pady=(8, 6))
        fields = ttk.Frame(page)
        fields.grid(row=3, column=0, sticky="ew")
        fields.columnconfigure((0, 1), weight=1, uniform="text")
        for i, label in enumerate(("原文与相邻对白", "编辑译文")):
            ttk.Label(fields, text=label).grid(row=0,column=i,sticky="w",pady=(0,5))
        widgets = []
        for i in range(2):
            widget = tk.Text(fields, wrap="word", undo=True, width=1, height=4, font=font,
                             padx=9,pady=6, bg=c["surface"], fg=c["ink"], insertbackground=c["ink"],
                             highlightthickness=1, highlightbackground=c["border"], highlightcolor=c["accent_ink"],
                             relief="flat",selectbackground=c["selection"],selectforeground=c["selection_text"])
            widget.grid(row=1, column=i, sticky="ew", padx=(0, 5) if i == 0 else (5, 0))
            widgets.append(widget)
        self.context, self.editor = widgets
        self.context.tag_configure("near",foreground=c["muted"])
        self.context.tag_configure("active",foreground=c["accent_ink"],font=(font[0],10,"bold"))
        local = ttk.Frame(page)
        local.grid(row=4, column=0, sticky="ew", pady=(10, 5))
        for label, command in (("只改此处", "local"), ("改同原文", "all"), ("保留原文", "keep"),
                               ("撤回此处", "undo"), ("撤回整句", "reset"), ("解锁", "unlock")):
            ttk.Button(local, text=label, command=lambda cmd=command: self.change(cmd)).pack(side="left", padx=(0,5))
        ttk.Button(local, text="写回中文副本", style="Save.TButton",command=self.apply).pack(side="right")
        footer = ttk.Frame(page)
        footer.grid(row=5, column=0, sticky="ew")
        self.retry_button = ttk.Button(footer,text="重译所选" if engine=="local" else "云端重译所选",command=self.retry)
        self.retry_button.pack(side="left")
        ttk.Button(footer,text="采用候选",command=self.accept).pack(side="left", padx=5)
        ttk.Label(footer, textvariable=self.status, foreground=c["muted"]).pack(side="left", padx=4)
        self.status.set("修改会存到复核记录。点“写回中文副本”后才会在游戏中生效。")
        self.filter_after = None
        self.mode.trace_add("write", lambda *_: self.refresh())
        self.search.trace_add("write", self.schedule_filter)
        tree.bind("<<TreeviewSelect>>", self.select)
        root.bind("<Control-f>",lambda _:self.find.focus_set())
        root.bind("<Control-s>",lambda _:self.change("local"))
        root.protocol("WM_DELETE_WINDOW", self.close)
        self.refresh()

    def schedule_filter(self, *_):
        if self.filter_after:
            self.root.after_cancel(self.filter_after)
        self.filter_after = self.root.after(160, self.refresh)

    def keep_draft(self):
        if self.editing:
            key, original = self.editing
            value = self.editor.get("1.0", "end-1c")
            if value != original:
                self.drafts[key] = value
            else:
                self.drafts.pop(key, None)
        self.editing = None

    def refresh(self):
        self.filter_after = None
        self.keep_draft()
        selected = self.tree.selection()
        self.tree.delete(*self.tree.get_children())
        self.displayed.clear()
        query, mode = self.search.get().casefold().strip(), self.mode.get()
        rows = self.state.rows()
        locked = set(self.state.state.get("global_locks", []))
        issues = 0
        for row in rows:
            source, text, key = row["source"], row["translation"], row["id"]
            location = row["location"]
            place = f"{row['file']}  {location.get('index',location.get('field',''))}"
            kept = row["status"] == "kept"
            mismatch = not kept and any(t["source"] in source and t["target"] not in text for t in self.terms)
            pending = not kept and (row["status"] == "needs_review" or mismatch
                                    or (source in self.unmatched and not row["locked"]))
            fixed = row["locked"] or source in locked
            issues += int(pending)
            if not {"全部":True, "待复核":pending, "已锁定":fixed,"保留原文":kept,
                    "术语不一致":mismatch, "已有候选":key in self.candidates}.get(mode):
                continue
            if query and query not in " ".join([source,text,row.get("speaker") or "",place]).casefold():
                continue
            reason = {"empty":"没有返回", "echo":"原样返回", "invalid":"格式异常", "placeholder":"变量变化"}.get(self.quality.get(source))
            label = ("保留原文" if kept else "术语不一致" if mismatch else reason or "待复核" if pending else
                     "已锁定" if fixed else "已翻译")
            if pending and source in self.unmatched: label = "旧位置变化"
            if key in self.candidates: label = "有候选"
            if key in self.drafts: label = "编辑中"
            self.tree.insert("", "end", iid=key, values=(one_line(source),one_line(text), row["speaker"] or "",place,label))
            self.displayed[key]=row
        self.count.set(f"{len(self.displayed)} 处  ·  待复核 {issues}")
        restore = [x for x in selected if x in self.displayed] or list(self.displayed)[:1]
        if restore:
            self.tree.selection_set(restore)
            self.tree.see(restore[0])
        self.select()

    def selected(self):
        return [self.displayed[k] for k in self.tree.selection() if k in self.displayed]

    def select(self, _event=None):
        self.keep_draft()
        selected = self.selected()
        self.context.configure(state="normal")
        self.context.delete("1.0","end")
        self.editor.delete("1.0","end")
        self.info.set("未找到匹配的正文。")
        if selected:
            row=selected[0]
            key=row["id"]
            self.info.set(f"{row['file']}   ·   {row['speaker'] or '无说话人'}   ·   已选 {len(selected)} 处")
            if row["before"]: self.context.insert("end", "上文  " + " / ".join(map(str,row["before"])) + "\n", "near")
            self.context.insert("end",row["source"],"active")
            if row["after"]: self.context.insert("end", "\n下文  " + " / ".join(map(str,row["after"])), "near")
            if row["source"] in self.unmatched:
                self.context.insert("end", "\n旧版改译，位置待确认  " + " / ".join(self.unmatched[row["source"]]), "near")
            if key in self.candidates:
                self.context.insert("end", "\n候选  " + self.candidates[key])
                self.context.see("end")
            self.editor.insert("end", self.drafts.get(key,row["translation"]))
            self.editing = (key,row["translation"])
        self.editor.edit_reset()
        self.context.configure(state="disabled")

    def change(self, action):
        selected=self.selected()
        if len(selected)!=1:
            self.status.set("请只选一处来编辑。")
            return
        row=selected[0]
        src, n = row["source"],row["ordinal"]
        try:
            if action in ("local","all"):
                self.state.set_translation(src,self.editor.get("1.0","end-1c"),
                                           scope="location" if action=="local" else "all", location=n)
            elif action=="keep": self.state.keep(src)
            elif action=="unlock":
                if row["locked"]: self.state.unlock(src, location=n)
                else: self.state.unlock_global(src)
            elif action=="undo": self.state.revert(src,scope="location",location=n)
            elif action=="reset":
                if not messagebox.askyesno("撤回整句","撤回这句原文的全局修改和各处单独改译？",parent=self.root): return
                self.state.revert(src,scope="all")
            self.editing=None
            self.drafts.pop(row["id"],None)
            self.refresh()
            self.status.set("已保存复核记录。写回前，游戏里的文字保持不变。")
        except (OSError,ValueError) as exc: messagebox.showerror("未保存",str(exc),parent=self.root)

    def apply(self):
        self.keep_draft()
        if self.drafts:
            self.status.set("还有未确认的编辑，请先选择“只改此处”或“改同原文”。")
            self.select()
            return
        try:
            result=self.state.apply()
            self.status.set(f"已写回中文副本，共 {result['changed_locations']} 处。")
            self.refresh()
        except (OSError,ValueError,RuntimeError) as exc:
            messagebox.showerror("未能写回",str(exc),parent=self.root)

    def retry(self):
        selected=self.selected()
        if self.busy or not selected: return
        locations={row["source"]:row["ordinal"] for row in selected}
        if len(locations)!=len(selected):
            self.status.set("同一句有多个位置。请一次选择其中一处，按该处上下文重译。")
            return
        if self.engine=="mt" and not messagebox.askyesno("云端重译",f"将选中的 {len(selected)} 句和任务术语交给已配置的云端翻译服务？",parent=self.root):
            return
        self.busy=True
        self.retry_button.state(["disabled"])
        self.status.set("正在准备模型并重译所选文字…")
        for row in selected: self.candidates.pop(row["id"],None)

        def work():
            try:
                path=self.state.run_retry(list(locations),engine=self.engine,locations=locations)
                values=json.loads(path.read_text(encoding="utf-8-sig"))
                self.results.put({row["id"]:values[row["source"]] for row in selected if values.get(row["source"])})
            except Exception as exc:
                self.results.put(str(exc))
        threading.Thread(target=work,daemon=True).start()
        self.root.after(120,self.poll)

    def poll(self):
        try: result=self.results.get_nowait()
        except Empty:
            self.root.after(120,self.poll)
            return
        self.busy=False
        self.retry_button.state(["!disabled"])
        if isinstance(result, str):
            self.status.set("重译未完成，原有译文已保留。")
            messagebox.showerror("未完成重译",result,parent=self.root)
            return
        self.candidates.update(result)
        self.refresh()
        self.status.set(f"收到 {len(result)} 条候选。在左侧核对后采用，仅影响选中位置。")

    def accept(self):
        self.keep_draft()
        selected=[r for r in self.selected() if r["id"] in self.candidates]
        if not selected:
            self.status.set("请先选择有候选译文的行。")
            return
        try:
            count=0
            for row in selected:
                if (row["locked"] or row["source"] in self.state.state.get("global_locks",[])
                    or row["source"] in self.state.state["kept"] or row["id"] in self.drafts): continue
                self.state.set_translation(row["source"],self.candidates[row["id"]],scope="location",location=row["ordinal"])
                self.candidates.pop(row["id"])
                count+=1
            self.refresh()
            self.status.set(f"采用 {count} 处。已锁定、保留原文或编辑中的文字不会被覆盖。")
        except (OSError,ValueError) as exc: messagebox.showerror("未采用",str(exc),parent=self.root)

    def close(self):
        self.keep_draft()
        if self.busy:
            self.status.set("请等本轮重译结束再关闭。")
            return
        if not self.drafts or messagebox.askyesno("关闭复核","有尚未确认的编辑，放弃这些编辑并关闭？",parent=self.root):
            self.root.destroy()

    def inherit(self):
        old=filedialog.askdirectory(parent=self.root, initialdir=str(self.state.dest.parent),
                                    title="选择上一版的中文副本，或对应的工作目录")
        if not old: return
        path=Path(old)
        if not (path/"locations.json").is_file():
            path=self.state.work.parent / path.name
        if path.resolve()==self.state.work.resolve() or not (path/"locations.json").is_file():
            messagebox.showinfo("对比旧版","请选择另一份有原文位置记录的中文副本。",parent=self.root)
            return
        try:
            groups=self.state.inheritance_candidates(path)
            old_text=json.loads((path/"ManualTransFile.json").read_text(encoding="utf-8-sig"))
        except (ValueError,OSError) as exc:
            messagebox.showerror("无法比较",str(exc),parent=self.root)
            return
        win=tk.Toplevel(self.root)
        win.title("对比旧版  ·  " + path.name)
        win.transient(self.root)
        win.geometry("840x480")
        win.configure(bg=self.theme["canvas"])
        body=ttk.Frame(win,padding=16)
        body.pack(fill="both",expand=True)
        categories={"safe":"可沿用","review":"需复核","new":"本版新增","removed":"旧版独有","protected":"已保护"}
        summary="     ".join(f"{label} {len(groups.get(group,[]))}" for group,label in categories.items())
        ttk.Label(body,text=summary).pack(anchor="w",pady=(0,10))
        footer=ttk.Frame(body)
        footer.pack(side="bottom",fill="x",pady=(12,0))
        tree=ttk.Treeview(body,columns=("state","source","old","new"),show="headings",selectmode="extended")
        for key,title,width in (("state","判断",95),("source","原文",230),("old","旧版译文",210),("new","当前译文",210)):
            tree.heading(key,text=title)
            tree.column(key,width=width)
        bar=ttk.Scrollbar(body,orient="vertical",command=tree.yview)
        tree.configure(yscrollcommand=bar.set)
        bar.pack(side="right",fill="y")
        tree.pack(fill="both",expand=True)
        safe={}
        for group,label in categories.items():
            for s in groups.get(group,[]):
                item=tree.insert("","end",values=(label,one_line(s),one_line(old_text.get(s)),one_line(self.state.translations.get(s))))
                if group=="safe": safe[item]=s

        def confirm():
            selected=[safe[i] for i in tree.selection() if i in safe]
            if not selected:
                messagebox.showinfo("沿用译文","请先选择标为“可沿用”的条目。",parent=win)
                return
            try:
                self.state.accept_inheritance(path,selected)
            except (OSError, ValueError) as exc:
                messagebox.showerror("未沿用",str(exc),parent=win)
                return
            self.status.set(f"已沿用 {len(selected)} 句旧译文。请复核后写回副本。")
            self.refresh()
            win.destroy()

        ttk.Label(footer,text="只沿用原文、位置和语境都匹配的旧译文。").pack(side="left")
        ttk.Button(footer,text="沿用所选",style="Save.TButton",command=confirm).pack(side="right")
        ttk.Button(footer,text="选中所有可沿用项",command=lambda:tree.selection_set(list(safe))).pack(side="right",padx=6)
        win.grab_set()
