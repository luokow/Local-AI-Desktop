"""The same confirmation and counterexample controls in both review windows."""
import os
import threading
from difflib import SequenceMatcher
import tkinter as tk
from queue import Empty, Queue
from tkinter import messagebox, ttk
from translation_memory import source_file


def tr(zh, en):
    return en if os.environ.get("LOCALAI_REVIEW_LANGUAGE") == "en" else zh


class ReviewFilter:
    """Keep saved actions and child-window jumps independent of the display language."""

    def __init__(self, root, labels):
        self._labels = {key: tr(key, english) for key, english in labels}
        self._keys = {label: key for key, label in self._labels.items()}
        self.values = list(self._keys)
        self.display = tk.StringVar(master=root, value=self.values[0])

    def get(self):
        value = self.display.get()
        return self._keys.get(value, value)

    def set(self, key):
        self.display.set(self._labels.get(key, key))


_EN = {
    "同形短词": "Same short form", "待翻译": "Untranslated", "译文异常": "Translation issue",
    "残留假名": "Kana remains", "数字变化": "Numbers changed", "疑似漏否定": "Possible missing negation",
    "名称等级不符": "Name level mismatch", "同系列译名不一致": "Inconsistent series name",
    "控制码变化": "Control codes changed", "序数语序待核": "Check ordinal order",
    "强调之外的正文待核": "Check text outside emphasis", "强调范围待核": "Check emphasis",
    "断行待核": "Check line breaks", "操作不符": "Action mismatch", "选项只剩括注": "Only the note remains",
    "名称疑为英文": "Possibly English", "角色名与相邻称呼待核": "Check name and form of address",
    "保留原文": "Source kept", "术语不一致": "Term mismatch", "待复核": "Needs review",
    "已锁定": "Locked", "语境初译": "Context draft", "已翻译": "Translated", "旧位置变化": "Location changed",
    "控制符异常": "Control error", "有候选": "Candidate", "保留现译": "Translation kept",
    "编辑中": "Editing", "没有返回": "No result", "原样返回": "Unchanged result",
    "译文未通过": "Translation rejected", "回复格式异常": "Invalid response",
    "角色名待核": "Name to check", "变量变化": "Variable changed",
    "本作记忆": "Work memory", "查看译例": "Examples", "建议同类": "Similar lines", "管理记忆": "Manage examples",
    "填入编辑框": "Fill editor", "应用勾选项": "Apply checked", "不再推荐此例": "Stop suggesting",
    "选择": "Pick", "原文": "Source", "译文": "Translation", "角色": "Speaker", "判断": "Assessment", "位置": "Location",
    "已确认": "Confirmed", "已保留原文": "Original kept", "已有锁定译文": "Translation locked",
    "不同原文，仅供参考": "Different source, reference only", "文字用途不同": "Different use",
    "说话人不同": "Different speaker", "操作待确认": "Action not verified", "下一步操作不同": "Different action",
    "多种语境，沿用通用译文待核": "Multiple contexts. Check the default translation.",
    "语境初译未通过检查，已沿用通用译文": "Context draft failed checks. Default translation used.",
    "同组选项不同": "Different choices", "相邻内容不同，请逐处核对": "Different context, check individually",
    "缺少相邻文字": "No surrounding text", "位置待确认": "Location not verified", "译文已一致": "Already identical",
    "同一操作与语境": "Same action and context", "说话人与近邻一致": "Same speaker and context",
    "同原文与相邻内容": "Same source and context", "本作曾确认整句，仅供参考": "All occurrences, reference only",
    "原位置未匹配，仅供参考": "Location not matched, reference only",
    "来源未核实，仅供参考": "Source not verified, reference only",
    "来源版本不同，仅供参考": "Different version, reference only",
    "文件或位置有变化或无法核实，仅供参考": "File or location changed or unavailable, reference only",
    "角色标记已变化，仅供参考": "Speaker assignment changed, reference only",
    "MemOS 相近例句，仅供参考": "MemOS fuzzy match, reference only",
    "原游戏事件已改变，请先重新提取并核对改译。":
        "The game event has changed. Extract the text again and check your edits.",
    "旧改译与当前对白的说话人、头像或分支无法核对，未写回。请核对原游戏版本或重新确认该处译文。":
        "Could not verify the speaker, portrait or branch for an earlier edit. Nothing was written. Check the game version or confirm the translation here again.",
}


