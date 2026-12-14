"""Native Tk controls with the active Local AI palette and workspace spacing."""

from __future__ import annotations

from tkinter import ttk
from PIL import Image, ImageColor, ImageDraw, ImageTk


def tint(a, b, amount):
    return "#" + "".join(
        f"{round(x + (y - x) * amount):02x}"
        for x, y in zip(ImageColor.getrgb(a), ImageColor.getrgb(b))
    )


FACE = "Microsoft YaHei UI"
BODY = (FACE, -14)
SMALL = (FACE, -13)
BOLD = (FACE, -14, "bold")
FIELD = (FACE, -15)


def glyph(name, ink, size=18):
    """Monochrome line icons. The actual product mark is loaded separately."""
    scale = 4
    im = Image.new("RGBA", (24 * scale, 24 * scale))
    d = ImageDraw.Draw(im)

    def xy(coords):
        return tuple(round(v * scale) for v in coords)

    def line(*pts):
        d.line(xy(pts), fill=ink, width=7, joint="curve")

    def ring(*rect):
        d.ellipse(xy(rect), outline=ink, width=7)

    def box(*rect):
        d.rounded_rectangle(xy(rect), 9, outline=ink, width=7)

    if name == "pending":
        ring(2, 2, 22, 22)
        line(12, 6, 12, 12, 16, 15)
    elif name == "applied":
        ring(2, 2, 22, 22)
        line(7, 12, 11, 16, 17, 9)
    elif name == "kept":
        box(2, 3, 22, 21)
        line(2, 17, 8, 11, 13, 16, 17, 13, 22, 18)
        ring(14, 6, 18, 10)
    elif name == "blocked":
        ring(2, 2, 22, 22)
        line(12, 6, 12, 14)
        line(12, 16, 12, 18)
    elif name == "all":
        for x in (3, 13):
            for y in (3, 13):
                box(x, y, x + 8, y + 8)
    elif name == "star":
        line(12, 2, 15, 9, 22, 12, 15, 15, 12, 22, 9, 15, 2, 12, 9, 9, 12, 2)
    elif name in ("prev", "next", "down"):
        if name == "down":
            line(6, 9, 12, 15, 18, 9)
        elif name == "prev":
            line(15, 5, 8, 12, 15, 19)
        else:
            line(9, 5, 16, 12, 9, 19)
    elif name in ("plus", "minus"):
        line(5, 12, 19, 12)
        if name == "plus":
            line(12, 5, 12, 19)
    elif name == "arrow":
        line(3, 12, 21, 12)
        line(14, 5, 21, 12, 14, 19)
    elif name == "zoom":
        ring(3, 3, 17, 17)
        line(15, 15, 22, 22)
    return im.resize((size, size), Image.Resampling.LANCZOS)


def rounded(fill, border, radius, edge=1):
    """A stretchable field. Corners are independent of widget width or DPI."""
    dimension = 2 * radius + 6
    s = dimension * 4
    im = Image.new("RGBA", (s, s))
    draw = ImageDraw.Draw(im)
    draw.rounded_rectangle(
        (0, 0, s - 1, s - 1), radius * 4, fill=fill, outline=border, width=edge * 4
    )
    return im.resize((dimension, dimension), Image.Resampling.LANCZOS)


