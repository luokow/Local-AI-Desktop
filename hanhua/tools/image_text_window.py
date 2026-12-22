"""Image review launched from the active, completed Local AI image job."""
from __future__ import annotations

import io
import os
from queue import Empty, Queue
import threading
import time
import tkinter as tk
from tkinter import messagebox, ttk
from PIL import Image, ImageTk

from memory_window import MemoryWindow, compact, configure_style
from rm_ui_appearance import read_theme


class ImageWindow:
    def __init__(self, root, state, *, focus_page=None, focus_id=None):
        self.root, self.state = root, state
        self.comic_reader = self.comic_expiry = None
        root.bind("<Destroy>", self._close_reader, add="+")
        self.theme = c = read_theme()
        configure_style(root, c)
        root.title("图片复核  ·  " + state.work.name)
        root.minsize(810, 578)
        root.geometry(f"{min(1250,root.winfo_screenwidth()-55)}x{min(823,root.winfo_screenheight()-90)}")
        self.preview = self.editing = self.bitmap = self.photo = self.redraw_timer = None
        self.scale = self.zoom = 1
        self.busy = False
        self.results = Queue()
        self.drafts, self.displayed = {}, {}
        self.page, self.mode, self.view = tk.StringVar(), tk.StringVar(value="全部"), tk.StringVar(value="成品")
        self._focus_page, self._focus_id = focus_page, focus_id
        self.status, self.note, self.context, self.count = (tk.StringVar() for _ in range(4))
        self.view_boxes = tk.BooleanVar(value=True)
        self.title, self.detail = tk.StringVar(), tk.StringVar()
        body = ttk.Frame(root, padding=(14,12))
        body.pack(fill="both",expand=True)
        body.columnconfigure(0, weight=1)
        body.rowconfigure(1,weight=1)
        header=ttk.Frame(body)
        header.grid(row=0,column=0,columnspan=2,sticky="ew",pady=(0,10))
        ttk.Label(header,text="图片复核",font=("Microsoft YaHei UI",15,"bold")).pack(side="left",padx=(0,12))
        self.filter=ttk.Combobox(header,width=9,state="readonly",values=["全部","有疑点","未写入","已改译"],textvariable=self.mode)
        self.filter.pack(side="left")
        self.filter.bind("<<ComboboxSelected>>",lambda _:self.refresh())
        ttk.Button(header,text="‹",width=3,command=lambda:self.move(-1)).pack(side="left",padx=(8,2))
        self.pages=ttk.Combobox(header,state="readonly",width=16,textvariable=self.page)
        self.pages.pack(side="left",fill="x",expand=True,padx=2)
        self.pages.bind("<<ComboboxSelected>>",lambda _:self.switch())
        ttk.Button(header,text="›",width=3,command=lambda:self.move(1)).pack(side="left",padx=(2,6))
        self.vision_button=ttk.Button(header,text="疑难框复核",command=self.vision)
        self.vision_button.pack(side="right",padx=(8,0))
        ttk.Label(header,textvariable=self.count,foreground=c["muted"]).pack(side="left",padx=(6,0))
        left=ttk.Frame(body)
        left.grid(row=1,column=0,sticky="nsew",padx=(0,14))
        left.columnconfigure(0,weight=1)
        left.rowconfigure(1,weight=1)
        toolbar=ttk.Frame(left)
        toolbar.grid(row=0,column=0,columnspan=2,sticky="ew",pady=(0,8))
        for mode in ["原图","成品","预览"]:
            ttk.Radiobutton(toolbar,text=mode,value=mode,variable=self.view,command=self.load_image).pack(side="left",padx=(0,7))
        ttk.Checkbutton(toolbar,text="标框",variable=self.view_boxes,command=self.paint).pack(side="left")
        for label, scale in [("＋",1.35),("－",1/1.35),("适应",0)]:
            ttk.Button(toolbar,text=label,width=4 if not scale else 2,
                       command=lambda factor=scale:self.magnify(factor)).pack(side="right",padx=1)
        self.canvas=canvas=tk.Canvas(left,highlightthickness=0,bg=c["raised"],width=1,height=1)
        canvas.grid(row=1,column=0,sticky="nsew")
        sx=ttk.Scrollbar(left,orient="horizontal",command=canvas.xview)
        sy=ttk.Scrollbar(left,orient="vertical",command=canvas.yview)
        sx.grid(row=2,column=0,sticky="ew")
        sy.grid(row=1,column=1,sticky="ns")
        canvas.configure(xscrollcommand=sx.set,yscrollcommand=sy.set)
        canvas.bind("<Configure>",self.schedule_paint)
        canvas.bind("<Button-1>",self.pick)
        canvas.bind("<MouseWheel>",lambda e:self.magnify(1.25 if e.delta>0 else .8))
        canvas.bind("<ButtonPress-2>",lambda e:canvas.scan_mark(e.x,e.y))
        canvas.bind("<B2-Motion>",lambda e:canvas.scan_dragto(e.x,e.y,gain=1))
        ttk.Label(left,textvariable=self.detail,width=1,foreground=c["muted"]).grid(row=3,column=0,sticky="ew",pady=(5,0))
        actions=ttk.Frame(left)
        actions.grid(row=4,column=0,columnspan=2,sticky="ew",pady=(5,0))
        self.region_button=ttk.Button(actions,text="补文字框",command=self.region)
        self.adjust_button=ttk.Button(actions,text="调整手框",command=lambda:self.region(adjust=True))
        self.style_button=ttk.Button(actions,text="样式复用",command=self.styles)
        self.quality_button=ttk.Button(actions,text="批量质检",command=self.inspect_quality)
        for button in (self.region_button,self.adjust_button,self.style_button,self.quality_button):
            button.pack(side="left",padx=(0,5))
        right=ttk.Frame(body)
        right.grid(row=1,column=1,sticky="nsew")
        right.columnconfigure(0,weight=1)
        right.rowconfigure(1,weight=1)
        ttk.Label(right,textvariable=self.title,foreground=c["muted"],width=1).grid(row=0,column=0,sticky="ew",pady=(3,10))
        list_area=ttk.Frame(right)
        list_area.grid(row=1,column=0,sticky="nsew")
        self.tree=tree=ttk.Treeview(list_area,columns=("idx","src","dst","status"),height=3,show="headings",selectmode="browse")
        for key,title,width in [("idx","#",46),("src","原文",108),("dst","译文",108),("status","状态",87)]:
            tree.heading(key,text=title,anchor="w")
            tree.column(key,width=width,minwidth=28,stretch=key in ("src","dst"))
        sb=ttk.Scrollbar(list_area,orient="vertical",command=tree.yview)
        tree.configure(yscrollcommand=sb.set)
        sb.pack(side="right",fill="y")
        tree.pack(fill="both",expand=True)
        tree.bind("<<TreeviewSelect>>",self.select)
        ttk.Label(right,textvariable=self.context,wraplength=349,width=1,anchor="nw",foreground=c["muted"]).grid(
            row=2,column=0,sticky="ew",pady=(9,4))
        self.editor=tk.Text(right,height=3,wrap="word",width=1,padx=8,pady=6,font=("Microsoft YaHei UI",11),undo=True,
                            bg=c["surface"],fg=c["ink"],insertbackground=c["ink"],highlightcolor=c["accent_ink"],
                            highlightbackground=c["border"],relief="flat",highlightthickness=1,
                            selectbackground=c["selection"],selectforeground=c["selection_text"])
        self.editor.grid(row=3,column=0,sticky="ew")
        reason=ttk.Frame(right)
        reason.grid(row=4,column=0,pady=6,sticky="ew")
        ttk.Label(reason,text="理由（选填）",foreground=c["muted"]).pack(side="left")
        self.character_button = ttk.Button(reason, text="角色记忆", command=lambda: self.memory("角色记忆"))
        self.character_button.pack(side="right", padx=(5, 0))
        ttk.Entry(reason,textvariable=self.note,width=10).pack(side="left",fill="x",expand=True)
        controls=ttk.Frame(right)
        controls.grid(row=5,column=0,sticky="ew")
        for label,step in [("只改此处","edit"),("保留现译","pin"),("保留原文","keep"),("撤回此处","undo")]:
            ttk.Button(controls,text=label,command=lambda action=step:self.change(action)).pack(side="left",padx=(0,5))
        history=ttk.Frame(right)
        history.grid(row=6,column=0,sticky="ew",pady=(6,0))
        for label,mode in [("本作记忆","查看译例"),("建议同类","建议同类"),("管理记忆","管理记忆")]:
            ttk.Button(history,text=label,command=lambda option=mode:self.memory(option)).pack(side="left",padx=(0,5))
        self.retry_button=ttk.Button(history,text="本地重译",command=self.retry)
        self.retry_button.pack(side="left")
        footer=ttk.Frame(body)
        footer.grid(row=2,column=0,columnspan=2,sticky="ew",pady=(12,0))
        self.save_button=ttk.Button(footer,text="写入这页",style="Save.TButton",command=self.commit)
        self.save_button.pack(side="right")
        self.exports=None
        self.render_button=ttk.Button(footer,text="预览重绘",command=self.render)
        self.render_button.pack(side="right",padx=6)
        ttk.Label(footer,textvariable=self.status,width=1,foreground=c["muted"]).pack(side="left",fill="x",expand=True)
        self.status.set("点图片中的框或右边的原文。改译先存到本作，预览确认后才更新这页。")
        root.protocol("WM_DELETE_WINDOW",self.close)
        root.bind("<Control-s>",lambda _e:self.change("edit"))
        self.refresh()

    def remember_draft(self):
        if self.editing:
            row=self.editing
            new=self.editor.get("1.0","end-1c"),self.note.get()
            if new!=(row["translation"],row["note"]):
                self.drafts[row["id"]]=new
            else:
                self.drafts.pop(row["id"],None)
        self.editing=None

    def refresh(self, key=None):
        self.remember_draft()
        self.groups={p:[] for p in self.state.pages}
        for row in self.state.rows():
            self.groups[row["file"]].append(row)
        pending={p for p in self.groups if self.state.pending(p)}
        problems={p for p,rows in self.groups.items() if self.state.pages[p]["problems"] or any(r["warnings"] for r in rows)}
        changed={p for p,rows in self.groups.items() if any(r["locked"] or r.get("style") or r.get("manual") for r in rows)}
        show={"有疑点":problems, "未写入":pending, "已改译":changed}.get(self.mode.get(),self.groups)
        self.visible=[p for p in self.groups if p in show]
        self.pages.configure(values=self.visible)
        if self._focus_page:
            target = next((p for p in self.visible if p.casefold() == self._focus_page.casefold()), None)
            if target is None:
                stem = os.path.splitext(self._focus_page)[0].casefold()
                target = next((p for p in self.visible if os.path.splitext(p)[0].casefold() == stem), None)
            if target is not None:
                self.page.set(target)
                key = self._focus_id or key
            self._focus_page = None
        if self.page.get() not in self.visible:self.page.set(next(iter(self.visible),""))
        self.count.set(f"{len(self.visible)}/{len(self.groups)} 页    疑点 {len(problems)}    未写入 {len(pending)}")
        self.switch(key)

    def move(self,delta):
        if self.page.get() not in self.visible or self.busy:return
        i=self.visible.index(self.page.get())+delta
        if 0<=i<len(self.visible):
            self.page.set(self.visible[i])
            self.switch()

    def switch(self,key=None):
        self.remember_draft()
        self.preview=None
        self.view.set("成品")
        self.save_button.configure(text="写入这页")
        if self.exports:
            self.exports.destroy()
            self.exports=None
        self.save_button.state(["disabled"])
        self.zoom=1
        name=self.page.get()
        self.vision_button.state(["!disabled" if name and not self.busy else "disabled"])
        info=self.state.pages.get(name,{})
        self.tree.delete(*self.tree.get_children())
        self.displayed={r["id"]:r for r in self.groups.get(name,[])}
        for r in self.displayed.values():
            label=("留原文" if r["status"]=="kept" else r["warnings"][0] if r["warnings"] else
                   "已锁定" if r["locked"] else "语境初译" if r.get("contextual") else "已翻译")
            if r.get("kind")=="repair":label=r["source"]
            elif r.get("style") and not r["warnings"] and not r["locked"]:label="已调样式"
            if r["id"] in self.drafts:label="编辑中"
            elif r["pinned"]:label="保留现译"
            number=r["box_number"] if r["box_number"] is not None else "—"
            self.tree.insert("","end",iid=r["id"],values=(number,compact(r["source"]),compact(r["translation"]),label))
        problems=list(info.get("problems",[]))
        if self.state.unmatched: problems.append(f"旧位置待核 {len(self.state.unmatched)} 处")
        self.title.set(f"{len(self.displayed)} 处文字    "+"  ·  ".join(problems) if name else "没有符合条件的页面")
        if self.displayed:
            use=key if key in self.displayed else next(iter(self.displayed))
            self.tree.selection_set(use)
            self.tree.see(use)
        self.select()
        self.load_image()
        self.render_button.state(["!disabled" if name and self.state.pending(name) and not self.busy else "disabled"])

    def select(self,_event=None):
        self.remember_draft()
        row=self.displayed.get(next(iter(self.tree.selection()),""))
        self.editor.delete("1.0","end")
        self.note.set("")
        self.context.set("本页没有定位框。点左下角“补文字框”，可从旧记录选择原文或用本机找框。"
                         if self.page.get() else "请切换页面筛选条件。")
        if row:
            parts=["原文  "+compact(row["source"])]
            if row.get("ocr_record"):
                parts[0]=f"记录 {row['ocr_record']}  ·  "+parts[0]
            if row["before"]:parts.append("前框  "+compact(row["before"][-1])[:52])
            if row["after"]:parts.append("后框  "+compact(row["after"][0])[:52])
            self.context.set("\n".join(parts)[:165])
            value,note=self.drafts.get(row["id"],(row["translation"],row["note"]))
            self.editor.insert("1.0",value)
            self.note.set(note)
            self.editing=row
        if row and row.get("kind")=="repair":
            self.context.set(row["source"]+"  ·  只处理标记范围，可调整手框或撤回此处。")
        self.region_button.state(["!disabled" if not self.busy and self.page.get() else "disabled"])
        self.adjust_button.state(["!disabled" if row and row.get("manual") and not row["pinned"] and (row["status"]!="kept" or row["kind"]=="repair") and not self.busy else "disabled"])
        self.style_button.state(["!disabled" if self.page.get() and not self.busy else "disabled"])
        self.quality_button.state(["disabled" if self.busy else "!disabled"])
        self.retry_button.state(["disabled" if self.busy or not row or row["locked"] or row["ambiguous"] else "!disabled"])
        self.editor.edit_reset()
        self.mark()

    def load_image(self):
        page=self.state.pages.get(self.page.get())
        self.bitmap=None
        if page:
            if self.view.get()=="预览" and self.preview is None:
                self.status.set("先确认改译，再点“预览重绘”。")
                self.view.set("成品")
            path=page["path"] if self.view.get()=="原图" else page["dest"]
            if self.view.get()=="预览":path=io.BytesIO(self.preview.data)
            if path is None:self.view.set("原图");path=page["path"]
            try:
                with Image.open(path) as im:self.bitmap=im.convert("RGBA")
            except (OSError, ValueError) as exc:
                self.status.set("读取图片失败。"+str(exc))
        self.paint()

    def schedule_paint(self,_event):
        if self.redraw_timer:self.root.after_cancel(self.redraw_timer)
        self.redraw_timer=self.root.after(60,self.paint)

    def magnify(self,factor):
        self.zoom=max(1,min(8,self.zoom*factor)) if factor else 1
        self.paint()
        if self.editing and self.bitmap:
            x,y,r,b=self.editing["box"]
            self.canvas.xview_moveto(max(0,((x+r)*self.scale/2-self.canvas.winfo_width()/2)/max(1,self.bitmap.width*self.scale)))
            self.canvas.yview_moveto(max(0,((y+b)*self.scale/2-self.canvas.winfo_height()/2)/max(1,self.bitmap.height*self.scale)))

    def paint(self):
        self.redraw_timer=None
        self.canvas.delete("all")
        if self.bitmap is None:
            self.detail.set("")
            return
        image=self.bitmap
        w,h=max(1,self.canvas.winfo_width()),max(1,self.canvas.winfo_height())
        self.scale=min(w/image.width,h/image.height)*self.zoom
        self.scale=min(self.scale,6000/max(image.size), (16000000/(image.width*image.height))**.5)
        size=(max(1,round(image.width*self.scale)),max(1,round(image.height*self.scale)))
        self.ox,self.oy=max(0,(w-size[0])//2),max(0,(h-size[1])//2)
        self.photo=ImageTk.PhotoImage(image.resize(size,Image.Resampling.LANCZOS))
        self.canvas.create_image(self.ox,self.oy,image=self.photo,anchor="nw")
        self.canvas.configure(scrollregion=(0,0,max(w,size[0]),max(h,size[1])))
        self.detail.set(f"{self.view.get()}   ·   {image.width} × {image.height}   ·   {self.scale:.0%}     滚轮缩放    虚线为补检疑点")
        self.mark()

    def mark(self):
        self.canvas.delete("mark")
        if not self.view_boxes.get() or not self.bitmap or not hasattr(self,"ox"):return
        def box(coords, **options):
            x,y,r,b=coords
            self.canvas.create_rectangle(x*self.scale+self.ox,y*self.scale+self.oy,r*self.scale+self.ox,
                b*self.scale+self.oy,tags="mark",**options)
        page=self.state.pages.get(self.page.get())
        if page:
            for item in page.get("pending_extra",page["extra"]):
                if len(item.get("xyxy",[]))==4:box(item["xyxy"],outline="#D08837",width=2,dash=(4,5))
        for r in self.displayed.values():
            active=r==self.editing
            box(r["box"],outline="#FFB33B" if active else "#29C8BF",width=3 if active else 1)

    def pick(self,event):
        if not self.bitmap:return
        x,y=(self.canvas.canvasx(event.x)-self.ox)/self.scale,(self.canvas.canvasy(event.y)-self.oy)/self.scale
        for key,row in self.displayed.items():
            l,t,r,b=row["box"]
            if l<=x<=r and t<=y<=b:
                self.tree.selection_set(key)
                self.tree.see(key)
                return
        for item in self.state.pages.get(self.page.get(),{}).get("pending_extra",[]):
            coords=item.get("xyxy")
            if isinstance(coords,list) and len(coords)==4 and all(type(c) is int for c in coords):
                l,t,r,b=coords
                if l<=x<=r and t<=y<=b:
                    self.vision(coords)
                    return

    def inspect_quality(self):
        from quality_window import open_quality
        return open_quality(self,images=True)

    def _close_reader(self, event=None):
        if event is not None and event.widget is not self.root:
            return
        if self.comic_expiry is not None:
            self.root.after_cancel(self.comic_expiry)
            self.comic_expiry = None
        reader, self.comic_reader = self.comic_reader, None
        if reader is not None:
            reader.close()

    def take_comic_reader(self):
        from manga_detail import MangaReader
        reader, self.comic_reader = self.comic_reader, None
        self._close_reader()
        return reader or MangaReader()

    def return_comic_reader(self, reader):
        self._close_reader()
        self.comic_reader = reader
        self.comic_expiry = self.root.after(90000, self._close_reader)

    def region(self,hint=None,*,adjust=False):
        from image_region_window import RegionWindow
        name=self.page.get()
        if self.busy or not name:return
        self.select()
        row=self.editing if adjust else None
        if adjust and (not row or not row.get("manual") or row["pinned"] or row["id"] in self.drafts):
            self.status.set("请先确认编辑内容，再调整未保护的手动框。")
            return
        try:
            self.state._check_page(name)
            self.region_dialog=RegionWindow(self,name,hint=hint,row=row)
            return self.region_dialog
        except (ValueError,OSError) as exc:
            self.status.set(str(exc))

    def styles(self):
        from image_style_window import StyleWindow
        if self.busy or not self.page.get():return
        self.select()
        self.style_dialog=StyleWindow(self,self.editing)
        return self.style_dialog

    def vision(self,extra=None):
        from vision_window import open_image
        open_image(self,extra)

    def change(self,action):
        if self.busy or not self.editing:return
        key=self.editing["id"]
        try:
            if action=="edit":self.state.edit(key,self.editor.get("1.0","end-1c"),note=self.note.get())
            elif action=="pin":
                if self.editor.get("1.0","end-1c")!=self.editing["translation"]:
                    self.status.set("请先确认编辑，再保留现译。")
                    return
                self.state.protect_here(key)
            elif action=="keep":self.state.keep_here(key)
            elif action=="undo":self.state.revert(key)
            self.drafts.pop(key,None)
            self.editing=None
            self.refresh(key)
            self.status.set("已保存到本作。预览并写入这页后，成品才会变化。")
            if action=="pin":self.status.set("已锁定现译。这一处不作为推荐，也不会被同类改译替换。")
        except (ValueError,OSError) as exc:
            messagebox.showerror("未修改",str(exc),parent=self.root)

    def memory(self,mode="查看译例"):
        if self.busy or not self.editing:return
        self.select()
        if self.drafts:
            self.status.set("请先确认编辑中的译文，再查看本作记忆。")
            return
        if mode == "角色记忆":
            from character_window import CharacterWindow
            self.memory_dialog = CharacterWindow(self, self.editing)
        else:
            self.memory_dialog=MemoryWindow(self,self.editing,mode)

    def memory_changed(self,message):
        self.refresh(self.editing["id"] if self.editing else None)
        self.status.set(message)

    def fill_example(self,text):
        self.editor.delete("1.0","end")
        self.editor.insert("1.0",text)
        self.status.set("已填入编辑框。核对后点“只改此处”。")

    def retry(self):
        if self.busy or not self.editing:return
        self.select()
        if self.drafts:
            self.status.set("请先确认已有编辑，再重译。")
            return
        key=self.editing["id"]
        self.busy=True
        self.started=time.monotonic()
        for item in [self.render_button,self.save_button,self.filter,self.pages,self.retry_button,
                     self.region_button,self.adjust_button,self.style_button,self.quality_button]:item.state(["disabled"])
        def run():
            try:self.results.put((key,self.state.retry(key)))
            except Exception as exc:self.results.put((key,None,str(exc)))
        threading.Thread(target=run,daemon=True).start()
        self.root.after(40,self.poll_retry)

    def poll_retry(self):
        try:result=self.results.get_nowait()
        except Empty:
            self.status.set(f"正在用本机模型重译所选气泡，已用 {time.monotonic()-self.started:.0f} 秒。")
            self.root.after(120,self.poll_retry)
            return
        self.busy=False
        for item in [self.filter,self.pages]:item.state(["!disabled"])
        if self.preview:self.save_button.state(["!disabled"])
        if self.state.pending(self.page.get()):self.render_button.state(["!disabled"])
        self.select()
        key,text=result[:2]
        if not text:
            self.status.set(result[2])
        elif not self.editing or self.editing["id"]!=key or key in self.drafts:
            self.status.set("位置或草稿已经变化，未覆盖。可重新选择后重译。")
        else:
            self.fill_example(text)
            if not self.editing["before"] and not self.editing["after"]:
                self.status.set("这句没有相邻文字，模型可能猜错语气。请先核对候选。")
            else:
                self.status.set("本地模型已给出候选，请核对语境。点“只改此处”后才会记住。")

    def render(self):
        self.select()
        if self.busy or not self.page.get():return
        if self.drafts:
            self.status.set("有未确认的编辑，请先点“只改此处”。")
            return
        name=self.page.get()
        self.busy=True
        self.started=time.monotonic()
        for item in [self.render_button,self.save_button,self.filter,self.pages,self.retry_button,
                     self.region_button,self.adjust_button,self.style_button,self.quality_button]:item.state(["disabled"])
        def run():
            try:self.results.put(self.state.preview(name))
            except Exception as exc:self.results.put(str(exc))
        threading.Thread(target=run,daemon=True).start()
        self.poll()

    def poll(self):
        try:result=self.results.get_nowait()
        except Empty:
            self.status.set(f"正在准备这页的预览，已用 {time.monotonic()-self.started:.0f} 秒。现有成品未改动。")
            self.root.after(200,self.poll)
            return
        self.busy=False
        for item in [self.render_button,self.filter,self.pages]:item.state(["!disabled"])
        self.select()
        if isinstance(result,str):
            self.status.set(result)
            return
        if result.name!=self.page.get() or result.revision!=self.state._revision:
            self.status.set("页面或复核记录已切换，请重新预览。")
            return
        self.preview=result
        self.view.set("预览")
        self.view_boxes.set(False)
        self.load_image()
        self.save_button.state(["!disabled"])
        self.save_button.configure(text="另存 PNG" if result.copy_only else "写入这页")
        self.status.set("JPEG 成品保留原样。确认后另存到本任务的“复核导出”目录。" if result.copy_only
                        else "可切换原图和成品对照。确认后点“写入这页”，只更新当前页。")

    def open_exports(self):
        folder = self.state.work / "复核导出"
        try:
            if not folder.is_dir() or not folder.resolve().is_relative_to(self.state.work):
                raise ValueError("找不到该任务的导出目录。")
            os.startfile(folder)
        except (ValueError,OSError) as exc:
            self.status.set(str(exc))

    def commit(self):
        if self.busy or not self.preview:return
        if self.preview.name!=self.page.get():
            self.status.set("预览所属页面已切换，请重新预览。")
            return
        self.select()
        if self.drafts:
            self.status.set("还有未确认的编辑，请确认后重新预览。")
            return
        try:
            target=self.state.commit_preview(self.preview)
            if self.preview.copy_only:
                if not self.exports:
                    self.exports=ttk.Button(self.save_button.master,text="打开导出目录",command=self.open_exports)
                self.exports.pack(side="right",padx=6,before=self.render_button)
                self.save_button.state(["disabled"])
                self.status.set(f"已另存 {target.name}。未覆盖 JPEG，撤回改译不会删除导出文件。")
                return
            self.refresh(self.editing["id"] if self.editing else None)
            self.status.set(f"已更新 {target.name}。原图和其他页保持不变。")
        except (OSError,ValueError) as exc:
            messagebox.showerror("未写入",str(exc),parent=self.root)

    def close(self):
        if self.busy:
            self.status.set("正在处理本页，请等当前操作完成再关闭。")
            return
        self.remember_draft()
        if self.drafts and not messagebox.askyesno("关闭复核","尚有未确认的编辑，放弃这些草稿吗？",parent=self.root):
            return
        self.root.destroy()
