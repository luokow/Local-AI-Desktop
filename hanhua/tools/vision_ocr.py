"""Screenshot input and optional local CPU text detection. No game process or folder access."""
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
                if pack.is_absolute() and pack.resolve() == Path(__file__).resolve().parents[1]:
                    mit = settings["hanhua_mit_root"]
        except (ValueError, TypeError, OSError, KeyError):
            pass
    if not home.is_absolute() or not mit or not Path(mit).is_absolute():
        raise ValueError("缺少本机文字检测环境，不能定位文字框。")
    return Path(mit)/".venv/Scripts/python.exe", home/"LocalAI-UIReview/rapidocr-3.10.1"


def _detect(session, image):
    python, runtime = _paths()
    if not python.is_file() or not (runtime/"rapidocr").is_dir():
        raise ValueError("未找到本机 OCR，不能定位文字框。")
    data = io.BytesIO()
    image.save(data, format="PNG")
    env = dict(os.environ, PYTHONPATH=str(runtime), PIP_NO_INDEX="1", PYTHONUTF8="1", PYTHONDONTWRITEBYTECODE="1")
    session.checkpoint()
    command = [str(python), "-B", "-s", "-X", "utf8", str(Path(__file__).resolve()), "--detect"]
    with subprocess.Popen(command, env=env, cwd=Path(__file__).resolve().parent, stdin=subprocess.PIPE,
                          stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                          creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0)) as process:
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


def ocr_for(session, shot):
    session.wait()
    key = "rapidocr-3.10.1:" + shot.digest
    if key in session.cache:
        session.hits += 1
        session.report("已复用文字框")
        return session.cache[key]
    session.report("正在本机查找文字框")
    try:
        rows = _detect(session, shot.image)
    except OSError as exc:
        raise ValueError("本机 OCR 无法启动，不能定位文字框。") from exc
    session.checkpoint()
    if len(session.cache) >= 256:
        del session.cache[next(iter(session.cache))]
    session.cache[key] = rows
    return rows


def inspect_game(session, shot, state, *, preview=None):
    """Either source of evidence may be missing. Only concordant evidence permits edit suggestions."""
    import vision_review as vr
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


def _run_detector():
    import numpy as np
    from game_ui_review import Reader

    with Image.open(io.BytesIO(sys.stdin.buffer.read()), formats=("PNG",)) as image:
        rows = Reader().read(np.asarray(image.convert("RGBA")))
    print(json.dumps(rows,ensure_ascii=True))


if __name__ == "__main__" and sys.argv[1:] == ["--detect"]:
    _run_detector()
