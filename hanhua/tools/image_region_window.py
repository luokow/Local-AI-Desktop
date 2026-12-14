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
        self.lookup_button.state(["!disabled" if text and not self.busy else "disabled"])
        self.translate.state(["!disabled" if text and not self.busy and not self.row else "disabled"])
        self.save_button.configure(text=("确认调整" if self.row else "确认补框") if text else "确认选区")
        if not text:
            self.status.set("只恢复此范围的原图像素。" if self.action.get()=="restore" else "仅用本机 LaMa 擦字。整框擦除会同时重画框内底图。")
        elif self.ready:
            self.status.set("拖框圈住原字和描边，或点虚线框。确认后还需预览、写入。")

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
        self.options=self.original_opts+found
        labels=["手动填写"]
        for opt in self.options:
            kind={"extra":"补检","unlocated":"缺坐标","ocr":"本机"}[opt["kind"]]
            labels.append(f"{kind} {opt['index']}   ·   {compact(opt['source'])[:34]}")
        self.choose.configure(values=labels)
        self.restore_selection()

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
                if opt["box"]:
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
                if opt["box"]:
                    l,t,r,d=opt["box"]
                    if l<=x<r and t<=y<d:
                        self.choose.current(i)
                        self.pick_option()
                        return

    def scan(self,crop=False):
        if self.busy:
            return
        try:
            area=self.read_box() if crop else None
        except ValueError as exc:
            self.status.set(str(exc))
            return
        if area:
            self.set_box(area)
        self.source_before=self.source.get("1.0","end-1c")
        self.busy=True
        self.started=time.monotonic()
        for control in (self.scan_button,self.read_button,self.save_button,self.translate,self.lookup_button):
            control.state(["disabled"])

        def checkpoint():
            if self.stop.is_set():
                raise InterruptedError()

        def run():
            try:
                self.results.put((area,self.state.detect_regions(self.page,area,checkpoint=checkpoint)))
            except Exception as exc:
                self.results.put((area,str(exc)))
        threading.Thread(target=run,daemon=True).start()
        self.poll()

    def poll(self):
        try:
            area,found=self.results.get_nowait()
        except Empty:
            self.status.set(f"正在本机识字，已用 {time.monotonic()-self.started:.0f} 秒。取消会停止识别。")
            self.win.after(90,self.poll)
            return
        self.busy=False
        self.scan_button.state(["!disabled" if not self.row else "disabled"])
        self.save_button.state(["!disabled"])
        self.mode()
        if isinstance(found,str):
            self.status.set(found)
        elif area:
            lines=[r["source"] for r in found if r["source"]]
            if (self.action.get()!="translate" or self.box!=area
                    or self.source.get("1.0","end-1c")!=self.source_before):
                self.status.set("选区或原文已有编辑，未覆盖。")
            elif lines:
                self.source.delete("1.0","end")
                self.source.insert("1.0","\n".join(lines))
                self.offer_link()
            else:
                self.status.set("没有读到文字，请手动填写原文或放宽选区。")
        else:
            self.set_options(found)
            self.mark()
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

    def close(self):
        self.stop.set()
        if self.timer:
            self.win.after_cancel(self.timer)
        self.win.destroy()