class WorkspaceStyle:
    def __init__(self, root, theme):
        self.root = root
        self.c = theme
        self.photos = []
        self.icons = {}
        self.style = ttk.Style(root)
        # Keep the same Tk interpreter and widgets' variables when the
        # application palette changes. Each set of image elements is local.
        name = "review" + str(len(self.style.theme_names()))
        self.style.theme_create(name, parent="default")
        self.style.theme_use(name)
        self._configure()

    def photo(self, im):
        obj = ImageTk.PhotoImage(im, master=self.root)
        self.photos.append(obj)
        return obj

    def icon(self, name, ink, size=18):
        key = (name, ink, size)
        if key not in self.icons:
            self.icons[key] = self.photo(glyph(*key))
        return self.icons[key]

    def _field(self, name, radius, normal, variants):
        def picture(fill, stroke, width=1):
            return self.photo(rounded(fill, stroke, radius, width))

        self.style.element_create(
            name,
            "image",
            picture(*normal),
            *((state, picture(*colors)) for state, colors in variants),
            border=radius + 1,
            padding=0,
            sticky="nswe",
        )

    def _button(self, name, fill, ink, stroke, under, padding, font=BODY):
        outline = self.c["accent_ink"]
        hot = tint(fill, ink, 0.08)
        pressed = tint(fill, ink, 0.15)
        disabled = tint(fill, under, 0.57)
        element = "Review" + name + ".border"
        self._field(
            element,
            8,
            (fill, stroke),
            [
                ("disabled", (disabled, tint(stroke, under, 0.48))),
                ("pressed", (pressed, pressed)),
                ("focus", (fill, outline, 2)),
                ("active", (hot, hot if stroke == fill else stroke)),
            ],
        )
        style = name + ".TButton"
        self.style.layout(
            style,
            [
                (
                    element,
                    {
                        "sticky": "nswe",
                        "children": [
                            (
                                "Button.padding",
                                {
                                    "sticky": "nswe",
                                    "children": [("Button.label", {"sticky": "nswe"})],
                                },
                            )
                        ],
                    },
                )
            ],
        )
        self.style.configure(
            style,
            background=under,
            foreground=ink,
            anchor="center",
            font=font,
            padding=padding,
            borderwidth=0,
            relief="flat",
            width=0,
            focuscolor=outline,
        )
        self.style.map(
            style,
            foreground=[("disabled", tint(ink, under, 0.42))],
            background=[("disabled", under), ("active", under), ("pressed", under)],
        )

    def _configure(self):
        c = self.c
        s = self.style
        rail, paper, surface, raised = (
            c[x] for x in ("rail", "canvas", "surface", "raised")
        )
        ink = c["ink"]
        s.configure(".", font=BODY, background=paper, foreground=ink)
        for kind, bg in [("Card", surface), ("Rail", rail), ("Paper", paper)]:
            s.configure(kind + ".TFrame", background=bg)
        s.configure(
            "Rail.Treeview",
            background=rail,
            fieldbackground=rail,
            foreground=c["rail_text"],
            font=SMALL,
            rowheight=35,
            indent=0,
            borderwidth=0,
            relief="flat",
        )
        s.layout("Rail.Treeview", [("Treeview.treearea", {"sticky": "nswe"})])
        s.layout(
            "Rail.Treeview.Item",
            [
                (
                    "Treeitem.padding",
                    {
                        "sticky": "nswe",
                        "children": [
                            ("Treeitem.image", {"side": "left", "sticky": ""}),
                            ("Treeitem.text", {"side": "left", "sticky": "nswe"}),
                        ],
                    },
                )
            ],
        )
        s.map(
            "Rail.Treeview",
            background=[("selected", c["rail_selected"])],
            foreground=[("selected", c["rail_text"])],
        )
        self._button(
            "Action", c["accent"], c["accent_text"], c["accent"], surface, (16, 9), BOLD
        )
        self._button("Quiet", raised, ink, c["border"], surface, (13, 9))
        self._button("Tool", paper, ink, c["border"], paper, (8, 7), SMALL)
        self._button("Batch", surface, ink, c["border"], paper, (12, 8))
        self._button("Reset", paper, c["muted"], paper, paper, (6, 5), SMALL)
        self._button("Ghost", surface, c["muted"], surface, surface, (9, 9))
        self._button("Rail", rail, c["rail_text"], rail, rail, (9, 9))
        self._button(
            "ActiveRail",
            c["rail_selected"],
            c["rail_text"],
            c["rail_selected"],
            rail,
            (9, 9),
            BOLD,
        )
        for style in ("Rail.TButton", "ActiveRail.TButton"):
            s.configure(style, anchor="w")
        self._field("ReviewCard.border", 13, (surface, c["border"]), [])
        s.layout("Surface.TFrame", [("ReviewCard.border", {"sticky": "nswe"})])
        s.configure("Surface.TFrame", background=paper, borderwidth=0)
        self._field(
            "ReviewInput.field",
            7,
            (raised, c["border"]),
            [
                ("focus", (raised, c["accent_ink"], 2)),
                ("disabled", (surface, c["border"])),
                ("active", (raised, tint(c["border"], ink, 0.32))),
            ],
        )
        s.element_create(
            "ReviewArrow.downarrow",
            "image",
            self.icon("down", c["muted"], 17),
            sticky="e",
        )
        for name in ("Entry", "Combobox"):
            parts = (
                [("ReviewArrow.downarrow", {"side": "right", "sticky": "e"})]
                if name == "Combobox"
                else []
            )
            parts.append(
                (
                    name + ".padding",
                    {
                        "sticky": "nswe",
                        "children": [(name + ".textarea", {"sticky": "nswe"})],
                    },
                )
            )
            key = "Review.T" + name
            s.layout(
                key, [("ReviewInput.field", {"sticky": "nswe", "children": parts})]
            )
            s.configure(
                key,
                background=surface,
                fieldbackground=raised,
                foreground=ink,
                insertcolor=ink,
                selectbackground=c["selection"],
                selectforeground=c["selection_text"],
                padding=(10, 8),
                relief="flat",
            )
            s.map(
                key,
                fieldbackground=[("readonly", raised), ("disabled", surface)],
                foreground=[("disabled", c["muted"]), ("readonly", ink)],
                selectbackground=[("!focus", raised), ("focus", c["selection"])],
                selectforeground=[("!focus", ink), ("focus", c["selection_text"])],
            )
        for field, key in [
            ("background", "raised"),
            ("foreground", "ink"),
            ("selectBackground", "selection"),
            ("selectForeground", "selection_text"),
        ]:
            self.root.option_add("*TCombobox*Listbox." + field, c[key])
        self.root.option_add("*TCombobox*Listbox.font", "{Microsoft YaHei UI} 10")
        for tag, bg, fg in [
            ("Rail", rail, c["rail_muted"]),
            ("Body", surface, c["muted"]),
        ]:
            key = tag + ".Vertical.TScrollbar"
            s.layout(
                key,
                [
                    (
                        "Vertical.Scrollbar.trough",
                        {
                            "sticky": "ns",
                            "children": [
                                (
                                    "Vertical.Scrollbar.thumb",
                                    {"expand": True, "sticky": "nswe"},
                                )
                            ],
                        },
                    )
                ],
            )
            s.configure(
                key,
                background=tint(bg, fg, 0.50),
                troughcolor=bg,
                arrowcolor=fg,
                borderwidth=0,
                width=7,
                relief="flat",
            )
            s.map(key, background=[("active", fg), ("pressed", fg)])
