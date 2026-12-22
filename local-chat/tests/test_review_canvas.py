import base64
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parents[1] / "src" / "QwenLocalChat.WinUI" / "ReviewHost"))
from review_canvas import HeadlessCanvas, PhotoImageProxy, encode_image


class _Image:
    width = 4
    height = 3

    def save(self, output, format):
        self.format = format
        output.write(b"png-pixels")


class ReviewCanvasTests(unittest.TestCase):
    def test_retains_image_and_overlay_geometry(self):
        canvas = HeadlessCanvas(width=200, height=100)
        image = PhotoImageProxy(_Image())
        canvas.create_image(10, 12, image=image, anchor="nw")
        canvas.create_rectangle(1, 2, 30, 40, outline="#29C8BF", width=2, dash=(4, 3), tags="mark")
        canvas.configure(scrollregion=(0, 0, 400, 300))
        canvas.xview_moveto(.5)
        canvas.yview_moveto(.5)
        node = canvas.node_media()
        self.assertEqual("image", node["items"][0]["kind"])
        self.assertEqual([10.0, 12.0], node["items"][0]["coordinates"])
        self.assertEqual("nw", node["items"][0]["anchor"])
        self.assertEqual([1.0, 2.0, 30.0, 40.0], node["items"][1]["coordinates"])
        self.assertGreater(node["scroll_x"], 0)
        self.assertGreater(node["scroll_y"], 0)
        self.assertEqual(b"png-pixels", base64.b64decode(node["items"][0]["image"]))

    def test_tag_delete_and_canvas_coordinates_follow_scroll(self):
        canvas = HeadlessCanvas(width=20, height=20)
        first = canvas.create_rectangle(0, 0, 1, 1, tags=("keep",))
        canvas.create_rectangle(2, 2, 3, 3, tags="remove")
        canvas.delete("remove")
        self.assertEqual(1, len(canvas.node_media()["items"]))
        canvas.configure(scrollregion=(0, 0, 120, 120))
        canvas.xview_moveto(.5)
        canvas.yview_moveto(.5)
        self.assertGreater(canvas.canvasx(0), 0)
        self.assertGreater(canvas.canvasy(0), 0)
        canvas.coords(first, 4, 5, 6, 7)
        self.assertEqual([4.0, 5.0, 6.0, 7.0], canvas.node_media()["items"][0]["coordinates"])

    def test_encode_image_rejects_unknown_object(self):
        self.assertIsNone(encode_image(object()))


if __name__ == "__main__":
    unittest.main()
