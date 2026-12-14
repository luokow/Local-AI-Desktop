# Typeset already-filled translations.json with manga-image-translator (translator=none).
# MIT Lama is the only renderer. After MIT, restore pen-name / art MIT should
# not have painted. Do not CPU-overlay on the Lama canvas. Does not call Qwen.
# Stop Local AI first so Lama can use the 8GB GPU.
from __future__ import annotations

import json
import os
import shutil
import sys
import tempfile
from pathlib import Path

import local_qwen

CONFIG_CANDIDATES = (
    Path(__file__).resolve().parent.parent / "mit_config.json",
    Path(r"D:\grok\c108_work\config.json"),
    Path(r"D:\grok\hana_work\config.json"),
)


def mit_paths() -> tuple[Path, Path, Path]:
    root = local_qwen.mit_root()
    return root, root / ".venv" / "Scripts" / "python.exe", root / "fonts" / "msyh.ttc"


def find_input(root: Path) -> Path:
    for name in ("typeset_in", "in", "src_rgb"):
        d = root / name
        if d.is_dir() and local_qwen.list_image_files(d):
            return d
    raise RuntimeError(f"no typeset input image in {root}")


def ocr_texts(path: Path) -> set[str]:
    try:
        parsed = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, json.JSONDecodeError):
        return set()
    rows = parsed if isinstance(parsed, list) else [parsed]
    texts: set[str] = set()
    for row in rows:
        if isinstance(row, dict) and row.get("text"):
            texts.add(str(row["text"]))
        elif isinstance(row, str) and row:
            texts.add(row)
    return texts


def load_changed_keys(root: Path) -> set[str]:
    path = root / "filled_keys.json"
    if not path.is_file():
        return set()
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, json.JSONDecodeError):
        return set()
    if isinstance(data, list):
        return {str(item) for item in data}
    return set()


def select_changed_images(root: Path, keys: set[str]) -> list[Path]:
    src = find_input(root)
    out = root / "out"
    sidecar_dirs = (root / "ocr_sidecars", root / "ocr_dump", src)
    selected: list[Path] = []
    for img in local_qwen.list_image_files(src):
        if not local_qwen.output_image_exists(out, img.stem):
            selected.append(img)
            continue
        texts: set[str] = set()
        for folder in sidecar_dirs:
            ocr = folder / f"{img.stem}_ocr.json"
            if ocr.is_file():
                texts.update(ocr_texts(ocr))
        repaired = {local_qwen.repair_ocr_bang(text) for text in texts}
        if texts & keys or repaired & keys:
            selected.append(img)
    return selected


def run_mit_folder(
    root: Path,
    src: Path,
    dest: Path,
    *,
    trans: Path | None = None,
    relaxed: bool = False,
    crop_queue: list[str] | None = None,
    lookup_log: Path | None = None,
    config_file: Path | None = None,
    review_regions: Path | None = None,
    context_regions: Path | None = None,
) -> int:
    """Run MIT Lama on src images into dest. Does not restore art or overlay."""
    trans = trans or (root / "translations.json")
    if not trans.is_file():
        print(f"missing {trans}", file=sys.stderr)
        return 1
    cfg = config_file or next((p for p in CONFIG_CANDIDATES if p.is_file()), None)
    if cfg is None or not Path(cfg).is_file():
        print("missing manga-image-translator config.json", file=sys.stderr)
        return 1
    for port in local_qwen.ports_that_block_gpu():
        ok, detail = local_qwen.probe_port(port)
        if ok:
            print(f"llama-server is still on 127.0.0.1:{port}. Stop it before typeset (8GB GPU).")
            print(detail)
            return 3
    mit_root, mit_py, font = mit_paths()
    if not mit_py.is_file():
        print(f"missing {mit_py}", file=sys.stderr)
        return 1
    dest.mkdir(parents=True, exist_ok=True)
    env = os.environ.copy()
    env["PYTHONUTF8"] = "1"
    env["PYTHONIOENCODING"] = "utf-8"
    env["MIT_TRANSLATIONS_JSON"] = str(trans)
    for name in ("LOCALAI_CONTEXT_REGIONS", "LOCALAI_REVIEW_REGIONS"):
        env.pop(name, None)
    if relaxed:
        env["MIT_LOOKUP_RELAXED"] = "1"
    if crop_queue:
        env["MIT_CROP_QUEUE"] = json.dumps(crop_queue, ensure_ascii=False)
        env["MIT_SKIP_EMPTY_DEST"] = "0"
    else:
        env["MIT_SKIP_EMPTY_DEST"] = "1"
    if lookup_log is not None:
        env["MIT_LOOKUP_LOG"] = str(lookup_log)
        if lookup_log.exists():
            lookup_log.unlink()
    cmd = [
        str(mit_py),
        "-m",
        "manga_translator",
        "local",
        "--use-gpu",
        "--overwrite",
        "--ignore-errors",
        "--font-path",
        str(font),
        "--config-file",
        str(cfg),
        "-i",
        str(src),
        "-o",
        str(dest),
        *local_qwen.mit_dict_args(),
    ]
    if context_regions is not None:
        if review_regions is not None or crop_queue:
            raise ValueError("初译和人工重绘不能混用。")
        env["LOCALAI_CONTEXT_REGIONS"] = str(context_regions.resolve())
        cmd[1:3] = [str(Path(__file__).resolve().with_name("mit_review_local.py"))]
    elif review_regions is not None:
        if len(local_qwen.list_image_files(src)) != 1:
            raise ValueError("复核重绘每次只处理一页。")
        env["LOCALAI_REVIEW_REGIONS"] = str(review_regions.resolve())
        cmd[1:3] = [str(Path(__file__).resolve().with_name("mit_review_local.py"))]
        cmd.remove("--ignore-errors")
    print("typeset", src, "->", dest)
    print("lookup", trans)
    images = local_qwen.list_image_files(src)
    baseline = local_qwen.snapshot_output_mtimes(images, [dest])
    local_qwen.emit(
        "phase", "typeset", done=0, total=len(images), message=f"{src} -> {dest}"
    )
    rc = local_qwen.run_mit_with_page_progress(
        cmd,
        cwd=str(mit_root),
        env=env,
        phase="typeset",
        total=len(images),
        count=lambda: local_qwen.completed_image_pages(
            images, output_dirs=[dest], baseline=baseline
        ),
    )
    print(f"mit_exit={rc}")
    return rc


