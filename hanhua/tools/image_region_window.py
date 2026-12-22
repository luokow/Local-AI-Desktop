"""Manual region correction and per-work style selection for the existing image review."""
from __future__ import annotations

from queue import Empty, Queue
import threading
import time
import tkinter as tk
from tkinter import messagebox, ttk

from PIL import Image, ImageTk

from image_regions import ALIGNS, DEFAULT, DIRECTIONS, FONTS, MASKS, style_values, valid_box
from memory_window import compact, place


def _dialog(owner, title, size, minimum):
    win = tk.Toplevel(owner.root)
    win.title(title)
    win.transient(owner.root)
    win.configure(bg=owner.theme["canvas"])
    win.minsize(*minimum)
    win.geometry(f"{min(size[0],win.winfo_screenwidth()-55)}x{min(size[1],win.winfo_screenheight()-90)}")
    win.grab_set()
    return win


def _edit(parent, colors, lines):
    return tk.Text(parent, height=lines, wrap="word", width=1, padx=7, pady=5, undo=True,
                   font=("Microsoft YaHei UI", 10), bg=colors["surface"], fg=colors["ink"],
                   insertbackground=colors["ink"], highlightcolor=colors["accent_ink"],
                   highlightbackground=colors["border"], relief="flat", highlightthickness=1,
                   selectbackground=colors["selection"], selectforeground=colors["selection_text"])


def _key(mapping, value):
    return next(k for k, v in mapping.items() if v == value)


def _nearby_glyph(first, second):
    """Two similarly sized outlines can support a horizontal or vertical text run."""
    spans = []
    for axis in (0,1):
        a,b = first[axis],first[axis+2]
        c,d = second[axis],second[axis+2]
        unit = min(b-a,d-c)
        if unit < .55*max(b-a,d-c):
            return False
        spans.append((min(b,d)-max(a,c))/unit)
    return max(spans) >= .55 and -.7 <= min(spans) <= .45


