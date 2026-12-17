"""A cancellable issue list shared by picture and RPG Maker text review."""
from __future__ import annotations

import copy
from queue import Empty, Queue
import threading
import time
import tkinter as tk
from tkinter import ttk

from memory_window import compact
import review_quality as quality


def open_quality(owner, images=False):
    if owner.busy:
        owner.status.set("当前操作结束后再检查成品。")
        return
    previous = getattr(owner, "quality_dialog", None)
    if previous and previous.win.winfo_exists():
        previous.win.deiconify()
        previous.win.lift()
        if not previous.running and previous.revision != owner.state._revision:
            previous.start()
        return previous
    owner.quality_dialog = QualityWindow(owner, images)
    return owner.quality_dialog


class QualityWindow:
    def __init__(self, owner, images):
        self.owner, self.images = owner, images
        self.report, self.running = None, False
        self.results = Queue()
        self.stop = threading.Event()
        self.win = win = tk.Toplevel(owner.root)
        c = owner.theme
        win.transient(owner.root)
        win.title("批量质检  ·  " + owner.state.work.name)
        win.configure(bg=c["canvas"])
        win.minsize(740, 455)
        win.geometry(f"{min(1070,win.winfo_screenwidth()-75)}x{min(640,win.winfo_screenheight()-95)}")
        win.protocol("WM_DELETE_WINDOW", self.close)
        win.bind("<Escape>", lambda _: self.close())
        self.header, self.status, self.detail = (tk.StringVar() for _ in range(3))
        self.filter = tk.StringVar(value="全部")
        body = ttk.Frame(win, padding=(16, 14))
        body.pack(fill="both", expand=True)
        body.columnconfigure(0, weight=1)
        body.rowconfigure(3, weight=1)
        bar = ttk.Frame(body)
        bar.grid(row=0, column=0, sticky="ew")
        ttk.Label(bar, text="图片质检" if images else "正文质检", font=("Microsoft YaHei UI", 14, "bold")).pack(side="left")
        self.kinds = ttk.Combobox(bar, state="readonly", textvariable=self.filter, width=17, values=("全部",))
        self.kinds.pack(side="left", padx=12)
        self.kinds.bind("<<ComboboxSelected>>", self.display)
        self.reload = ttk.Button(bar, text="重新检查", command=self.start)
        self.reload.pack(side="right")
        if images:
            self.scan = ttk.Button(bar, text="全书本机找框", command=lambda: self.start(scan=True))
            self.scan.pack(side="right", padx=6)
        self.stop_button = ttk.Button(bar, text="停止", command=self.cancel)
        self.stop_button.pack(side="right", padx=3)
        ttk.Label(body, textvariable=self.header, width=1, foreground=c["muted"]).grid(
            row=1, column=0, sticky="ew", pady=(9, 7))
        self.progress = ttk.Progressbar(body, mode="determinate", length=100)
        self.progress.grid(row=2, column=0, sticky="ew", pady=(0, 8))
        table = ttk.Frame(body)
        table.grid(row=3, column=0, sticky="nsew")
        self.tree = tree = ttk.Treeview(table, columns=("level", "file", "kind", "src", "dst"),
                                         show="headings", selectmode="browse", height=5)
        for key, title, width in (("level","级别",60), ("file","页面" if images else "文件",160),
                                  ("kind","检查项",164), ("src","原文",160), ("dst","当前译文",160)):
            tree.heading(key, text=title, anchor="w")
            tree.column(key, width=width, minwidth=52, stretch=key!="level", anchor="w")
        scroll = ttk.Scrollbar(table, orient="vertical", command=tree.yview)
        tree.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right", fill="y")
        tree.pack(side="left", fill="both", expand=True)
        tree.bind("<<TreeviewSelect>>", self.select)
        tree.bind("<Double-Button-1>", self.go)
        tree.bind("<Return>", self.go)
        lower = ttk.Frame(body)
        lower.grid(row=4, column=0, sticky="ew", pady=9)
        lower.columnconfigure(0, weight=1)
        self.crop_timer = None
        self.pictures = []
        self.explanation = tk.Text(lower, height=4, width=1, padx=9, pady=7, wrap="word",
                                   fg=c["ink"], bg=c["surface"], relief="flat", font=("Microsoft YaHei UI",10),
                                   highlightthickness=1, highlightbackground=c["border"], state="disabled")
        self.explanation.grid(row=0, column=0, sticky="nsew")
        if images:
            self.pair = ttk.Frame(lower, width=238, height=100)
            self.pair.grid(row=0,column=1,sticky="nsew",padx=(8,0))
            self.pair.grid_propagate(False)
            self.pair.rowconfigure(1,weight=1)
            for i, caption in enumerate(("原图","当前成品")):
                self.pair.columnconfigure(i,weight=1,uniform="comparison")
                ttk.Label(self.pair,text=caption,foreground=c["muted"],anchor="center").grid(row=0,column=i,sticky="ew")
                picture=tk.Label(self.pair,text="—",bg=c["surface"],fg=c["muted"],borderwidth=0)
                picture.grid(row=1,column=i,sticky="nsew",padx=2)
                self.pictures.append(picture)
        footer = ttk.Frame(body)
        footer.grid(row=5, column=0, sticky="ew")
        self.jump = ttk.Button(footer, text="定位到此处", style="Save.TButton", command=self.go)
        self.jump.pack(side="right")
        ttk.Button(footer, text="关闭", command=self.close).pack(side="right", padx=6)
        ttk.Label(footer, textvariable=self.status, foreground=c["muted"], width=1).pack(side="left", fill="x", expand=True)
        self.start()

    def start(self, scan=False):
        if self.running or self.owner.busy:
            self.status.set("请等当前操作完成再检查。")
            return
        self.stop.clear()
        self.clear_pictures()
        self.report = None
        self.running = True
        self.revision = self.owner.state._revision
        self.tree.delete(*self.tree.get_children())
        self.filter.set("全部")
        self.kinds.configure(values=("全部",))
        self.stop_button.state(["!disabled"])
        self.jump.state(["disabled"])
        self.reload.state(["disabled"])
        if self.images:
            self.scan.state(["disabled"])
        self.status.set("只读检查。可以停止或回到复核窗口继续编辑。")
        self.header.set("正在用本机识字查找遗漏…" if scan else "正在核对工作记录和成品…")
        self.show_detail("检查已保存的记录和成品。编辑框中的草稿不参与，也不会被改动。")
        self.started = time.monotonic()
        self.index, self.total, self.current = 0, 0, ""
        self.progress.configure(value=0, maximum=1)
        # Keep Tk and the editor's mutable dictionaries out of the inspection loop.
        view = copy.copy(self.owner.state)
        view.state = copy.deepcopy(view.state)
        if self.images:
            view.locations, view.pages = view.locations.copy(), copy.deepcopy(view.pages)
        view.translations = view.translations.copy()

        def check():
            if self.stop.is_set():
                raise InterruptedError()

        def progress(n, total, title):
            check()
            self.results.put(("progress", (n, total, title)))

        def run():
            try:
                opts = dict(checkpoint=check, progress=progress)
                report = (quality.inspect_images(view, scan=scan, **opts) if self.images
                          else quality.inspect_game(view, **opts))
                self.results.put(("done", report))
            except InterruptedError:
                self.results.put(("stopped", "已停止，保留当前文件。"))
            except Exception as exc:
                self.results.put(("failed", str(exc)))
        threading.Thread(target=run, daemon=True).start()
        self.win.after(40, self.poll)

    def poll(self):
        try:
            while True:
                kind, data = self.results.get_nowait()
                if kind != "progress":
                    break
                self.index, self.total, self.current = data
        except Empty:
            self.progress.configure(maximum=max(1,self.total), value=self.index)
            self.header.set(f"检查中    {self.index}/{self.total}    ·    {time.monotonic()-self.started:.0f} 秒    {self.current}")
            self.win.after(110, self.poll)
            return
        self.running = False
        self.stop_button.state(["disabled"])
        self.reload.state(["!disabled"])
        if self.images:
            self.scan.state(["!disabled"])
        if kind != "done" or self.stop.is_set() or self.revision != self.owner.state._revision:
            self.header.set("未完成本次检查")
            self.show_detail(data if isinstance(data,str) else "检查已停止或编辑内容有变化，请重新检查。")
            self.status.set("成品未改动。")
            return
        self.report = data
        self.progress.configure(value=1, maximum=1)
        unit = "页" if self.images else "个文件"
        result = "处译区有变化" if self.images else "处与记录一致且格式通过"
        count_label = "个定位框" if self.images else "处记录"
        self.header.set(f"{data['pages']} {unit}    ·    {data['positions']} {count_label}    ·    {data['verified']} {result}"
                        f"    ·    {data['kept']} 处保留原文    ·    {len(data['issues'])} 项提示")
        if self.images and (c := data.get("coverage")):
            self.header.set(f"{data['pages']} 页 · 定位 {data['positions']} 框 · 译区变化 {data['verified']} 处"
                            f" · 无框 {c['no_boxes']} 页 · 缺坐标 {c['unlocated']} 处 · 找框 {c['scanned']}/{data['pages']} 页")
        extra = ["质检优先", "短字与拟声", "复杂背景", "读数不一致", "增强候选"] if self.images else []
        self.kinds.configure(values=["全部", *extra, "需处理", "待核对", "仅提示", *sorted(data["counts"])])
        self.display()

    def display(self, _event=None):
        if not self.report:
            return
        self.tree.delete(*self.tree.get_children())
        labels = {"error": "需处理", "review": "待核对", "info": "仅提示"}
        chosen = self.filter.get()
        for n, issue in enumerate(self.report["issues"]):
            level = labels[issue["level"]]
            tags = set(issue.get("tags",()))
            priority = self.images and issue.get("priority")
            if (chosen in ("全部", level, issue["kind"]) or chosen in tags
                    or chosen=="质检优先" and priority or chosen=="短字与拟声" and tags.intersection({"短字","疑似拟声"})):
                label = "优先看" if priority and issue["level"]=="review" else level
                self.tree.insert("", "end", iid=str(n), values=(label, issue["file"], issue["kind"],
                    compact(issue["source"]), compact(issue["translation"])))
        entries = self.tree.get_children()
        if entries:
            self.tree.selection_set(entries[0])
            self.tree.focus(entries[0])
        self.select()
        count = sum(bool(i.get("priority")) for i in self.report["issues"])
        scope = f"优先看 {count} 项。疑点须对照原画。" if self.images else "未覆盖插件绘字、贴图和实际游玩画面。"
        if self.images and (c := self.report.get("coverage")):
            scope = (f"优先看 {count} 项。旧图保护 {c['untracked_outputs']} 页。"
                     f"漫画定位 {c.get('comic_scanned',0)}/{self.report['pages']} 页。"
                     f"回读相符 {c.get('readback_matched',0)}/{c['readback_attempts']} 框，"
                     f"未确认 {c.get('readback_uncertain',0)+c.get('readback_missing',0)+c.get('readback_failed',0)} 框，"
                     f"疑似异常 {c.get('readback_alerts',0)} 框。")
        self.status.set(f"显示 {len(entries)} 项。{scope}")

    def selected(self):
        sel = self.tree.selection()
        return self.report["issues"][int(sel[0])] if sel and self.report else None

    def show_detail(self, text):
        self.explanation.configure(state="normal")
        self.explanation.delete("1.0", "end")
        self.explanation.insert("1.0", text)
        self.explanation.configure(state="disabled")

    def select(self, _event=None):
        if self.running:
            return
        self.clear_pictures()
        row = self.selected()
        self.jump.state(["disabled"])
        if not row:
            if self.report:
                self.show_detail("本次检查范围内没有符合筛选条件的提示。")
            return
        label = "  ·  ".join(filter(None, (row["file"], row.get("address"), row["kind"], row["detail"])))
        if row["source"]:
            label += "\n原文    " + row["source"]
        if row["translation"]:
            label += "\n译文    " + row["translation"]
        if row["actual"] is not None:
            label += "\n成品    " + row["actual"]
        self.show_detail(label)
        if self.images and row.get("box"):
            self.crop_timer = self.win.after(90,lambda: self.show_pictures(row))
        if (self.images and row["file"] in self.owner.state.pages) or row["id"]:
            self.jump.state(["!disabled"])
        self.jump.configure(text="去补框" if self.is_hint(row) else "定位到此处")

    def clear_pictures(self):
        if self.crop_timer is not None:
            self.win.after_cancel(self.crop_timer)
            self.crop_timer = None
        for label in self.pictures:
            label.configure(image="",text="—")
            label.image = None

    def show_pictures(self, row):
        from PIL import Image, ImageTk
        import translation_memory as tm
        from image_regions import valid_box
        from image_text_review import _guard
        self.crop_timer = None
        state, name = self.owner.state, row["file"]
        if self.revision!=state._revision or name not in state.pages:
            return
        page = state.pages[name]
        if not valid_box(row["box"],page["size"]):
            return
        x,y,r,b = row["box"]
        pad = min(40,max(6,min(r-x,b-y)//4))
        area = (max(0,x-pad),max(0,y-pad),min(page["size"][0],r+pad),min(page["size"][1],b+pad))
        for label,key,slot in zip(self.pictures,("path","dest"),("input","output")):
            path = page[key]
            if not path:
                continue
            try:
                _guard(state.work,path,write=key=="dest")
                if tm.file_revision(path)!=state.state["baseline"][name][slot]:
                    label.configure(text="文件已变化")
                    continue
                with Image.open(path) as im:
                    if im.size != tuple(page["size"]):
                        continue
                    crop = im.crop(area).convert("RGBA")
                ratio = min(113/crop.width,70/crop.height,3)
                crop = crop.resize((max(1,int(crop.width*ratio)),max(1,int(crop.height*ratio))),Image.Resampling.LANCZOS)
                label.image = ImageTk.PhotoImage(crop,master=self.win)
                label.configure(image=label.image,text="")
            except (OSError,ValueError,Image.DecompressionBombError):
                label.configure(text="无法对照")

    def is_hint(self, row):
        return self.images and row["kind"] in ("缺少坐标", "补检待核", "本机找到新框", "其他识字候选",
                                               "漫画字位待核", "边缘文字待核")

    def go(self, _event=None):
        row, owner = self.selected(), self.owner
        if not row or owner.busy or self.running:
            return
        if self.revision != owner.state._revision:
            self.status.set("复核记录有更新，请先重新检查。")
            return
        key = row["id"]
        if self.images:
            if row["file"] not in owner.state.pages:
                return
            owner.mode.set("全部")
            owner.page.set(row["file"])
            owner.refresh(key)
            if key and key not in owner.displayed:
                self.status.set("原位置已变化。请重新检查。")
                return
            owner.view_boxes.set(True)
            owner.paint()
        else:
            if not key:
                return
            owner.keep_draft()
            owner.search.set("")
            if owner.filter_after:
                owner.root.after_cancel(owner.filter_after)
                owner.filter_after = None
            owner.mode.set("全部")
            if key not in owner.displayed:
                self.status.set("原位置已变化。请重新检查。")
                return
            owner.tree.selection_set(key)
            owner.tree.focus(key)
            owner.tree.see(key)
            owner.select()
        self.win.withdraw()
        owner.root.lift()
        owner.status.set("质检提示  ·  " + row["kind"] + "。可再次打开“批量质检”查看列表。")
        if self.is_hint(row):
            owner.region(hint=row)

    def cancel(self):
        if self.running:
            self.stop.set()
            self.stop_button.state(["disabled"])
            self.status.set("正在停止本次检查…")

    def close(self):
        self.cancel()
        self.clear_pictures()
        self.win.destroy()