def after_mit_passes(root: Path, stems: list[str] | None, mit_rc: int) -> int:
    """Column-crop tiny-font pass after whole-page Lama. Skip if MIT failed."""
    if mit_rc != 0:
        return 0
    import crop_mit_local

    names = stems or [path.stem for path in local_qwen.list_image_files(root / "typeset_in")]
    if not names:
        return 0
    pasted = crop_mit_local.crop_mit_pages(
        root, names, contents=False, bubbles=False, tiny_font=True
    )
    print(f"tiny-font pasted={pasted}", flush=True)
    return pasted


def stage_changed_input(root: Path, images: list[Path]) -> Path:
    staged = root / "typeset_changed"
    if staged.exists():
        shutil.rmtree(staged)
    staged.mkdir(parents=True, exist_ok=True)
    for img in images:
        shutil.copy2(img, staged / img.name)
    return staged


def render_initial(root, src, dest, images):
    from image_text_review import initial_plan
    plan = initial_plan(root, images)
    if not plan:
        return run_mit_folder(root, src, dest), {}
    receipts = {row["id"]: None for rows in plan.values() for row in rows}
    # Each run has a fresh directory. A stale match from a previous output
    # cannot be mistaken for a successful new detection.
    with tempfile.TemporaryDirectory(dir=root, prefix="context-render-") as folder:
        request = Path(folder) / "regions.json"
        request.write_text(json.dumps(plan, ensure_ascii=False), "utf8")
        rc = run_mit_folder(root, src, dest, context_regions=request)
        for digest, rows in plan.items():
            receipt = request.parent / (digest + ".matched.json")
            if not receipt.is_file():
                continue
            expected = {row["id"]: row["translation"] for row in rows}
            for match in json.loads(receipt.read_text("utf8")):
                if expected.get(match["id"]) == match["translation"]:
                    receipts[match["id"]] = match["translation"]
    return rc, receipts