def memory_text(value):
    return tr(value, _EN.get(value, value))


def _omitted(count):
    return tr(f"有 {count} 条旧改译的原文或译文无法核实，未列入译例。",
              f"Excluded {count} older edits because the original or translation could not be verified.")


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


def source_difference(current, reference):
    """Show changed spans without treating similarity as permission to apply."""
    changes = []
    for op, i, j, a, b in SequenceMatcher(None, str(current), str(reference), autojunk=False).get_opcodes():
        if op != "equal":
            here, there = str(current)[i:j] or "∅", str(reference)[a:b] or "∅"
            changes.append(tr(f"当前「{here}」／参考「{there}」", f"Current “{here}” / reference “{there}”"))
    return " · ".join(changes) if changes else tr("原文相同，仍需核对角色和场景。",
                                                 "Identical source. Check the speaker and scene.")


def _speaker(row, *, current=False, labeled=False):
    origin = row if current else row.get("origin", row)
    location = origin.get("position", row.get("location", {}))
    raw = compact(location.get("speaker"))
    if location.get("kind") == "choice" and raw:
        return tr("前句说话人 ", "Previous speaker ") + raw
    name = compact(origin.get("character_name"))
    label = compact(origin.get("character_label"))
    if label and name:
        name += f" ({label})"
    who = " / ".join(dict.fromkeys(filter(None, (raw, name))))
    if not who:
        return tr("说话人未记录", "Speaker not recorded")
    return tr("说话人 ", "Speaker ") + who if labeled else who


def _position(pos, image):
    name = source_file(pos.get("file"))
    if image:
        page, number, record = pos.get("page_number"), pos.get("box_number"), pos.get("ocr_record")
        parts = [tr(f"第 {page} 页", f"Page {page}")] if page else []
        parts.append(name or tr("图名未记录", "Image name not recorded"))
        if number is None:
            parts.append(tr("无原框号", "No box number") if "box_number" in pos else
                         tr("框号未记录", "Box number not recorded"))
        elif str(number).startswith("手"):
            parts.append(tr(f"手动框 {str(number)[1:]}", f"Manual box {str(number)[1:]}"))
        else:
            parts.append(tr(f"框 {number}", f"Box {number}"))
        if record:
            parts.append(tr(f"识别记录 {record}", f"OCR record {record}"))
        return " · ".join(parts)
    if not name:
        return tr("位置未记录", "Location not recorded")
    parts = [name, pos.get("owner"), pos.get("group"), pos.get("key"), pos.get("field")]
    for key, caption in (("eventId", tr("事件", "Event")), ("id", "ID"),
                         ("index", tr("索引", "Index")), ("choice", tr("选项索引", "Choice index"))):
        if pos.get(key) is not None:
            parts.append(f"{caption} {pos[key]}")
    return " · ".join(str(s) for s in parts if s)


def _where(row):
    origin = row.get("origin")
    if not origin:
        return _position(row if row.get("box") else row["location"], bool(row.get("box")))
    if row.get("global_example"):
        return tr("整句共用，无指定位置", "All occurrences, no single location")
    return _position(origin["position"], origin.get("image"))


def _version(origin):
    value = origin["version"]
    if not value:
        return tr("来源版本未记录", "Source version not recorded")
    if origin.get("stale"):
        return tr("来源版本 ", "Source version ") + value[:12] + tr(" · 文件或位置无法核实，请重开核对。",
                                                                  " · Cannot verify the file or location. Reopen to check.")
    if origin.get("image"):
        label = tr("原图版本 ", "Image version ") + value[:12]
        if origin["verified"]:
            status = tr("原图和框已匹配", "Image and box matched")
        elif origin.get("unlocated"):
            status = tr("原图内容相同，原框未能唯一匹配", "Same image content, no unique box match")
        elif origin.get("replacement"):
            status = tr("同名原图内容不同，现为 ", "Same name, different image now ") + origin["replacement"][:12]
        else:
            status = tr("本次未找到原图", "Original image not found in this review")
    else:
        label = tr("游戏数据版本 ", "Game data version ") + value[:12]
        current = origin["current_version"]
        status = (tr("与本次打开的数据相同", "Matches the opened data") if value == current else
                  tr("与本次打开的数据不同，现为 ", "Different from the opened data ") + current[:12])
    return label + " · " + status


