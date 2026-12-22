"""Headless Tk bridge used only by Local AI's review-process entry point.

It deliberately leaves the review tools and their command line untouched.  The
tools see a small, stateful Tk/ttk API while the real controls live in WinUI.
The parent process communicates through LOCALAI_REVIEW_PIPE as UTF-8 JSONL.
"""
from __future__ import annotations

import ctypes
import hashlib
import json
import os
import runpy
import sys
import threading
import time
import types
import uuid
from pathlib import Path

_HOST_DIR = Path(__file__).resolve().parent
if str(_HOST_DIR) not in sys.path:
    sys.path.insert(0, str(_HOST_DIR))
from review_canvas import CanvasMixin, PhotoImageProxy, node_media


class Bridge:
    def __init__(self, pipe: str):
        self.stream = open(pipe, "r+b", buffering=0)
        self.lock = threading.RLock()
        self.windows: list[Widget] = []
        self.widgets: dict[str, Widget] = {}
        self.changed = True
        self.running = True
        self.pending: list[dict] = []
        self.timers: dict[str, tuple[float, object]] = {}
        self.buffer = bytearray()
        self.last_ack = -1
        self.next_id = 0

    def add(self, widget):
        self.widgets[widget.id] = widget
        self.changed = True

    def send(self, item):
        self.stream.write((json.dumps(item, ensure_ascii=False, separators=(",", ":")) + "\n").encode("utf-8"))
        self.stream.flush()

    def publish(self, ack=None):
        with self.lock:
            if not self.changed and ack is None:
                return
            if isinstance(ack, int):
                self.last_ack = max(self.last_ack, ack)
            ack = self.last_ack if self.last_ack >= 0 else None
            self.send({"type": "state", "ack": ack, "windows": [w.node() for w in self.windows if w.visible]})
            self.changed = False

    def dialog(self, kind, title, message, **kwargs):
        self.send({"type": "dialog", "kind": kind, "title": str(title or ""), "message": str(message or ""), **kwargs})
        while self.running:
            for index, queued in enumerate(self.pending):
                if queued.get("op") == "answer":
                    return self.pending.pop(index).get("value")
            item = self.next_event(include_pending=False)
            if item and item.get("op") == "answer":
                return item.get("value")
            if item: self.pending.append(item)
        return False

    def poll_pipe(self):
        """Read only bytes currently queued on the Windows named pipe.

        The review process uses one synchronous duplex handle.  Blocking in a
        reader thread can prevent the same handle from writing progress or a
        dialog, so the Tk-compatible event loop polls the pipe instead.
        """
        if not self.running:
            return []
        try:
            import msvcrt
            available = ctypes.c_ulong(0)
            handle = ctypes.c_void_p(msvcrt.get_osfhandle(self.stream.fileno()))
            ok = ctypes.windll.kernel32.PeekNamedPipe(handle, None, 0, None, ctypes.byref(available), None)
            if not ok:
                self.running = False
                return []
            if not available.value:
                return []
            self.buffer.extend(self.stream.read(available.value))
        except (AttributeError, OSError):
            self.running = False
            return []
        events = []
        while b"\n" in self.buffer:
            raw, _, rest = self.buffer.partition(b"\n")
            self.buffer = bytearray(rest)
            try: events.append(json.loads(raw.decode("utf-8")))
            except (UnicodeDecodeError, json.JSONDecodeError): pass
        return events

    def schedule(self, milliseconds, fn):
        token = str(uuid.uuid4())
        self.timers[token] = (time.monotonic() + max(0, milliseconds) / 1000, fn)
        return token

    def cancel(self, token): self.timers.pop(token, None)

    def due(self):
        now=time.monotonic()
        for token in [key for key,(when,_) in self.timers.items() if when <= now]:
            timer = self.timers.pop(token, None)
            if timer is not None:
                timer[1]()

    def next_event(self, include_pending=True):
        if include_pending and self.pending: return self.pending.pop(0)
        self.due()
        received = self.poll_pipe()
        if received:
            first, rest = received[0], received[1:]
            self.pending.extend(rest)
            return first
        time.sleep(0.015)
        return {}

    def loop(self):
        self.publish()
        while self.running:
            item = self.next_event()
            self.due()
            if not item:
                self.publish()
                continue
            seq = item.get("seq")
            try:
                self.dispatch(item)
                self.due()
            except Exception as exc:
                self.dialog("showerror", "复核操作未完成", str(exc))
            self.publish(seq)

    def dispatch(self, item):
        widget = self.widgets.get(str(item.get("id", "")))
        if item.get("op") == "close":
            if widget:
                callback = widget.events.get("WM_DELETE_WINDOW", [])
                if callback: callback[0](None)
                else: widget.destroy()
            return
        if not widget: return
        op = item.get("op")
        if op == "set":
            widget.set_value(item.get("value", ""))
            if isinstance(widget, Combobox): widget.fire("<<ComboboxSelected>>", item)
        elif op == "select":
            widget.selection_set(*item.get("selected", []))
        elif op == "click": widget.click()
        elif op == "event": widget.fire(item.get("event", ""), item)
        self.changed = True


