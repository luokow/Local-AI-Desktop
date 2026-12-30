"""Check the final painted words, the old subtitle layout and a changed source."""
import sys
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src/QwenLocalChat.Core"))
import VideoStudioWorker as worker
from PIL import Image, ImageDraw


def painted(text, size, **options):
    draws = []
    original = ImageDraw.ImageDraw.multiline_text

    def draw(target, xy, content, *args, **kwargs):
        draws.append(content)
        return original(target, xy, content, *args, **kwargs)

    with patch.object(ImageDraw.ImageDraw, "multiline_text", draw):
        tile, (x, y) = worker.subtitle_layer(text, size, **options)
        assert 0 < x and 0 < y and x + tile.width < size[0] and y + tile.height < size[1]
    assert len(draws) == 1
    return draws[0]


def test():
    ferry = "Same lighthouse, ten years from today."
    failed = []
    for size, text in [((896, 768), ferry), ((320, 200), ferry), ((384, 384), ferry),
                       ((576, 512), "Come back for the very last ferry!"),
                       ((480, 360), "You won't believe what we found.")]:
        lines = painted(text, size)
        print(size, repr(lines))
        if ' '.join(lines.splitlines()) != text or len(lines.splitlines()) > 3:
            failed.append((size, lines))
    assert not failed, failed
    for text in ("明天，咱们再去灯塔。", "長い橋を渡って灯台に行こう。", "中文\n第二行", "Wait!"):
        assert painted(text, (480, 320)) == painted(text, (480, 320), legacy=True)
    assert painted("First line.\nSecond line.", (320, 200)) == "First line.\nSecond line."
    token = "Supercalifragilisticexpialidocious"
    assert painted(token, (180, 126)).replace("\n", "") == token
    assert painted(ferry, (896, 768), legacy=True).endswith("tod\nay.")
    print("Kept word boundaries, explicit line breaks, CJK lettering and a long single token.")
    shape = (384, 384)
    clean = Image.new("RGB", shape, (55, 92, 130))
    layers = worker.caption_candidates(ferry, shape)
    assert len(layers) == 2
    assert len(worker.caption_candidates("Hello!", shape)) == 1
    current = worker.subtitle_layer(ferry, shape)
    with patch.object(worker, "subtitle_layer", side_effect=[current, ValueError("caption-too-long")]):
        assert worker.caption_candidates(ferry, shape) == (current,)
    for layer in layers:
        master = clean.copy()
        master.paste(layer[0], layer[1], layer[0])
        worker.verify_picture(master, layers, clean)
        try:
            worker.verify_picture(master, layers, Image.new("RGB", shape, "red"))
        except ValueError as error:
            assert str(error) == "caption-cut-changed"
        else:
            raise AssertionError("Accepted a different underlying shot")
    print("Old and new captions accepted; unrelated picture refused.")


if __name__ == "__main__":
    test()
