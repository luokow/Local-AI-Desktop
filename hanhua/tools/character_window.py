"""A common, local cast editor for RPG Maker text and illustrated pages."""
import tkinter as tk
from tkinter import messagebox, ttk

import character_memory as cm
from memory_window import compact, describe, place


def address(row):
    loc = row["location"]
    if row["kind"] == "db":
        part = {"name": "姓名", "nickname": "昵称", "profile": "简介"}.get(loc.get("field"), "角色表")
        return f"角色 {loc.get('id')} · {part}"
    owner = loc.get("owner", "")
    if owner.startswith("event:"):
        file = row["file"].removesuffix(".json").removeprefix("Map").lstrip("0")
        kind = {"speaker": "姓名", "choice": "选项", "actor_field": "角色资料"}.get(row["kind"], "对白")
        return f"地图 {file} · {owner.split(':')[1]} · {kind}"
    return place(row)


class CharacterWindow:
    def __init__(self, owner, row):
        self.owner, self.state, self.row = owner, owner.state, row
        self.book = cm.Book(self.state)
        self.checked, self.entries = set(), {}
        self.saved_ids = list(self.book.people)
        self.draft = None
        c = owner.theme
        self.win = win = tk.Toplevel(owner.root)
        win.title("角色记忆  ·  " + (self.state.work.name if self.book.images else self.state.dest.name))
        win.transient(owner.root)
        win.configure(bg=c["canvas"])
        win.minsize(780, 520)
        win.geometry(f"{min(1120, win.winfo_screenwidth()-60)}x{min(711, win.winfo_screenheight()-92)}")
        win.grab_set()
        win.protocol("WM_DELETE_WINDOW", self.close)
        win.bind("<Escape>", lambda _: self.close())
        self.info, self.detail, self.focus_label = tk.StringVar(), tk.StringVar(), tk.StringVar()
        self.fields = {k: tk.StringVar() for k in ("source", "target", "previous", "label", "style")}
        self.auto = tk.BooleanVar()
        frame = ttk.Frame(win, padding=(16, 12))
        frame.pack(fill="both", expand=True)
        frame.columnconfigure(0, weight=1)
        frame.rowconfigure(2, weight=1)
        header = ttk.Frame(frame)
        header.grid(row=0, column=0, sticky="ew")
        ttk.Label(header, text="角色记忆", font=("Microsoft YaHei UI", 15, "bold")).pack(side="left", padx=(0, 12))
        labels = [f"{p['source']}  →  {p['target']}" + ("  ·  " + p["label"] if p["label"] else "")
                  for p in self.book.people.values()]
        self.selector = ttk.Combobox(header, state="readonly", width=23, values=["＋ 新角色"] + labels)
        self.selector.pack(side="left", expand=True, fill="x")
        self.selector.bind("<<ComboboxSelected>>", self.pick)
        self.delete = ttk.Button(header, text="移除档案", command=self.remove)
        self.delete.pack(side="left", padx=6)
        self.restore = ttk.Button(header, text="撤回角色操作", command=self.undo)
        self.restore.pack(side="left")
        if not self.state.state.get("last_character"):
            self.restore.state(["disabled"])
        ttk.Label(frame, textvariable=self.focus_label, width=1, foreground=c["muted"]).grid(
            row=1, column=0, sticky="ew", pady=(6, 8))
        content = ttk.Frame(frame)
        content.grid(row=2, column=0, sticky="nsew")
        content.columnconfigure(1, weight=1)
        content.rowconfigure(0, weight=1)
        form = ttk.Frame(content)
        form.grid(row=0, column=0, sticky="nsew", padx=(0, 14))
        form.columnconfigure(1, weight=1)
        for i, (key, title) in enumerate(zip(self.fields, ("原名", "中文名", "原有译名", "身份 / 阶段", "说话习惯"))):
            ttk.Label(form, text=title).grid(row=i, column=0, sticky="w", padx=(0, 6), pady=3)
            if key == "source":
                self.source = widget = ttk.Combobox(form, textvariable=self.fields[key], width=15,
                                                     values=self.book.candidates())
                widget.bind("<<ComboboxSelected>>", self.suggest_previous)
            else:
                widget = ttk.Entry(form, textvariable=self.fields[key], width=15)
            widget.grid(row=i, column=1, sticky="ew", pady=3)
        ttk.Label(form, text="称呼与自称，每行一条").grid(row=5, column=0, columnspan=2, sticky="w", pady=(7, 0))
        ttk.Label(form, text="本人说  私=本小姐|我\n别名    @あーちゃん=小葵", foreground=c["muted"]).grid(
            row=6, column=0, columnspan=2, sticky="w")
        self.rules = tk.Text(form, width=24, height=3, font=("Microsoft YaHei UI", 10),
                             background=c["surface"], foreground=c["ink"], insertbackground=c["ink"],
                             highlightbackground=c["border"], highlightthickness=1, relief="flat", undo=True)
        self.rules.grid(row=7, column=0, columnspan=2, sticky="nsew", pady=(4, 6))
        form.rowconfigure(7, weight=1)
        ttk.Label(form, text="@ 别名需在右侧逐处标记。\n竖线后填旧译，可省略。", foreground=c["muted"]).grid(row=8, column=0, columnspan=2, sticky="w")
        ttk.Checkbutton(form, text="本作同名按此人建议和新译", variable=self.auto).grid(
            row=9, column=0, columnspan=2, sticky="w", pady=5)
        self.preview_button = ttk.Button(form, text="查看建议", command=self.preview)
        self.preview_button.grid(row=10, column=0, columnspan=2, sticky="ew")
        panel = ttk.Frame(content)
        panel.grid(row=0, column=1, sticky="nsew")
        panel.columnconfigure(0, weight=1)
        panel.rowconfigure(1, weight=1)
        tools = ttk.Frame(panel)
        tools.grid(row=0, column=0, sticky="ew", pady=(0, 6))
        self.mark = {}
        for label, kind in (("此人在说话", "voice"), ("提到此人", "mention"), ("解除标记", "clear")):
            self.mark[kind] = ttk.Button(tools, text=label, command=lambda k=kind: self.bind_row(k))
            self.mark[kind].pack(side="left", padx=(0, 4))
        self.all = ttk.Button(tools, text="勾选可改项", command=self.toggle_all)
        self.all.pack(side="right")
        self.tree = tree = ttk.Treeview(panel, columns=("check", "where", "current", "next", "why"),
                                        show="headings", selectmode="browse", height=5)
        for col, label, size, minimum in [("check", "改译", 48, 46), ("where", "位置", 130, 70),
                                           ("current", "现译", 156, 66), ("next", "建议", 156, 66),
                                           ("why", "核对依据", 126, 84)]:
            tree.heading(col, text=label)
            tree.column(col, width=size, minwidth=minimum, stretch=col != "check",
                        anchor="center" if col == "check" else "w")
        tree.grid(row=1, column=0, sticky="nsew")
        scroll = ttk.Scrollbar(panel, command=tree.yview)
        tree.configure(yscrollcommand=scroll.set)
        scroll.grid(row=1, column=1, sticky="ns")
        tree.bind("<<TreeviewSelect>>", self.select)
        tree.bind("<ButtonRelease-1>", self.toggle)
        tree.bind("<space>", self.toggle)
        tree.tag_configure("muted", foreground=c["muted"])
        self.description = tk.Text(panel, width=1, height=5, wrap="word", state="disabled", relief="flat",
                                   padx=9, pady=6, background=c["surface"], foreground=c["ink"],
                                   font=("Microsoft YaHei UI", 10))
        self.description.grid(row=2, column=0, columnspan=2, sticky="ew", pady=(8, 0))
        footer = ttk.Frame(frame)
        footer.grid(row=3, column=0, sticky="ew", pady=(10, 0))
        self.confirm = ttk.Button(footer, text="保存角色", style="Save.TButton", command=self.save)
        self.confirm.pack(side="right")
        ttk.Button(footer, text="取消", command=self.close).pack(side="right", padx=6)
        status = ttk.Label(footer, textvariable=self.info, width=1, wraplength=440, foreground=c["muted"])
        status.pack(side="left", fill="x", expand=True)
        status.bind("<Configure>", lambda e: status.configure(wraplength=max(140, e.width-4)))
        for var in (*self.fields.values(), self.auto):
            var.trace_add("write", self.changed)
        self.rules.bind("<<Modified>>", self.rules_changed)
        who = self.suggest_name()
        existing = [i for i, p in enumerate(self.book.people.values(), 1)
                    if p["id"] in self.book.by_name.get(who, ())]
        active = row.get("character_id")
        self.index = self.saved_ids.index(active)+1 if active in self.saved_ids else existing[0] if len(existing)==1 else 0
        self.selector.current(self.index)
        self.load()

    def suggest_name(self):
        row = self.row
        if cm._actor(row) or row["kind"] == "speaker":
            return row["source"]
        if cm._caption(row):
            return cm._caption(row)
        names = [k for k in self.book.candidates() if cm._contains(row["source"], k)]
        return names[0] if len(names) == 1 else ""

    def suggest_previous(self, _event=None):
        src = self.fields["source"].get()
        values = {r["translation"] for r in self.book.rows.values()
                  if r["source"] == src and (cm._actor(r) or r["kind"] == "speaker" or r["kind"] == "bubble")
                  and r["translation"] and r["translation"] != src}
        self.fields["previous"].set(next(iter(values)) if len(values) == 1 else "")

    def load(self):
        self.loading = True
        self.focus_label.set("当前所选    " + address(self.row) + "    " + compact(self.row["source"])[:120])
        self.draft = self.book.people[self.saved_ids[self.index-1]].copy() if self.index else None
        for k, var in self.fields.items():
            var.set(self.draft[k] if self.draft else self.suggest_name() if k == "source" else "")
        self.source.configure(state="disabled" if self.index else "normal")
        self.delete.state(["!disabled" if self.index else "disabled"])
        if not self.index:
            self.suggest_previous()
        self.auto.set(self.draft["auto"] if self.index else False)
        self.rules.delete("1.0", "end")
        self.rules.insert("1.0", self.draft["forms"] if self.index else "")
        self.rules.edit_modified(False)
        self.loading, self.dirty = False, False
        self.reset()
        if self.draft:
            self.preview()
        else:
            self.info.set("请确认原名和中文名。漫画可从当前气泡标记说话人。只有勾选的位置会改译。")
            self.populate([])

    def reset(self):
        self.checked.clear()
        self.entries.clear()
        self.tree.delete(*self.tree.get_children())
        self.confirm.state(["disabled"])
        self.all.state(["disabled"])
        self.detail_text("")
        self.plan = None

    def changed(self, *_):
        if getattr(self, "loading", True):
            return
        self.dirty = True
        if self.plan:
            self.reset()
            self.populate([])
        self.info.set("点「查看建议」核对位置，再保存。只在本作本机使用。")

    def rules_changed(self, _event):
        if self.rules.edit_modified():
            self.rules.edit_modified(False)
            self.changed()

    def read(self):
        settings = {k: v.get() for k, v in self.fields.items()}
        links = {k: self.draft[k] for k in ("id", "voices", "mentions")} if self.draft else {}
        return cm.profile(**settings, **links, forms=self.rules.get("1.0", "end-1c"), auto=self.auto.get())

    def preview(self, key=None):
        try:
            p = self.read()
            self.reset()
            self.draft = self.plan = p
            self.populate(self.book.preview(p), key)
            self.confirm.state(["!disabled"])
            self.summary()
        except (ValueError, OSError) as exc:
            self.info.set(str(exc))

    def populate(self, rows, key=None):
        key = key or self.row["id"]
        if self.row["id"] in self.book.rows and not any(r["id"] == self.row["id"] for r in rows):
            rows.insert(0, dict(self.row, eligible=False, reason="当前所选", proposal=""))
        for r in sorted(rows, key=lambda r: (r["id"] != key, not r["eligible"])):
            k = r["id"]
            self.entries[k] = r
            self.tree.insert("", "end", iid=k, tags=() if r["eligible"] else ("muted",),
                             values=("□" if r["eligible"] else "—", address(r), compact(r["translation"]),
                                     compact(r["proposal"]), r["reason"]))
        if self.entries:
            self.tree.selection_set(key if key in self.entries else next(iter(self.entries)))
            self.select()

    def detail_text(self, value):
        self.description.configure(state="normal")
        self.description.delete("1.0", "end")
        self.description.insert("1.0", value)
        self.description.configure(state="disabled")

    def select(self, _event=None):
        sel = self.tree.selection()
        if not sel or sel[0] not in self.entries:
            return
        r = self.entries[sel[0]]
        identity = r.get("identity", "")
        missing = "、".join(f"{t[0]} → {t[1]}" for t in r.get("missing", ()))
        self.detail_text("\n".join(filter(None, ["    ".join(dict.fromkeys(filter(None, [address(r), place(r), identity, r["reason"]]))),
            "原文  " + compact(r["source"]), "现译  " + compact(r["translation"]),
            "建议  " + compact(r["proposal"]) if r["proposal"] else missing, describe(r)])))

    def bind_row(self, how):
        sel = self.tree.selection()
        if not sel:
            self.info.set("请在列表中选一处。")
            return
        try:
            self.draft = self.book.link(self.read(), sel[0], how)
            self.dirty = True
            self.preview(sel[0])
        except (ValueError, OSError) as exc:
            self.info.set(str(exc))

    def summary(self):
        count = sum(r["eligible"] for r in self.entries.values())
        self.all.state(["!disabled" if count else "disabled"])
        self.all.configure(text="清空勾选" if self.checked else "勾选可改项")
        self.confirm.configure(text=f"保存并改译 {len(self.checked)} 处" if self.checked else "保存角色")
        scope = "本作新译也会参考。" if self.book._certain(self.plan) else "只参考已标记位置。"
        if self.plan["auto"] and not self.book._certain(self.plan):
            scope = "有重名或不同头像，请逐处指认。"
        if not self.plan["auto"] and not (self.plan["voices"] or self.plan["mentions"]):
            scope = "还未关联。可标记位置，或勾选本作同名。"
        self.info.set(f"{scope}可改 {count} 处。保存后仍需" + ("预览并写入各页。" if self.book.images else "写回中文副本。"))

    def toggle(self, event):
        if not self.plan:
            return
        if event.keysym == "space":
            sel = self.tree.selection()
            key = sel[0] if sel else None
        elif self.tree.identify_column(event.x) == "#1":
            key = self.tree.identify_row(event.y)
        else:
            return
        if key and self.entries[key]["eligible"]:
            self.checked.symmetric_difference_update([key])
            self.tree.set(key, "check", "☑" if key in self.checked else "□")
            self.summary()
        return "break"

    def toggle_all(self):
        self.checked = set() if self.checked else {k for k, r in self.entries.items() if r["eligible"]}
        for k, r in self.entries.items():
            if r["eligible"]:
                self.tree.set(k, "check", "☑" if k in self.checked else "□")
        self.summary()

    def finish(self, message):
        self.win.destroy()
        if hasattr(self.owner, "candidates"):
            self.owner.candidates.clear()
        self.owner.memory_changed(message)

    def save(self):
        try:
            if not self.plan or self.read() != self.plan:
                self.preview()
                return
            n = self.book.save(self.plan, self.checked)
            step = "请预览并写入改过的页面。" if self.book.images else "请写回中文副本。"
            linked = self.plan["voices"] or self.plan["mentions"] or self.book._certain(self.plan)
            self.finish(f"已保存角色，改译 {n} 处。" + (step if n else
                        "可在本地重译时参考。" if linked else "尚未关联位置，请在角色记忆里指认。"))
        except (ValueError, OSError) as exc:
            self.info.set(str(exc))

    def undo(self):
        try:
            n = self.book.undo()
            self.finish(f"已撤回上次角色操作，恢复 {n} 处。请重新" +
                        ("预览并写入相关页。" if self.book.images else "写回中文副本。"))
        except (ValueError, OSError) as exc:
            self.info.set(str(exc))

    def remove(self):
        if self.index and messagebox.askyesno("移除角色", "不再使用这份档案。已确认的译文仍然保留。",
                                               parent=self.win):
            try:
                self.book.remove(self.saved_ids[self.index-1])
                self.finish("已移除角色，保留已确认的译文。")
            except (ValueError, OSError) as exc:
                self.info.set(str(exc))

    def discard(self):
        return not (self.dirty or self.checked) or messagebox.askyesno(
            "尚未保存", "放弃这次未保存的角色设置与勾选？", parent=self.win)

    def pick(self, _event=None):
        if not self.discard():
            self.selector.current(self.index)
            return
        self.index = self.selector.current()
        self.load()

    def close(self):
        if self.discard():
            self.win.destroy()