class Var:
    def __init__(self, master=None, value="", **_):
        if isinstance(master, (str, int)):
            value = master
        self.value, self.listeners = value, []
    def get(self): return self.value
    def set(self, value):
        self.value = value
        bridge.changed = True
        for fn in tuple(self.listeners): fn("", "", "write")
    def trace_add(self, _mode, fn):
        self.listeners.append(fn)
        return str(id(fn))

class PhotoImage:
    def __init__(self, file=None, data=None, **_): self.file, self.data = file, data


class Widget:
    kind = "Frame"
    def __init__(self, master=None, **kw):
        self.master, self.children, self.kw = master, [], dict(kw)
        bridge.next_id += 1
        self.id = f"r{bridge.next_id}"
        self.visible = master is None
        self.events, self.command, self.value = {}, kw.get("command"), ""
        self._grid = {}
        self._pack = {}
        self._items = {}
        self._selection = []
        self._textvar = kw.get("textvariable")
        self._variable = kw.get("variable")
        self._state = kw.get("state", "normal")
        self.image = kw.get("image")
        if master is not None: master.children.append(self)
        bridge.add(self)
    def pack(self, **kw):
        self._pack = kw
        self.visible = True
        bridge.changed = True
        return self
    def grid(self, **kw):
        self._grid = kw
        self.visible = True
        bridge.changed = True
        return self
    def place(self, **kw):
        self._pack = {"place": kw}
        self.visible = True
        bridge.changed = True
        return self
    def pack_forget(self):
        self.visible = False
        bridge.changed = True
    grid_remove = pack_forget
    def configure(self, **kw):
        if "values" in kw: self.values = list(kw["values"])
        self.kw.update(kw); self.command=kw.get("command", self.command)
        self._textvar=kw.get("textvariable", self._textvar); self._variable=kw.get("variable", self._variable)
        self._state=kw.get("state", self._state); bridge.changed=True
        if "image" in kw: self.image = kw["image"]
    config = configure
    def state(self, states=None):
        if states is None: return (self._state,)
        for state in states:
            if state == "disabled": self._state = "disabled"
            elif state == "!disabled": self._state = "normal"
            elif state == "readonly": self._state = "readonly"
        bridge.changed = True
    def cget(self, key): return self.kw.get(key, "")
    def __getitem__(self, key): return self.kw.get(key, "")
    def __setitem__(self, key, value): self.configure(**{key: value})
    def tag_configure(self, *_args, **_kw): pass
    def bind(self, event, fn, add=None): self.events.setdefault(event, []).append(fn); return str(id(fn))
    def fire(self, event, payload=None):
        payload = payload or {}
        if event == "<Configure>" and hasattr(self, "_review_resize"):
            self._review_resize(payload.get("width", self.winfo_width()), payload.get("height", self.winfo_height()))
        evt = types.SimpleNamespace(widget=self, x=payload.get("x",0), y=payload.get("y",0), delta=payload.get("delta",0), item=payload.get("item", ""), column=payload.get("column"), keysym=payload.get("keysym", "space" if event == "<space>" else ""), width=payload.get("width", self.winfo_width()), height=payload.get("height", self.winfo_height()))
        for fn in self.events.get(event, []): fn(evt)
    def click(self):
        if self._state == "disabled": return
        if self._variable is not None and self.kind == "Checkbutton":
            onvalue, offvalue = self.kw.get("onvalue", True), self.kw.get("offvalue", False)
            self._variable.set(offvalue if self._variable.get() == onvalue else onvalue)
        elif self._variable is not None and "value" in self.kw: self._variable.set(self.kw["value"])
        if self.command: self.command()
    def set_value(self, value):
        self.value = str(value)
        if self._textvar: self._textvar.set(self.value)
        if self._variable: self._variable.set(self.value)
        if self.kind == "Text":
            self._modified = True
            self.fire("<<Modified>>")
    def get(self, *_): return self._textvar.get() if self._textvar else self.value
    def insert(self, _where, value, *_tags): self.set_value(self.value + str(value))
    def delete(self, *_): self.set_value("")
    def edit_reset(self): pass
    def edit_modified(self, value=None):
        if value is not None: self._modified = bool(value)
        return getattr(self, "_modified", False)
    def focus_set(self):
        self.kw["_focus"] = True
        bridge.changed = True
    def focus(self, *_): return self
    def event_generate(self, event, **kwargs): self.fire(event, kwargs)
    def yview(self, *_): return (0.0, 1.0)
    def xview(self, *_): return (0.0, 1.0)
    def after(self, milliseconds, fn=None):
        return bridge.schedule(milliseconds, lambda: fn() if self.winfo_exists() else None) if fn else str(uuid.uuid4())
    def after_idle(self, fn): return self.after(0, fn)
    def after_cancel(self, token): bridge.cancel(token)
    def destroy(self):
        if not self.winfo_exists():
            return
        self._destroyed = True
        self.visible = False
        bridge.changed = True
        for child in list(self.children):
            child.destroy()
        for fn in self.events.get("<Destroy>", []): fn(types.SimpleNamespace(widget=self))
        bridge.widgets.pop(self.id, None)
        if self in bridge.windows:
            bridge.windows.remove(self)
            if self.master is None:
                bridge.running = False
        elif self.master and self in self.master.children:
            self.master.children.remove(self)
    def winfo_screenwidth(self): return 1280
    def winfo_screenheight(self): return 800
    def winfo_width(self): return int(self.kw.get("_window_width", self.kw.get("width", 800)) or 800)
    def winfo_height(self): return int(self.kw.get("_window_height", self.kw.get("height", 600)) or 600)
    def winfo_exists(self): return int(not getattr(self, "_destroyed", False))
    def title(self, value=None):
        if value is not None: self.kw["title"] = str(value); bridge.changed=True
        return self.kw.get("title", "")
    def geometry(self, value):
        self.kw["geometry"] = value
        try:
            size = value.split("+", 1)[0].split("x", 1)
            self.kw["_window_width"], self.kw["_window_height"] = int(size[0]), int(size[1])
        except (AttributeError, IndexError, ValueError):
            pass
        bridge.changed = True
    def minsize(self, width=None, height=None): self.kw["minsize"] = [width, height]
    def iconphoto(self, *_): pass
    def option_add(self, *_): pass
    def protocol(self, name, fn): self.events[name] = [lambda _e=None: fn()]
    def withdraw(self): self.visible = False; bridge.changed = True
    def deiconify(self): self.visible = True; bridge.changed = True
    def lift(self): pass
    def grab_release(self): pass
    def update(self): bridge.due()
    update_idletasks = update
    def grid_propagate(self, *_): pass
    def clipboard_clear(self): self._clipboard = ""
    def clipboard_append(self, value):
        self._clipboard = getattr(self, "_clipboard", "") + str(value)
        bridge.send({"type": "clipboard", "text": self._clipboard})
    def transient(self, *_): pass
    def grab_set(self): pass
    def columnconfigure(self, *_args, **_kw): pass
    rowconfigure = columnconfigure
    def node(self):
        node = {"id":self.id,"kind":self.kind,"children":[c.node() for c in self.children if c.visible],"text":str(self.kw.get("text", self._textvar.get() if self._textvar else "")),"disabled":self._state=="disabled","readonly":self._state=="readonly","events":list(self.events)}
        if self.kw.pop("_focus", False):
            node["focus"] = True
        if self in bridge.windows:
            node["title"] = self.title()
            node["modal"] = bool(self.master)
            node["width"], node["height"] = self.winfo_width(), self.winfo_height()
        if self.kind in ("Text", "Entry", "Spinbox"):
            for key in ("height", "width"):
                if key in self.kw: node[key] = self.kw[key]
        if self._grid: node.update({"row":self._grid.get("row",0),"col":self._grid.get("column",0),"span":self._grid.get("columnspan",1)})
        if self._pack: node["side"] = self._pack.get("side", "")
        if self.kind in ("Entry","Text","Combobox","Spinbox"): node["text"] = self.get()
        if self.kind == "Spinbox":
            node["values"] = [str(x) for x in self.kw.get("values", ())]
        if self.kind == "Label":
            font = self.kw.get("font", ())
            node["muted"] = bool(self.kw.get("foreground")) and "bold" not in str(font).casefold()
            node["heading"] = "bold" in str(font).casefold()
        if self.kind in ("Checkbutton","Radiobutton") and self._variable: node["checked"] = bool(self._variable.get() == self.kw.get("onvalue", self.kw.get("value", True)))
        if self.kind == "Button": node["primary"] = self.kw.get("style") == "Save.TButton"
        if self.image is not None:
            media = node_media(self)
            if "image" in media:
                signature = hashlib.sha256(media["image"].encode("ascii")).hexdigest() if media["image"] else ""
                if signature == getattr(self, "_last_image_signature", None):
                    media.pop("image")
                self._last_image_signature = signature
            node.update(media)
        return node


