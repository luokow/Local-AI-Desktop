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


def confirmed_held_regions(root: Path, rules: dict, mapping: dict) -> dict:
    """Keep a trusted MIT block when a supplemental reading normalizes to it.

    Supplemental recall is deliberately conservative.  It can, however, read
    the same glyphs with full-width Latin letters.  The render runner compares
    NFKC-normalized strings, so an uncertain supplemental row could otherwise
    suppress an already translated primary OCR region at the same location.
    Only remove that redundant hold when the primary sidecar has a usable
    translation.  A genuinely unconfirmed reading stays held.
    """
    if not rules:
        return {}
    import bubble_recall_local as bubbles
    from image_text_review import _page_blocks
    from texture_quality import _norm, same_area

    pages = {
        image.stem.casefold(): image
        for image in local_qwen.list_image_files(find_input(root))
    }
    kept: dict = {}
    for stem, rows in rules.items():
        trusted = []
        page = pages.get(str(stem).casefold())
        # _page_blocks is the canonical sidecar reader: unlike the older
        # sidecar_labeled_groups helper it can fall back to ocr_retry_in, and
        # rejects a retry image whose hash no longer matches this page.
        primary = _page_blocks(root, page) if page else []
        if primary:
            labeled = [
                (str(row.get("source") or ""), row.get("box"))
                for row in primary
                if isinstance(row, dict)
            ]
        else:
            labeled = bubbles.sidecar_labeled_boxes(root, stem)
        for source, box in labeled:
            if not isinstance(box, list) or len(box) != 4:
                continue
            target = local_qwen.mapped_translation(mapping, source)
            if target and local_qwen.translation_ok(source, target):
                trusted.append((_norm(source), box))
        pending = []
        for row in rows:
            box = row.get("box") if isinstance(row, dict) else None
            keys = row.get("keys", []) if isinstance(row, dict) else []
            equivalent = (
                isinstance(box, list)
                and len(box) == 4
                and any(
                    _norm(key) == source and same_area(box, known_box)
                    for key in keys
                    for source, known_box in trusted
                )
            )
            if not equivalent:
                pending.append(row)
        if pending:
            kept[stem] = pending
    return kept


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
    for name in ("LOCALAI_CONTEXT_REGIONS", "LOCALAI_REVIEW_REGIONS", "LOCALAI_HELD_REGIONS",
                 "LOCALAI_PAGE_DIALOGUE", "MIT_CROP_QUEUE", "MIT_LOOKUP_RELAXED", "MIT_LOOKUP_LOG"):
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
    elif review_regions is not None:
        if len(local_qwen.list_image_files(src)) != 1:
            raise ValueError("复核重绘每次只处理一页。")
        env["LOCALAI_REVIEW_REGIONS"] = str(review_regions.resolve())
    print("typeset", src, "->", dest)
    print("lookup", trans)
    images = local_qwen.list_image_files(src)
    baseline = local_qwen.snapshot_output_mtimes(images, [dest])
    local_qwen.emit(
        "phase", "typeset", done=0, total=len(images), message=f"{src} -> {dest}"
    )
    with tempfile.TemporaryDirectory(dir=root, prefix="render-lookup-") as temp:
        if review_regions is None and not crop_queue and trans.resolve() == (root/"translations.json").resolve():
            if config_file is None and cfg == CONFIG_CANDIDATES[0]:
                render = json.loads(cfg.read_text("utf-8-sig")).get("render", {})
                if (render.get("direction", "auto") == "auto" and not render.get("line_spacing")
                        and not render.get("disable_font_border")):
                    env["LOCALAI_PAGE_DIALOGUE"] = "1"
            import bubble_recall_local as bubbles
            held = bubbles.held_keys(root)
            data = json.loads(trans.read_text("utf-8-sig"))
            table = {k:v for k,v in data.items() if k not in held and local_qwen.repair_ocr_bang(k) not in held
                     and not local_qwen.payload_problem(k, v)}
            bubbles.apply_latin_identity(table)
            bubbles.apply_short_vocal_dest(table)
            if table != data:
                lookup = Path(temp)/"translations.json"
                lookup.write_text(json.dumps(table,ensure_ascii=False),"utf8")
                env["MIT_TRANSLATIONS_JSON"] = str(lookup)
            rules = confirmed_held_regions(root, bubbles.held_regions(root), data)
            if any(img.stem.casefold() in rules for img in images):
                pending = Path(temp)/"held.json"
                pending.write_text(json.dumps(rules,ensure_ascii=False),"utf8")
                env["LOCALAI_HELD_REGIONS"] = str(pending)
        if any(k in env for k in ("LOCALAI_CONTEXT_REGIONS", "LOCALAI_REVIEW_REGIONS",
                                  "LOCALAI_HELD_REGIONS", "LOCALAI_PAGE_DIALOGUE")):
            cmd[1:3] = [str(Path(__file__).resolve().with_name("mit_review_local.py"))]
        rc = local_qwen.run_mit_with_page_progress(
            cmd, cwd=str(mit_root), env=env, phase="typeset", total=len(images),
            count=lambda: local_qwen.completed_image_pages(images, output_dirs=[dest], baseline=baseline),
        )
    print(f"mit_exit={rc}")
    return rc