def _details(query, row):
    origin = row.get("origin")
    lines = [tr("参考原文  ", "Reference  ") + compact(row["source"]) + "   →   " + compact(row["translation"]),
             tr("差异  ", "Difference  ") + source_difference(query["source"], row["source"])]
    label = tr("确认时  ", "At confirmation  ") if origin else tr("本次候选  ", "Current candidate  ")
    if origin and origin.get("inherited"):
        label = tr("沿用前  ", "Before transfer  ")
    where = _where(row)
    if origin and origin.get("box"):
        where += " · " + str(origin["box"])
    lines.append(label + where + " · " + _speaker(row, labeled=True))
    if origin:
        lines.append(_version(origin))
        if origin.get("current") and (origin.get("moved") or origin.get("voice_changed")
                                      or not origin["position"].get("file")):
            live = _position(origin["current"], origin.get("image"))
            lines.append(tr("现在  ", "Now  ") + live + " · " + _speaker(row, current=True, labeled=True))
    context = [memory_text(row.get("reason", "已确认"))]
    if row.get("action_label") or row.get("action"):
        context.append(compact(row.get("action_label") or row["action"]))
    if row.get("before"):
        context.append(tr("该处上文 ", "Preceding text here ") + compact(row["before"][-1]))
    if row.get("after"):
        if row.get("kind") in ("message", "choice"):
            context.append(tr("该处选项 ", "Choices here ") + " / ".join(compact(v) for v in row["after"]))
        else:
            context.append(tr("该处下文 ", "Following text here ") + compact(row["after"][0]))
    if row.get("note"):
        context.append(compact(row["note"]))
    lines.append(" · ".join(context))
    return "\n".join(lines)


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
        win.title(memory_text("本作记忆") + "  ·  " + compact(row["source"])[:30])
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
            ttk.Radiobutton(tabs, text=memory_text(label), variable=self.mode, value=label,
                            command=self.refresh).pack(side="left", padx=(0,20))
        ttk.Button(tabs, text=tr("撤回上批", "Undo last batch"), command=self.undo).pack(side="right")
        here = self.state._capture_origin(row) if row.get("box") else row["location"]
        title = tr("当前  ", "Current  ") + _position(here, bool(row.get("box"))) + " · " + _speaker(row, labeled=True)
        self.header = ttk.Label(body, text=f"{title}\n{compact(row['source'])}   →   {compact(row['translation'])}",
                                foreground=self.c["accent_ink"],font=("Microsoft YaHei UI",12,"bold"),width=1)
        self.header.grid(row=1,column=0,sticky="ew",pady=(13,4))
        ttk.Label(body,textvariable=self.notice,width=1,foreground=self.c["muted"]).grid(row=2,column=0,sticky="ew",pady=(0,10))
        area=ttk.Frame(body)
        area.grid(row=3,column=0,sticky="nsew")
        tree=self.tree=ttk.Treeview(area, columns=("choose","src","dst","who","why","where"),show="headings",selectmode="browse")
        for key, title, width in (("choose","选择",52),("src","原文",154),("dst","译文",156),("who","角色",98),
                                  ("why","判断",170),("where","位置",204)):
            tree.heading(key,text=memory_text(title),anchor="w")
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
        ttk.Button(footer,text=tr("关闭", "Close"),command=win.destroy).pack(side="right")
        self.confirm=ttk.Button(footer,style="Save.TButton",command=self.act)
        self.confirm.pack(side="right",padx=8)
        self.locate = None
        if row.get("box"):
            self.locate = ttk.Button(footer, text=tr("定位原框", "Show original box"), command=self.show_original)
            self.locate.pack(side="right")
        ttk.Label(footer,text=tr("只在本作内使用。不会更改其他作品或聊天。",
                                "For this work only. Other works and chats are unchanged."),
                  foreground=self.c["muted"]).pack(side="left")
        self.refresh()

    def refresh(self):
        self.refresh_id += 1
        token = self.refresh_id
        self.checked.clear()
        self.entries.clear()
        self.tree.delete(*self.tree.get_children())
        self.detail.set("")
        self.confirm.state(["disabled"])
        if self.locate:
            self.locate.state(["disabled"])
        mode=self.mode.get()
        self.confirm.configure(text=memory_text({"建议同类":"应用勾选项","查看译例":"填入编辑框","管理记忆":"不再推荐此例"}[mode]))
        if mode=="建议同类":
            rows=self.state.similar(self.row["id"])
            count=sum(1 for r in rows if r["eligible"])
            if not self.row["locked"] or self.row["status"]=="kept":
                self.notice.set(tr("请先在主窗口确认一处改译，再选择相似位置。",
                                   "Confirm an edit in the main window before choosing similar lines."))
            else:
                self.notice.set(tr(f"可勾选 {count} 处，排除 {len(rows)-count} 处。点第一列勾选，其他位置不变。",
                                   f"{count} available, {len(rows)-count} excluded. Check the first column to choose lines."))
            self.populate(rows)
        elif mode=="管理记忆":
            unverified = set()
            rows=self.state.memory_records(unverified=unverified)
            self.notice.set(tr(f"共 {len(rows)} 条已确认译例。取消推荐只移出记忆，保留原有改译。",
                               f"{len(rows)} confirmed examples. Stopping suggestions keeps the original edit."))
            if unverified:
                self.notice.set(self.notice.get() + " " + _omitted(len(unverified)))
            self.populate(rows)
        else:
            self.notice.set(tr("正在本机查找已确认的译例…", "Looking up confirmed examples locally…"))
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
            self.notice.set(tr(result, "Could not check the examples. Reopen this review."))
            return
        engine = (tr("MemOS 离线检索", "Offline MemOS search") if result["engine"] == "memos"
                  else tr("本地同句比对 · MemOS 未就绪", "Local exact matches · MemOS unavailable"))
        count, found = result["count"], len(result["hits"])
        self.notice.set(tr(f"{engine}    已确认 {count} 条，找到 {found} 个参考。不同说话人或场景请单独改译。",
                           f"{engine}    Confirmed {count} · Matches {found}. Edit different speakers or scenes separately.")
                        if count else tr("这项任务还没有译例。在主窗口确认改译，就会记在本作里。",
                                         "No examples yet. Confirm a translation in the main window to remember it here."))
        if result.get("unverified"):
            self.notice.set((self.notice.get() + " " if count else "") + _omitted(result["unverified"]))
        self.populate(result["hits"])

    def populate(self, rows):
        for r in rows:
            batch=self.mode.get()=="建议同类"
            eligible=self.row["locked"] and self.row["status"]!="kept" and r.get("eligible")
            check=("□" if eligible else "—") if batch else ""
            self.entries[r["id"]]=r
            where = _where(r)
            if r.get("origin"):
                version = r["origin"]["version"][:12] or tr("版本未记录", "Version not recorded")
                where += " · " + version
            self.tree.insert("","end",iid=r["id"],values=(check,compact(r["source"]),compact(r["translation"]),
                _speaker(r), memory_text(r.get("reason", "已确认")), where),
                tags=("excluded",) if batch and not eligible else ())
        if rows:
            self.tree.selection_set(rows[0]["id"])
            self.select()

    def select(self,_event=None):
        keys=self.tree.selection()
        self.confirm.state(["disabled"])
        if self.locate:
            self.locate.state(["disabled"])
        if not keys or keys[0] not in self.entries:
            self.detail.set("")
            return
        r=self.entries[keys[0]]
        self.detail.set(_details(self.row, r))
        mode=self.mode.get()
        if self.locate and r.get("origin", {}).get("verified"):
            try:
                self.state.check_example_inputs([r])
            except (ValueError, OSError):
                self.stale(r)
                return
            if self.owner.preview is None and not self.owner.busy:
                self.locate.state(["!disabled"])
            else:
                self.detail.set(self.detail.get() + "\n" + tr("请先处理当前预览再定位。", "Finish the preview before navigating."))
        if mode=="查看译例":
            enabled=r["eligible"]
        elif mode=="建议同类":
            enabled=bool(self.checked)
        else:
            enabled=True
        self.confirm.state(["!disabled" if enabled else "disabled"])

    def stale(self, row):
        self.confirm.state(["disabled"])
        if self.locate:
            self.locate.state(["disabled"])
        row.update(eligible=False, reason="文件或位置有变化或无法核实，仅供参考")
        row["origin"].update(verified=False, stale=True)
        values = list(self.tree.item(row["id"], "values"))
        values[4] = memory_text(row["reason"])
        self.tree.item(row["id"], values=values)
        self.detail.set(_details(self.row, row))
        self.notice.set(tr("文件或位置无法核实。请重新打开复核。", "Files or locations could not be verified. Reopen the review."))

    def same_target(self):
        # A selection or edit sent just before the modal opened may arrive late.
        owner = self.owner
        if (not owner.busy and owner.tree.selection() == (self.row["id"],)
                and owner.editor.get("1.0", "end-1c") == self.row["translation"]
                and owner.note.get() == self.row.get("note", "")
                and not owner.drafts and not getattr(owner, "note_drafts", {})):
            return True
        self.confirm.state(["disabled"])
        if self.locate:
            self.locate.state(["disabled"])
        self.notice.set(tr("主窗口选区或草稿已变化，已保留编辑。请关闭后重新查看译例。",
                           "The selection or draft changed. Your edits are safe. Reopen Work memory."))
        return False

    def show_original(self):
        key = next(iter(self.tree.selection()), None)
        row = self.entries.get(key)
        if not row or not row.get("origin", {}).get("verified") or not self.same_target():
            return
        try:
            self.owner.show_example_box(row)
        except (ValueError, OSError):
            self.stale(row)
            return
        self.win.destroy()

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
        values = list(self.tree.item(key, "values"))
        values[0] = "☑" if key in self.checked else "□"
        self.tree.item(key, values=values)
        self.confirm.configure(text=tr(f"应用勾选项（{len(self.checked)}）", f"Apply checked ({len(self.checked)})"))
        self.select()

    def act(self):
        selection=self.tree.selection()
        if not selection or not self.same_target():return
        r=self.entries[selection[0]]
        try:
            if self.mode.get()=="管理记忆":
                self.state.forget_example(r["id"])
                self.refresh()
                return
            if self.mode.get()=="查看译例":
                if not r["eligible"]:return
                self.state.check_example_fill(self.row, r)
                self.owner.fill_example(r["translation"])
            else:
                if not self.checked:return
                count=self.state.adopt_similar(self.row["id"], self.checked)
                self.owner.memory_changed(tr(f"已保存 {count} 处改译。可在本作记忆中撤回上批。",
                                             f"Saved {count} edits. Undo the batch in Work memory."))
            self.win.destroy()
        except (ValueError,OSError) as error:
            if self.mode.get() == "查看译例":
                self.stale(r)
            else:
                self.confirm.state(["disabled"])
                self.notice.set(tr("保存未完成，请重新打开复核确认结果。", "Save incomplete. Reopen the review to check the result."))
            messagebox.showerror(tr("未应用", "Not applied"), tr(str(error), self.notice.get()), parent=self.win)

    def undo(self):
        try:
            count=self.state.undo_batch()
            self.owner.memory_changed(tr(f"已撤回上批 {count} 处，成品需重新写回。",
                                         f"Undid {count} edits. Write the output again to update it."))
            self.win.destroy()
        except (ValueError,OSError) as error:
            self.notice.set(tr(str(error), "Could not undo. Check for later edits or reopen the review."))
