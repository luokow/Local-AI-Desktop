"""Inspect game-facing text before starting a translator. Publish verified copies only."""
from __future__ import annotations

import argparse
import importlib
import json
import os
import re
import shutil
import stat
import sys
import tempfile
from pathlib import Path
from typing import Any

import local_qwen
import translate_direct


def format_at(root: Path) -> str | None:
    if not root.is_dir():
        return None
    if any((root / prefix / "data/scenario").is_dir() for prefix in ("", "resources/app")):
        return "tyrano_text"
    archive = root / "resources/app.asar"
    if archive.is_file():
        import tyrano_asar
        return "tyrano_asar" if tyrano_asar.recognizes(archive) else "electron"
    app = root / "resources/app"
    if ((app / "package.json").is_file()
            or ((app / "game/src/i18n.js").is_file() and (app / "game/content/vn").is_dir())):
        return "electron"
    if (root / "game").is_dir() and (
        (root / "renpy").is_dir() or any((root / "game").glob("*.rpy*")) or any((root / "game").glob("*.rpa"))
    ):
        return "renpy_text"
    if (root / "Data/BasicData.wolf").is_file() or (root / "Data.wolf").is_file():
        return "wolf_table"
    if (root / "Content").is_dir() or (root / "Engine").is_dir():
        import unreal_text
        content = unreal_text.content_dir(root)
        if content:
            if any((content / "Paks").glob("*.utoc")) or any((content / "Paks").glob("*.ucas")):
                return "unreal_release"
            if any((content / "Paks").glob("*.pak")):
                return "unreal_pak"
            if any((content / name).is_dir() for name in ("Localization", "Paks")):
                return "unreal_text"
    if (root / "project.godot").is_file():
        return "godot_text"
    if any(root.glob("*.pck")):
        return "godot_pck"
    for exe in root.glob("*.exe"):
        if exe.stat().st_size >= 12:
            with exe.open("rb") as stream:
                stream.seek(-4, 2)
                if stream.read() == b"GDPC":
                    return "godot_pck"
    return None


def resolve(path: Path) -> tuple[Path, str] | None:
    root = path.expanduser().resolve()
    if root.is_file():
        root = root.parent
    if not root.is_dir():
        return None
    # A Windows Unreal export can put its only launcher in the directory
    # above the project's Content folder. Keep it in the translated copy.
    if root.name.casefold() == "paks" and root.parent.name.casefold() == "content":
        root = root.parent.parent
    if (root / "Content/Paks").is_dir() and (root.parent / "Engine").is_dir() and any(root.parent.glob("*.exe")):
        import unreal_text
        if unreal_text.content_dir(root.parent) == root / "Content":
            root = root.parent
    kind = format_at(root)
    if kind:
        return root, kind
    hits = [(child, kind) for child in root.iterdir() if child.is_dir() and (kind := format_at(child))]
    if len(hits) > 1:
        raise ValueError("目录中有多个游戏，请选择其中一个游戏目录。")
    return hits[0] if hits else None


def finish(report: dict, *, output: str = "", phase: str = "extract") -> int:
    outcome = report["outcome"]
    success = outcome in {"ready", "already_zh", "translated"}
    count = report.get("translated_count", report.get("source_count", 0))
    print(json.dumps(dict(report, output=output), ensure_ascii=False))
    local_qwen.emit("done" if success else "error", phase, done=count, total=report.get("source_count", 0),
                    message=report["message"], outcome=outcome, output=output)
    return 0 if success else 2