class ComicDialog:
    """Keep both readings and the existing draft separate until a deliberate choice."""
    def __init__(self, region, area, result):
        from manga_detail import visible
        self.region, self.area, self.result = region, area, result
        self.win = win = tk.Toplevel(region.win)
        win.title("漫画复读  ·  " + result["status"])
        win.transient(region.win)
        win.minsize(550, 390)
        win.geometry(f"{min(738, win.winfo_screenwidth()-56)}x{min(532, win.winfo_screenheight()-90)}")
        win.protocol("WM_DELETE_WINDOW", self.close)
        win.bind("<Escape>", lambda _: self.close())
        colors = region.owner.theme
        body = ttk.Frame(win, padding=(16, 12))
        body.pack(fill="both", expand=True)
        body.columnconfigure((0, 1), weight=1, uniform="reading")
        body.rowconfigure(1, weight=2)
        body.rowconfigure(3, weight=1)
        ttk.Label(body, text="原图选区    ·    " + result["status"],
                  font=("Microsoft YaHei UI", 12, "bold")).grid(row=0, columnspan=2, sticky="w")
        crop = visible(region.original.crop(area))
        canvas = tk.Canvas(body, height=85, width=1, bg=colors["surface"],
                           highlightbackground=colors["border"], highlightthickness=1)
        canvas.grid(row=1, columnspan=2, sticky="nsew", pady=(8, 10))

        def draw(event):
            scale = min(4, (event.width-10)/crop.width, (event.height-10)/crop.height)
            size = (max(1, round(crop.width*scale)), max(1, round(crop.height*scale)))
            self.image = ImageTk.PhotoImage(crop.resize(size, Image.Resampling.LANCZOS), master=win)
            canvas.delete("all")
            canvas.create_image(event.width//2, event.height//2, image=self.image)

        canvas.bind("<Configure>", draw)
        choice = result.get("choice")
        self.concealed = bool((not result["supported"] and result["comic"]) or result.get("hayai_reading"))
        standard_label = "普通识字  ·  竖排从右到左" if result.get("vertical") else "普通识字"
        for col, (label, key) in enumerate(((standard_label, "standard"), ("漫画复读", "comic"))):
            ttk.Label(body, text=label, foreground=colors["muted"]).grid(row=2, column=col, sticky="w")
            box = _edit(body, colors, 3)
            box.grid(row=3, column=col, sticky="nsew", padx=(0, 6) if not col else (6, 0), pady=(4, 8))
            if key == "comic":
                self.comic_box = box
            box.insert("1.0", "缺少印证，已收起推测。" if key=="comic" and self.concealed and not result["supported"]
                       else result[key] or "未读到文字")
            if choice:
                index = choice[key][0]
                box.tag_configure("difference", background=colors["selection"],
                                  foreground=colors["selection_text"], underline=True)
                box.tag_add("difference", f"1.0+{index}c", f"1.0+{index+1}c")
                box.see(f"1.0+{index}c")
            box.configure(state="disabled", wrap="char")
        current = compact(region.source_before) or "空白"
        ttk.Label(body, text="当前原文    " + current, width=1).grid(row=4, columnspan=2, sticky="ew")
        advice = ("请核对小字和标点。采用后只填入原文栏，译文保持原样。"
                  if result["supported"] else "两种读数相互印证的字太少或读数异常。请看原图手动填写。")
        if choice:
            advice = "两边有一个字不同。对照原图选字，下方按钮会把对应的整段读数填入原文栏。"
        ttk.Label(body, text=advice, foreground=colors["muted"], wraplength=508).grid(
            row=5, columnspan=2, sticky="w", pady=(5, 10))
        actions = ttk.Frame(body)
        actions.grid(row=6, columnspan=2, sticky="ew")
        if self.concealed:
            self.reveal = ttk.Button(actions,text="查看推测",command=self.toggle_guess)
            self.reveal.pack(side="left")
        choices = ttk.Frame(actions)
        choices.pack(side="right")
        self.keep = ttk.Button(choices, text="保留原文", command=self.close)
        self.keep.pack(side="left")
        if choice:
            self.ordinary = ttk.Button(choices, text=f"普通「{choice['standard'][1]}」",
                                       command=lambda:self.use("standard"))
            self.ordinary.pack(side="left", padx=(9, 0))
        self.adopt = ttk.Button(choices, text=f"漫画「{choice['comic'][1]}」" if choice else "采用漫画读数",
                                style="TButton" if choice else "Save.TButton", command=lambda:self.use("comic"))
        self.adopt.pack(side="left", padx=(9, 0))
        if not result["supported"]:
            self.adopt.state(["disabled"])
        win.grab_set()
        self.keep.focus_set()

    def toggle_guess(self):
        self.concealed = not self.concealed
        self.comic_box.configure(state="normal")
        if self.result["supported"]:
            # Preserve highlighted character offsets and the original adoption target.
            self.comic_box.delete("1.0+%dc" % len(self.result["comic"]), "end")
        else:
            self.comic_box.delete("1.0","end")
            self.comic_box.insert("1.0","缺少印证，已收起推测。" if self.concealed else self.result["comic"])
        if not self.concealed and self.result.get("hayai_reading"):
            self.comic_box.insert("end", "\n另读（待核）　" + self.result["hayai_reading"])
        self.comic_box.configure(state="disabled")
        self.reveal.configure(text="查看推测" if self.concealed else "收起推测")

    def use(self, key):
        if not self.result["supported"] or (key!="comic" and (key!="standard" or not self.result.get("choice"))):
            return
        self.close()
        if self.region.selection_current(self.area):
            self.region.source.delete("1.0", "end")
            self.region.source.insert("1.0", self.result[key])
            self.region.offer_link()
            self.region.status.set("已填入原文栏。请核对原文和译文，尚未保存。")

    def close(self):
        self.region.comparison = None
        self.win.destroy()
        self.region.win.grab_set()
        self.region.status.set("已保留当前原文和译文。")


class RegionWindow:
    def __init__(self, owner, page, *, hint=None, row=None):
        self.owner, self.state, self.page = owner, owner.state, page
        self.info, self.row = self.state.pages[page], row
        with Image.open(self.info["path"]) as im:
            self.original = im.convert("RGBA")
        self.rendered = None
        self.win = win = _dialog(owner, ("调整手框" if row else "补文字框与局部修图")+"  ·  "+page,
                                (1090,710), (788,555))
        c = owner.theme
        win.protocol("WM_DELETE_WINDOW", self.close)
        win.bind("<Escape>", lambda _:self.close())
        self.ready = False
        self.results, self.stop = Queue(), threading.Event()
        self.comparison = self.reader = None
        self.win.bind("<Destroy>", self.dispose, add="+")
        self.busy = False
        self.box = None
        self.drag = None
        self.zoom, self.scale, self.ox, self.oy = 1, 1, 0, 0
        self.timer = None
        self.original_opts = self.state.region_options(page)
        self.options = []
        self.ref = None
        self.fixed_ref = False
        self.selected_option = None
        self.initial_source = ""
        self.action, self.view = tk.StringVar(value="translate"), tk.StringVar(value="原图")
        self.tips, self.status, self.pick = (tk.StringVar() for _ in range(3))
        self.preset = tk.StringVar(value="默认")
        self.mask = tk.StringVar(value=MASKS["auto"])
        self.coords = [tk.StringVar() for _ in range(4)]
        body = ttk.Frame(win,padding=(15,12))
        body.pack(fill="both",expand=True)
        body.columnconfigure(0,weight=1)
        body.rowconfigure(1,weight=1)
        top = ttk.Frame(body)
        top.grid(row=0,column=0,columnspan=2,sticky="ew",pady=(0,9))
        ttk.Label(top,text="调整手框" if row else "补文字框与局部修图",
                  font=("Microsoft YaHei UI",14,"bold")).pack(side="left",padx=(0,18))
        for label in ("原图","成品"):
            ttk.Radiobutton(top,text=label,variable=self.view,value=label,command=self.paint).pack(side="left",padx=3)
        self.scan_button=ttk.Button(top,text="本机找框",command=self.scan)
        self.scan_button.pack(side="right")
        for label,factor in [("适应",0),("－",.8),("＋",1.25)]:
            ttk.Button(top,text=label,width=4 if not factor else 2,command=lambda f=factor:self.zoom_by(f)).pack(
                side="right",padx=(0,4))
        left=ttk.Frame(body)
        left.grid(row=1,column=0,sticky="nsew",padx=(0,14))
        left.columnconfigure(0,weight=1)
        left.rowconfigure(0,weight=1)
        self.canvas=canvas=tk.Canvas(left,width=1,height=1,highlightthickness=0,bg=c["raised"],cursor="crosshair")
        canvas.grid(row=0,column=0,sticky="nsew")
        sx=ttk.Scrollbar(left,orient="horizontal",command=canvas.xview)
        sy=ttk.Scrollbar(left,orient="vertical",command=canvas.yview)
        sx.grid(row=1,column=0,sticky="ew")
        sy.grid(row=0,column=1,sticky="ns")
        canvas.configure(xscrollcommand=sx.set,yscrollcommand=sy.set)
        canvas.bind("<Configure>",self.resize)
        canvas.bind("<ButtonPress-1>",self.press)
        canvas.bind("<B1-Motion>",self.motion)
        canvas.bind("<ButtonRelease-1>",self.release)
        canvas.bind("<ButtonPress-2>",lambda e:canvas.scan_mark(e.x,e.y))
        canvas.bind("<B2-Motion>",lambda e:canvas.scan_dragto(e.x,e.y,gain=1))
        canvas.bind("<MouseWheel>",lambda e:self.zoom_by(1.25 if e.delta>0 else .8))
        ttk.Label(left,textvariable=self.tips,foreground=c["muted"],width=1).grid(
            row=2,column=0,columnspan=2,sticky="ew",pady=(6,0))
        line=ttk.Frame(left)
        line.grid(row=3,column=0,columnspan=2,sticky="ew",pady=(7,0))
        for ix,title in enumerate(("左","上","右","下")):
            ttk.Label(line,text=title).pack(side="left",padx=(2,3))
            entry=ttk.Entry(line,textvariable=self.coords[ix],width=5)
            entry.pack(side="left",padx=(0,4))
            entry.bind("<Return>",lambda _:self.update_box())
        ttk.Button(line,text="定位",command=self.update_box).pack(side="left",padx=2)
        right=ttk.Frame(body,width=305)
        right.grid(row=1,column=1,sticky="nsew")
        right.columnconfigure(0,weight=1,minsize=301)
        right.rowconfigure(5,weight=1)
        right.rowconfigure(7,weight=1)
        modes=ttk.Frame(right)
        modes.grid(row=0,column=0,sticky="ew")
        for label,action in [("补文字","translate"),("只擦字","clean"),("恢复原画","restore")]:
            ttk.Radiobutton(modes,text=label,variable=self.action,value=action,command=self.mode).pack(side="left",padx=(0,10))
        ttk.Label(right,text="旧记录与本机候选",foreground=c["muted"]).grid(row=1,column=0,sticky="w",pady=(11,4))
        self.choose = ttk.Combobox(right,textvariable=self.pick,width=20,state="readonly")
        self.choose.grid(row=2,column=0,sticky="ew")
        self.choose.bind("<<ComboboxSelected>>",self.pick_option)
        info=ttk.Frame(right)
        info.grid(row=4,column=0,sticky="ew",pady=(10,4))
        ttk.Label(info,text="框内原文",foreground=c["muted"]).pack(side="left")
        self.read_button=ttk.Button(info,text="识别选区",command=lambda:self.scan(crop=True))
        self.read_button.pack(side="right")
        self.comic_button=ttk.Button(info,text="漫画复读",command=lambda:self.scan(crop=True,comic=True))
        self.comic_button.pack(side="right",padx=(0,5))
        self.source=_edit(right,c,2)
        self.source.grid(row=5,column=0,sticky="nsew")
        target_bar=ttk.Frame(right)
        target_bar.grid(row=6,column=0,sticky="ew",pady=(8,4))
        ttk.Label(target_bar,text="译文可留空，稍后本地翻译",foreground=c["muted"]).pack(side="left")
        self.lookup_button=ttk.Button(target_bar,text="填入旧译",command=self.lookup)
        self.lookup_button.pack(side="right")
        self.target=_edit(right,c,2)
        self.target.grid(row=7,column=0,sticky="nsew")
        settings=ttk.Frame(right)
        settings.grid(row=8,column=0,sticky="ew",pady=(10,0))
        settings.columnconfigure(1,weight=1)
        ttk.Label(settings,text="作品样式").grid(row=0,column=0,sticky="w",padx=(0,10))
        self.style_pick=ttk.Combobox(settings,textvariable=self.preset,state="readonly",width=15)
        self.style_pick.grid(row=0,column=1,sticky="ew")
        self.style_pick.bind("<<ComboboxSelected>>",self.pick_preset)
        ttk.Label(settings,text="擦字范围").grid(row=1,column=0,sticky="w",pady=(7,0))
        self.mask_pick=ttk.Combobox(settings,textvariable=self.mask,values=list(MASKS.values()),state="readonly",width=15)
        self.mask_pick.grid(row=1,column=1,sticky="ew",pady=(7,0))
        bottom=ttk.Frame(body)
        bottom.grid(row=2,column=0,columnspan=2,sticky="ew",pady=(12,0))
        self.save_button=ttk.Button(bottom,text="确认调整" if row else "确认补框",style="Save.TButton",command=self.save)
        self.save_button.pack(side="right",padx=(5,0))
        self.translate=ttk.Button(bottom,text="补框并本地翻译",command=lambda:self.save(retry=True))
        self.translate.pack(side="right",padx=(5,0))
        ttk.Button(bottom,text="取消",command=self.close).pack(side="right",padx=(5,0))
        self.abort=ttk.Button(bottom,text="停止识字",command=self.stop.set)
        ttk.Label(bottom,textvariable=self.status,width=1,foreground=c["muted"]).pack(side="left",fill="x",expand=True)
        self.status.set("拖框圈住原字和描边，或点虚线框。确认后还需要预览、写入。")
        self.set_options([])
        self.presets = {"默认": None}
        for key, value in self.state.state.get("style_presets",{}).items():
            self.presets["本作 · "+key]=value
        if row:
            self.ref=row.get("reference")
            self.fixed_ref=True
            self.action.set(row.get("action_type","translate"))
            if row.get("style"):
                self.presets["沿用当前样式"]=row["style"]
                self.preset.set("沿用当前样式")
                self.mask.set(MASKS[row["style"].get("mask","auto")])
            self.set_box(row["box"])
            if self.action.get()=="translate":
                self.source.insert("1.0",row["source"])
                self.target.insert("1.0",row["translation"])
        elif hint:
            match=next((i for i,opt in enumerate(self.options,1) if hint.get("ref") and opt["ref"]==hint["ref"]),None)
            if match:
                self.choose.current(match)
                self.pick_option()
            else:
                self.fill(hint)
        self.style_pick.configure(values=list(self.presets))
        self.ready=True
        if row:
            self.scan_button.state(["disabled"])
        self.mode()
        self.win.after_idle(self.paint)

    def mode(self):
        text=self.action.get()=="translate"
        self.source.configure(state="normal" if text else "disabled")
        self.target.configure(state="normal" if text else "disabled")
        self.choose.configure(state="readonly" if text and not self.row else "disabled")
        self.style_pick.configure(state="readonly" if text else "disabled")
        self.mask_pick.configure(state="disabled" if self.action.get()=="restore" else "readonly")
        self.read_button.state(["!disabled" if text and not self.busy else "disabled"])
        self.comic_button.state(["!disabled" if text and not self.busy else "disabled"])
        self.lookup_button.state(["!disabled" if text and not self.busy else "disabled"])
        self.translate.state(["!disabled" if text and not self.busy and not self.row else "disabled"])
        self.save_button.configure(text=("确认调整" if self.row else "确认补框") if text else "确认选区")
        if not text:
            self.status.set("只恢复此范围的原图像素。" if self.action.get()=="restore" else "仅用本机 LaMa 擦字。整框擦除会同时重画框内底图。")
        elif self.ready:
            self.status.set(self.selection_tip())

    def lookup(self):
        if self.target.get("1.0","end-1c").strip():
            self.status.set("已有译文，未覆盖。如需旧译，请先清空译文。")
            return
        try:
            old=self.state.old_translation(self.source.get("1.0","end-1c"))
            if old:
                self.target.insert("1.0",old)
                self.status.set("已填入旧译候选，请核对这处语境。")
            else:
                self.status.set("没有可用的同句旧译。可先补框再用本地模型翻译。")
        except (OSError, ValueError) as exc:
            self.status.set(str(exc))

    def pick_preset(self,_event=None):
        style=self.presets[self.preset.get()] or DEFAULT
        self.mask.set(MASKS[style.get("mask","auto")])

    def set_options(self,found):
        # A single bright contour can be a motion mark, or a genuine one-letter effect.
        # Preserve it in the list without painting a box (or intercepting clicks) by default.
        bright=[r for r in found if "light_position" in r.get("reasons",())]
        quiet,regular=[],[]
        for opt in found:
            if ("light_position" in opt.get("reasons",()) and
                    not any(other is not opt and _nearby_glyph(opt["box"],other["box"]) for other in bright)):
                quiet.append(dict(opt,list_only=True))
            else:
                regular.append(opt)
        self.options=self.original_opts+regular+quiet
        labels=["手动填写"]
        for opt in self.options:
            kind={"extra":"补检","unlocated":"缺坐标","ocr":"本机"}[opt["kind"]]
            if "comic_position" in opt.get("reasons",()):
                kind="漫画定位"
            if "light_position" in opt.get("reasons",()):
                kind="零散笔画" if opt.get("list_only") else "浅字定位"
            if "edge_text" in opt.get("reasons",()):
                kind="边缘待核"
            desc=compact(opt['source'])[:34] or "请核对原图"
            labels.append(f"{kind} {opt['index']}   ·   {desc}")
        self.choose.configure(values=labels)
        self.restore_selection()
        return len(quiet)

    def restore_selection(self):
        index=next((i for i,opt in enumerate(self.options,1) if opt==self.selected_option),0)
        self.choose.current(index)

    def fill(self,option):
        self.selected_option=option
        self.initial_source=option.get("source") or ""
        self.ref=option.get("ref")
        self.fixed_ref=bool(self.ref)
        self.source.delete("1.0","end")
        self.source.insert("1.0",option.get("source") or "")
        self.target.delete("1.0","end")
        self.set_box(option.get("box"))
        if option.get("box"):
            self.center()
        self.offer_link()
        if not self.ref:
            self.status.set(self.selection_tip())

    def selection_tip(self):
        option=self.selected_option or {}
        if option.get("list_only"):
            return "这可能是动作线或单个字。请看原图辨认，必要时重新拖框。"
        if "light_position" in option.get("reasons",()):
            return "可能只框到浅色笔画。请圈住整句，再点“漫画复读”。"
        if "edge_text" in option.get("reasons",()) or option.get("kind")=="边缘文字待核":
            return "和已有框边缘相交。请调整边界，避免擦到邻字。"
        if "comic_position" in option.get("reasons",()) or option.get("kind")=="漫画字位待核":
            return "只找到了疑似文字的位置。请框住一处文字，点“漫画复读”。"
        return "拖框圈住原字和描边，或点虚线框。确认后还需预览、写入。"

    def offer_link(self):
        source=self.source.get("1.0","end-1c").strip()
        matches=[o for o in self.original_opts if o["source"]==source and o["kind"]=="unlocated"]
        if not self.fixed_ref:
            self.ref=None
        if source and not self.ref and len(matches)==1:
            self.ref=matches[0]["ref"]
            self.status.set(f"对应缺坐标记录 {matches[0]['index']}。请核对画面和原文后确认。")
        else:
            self.status.set("请核对选区与原文，必要时直接修改。")

    def pick_option(self,_event=None):
        index=self.choose.current()
        option=self.options[index-1] if index>0 else {}
        if self.ready and option==self.selected_option and index>0:
            return
        if self.ready and (self.target.get("1.0","end-1c").strip()
                           or self.source.get("1.0","end-1c")!=self.initial_source
                           or self.box and self.box!=(self.selected_option or {}).get("box")):
            if not messagebox.askyesno("切换候选","切换会清除这个框尚未确认的编辑。仍要切换吗？",
                                       default="no",parent=self.win):
                self.restore_selection()
                return
        self.fill(option)

    def set_box(self,box):
        self.box=list(box) if valid_box(box,self.original.size) else None
        for i,var in enumerate(self.coords):
            var.set(str(self.box[i]) if self.box else "")
        if self.ready:
            self.mark()

    def read_box(self):
        try:
            box=[int(v.get()) for v in self.coords]
        except ValueError:
            box=None
        if not valid_box(box,self.original.size):
            raise ValueError("请在画面内拖出选区，或填写有效的左、上、右、下坐标。")
        return box

    def update_box(self):
        try:
            self.set_box(self.read_box())
            self.center()
        except ValueError as exc:
            self.status.set(str(exc))

    def resize(self,_event=None):
        if self.timer:
            self.win.after_cancel(self.timer)
        self.timer=self.win.after(60,self.paint)

    def zoom_by(self,factor):
        self.zoom=min(16,max(1,self.zoom*factor)) if factor else 1
        self.paint()
        self.center()

    def center(self):
        if not self.box or not self.ready:
            return
        x,y,r,b=self.box
        for mid,extent,viewport,move in ((x+r,self.original.width,self.canvas.winfo_width(),self.canvas.xview_moveto),
                                         (y+b,self.original.height,self.canvas.winfo_height(),self.canvas.yview_moveto)):
            move(max(0,(mid*self.scale/2-viewport/2)/max(1,extent*self.scale)))

    def paint(self):
        if self.timer:
            self.win.after_cancel(self.timer)
            self.timer=None
        image=self.original
        if self.view.get()=="成品":
            if not self.rendered:
                try:
                    with Image.open(self.info["dest"]) as src:
                        if src.size!=self.original.size:
                            raise ValueError("成品尺寸与原图不同。")
                        self.rendered=src.convert("RGBA")
                except (OSError,ValueError) as exc:
                    self.view.set("原图")
                    self.status.set(str(exc))
            image=self.rendered or image
        cw,ch=max(1,self.canvas.winfo_width()),max(1,self.canvas.winfo_height())
        self.scale=min(min(cw/image.width,ch/image.height)*self.zoom,6400/max(image.size),
                       (16000000/(image.width*image.height))**.5)
        w,h=max(1,round(image.width*self.scale)),max(1,round(image.height*self.scale))
        self.ox,self.oy=max(0,(cw-w)//2),max(0,(ch-h)//2)
        self.canvas.delete("all")
        self.photo=ImageTk.PhotoImage(image.resize((w,h),Image.Resampling.LANCZOS))
        self.canvas.create_image(self.ox,self.oy,image=self.photo,anchor="nw")
        self.canvas.configure(scrollregion=(0,0,max(cw,w),max(ch,h)))
        self.mark()

    def mark(self):
        self.canvas.delete("overlay")
        def rect(box,ink,width,dash=()):
            x,y,r,b=box
            self.canvas.create_rectangle(self.ox+x*self.scale,self.oy+y*self.scale,
                self.ox+r*self.scale,self.oy+b*self.scale,outline=ink,width=width,dash=dash,tags="overlay")
        for row in self.owner.displayed.values():
            if not self.row or row["id"]!=self.row["id"]:
                rect(row["box"],"#2BB8B2",1)
        if not self.row:
            for opt in self.options:
                if opt["box"] and not opt.get("list_only"):
                    rect(opt["box"],"#FFBC55",2,(5,4))
        if self.box:
            rect(self.box,"#101818",4)
            rect(self.box,"#6CFFE1",2)
        area=f"    {self.box[2]-self.box[0]} × {self.box[3]-self.box[1]} 像素" if self.box else ""
        self.tips.set(f"{self.scale:.0%}   ·   滚轮缩放，中键平移{area}")

    def point(self,event,*,clamp=False):
        x=(self.canvas.canvasx(event.x)-self.ox)/self.scale
        y=(self.canvas.canvasy(event.y)-self.oy)/self.scale
        w,h=self.original.size
        if not clamp and not (0<=x<=w and 0<=y<=h):
            return None
        return min(w,max(0,round(x))),min(h,max(0,round(y)))

    def press(self,event):
        if not self.busy:
            self.drag=self.point(event)

    def motion(self,event):
        if not self.drag:
            return
        x,y=self.drag
        a,b=self.point(event,clamp=True)
        if abs(x-a)+abs(y-b)>2 and a!=x and b!=y:
            self.set_box([min(x,a),min(y,b),max(x,a),max(y,b)])

    def release(self,event):
        if not self.drag:
            return
        x,y=self.drag
        a,b=self.point(event,clamp=True)
        self.drag=None
        if abs(x-a)+abs(y-b)>2:
            if a!=x and b!=y:
                self.set_box([min(x,a),min(y,b),max(x,a),max(y,b)])
            return
        if not self.row and self.action.get()=="translate":
            for i,opt in enumerate(self.options,1):
                if opt["box"] and not opt.get("list_only"):
                    l,t,r,d=opt["box"]
                    if l<=x<r and t<=y<d:
                        self.choose.current(i)
                        self.pick_option()
                        return

    def selection_current(self, area):
        try:
            if (self.owner.page.get()!=self.page or self.action.get()!="translate" or self.box!=area
                    or self.read_box()!=area or self.selected_option is not self.option_before
                    or self.source.get("1.0","end-1c")!=self.source_before
                    or self.target.get("1.0","end-1c")!=self.target_before):
                raise ValueError("页面、选区或文字已变化，未覆盖。")
            self.state.check_visual_input(self.page)
            return True
        except (ValueError,OSError) as exc:
            self.status.set(str(exc))
            return False

    def scan(self,crop=False,comic=False):
        if self.busy or self.comparison or (crop and self.action.get()!="translate"):
            return
        try:
            area=self.read_box() if crop else None
        except ValueError as exc:
            self.status.set(str(exc))
            return
        if area:
            self.set_box(area)
        self.stop.clear()
        self.comic_request=comic
        self.option_before=self.selected_option
        self.source_before=self.source.get("1.0","end-1c")
        self.target_before=self.target.get("1.0","end-1c")
        reader=self.reader=self.owner.take_comic_reader() if comic else None
        self.busy=True
        self.started=time.monotonic()
        self.abort.pack(side="right",padx=(5,0))
        for control in (self.scan_button,self.read_button,self.comic_button,self.save_button,self.translate,self.lookup_button):
            control.state(["disabled"])

        def checkpoint():
            if self.stop.is_set():
                raise InterruptedError()

        def run():
            try:
                data=(self.state.read_comic(self.page,area,reader,checkpoint=checkpoint) if comic else
                      self.state.detect_regions(self.page,area,checkpoint=checkpoint))
                self.results.put((area,data))
            except Exception as exc:
                self.results.put((area,str(exc)))
            finally:
                if reader is not None and self.stop.is_set():
                    reader.close()
        threading.Thread(target=run,daemon=True).start()
        self.poll()

    def poll(self):
        try:
            area,found=self.results.get_nowait()
        except Empty:
            action="本机漫画复读，首次需加载模型" if self.comic_request else "正在本机识字"
            self.status.set("正在停止识字…" if self.stop.is_set() else
                            f"{action}，已用 {time.monotonic()-self.started:.0f} 秒。")
            self.win.after(90,self.poll)
            return
        self.busy=False
        self.abort.pack_forget()
        if self.reader is not None:
            if self.stop.is_set():
                self.reader.close()
            else:
                self.owner.return_comic_reader(self.reader)
            self.reader=None
        self.scan_button.state(["!disabled" if not self.row else "disabled"])
        self.save_button.state(["!disabled"])
        self.mode()
        if self.stop.is_set():
            self.status.set("已停止识字，选区和文字已保留。")
        elif isinstance(found,str):
            self.status.set(found)
        elif area:
            if not self.selection_current(area):
                return
            if self.comic_request:
                self.comparison=ComicDialog(self,area,found)
                return
            lines=[r["source"] for r in found if r["source"]]
            if lines:
                self.source.delete("1.0","end")
                self.source.insert("1.0","\n".join(lines))
                self.offer_link()
            else:
                self.status.set("没有读到文字，请手动填写原文或放宽选区。")
        else:
            quiet=self.set_options(found)
            self.mark()
            if quiet:
                self.status.set(f"新增 {len(found)-quiet} 个虚线框。另有 {quiet} 处零散笔画，见右侧候选列表。")
            else:
                self.status.set(f"本机找到 {len(found)} 个候选。点虚线框选取，先核对原文。"
                                if found else "没找到新框，可在原图上拖框。")

    def save(self,retry=False):
        if self.busy:
            return
        try:
            if self.owner.page.get()!=self.page:
                raise ValueError("当前页已经变化，请重新打开补框。")
            action=self.action.get()
            source=self.source.get("1.0","end-1c").strip() if action=="translate" else ""
            target=self.target.get("1.0","end-1c").strip() if action=="translate" else ""
            if retry and (target or self.owner.drafts or action!="translate" or self.row):
                raise ValueError("请先确认已有译文和草稿。仅新补的空译文可直接本地翻译。")
            style=None
            if action!="restore":
                style=style_values({**(self.presets[self.preset.get()] or {}),"mask":_key(MASKS,self.mask.get())})
            reference=self.ref if action=="translate" else None
            if reference and not self.fixed_ref and not any(
                    o["ref"]==reference and o["source"]==source for o in self.original_opts):
                reference=None
            key=self.state.add_region(self.page,self.read_box(),source,target,action=action,
                style=style,reference=reference,
                replacing=self.row["id"] if self.row else None)
        except (OSError,ValueError) as exc:
            self.status.set(str(exc))
            return
        self.close()
        self.owner.mode.set("全部")
        self.owner.view_boxes.set(True)
        self.owner.refresh(key)
        self.owner.status.set("区域已记录。点“预览重绘”核对，确认后再写入成品。" if target or action!="translate"
                              else "已补框。可用“本地重译”生成候选，核对后点“只改此处”。")
        if retry:
            self.owner.retry()

    def dispose(self, event):
        if event.widget is self.win:
            self.stop.set()
            if self.reader is not None:
                self.reader.close()
                self.reader=None

    def close(self):
        self.stop.set()
        if self.timer:
            self.win.after_cancel(self.timer)
        self.win.destroy()