def main() -> int:
    argv = list(sys.argv[1:])
    argv, jsonl = local_qwen.take_flag(argv, "--progress-jsonl")
    argv, changed_only = local_qwen.take_flag(argv, "--changed-only")
    pages: list[str] | None = None
    if "--pages" in argv:
        idx = argv.index("--pages")
        if idx + 1 >= len(argv):
            print(
                "usage: typeset_ocr_local.py [--progress-jsonl] [--changed-only] [--pages a,b] <work-folder>",
                file=sys.stderr,
            )
            return 2
        pages = [part.strip() for part in argv[idx + 1].split(",") if part.strip()]
        argv = argv[:idx] + argv[idx + 2 :]
    local_qwen.enable_progress(jsonl)
    if len(argv) < 1:
        print(
            "usage: typeset_ocr_local.py [--progress-jsonl] [--changed-only] [--pages a,b] <work-folder>",
            file=sys.stderr,
        )
        return 2
    root = Path(argv[0]).resolve()
    trans = root / "translations.json"
    if not trans.is_file():
        print(f"missing {trans}", file=sys.stderr)
        return 1
    import bubble_recall_local

    mapping = json.loads(trans.read_text(encoding="utf-8-sig"))
    if isinstance(mapping, dict):
        latin = bubble_recall_local.apply_latin_identity(mapping)
        vocals = bubble_recall_local.apply_short_vocal_dest(mapping)
        if latin or vocals:
            trans.write_text(
                json.dumps(mapping, ensure_ascii=False, indent=2), encoding="utf-8"
            )
            if latin:
                print(f"latin-identity {len(latin)}")
            if vocals:
                print(f"short-vocal {len(vocals)}")
    src = find_input(root)
    from image_text_review import protected_pages, record_outputs
    protected = protected_pages(root)
    if protected:
        candidates = (select_changed_images(root, load_changed_keys(root)) if changed_only and not pages
                      else local_qwen.list_image_files(src))
        wanted = {s.casefold() for s in pages} if pages else None
        candidates = [p for p in candidates if not wanted or p.stem.casefold() in wanted or p.name.casefold() in wanted]
        remaining = [p.name for p in candidates if p.name not in protected]
        skipped = len(candidates) - len(remaining)
        if skipped:
            message = f"已保留 {skipped} 页人工改译或外部变动，需在图片复核中处理。"
            local_qwen.log(message)
            if not remaining:
                local_qwen.emit("done", "typeset", done=0, total=0, empty=0, output=str(root / "out"),
                                outcome="no_changed_pages", image_pages=0, message=message)
                return 0
            pages = remaining
            local_qwen.emit("phase", "typeset", done=0, total=len(remaining), message=message)
    restore_stems = pages
    if pages:
        wanted = {item.lower() for item in pages}
        selected = [
            img
            for img in local_qwen.list_image_files(src)
            if img.stem.lower() in wanted or img.name.lower() in wanted
        ]
        if not selected:
            print(f"typeset --pages: no matching images in {src}", file=sys.stderr)
            return 1
        src = stage_changed_input(root, selected)
        restore_stems = [img.stem for img in selected]
    elif changed_only:
        selected = select_changed_images(root, load_changed_keys(root))
        if not selected:
            dest = root / "out"
            dest.mkdir(parents=True, exist_ok=True)
            print("typeset changed-only: no changed pages")
            local_qwen.emit(
                "done",
                "typeset",
                done=0,
                total=0,
                empty=0,
                output=str(dest),
                outcome="no_changed_pages",
                image_pages=0,
                message="没有改动页",
            )
            return 0
        src = stage_changed_input(root, selected)
        restore_stems = [img.stem for img in selected]
    local_qwen.isolate_image_folder(src, root / "ocr_sidecars")
    dest = root / "out"
    dest.mkdir(parents=True, exist_ok=True)
    images = local_qwen.list_image_files(src)
    expected_pages = len(images)
    baseline = local_qwen.snapshot_output_mtimes(images, [dest])
    rc, matches = render_initial(root, src, dest, images)
    import bubble_recall_local

    bubble_recall_local.restore_source_art(root, restore_stems)
    after_mit_passes(root, restore_stems, rc)
    if rc == 0:
        image_pages = local_qwen.completed_image_pages(
            images, output_dirs=[dest], baseline=baseline
        )
        if image_pages != expected_pages:
            message = f"嵌字只实际写出 {image_pages}/{expected_pages} 页。"
            local_qwen.log(message)
            local_qwen.emit(
                "error",
                "typeset",
                done=image_pages,
                total=expected_pages,
                empty=0,
                output=str(dest),
                outcome="incomplete",
                image_pages=image_pages,
                message=message,
            )
            return 1
        record_outputs(root, images, matches=matches)
        message = f"嵌字完成 {image_pages} 页"
        if matches:
            applied = sum(bool(value) for value in matches.values())
            message += f"，按语境嵌字 {applied} 处"
            if applied < len(matches):
                message += f"，另有 {len(matches) - applied} 处位置待核，沿用通用译文"
        local_qwen.emit(
            "done",
            "typeset",
            done=image_pages,
            total=expected_pages,
            empty=0,
            output=str(dest),
            outcome="completed",
            image_pages=image_pages,
            message=message,
        )
        return 0
    message = (
        "嵌字工具在保存后提前退出。"
        if rc in {-1, 4294967295}
        else f"嵌字工具异常退出（代码 {rc}）。"
    )
    local_qwen.log(message)
    local_qwen.emit("error", "typeset", outcome="failed", message=message)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
