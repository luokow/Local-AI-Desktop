"""Local-only bridge from the regular RPG Maker job to UI-text review.

This module creates previews and a report below the existing per-output work
directory.  It never writes the game source or its Chinese copy.  The caller
may use the returned report to decide which independently safe texture updates
to apply later.
"""

from __future__ import annotations

import json
import os
import subprocess
import tempfile
import uuid
from collections.abc import Callable
from pathlib import Path
from typing import Any

import local_qwen
import rm_embed
from ui_assets import _SHEETS

TOOLS = Path(__file__).resolve().parent
_RUNTIME_RELATIVE = Path("LocalAI-UIReview") / "rapidocr-3.10.1"
_IMAGE_SUFFIXES = {".png", ".png_", ".rpgmvp"}


def publish_link(dest: Path, index: Path) -> Path:
    """Put a local report entry next to the launcher without copying artwork."""
    from rm_ui_report import render_entry

    root = dest.resolve(strict=True)
    prefix = b"<!doctype html><!-- Local AI: RM UI review link v2 -->"
    body = prefix + render_entry(index.resolve(strict=True).as_uri()).encode("utf-8")
    for suffix in ("", "（Local AI）", "（" + uuid.uuid4().hex[:8] + "）"):
        path = root / f"贴图汉化报告{suffix}.html"
        if path.is_symlink() or (path.exists() and not path.is_file()):
            continue
        if path.exists():
            with path.open("rb") as fp:
                if fp.read(len(prefix)) != prefix:
                    continue
        with tempfile.NamedTemporaryFile(dir=root, delete=False) as fp:
            tmp = Path(fp.name)
            fp.write(body)
        try:
            os.replace(tmp, path)
        finally:
            tmp.unlink(missing_ok=True)
        return path
    raise OSError("未找到可用的本机报告入口")


def _result(
    status: str, message: str, *, report: Path | None = None, summary: Any = None
) -> dict[str, Any]:
    return {
        "status": status,
        "report": str(report.resolve()) if report is not None else None,
        "summary": summary,
        "message": message,
    }


def _layout(root: Path) -> tuple[Path, Path] | None:
    for image, data in (
        (root / "www" / "img", root / "www" / "data"),
        (root / "img", root / "data"),
    ):
        if image.is_dir() and (data / "System.json").is_file():
            return image, data
    return None


def _has_scannable_image(image_root: Path) -> bool:
    resolved = image_root.resolve()
    return any(
        path.is_file()
        and path.suffix.lower() in _IMAGE_SUFFIXES
        and path.relative_to(image_root).parts[0].casefold() not in _SHEETS
        and path.resolve().is_relative_to(resolved)
        for path in image_root.rglob("*")
    )


def _runtime_root() -> Path:
    base = Path(os.environ.get("LOCALAPPDATA") or "")
    return base / _RUNTIME_RELATIVE


def _app_mit_root() -> Path | None:
    """Some desktop game launchers only forward the OCR path for manga jobs.

    Read only the active workspace configuration, never the game directory.
    Ignore settings for another installation and all relative executable paths.
    """
    workspace = os.environ.get("QWEN_LOCAL_CHAT_ROOT", "").strip()
    try:
        if not workspace:
            base = Path(os.environ.get("LOCALAPPDATA", ""))
            if not base.is_absolute():
                return None
            workspace = (
                (base / "Local AI/workspace.txt")
                .read_text(encoding="utf-8-sig")
                .strip()
            )
        chat = Path(workspace)
        if not chat.is_absolute():
            return None
        settings = json.loads(
            (chat / "data/settings.json").read_text(encoding="utf-8-sig")
        )
        pack = Path(settings["hanhua_pack_root"])
        runtime = Path(settings["hanhua_mit_root"])
        if (
            pack.is_absolute()
            and runtime.is_absolute()
            and pack.resolve() == TOOLS.parent
        ):
            return runtime
    except (OSError, ValueError, TypeError, KeyError):
        return None
    return None


def _mit_python() -> Path:
    raw = os.environ.get("HANHUA_MIT_ROOT", "").strip()
    root = Path(raw) if raw else (_app_mit_root() or local_qwen.mit_root())
    return root / ".venv" / "Scripts" / "python.exe"


def _emit(message: str, progress: Callable[[str], None] | None) -> None:
    if progress is not None:
        progress(message)
    else:
        local_qwen.log(message)


def _glossary_mapping(path: Path | None) -> dict[str, str]:
    """Read a supplied JSON map or the normal Local AI text glossary."""
    if path is not None:
        try:
            value = json.loads(path.read_text(encoding="utf-8-sig"))
        except (OSError, UnicodeError, json.JSONDecodeError):
            value = None
        if isinstance(value, dict):
            return {
                source: target
                for source, target in value.items()
                if isinstance(source, str)
                and isinstance(target, str)
                and source
                and target
            }
        try:
            raw = path.read_text(encoding="utf-8-sig")
        except (OSError, UnicodeError):
            raw = ""
    else:
        raw = str(os.environ.get("HANHUA_GLOSSARY") or "")
    return {item["source"]: item["target"] for item in local_qwen.glossary_terms(raw)}