class Root(Widget):
    kind="Frame"
    def __init__(self, *a, **kw):
        super().__init__(None, *a, **kw)
        self.visible = True
        bridge.windows.append(self)
    def mainloop(self): bridge.loop()
class Toplevel(Root):
    def __init__(self, master=None, *a, **kw):
        Widget.__init__(self, None, *a, **kw)
        self.master = master
        self.visible = True
        bridge.windows.append(self)
class Frame(Widget): pass
class Label(Widget): kind="Label"
class Button(Widget): kind="Button"
class Checkbutton(Button): kind="Checkbutton"
class Radiobutton(Button): kind="Radiobutton"
class Entry(Widget): kind="Entry"
class Text(Widget):
    kind = "Text"

    def _offset(self, index):
        # WinUI TextBox.Select uses UTF-16 offsets, including non-BMP text.
        count = {"end": len(self.value), "1.0": 0}.get(index)
        if count is None:
            count = int(index.removeprefix("1.0+").removesuffix("c"))
        return len(self.value[:count].encode("utf-16-le")) // 2

    def tag_add(self, tag, start, end):
        if tag == "difference":
            self.kw["_highlight"] = (self._offset(start), self._offset(end))
            bridge.changed = True

    def see(self, index):
        self.kw["_caret"] = self._offset(index)
        bridge.changed = True

    def yview_moveto(self, fraction):
        # Story details request the beginning when the selected row changes.
        self.see("end" if fraction else "1.0")

    def node(self):
        result = super().node()
        if "_caret" in self.kw:
            result["caret"] = self.kw.pop("_caret")
        if "_highlight" in self.kw:
            result["caret"], result["selectionEnd"] = self.kw.pop("_highlight")
        return result



