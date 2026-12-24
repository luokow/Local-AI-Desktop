"""A local, user-directed review window for RPG Maker UI image previews.

The caller owns all game mutations.  This module only renders the session and
calls its narrow review methods after a person has chosen an action.
"""

from __future__ import annotations

from rm_ui_appearance import read_theme
from rm_ui_style import BODY, BOLD, SMALL, FIELD, FACE, WorkspaceStyle, tint
from pathlib import Path
from typing import Any


PENDING = "待确认"
STATUS = {
    "pending": PENDING,
    "applied": "已采用",
    "kept": "保留原图",
    "blocked": "无法处理",
}


class ReviewController:
    """State shared by a GUI and tests, without any Tk dependency."""

    def __init__(self, session: Any):
        self.session = session
        self.index = -1
        self.edits: list[dict[str, str]] = []
        self.preview_stale = False
        self._saved_edits: dict[int, list[dict[str, str]]] = {}
        self._saved_stale: dict[int, bool] = {}
        self.select(0)

    @property
    def item(self) -> dict[str, Any] | None:
        if not self.session.items:
            return None
        return self.session.items[self.index]

    @property
    def can_apply(self) -> bool:
        item = self.item
        return bool(
            item
            and item.get("status") == "pending"
            and item.get("draft")
            and not item.get("quality",{}).get("block")
            and not self.preview_stale
        )

    @property
    def recommended_count(self) -> int:
        return sum(
            bool(item.get("recommended")) and item.get("status") == "pending"
            for item in self.session.items
        )

    def visible_items(self, filter_name: str) -> list[dict[str, Any]]:
        if filter_name in SPECIAL:
            return [item for item in self.session.items if SPECIAL[filter_name](item)]
        if filter_name == "all":
            return list(self.session.items)
        return [
            item for item in self.session.items if item.get("status") == filter_name
        ]

    def select(self, index: int) -> None:
        if not self.session.items:
            self.index = 0
            self.edits = []
            self.preview_stale = False
            return
        if not 0 <= index < len(self.session.items):
            raise IndexError("复核图片编号无效")
        if self.session.items and self.index >= 0:
            self._saved_edits[self.index] = [dict(edit) for edit in self.edits]
            self._saved_stale[self.index] = self.preview_stale
        self.index = index
        if index in self._saved_edits:
            self.edits = [dict(edit) for edit in self._saved_edits[index]]
            self.preview_stale = self._saved_stale.get(index, False)
        else:
            self.edits = [
                {"text": str(row.get("text", "")), "target": str(row.get("target", ""))}
                for row in self.item.get("rows", [])
            ]
            self.preview_stale = False

    def _set_value(self, row_index: int, field: str, value: str) -> None:
        item = self.item
        if item is None or not item.get("rows", [])[row_index].get("editable", False):
            raise ValueError("这一行不是可编辑的日文文字")
        value = str(value).strip()
        if self.edits[row_index][field] != value:
            self.edits[row_index][field] = value
            self.preview_stale = True
            # A manually changed reading/translation no longer has the evidence
            # used to recommend the previous generated preview.  This is UI-only:
            # the Session remains the authority when an operation is requested.
            self.session.items[self.index]["recommended"] = False
            self._saved_edits[self.index] = [dict(edit) for edit in self.edits]
            self._saved_stale[self.index] = True

    def set_text(self, row_index: int, text: str) -> None:
        """Correct an OCR source reading before the redraw is generated."""
        self._set_value(row_index, "text", text)

    def set_target(self, row_index: int, target: str) -> None:
        self._set_value(row_index, "target", target)

    def preview(self) -> str:
        item = self.item
        if item is None:
            raise ValueError("没有待复核图片")
        message = self.session.preview(self.index, list(self.edits))
        self.preview_stale = False
        self._saved_edits.pop(self.index, None)
        self._saved_stale.pop(self.index, None)
        return str(message)

    def apply(self) -> str:
        if not self.can_apply:
            raise ValueError("修改译文后请先重新生成预览")
        return str(self.session.apply(self.index))

    def keep(self) -> str:
        if self.item is None:
            raise ValueError("没有待复核图片")
        return str(self.session.keep(self.index))

    def undo(self) -> str:
        if self.item is None:
            raise ValueError("没有可撤销的图片")
        result = str(self.session.undo(self.index))
        self._saved_edits.pop(self.index, None)
        self._saved_stale.pop(self.index, None)
        self.select(self.index)
        return result

    def apply_recommended(self) -> str:
        if not self.recommended_count:
            raise ValueError("没有通过额外检查的推荐预览")
        return str(self.session.apply_recommended())


def _available_path(value: Any) -> Path | None:
    if not value:
        return None
    path = Path(value)
    return path if path.is_file() else None


def choose_start(items):
    return "pending" if any(i["status"] == "pending" for i in items) else "all"