def run_review(
    source: Path,
    dest: Path,
    work: Path,
    *,
    glossary: Path | None = None,
    decisions: dict | None = None,
    progress: Callable[[str], None] | None = None,
) -> dict[str, Any]:
    """Run the local UI-image preview worker for one recognized RPG Maker game.

    It returns ``skipped`` when the optional OCR runtime or applicable assets
    are unavailable.  A subprocess failure returns ``error`` and deliberately
    withholds any partial report from downstream writeback.
    """
    source = Path(source).resolve()
    dest = Path(dest).resolve()
    work = Path(work).resolve()
    layout = _layout(source)
    if layout is None or rm_embed.find_data_dir(source) is None:
        return _result("skipped", "未找到可识别的 RPG Maker 游戏目录，贴图预检未运行。")
    image_root, source_data = layout
    if not _has_scannable_image(image_root):
        return _result("skipped", "游戏没有可扫描的图片资源，贴图预检未运行。")
    runtime = _runtime_root()
    if not (runtime / "rapidocr" / "__init__.py").is_file():
        return _result("skipped", "RapidOCR 本地运行库不可用，贴图预检已跳过。")
    python = _mit_python()
    if not python.is_file():
        return _result("skipped", "本地贴图工具环境不可用，贴图预检已跳过。")

    if work.is_relative_to(source):
        return _result("skipped", "贴图预检工作目录位于原游戏内，已跳过以保护原件。")

    review_root = work / "ui-review"
    if not review_root.resolve().is_relative_to(work):
        return _result("skipped", "贴图预检目录指向工作目录外，已跳过以保护文件范围。")
    output = review_root / uuid.uuid4().hex
    output.parent.mkdir(parents=True, exist_ok=True)
    script = TOOLS / "game_ui_review.py"
    command = [
        str(python),
        "-B",
        "-s",
        "-X",
        "utf8",
        str(script),
        str(source),
        str(output),
        "--scope",
        "ui",
        "--port",
        str(local_qwen.LOCAL_PORT),
        "--alias",
        local_qwen.fill_local_model(),
    ]
    source_actors = source_data / "Actors.json"
    if source_actors.is_file():
        command.extend(("--actors", str(source_actors)))
    target_data = (
        dest / "www" / "data" if (dest / "www" / "data").is_dir() else dest / "data"
    )
    target_actors = target_data / "Actors.json"
    if target_actors.is_file():
        command.extend(("--target-actors", str(target_actors)))
    command.extend(("--target-data", str(target_data)))
    supplied = (
        Path(glossary) if glossary is not None and Path(glossary).is_file() else None
    )
    glossary_map = _glossary_mapping(supplied)
    if glossary_map:
        glossary_path = review_root / ("glossary-" + uuid.uuid4().hex + ".json")
        glossary_path.write_text(
            json.dumps(glossary_map, ensure_ascii=False), encoding="utf-8"
        )
        command.extend(("--glossary", str(glossary_path)))
    prior = None
    child_env = os.environ.copy()
    child_env["PYTHONPATH"] = str(runtime)
    child_env["PIP_NO_INDEX"] = "1"
    child_env["NO_PROXY"] = "*"
    child_env["no_proxy"] = "*"
    _emit("正在本机检查游戏贴图中的文字。", progress)
    try:
        if decisions and decisions.get("resolved"):
            prior = review_root / ("resolved-" + uuid.uuid4().hex + ".json")
            prior.write_text(json.dumps({
                "resolved": decisions["resolved"], "terms": decisions.get("terms", {})
            }, ensure_ascii=False), encoding="utf-8")
            command.extend(("--resolved-ui", str(prior)))
        return _collect(command, child_env, output, progress)
    finally:
        if prior is not None:
            prior.unlink(missing_ok=True)
        if glossary_map:
            glossary_path.unlink(missing_ok=True)


def _collect(command, child_env, output, progress):
    try:
        process = subprocess.Popen(
            command,
            cwd=str(TOOLS),
            env=child_env,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except OSError as exc:
        return _result("error", f"贴图预检无法启动。{exc}")
    lines: list[str] = []
    assert process.stdout is not None
    for line in process.stdout:
        item = line.strip()
        if item:
            lines.append(item)
            if len(lines) > 8:
                lines.pop(0)
            _emit(item, progress)
    code = process.wait()
    report = output / "report.json"
    if code not in (0, 2):
        detail = lines[-1] if lines else f"退出代码 {code}"
        return _result("error", f"贴图预检未完成。{detail}")
    try:
        content = json.loads(report.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        return _result("error", f"贴图预检未生成有效报告。{exc}")
    summary = content.get("summary") if isinstance(content, dict) else None
    if not isinstance(summary, dict):
        return _result("error", "贴图预检报告缺少汇总，已阻止后续写入。")
    if code == 2:
        _emit("贴图预检部分图片失败，已保留可复核报告。", progress)
        return _result(
            "partial",
            "贴图预检部分失败，已保留报告且禁止自动写入。",
            report=report,
            summary=summary,
        )
    _emit("贴图预检完成，未核准贴图保留原样。", progress)
    return _result("ok", "贴图预检完成。", report=report, summary=summary)