def after_mit_passes(root: Path, stems: list[str] | None, mit_rc: int, *, generated=()) -> int:
    """Column-crop tiny-font pass after whole-page Lama. Skip if MIT failed."""
    if mit_rc != 0:
        return 0
    import crop_mit_local

    names = stems or [path.stem for path in local_qwen.list_image_files(root / "typeset_in")]
    if not names:
        return 0
    pasted = crop_mit_local.crop_mit_pages(
        root, names, contents=False, bubbles=False, tiny_font=True, generated=generated
    )
    print(f"tiny-font pasted={pasted}", flush=True)
    return pasted


def _snapshot(root, images):
    """Include decisions and source text as well as both sides of each page."""
    import image_text_review as review
    from translation_memory import file_revision
    groups = review._output_groups(root)
    files = [root / name for name in (review.REVIEW, review.MANIFEST, "translations.json", "bubble_recall.json")]
    for p in images:
        files.append(p)
        files.extend(groups.get(p.stem.casefold(), []))
        for folder in (root/"ocr_dump", root/"ocr_sidecars", p.parent, root/"ocr_retry_in"):
            files.extend(folder / (p.stem + suffix) for suffix in ("_translations.txt", "_ocr.json"))
    return {p:file_revision(review._guard(root, p, write=p.parent == root/"out")) for p in files}


def _verified_pages(job, images, *, decode):
    from PIL import Image
    from image_text_review import _guard, _output_groups
    groups = _output_groups(job)
    if set(groups) != {p.stem.casefold() for p in images} or any(len(v)!=1 for v in groups.values()):
        raise ValueError(f"应有 {len(images)} 页，出图有遗漏、重名或多余页。")
    pages = []
    for p in images:
        rendered = _guard(job, groups[p.stem.casefold()][0], write=True)
        with Image.open(job/"typeset_in"/p.name) as source, Image.open(rendered) as result:
            if source.size != result.size or getattr(result, "is_animated", False):
                raise ValueError(f"{p.name} 成品尺寸或帧数异常。")
            if decode:
                result.load()
        pages.append(rendered)
    return pages


