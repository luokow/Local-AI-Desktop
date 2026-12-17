"""On-demand visual comparison within the existing local review windows."""
from __future__ import annotations

from pathlib import Path
from queue import Empty, Queue
import re
import sys
import threading
import time
import tkinter as tk
from tkinter import filedialog, ttk

from PIL import Image, ImageTk

from memory_window import compact, configure_style, place
from rm_ui_appearance import read_theme
import vision_ocr
import vision_review as vr
import vision_service


def run_queue(session, keys, inspect, emit):
    """A worker owns one image at a time. Tk and all edits stay on the UI thread."""
    try:
        for i,key in enumerate(keys, 1):
            session.wait()
            emit("start",key,i)
            try:
                report = inspect(key)
                session.checkpoint()
                emit("result",key,report)
            except (ValueError, OSError, Image.DecompressionBombError) as exc:
                session.checkpoint()
                emit("error",key,str(exc))
            except (IndexError, TypeError, AttributeError, KeyError, RuntimeError) as exc:
                session.checkpoint()
                emit("error",key,f"无法核对这张图的记录（{type(exc).__name__}），请检查文件和文字框。")
    except vision_service.Cancelled:
        pass
    finally:
        emit("end",None,session.stopped.is_set())


def _story_key(row):
    if not row or not row.trace:
        return ""
    return row.reference if row.trace.story_key is None else row.trace.story_key


def list_text(row):
    text = compact(row.reference)
    if row.trace and row.trace.translation and row.trace.translation!=row.reference:
        text += "  →  " + compact(row.trace.translation)
    elif row.trace and row.candidate:
        text += "  →  " + compact(row.candidate) + "（建议）"
    return text


def describe_finding(row, original=None):
    if row.trace:
        t = row.trace
        lines = [f"对照    {t.source or '未读清'}" + (f"  →  {t.translation}（词典）" if t.translation else "")]
        if row.candidate:
            lines.append(f"界面用词建议    {t.story_key}  →  {row.candidate}（请核对用途）")
        if row.change:
            lines.append("复验    " + row.change)
        if b := t.button:
            lines.append(f"位置    {b.scene}  /  {b.control}  /  {b.sprite}" +
                         ("  ·  与高亮色相符" if t.tinted else ""))
        if row.notes:
            lines.append("提示    " + " ".join(row.notes))
        lines.append("整图识字    " + (row.ocr or "未读到"))
        if t.local:
            lines.append("局部复读    " + t.local)
        if t.locations:
            lines.append("词典    " + " · ".join(t.locations))
        if b:
            lines.extend((f"贴图    {b.bundle}", f"资源    {b.container} · Sprite {b.sprite_id} · Texture2D {b.texture_id}",
                          f"笔画相关度    {t.score:.2f}（仅用于比对外形）"))
        return "\n".join(lines)
    lines = [f"OCR    {row.ocr or '未找到对应原文'}", f"看图    {row.vision or '没有读数'}"]
    if row.change:
        lines.insert(0,"复验    "+row.change)
    source = row.binding or original
    if source:
        lines.append(f"现译    {source['translation'] or '还没有译文'}")
    if row.candidate:
        lines.append("建议    " + row.candidate)
    if row.notes:
        lines.append("提示    " + " · ".join(dict.fromkeys(row.notes)))
    if source:
        owner = re.fullmatch(r"event:(\d+):page:(\d+)", source.get("location",{}).get("owner") or "")
        if owner:
            lines.append(f"位置    {source['file']} · 事件 {owner[1]} · 第 {int(owner[2])+1} 页 · {row.kind}")
        else:
            lines.append("位置    " + place(source))
        for label, field in (("前文","before"),("后文","following"),
                             ("选项" if source.get("kind") in ("message", "choice") else "后文","after")):
            if source.get(field):
                lines.append(label+"    "+" / ".join(map(str,source[field])))
    if row.audit:
        if row.audit.issues:
            lines.append("编号    " + " · ".join(dict.fromkeys(row.audit.issues)))
        for line in row.audit.rows:
            suffix = " · " + " · ".join(line.issues) if line.issues else ""
            lines.append(f"{line.number}    {line.source}   →   {line.target or '—'}{suffix}")
    return "\n".join(lines)