class Combobox(Widget):
    kind="Combobox"
    def __init__(self,*a,**kw): self.values=kw.get("values",[]); super().__init__(*a,**kw)
    def current(self, value=None):
        if value is None:
            try:return self.values.index(self.get())
            except ValueError:return -1
        self.set_value(self.values[value]); return value
    def node(self): n=super().node(); n["values"]=list(self.values); return n
class Spinbox(Entry): kind="Spinbox"
class Progressbar(Widget):
    kind = "Progressbar"

    def node(self):
        node = super().node()
        if self.kw.get("mode", "determinate") == "determinate":
            maximum = max(1, float(self.kw.get("maximum", 100)))
            node["value"] = min(100, max(0, 100 * float(self.kw.get("value", 0)) / maximum))
        return node

class Scrollbar(Widget):
    kind = "Scrollbar"
    def set(self, *_): pass
class Treeview(Widget):
    kind="Treeview"
    def __init__(self,*a,**kw): self.columns=kw.get("columns",[]); self.headings={}; self.widths={}; super().__init__(*a,**kw)
    def heading(self,key,**kw): self.headings[key]=kw.get("text",key)
    def column(self,key, **kw):
        if "width" in kw: self.widths[key] = kw["width"]
    def insert(self, _parent, _index, iid=None, values=(), **kw):
        iid = str(uuid.uuid4() if iid is None else iid)
        self._items[iid] = {"id": iid, "values": [str(x) for x in values], **kw}
        self._rows_changed = bridge.changed = True
        return iid
    def delete(self,*ids):
        self._rows_changed = bridge.changed = True
        for iid in ids:
            self._items.pop(str(iid), None)
        self._selection = [iid for iid in self._selection if iid in self._items]
    def get_children(self,*_): return tuple(self._items)
    def item(self,iid, option=None, **kw):
        if kw:
            self._items[iid].update(kw)
            self._rows_changed = bridge.changed = True
        result=self._items.get(iid,{})
        return result.get(option, "") if option else result
    def selection(self): return tuple(self._selection)
    def selection_set(self,*ids):
        flattened=[]
        for item in ids:
            flattened.extend(item if isinstance(item, (list, tuple, set)) else (item,))
        self._selection=[str(x) for x in flattened if str(x) in self._items]
        bridge.changed = True
        bridge.schedule(0, lambda: self.fire("<<TreeviewSelect>>"))
    def selection_add(self,*ids):
        self._selection.extend(str(x) for x in ids if str(x) in self._items and str(x) not in self._selection)
    def focus(self, iid=None):
        if iid is not None:self._selection=[iid]
        return self._selection[0] if self._selection else ""
    def see(self, iid):
        self.kw["_reveal"] = str(iid)
        bridge.changed = True
    def yview(self,*_): pass
    def identify_row(self, y):
        if getattr(self, "_event_item", ""): return self._event_item
        rows=list(self._items)
        return rows[min(len(rows)-1, max(0, int(float(y)) // 32))] if rows else ""
    def identify_column(self, x):
        if getattr(self, "_event_column", None): return f"#{self._event_column}"
        total=0
        for index, key in enumerate(self.columns, 1):
            total += int(self.widths.get(key, 100) or 100)
            if float(x) < total: return f"#{index}"
        return ""
    def index(self, item): return list(self._items).index(str(item))
    def fire(self, event, payload=None):
        payload = payload or {}
        self._event_item, self._event_column = payload.get("item", ""), payload.get("column")
        try: return super().fire(event, payload)
        finally: self._event_item, self._event_column = "", None
    def node(self):
        n=super().node()
        n.update({"headings":[self.headings.get(k,k) for k in self.columns],"widths":[self.widths.get(k) for k in self.columns],"selected":self._selection,"multi":self.kw.get("selectmode") == "extended"})
        if "_reveal" in self.kw:
            n["reveal"] = self.kw.pop("_reveal")
        if getattr(self, "_rows_changed", True):
            n["rows"] = list(self._items.values())
            self._rows_changed = False
        return n
class Canvas(Widget, CanvasMixin):
    kind="Canvas"
    def __init__(self, master=None, **kw):
        Widget.__init__(self, master, **kw)
        self._changed_media = True
        if hasattr(self, "_init_review_canvas"):
            options = dict(kw)
            width, height = options.pop("width", 1), options.pop("height", 1)
            self._init_review_canvas(width=width, height=height, **options)
    def node(self):
        result = Widget.node(self)
        if self._changed_media:
            result.update(node_media(self))
            self._changed_media = False
        if self.kw.pop("_move_view", False):
            result["moveView"] = [self._review_x, self._review_y]
        return result

    def xview_moveto(self, fraction):
        CanvasMixin.xview_moveto(self, fraction)
        self.kw["_move_view"] = bridge.changed = True

    def yview_moveto(self, fraction):
        CanvasMixin.yview_moveto(self, fraction)
        self.kw["_move_view"] = bridge.changed = True

    # WinUI sends points relative to the entire canvas, even when panned.
    def canvasx(self, x): return float(x)
    def canvasy(self, y): return float(y)

    def configure(self, **kw):
        Widget.configure(self, **kw)
        if hasattr(CanvasMixin, "configure"): CanvasMixin.configure(self, **kw)
    config = configure
    def delete(self, tag_or_id):
        self._changed_media = bridge.changed = True
        return CanvasMixin.delete(self, tag_or_id)
    def winfo_width(self): return CanvasMixin.winfo_width(self)
    def winfo_height(self): return CanvasMixin.winfo_height(self)
    def _add_item(self, *args):
        self._changed_media = bridge.changed = True
        return super()._add_item(*args)
    def create_text(self, x, y, **options): return self._add_item("text", [float(x), float(y)], options)
    def xview(self, mode=None, value=None):
        if mode == "moveto" and value is not None: self.xview_moveto(value)
        return (0.0, 1.0)
    def yview(self, mode=None, value=None):
        if mode == "moveto" and value is not None: self.yview_moveto(value)
        return (0.0, 1.0)
class Style:
    def __init__(self,*_): pass
    def theme_use(self,*_): pass
    def configure(self,*_a,**_kw): pass
    def map(self,*_a,**_kw): pass

def _dialog(name):
    def call(*args, **kw):
        title=args[0] if args else kw.get("title",""); message=args[1] if len(args)>1 else kw.get("message","")
        return bridge.dialog(name,title,message,initialdir=kw.get("initialdir"),filetypes=kw.get("filetypes"))
    return call

def install():
    tk=types.ModuleType("tkinter"); ttk=types.ModuleType("tkinter.ttk")
    for module in (tk,ttk):
        for cls in (Frame,Label,Button,Checkbutton,Radiobutton,Entry,Text,Combobox,Spinbox,Progressbar,Scrollbar,Treeview,Canvas): setattr(module,cls.__name__,cls)
    tk.Tk,tk.Toplevel,tk.StringVar,tk.BooleanVar,tk.IntVar,tk.PhotoImage,tk.END=Root,Toplevel,Var,Var,Var,PhotoImage,"end"
    ttk.Style=Style
    messagebox=types.ModuleType("tkinter.messagebox"); filedialog=types.ModuleType("tkinter.filedialog")
    for name in ("askyesno","askokcancel","askyesnocancel","showerror","showinfo","showwarning") : setattr(messagebox,name,_dialog(name))
    for name in ("askopenfilename","askopenfilenames","askdirectory","asksaveasfilename"): setattr(filedialog,name,_dialog(name))
    tk.ttk,tk.messagebox,tk.filedialog=ttk,messagebox,filedialog
    sys.modules.update({"tkinter":tk,"tkinter.ttk":ttk,"tkinter.messagebox":messagebox,"tkinter.filedialog":filedialog})
    image_tk = types.ModuleType("PIL.ImageTk")
    image_tk.PhotoImage = PhotoImageProxy
    sys.modules["PIL.ImageTk"] = image_tk

def main(argv=None):
    global bridge
    argv=list(sys.argv[1:] if argv is None else argv)
    if not argv: raise SystemExit("usage: review_host.py <review-script> [arguments]")
    pipe=os.environ.get("LOCALAI_REVIEW_PIPE")
    if not pipe: raise SystemExit("LOCALAI_REVIEW_PIPE is required")
    script=Path(argv.pop(0)).resolve()
    if not script.is_file(): raise SystemExit(f"review script not found: {script}")
    bridge=Bridge(pipe); install()
    sys.path.insert(0,str(script.parent)); old_argv=sys.argv[:]
    try:
        sys.argv=[str(script),*argv]
        runpy.run_path(str(script),run_name="__main__")
    finally:
        sys.argv=old_argv

if __name__ == "__main__": main()