def _publish(root, job, images, rendered, matches, before):
    import image_text_review as review
    from translation_memory import file_revision
    if _snapshot(root, images) != before or review.protected_pages(root).intersection(p.name for p in images):
        raise ValueError("原件、成品或复核资料已变动，请重新打开任务。")
    previous = review._outputs(root)
    backups = job/"originals"
    backups.mkdir()
    pending = []
    for p, result in zip(images, rendered):
        target = review._guard(root, root/"out"/result.name, write=True)
        if previous.get(p.stem.casefold(), target) != target:
            raise ValueError(f"{p.name} 的新旧成品扩展名不同，请单独复核。")
        pending.append((p, result, target, file_revision(result)))
    updated = []
    try:
        for p, result, target, new_digest in pending:
            if file_revision(p) != before[p] or file_revision(target) != before.get(target):
                raise ValueError(f"{p.name} 在写回前有改动。")
            backup = backups/target.name
            if target.is_file():
                shutil.copy2(target, backup)
                if file_revision(backup) != before[target]:
                    raise ValueError(f"{target.name} 在备份时有改动。")
            os.replace(result, target)
            updated.append((target, backup, new_digest))
        if any(file_revision(target) != digest or file_revision(p) != before[p]
               for p, _, target, digest in pending):
            raise ValueError("成品在写回过程中发生变化。")
        if any(file_revision(path) != rev for path,rev in before.items() if path.parent == root):
            raise ValueError("译文表或复核资料在写回时变动。")
        review.record_outputs(root, images, matches=matches)
    except Exception:
        # Do not roll back over someone else's intervening save.
        for target, backup, digest in reversed(updated):
            if file_revision(target) == digest:
                if backup.is_file():
                    os.replace(backup, target)
                else:
                    target.unlink()
        raise


def _render_batch(root, images, job):
    import bubble_recall_local
    from translation_memory import file_revision
    before = _snapshot(root, images)
    src, dest = job/"typeset_in", job/"out"
    src.mkdir()
    dest.mkdir()
    for p in images:
        shutil.copy2(p, src/p.name)
        if file_revision(src/p.name) != before[p]:
            raise ValueError(f"{p.name} 在复制时有改动。")
    rc, matches = render_initial(root, src, dest, images)
    if rc:
        raise RuntimeError(f"嵌字工具异常退出（代码 {rc}）。")
    _verified_pages(job, images, decode=False)
    # MIT receives images alone. Art restoration and small text repair also need
    # the selected pages' sidecars, but must never run on the user's live files.
    for path, digest in before.items():
        if digest and (path.name in ("translations.json","bubble_recall.json")
                       or path.name.endswith(("_translations.txt","_ocr.json"))):
            target = job / path.relative_to(root)
            if path.parent == images[0].parent:
                target = src / path.name
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(path, target)
    stems = [p.stem for p in images]
    generated = {p.name for p in images}
    bubble_recall_local.restore_source_art(job, stems, generated=generated)
    after_mit_passes(job, stems, rc, generated=generated)
    rendered = _verified_pages(job, images, decode=True)
    _publish(root, job, images, rendered, matches, before)
    return matches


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


def completion_message(root, message):
    """A render count and the coverage of the whole book answer different questions."""
    from image_text_review import ImageReview
    try:
        state = ImageReview(root,readonly=True)
        pages = list(state.pages.values())
        no_boxes = sum(p["empty"] for p in pages)
        missing = sum(len(p.get("pending_unlocated",p["unlocated"])) for p in pages)
        extra = sum(len(p.get("pending_extra",p["extra"])) for p in pages)
        outputs = sum(bool(p["dest"]) for p in pages)
        note = (f"全书有图 {outputs}/{len(pages)} 页，无定位框 {no_boxes} 页，"
                f"缺坐标 {missing} 处，补检待核 {extra} 处")
    except (ValueError,OSError,KeyError,TypeError):
        note = "全书覆盖情况待核"
    return f"{message}。{note}。本次未做全书找框和成品回读，请在图片复核的批量质检中核对。"


