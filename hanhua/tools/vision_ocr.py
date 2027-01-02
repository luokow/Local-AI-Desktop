"""Local screenshot input and CPU text detection. Unity data is opt-in, no game process access."""
from __future__ import annotations

from dataclasses import dataclass
import hashlib
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import time

from PIL import Image, ImageOps


@dataclass
class Screenshot:
    path: Path
    digest: str
    image: Image.Image

    def check_current(self):
        if not self.path.is_file() or self.path.stat().st_size > 50 * 1024**2 or _digest(self.path.read_bytes()) != self.digest:
            raise ValueError("截图已有变化，请重新选择。")


def _digest(data):
    return hashlib.sha256(data).hexdigest()


def read_screenshot(path):
    path = Path(path)
    try:
        if not path.is_file() or path.stat().st_size > 50 * 1024**2:
            raise ValueError("请选择 50 MB 以内的本地图片。")
        raw = path.read_bytes()
        with Image.open(io.BytesIO(raw), formats=("PNG","JPEG","WEBP","BMP")) as im:
            if im.width * im.height > 25_000_000 or getattr(im, "is_animated", False):
                raise ValueError("请选择 2500 万像素以内的单帧图片。")
            image = ImageOps.exif_transpose(im).convert("RGBA")
        image.info.clear()
        return Screenshot(path, _digest(raw), image)
    except (OSError, Image.DecompressionBombError, SyntaxError) as exc:
        raise ValueError("图片无法打开，请选完整的 PNG、JPG、WebP 或 BMP。") from exc


def _paths():
    home = Path(os.environ.get("LOCALAPPDATA",""))
    mit = os.getenv("HANHUA_MIT_ROOT","").strip()
    if not mit:
        # A previous desktop build passed this through only for comic tasks.
        try:
            workspace = os.environ.get("QWEN_LOCAL_CHAT_ROOT","").strip()
            if not workspace and home.is_absolute():
                workspace = (home/"Local AI/workspace.txt").read_text("utf-8-sig").strip()
            if Path(workspace).is_absolute():
                settings = json.loads((Path(workspace)/"data/settings.json").read_text("utf-8-sig"))
                pack = Path(settings["hanhua_pack_root"])
                from local_qwen import selected_pack_root
                active = selected_pack_root() or Path(__file__).resolve().parents[1]
                if pack.is_absolute() and pack.resolve() == active:
                    mit = settings["hanhua_mit_root"]
        except (ValueError, TypeError, OSError, KeyError):
            pass
    if not home.is_absolute() or not mit or not Path(mit).is_absolute():
        raise ValueError("缺少本机文字检测环境，不能定位文字框。")
    return Path(mit)/".venv/Scripts/python.exe", home/"LocalAI-UIReview/rapidocr-3.10.1"


def _detector(mode):
    python, runtime = _paths()
    if not python.is_file() or not (runtime/"rapidocr").is_dir():
        raise ValueError("未找到本机 OCR，不能定位文字框。")
    env = dict(os.environ, PYTHONPATH=str(runtime), PIP_NO_INDEX="1", PYTHONUTF8="1", PYTHONDONTWRITEBYTECODE="1",
               HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1", HF_HUB_DISABLE_TELEMETRY="1")
    command = [str(python), "-B", "-s", "-X", "utf8", str(Path(__file__).resolve()), mode]
    return subprocess.Popen(command, env=env, cwd=Path(__file__).resolve().parent, stdin=subprocess.PIPE,
                            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                            creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))


