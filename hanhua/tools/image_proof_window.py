"""ImageReview child, rendered by the existing native ReviewSession on Windows."""
import os
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from image_proof import apply_sheet, export_sheet, preview_sheet, tr, undo_sheet
from memory_window import compact


class ProofWindow:
    def __init__(self, owner):
        self.owner, self.review = owner, owner.state
        self.page = owner.page.get()
        row = owner.editing
        self.bubble = row["id"] if row and row["kind"] == "bubble" else None
        win = self.win = tk.Toplevel(owner.root)
        win.title(tr("校对表", "Proof sheets") + "  ·  " + self.review.work.name)
        win.geometry("900x700")
        win.transient(owner.root)
        win.grab_set()
        win.protocol("WM_DELETE_WINDOW", win.destroy)
        win.bind("<Escape>", lambda _: win.destroy())
        body = ttk.Frame(win, padding=14)
        body.pack(fill="both", expand=True)
        self.path, self.status = tk.StringVar(), tk.StringVar()
        focus = self.page or tr("未选页面", "No page")
        if self.bubble:
            focus += f' · #{row["box_number"] or "—"}'
        ttk.Label(body, text=tr("当前位置  ", "Current selection  ") + focus, wraplength=820).pack(fill="x")
        ttk.Label(body, text=tr("只导出所选范围内有位置的原文和现译。请校对人只改「校对译文」列，保留 CSV UTF-8 格式。",
                                "Only located text in the chosen range is exported. Edit only Suggestion and save as CSV UTF-8."),
                  wraplength=820).pack(fill="x")
        bar = ttk.Frame(body)
        bar.pack(fill="x", pady=6)
        for label, scope, enabled in (
            (tr("导出此框", "Export bubble"), {"bubble": self.bubble}, self.bubble),
            (tr("导出本页", "Export page"), {"page": self.page}, self.page),
            (tr("导出全作", "Export all pages"), {}, True),
        ):
            ttk.Button(bar, text=label, command=lambda args=scope: self.export(args),
                       state="normal" if enabled else "disabled").pack(side="left", padx=3)
        ttk.Button(bar, text=tr("打开目录", "Open folder"), command=self.open_folder).pack(side="left", padx=3)
        ttk.Label(body, text=tr("校对表路径", "CSV path")).pack(anchor="w")
        self.entry = ttk.Entry(body, textvariable=self.path)
        self.entry.pack(fill="x")
        files = ttk.Frame(body)
        files.pack(fill="x", pady=4)
        ttk.Button(files, text=tr("选择 CSV", "Choose CSV"), command=self.choose).pack(side="left")
        ttk.Button(files, text=tr("比较改动", "Compare"), command=self.compare).pack(side="left", padx=4)
        self.summary = tk.StringVar()
        ttk.Label(body, textvariable=self.summary, wraplength=820).pack(fill="x")
        pane = ttk.Frame(body)
        pane.pack(fill="both", expand=True, pady=4)
        columns = [
            ("check", tr("选", "Pick"), 50), ("place", tr("页和框", "Page / box"), 118),
            ("old", tr("本地现译", "Current"), 175), ("new", tr("校对建议", "Suggestion"), 175),
            ("reason", tr("状态", "Status"), 180)
        ]
        tree = self.tree = ttk.Treeview(pane, columns=[k for k, _, _ in columns], show="headings",
                                        height=6, selectmode="browse")
        for key, name, width in columns:
            tree.heading(key, text=name, anchor="w")
            tree.column(key, width=width, minwidth=36)
        scroll = ttk.Scrollbar(pane, orient="vertical", command=tree.yview)
        scroll.pack(side="right", fill="y")
        tree.configure(yscrollcommand=scroll.set)
        tree.pack(fill="both", expand=True)
        tree.bind("<<TreeviewSelect>>", self.select)
        tree.bind("<space>", self.toggle)
        tree.bind("<ButtonRelease-1>", self.check_column)
        choices = ttk.Frame(body)
        choices.pack(fill="x", pady=4)
        self.pick = ttk.Button(choices, text=tr("勾选此行", "Pick row"), command=self.toggle)
        self.all = ttk.Button(choices, text=tr("全选可用", "Pick eligible"), command=lambda: self.mark_all(True))
        self.clear = ttk.Button(choices, text=tr("清空勾选", "Clear picks"), command=lambda: self.mark_all(False))
        self.locate = ttk.Button(choices, text=tr("定位此框", "Show bubble"), command=self.focus_current)
        for button in (self.pick, self.all, self.clear, self.locate):
            button.pack(side="left", padx=3)
        self.details = tk.Text(body, height=5, wrap="word", state="disabled")
        self.details.pack(fill="x")
        ttk.Label(body, textvariable=self.status, wraplength=820).pack(fill="x", pady=4)
        actions = ttk.Frame(body)
        actions.pack(fill="x")
        self.apply = ttk.Button(actions, text=tr("采用勾选项", "Accept picked"), style="Save.TButton", command=self.accept)
        self.apply.pack(side="right", padx=4)
        ttk.Button(actions, text=tr("返回图片复核", "Back to review"), command=win.destroy).pack(side="right")
        ttk.Button(actions, text=tr("撤回上批校对", "Undo last batch"), command=self.undo,
                   state="normal" if self.review.state.get("last_proof") else "disabled").pack(side="left")
        self.path.trace_add("write", self.reset)
        self.reset()

    def export(self, scope):
        try:
            path, count = export_sheet(self.review, **scope)
            self.path.set(str(path))
            self.status.set(tr(f"已导出 {count} 处。仅分享这份 CSV，原图和译图未改动。",
                               f"Exported {count} bubbles. Share only this CSV. Images are unchanged."))
        except (OSError, ValueError) as exc:
            self.error(exc)

    def open_folder(self):
        from image_text_review import _guard
        try:
            folder = _guard(self.review.work, self.review.work / "校对表")
            if not folder.is_dir():
                raise ValueError(tr("请先导出一份校对表。", "Export a sheet first."))
            os.startfile(folder)
        except (OSError, ValueError) as exc:
            self.error(exc)

    def error(self, exc):
        fallback = tr("操作未完成，请核对文件和权限，必要时重开复核。", "Check the file and permissions or reopen the review.")
        message = str(exc)
        if isinstance(exc, (OSError, UnicodeError)) or (tr(False, True) and not message.isascii()):
            message = fallback
        self.status.set(message)

    def reset(self, *_):
        self.sheet = None
        self.items = {}
        self.picked = set()
        self.tree.delete(*self.tree.get_children())
        self.summary.set("")
        self.status.set(tr("选择返回的 CSV 或粘贴路径，再比较改动。", "Choose a returned CSV or paste its path, then compare."))
        self.select()
        self.update_counts()

    def choose(self):
        path = filedialog.askopenfilename(parent=self.win, title=tr("选择校对表", "Choose a proof sheet"),
                                          filetypes=[("CSV", "*.csv")])
        if path:
            self.path.set(path)
            self.compare()

    def compare(self):
        self.reset()
        try:
            self.sheet = preview_sheet(self.review, self.path.get().strip().strip('"'))
        except (ValueError, OSError) as exc:
            self.error(exc)
            return
        for index, change in enumerate(self.sheet.changes):
            iid = f"proof-{index}"
            self.items[iid] = change
            self.tree.insert("", "end", iid=iid, values=self.cells(change))
        self.update_counts()
        if self.items:
            self.tree.selection_set(next(iter(self.items)))
            self.tree.focus_set()
        self.select()
        self.status.set(tr("请核对勾选项。冲突行不能采用，可定位到原框手动核对。",
                           "Review your picks. Conflicts cannot be accepted. Check the original bubble if available.")
                        if self.items else tr("没有待采用的改译。", "No new suggestions."))

    def cells(self, change):
        check = ("☑" if change.key in self.picked else "☐") if change.ready else "—"
        return (check, change.place, compact(change.current)[:100], compact(change.proposed)[:100],
                change.conflict or tr("可采用", "Eligible"))

    def current(self):
        return self.items.get(next(iter(self.tree.selection()), ""))

    def select(self, *_):
        row = self.current()
        self.locate.state(["!disabled" if row and row.key else "disabled"])
        self.pick.state(["!disabled" if row and row.ready else "disabled"])
        self.pick.configure(text=tr("取消勾选", "Unpick row") if row and row.key in self.picked else tr("勾选此行", "Pick row"))
        self.details.configure(state="normal")
        self.details.delete("1.0", "end")
        if row:
            self.details.insert("1.0", "\n".join([
                row.place + "  ·  " + (row.conflict or tr("可采用", "Eligible")),
                tr("原文  ", "Source  ") + row.source, tr("导出时  ", "At export  ") + row.original,
                tr("本地现译  ", "Current  ") + row.current, tr("建议  ", "Suggestion  ") + row.proposed]))
        self.details.configure(state="disabled")

    def update_counts(self):
        ready = sum(row.ready for row in self.items.values())
        conflicts, chosen = len(self.items) - ready, len(self.picked)
        if self.sheet:
            self.summary.set(tr(
                f"可采用 {ready}    冲突 {conflicts}    无改动 {self.sheet.unchanged}    已勾选 {chosen}",
                f"Eligible {ready}    Conflicts {conflicts}    Unchanged {self.sheet.unchanged}    Picked {chosen}"))
        self.all.state(["!disabled" if ready > chosen else "disabled"])
        for button in (self.clear, self.apply):
            button.state(["!disabled" if chosen else "disabled"])

    def check_column(self, event):
        iid = self.tree.identify_row(event.y)
        if iid and self.tree.identify_column(event.x) == "#1":
            self.tree.selection_set(iid)
            self.toggle()

    def toggle(self, *_):
        row = self.current()
        if row and row.ready:
            self.picked.symmetric_difference_update([row.key])
            self.tree.item(self.tree.selection()[0], values=self.cells(row))
            self.update_counts()
            self.select()
        return "break"

    def mark_all(self, selected):
        self.picked = {c.key for c in self.items.values() if c.ready} if selected else set()
        for iid, row in self.items.items():
            self.tree.item(iid, values=self.cells(row))
        self.update_counts()
        self.select()

    def focus_current(self):
        row = self.current()
        if row and row.key:
            self.finish(row.key, tr("已定位本地气泡，未采用校对。", "Found the local bubble. No suggestions applied."))

    def finish(self, key, message):
        self.win.destroy()
        self.owner.mode.set("全部")
        self.owner.page.set(self.review.locations[key]["file"])
        self.owner.refresh(key)
        self.owner.status.set(message)

    def accept(self):
        if not self.picked or not self.sheet:
            return
        keys = [c.key for c in self.items.values() if c.ready and c.key in self.picked]
        n = len(keys)
        pages = len({self.review.locations[k]["file"] for k in keys})
        if not messagebox.askyesno(tr("采用校对", "Accept suggestions"),
                                   tr(f"将 {pages} 页中勾选的 {n} 处改译保存并锁定到本作？图片不会自动重绘。",
                                      f"Save and lock {n} picked translations across {pages} pages? Images will not be redrawn."),
                                   parent=self.win):
            return
        try:
            apply_sheet(self.review, self.sheet, keys)
        except (OSError, ValueError) as exc:
            self.reset()
            self.error(exc)
            return
        self.finish(keys[0], tr(f"已保存 {n} 处。点「预览重绘」后再写入这页，其余页可筛选「未写入」。",
                                f"Saved {n}. Preview (预览重绘) before writing. Filter by 未写入 for remaining pages."))

    def undo(self):
        batch = self.review.state.get("last_proof")
        if not batch or not messagebox.askyesno(
                tr("撤回上批校对", "Undo last batch"),
                tr(f"撤回上批 {len(batch)} 处校对？已写入的图片需另行预览和写入。",
                   f"Undo the last {len(batch)} suggestions? Published images need a separate preview and write."),
                parent=self.win):
            return
        try:
            undo_sheet(self.review)
        except (OSError, ValueError) as exc:
            self.error(exc)
            return
        self.finish(next(iter(batch)), tr("已撤回上批校对。已写入的图片请重新预览并写入。",
                                          "Batch undone. Preview again before updating published images."))