def check_copy(directory: str, names: list[str]) -> list[str]:
    for name in names:
        path = Path(directory) / name
        if path.is_symlink() or getattr(path.lstat(), "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
            raise ValueError("游戏目录含有链接，无法建立独立副本。")
    return []


QUALITY_REPORT_NAME = "LocalAI-翻译结果.json"


def _quality_items(path: Path | None, mapping: dict[str, str]) -> list[dict[str, Any]]:
    """Load the translator's report, retaining only records from this game."""
    if path and path.is_file():
        try:
            value = json.loads(path.read_text(encoding="utf-8"))
            rows = value.get("items") if isinstance(value, dict) else None
            if isinstance(rows, list):
                return [row for row in rows if isinstance(row, dict) and row.get("source") in mapping]
        except (OSError, ValueError, TypeError):
            pass
    return [
        {"source": source, "translation": target if isinstance(target, str) else "",
         "state": "valid" if isinstance(target, str) and target.strip() and target != source else "attention",
         "reason": "" if isinstance(target, str) and target.strip() and target != source else "empty_or_original"}
        for source, target in mapping.items()
    ]


def _write_copy_quality_report(
    copy: Path, *, source_count: int, mapping: dict[str, str], quality: list[dict[str, Any]], written: int,
    story: dict | None = None,
) -> None:
    attention = sum(str(row.get("state") or "") != "valid" for row in quality)
    payload = {"schema_version": 1, "summary": {
        "source_count": source_count, "candidate_count": len(mapping),
        "written_count": written, "attention_count": attention,
    }, "coverage": {"version": 1, "job_id": os.environ.get("HANHUA_JOB_ID"), "run_id": os.environ.get("HANHUA_COVERAGE_RUN_ID"), "unit": "distinct_source_keys", "extracted": source_count,
                    "translated": len(mapping), "written_keys": written, "written_locations": None,
                    "display_checked": None,
                    "unknown": ["图片和贴图文字", "运行时生成文字", "未走过的分支", "游戏画面实际显示"]},
        "items": quality}
    if story is not None:
        payload["story"] = story
    (copy / QUALITY_REPORT_NAME).write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


def run(root: Path, kind: str, args: argparse.Namespace) -> int:
    if kind == "electron":
        import one_click_electron
        options = [str(root)]
        for enabled, flag in ((args.inspect_only, "--inspect-only"), (args.local, "--local"),
                              (args.progress_jsonl, "--progress-jsonl")):
            if enabled:
                options.append(flag)
        for value, flag in ((args.translations, "--translations"), (args.output_dir, "--output-dir")):
            if value:
                options.extend([flag, str(value)])
        return one_click_electron.main(options)

    adapter = importlib.import_module(kind)
    report = adapter.inspect(root)
    if report["outcome"] != "ready":
        already_zh = report["outcome"] == "already_zh"
        return finish(report, output=str(root) if already_zh else "",
                      phase="inject" if already_zh and not args.inspect_only else "extract")
    if args.inspect_only and kind == "unreal_release":
        return finish(report)
    sources = list(dict.fromkeys(adapter.visible_sources(root)))
    if not sources:
        return finish({"outcome": "unsupported", "source_count": 0, "message": "已识别游戏格式，但未提取到可写回正文。"})
    report["source_count"] = len(sources)
    if args.inspect_only:
        return finish(report)
    output = (args.output_dir or root.with_name(root.name + "-简中")).resolve()
    if output.exists() or output.is_relative_to(root) or root.is_relative_to(output):
        raise ValueError("请选择原游戏目录以外、尚不存在的副本路径。")
    quality: list[dict[str, Any]] = []
    if args.translations:
        mapping = json.loads(args.translations.read_text(encoding="utf-8-sig"))
        if not isinstance(mapping, dict) or not mapping or mapping.keys() - set(sources):
            raise ValueError("译表为空或包含当前游戏未识别的文本。")
    else:
        mapping = {}
        from api_translation_work import translation_work, saved_mapping
        with translation_work(root, kind, sources) as work:
            batches: dict[str, dict[str, str]] = {}
            slot = (report.get("locale") or "").split("-")[0]
            for source in sources:
                language = {"ja": "Japanese", "en": "English", "ko": "Korean"}.get(slot)
                if re.search(r"[가-힣]", source):
                    language = "Korean"
                elif re.search(r"[ぁ-ヿ]", source):
                    language = "Japanese"
                elif not language:
                    # Godot releases may contain several languages using the Latin alphabet.
                    if kind == "godot_pck":
                        language = "auto"
                    else:
                        language = "Japanese" if re.search(r"[一-鿿]", source) else "English"
                batches.setdefault(language, {})[source] = ""
            if kind == "tyrano_text" and not args.local:
                from api_translation_work import prepare_tyrano_languages
                # An older review can have a receipt for text the scenario writer rejects.
                # Check saved edits before sending any remaining language.
                previous = {}
                for language, batch in batches.items():
                    path = work / f"translated-{language}.json"
                    if path.is_file():
                        previous.update((s, t) for s, t in saved_mapping(path, batch).items() if t and t != s)
                if previous:
                    adapter.validate_saved(root, previous)
                prepare_tyrano_languages(work, batches)
            for language, batch in batches.items():
                translated = Path(work) / ("translated-" + language + ".json")
                batch = saved_mapping(translated, batch)
                report_path = translated.with_name("translation-quality.json")
                report_path.unlink(missing_ok=True)
                try:
                    translate_direct.translate_mapping(
                        batch, translated, engine="local" if args.local else "mt", source_language=language
                    )
                except (OSError, RuntimeError, ValueError) as exc:
                    # A failed batch must not publish a playable copy or send users to a
                    # temporary file which disappears when this context exits.
                    folder = None
                    message = str(exc)
                    if report_path.is_file():
                        output.parent.mkdir(parents=True, exist_ok=True)
                        folder = Path(tempfile.mkdtemp(prefix=output.name + "-翻译检查-", dir=output.parent))
                        report = folder / report_path.name
                        shutil.copyfile(report_path, report)
                        message = message.split("请查看 translation-quality.json", 1)[0] + f" 检查报告保存在 {report}"
                    return finish({"outcome": "failed", "source_count": len(sources), "translated_count": 0,
                                   "message": message}, output=str(folder) if folder else "", phase="translate")
                quality.extend(_quality_items(report_path, batch))
                mapping.update(batch)
        mapping = {src: dst for src, dst in mapping.items() if isinstance(dst, str) and dst.strip() and dst != src}
    if not quality:
        quality = _quality_items(None, mapping)
    if not mapping or any(not isinstance(dst, str) or not dst.strip() or dst == src for src, dst in mapping.items()):
        raise ValueError("未取得有效译文，或校订译表中有空白、原样返回的条目。")
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output.parent, prefix=".local-ai-game-") as work:
        copy = Path(work) / "game-copy"
        local_qwen.emit("progress", "copy", message="正在生成独立游戏副本。")
        shutil.copytree(root, copy, ignore=check_copy)
        receipt = adapter.write_translation(copy, mapping)
        written = receipt["translated_count"] if isinstance(receipt, dict) else receipt
        if written != len(mapping):
            raise ValueError("副本读回的译文数量与提交数不符。")
        story = None
        if kind == "renpy_text":
            from story_formats import renpy_receipt
            story = renpy_receipt(root, manual=bool(args.translations))
        _write_copy_quality_report(copy, source_count=len(sources), mapping=mapping, quality=quality, written=written,
                                   story=story)
        if output.exists():
            raise ValueError("输出位置已被占用，请选择新的副本路径。")
        copy.rename(output)
    message = f"已在独立副本写入并核验 {written}/{len(sources)} 条原文。"
    if report.get("locale"):
        message += f" 请在副本中使用 {report['locale']} 语言槽。"
    if report.get("font_substitution"):
        message += " 原签名字体缺字的控件会使用随附的 Noto 中文字体。"
    attention = sum(str(row.get("state") or "") != "valid" for row in quality)
    if attention:
        message += f" {attention} 条未写回项见副本内 {QUALITY_REPORT_NAME}。"
    return finish({"outcome": "translated", "source_count": len(sources), "translated_count": written,
                   "message": message},
                  output=str(output), phase="copy")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("game", type=Path)
    parser.add_argument("--inspect-only", action="store_true")
    parser.add_argument("--local", action="store_true")
    parser.add_argument("--progress-jsonl", action="store_true")
    parser.add_argument("--translations", type=Path)
    parser.add_argument("--output-dir", type=Path)
    args = parser.parse_args(argv)
    local_qwen.enable_progress(args.progress_jsonl)
    try:
        resolved = resolve(args.game)
        if resolved:
            return run(*resolved, args)
        return finish({"outcome": "unsupported", "source_count": 0,
                       "message": "此目录未找到受支持的游戏文本资源，请选择包含游戏程序或项目文件的目录。"})
    except (OSError, ValueError, RuntimeError, TypeError, KeyError, ImportError) as exc:
        return finish({"outcome": "unsupported" if args.inspect_only else "failed", "source_count": 0, "message": str(exc)})


if __name__ == "__main__":
    sys.exit(main())
