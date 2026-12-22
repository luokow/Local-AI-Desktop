"""Headless media widgets used by the Local AI review host.

The translation tools already describe their images with Pillow and Tk Canvas.
This module preserves that description without importing Tk, so the WinUI host
can render the pixels and send pointer events back through the existing tool
callbacks.
"""
from __future__ import annotations

import base64
import io
from dataclasses import dataclass, field
from typing import Any


def encode_image(image: Any) -> str | None:
    """Return a lossless PNG data payload for a Pillow image or image proxy."""
    if image is None:
        return None
    if isinstance(image, PhotoImageProxy):
        return image.png
    if isinstance(image, bytes):
        return base64.b64encode(image).decode("ascii")
    save = getattr(image, "save", None)
    if not callable(save):
        return None
    output = io.BytesIO()
    image.save(output, format="PNG")
    return base64.b64encode(output.getvalue()).decode("ascii")


class PhotoImageProxy:
    """Small ImageTk.PhotoImage substitute retaining original PNG pixels."""

    def __init__(self, image: Any = None, **_: Any) -> None:
        self.image = image
        self.png = encode_image(image)
        self._width = int(getattr(image, "width", 0) or 0)
        self._height = int(getattr(image, "height", 0) or 0)

    def width(self) -> int:
        return self._width

    def height(self) -> int:
        return self._height


@dataclass
class _CanvasItem:
    item_id: int
    kind: str
    coordinates: list[float]
    options: dict[str, Any] = field(default_factory=dict)


class CanvasMixin:
    """Canvas API subset used by the released review windows.

    It deliberately records original drawing coordinates.  Canvas scrolling is
    represented independently, matching Tk's ``canvasx``/``canvasy`` contract.
    """

    def _init_review_canvas(self, *_, width: int = 1, height: int = 1, **kwargs: Any) -> None:
        self._review_canvas_width = max(1, int(width or 1))
        self._review_canvas_height = max(1, int(height or 1))
        self._review_canvas_options = dict(kwargs)
        self._review_canvas_items: list[_CanvasItem] = []
        self._review_canvas_next_id = 1
        self._review_scrollregion = (0.0, 0.0, float(self._review_canvas_width), float(self._review_canvas_height))
        self._review_x = 0.0
        self._review_y = 0.0

    def create_image(self, x: float, y: float, **options: Any) -> int:
        return self._add_item("image", [float(x), float(y)], options)

    def create_rectangle(self, *coordinates: float, **options: Any) -> int:
        if len(coordinates) != 4:
            raise ValueError("Canvas rectangles require four coordinates")
        return self._add_item("rectangle", [float(v) for v in coordinates], options)

    def _add_item(self, kind: str, coordinates: list[float], options: dict[str, Any]) -> int:
        item_id = self._review_canvas_next_id
        self._review_canvas_next_id += 1
        self._review_canvas_items.append(_CanvasItem(item_id, kind, coordinates, dict(options)))
        return item_id

    def delete(self, tag_or_id: Any) -> None:
        if tag_or_id == "all":
            self._review_canvas_items.clear()
            return
        retained: list[_CanvasItem] = []
        for item in self._review_canvas_items:
            tags = item.options.get("tags", ())
            if isinstance(tags, str):
                tags = (tags,)
            if item.item_id == tag_or_id or tag_or_id in tags:
                continue
            retained.append(item)
        self._review_canvas_items = retained

    def coords(self, item_id: int, *coordinates: float) -> tuple[float, ...] | None:
        for item in self._review_canvas_items:
            if item.item_id != item_id:
                continue
            if coordinates:
                item.coordinates = [float(v) for v in coordinates]
                return None
            return tuple(item.coordinates)
        return None

    def configure(self, **options: Any) -> None:
        if "scrollregion" in options:
            region = options["scrollregion"]
            if len(region) == 4:
                self._review_scrollregion = tuple(float(v) for v in region)
        self._review_canvas_options.update(options)

    config = configure

    def xview_moveto(self, fraction: float) -> None:
        left, _, right, _ = self._review_scrollregion
        extent = right - left
        self._review_x = max(0.0, min(float(fraction) * extent, extent - self.winfo_width()))

    def yview_moveto(self, fraction: float) -> None:
        _, top, _, bottom = self._review_scrollregion
        extent = bottom - top
        self._review_y = max(0.0, min(float(fraction) * extent, extent - self.winfo_height()))

    def scan_mark(self, x: float, y: float) -> None:
        self._review_scan = (float(x), float(y), self._review_x, self._review_y)

    def scan_dragto(self, x: float, y: float, gain: float = 10) -> None:
        if not hasattr(self, "_review_scan"):
            return
        start_x, start_y, old_x, old_y = self._review_scan
        self._review_x = max(0.0, old_x + (start_x - float(x)) * float(gain))
        self._review_y = max(0.0, old_y + (start_y - float(y)) * float(gain))

    def canvasx(self, x: float) -> float:
        return float(x) + self._review_x

    def canvasy(self, y: float) -> float:
        return float(y) + self._review_y

    def winfo_width(self) -> int:
        return self._review_canvas_width

    def winfo_height(self) -> int:
        return self._review_canvas_height

    def _review_resize(self, width: int, height: int) -> None:
        self._review_canvas_width = max(1, int(width))
        self._review_canvas_height = max(1, int(height))

    def node_media(self) -> dict[str, Any]:
        items: list[dict[str, Any]] = []
        for item in self._review_canvas_items:
            options = item.options
            entry: dict[str, Any] = {
                "id": str(item.item_id), "kind": item.kind, "coordinates": item.coordinates,
                "anchor": options.get("anchor", "center"), "tags": options.get("tags", []),
            }
            if item.kind == "image":
                entry["image"] = encode_image(options.get("image"))
            else:
                for key in ("outline", "fill", "width", "dash", "text", "font"):
                    if key in options:
                        entry[key] = options[key]
            items.append(entry)
        return {
            "canvas_width": self.winfo_width(), "canvas_height": self.winfo_height(),
            "scrollregion": list(self._review_scrollregion), "scroll_x": self._review_x, "scroll_y": self._review_y,
            "items": items,
        }


class HeadlessCanvas(CanvasMixin):
    """Constructible Canvas replacement for adapters that cannot use Tk."""

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        self._init_review_canvas(*args, **kwargs)


def node_media(widget: Any) -> dict[str, Any]:
    """Get media metadata from a canvas or an image-bearing label/widget."""
    if isinstance(widget, CanvasMixin):
        return widget.node_media()
    return {"image": encode_image(getattr(widget, "image", None))}