class BatchReader:
    """One CPU reader per explicit book scan. No listening socket or persistent image cache."""
    mode = "--batch"

    def __init__(self):
        self.process = None
        self.comic_checked = None

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    def close(self):
        child, self.process = self.process, None
        if child:
            if child.poll() is None:
                child.kill()
            child.wait()
            child.stdin.close()
            child.stdout.close()

    def __call__(self, session, image):
        import threading
        from queue import Empty, Queue
        session.checkpoint()
        original = not getattr(session,"reading_output",False)
        if original:
            self.comic_checked = None
        if not self.process:
            self.process = _detector(self.mode)
        proc = self.process
        data, result = io.BytesIO(), Queue()
        image.save(data, format="PNG")
        packet = data.getvalue()

        def exchange():
            try:
                # High bit marks an output crop sheet; supplemental discovery belongs to original pages only.
                header = len(packet) | (int(getattr(session,"reading_output",False)) << 63)
                proc.stdin.write(header.to_bytes(8,"big"))
                proc.stdin.write(packet)
                proc.stdin.flush()
                for line in proc.stdout:
                    if line.startswith(b"LOCAL_OCR "):
                        result.put(json.loads(line[10:]))
                        return
            except (OSError, ValueError):
                pass
            result.put(None)

        thread = threading.Thread(target=exchange, daemon=True)
        thread.start()
        try:
            end = time.monotonic() + 100
            while True:
                session.checkpoint()
                try:
                    rows = result.get(timeout=.12)
                    if isinstance(rows,dict) and original:
                        self.comic_checked = rows.get("comic_checked") is True
                        rows = rows.get("rows")
                    if not isinstance(rows, list):
                        raise ValueError("本机识字未完成。")
                    return rows
                except Empty:
                    if time.monotonic() > end:
                        raise ValueError("本机识字超时。")
        except BaseException:
            self.close()
            thread.join(timeout=1)
            raise

    def read_output(self, image, checkpoint, boxes):
        """Pack localized captions on one sheet and return page coordinates."""
        from types import SimpleNamespace
        from image_regions import valid_box
        session = SimpleNamespace(checkpoint=checkpoint,reading_output=True)
        targets = []
        for box in boxes:
            if not valid_box(box,image.size):
                continue
            x,y,r,b = box
            pad = max(5,min(18,min(r-x,b-y)//5))
            targets.append((max(0,x-pad),max(0,y-pad),min(image.width,r+pad),min(image.height,b+pad)))
        if not targets:
            return []
        if (sum((r-x+28)*(b-y+28) for x,y,r,b in targets)>image.width*image.height*.6
                or any(max(r-x,b-y)>1150 for x,y,r,b in targets)):
            return self(session,image)
        positions = []
        left = top = 12
        width = height = 0
        for x,y,r,b in sorted(targets,key=lambda z:z[1]-z[3]):
            if left!=12 and left+r-x>940:
                left,top = 12,height+24
            rect = [left,top,left+r-x,top+b-y]
            positions.append((rect,(x,y,r,b)))
            width,height = max(width,rect[2]),max(height,rect[3])
            left = rect[2]+24
        if height>1400:
            return self(session,image)
        sheet = Image.new("RGBA",(width+12,height+12),"white")
        for rect,area in positions:
            sheet.paste(image.crop(area),rect)
        found = []
        for hit in self(session,sheet):
            if not valid_box(hit.get("box"),sheet.size):
                continue
            a,b,c,d = hit["box"]
            for (l,t,r,u),(x,y,X,Y) in positions:
                if l <= (a+c)/2 < r and t <= (b+d)/2 < u:
                    found.append(dict(hit,box=[max(x,a-l+x),max(y,b-t+y),min(X,c-l+x),min(Y,d-t+y)]))
                    break
        return found


def _detect(session, image, regions=()):
    data = io.BytesIO()
    if regions:
        data.write(json.dumps(regions).encode("ascii")+b"\n")
    image.save(data, format="PNG")
    session.checkpoint()
    with _detector("--regions" if regions else "--detect") as process:
        try:
            payload = data.getvalue()
            end = time.monotonic()+100
            while True:
                session.checkpoint()
                try:
                    output = process.communicate(payload, timeout=.18)[0]
                    break
                except subprocess.TimeoutExpired:
                    payload = None
                    if time.monotonic() > end:
                        raise ValueError("本机文字检测超时，不能定位文字框。")
        finally:
            if process.poll() is None:
                process.kill()
                process.communicate()
    if process.returncode:
        raise ValueError("本机文字检测未完成，不能定位文字框。")
    try:
        return json.loads(output.decode("utf8").splitlines()[-1])
    except (ValueError, IndexError) as exc:
        raise ValueError("本机 OCR 没有返回可核对的位置。") from exc


def ocr_for(session, shot, *, regions=()):
    session.wait()
    key = "rapidocr-3.10.1:" + shot.digest
    if regions:
        key += ":regions:" + _digest(json.dumps(regions).encode("ascii"))
    if key in session.cache:
        session.hits += 1
        session.report("已复用文字框")
        return session.cache[key]
    session.report("正在本机查找文字框")
    try:
        rows = _detect(session, shot.image, regions) if regions else _detect(session, shot.image)
    except OSError as exc:
        raise ValueError("本机 OCR 无法启动，不能定位文字框。") from exc
    session.checkpoint()
    if len(session.cache) >= 256:
        del session.cache[next(iter(session.cache))]
    session.cache[key] = rows
    return rows


def inspect_game(session, shot, state, *, preview=None, unity_root=None, unity_locked=()):
    """Either source of evidence may be missing. Only concordant evidence permits edit suggestions."""
    import vision_review as vr
    if unity_root is not None:
        if state is not None:
            raise ValueError("请在独立截图窗口对照 Unity 目录。")
        from vision_unity import inspect
        return inspect(session, shot, Path(unity_root), ocr_for, preview, locked=unity_locked)
    notices = []
    shot.check_current()
    try:
        ocr = ocr_for(session,shot)
    except ValueError as exc:
        notices.append(str(exc))
        ocr = []
    if ocr and preview is not None:
        # Reading a box before the vision model is ready never authorizes a
        # source match, a translation suggestion or a write. Do not share
        # mutable findings with the settled report.
        session.checkpoint()
        shot.check_current()
        early = []
        for hit in ocr:
            text = hit.get("raw_text") or hit["text"]
            if text.strip():
                early.append(vr.Finding("初识别", text, "", list(hit["box"]) if hit.get("box") else None,
                                        vr.kana(text), notes=["等待看图核对"]))
        if early:
            preview(vr.Report(early, partial="本机初识别"))
    entries = state.rows() if state else []
    try:
        owner = vr.work_id(state) if state is not None else ""
        report = vr.review_game(session,shot.image,ocr,entries,scope=owner + ":" + shot.digest)
        for row in report.rows:
            row.work_id = owner
        if notices:
            report.partial = "仅看图"
    except ValueError as exc:
        if not ocr:
            raise ValueError(" ".join([*notices,str(exc)])) from exc
        notices.append(str(exc))
        report = vr.game_report(shot.image,ocr,dict(name="",dialogue="",choices=[],other=[]),[])
        report.partial = "仅 OCR"
    session.checkpoint()
    shot.check_current()
    report.notices[:0] = notices
    return report


def _read_regions(pixels, boxes, engine):
    """Re-read the whole stroke extent, including fragments missed by the detector."""
    import numpy as np
    import cv2
    readings = []
    for x,y,r,b in boxes:
        gray = np.max(pixels[y:b,x:r,:3],axis=2)
        strokes = [gray,255-cv2.dilate(gray,np.ones((3,3),np.uint8))]
        result = []
        for i,ink in enumerate(strokes):
            padded = np.pad(ink,5,constant_values=255 if i else 0)
            line = engine(cv2.cvtColor(padded,cv2.COLOR_GRAY2RGB),use_det=False,use_rec=True,use_cls=False)
            if line.txts and line.scores[0]>=.72:
                result.append(line.txts[0].strip())
        readings.append(result)
    return readings


def _run_detector():
    import numpy as np
    from game_ui_review import Reader

    reader = Reader()
    if sys.argv[1:] in (["--batch"], ["--page"], ["--comic"]):
        from manga_detail import ComicPositions, ComicWorker, light_positions
        from texture_quality import check_readings, contrast_hints
        comic = ComicWorker() if sys.argv[1:] == ["--comic"] else None
        positions = ComicPositions()
        while True:
            header = sys.stdin.buffer.read(8)
            if len(header) != 8:
                return
            value = int.from_bytes(header,"big")
            packet = sys.stdin.buffer.read(value & ((1<<63)-1))
            with Image.open(io.BytesIO(packet), formats=("PNG",)) as image:
                rgba = np.asarray(image.convert("RGBA"))
                rows = reader.read(rgba)
                if comic:
                    rows = comic.compare_crop(image, rows)
                else:
                    check_readings(rgba, rows, reader.engine)
                    if not value>>63:
                        contrast_hints(rgba, rows, reader.engine)
                        comic_checked = positions.supplement(image, rows)
                        if sys.argv[1:] == ["--page"]:
                            light_positions(image, rows, reader)
                        elif sys.argv[1:] == ["--batch"]:
                            rows = {"rows":rows,"comic_checked":comic_checked}
            print("LOCAL_OCR " + json.dumps(rows,ensure_ascii=True), flush=True)
    else:
        regions = json.loads(sys.stdin.buffer.readline()) if sys.argv[1:]==["--regions"] else ()
        with Image.open(io.BytesIO(sys.stdin.buffer.read()), formats=("PNG",)) as image:
            rgba = np.asarray(image.convert("RGBA"))
            rows = reader.read(rgba)
            if regions:
                rows = [rows,_read_regions(rgba,regions,reader.engine)]
        print(json.dumps(rows,ensure_ascii=True))


if __name__ == "__main__" and sys.argv[1:] == ["--hayai"]:
    from bubble_recall_local import pack_root
    from manga_assist import HAYAI, load_hayai
    read_crop = load_hayai(pack_root() / "models" / HAYAI)
    while len(header := sys.stdin.buffer.read(8)) == 8:
        data = sys.stdin.buffer.read(int.from_bytes(header, "big"))
        with Image.open(io.BytesIO(data), formats=("PNG",)) as crop:
            print("LOCAL_OCR " + json.dumps([read_crop(crop)], ensure_ascii=True), flush=True)
elif __name__ == "__main__" and sys.argv[1:] in (["--detect"], ["--regions"], ["--batch"], ["--page"], ["--comic"]):
    _run_detector()