def review_receipt(note: str, state: str, *, has_output: bool) -> str:
    """Translate a review checkpoint into stable, user-visible completion data."""
    prefix = "已出图，" if has_output else ""
    if state == "not_requested" or not note:
        return ""
    if state == "not_retried":
        return f"{note}。本次已出图" if has_output else note
    if state == "not_available":
        return f"{prefix}审校未完成，审校工具不可用，沿用现有译文"
    if state == "needs_attention" and "部分批次异常" in note:
        count = note.removeprefix("审校未完成，部分批次异常，")
        return f"{prefix}部分未审，{count}，请核对译图"
    if state == "needs_attention":
        if note.startswith("审校未完成，"):
            return f"{prefix}{note}"
        return f"{prefix}审校未完成，{note}，请核对译图"
    if state == "completed":
        return f"{prefix}{note}"
    return ""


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
    from image_text_review import album_images, protected_pages, _guard
    dest = root / "out"
    images = []
    review_note, review_warning, review_state = "", False, "not_requested"
    try:
        all_pages = album_images(root)
        if not all_pages or len({p.stem.casefold() for p in all_pages}) != len(all_pages):
            raise ValueError("原图缺失或有同名页，无法逐页核对。")
        candidates = all_pages
        if pages is not None:
            wanted = {s.casefold() for s in pages}
            candidates = [p for p in all_pages if p.name.casefold() in wanted or p.stem.casefold() in wanted]
            if not candidates or wanted - {s.casefold() for p in candidates for s in (p.name,p.stem)}:
                raise ValueError("指定的嵌字页有缺失。")
        elif changed_only:
            candidates = select_changed_images(root, load_changed_keys(root))
        protected = protected_pages(root)
        images = [p for p in candidates if p.name not in protected]
        skipped = len(candidates) - len(images)
        note = f"已保留 {skipped} 页旧成品、手改或外部变动，需在图片复核中处理" if skipped else ""
        if images:
            _guard(root, dest / images[0].name, write=True)
        if jsonl and pages is None:
            try:
                import manga_pass
            except ImportError:
                if (root / "manga-pass.json").is_file():
                    review_note, review_warning, review_state = "审校工具不可用，沿用现有译文", True, "not_available"
            else:
                if changed_only or skipped:
                    review_note, review_state = manga_pass.previous_status(root)
                    review_warning = review_state in ("needs_attention", "not_retried")
                elif images:
                    review_note, review_warning, review_state = manga_pass.apply(root, images)
        if not images:
            summary = note or "没有改动页"
            prefix = review_receipt(review_note, review_state, has_output=False)
            if prefix:
                summary = f"{prefix}。{summary}"
            local_qwen.emit("done", "typeset", done=0, total=0, empty=0, output=str(dest),
                            outcome="needs_attention" if review_warning else "no_changed_pages", image_pages=0,
                            review_state=review_state,
                            message=completion_message(root, summary))
            return 0
        if skipped:
            local_qwen.emit("phase", "typeset", done=0, total=len(images), message=note)
        dest.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=root, prefix="render-pages-") as folder:
            matches = _render_batch(root, images, Path(folder))
    except (OSError, ValueError, RuntimeError, KeyError, TypeError, SyntaxError) as exc:
        message = f"嵌字未通过检查。{exc}"
        local_qwen.log(message)
        local_qwen.emit("error", "typeset", done=0, total=len(images), empty=0, output=str(dest),
                        outcome="incomplete", image_pages=0, message=message)
        return 1
    message = f"嵌字完成 {len(images)} 页"
    if skipped:
        message += f"，{note}"
    if matches:
        applied = sum(bool(value) for value in matches.values())
        message += f"，按语境嵌字 {applied} 处"
        if applied < len(matches):
            message += f"，另有 {len(matches) - applied} 处位置待核，沿用通用译文"
    prefix = review_receipt(review_note, review_state, has_output=True)
    if prefix:
        message = f"{prefix}。{message}"
    local_qwen.emit("done", "typeset", done=len(images), total=len(images), empty=0,
                    output=str(dest), outcome="needs_attention" if review_warning else "completed", image_pages=len(images),
                    review_state=review_state,
                    message=completion_message(root, message))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
