"""RPG Maker text review, opened from the game result or its copy."""
from __future__ import annotations

import json
import os
from queue import Empty, Queue
import threading
import tkinter as tk
from tkinter import messagebox, ttk

import local_qwen
from review_quality import row_missing_terms, glossary
from memory_window import MemoryWindow, place, configure_style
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
        self.note_drafts = {}
        self.note = tk.StringVar()
        self.editing = None
        self.mode, self.search = tk.StringVar(value="全部"), tk.StringVar()
        self.status, self.info, self.count = tk.StringVar(), tk.StringVar(), tk.StringVar()
        self.terms = glossary()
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
        configure_style(root, c)
        root.minsize(790, 530)
        root.geometry(f"{min(1160, root.winfo_screenwidth()-60)}x{min(765, root.winfo_screenheight()-95)}")
        font = ("Microsoft YaHei UI", 10)
        page = ttk.Frame(root, padding=(18, 12))
        page.pack(fill="both", expand=True)
        page.columnconfigure(0, weight=1)
        page.rowconfigure(1, weight=1)
        top = ttk.Frame(page)
        top.grid(row=0, column=0, sticky="ew", pady=(0, 10))
        ttk.Label(top, text="正文复核", font=(font[0], 15, "bold")).pack(side="left")
        ttk.Label(top, textvariable=self.count, foreground=c["muted"]).pack(side="left", padx=12)
        ttk.Button(top, text="对比旧版", command=self.inherit).pack(side="right")
        modes = ["全部", "待复核", "称呼待确认", "选项动作", "同句多处", "已锁定", "保留原文", "术语不一致", "已有候选"]
        ttk.Combobox(top, width=10, textvariable=self.mode, values=modes, state="readonly").pack(side="right", padx=8)
        self.find = ttk.Entry(top, width=24, textvariable=self.search)
        self.find.pack(side="right")
        ttk.Label(top, text="查找").pack(side="right", padx=6)
        self.tree = tree = ttk.Treeview(page, columns=("source", "text", "speaker", "place", "status"),
                                        show="headings", selectmode="extended", height=5)
        for key, label, width in (("source","原文",250),("text","当前译文",250),("speaker","人物",100),
                                  ("place","位置或下一步",165),("status","状态",115)):
            tree.heading(key, text=label, anchor="w")
            tree.column(key, width=width, minwidth=74, stretch=True, anchor="w")
        tree.grid(row=1, column=0, sticky="nsew")
        scroll = ttk.Scrollbar(page, orient="vertical", command=tree.yview)
        scroll.grid(row=1, column=1, sticky="ns")
        tree.configure(yscrollcommand=scroll.set)
        details = ttk.Frame(page)
        details.grid(row=2, column=0, sticky="ew", pady=(8, 6))
        self.same_button = ttk.Button(details, text="下一处同句", command=self.next_occurrence)
        self.control_button = ttk.Button(details, text="重译控制符异常", command=self.retry_controls)
        ttk.Label(details, textvariable=self.info, width=1, foreground=c["muted"], anchor="w").pack(
            side="left", fill="x", expand=True)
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
        memory = ttk.Frame(page)
        memory.grid(row=4, column=0, sticky="ew", pady=(8,0))
        ttk.Button(memory, text="本作记忆", command=self.memory).pack(side="left")
        self.character_button = ttk.Button(memory, text="角色记忆", command=lambda: self.memory("角色记忆"))
        self.character_button.pack(side="left", padx=(5, 0))
        self.player_button = ttk.Button(memory, text="教它改称呼", command=self.player)
        self.player_button.pack(side="left", padx=(5, 0))
        ttk.Button(memory, text="建议同类", command=lambda:self.memory("建议同类")).pack(side="left",padx=5)
        self.action_button=ttk.Button(memory, text="填入动作", command=self.suggest_action)
        self.action_button.pack(side="left")
        ttk.Button(memory,text="保留现译",command=lambda:self.change("pin")).pack(side="left",padx=(5,0))
        ttk.Label(memory, text="理由（选填）",foreground=c["muted"]).pack(side="left",padx=(8,5))
        ttk.Entry(memory, textvariable=self.note,width=8).pack(side="left",fill="x",expand=True)
        local = ttk.Frame(page)
        local.grid(row=5, column=0, sticky="ew", pady=(8, 5))
        for label, command in (("只改此处", "local"), ("改同原文", "all"), ("此处留原文", "keep"),
                               ("撤回此处", "undo"), ("撤回整句", "reset"), ("解锁", "unlock")):
            ttk.Button(local, text=label, command=lambda cmd=command: self.change(cmd)).pack(side="left", padx=(0,5))
        ttk.Button(local, text="写回中文副本", style="Save.TButton",command=self.apply).pack(side="right")
        footer = ttk.Frame(page)
        footer.grid(row=6, column=0, sticky="ew")
        self.retry_button = ttk.Button(footer,text="重译所选" if engine=="local" else "云端重译所选",command=self.retry)
        self.retry_button.pack(side="left")
        ttk.Button(footer,text="采用候选",command=self.accept).pack(side="left", padx=5)
        ttk.Button(footer,text="整句留原文",command=lambda:self.change("keep_all")).pack(side="left")
        self.vision_button=ttk.Button(footer,text="截图查漏译",command=self.vision)
        self.vision_button.pack(side="left",padx=(5,0))
        self.quality_button = ttk.Button(footer, text="批量质检", command=self.inspect_quality)
        self.quality_button.pack(side="left", padx=(5, 0))
        self.advisor_button = ttk.Button(footer, text="本作词表与核译", command=self.advisor)
        self.advisor_button.pack(side="left", padx=(5,0))
        self.story_button=ttk.Button(footer,text="剧情审校",command=self.story)
        self.story_button.pack(side="left",padx=(5,0))
        ttk.Label(page, textvariable=self.status, width=1, foreground=c["muted"]).grid(row=7,column=0,sticky="ew",pady=(3,0))
        self.status.set("修改会存到复核记录。点“写回中文副本”后才会在游戏中生效。")
        self.filter_after = None
        self.mode.trace_add("write", lambda *_: self.refresh())
        self.search.trace_add("write", self.schedule_filter)
        tree.bind("<<TreeviewSelect>>", self.select)
        root.bind("<Control-f>",lambda _:self.find.focus_set())
        root.bind("<Control-s>",lambda _:self.change("local"))
        root.protocol("WM_DELETE_WINDOW", self.close)
        self.refresh()
        if os.getenv("HANHUA_PICK_SCREENSHOT") == "1":
            root.after_idle(self.vision)
        elif request := os.getenv("HANHUA_GAME_REQUEST", "").strip():
            root.after_idle(lambda:self.follow_request(request))

    def player(self):
        self.keep_draft()
        self.select()
        if self.busy or self.drafts or self.note_drafts:
            self.status.set("请先完成重译或保存正在编辑的内容。")
            return
        from player_window import PlayerWindow
        self.player_window = PlayerWindow(self)

    def advisor(self, request=""):
        from game_advisor_window import open_window
        return open_window(self,request)

    def story(self,request=""):
        from story_window import open_window
        return open_window(self,request)

    def follow_request(self,request):
        from game_assistant import classify,_story_check,wants_catalog
        action=classify(request)
        def story():
            d=self.story(request)
            if d and wants_catalog(request):d.after_close=lambda:self.advisor(request)
        if action=="inherit":
            dialog=self.inherit(os.getenv("HANHUA_PREVIOUS_WORK",""))
            if dialog and _story_check(request):
                dialog.after_close=story
        elif action=="review_story" or action=="translate" and _story_check(request):
            story()
        elif action=="rename":
            people=[r for r in self.displayed.values() if r["file"]=="Actors.json" and r["location"].get("field")=="name"]
            choices=[r for r in people if any(s and s in request for s in (r["source"],r["translation"]))]
            if len(choices)==1:
                self.tree.selection_set(choices[0]["id"])
                self.tree.see(choices[0]["id"])
                self.memory("角色记忆")
            else:
                self.search.set("Actors.json")
                self.status.set("请选中对应的人物，再点“角色记忆”。")
        elif action in ("review_catalog","translate"):
            self.advisor(request)

    def inspect_quality(self):
        from quality_window import open_quality
        return open_quality(self)

    def vision(self):
        from vision_window import open_game
        open_game(self)

    def schedule_filter(self, *_):
        if self.filter_after:
            self.root.after_cancel(self.filter_after)
        self.filter_after = self.root.after(160, self.refresh)

    def keep_draft(self):
        if self.editing:
            key, original, note = self.editing
            if self.note.get() != note:
                self.note_drafts[key] = self.note.get()
            else:
                self.note_drafts.pop(key, None)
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
        self.visible_occurrences = {}
        query, mode = self.search.get().casefold().strip(), self.mode.get()
        if mode == "待复核" and self.engine == "local":
            self.control_button.pack(side="right", padx=(6, 0))
        else:
            self.control_button.pack_forget()
        rows = self.state.rows()
        locked = set(self.state.state.get("global_locks", []))
        issues = 0
        for row in rows:
            source, text, key = row["source"], row["translation"], row["id"]
            location = row["location"]
            where = row["action_label"] or place(row)
            kept = row["status"] == "kept"
            rejected = not text and not kept and self.quality.get(source) == "control"
            mismatch = not kept and not rejected and bool(row_missing_terms(row, text, self.terms))
            pending = not kept and (row["status"] == "needs_review" or mismatch
                                    or (source in self.unmatched and not row["locked"]))
            fixed = row["locked"] or source in locked
            issues += int(pending)
            if not {"全部":True, "待复核":pending, "称呼待确认":bool(row.get("address_hint")), "已锁定":fixed,"保留原文":kept,
                    "选项动作":bool(row["action"]), "同句多处":len(self.state.locations[source])>1,
                    "术语不一致":mismatch, "已有候选":key in self.candidates}.get(mode):
                continue
            if query and query not in " ".join([source,text,row.get("speaker") or "",where,place(row),row["note"],row["file"] or ""]).casefold():
                continue
            reason = {"empty":"没有返回", "echo":"原样返回", "invalid":"译文未通过",
                      "malformed":"回复格式异常", "actor_name":"角色名待核",
                      "placeholder":"变量变化"}.get(self.quality.get(source))
            label = ("保留原文" if kept else "术语不一致" if mismatch else reason or "待复核" if pending else
                     "已锁定" if fixed else "语境初译" if row.get("contextual") else "已翻译")
            if pending and source in self.unmatched: label = "旧位置变化"
            elif rejected: label = "控制符异常"
            elif pending and not text and reason: label = reason
            elif row["warnings"] and not mismatch: label = row["warnings"][0]
            if key in self.candidates: label = "有候选"
            if row.get("pinned"): label = "保留现译"
            if key in self.drafts: label = "编辑中"
            self.tree.insert("", "end", iid=key, values=(one_line(source),one_line(text), row["speaker"] or "",where,label))
            self.displayed[key]=row
            if len(self.state.locations[source]) > 1:
                self.visible_occurrences.setdefault(source, []).append(key)
        self.count.set(f"显示 {len(self.displayed)}/{len(rows)} 处  ·  全作待复核 {issues}")
        restore = [x for x in selected if x in self.displayed] or list(self.displayed)[:1]
        if restore:
            self.tree.selection_set(restore)
            self.tree.see(restore[0])
        self.select()

    def selected(self):
        return [self.displayed[k] for k in self.tree.selection() if k in self.displayed]

    def next_occurrence(self):
        selected = self.selected()
        if len(selected) != 1:
            return
        row = selected[0]
        ids = self.visible_occurrences.get(row["source"], ())
        if len(ids) < 2 or row["id"] not in ids:
            return
        self.keep_draft()
        target = ids[(ids.index(row["id"]) + 1) % len(ids)]
        self.tree.selection_set([target])
        self.tree.see(target)
        self.select()

    def select(self, _event=None):
        self.keep_draft()
        selected = self.selected()
        self.context.configure(state="normal")
        self.context.delete("1.0","end")
        self.editor.delete("1.0","end")
        self.note.set("")
        self.action_button.state(["disabled"])
        self.info.set("未找到匹配的正文。")
        self.same_button.pack_forget()
        if selected:
            row=selected[0]
            key=row["id"]
            summary = [place(row), row["speaker"] or "无说话人", f"已选 {len(selected)} 处"]
            siblings = self.visible_occurrences.get(row["source"], ())
            occurrences = len(self.state.locations[row["source"]])
            if len(selected) == 1 and occurrences > 1:
                summary.insert(0, f"同原文 {occurrences} 处 · 当前列表 {len(siblings)} 处")
                if len(siblings) > 1:
                    self.same_button.pack(side="right", padx=(6, 0))
            if row["action"]:
                summary.extend([row["action_label"], row["action_reason"]])
                if row.get("action_term"):
                    summary.append("本作术语  " + " → ".join(row["action_term"]))
                if len(selected)==1 and not row["locked"] and row["status"]!="kept" and not row["global_locked"]:
                    self.action_button.state(["!disabled"])
            summary += row["warnings"]
            self.info.set("   ·   ".join(summary))
            if row["before"]: self.context.insert("end", "上文  " + " / ".join(map(str,row["before"])) + "\n", "near")
            self.context.insert("end",row["source"],"active")
            if row.get("object_context"):
                self.context.insert("end", "\n"+row["object_context"],"near")
            if row.get("following"): self.context.insert("end", "\n下文  " + " / ".join(map(str,row["following"])), "near")
            if row["after"]: self.context.insert("end", "\n选项  " + " / ".join(map(str,row["after"])), "near")
            if row["source"] in self.unmatched:
                self.context.insert("end", "\n旧版改译，位置待确认  " + " / ".join(self.unmatched[row["source"]]), "near")
            if len(selected) == 1 and len(siblings) > 1:
                other = self.displayed[siblings[(siblings.index(key) + 1) % len(siblings)]]
                who = other["speaker"] or place(other)
                text = one_line(self.drafts.get(other["id"], other["translation"]))
                suffix = "（编辑中）" if other["id"] in self.drafts else ""
                self.context.insert("end", f"\n另一处 · {who}{suffix}  {text[:80]}", "near")
            if key in self.candidates:
                self.context.insert("end", "\n候选  " + self.candidates[key])
                self.context.see("end")
            self.editor.insert("end", self.drafts.get(key,row["translation"]))
            self.note.set(self.note_drafts.get(key,row["note"]))
            self.editing = (key,row["translation"],row["note"])
        self.editor.edit_reset()
        self.context.configure(state="disabled")

    def memory(self, mode="查看译例"):
        selected=self.selected()
        if len(selected)!=1 or self.busy:
            self.status.set("请在重译结束后只选一处查看。")
            return
        self.keep_draft()
        self.select()
        if self.drafts or self.note_drafts:
            self.status.set("请先确认编辑中的译文和理由，再查看记忆。")
            return
        if mode == "角色记忆":
            from character_window import CharacterWindow
            self.memory_dialog = CharacterWindow(self, selected[0])
        else:
            self.memory_dialog = MemoryWindow(self,selected[0],mode)

    def fill_example(self,text):
        self.editor.delete("1.0","end")
        self.editor.insert("1.0",text)
        self.status.set("已填入编辑框。核对后点“只改此处”。")

    def memory_changed(self,message):
        self.refresh()
        self.status.set(message)

    def suggest_action(self):
        selected=self.selected()
        if len(selected)==1 and selected[0]["action"]:
            self.fill_example(selected[0]["action_label"])

    def change(self, action):
        selected=self.selected()
        if len(selected)!=1:
            self.status.set("请只选一处来编辑。")
            return
        row=selected[0]
        src, n = row["source"],row["ordinal"]
        try:
            if action in ("local","all"):
                text=self.editor.get("1.0","end-1c")
                issues=self.state.checks(row,text)
                if issues and not messagebox.askyesno("核对译文","、".join(issues)+"。确认仍要保存吗？",parent=self.root):return
                if action=="all" and len(self.state.locations[src])>1:
                    if not messagebox.askyesno("改同原文",f"本作共 {len(self.state.locations[src])} 处同原文，可能属于不同角色或操作。仍要修改共用译文吗？单独改过的位置不变。",parent=self.root):return
                self.state.set_translation(src,text,scope="location" if action=="local" else "all", location=n, note=self.note.get())
            elif action=="keep": self.state.keep_here(src,location=n)
            elif action=="pin":
                if self.editor.get("1.0","end-1c")!=row["translation"]:
                    self.status.set("请先确认编辑。保留现译会锁定已保存的译文，不作为推荐。")
                    return
                self.state.protect_here(row["id"])
            elif action=="keep_all":
                if not messagebox.askyesno("整句留原文","这句的全部位置将显示原文，包括已锁定的位置。继续吗？",parent=self.root):return
                self.state.keep(src)
            elif action=="unlock":
                if row["locked"]: self.state.unlock(src, location=n)
                else: self.state.unlock_global(src)
            elif action=="undo": self.state.revert(src,scope="location",location=n)
            elif action=="reset":
                if not messagebox.askyesno("撤回整句","撤回这句原文的全局修改和各处单独改译？",parent=self.root): return
                self.state.revert(src,scope="all")
            self.editing=None
            self.drafts.pop(row["id"],None)
            self.note_drafts.pop(row["id"],None)
            self.refresh()
            self.status.set("已保存复核记录。写回前，游戏里的文字保持不变。")
        except (OSError,ValueError) as exc: messagebox.showerror("未保存",str(exc),parent=self.root)

    def apply(self):
        self.keep_draft()
        if self.drafts or self.note_drafts:
            self.status.set("还有未确认的编辑，请先选择“只改此处”或“改同原文”。")
            self.select()
            return
        try:
            result=self.state.apply()
            self.status.set(f"已写回中文副本。全作译文覆盖 {result['changed_locations']} 处。重新进入场景即可查看。")
            self.refresh()
        except (OSError,ValueError,RuntimeError) as exc:
            messagebox.showerror("未能写回",str(exc),parent=self.root)

    def control_rows(self, rows=None):
        return [row for row in (self.displayed.values() if rows is None else rows)
                if self.quality.get(row["source"]) == "control" and not row["translation"]
                and row["source"] not in self.unmatched and row["status"] == "needs_review"
                and not (row["locked"] or row["global_locked"] or row.get("pinned"))
                and row["id"] not in self.drafts and row["id"] not in self.note_drafts
                and row["id"] not in self.candidates]

    def retry_controls(self):
        if self.busy or self.engine != "local" or self.mode.get() != "待复核":
            return
        if self.filter_after:
            self.root.after_cancel(self.filter_after)
            self.refresh()
        self.keep_draft()
        selected = self.control_rows()
        if not selected:
            self.select()
            self.status.set("当前列表没有可重译的控制符异常。已有候选、编辑或锁定的内容会跳过。")
            return
        self.tree.selection_set([row["id"] for row in selected])
        self.select()
        self._start_retry(selected, controls=True)

    def retry(self):
        selected = self.selected()
        if self.busy or not selected:
            return
        if len({row["source"] for row in selected}) != len(selected):
            self.status.set("同一句有多个位置。请一次选择其中一处，按该处上下文重译。")
            return
        if self.engine=="mt" and not messagebox.askyesno("云端重译",f"将选中的 {len(selected)} 句和任务术语交给已配置的云端翻译服务？",parent=self.root):
            return
        self._start_retry(selected, controls=False)

    def _start_retry(self, selected, *, controls):
        self.busy = True
        self.retry_button.state(["disabled"])
        self.control_button.state(["disabled"])
        self.status.set(f"正在准备模型并重译 {len(selected)} 处文字…")

        def work():
            try:
                if controls:
                    result = self.state.run_control_retry(selected)
                else:
                    locations = {r["source"]:r["ordinal"] for r in selected}
                    path = self.state.run_retry(list(locations), engine=self.engine, locations=locations)
                    values = json.loads(path.read_text(encoding="utf-8-sig"))
                    result = {r["id"]:values[r["source"]] for r in selected if values.get(r["source"])}
                self.results.put(result)
            except Exception as exc:
                self.results.put(str(exc))
        threading.Thread(target=work,daemon=True).start()
        self.root.after(120, self.poll, len(selected), controls)

    def poll(self, count, controls):
        try: result=self.results.get_nowait()
        except Empty:
            self.root.after(120, self.poll, count, controls)
            return
        self.busy=False
        self.retry_button.state(["!disabled"])
        self.control_button.state(["!disabled"])
        if isinstance(result, str):
            self.status.set("重译未完成，原有译文和质检记录已保留。")
            messagebox.showerror("未完成重译",result,parent=self.root)
            return
        if controls:
            self.keep_draft()
            eligible = {r["id"] for r in self.control_rows(self.state.rows())}
            result = {k:v for k,v in result.items() if k in eligible}
        self.candidates.update(result)
        self.refresh()
        self.status.set(f"重译 {count} 处，收到 {len(result)} 条候选，{count-len(result)} 处未更新。核对后点“采用候选”，再写回中文副本。")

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
                    or row["status"]=="kept" or row["id"] in self.drafts or row["id"] in self.note_drafts): continue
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
        if not (self.drafts or self.note_drafts) or messagebox.askyesno("关闭复核","有尚未确认的编辑，放弃这些编辑并关闭？",parent=self.root):
            self.root.destroy()

    def inherit(self,previous=""):
        if self.busy:
            self.status.set("等当前任务结束再对比旧版。")
            return
        self.keep_draft()
        if self.drafts or self.note_drafts:
            self.status.set("请先保存编辑中的文字和理由。")
            return
        from rm_version_window import open_window
        self.version_dialog=open_window(self,previous)
        return self.version_dialog