def focus_region(box, size, viewport):
    """Fit the whole selected box. Use otherwise blank margins to show real surrounding art."""
    l,t,r,b = box
    w,h = viewport
    scale = min(6, w / max((r-l)*1.32,r-l+22), h / max((b-t)*1.32,b-t+22))
    width, height = min(size[0],round(w/scale)),min(size[1],round(h/scale))
    x = min(size[0]-width,max(0,(l+r-width)//2))
    y = min(size[1]-height,max(0,(t+b-height)//2))
    return x,y,x+width,y+height


def _state(row, drafts=()):
    if row.change:
        return "读数变化"
    if "读数变化待核" in row.notes:
        return "变化待核"
    if row.trace:
        return row.trace.status
    important = ("已保护","识别分歧","原框号重复","缺原框号","连续重复待核","看图未对上","重复待核","缺坐标","未确认补检框")
    for reason in important:
        if reason in row.notes:
            return reason
    if row.can_fill and row.target_id in drafts:
        return "已有草稿"
    if row.audit and not row.audit.usable:
        return next((s for r in row.audit.rows for s in r.issues), "编号待核")
    if row.unchanged:
        return "与现译一致"
    if row.suspect:
        return "疑似漏译" if row.binding else "有假名，待核"
    if row.can_fill:
        return "可填入"
    if "未见假名" in row.notes and len(row.notes) == 1:
        return "未见假名"
    if row.notes and not row.notes[0].startswith("抄录"):
        return row.notes[0]
    return "仅供对照"


def pick_files(parent, *, repeat=False):
    choose = filedialog.askopenfilename if repeat else filedialog.askopenfilenames
    return choose(parent=parent, title="选择同一场景的新截图" if repeat else "选择要检查的游戏截图",
        filetypes=[("游戏截图","*.png *.jpg *.jpeg *.webp *.bmp"),("PNG","*.png"),("JPEG","*.jpg *.jpeg")])


class VisionWindow:
    """One local, read-only comparison. Only Fill returns an edit to the original operator."""
    def __init__(self, owner, *, page=None, files=(), key=None, root=None, story=None):
        self.owner, self.page = owner, page
        self.state = owner.state if owner else None
        self.game = page is None
        self.story = story
        self.unity_root = story.state.source if story else None
        self.unity_locked=frozenset(r["source"] for r in story.data.values()
                                    if r.get("protection") in ("已确认的剧情改译","已指定词表","Unity 词表已有指定用词")) if story else ()
        self.switch_to = self.compare_to = None
        self.win = w = root if root is not None else tk.Toplevel(owner.root)
        self.c = c = owner.theme if owner else story.owner.theme if story else read_theme()
        if owner:
            w.transient(owner.root)
            w.configure(bg=c["canvas"])
            if not hasattr(owner,"vision_cache"):
                owner.vision_cache = {}
            self.cache = owner.vision_cache
        elif story:
            w.transient(story.win)
            w.configure(bg=c["canvas"])
            self.cache = {}
        else:
            configure_style(w,c)
            self.cache = {}
        title = "截图查漏译" if self.game else "疑难框复核"
        w.title(title+"  ·  Local AI")
        w.minsize(785,526)
        w.geometry(f"{min(1190,w.winfo_screenwidth()-55)}x{min(775,w.winfo_screenheight()-95)}")
        self.busy = self.closing = self.paused = False
        self.current = self.session = self.bitmap = self.photo = self.paint_timer = None
        self.items, self.reports, self.failures, self.digests = {}, {}, {}, {}
        self.early_ocr = None
        self.batch, self.pending = [], []
        self.events = Queue()
        self.status, self.summary, self.counter, self.caption = (tk.StringVar(w) for _ in range(4))
        self.focused = tk.BooleanVar(w, value=not self.game)
        self._layout(title)
        w.protocol("WM_DELETE_WINDOW",self.close)
        w.bind("<Escape>",lambda _e:self.close())
        w.bind("<Control-r>",lambda _e:self.recheck())
        w.bind("<Control-o>",lambda _e:self.choose() if self.game else None)
        if self.game:
            self.set_files(files)
            keys = list(self.items)
        else:
            self.targets = vr.comic_targets(self.state,page)
            self.items = {i: f"{t.kind}   {compact(t.source)[:38] or '等待识别'}" for i,t in enumerate(self.targets)}
            self.items[None] = "整页对照"
            self.choices.configure(values=list(self.items.values()))
            if key is None and not any(t.row for t in self.targets):
                key = next((i for i,t in enumerate(self.targets) if t.box), None)
            if key is None or key not in self.items or not self.targets[key].box:
                key = None
            keys = [key]
            self.show(key)
            self.priority.state(["!disabled" if vr.review_priorities(self.targets) else "disabled"])
        if owner:
            owner.busy = True
        if owner or story:
            w.grab_set()
        self.choices.focus_set()
        self.start(keys)

    def _layout(self, title):
        w, c = self.win, self.c
        style = ttk.Style(w)
        style.configure("Review.Horizontal.TProgressbar",thickness=4,borderwidth=0,
                        background=c["accent"],troughcolor=c["border"],bordercolor=c["border"],
                        lightcolor=c["accent"],darkcolor=c["accent"])
        style.configure("Review.Vertical.TScrollbar",background=c["border"],troughcolor=c["canvas"],
                        lightcolor=c["border"],darkcolor=c["border"],arrowcolor=c["ink"],arrowsize=13)
        style.map("Review.Vertical.TScrollbar",background=[("active",c["accent"])])
        style.configure("Review.Treeview",bordercolor=c["border"],lightcolor=c["surface"],darkcolor=c["surface"])
        style.configure("Review.Treeview.Heading",bordercolor=c["border"],lightcolor=c["raised"],
                        darkcolor=c["raised"],background=c["raised"],foreground=c["muted"],padding=(6,7))
        w.columnconfigure(0,weight=1)
        w.rowconfigure(0,weight=1)
        body = ttk.Frame(w,padding=(16,12))
        body.grid(sticky="nsew")
        body.columnconfigure(0,weight=1)
        body.rowconfigure(1,weight=1)
        header = ttk.Frame(body)
        header.grid(row=0,column=0,sticky="ew",pady=(0,11))
        header.columnconfigure(1,weight=1)
        ttk.Label(header,text=title,font=("Microsoft YaHei UI",15,"bold")).grid(row=0,column=0,sticky="w")
        self.choices = ttk.Combobox(header,state="readonly",width=12)
        self.choices.grid(row=0,column=1,sticky="ew",padx=12)
        self.choices.bind("<<ComboboxSelected>>",lambda e:self.show(list(self.items)[self.choices.current()]))
        self.run = ttk.Button(header,text="重新检查" if self.game else "复核所选",command=self.recheck)
        self.run.grid(row=0,column=2)
        if self.game:
            self.pick = ttk.Button(header,text="选择截图…",command=self.choose)
            self.pick.grid(row=0,column=3,padx=(6,0))
        else:
            self.priority = ttk.Button(header,text="查本页疑点",command=self.prioritize)
            self.priority.grid(row=0,column=3,padx=(6,0))
            self.whole = ttk.Button(header,text="核对整页",command=lambda:self.start([None]))
            self.whole.grid(row=0,column=4,padx=(6,0))
        split = ttk.Frame(body)
        split.grid(row=1,column=0,sticky="nsew")
        split.rowconfigure(0,weight=1)
        split.columnconfigure(0,weight=46,uniform="pane")
        split.columnconfigure(1,weight=54,uniform="pane")
        left = ttk.Frame(split)
        left.grid(row=0,column=0,sticky="nsew",padx=(0,14))
        left.columnconfigure(0,weight=1)
        left.rowconfigure(1,weight=1)
        bar = ttk.Frame(left)
        bar.grid(row=0,column=0,sticky="ew",pady=(0,6))
        ttk.Checkbutton(bar,text="放大选框",variable=self.focused,command=self.paint).pack(side="right")
        ttk.Label(bar,textvariable=self.caption,width=1,foreground=c["muted"]).pack(side="left",fill="x",expand=True)
        self.canvas = tk.Canvas(left,bg=c["raised"],width=1,height=1,highlightthickness=1,
                                highlightbackground=c["border"],highlightcolor=c["accent_ink"])
        self.canvas.grid(row=1,column=0,sticky="nsew")
        self.canvas.bind("<Configure>",self.resize)
        self.canvas.bind("<Button-1>",self.pick_box)
        right = ttk.Frame(split)
        right.grid(row=0,column=1,sticky="nsew")
        right.columnconfigure(0,weight=1)
        right.rowconfigure(1,weight=5)
        right.rowconfigure(3,weight=6)
        ttk.Label(right,textvariable=self.summary,width=1,font=("Microsoft YaHei UI",11,"bold"),
                  foreground=c["accent_ink"]).grid(row=0,column=0,columnspan=2,sticky="ew",pady=(0,7))
        self.tree = table = ttk.Treeview(right,columns=("kind","source","status"),show="headings",height=3,
                                          selectmode="browse",style="Review.Treeview")
        for name,text,size,minimum in (("kind","位置",88,65),("source","画面文字",138,70),("status","核对结果",118,85)):
            table.heading(name,text=text)
            table.column(name,width=size,minwidth=minimum,stretch=name=="source",anchor="w")
        table.grid(row=1,column=0,sticky="nsew")
        scroll = ttk.Scrollbar(right,orient="vertical",command=table.yview,style="Review.Vertical.TScrollbar")
        scroll.grid(row=1,column=1,sticky="ns")
        table.configure(yscrollcommand=scroll.set)
        table.bind("<<TreeviewSelect>>",self.select)
        self.detail_title = ttk.Label(right,text="原文与建议",foreground=c["muted"])
        self.detail_title.grid(row=2,column=0,sticky="w",pady=(11,5))
        self.detail = detail = tk.Text(right,width=1,height=4,wrap="char",padx=10,pady=8,spacing3=5,
            relief="flat",font=("Microsoft YaHei UI",10),bg=c["surface"],fg=c["ink"],highlightthickness=1,
            highlightbackground=c["border"],highlightcolor=c["accent_ink"],selectbackground=c["selection"],
            selectforeground=c["selection_text"])
        detail.grid(row=3,column=0,sticky="nsew")
        scroll = ttk.Scrollbar(right,orient="vertical",command=detail.yview,style="Review.Vertical.TScrollbar")
        scroll.grid(row=3,column=1,sticky="ns")
        detail.configure(yscrollcommand=scroll.set,state="disabled")
        detail.tag_configure("candidate",foreground=c["accent_ink"],font=("Microsoft YaHei UI",11,"bold"))
        detail.tag_configure("notice",foreground=c["muted"])
        self.progress = ttk.Progressbar(body,mode="determinate",maximum=1,style="Review.Horizontal.TProgressbar")
        self.progress.grid(row=2,column=0,sticky="ew",pady=(12,6))
        meter = ttk.Frame(body)
        meter.grid(row=3,column=0,sticky="ew")
        ttk.Label(meter,textvariable=self.counter,foreground=c["muted"]).pack(side="right",padx=(10,0))
        ttk.Label(meter,textvariable=self.status,width=1).pack(side="left",fill="x",expand=True)
        footer = ttk.Frame(body)
        footer.grid(row=4,column=0,sticky="ew",pady=(10,0))
        self.pause_button = ttk.Button(footer,text="暂停",command=self.pause)
        self.pause_button.pack(side="left")
        self.stop = ttk.Button(footer,text="取消",command=self.cancel)
        self.stop.pack(side="left",padx=(6,12))
        self.fill = ttk.Button(footer,text="填入编辑框",style="Save.TButton",command=self.transfer)
        if self.owner:
            self.fill.pack(side="right",padx=(6,0))
        self.fill.state(["disabled"])
        self.back = ttk.Button(footer,text="返回" if self.owner else "关闭",command=self.close)
        self.back.pack(side="right")
        if self.game:
            self.repeat = ttk.Button(footer,text="复验新图…",command=self.compare)
            self.repeat.pack(side="right",padx=(0,6))
            if self.story:
                self.locate = ttk.Button(footer,text="定位到剧情",command=self.jump)
                self.locate.pack(side="right",padx=(0,6))
            elif not self.owner:
                self.link = ttk.Button(footer,text="对照 Unity…",command=self.attach)
                self.link.pack(side="right",padx=(0,6))
        self.hint = tk.StringVar(w,value="只在本机复核，不会改动文件。")
        self.hint_label=ttk.Label(footer,textvariable=self.hint,foreground=c["muted"],width=1)
        self.hint_label.pack(side="left",fill="x",expand=True)


    def set_files(self, files):
        self.items = {str(p): f"{i}   {Path(p).name}" for i,p in enumerate(dict.fromkeys(files),1)}
        self.choices.configure(values=list(self.items.values()))
        self.reports.clear()
        self.failures.clear()
        self.digests.clear()
        self.bitmap = None
        self.compare_to = None

    def choose(self):
        if not self.busy and (files := pick_files(self.win)):
            self.set_files(files)
            self.start(list(self.items))

    def attach(self):
        if self.unity_root:
            self._switch(None)
            return
        path = filedialog.askdirectory(parent=self.win,title="选择这张截图对应的 Unity 游戏目录",mustexist=True)
        if not path:
            return
        from vision_unity import game_data
        try:
            game_data(Path(path))
        except (OSError,ValueError) as exc:
            self.hint.set(str(exc))
            return
        if self.busy:
            self.switch_to = Path(path)
            self.cancel()
            self.link.state(["disabled"])
        else:
            self._switch(Path(path))

    def _switch(self, root):
        self.unity_root = root
        self.switch_to = None
        self.link.configure(text="解除对照" if root else "对照 Unity…")
        self.set_files(list(self.items))
        self.start(list(self.items))

    def compare(self):
        if self.busy or self.current not in self.reports or self.bitmap is None:
            return
        path = pick_files(self.win,repeat=True)
        if path:
            self.compare_to = (path,self.reports[self.current],self.bitmap,self.digests[self.current])
            if path not in self.items:
                self.items[path] = f"{len(self.items)+1}   {Path(path).name}"
                self.choices.configure(values=list(self.items.values()))
            self.start([path])

    def jump(self):
        row = self.selected()
        if self.busy or not self.story or not row or not row.trace:
            return
        key = _story_key(row)
        if key and self.story.locate_screen_text(key):
            self.close()
        else:
            self.hint.set("此处没有对应的剧情行，可按上方资源和词典位置查找。")

    def prioritize(self):
        self.start(vr.review_priorities(self.targets))

    def recheck(self):
        if self.busy:
            return
        if self.game and not self.items:
            self.choose()
            return
        key = self.current
        if not self.game and key is not None and not self.targets[key].box:
            key = None
        if key in self.items:
            self.start([key])

    def _loading(self, keys, resume=False):
        if not resume:
            self.batch = list(keys)
            self.elapsed = self.hits_before = 0
        else:
            self.hits_before += self.session.hits
        self.offset = len(self.batch)-len(keys)
        self.pending = list(keys)
        self.started = time.monotonic()-self.elapsed
        self.phase = "准备本机复核"
        self.index = self.offset+1
        self.paused = False
        self.busy = True
        self._buttons()
        self.progress.configure(value=self.offset,maximum=len(self.batch))
        self._clock()

    def _buttons(self):
        for btn in [self.run, self.pick] if self.game else [self.run, self.whole]:
            btn.state(["disabled" if self.busy else "!disabled"])
        if self.game:
            self.repeat.state(["disabled" if self.busy or self.current not in self.reports else "!disabled"])
            if self.story:
                self.locate.state(["disabled"])
            elif not self.owner:
                self.link.state(["disabled" if self.busy and (self.unity_root or self.switch_to) else "!disabled"])
        if not self.game:
            self.priority.state(["disabled" if self.busy or not vr.review_priorities(self.targets) else "!disabled"])
        self.choices.configure(state="disabled" if self.busy else "readonly")
        self.pause_button.configure(text="继续" if self.paused else "暂停" if self.busy else "续查")
        if self.busy or self.pending:
            self.pause_button.pack(side="left",before=self.hint_label)
        else:
            self.pause_button.pack_forget()
        if self.busy:
            self.stop.pack(side="left",before=self.hint_label,padx=(6,12))
        else:
            self.stop.pack_forget()
        self.pause_button.state(["!disabled" if self.busy or self.pending else "disabled"])
        self.stop.state(["!disabled" if self.busy else "disabled"])
        self.fill.state(["disabled"])

    def start(self, keys, *, resume=False):
        if self.busy or not keys:
            return
        if self.game:
            self.win.title("截图查漏译  ·  " + (f"Unity  ·  {self.unity_root.name}" if self.unity_root else "Local AI"))
            self.detail_title.configure(text="画面与来源" if self.unity_root else "原文与建议")
            self.tree.heading("source",text="画面 → 译文或建议" if self.unity_root else "画面文字")
        self._loading(keys, resume)
        def emit(kind,key,value):
            self.events.put((kind,key,value))

        def notify(message):
            emit("phase",None,message)
        if self.unity_root:
            session = vision_service.Session(None,cache=self.cache,report=notify,unavailable="仅在本机对照")
        else:
            try:
                session = vision_service.for_review(self.cache,notify)
            except ValueError as exc:
                # Still offer local OCR and a read-only source comparison when no vision profile is active.
                session = vision_service.Session(None,cache=self.cache,report=notify,unavailable=str(exc))
        self.session = session
        compare = self.compare_to

        def inspect(key):
            if self.game:
                shot = vision_ocr.read_screenshot(key)
                emit("picture",key,(shot.digest,shot.image))
                report = vision_ocr.inspect_game(session,shot,self.state,preview=lambda r: emit("ocr",key,r),
                                                 unity_root=self.unity_root,unity_locked=self.unity_locked)
                if compare and key==compare[0]:
                    if shot.digest==compare[3]:
                        report.recheck = "同一张截图，未比较"
                    else:
                        vr.compare_screens(compare[1],compare[2],report,shot.image)
                return report
            if key is None:
                return vr.review_page(session,self.state,self.page)
            return vr.review_balloon(session,self.state,self.targets[key])

        self.worker = threading.Thread(target=run_queue,args=(session,list(keys),inspect,emit),daemon=True)
        self.worker.start()
        self.win.after(40,self.poll)

    def _clock(self):
        elapsed = time.monotonic()-self.started
        self.counter.set(f"{self.index}/{len(self.batch)}    已用 {elapsed:.1f} 秒")
        if self.paused:
            self.status.set("已暂停，可继续。" if self.phase == "已暂停" else "当前请求完成后暂停。")
        else:
            self.status.set(self.phase)

    def poll(self):
        while True:
            try:
                kind,key,value = self.events.get_nowait()
            except Empty:
                break
            if kind=="phase":
                self.phase = value
            elif kind=="picture":
                digest,self.bitmap = value
                self.digests[key] = digest
                self.caption.set(f"原图    {self.bitmap.width} × {self.bitmap.height}")
                self.paint()
            elif kind=="start":
                self.early_ocr = None
                self.index = self.offset+value
                self.reports.pop(key,None)
                self.failures.pop(key,None)
                self.show(key,starting=True)
            elif kind=="ocr" and key == self.current and not self.session.stopped.is_set():
                self.early_ocr = value
                self.render()
            elif kind in ("result","error"):
                self.early_ocr = None
                if kind=="result":
                    self.reports[key] = value
                else:
                    self.failures[key] = value
                self.pending.remove(key)
                self.progress.configure(value=len(self.batch)-len(self.pending))
                self.render()
            elif kind=="end":
                self.finish(value)
                return
        if self.session.stopped.is_set():
            self.phase = "正在停止，已完成的结果会保留…"
        self._clock()
        self.win.after(100,self.poll)

    def finish(self, cancelled):
        self.elapsed = time.monotonic()-self.started
        self.early_ocr = None
        self.busy = self.paused = False
        self._buttons()
        if self.closing:
            self.close()
            return
        if self.switch_to:
            self._switch(self.switch_to)
            return
        if not cancelled:
            self.compare_to = None
        # Count only settled entries in this queue. A cancelled rerun may have older results in the window.
        settled = self.batch[:len(self.batch)-len(self.pending)]
        completed = [key for key in settled if key in self.reports]
        errors = [key for key in settled if key in self.failures]
        if cancelled and self.pending:
            self.phase = f"已停止，保留 {len(completed)} 项结果，剩余 {len(self.pending)} 项可续查。"
        elif not completed:
            self.phase = self.failures.get(self.current,"本轮未完成，请重试。")
        else:
            partial = sum(bool(self.reports[k].partial) for k in completed)
            self.phase = (f"已核对 {len(completed)} 项" if not partial else
                          f"本轮 {len(completed)} 项，{partial} 项只有部分结果")
            if errors:
                self.phase += f"，未完成 {len(errors)} 项"
            hits = self.hits_before+self.session.hits
            if hits:
                self.phase += f"   ·   复用 {hits} 步"
            if len(self.batch)>1:
                total = sum(sum(r.suspect for r in self.reports[key].rows) for key in completed)
                self.phase += (f"   ·   发现 {total} 处疑点" if self.unity_root else
                               f"   ·   疑似漏译 {total} 处" if self.game else "   ·   从上方选择要看的框")
        self._clock()
        for i,key in enumerate(self.items):
            if key in self.failures:
                tag = "未完成"
            elif key in self.reports:
                report = self.reports[key]
                findings = sum(r.suspect for r in report.rows)
                if report.recheck:
                    tag = "复验"
                elif self.unity_root:
                    tag = f"{findings} 处疑点" if findings else "已查"
                elif report.partial:
                    tag = report.partial
                elif self.game:
                    tag = f"{findings} 处假名" if findings else "已查"
                elif key is not None and len(report.rows)==1:
                    tag = self.row_state(report.rows[0])
                else:
                    tag = "待核"
            else:
                tag = ""
            self.items[key] = (f"〔{tag}〕" if tag else "")+self.items[key].split("〕",1)[-1]
        self.choices.configure(values=list(self.items.values()))
        # After resuming, show a new concern before returning to one the user has already seen.
        recent = [key for key in settled[self.offset:] if key in self.reports]
        priority = [k for k in recent or completed if any(r.suspect or "识别分歧" in r.notes for r in self.reports[k].rows)]
        selected = (priority or recent or completed or errors or [self.current])[0]
        if selected in self.items:
            self.show(selected)

    def pause(self):
        if not self.busy:
            if self.pending:
                self.start(list(self.pending),resume=True)
            return
        self.paused = not self.paused
        if self.paused:
            self.session.pause()
        else:
            self.session.resume()
        self._buttons()
        self._clock()

    def cancel(self):
        if self.busy:
            self.paused = False
            self.session.cancel()
            self.pause_button.state(["disabled"])
            self.stop.state(["disabled"])
            self.status.set("正在停止…")

    def show(self,key,starting=False):
        self.current = key
        self.choices.current(list(self.items).index(key))
        self.focused.set(not self.game and key is not None)
        image_path = key if self.game else self.state.pages[self.page]["path"]
        if self.game:
            self.bitmap = None
        try:
            if self.game and not starting and key in self.digests:
                shot = vision_ocr.read_screenshot(key)
                if self.digests[key] != shot.digest:
                    raise ValueError("截图已有变化，请重新检查。")
                self.bitmap = shot.image
            if not self.game and self.bitmap is None:
                with Image.open(image_path) as im:
                    self.bitmap = im.convert("RGB")
        except (OSError,ValueError,Image.DecompressionBombError) as exc:
            self.failures[key] = str(exc)
            self.reports.pop(key,None)
        self.caption.set("原图    "+(Path(image_path).name if image_path else ""))
        if self.game:
            self.repeat.state(["disabled" if self.busy or key not in self.reports else "!disabled"])
        self.render()

    def target(self):
        return self.targets[self.current] if not self.game and self.current is not None else None

    def row_state(self, row):
        return _state(row, self.owner.drafts if self.owner else ())

    def render(self):
        self.tree.delete(*self.tree.get_children())
        report = self.reports.get(self.current) or self.early_ocr
        self.rows = report.rows if report else []
        if report:
            if self.early_ocr is not None:
                stage = "正在对照词典" if self.unity_root else "正在看图核对"
                self.summary.set(f"本机初识别 {len(self.rows)} 处，"+stage)
            elif self.game:
                count = sum(r.suspect for r in self.rows)
                label = f"疑似漏译 {count} 处" if count else "未发现含假名的文字"
                if self.unity_root:
                    assets = sum(bool(r.trace and r.trace.button) for r in self.rows)
                    label = f"疑点 {count} 处   ·   定位到 {assets} 张按钮贴图"
                    buttons=sum(r.kind=="文字按钮" for r in self.rows)
                    if buttons:
                        label+=f"、{buttons} 处文字按钮"
                if report.highlight:
                    label += f"   ·   第 {report.highlight} 项蓝底"
                self.summary.set(report.recheck or (report.partial+"   ·   " if report.partial else "")+label)
            elif self.current is None:
                self.summary.set((report.partial or "整页对照")+"   ·   未定位的文字只供参考")
            else:
                self.summary.set(f"{self.target().kind}   ·   "+(self.row_state(self.rows[0]) if self.rows else "未读到文字"))
            for i,row in enumerate(self.rows):
                status = "核对中" if self.early_ocr is not None else self.row_state(row)
                self.tree.insert("","end",iid=str(i),values=(row.kind,list_text(row),status))
            if self.rows:
                initial = next((i for i,r in enumerate(self.rows) if r.change),
                               next((i for i,r in enumerate(self.rows) if r.suspect),0))
                self.tree.selection_set(str(initial))
                self.tree.see(str(initial))
        else:
            self.summary.set("本项未完成" if self.current in self.failures else "核对画面和原文")
        self.select()


    def selected(self):
        selection = self.tree.selection()
        return self.rows[int(selection[0])] if selection and int(selection[0]) < len(self.rows) else None

    def select(self,_event=None):
        row, target = self.selected(), self.target()
        report = self.reports.get(self.current)
        self.detail.configure(state="normal")
        self.detail.delete("1.0","end")
        info = []
        if row and self.early_ocr is not None:
            info.append("OCR    "+row.ocr)
            info.append("提示    可先点选文字查看位置。核对完成前不能填入译文。")
        elif row:
            original = target.row if target else None
            if not self.game and self.current is None:
                index = int(self.tree.selection()[0])
                original = self.targets[index].row if index < len(self.targets) else None
            info.append(describe_finding(row,original))
        elif self.current in self.failures:
            info.append(self.failures[self.current])
        elif report:
            info.append("没有读到可核对的文字。请对照原图。")
        elif target:
            info.append("OCR    "+(target.source or "未读出原文"))
            if target.row:
                info.append("现译    "+(target.row["translation"] or "未翻译"))
            if target.reasons:
                info.append("提示    "+" · ".join(target.reasons))
            if not target.box:
                info.append("该记录没有坐标，按“核对整页”查看原图读数。")
        elif self.busy:
            info.append("正在本机读取，不会写入译表或记忆。")
        if report and report.notices:
            notices = list(dict.fromkeys(report.notices))
            if report.partial or not self.game and self.current is None:
                info = notices + info
            else:
                info.extend(notices)
        for s in "\n".join(info).splitlines():
            tag = "candidate" if s.startswith(("建议    ","对照    ","复验    ")) else "notice" if s.startswith(("提示","位置","画面参考")) else ""
            self.detail.insert("end",s+"\n",tag)
        self.detail.configure(state="disabled")
        safe = bool(self.owner and row and row.can_fill and not self.busy)
        if self.story:
            available = not self.busy and _story_key(row) in self.story.screen_keys
            self.locate.state(["!disabled" if available else "disabled"])
        if safe and row.target_id in self.owner.drafts:
            safe = False
            self.hint.set("该处已有草稿，已保留。")
        elif safe:
            self.hint.set("填入后仍可编辑，确认前不会保存。")
        elif row and row.unchanged:
            self.hint.set("与现译一致。请核对正在运行的游戏副本。" if self.game else "与现译一致，无需重复改译。")
        elif self.unity_root:
            self.hint.set("Unity 只读对照 · 不启动游戏，不改词典或贴图。")
        elif not self.owner:
            self.hint.set("独立截图仅供核对，不改动游戏。")
        elif self.game:
            self.hint.set("按事件核对，不会操作游戏。")
        elif self.current is None:
            self.hint.set("整页只作对照。选原框后可单独复核。")
        elif target and target.row and target.row.get("ocr_record"):
            self.hint.set("原框号重复或缺失。请按记录位置核对原图。")
        elif target and not target.row:
            self.hint.set("这个位置没有可写入的原框，仅供对照。")
        else:
            self.hint.set("有分歧时保留两种读法，请对照原图。")
        self.fill.state(["!disabled" if safe else "disabled"])
        self.paint()

    def resize(self,_event=None):
        if self.paint_timer:
            self.win.after_cancel(self.paint_timer)
        self.paint_timer = self.win.after(55,self.paint)

    def paint(self):
        if self.paint_timer:
            self.win.after_cancel(self.paint_timer)
            self.paint_timer = None
        c = self.canvas
        c.delete("all")
        if self.bitmap is None:
            self.photo = None
            return
        w,h = max(1,c.winfo_width()-4),max(1,c.winfo_height()-4)
        selected, target = self.selected(), self.target()
        box = selected.box if selected else target.box if target else None
        image = self.bitmap
        x0=y0=0
        if box and self.focused.get():
            region = focus_region(box, image.size, (w,h))
            x0,y0 = region[:2]
            image = image.crop(region)
        self.scale = scale = min(w/image.width,h/image.height,6)
        size = (max(1,round(image.width*scale)),max(1,round(image.height*scale)))
        x,y = 2+(w-size[0])//2,2+(h-size[1])//2
        self.ox,self.oy = x-x0*scale,y-y0*scale
        self.photo = ImageTk.PhotoImage(image.resize(size,Image.Resampling.LANCZOS),master=self.win)
        c.create_image(x,y,image=self.photo,anchor="nw")
        if not self.focused.get():
            for row in self.rows:
                if row.box and row.box != box:
                    a,b,d,e=row.box
                    c.create_rectangle(self.ox+a*scale,self.oy+b*scale,self.ox+d*scale,self.oy+e*scale,
                                       outline="#29C8BF",width=1,dash=(4,3))
        if box:
            a,b,d,e=box
            bounds = (self.ox+a*scale-2,self.oy+b*scale-2,self.ox+d*scale+2,self.oy+e*scale+2)
            c.create_rectangle(*bounds,outline="#233037",width=4)
            c.create_rectangle(*bounds,outline="#FFB33B",width=2)

    def pick_box(self,event):
        if self.bitmap is None or not self.rows:
            return
        x,y = (event.x-self.ox)/self.scale,(event.y-self.oy)/self.scale
        for i,row in enumerate(self.rows):
            if row.box:
                l,t,r,b = row.box
                if l<=x<=r and t<=y<=b:
                    self.tree.selection_set(str(i))
                    self.tree.see(str(i))
                    break

    def transfer(self):
        row = self.selected()
        if self.busy or not self.owner or not row or not row.can_fill:
            return
        owner = self.owner
        try:
            if self.game:
                shot = vision_ocr.Screenshot(Path(self.current),self.digests[self.current],self.bitmap)
                shot.check_current()
            original = vr.fill_target(self.state,row,owner.drafts)
            key = original["id"]
            if self.game and key not in owner.displayed:
                if owner.search.get():
                    owner.search.set("")
                    if owner.filter_after:
                        owner.root.after_cancel(owner.filter_after)
                        owner.filter_after = None
                owner.mode.set("全部")
            if key not in owner.displayed:
                raise ValueError("原位置已不在当前列表，请返回后重新核对。")
            owner.tree.selection_set(key)
            owner.tree.see(key)
            owner.select()
            owner.fill_example(row.candidate)
            self.close()
            owner.editor.focus_set()
        except (OSError,ValueError) as exc:
            self.status.set(str(exc))
            self.fill.state(["disabled"])

    def close(self):
        if self.busy:
            self.closing = True
            self.cancel()
            return
        if self.paint_timer:
            self.win.after_cancel(self.paint_timer)
        if self.owner:
            self.owner.busy = False
            self.owner.vision_dialog = None
        if self.owner or self.story:
            self.win.grab_release()
        self.bitmap = self.photo = None
        self.win.destroy()


def open_game(owner):
    if owner.busy:
        return
    files = pick_files(owner.root)
    if files:
        owner.keep_draft()
        owner.select()
        owner.vision_dialog = VisionWindow(owner,files=files)


def open_image(owner, extra=None):
    if owner.busy or not owner.page.get():
        return
    page = owner.page.get()
    owner.select()
    selected = owner.editing
    targets = vr.comic_targets(owner.state,page)
    if extra is not None:
        key = next((i for i,t in enumerate(targets) if t.box == extra and not t.row),None)
    else:
        key = next((i for i,t in enumerate(targets) if selected and t.row and t.row["id"]==selected["id"]),None)
    owner.vision_dialog = VisionWindow(owner,page=page,key=key)


def standalone():
    root = tk.Tk()
    root.withdraw()
    files = pick_files(root)
    if not files:
        root.destroy()
        return
    VisionWindow(None,files=files,root=root)
    root.deiconify()
    root.mainloop()


if __name__ == "__main__" and sys.argv[1:] == ["--game"]:
    standalone()
