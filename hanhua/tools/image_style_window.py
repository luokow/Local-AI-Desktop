"""Style presets stay in one album. Checking a row never changes an image."""
from __future__ import annotations

import tkinter as tk
from tkinter import messagebox, ttk

from image_region_window import _dialog, _key
from image_regions import ALIGNS, DEFAULT, DIRECTIONS, FONTS, MASKS, style_values
from memory_window import compact, place


class StyleWindow:
    def __init__(self, owner, current):
        self.owner, self.state = owner, owner.state
        self.current = current
        self.win = win = _dialog(owner, "样式复用  ·  " + self.state.work.name, (1030, 650), (806, 500))
        win.bind("<Escape>", lambda _: win.destroy())
        self.page = owner.page.get()
        self.checked = set()
        self.rows = self.state._current_rows()
        self.reasons = {}
        self.status, self.name, self.preset, self.count = (tk.StringVar() for _ in range(4))
        self.scope = tk.StringVar(value="本页")
        self.values = {key: tk.StringVar() for key in DEFAULT}
        self.choices = {"font": FONTS, "direction": DIRECTIONS, "align": ALIGNS, "mask": MASKS}
        c = owner.theme
        body = ttk.Frame(win, padding=(15,13))
        body.pack(fill="both", expand=True)
        body.columnconfigure(1,weight=1)
        body.rowconfigure(1,weight=1)
        head = ttk.Frame(body)
        head.grid(row=0,column=0,columnspan=2,sticky="ew",pady=(0,12))
        ttk.Label(head,text="样式复用",font=("Microsoft YaHei UI",14,"bold")).pack(side="left",padx=(0,12))
        self.presets = ttk.Combobox(head,textvariable=self.preset,width=14,state="readonly")
        self.presets.pack(side="left")
        self.presets.bind("<<ComboboxSelected>>",self.load)
        ttk.Button(head,text="删除样式",command=self.remove).pack(side="left",padx=(5,0))
        ttk.Button(head,text="保存到本作",command=self.save).pack(side="right")
        ttk.Entry(head,textvariable=self.name,width=16).pack(side="right",padx=(4,6))
        ttk.Label(head,text="样式名",foreground=c["muted"]).pack(side="right")

        left = ttk.Frame(body)
        left.grid(row=1,column=0,sticky="nsew",padx=(0,17))
        left.columnconfigure(1,weight=1,minsize=149)
        left.rowconfigure(8,weight=1)
        for i,(key,label) in enumerate([("font","字体"),("size","字号 / px"),("direction","方向"),("align","对齐"),
                                        ("ink","字色"),("outline","描边色"),("mask","擦字范围")]):
            ttk.Label(left,text=label,foreground=c["muted"]).grid(row=i,column=0,sticky="w",padx=(0,10),pady=4)
            options=self.choices.get(key)
            if options:
                control=ttk.Combobox(left,textvariable=self.values[key],width=12,state="readonly",values=list(options.values()))
            elif key=="size":
                control=ttk.Spinbox(left,textvariable=self.values[key],width=9,values=(0,*range(8,257)))
            else:
                control=ttk.Combobox(left,textvariable=self.values[key],width=12,
                     values=("随明暗","#161616","#ffffff","#f5f2eb","#392814","#7b182a","#254780","#ffdf7d"))
            control.grid(row=i,column=1,sticky="ew",pady=4)
        ttk.Label(left,text="填 0 自动适应字号。\n整框擦除会重画选区底图。",wraplength=218,
                  foreground=c["muted"],justify="left").grid(row=7,column=0,columnspan=2,sticky="w",pady=(5,6))
        self.sample=tk.Canvas(left,width=1,height=32,highlightthickness=0,bg=c["raised"])
        self.sample.grid(row=8,column=0,columnspan=2,sticky="nsew")
        self.sample.bind("<Configure>", self.draw)
        ttk.Label(left,text="字色示意，最终效果以重绘预览为准",foreground=c["muted"]).grid(
            row=9,column=0,columnspan=2,sticky="w",pady=(4,0))

        right=ttk.Frame(body)
        right.grid(row=1,column=1,sticky="nsew")
        right.columnconfigure(0,weight=1)
        right.rowconfigure(1,weight=1)
        bar=ttk.Frame(right)
        bar.grid(row=0,column=0,sticky="ew",pady=(0,8))
        for label in ("本页","整本"):
            ttk.Radiobutton(bar,text=label,variable=self.scope,value=label,command=self.refresh).pack(side="left",padx=(0,8))
        ttk.Button(bar,text="清除勾选",command=self.clear).pack(side="right")
        ttk.Label(bar,textvariable=self.count,width=1,foreground=c["muted"]).pack(side="left",fill="x",expand=True)
        area=ttk.Frame(right)
        area.grid(row=1,column=0,sticky="nsew")
        self.tree=tree=ttk.Treeview(area,columns=("check","place","text","size","why"),show="headings",
                                     height=5,selectmode="browse")
        for key,label,width in (("check","使用",54),("place","位置",158),("text","现有译文",138),
                                ("size","范围",86),("why","状态",96)):
            tree.heading(key,text=label,anchor="w")
            tree.column(key,width=width,minwidth=45,anchor="w",stretch=key in ("place","text"))
        scroll=ttk.Scrollbar(area,command=tree.yview,orient="vertical")
        tree.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right",fill="y")
        tree.pack(side="left",fill="both",expand=True)
        tree.bind("<ButtonRelease-1>",self.click)
        tree.bind("<space>",lambda _:self.toggle(tree.focus()))
        ttk.Label(right,text="勾选后只调样式，保留译文。已锁定的框可单独调整。",
                  foreground=c["muted"],wraplength=490,justify="left").grid(row=2,column=0,sticky="w",pady=(8,0))
        bottom=ttk.Frame(body)
        bottom.grid(row=2,column=0,columnspan=2,sticky="ew",pady=(12,0))
        self.apply_button=ttk.Button(bottom,text="应用到勾选",style="Save.TButton",command=self.apply)
        self.apply_button.pack(side="right")
        self.one_button=ttk.Button(bottom,text="只调当前框",command=lambda:self.apply(single=True))
        self.one_button.pack(side="right",padx=(0,5))
        self.undo_button=ttk.Button(bottom,text="撤回上次样式",command=self.undo)
        self.undo_button.pack(side="right",padx=(0,5))
        ttk.Label(bottom,textvariable=self.status,width=1,foreground=c["muted"]).pack(side="left",fill="x",expand=True)
        self.undo_button.state(["!disabled" if self.state.state.get("last_style") else "disabled"])
        for key,row in self.rows.items():
            self.reasons[key]="编辑中" if key in owner.drafts else self.state.style_block(row)
        single_reason=self.state.style_block(current,individual=True)
        if single_reason or current and current["id"] in owner.drafts:
            self.one_button.state(["disabled"])
        self.presets.configure(values=self.names())
        self.presets.current(0)
        self.load()
        for var in self.values.values():
            var.trace_add("write",self.draw)
        self.refresh()
        self.status.set("先在一处试样，确认后可跨页勾选。每页单独预览、写入。")

    def names(self):
        return ["当前框样式" if self.current and self.current.get("style") else "默认样式",
                *("本作 · "+k for k in self.state.state.get("style_presets",{}))]

    def load(self,_event=None):
        index=self.presets.current()
        if index>0:
            name=list(self.state.state["style_presets"])[index-1]
            values=self.state.state["style_presets"][name]
            self.name.set(name)
        else:
            values=(self.current or {}).get("style") or DEFAULT
            self.name.set("")
        for key,value in {**DEFAULT,**values}.items():
            if key in self.values:
                self.values[key].set(self.choices[key][value] if key in self.choices else "随明暗" if value=="auto" else str(value))
        self.draw()

    def draw(self,*_):
        self.sample.delete("all")
        try:
            values=self.read()
        except ValueError:
            return
        if values["ink"]=="auto":
            values["ink"]=self.owner.theme["ink"]
        if values["outline"]=="auto":
            from rm_ui_appearance import contrast
            values["outline"]="#ffffff" if contrast(values["ink"],"#ffffff")>=4.5 else "#171717"
        x,y=self.sample.winfo_width()//2,self.sample.winfo_height()//2
        font=(FONTS[values["font"]],-min(30,max(14,y)))
        for dx,dy in ((0,1),(1,0),(0,-1),(-1,0),(1,1),(-1,-1),(-1,1),(1,-1)):
            self.sample.create_text(x+dx,y+dy,text="样式预览",font=font,fill=values["outline"])
        self.sample.create_text(x,y,text="样式预览",font=font,fill=values["ink"])

    def read(self):
        values={k:v.get().strip() for k,v in self.values.items()}
        try:
            values["size"]=int(values["size"])
        except ValueError as exc:
            raise ValueError("字号填整数，填 0 可自动适应。") from exc
        for k,items in self.choices.items():
            values[k]=_key(items,values[k])
        for k in ("ink","outline"):
            if values[k]=="随明暗":
                values[k]="auto"
        return style_values(values)

    def save(self):
        name=self.name.get().strip()
        try:
            values=self.read()
            replace=name in self.state.state.get("style_presets",{})
            if replace and not messagebox.askyesno("更新样式",f"更新本作的“{name}”？已应用的文字框保持原样。",parent=self.win):
                return
            self.state.save_style(name,values,replace=replace)
            self.presets.configure(values=self.names())
            self.presets.current(self.names().index("本作 · "+name))
            self.owner.preview=None
            self.owner.save_button.state(["disabled"])
            self.status.set("已存到本作。可从补框或样式列表选择。")
        except (ValueError,OSError) as exc:
            self.status.set(str(exc))

    def remove(self):
        if self.presets.current()<=0:
            self.status.set("请先选择本作保存的样式。")
            return
        name=self.preset.get().removeprefix("本作 · ")
        if messagebox.askyesno("删除样式",f"从本作删除“{name}”？已应用的文字框保持原样。",parent=self.win):
            try:
                self.state.remove_style(name)
                self.presets.configure(values=self.names())
                self.presets.current(0)
                self.load()
                self.owner.preview=None
                self.owner.save_button.state(["disabled"])
                self.status.set("已删除样式，现有文字未变。")
            except (ValueError,OSError) as exc:
                self.status.set(str(exc))

    def refresh(self):
        self.tree.delete(*self.tree.get_children())
        if self.scope.get()=="本页":
            self.checked={k for k in self.checked if self.rows[k]["file"]==self.page}
        for key,row in self.rows.items():
            if self.scope.get()=="本页" and row["file"]!=self.page:
                continue
            x,y,r,b=row["box"]
            label=self.reasons[key] or ("当前框" if row==self.current else "可选")
            self.tree.insert("","end",iid=key,values=(self.flag(key),place(row),compact(row["translation"]),
                                                      f"{r-x}×{b-y}",label))
        if self.current:
            self.tree.selection_set(self.current["id"])
            self.tree.see(self.current["id"])
        self.summary()

    def flag(self,key):
        return "—" if self.reasons[key] else "✓" if key in self.checked else "□"

    def summary(self):
        pages={self.rows[k]["file"] for k in self.checked}
        self.count.set(f"已选 {len(self.checked)} 框  ·  {len(pages)} 页")
        self.apply_button.state(["!disabled" if self.checked else "disabled"])

    def click(self,event):
        if self.tree.identify_column(event.x)=="#1":
            self.toggle(self.tree.identify_row(event.y))

    def toggle(self,key):
        if not key or key not in self.rows:
            return
        if self.reasons[key]:
            self.status.set(self.reasons[key]+"，未加入批量样式调整。")
            return
        self.checked.symmetric_difference_update([key])
        self.tree.set(key,"check",self.flag(key))
        self.summary()

    def clear(self):
        for key in list(self.checked):
            self.toggle(key)

    def finish(self,message):
        self.win.destroy()
        self.owner.mode.set("全部")
        self.owner.refresh(self.current["id"] if self.current else None)
        self.owner.status.set(message)

    def apply(self,single=False):
        try:
            keys=[self.current["id"]] if single and self.current else list(self.checked)
            if any(k in self.owner.drafts for k in keys):
                raise ValueError("请先确认编辑中的草稿。")
            count=self.state.apply_style(keys,self.read(),individual=single)
            self.finish(f"已调整 {count} 处。可筛选“未写入”，逐页预览后写入成品。")
        except (ValueError,OSError) as exc:
            self.status.set(str(exc))

    def undo(self):
        try:
            count=self.state.undo_style()
            self.finish(f"已撤回上次样式，共 {count} 处。已写入的页需再次预览、写入。")
        except (ValueError,OSError) as exc:
            self.status.set(str(exc))