def clipped_name(path, width, measure):
    name = Path(path).name
    if measure(name) <= width:
        return name
    tail = name[-min(10, max(4, len(name) // 3)) :]
    while tail and measure("…" + tail) > width:
        tail = tail[1:]
    head = ""
    for char in name:
        if measure(head + char + "…" + tail) > width:
            break
        head += char
    return head + "…" + tail


def fit_preview(size, viewport, zoom):
    w, h = size
    ratio = min(3, viewport[0] / w, viewport[1] / h) if zoom is None else zoom
    return max(1, round(w * ratio)), max(1, round(h * ratio))


def _priority(item):
    return bool(item["status"] == "blocked" or item.get("quality", {}).get("priority"))


def _uncertain(item):
    return any(q["kind"] in {"原画待核", "原字待辨认", "短字待核"} or
               {"短字","疑似拟声","读数不一致","复杂背景"}.intersection(q.get("tags",()))
               for q in item.get("quality",{}).get("issues",()))


SPECIAL = {"priority": _priority, "uncertain": _uncertain}
FILTERS = ("all", "pending", "priority", "uncertain", "applied", "kept", "blocked")
FILTER_NAMES = {"all": "全部贴图", "priority": "质检优先", "uncertain":"原字待核", **STATUS}


class ReviewWindow:
    """Review the current job. The controller owns edits, the session owns writes."""

    def __init__(self, session, theme=None):
        import tkinter as tk
        from tkinter import messagebox, ttk, font

        self.tk, self.ttk, self.messagebox = tk, ttk, messagebox
        self.session = session
        self.review = ReviewController(session)
        self.root = tk.Tk()
        root = self.root
        root.withdraw()
        root.title(f"贴图复核  ·  {session.title}  —  Local AI")
        root.minsize(440, 560)
        root.geometry(
            f"{min(1120, root.winfo_screenwidth() - 48)}x{min(772, root.winfo_screenheight() - 84)}"
        )
        root.option_add("*Font", "{Microsoft YaHei UI} 10")
        self.font = font.Font(root, font=SMALL)
        self.heading = font.Font(root, font=(FACE, -22, "bold"))
        self.filter_var = tk.StringVar(root, value=choose_start(session.items))
        self.status_var = tk.StringVar(root)
        self.message_var = tk.StringVar(root)
        self.path_var = tk.StringVar(root)
        self._rows = []
        self._details_available = False
        self._photo_job = None
        self._current_images = {}
        self._photos = []
        self._compact = None
        self._active_item = None
        self.zoom = None
        self._pan = (0.5, 0.5)
        self._focus_check = None
        self._theme = theme
        self.c = theme or read_theme()
        self._build()
        root.bind("<Configure>", self._resized)
        root.bind("<Control-Return>", lambda e: self._preview())
        root.bind("<Control-z>", lambda e: self._undo())
        root.bind("<Alt-Left>", lambda e: self._move(-1))
        root.bind("<Alt-Right>", lambda e: self._move(1))
        root.bind("<Escape>", lambda e: root.destroy() if e.widget == root else None)
        root.bind("<MouseWheel>", self._wheel, add="+")
        root.bind("<FocusIn>", self._recheck, add="+")
        root.deiconify()

    def _recheck(self, event):
        # Re-read on return from Local AI settings, never write preferences.
        if self._theme is None and event.widget == self.root and not self._focus_check:
            self._focus_check = self.root.after_idle(self._read_appearance)

    def _read_appearance(self):
        self._focus_check = None
        fresh = read_theme()
        if fresh == self.c:
            return
        self.c = fresh
        if self._photo_job:
            self.root.after_cancel(self._photo_job)
            self._photo_job = None
        self.content.destroy()
        self._compact = None
        self._build()

    def _label(self, parent, text="", *, bg=None, fg=None, font=BODY, **kw):
        return self.tk.Label(
            parent,
            text=text,
            font=font,
            bg=bg or self.c["canvas"],
            foreground=fg or self.c["ink"],
            anchor="w",
            borderwidth=0,
            highlightthickness=0,
            padx=0,
            pady=0,
            **kw,
        )

    def _button(self, parent, text, action, kind="Tool", icon=None, **kwargs):
        if icon:
            kwargs.update(image=self.look.icon(icon, self.c["ink"]))
            kwargs.setdefault("compound", "left")
        return self.ttk.Button(
            parent, text=text, command=action, style=kind + ".TButton", **kwargs
        )

    def _brand(self, parent, small=False):
        from PIL import Image

        c = self.c
        bg = c["canvas" if small else "rail"]
        fg = c["ink" if small else "rail_text"]
        box = self.tk.Frame(parent, bg=bg)
        if c.get("icon"):
            try:
                with Image.open(c["icon"]) as f:
                    dim = 28 if small else 39
                    mark = self.look.photo(
                        f.convert("RGBA").resize((dim, dim), Image.Resampling.LANCZOS)
                    )
                self._label(box, bg=bg, image=mark).pack(side="left", padx=(0, 10))
                self.root.iconphoto(False, mark)
            except (OSError, self.tk.TclError):
                pass
        if small:
            self._label(box, "贴图复核", bg=bg, fg=fg, font=(FACE, -17, "bold")).pack(
                side="left"
            )
        else:
            self._label(
                box, "Local AI", font=("Georgia", -22, "bold"), bg=bg, fg=fg
            ).pack(anchor="w")
            self._label(
                box, "本地工作台", bg=bg, fg=c["rail_muted"], font=(FACE, -12)
            ).pack(anchor="w")
        return box

    def _build(self):
        tk, ttk, c = self.tk, self.ttk, self.c
        root = self.root
        root.configure(bg=c["canvas"])
        self.look = WorkspaceStyle(root, c)
        self.content = tk.Frame(root, bg=c["canvas"])
        self.content.pack(fill="both", expand=True)
        self.content.grid_rowconfigure(0, weight=1)
        self.content.grid_columnconfigure(1, weight=1)
        self._sidebar()
        self.main = tk.Frame(self.content, bg=c["canvas"])
        self.main.grid(row=0, column=1, sticky="nsew", padx=28, pady=(18, 0))
        self.main.grid_columnconfigure(0, weight=1)
        self.main.grid_rowconfigure(3, weight=1)
        self._header()
        self._compare()
        self._editor()
        self._footer()
        self._configure_width(
            self.root.winfo_width() if self.root.winfo_width() > 1 else 960
        )
        self._refresh_list(keep_selection=True)

    def _sidebar(self):
        tk, ttk, c = self.tk, self.ttk, self.c
        bg = c["rail"]
        self.rail = rail = tk.Frame(self.content, bg=bg, width=196)
        rail.grid(row=0, column=0, sticky="ns")
        rail.grid_propagate(False)
        rail.grid_columnconfigure(0, weight=1)
        rail.grid_rowconfigure(5, weight=1)
        self._brand(rail).grid(row=0, column=0, sticky="w", padx=19, pady=(25, 25))

        def caption(row, label):
            self._label(rail, label, bg=bg, fg=c["rail_muted"], font=SMALL).grid(
                row=row, column=0, sticky="w", padx=23, pady=(0, 9)
            )

        caption(1, "复核状态")
        nav = tk.Frame(rail, bg=bg)
        nav.grid(row=2, column=0, sticky="ew", padx=13)
        self.filters = {}
        for f in FILTERS:
            img = self.look.icon({"priority":"star","uncertain":"pending"}.get(f,f), c["rail_text"], 18)
            button = self._button(
                nav,
                "",
                lambda key=f: self._filter(key),
                "Rail",
                image=img,
                compound="left",
            )
            button.pack(fill="x", pady=1)
            count = self._label(button, bg=bg, fg=c["rail_muted"], font=SMALL)
            count.place(relx=1, rely=0.5, x=-12, anchor="e")
            count.bind("<Button-1>", lambda e, key=f: self._filter(key))
            self.filters[f] = (button, count)
        tk.Frame(rail, height=1, bg=tint(bg, c["rail_text"], 0.22)).grid(
            row=3, column=0, padx=18, pady=(17, 16), sticky="ew"
        )
        caption(4, "贴图列表")
        listing = tk.Frame(rail, bg=bg)
        listing.grid(row=5, column=0, sticky="nsew", padx=(13, 7))
        self.tree = ttk.Treeview(
            listing, selectmode="browse", show="tree", style="Rail.Treeview", height=1
        )
        self.tree.column("#0", width=155, minwidth=60, stretch=True)
        self.tree_scroll = ttk.Scrollbar(
            listing,
            style="Rail.Vertical.TScrollbar",
            orient="vertical",
            command=self.tree.yview,
        )
        self.tree.configure(
            yscrollcommand=lambda a, b: self._scroll(self.tree_scroll, a, b)
        )
        self.tree.pack(side="left", fill="both", expand=True)
        self.tree.bind("<<TreeviewSelect>>", self._select_tree)
        bottom = tk.Frame(rail, bg=bg)
        bottom.grid(row=6, column=0, sticky="ew", padx=20, pady=(15, 22))
        self.progress = self._label(bottom, bg=bg, fg=c["rail_muted"], font=SMALL)
        self.progress.pack(fill="x", pady=(0, 10))
        self.track = tk.Frame(bottom, bg=tint(bg, c["rail_text"], 0.19), height=3)
        self.track.pack(fill="x")
        self.fill = tk.Frame(self.track, bg=c["rail_text"])

    def _header(self):
        tk, ttk, c = self.tk, self.ttk, self.c
        bg = c["canvas"]
        top = tk.Frame(self.main, bg=bg)
        top.grid(row=0, column=0, sticky="ew")
        self.wide_head = tk.Frame(top, bg=bg)
        self._label(self.wide_head, "游戏汉化", font=(FACE, -16, "bold")).pack(
            side="left"
        )
        self._label(self.wide_head, "   /   ", fg=c["muted"], font=(FACE, -17)).pack(
            side="left"
        )
        self._label(self.wide_head, "贴图复核", font=(FACE, -16)).pack(side="left")
        self.small_head = self._brand(top, True)
        self.recommended_button = self._button(
            top, "采用推荐", self._apply_recommended, "Batch"
        )
        self.recommended_button.pack(side="right")
        tk.Frame(self.main, bg=c["border"], height=1).grid(
            row=1, column=0, sticky="ew", pady=(13, 0)
        )
        head = tk.Frame(self.main, bg=bg)
        head.grid(row=2, column=0, sticky="ew", pady=(15, 15))
        self.head = head
        head.grid_columnconfigure(0, weight=1)
        self.info = info = tk.Frame(head, bg=bg)
        info.grid_columnconfigure(0, weight=1)
        self.filename = self._label(info, font=self.heading)
        self.filename.grid(row=0, column=0, sticky="w")
        self.folder = self._label(info, fg=c["muted"], font=SMALL)
        self.folder.grid(row=1, column=0, sticky="ew", pady=(3, 0))
        self.nav = nav = tk.Frame(head, bg=bg)
        self.nav.grid(row=0, column=1, sticky="e")
        self.position = self._label(nav, fg=c["muted"], font=SMALL)
        self.position.pack(side="left", padx=(0, 10))
        self.prev_button = self._button(
            nav, "上一张", lambda: self._move(-1), icon="prev", compound="image"
        )
        self.next_button = self._button(
            nav, "下一张", lambda: self._move(1), icon="next", compound="image"
        )
        self.prev_button.pack(side="left", padx=(0, 6))
        self.next_button.pack(side="left")
        self.pickers = pick = tk.Frame(head, bg=bg)
        pick.grid_columnconfigure(1, weight=1)
        self.filter_picker = ttk.Combobox(
            pick, width=10, state="readonly", style="Review.TCombobox", font=SMALL
        )
        self.filter_picker.grid(row=0, column=0, padx=(0, 7))
        self.narrow_picker = ttk.Combobox(
            pick, width=4, state="readonly", style="Review.TCombobox", font=SMALL
        )
        self.narrow_picker.grid(row=0, column=1, sticky="ew", padx=(0, 6))
        self.filter_picker.bind(
            "<<ComboboxSelected>>",
            lambda e: self._filter(FILTERS[self.filter_picker.current()]),
        )
        self.narrow_picker.bind(
            "<<ComboboxSelected>>", lambda e: self._pick(self.narrow_picker.current())
        )

    def _compare(self):
        tk, c = self.tk, self.c
        panels = tk.Frame(self.main, bg=c["canvas"])
        panels.grid(row=3, column=0, sticky="nsew")
        panels.grid_columnconfigure((0, 1), weight=1, uniform="images")
        panels.grid_rowconfigure(0, weight=1)
        self.original_panel = self._image_panel(panels, "原图")
        self.draft_panel = self._image_panel(panels, "中文预览")
        self.original_panel.grid(row=0, column=0, sticky="nsew", padx=(0, 7))
        self.draft_panel.grid(row=0, column=1, sticky="nsew", padx=(7, 0))
        bar = tk.Frame(self.main, bg=c["canvas"])
        bar.grid(row=4, column=0, sticky="ew", pady=(10, 13))
        self.state_label = self._label(bar, font=BOLD, fg=c["accent_ink"])
        self.state_label.pack(side="left")
        self.zoom_in = self._button(
            bar, "放大", lambda: self._set_zoom(0.25), icon="plus", compound="image"
        )
        self.zoom_in.pack(side="right")
        self.zoom_text = self._button(bar, "适应", self._fit, "Reset")
        self.zoom_text.pack(side="right", padx=4)
        self.zoom_out = self._button(
            bar, "缩小", lambda: self._set_zoom(-0.25), icon="minus", compound="image"
        )
        self.zoom_out.pack(side="right")
        self.size_label = self._label(bar, fg=c["muted"], font=SMALL)
        self.size_label.pack(side="right", padx=(0, 12))

    def _image_panel(self, parent, title):
        c = self.c
        panel = self.ttk.Frame(parent, style="Surface.TFrame", padding=11)
        panel.grid_columnconfigure(0, weight=1)
        panel.grid_rowconfigure(1, weight=1)
        panel.grid_propagate(False)
        titlebar = self.tk.Frame(panel, bg=c["surface"])
        titlebar.grid(row=0, column=0, sticky="ew", padx=3, pady=(2, 10))
        self._label(titlebar, title, bg=c["surface"], font=BOLD).pack(side="left")
        panel.resolution = self._label(
            titlebar, bg=c["surface"], fg=c["muted"], font=(FACE, -12)
        )
        panel.resolution.pack(side="right")
        mat = tint(c["canvas"], c["ink"], 0.052)
        area = self.tk.Frame(panel, bg=mat, width=1, height=1)
        area.grid(row=1, column=0, sticky="nsew")
        label = self._label(area, bg=mat, fg=c["muted"], font=SMALL, justify="center")
        label.configure(anchor="center")
        label.place(relwidth=1, relheight=1)
        label.bind("<Configure>", lambda e: self._queue_images())
        label.bind("<Double-Button-1>", lambda e: self._fit())
        label.bind("<ButtonPress-1>", self._drag_start)
        label.bind("<B1-Motion>", self._drag)
        panel.image_label = label
        return panel

    def _editor(self):
        tk, ttk, c = self.tk, self.ttk, self.c
        bg = c["surface"]
        self.card = card = ttk.Frame(
            self.main, style="Surface.TFrame", padding=(16, 13, 16, 14)
        )
        card.grid(row=5, column=0, sticky="ew")
        card.grid_columnconfigure(0, weight=1)
        self.message = self._label(
            card,
            bg=bg,
            fg=c["muted"],
            font=SMALL,
            textvariable=self.message_var,
            justify="left",
        )
        self.message.grid(row=0, column=0, sticky="ew", pady=(0, 10))
        box = tk.Frame(card, bg=bg)
        box.grid(row=1, column=0, sticky="ew")
        self.rows_canvas = tk.Canvas(
            box, width=1, height=66, bg=bg, highlightthickness=0, bd=0
        )
        self.row_scroll = ttk.Scrollbar(
            box,
            orient="vertical",
            style="Body.Vertical.TScrollbar",
            command=self.rows_canvas.yview,
        )
        self.rows_canvas.configure(
            yscrollcommand=lambda a, b: self._scroll(self.row_scroll, a, b)
        )
        self.rows_canvas.pack(side="left", fill="both", expand=True)
        self.rows_frame = tk.Frame(self.rows_canvas, bg=bg)
        self.rows_frame.grid_columnconfigure((0, 2), weight=1, uniform="edits")
        self.rows_canvas.create_window((0, 0), window=self.rows_frame, anchor="nw")
        self.rows_frame.bind("<Configure>", self._extent)
        self.rows_canvas.bind("<Configure>", self._width_rows)
        self.actions = actions = tk.Frame(card, bg=bg)
        actions.grid(row=2, column=0, sticky="ew", pady=(12, 0))
        self.undo_button = self._button(actions, "撤销这张", self._undo, "Ghost")
        self.keep_button = self._button(actions, "保留原图", self._keep, "Quiet")
        self.preview_button = self._button(
            actions, "重新生成预览", self._preview, "Quiet"
        )
        self.apply_button = self._button(actions, "采用预览", self._apply, "Action")
        self.undo_button.pack(side="left")
        self.apply_button.pack(side="right")
        self.preview_button.pack(side="right", padx=8)
        self.keep_button.pack(side="right")

    def _footer(self):
        c = self.c
        footer = self.tk.Frame(self.main, bg=c["canvas"], height=64)
        self.footer = footer
        footer.grid(row=6, column=0, sticky="ew")
        footer.pack_propagate(False)
        self.shortcuts = self._label(
            footer,
            "Ctrl + Enter  预览     Ctrl + Z  撤销",
            fg=c["muted"],
            font=(FACE, -12),
        )
        self.shortcuts.pack(side="right")
        self.feedback = self._label(
            footer, fg=c["muted"], font=SMALL, textvariable=self.status_var
        )
        self.feedback.pack(side="left", fill="x", expand=True)
        if not self.status_var.get():
            self.status_var.set("更改仅写入中文副本")

    def _scroll(self, scrollbar, a, b):
        scrollbar.set(a, b)
        if float(a) > 0 or float(b) < 0.999:
            if not scrollbar.winfo_manager():
                scrollbar.pack(side="right", fill="y")
        elif scrollbar.winfo_manager():
            scrollbar.pack_forget()

    def _extent(self, event=None):
        self.rows_canvas.configure(scrollregion=self.rows_canvas.bbox("all"))

    def _width_rows(self, event):
        self.rows_canvas.itemconfigure("all", width=event.width)
        for line in self._reasons:
            line.configure(wraplength=max(180, event.width - 12))

    def _resized(self, event):
        if event.widget == self.root:
            self._configure_width(event.width)

    def _configure_width(self, width):
        height = self.root.winfo_height()
        short = 1 < height < 670
        compact = width < 780 or short
        if self._compact != compact:
            self._compact = compact
            if compact:
                self.rail.grid_remove()
                self.wide_head.pack_forget()
                self.small_head.pack(side="left")
                self.info.grid_remove()
                self.pickers.grid(row=0, column=0, sticky="ew")
                self.position.pack_forget()
                self.shortcuts.pack_forget()
            else:
                self.rail.grid()
                self.small_head.pack_forget()
                self.wide_head.pack(side="left")
                self.pickers.grid_remove()
                self.info.grid(row=0, column=0, sticky="ew")
                self.position.pack(side="left", before=self.prev_button, padx=(0, 10))
                self.shortcuts.pack(side="right")
        tight = width < 580 or short
        self.main.grid_configure(
            padx=14 if tight else (22 if width < 1000 else 30),
            pady=(12 if tight else 22, 0),
        )
        self.head.grid_configure(pady=(11, 11) if compact else (18, 17))
        self.card.configure(padding=(9, 11) if tight else (16, 14))
        self.footer.configure(height=47 if tight else 62)
        self.preview_button.configure(text="重新预览" if tight else "重新生成预览")
        self.undo_button.configure(text="撤销" if tight else "撤销这张")
        self.message.configure(wraplength=max(260, width - (72 if compact else 302)))
        if self._details_available:
            self._titles(width)
        self._queue_images()

    def _titles(self, width):
        item = self.review.item
        available = width - 430
        path = str(item["path"])
        self.filename.configure(
            text=clipped_name(path, max(112, available), self.heading.measure)
        )
        folder = str(Path(path).parent).replace("\\", "/")
        if folder == ".":
            folder = str(self.session.title)
        if self.font.measure(folder) > available:
            while folder and self.font.measure("…" + folder) > max(112, available):
                folder = folder[1:]
            folder = "…" + folder
        self.folder.configure(text=folder)
        self.path_var.set(path)

    def _filter(self, key):
        self.filter_var.set(key)
        self._refresh_list(keep_selection=True)

    def _refresh_list(self, *, keep_selection):
        selected = self.review.index if keep_selection else None
        items = self.session.items
        mode = self.filter_var.get()
        counts = {key: sum(item["status"] == key for item in items) for key in FILTERS}
        counts["all"] = len(items)
        for key,accepts in SPECIAL.items():
            counts[key] = sum(accepts(item) for item in items)
        done = counts["applied"] + counts["kept"]
        self.progress.configure(text=f"已处理    {done} / {len(items)} 张")
        self.fill.place(x=0, y=0, relheight=1, relwidth=done / max(1, len(items)))
        c = self.c
        for key, (button, count) in self.filters.items():
            active = mode == key
            button.configure(
                text="   " + FILTER_NAMES[key],
                style="ActiveRail.TButton" if active else "Rail.TButton",
            )
            count.configure(
                text=str(counts[key]),
                bg=c["rail_selected" if active else "rail"],
                fg=c["rail_text" if active else "rail_muted"],
            )
        self.filter_picker.configure(
            values=[f"{FILTER_NAMES[key]}  {counts[key]}" for key in FILTERS]
        )
        self.filter_picker.current(FILTERS.index(mode))
        self.tree.delete(*self.tree.get_children())
        self._ids = []
        paths = []
        order = list(range(len(items)))
        if mode in SPECIAL:
            order = [i for i in order if SPECIAL[mode](items[i])]
            order.sort(key=lambda i: not items[i].get("quality",{}).get("block"))
        for index in order:
            item = items[index]
            if mode != "all" and mode not in SPECIAL and item["status"] != mode:
                continue
            self._ids.append(index)
            paths.append(f"{len(paths) + 1}   {Path(item['path']).name}")
            icon = (
                "star"
                if item.get("recommended") and item["status"] == "pending"
                else item["status"]
            )
            self.tree.insert(
                "",
                "end",
                iid=str(index),
                text="  " + clipped_name(item["path"], 129, self.font.measure),
                image=self.look.icon(icon, c["rail_muted"], 16),
            )
        self.narrow_picker.configure(
            values=paths, state="readonly" if paths else "disabled"
        )
        if not self._ids:
            self.narrow_picker.set("暂无贴图")
            self._clear_details()
        else:
            self._pick(self._ids.index(selected) if selected in self._ids else 0)

    def _pick(self, pos):
        if not 0 <= pos < len(self._ids):
            return
        index = self._ids[pos]
        self.narrow_picker.current(pos)
        self.position.configure(text=f"{pos + 1}  /  {len(self._ids)}")
        if self.tree.selection() != (str(index),):
            self.tree.selection_set(str(index))
        self.tree.focus(str(index))
        self.tree.see(str(index))
        self.review.select(index)
        self._show_item()

    def _select_tree(self, _event):
        selected = self.tree.selection()
        if (
            selected
            and int(selected[0]) in self._ids
            and int(selected[0]) != self.review.index
        ):
            self._pick(self._ids.index(int(selected[0])))

    def _move(self, step):
        if self._details_available:
            self._pick(self._ids.index(self.review.index) + step)

    def _show_item(self):
        item = self.review.item
        if not item:
            return
        self._details_available = True
        if self._active_item != self.review.index:
            self._pan = (0.5, 0.5)
            self.zoom = None
            self._active_item = self.review.index
        self._titles(max(440, self.root.winfo_width()))
        message = item.get("message")
        quality = item.get("quality",{})
        issues = quality.get("issues",())
        if item["status"]=="pending" and not quality.get("block") and issues:
            hint = next((r.get("contrast_reading") for r in item["rows"] if r.get("contrast_reading")),None)
            if hint:
                message = f"原字读数有分歧。增强后读作「{hint}」，请对照原图。"
            elif any("增强候选" in i["tags"] for i in issues):
                message = "仅在增强后读到，已保留原图。"
            elif any("疑似拟声" in i["tags"] for i in issues):
                message = "疑似拟声词，请先核对字形与背景图案。"
            elif quality["priority"]:
                first = next(i for i in issues if i["priority"])
                message = first["kind"] + "。请核对原图和预览。" if item.get("draft") else "尚无译图，请核对文字和背景。"
        if message == "待确认，仅修改中文副本。" and item.get("recommended"):
            message = "请对照原图，确认译文和文字位置。"
        self.message_var.set(message or "请核对译文、字形和位置。")
        if self.review.preview_stale:
            self.message_var.set("文字已修改，请重新生成预览后再采用。")
        self._load_images(item)
        self._edit_rows(item.get("rows", []))
        self._update_controls()

    def _edit_rows(self, rows):
        tk, ttk, c = self.tk, self.ttk, self.c
        bg = c["surface"]
        frame = self.rows_frame
        for child in frame.winfo_children():
            child.destroy()
        self._rows = []
        self._reasons = []
        self.rows_canvas.yview_moveto(0)
        self.rows_canvas.configure(
            height=1
            if not rows
            else (128 if len(rows) > 1 else (98 if rows[0].get("reason") else 73))
        )
        if not rows:
            return
        for col, name in [(0, "识别原文"), (2, "中文译文")]:
            self._label(frame, name, bg=bg, fg=c["muted"], font=SMALL).grid(
                row=0, column=col, sticky="w", pady=(0, 4)
            )
        for i, row in enumerate(rows):
            gr = 1 + i * 2
            values = self.review.edits[i]
            text_var, target_var = (
                tk.StringVar(frame, value=values[k]) for k in ("text", "target")
            )
            source = ttk.Entry(
                frame, textvariable=text_var, width=2, font=FIELD, style="Review.TEntry"
            )
            source.grid(row=gr, column=0, sticky="ew", pady=(2, 5))
            self._label(
                frame, bg=bg, image=self.look.icon("arrow", c["muted"], 17)
            ).grid(row=gr, column=1, padx=6)
            choices = tuple(
                dict.fromkeys(
                    x.strip()
                    for x in (row.get("alternatives") or [])
                    if isinstance(x, str) and x.strip()
                )
            )
            if row.get("editable") and len(choices) > 1:
                target = ttk.Combobox(
                    frame,
                    textvariable=target_var,
                    values=choices,
                    width=2,
                    font=FIELD,
                    style="Review.TCombobox",
                )
                target.bind(
                    "<<ComboboxSelected>>", lambda e, p=i: self._alternative_selected(p)
                )
            else:
                target = ttk.Entry(
                    frame,
                    textvariable=target_var,
                    width=2,
                    font=FIELD,
                    style="Review.TEntry",
                )
            target.grid(row=gr, column=2, sticky="ew", pady=(2, 5))
            for field, var, control in (
                ("text", text_var, source),
                ("target", target_var, target),
            ):
                if row.get("editable"):
                    var.trace_add(
                        "write",
                        lambda *_args, p=i, k=field, v=var: self._changed(p, k, v),
                    )
                else:
                    control.configure(state="readonly")
                control.bind("<FocusIn>", lambda e: self._expose(e.widget))
            reason = row.get("reason")
            if reason:
                label = self._label(
                    frame,
                    str(reason),
                    fg=c["muted"],
                    bg=bg,
                    font=SMALL,
                    justify="left",
                    wraplength=max(240, self.rows_canvas.winfo_width() - 15),
                )
                label.grid(row=gr + 1, column=0, columnspan=3, sticky="w", pady=(0, 5))
                self._reasons.append(label)
            self._rows.append((text_var, target_var, row, target))

    def _expose(self, widget):
        height = self.rows_frame.winfo_height()
        y = self.rows_canvas.canvasy(0)
        bottom = widget.winfo_y() + widget.winfo_height()
        if self.rows_canvas.winfo_height() >= height:
            return
        if widget.winfo_y() < y:
            self.rows_canvas.yview_moveto(widget.winfo_y() / height)
        elif bottom > y + self.rows_canvas.winfo_height():
            self.rows_canvas.yview_moveto(
                (bottom - self.rows_canvas.winfo_height() + 3) / height
            )

    def _load_images(self, item):
        from PIL import Image

        images = {}
        for key, panel in (
            ("original", self.original_panel),
            ("draft", self.draft_panel),
        ):
            path = _available_path(item.get(key))
            if path:
                try:
                    with Image.open(path) as f:
                        if f.width * f.height <= 16_000_000:
                            images[key] = f.convert("RGBA")
                except (OSError, ValueError, Image.DecompressionBombError):
                    pass
            if key in images:
                w, h = images[key].size
                panel.resolution.configure(text=f"{w} × {h}")
            else:
                panel.resolution.configure(text="")
        self._current_images = images
        self._queue_images()

    def _queue_images(self):
        if self._photo_job is None:
            self._photo_job = self.root.after_idle(self._paint)

    def _paint(self):
        from PIL import Image, ImageTk, ImageDraw

        self._photo_job = None
        panels = (self.original_panel, self.draft_panel)
        viewport = (
            max(1, min(p.image_label.winfo_width() for p in panels) - 14),
            max(1, min(p.image_label.winfo_height() for p in panels) - 14),
        )
        photos = []
        self._fitted = 1.0
        for name, panel in zip(("original", "draft"), panels):
            label = panel.image_label
            im = self._current_images.get(name)
            if im is None:
                if not self._details_available:
                    empty = "没有符合筛选的图片" if name == "original" else "暂无预览"
                elif name == "original":
                    empty = "原图不可用"
                else:
                    state = self.review.item["status"]
                    empty = {"blocked": "无法生成预览", "kept": "已保留原图"}.get(
                        state, "尚未生成预览"
                    )
                label.configure(
                    text=empty, image="", cursor="", wraplength=max(60, viewport[0] - 8)
                )
                continue
            w, h = fit_preview(im.size, viewport, self.zoom)
            self._fitted = w / im.width
            # Resize just the visible rectangle. A 4K source at high zoom must
            # not cause two enormous intermediate canvases.
            size = (min(w, viewport[0]), min(h, viewport[1]))
            start = [
                min(full - limit, max(0, round(pos * full - limit / 2)))
                for pos, full, limit in zip(self._pan, (w, h), size)
            ]
            left, top = start
            region = (
                left * im.width / w,
                top * im.height / h,
                (left + size[0]) * im.width / w,
                (top + size[1]) * im.height / h,
            )
            tile = im.resize(size, Image.Resampling.LANCZOS, box=region)
            if tile.getextrema()[3][0] != 255:
                mat = Image.new("RGBA", size, (213, 213, 213, 255))
                draw = ImageDraw.Draw(mat)
                for y in range(0, mat.height, 10):
                    for x in range(10 * ((y // 10) % 2), mat.width, 20):
                        draw.rectangle((x, y, x + 9, y + 9), fill=(239, 239, 239, 255))
                mat.alpha_composite(tile)
                tile = mat
            photos.append(ImageTk.PhotoImage(tile, master=self.root))
            label.configure(
                image=photos[-1], text="", cursor="fleur" if size != (w, h) else ""
            )
        self._photos = photos
        self.size_label.configure(
            text=f"{round(self._fitted * 100)}%" if photos else ""
        )
        self.zoom_text.configure(text="适应窗口" if not self._compact else "适应")
        self._enable(self.zoom_in, bool(photos) and self._fitted < 4)
        self._enable(self.zoom_out, bool(photos) and self._fitted > 0.05)
        self._enable(self.zoom_text, bool(photos))

    def _drag_start(self, event):
        self._drag_origin = (event.x_root, event.y_root, self._pan)

    def _drag(self, event):
        if not self._current_images or not getattr(self, "_drag_origin", None):
            return
        x, y, before = self._drag_origin
        im = next(iter(self._current_images.values()))
        view = (event.widget.winfo_width() - 14, event.widget.winfo_height() - 14)
        updated = []
        for distance, n, v, prior in zip(
            (x - event.x_root, y - event.y_root), im.size, view, before
        ):
            extent = max(1, n * self._fitted)
            margin = min(0.5, max(0, v / (2 * extent)))
            updated.append(min(1 - margin, max(margin, prior + distance / extent)))
        self._pan = tuple(updated)
        self._queue_images()

    def _wheel(self, event):
        if event.widget in (
            self.original_panel.image_label,
            self.draft_panel.image_label,
        ):
            self._set_zoom(0.25 if event.delta > 0 else -0.25)
        elif str(event.widget).startswith(str(self.rows_canvas)):
            self.rows_canvas.yview_scroll(-1 if event.delta > 0 else 1, "units")

    def _fit(self):
        self.zoom = None
        self._pan = (0.5, 0.5)
        self._queue_images()

    def _set_zoom(self, change):
        if self._current_images:
            self.zoom = min(4, max(0.05, getattr(self, "_fitted", 1) + change))
            self._queue_images()

    def _changed(self, row, field, variable):
        if not self._details_available:
            return
        if field == "text":
            self.review.set_text(row, variable.get())
        else:
            self.review.set_target(row, variable.get())
        if self.review.preview_stale:
            self.message_var.set("文字已修改，请重新生成预览后再采用。")
            self.status_var.set("当前预览尚未更新")
            self.tree.item(
                str(self.review.index),
                image=self.look.icon("pending", self.c["rail_muted"], 16),
            )
        self._update_controls()

    def _alternative_selected(self, row):
        if self._details_available and self.review.item["status"] == "pending":
            self._preview()

    def _call(self, action, *, advance_pending=False):
        if not self._details_available:
            return
        try:
            message = str(action())
        except Exception as exc:
            self._update_controls()
            self.status_var.set("操作未完成，请检查提示")
            self.messagebox.showerror("贴图复核", str(exc), parent=self.root)
            return
        self.status_var.set(message)
        if advance_pending and self.review.item["status"] != "pending":
            self.filter_var.set(choose_start(self.session.items))
            self._refresh_list(keep_selection=self.filter_var.get() == "all")
        else:
            if self.filter_var.get() not in SPECIAL and self.filter_var.get() not in ("all", self.review.item["status"]):
                self.filter_var.set("all")
            self._refresh_list(keep_selection=True)

    def _preview(self):
        if self.preview_button.instate(("!disabled",)):
            self._call(self.review.preview)

    def _apply(self):
        self._call(self.review.apply, advance_pending=True)

    def _keep(self):
        self._call(self.review.keep, advance_pending=True)

    def _undo(self):
        if self.undo_button.instate(("!disabled",)):
            self._call(self.review.undo)

    @staticmethod
    def _enable(control, enabled):
        control.state(["!disabled" if enabled else "disabled"])

    def _update_controls(self):
        item = self.review.item if self._details_available else None
        status = item["status"] if item else ""
        editable = bool(
            item and any(row.get("editable") for row in item.get("rows", []))
        )
        self._enable(self.keep_button, status == "pending")
        self._enable(self.preview_button, status == "pending" and editable)
        self._enable(self.apply_button, bool(item and self.review.can_apply))
        self._enable(self.undo_button, status in {"applied", "kept"})
        count = self.review.recommended_count
        self.recommended_button.configure(
            text=f"采用推荐  ·  {count}" if count else "暂无推荐"
        )
        self._enable(self.recommended_button, bool(count and item))
        pos = self._ids.index(self.review.index) if item else -1
        self._enable(self.prev_button, pos > 0)
        self._enable(self.next_button, 0 <= pos < len(self._ids) - 1)
        self.state_label.configure(
            text=(
                STATUS.get(status, "")
                + ("  ·  质检优先" if item and status != "blocked" and _priority(item) else "")
                + (
                    "  ·  推荐"
                    if item and item.get("recommended") and status == "pending"
                    else ""
                )
                + (
                    "  ·  待更新"
                    if status == "pending" and self.review.preview_stale
                    else ""
                )
            )
        )

    def _clear_details(self):
        self._details_available = False
        self._active_item = None
        self.position.configure(text="0  /  0")
        self.filename.configure(text="暂无贴图")
        self.folder.configure(text=FILTER_NAMES[self.filter_var.get()])
        self.message_var.set(
            "此分类暂时没有图片，请切换到其他分类。"
            if self.session.items
            else "本轮没有需要校对的贴图。"
        )
        self._edit_rows([])
        self._load_images({})
        self._update_controls()

    def _apply_recommended(self) -> None:
        count = self.review.recommended_count
        if not count:
            return
        selected = []
        for item in self.session.items:
            if item.get("recommended") and item.get("status") == "pending":
                words = (
                    "；".join(
                        f"{row.get('text', '')} → {row.get('target', '')}"
                        for row in item.get("rows", [])
                        if row.get("editable")
                    )
                    or "无可编辑文字"
                )
                selected.append(f"• {item.get('path', '未命名图片')}：{words}")
        prompt = f"将采用以下 {count} 张已通过额外检查的预览：\n\n" + "\n".join(
            selected
        )
        prompt += "\n\n只会写入中文副本，可以逐张撤销。"
        if self.messagebox.askyesno("采用推荐预览", prompt):
            self._call(self.review.apply_recommended, advance_pending=True)

    def run(self) -> None:
        self.root.mainloop()


def show(session: Any) -> None:
    """Open a local review window. The caller controls session persistence."""
    ReviewWindow(session).run()
