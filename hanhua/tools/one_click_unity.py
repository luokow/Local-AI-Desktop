# One-click Unity display-layer 汉化: install XUAT, dump Addressable MB/TextAsset,
# hygiene, GalTransl fill. Drag a game folder. Does not copy the whole game.
# Local AI 汉化页调度本脚本；C# 不自己翻句。
# Default = install + fill (like image 开始汉化). --install-only skips fill.
from __future__ import annotations

import json
import os
import re
import sys
from pathlib import Path
from contextlib import contextmanager

TOOLS = Path(__file__).resolve().parent
sys.path.insert(0, str(TOOLS))

import local_qwen  # noqa: E402
import unity_native_prepare as native_assets  # noqa: E402
import unity_nani_community  # noqa: E402
import unity_xuat  # noqa: E402

NANINOVEL_EN_SYSTEM = (
    "将英文游戏文本逐条翻译成简体中文。每个输入数组元素必须只对应一个输出元素；"
    "禁止合并、拆分、复制其他行、补齐重复项或原样回显英文。保留 URL、富文本标签、"
    "占位符、分栏符和换行；即使是 ERROR、INFO、菜单或项目符号也必须翻译。"
    "单独出现的全大写英文是界面菜单标签，按菜单含义翻译，例如 INFO=信息、START=开始、MEMO=备忘录。"
)


UNITY_DISPLAY_TOKEN_RE = re.compile(r"(<[^>]+>|\||\\\\n)")


def translate_display_segments(batch: list[str], translate_lines) -> list[str]:
    """Translate visible Japanese spans while preserving Unity display tokens.

    XUnity keys are exact.  Tags, the Naninovel dialogue separator ``|`` and
    literal ``\\n`` are renderer syntax, not prose for the model to rewrite.
    """
    split = [UNITY_DISPLAY_TOKEN_RE.split(src) for src in batch]
    positions = [
        (row, index)
        for row, parts in enumerate(split)
        for index in range(0, len(parts), 2)
        if unity_xuat.looks_jp(parts[index])
    ]
    if not positions:
        return list(batch)
    translated = translate_lines([split[row][index] for row, index in positions])
    failed: set[int] = set()
    for position, (row, index) in enumerate(positions):
        value = translated[position] if position < len(translated) else ""
        source = split[row][index]
        if not value or UNITY_DISPLAY_TOKEN_RE.search(value):
            failed.add(row)
            continue
        signature = unity_xuat.format_signature(source)
        if signature is not None and signature != unity_xuat.format_signature(value):
            failed.add(row)
            continue
        split[row][index] = value
    return ["" if row in failed else "".join(parts) for row, parts in enumerate(split)]


def translate_english_display_segments(source: str, translate_lines, *, safe=None) -> str:
    """Retry a verified English statement by prose spans, never syntax spans.

    A long English narration can make a Japanese-oriented local model echo its
    input.  Splitting only ordinary prose at sentence whitespace keeps the
    Naninovel tokens untouched and has no effect on the broad XUnity queue.
    """
    safe = safe or unity_nani_community._english_fallback_is_safe
    tokens = native_assets.scene.DISPLAY_TOKENS
    # Choice labels can wrap the whole visible phrase in square brackets.
    # The model should translate the label itself, preserving the UI decoration.
    label = re.fullmatch(r"(\s*\[)([A-Za-z][A-Za-z0-9 '’?!.-]*)(\]\s*)", source)
    parts = tokens.split(label[2] if label else source)
    slots: list[tuple[int, int]] = []
    for row in range(0, len(parts), 2):
        pieces = re.split(r"(?<=[.!?])(?=\s+)", parts[row])
        parts[row] = pieces
        slots.extend((row, index) for index, piece in enumerate(pieces)
                     if re.search(r"[A-Za-z]", piece) and not re.fullmatch(r"https?://\S+", piece.strip()))
    answers = []
    # English game text made Sakura-GalTransl merge list entries while still
    # returning the expected list length.  Isolate every visible span: this
    # prevents a malformed list answer from silently shifting later fields.
    for row, index in slots:
        values = translate_lines([parts[row][index].strip()])
        if len(values) != 1:
            return ""
        answers.extend(values)
    if len(answers) != len(slots):
        return ""
    for value, (row, index) in zip(answers, slots):
        value = str(value or "").strip()
        if not value or tokens.search(value):
            return ""
        original = parts[row][index]
        # Preserve whitespace adjacent to a renderer token. The space between
        # two English prose sentences can disappear in Chinese.
        lead = original[:len(original) - len(original.lstrip())] if index == 0 else ""
        tail = original[len(original.rstrip()):] if index == len(parts[row]) - 1 else ""
        parts[row][index] = lead + value + tail
    rebuilt = "".join("".join(part) if isinstance(part, list) else part for part in parts)
    if label:
        rebuilt = label[1] + rebuilt + label[3]
    return rebuilt if safe(source, rebuilt) else ""


def pick_folder() -> Path | None:
    try:
        import tkinter as tk
        from tkinter import filedialog
    except ImportError:
        return None
    root = tk.Tk()
    root.withdraw()
    try:
        root.attributes("-topmost", True)
    except tk.TclError:
        pass
    chosen = filedialog.askdirectory(title="选择 Unity 游戏文件夹（有 exe 和 UnityPlayer.dll 的那一层）")
    root.destroy()
    return Path(chosen) if chosen else None


def _translate_once(
    batch: list[str], model: str, system: str, glossary: str = "", *, timeout: int = local_qwen.TIMEOUT
) -> list[str]:
    return local_qwen.translate_texts(
        batch,
        system=system,
        model=model,
        glossary=glossary,
        timeout=timeout,
    )


def selected_engine() -> str:
    """Cloud use is opt-in from Local AI. A plain BAT always remains local."""
    engine = str(os.environ.get("HANHUA_UNITY_ENGINE") or "local").strip().lower()
    if engine not in {"local", "aliyun"}:
        raise RuntimeError("HANHUA_UNITY_ENGINE 只能是 local 或 aliyun。")
    return engine


def task_glossary(base: str = "") -> str:
    return local_qwen.merge_glossaries(base, str(os.environ.get("HANHUA_GLOSSARY") or ""))


_live_lines: dict[Path,dict[tuple[str,str,str],str]] = {}


def cloud_translation() -> bool:
    return "HANHUA_API_SCOPE" in os.environ or selected_engine() == "aliyun"


@contextmanager
def live_translation(root: Path):
    """The callback and ledger watcher run under the same game lock."""
    if not cloud_translation():
        yield
        return
    _live_lines[root] = {}
    try:
        yield
    finally:
        _live_lines.pop(root, None)


def cloud_lines(root: Path, batch: list[str], glossary: str, language: str) -> list[str]:
    import translate_direct

    url, key, model = translate_direct.load_upstream()
    scope = os.environ.get("HANHUA_API_SCOPE", "")
    if not scope and root not in _live_lines:
        return translate_direct.call(url, key, model, batch, engine="mt", glossary=glossary)
    def send(texts):
        return translate_direct.call(url, key, model, texts, engine="mt", glossary=glossary, source_language=language)
    cache = _live_lines.get(root)
    if cache is None:
        return send(batch)
    def identity(text):
        return scope, language, text
    fresh = list(dict.fromkeys(text for text in batch if identity(text) not in cache))
    if fresh:
        # Reserve before dispatch. A timeout is not evidence that the service
        # rejected the work. A new launch starts with a fresh confirmation.
        for text in fresh:
            cache[identity(text)] = ""
        results = send(fresh)
        if len(results) != len(fresh):
            raise ValueError("翻译回执条数不符，已保留原文。")
        for text, value in zip(fresh,results):
            cache[identity(text)] = value
    return [cache[identity(text)] for text in batch]


def make_translate(root: Path, *, automatic: bool = False):
    folder = unity_xuat.text_dir(root)
    engine = selected_engine()
    automatic = automatic or os.environ.get("HANHUA_UNITY_AUTO_FILL") == "1"

    def translate_raw_lines(batch: list[str]) -> list[str]:
        glossary = task_glossary(unity_xuat.fill_glossary_text(folder, srcs=batch))
        if engine == "aliyun":
            return cloud_lines(root, batch, glossary, "Japanese")
        model = os.environ.get("HANHUA_LOCAL_MODEL") or local_qwen.HANHUA_FILL_MODEL
        try:
            return _translate_once(batch, model, local_qwen.GALTRANSL_SYSTEM, glossary, timeout=45 if automatic else local_qwen.TIMEOUT)
        except Exception as exc:  # noqa: BLE001
            if automatic:
                raise RuntimeError(f"automatic batch failed: {type(exc).__name__}: {exc}") from exc
            unity_xuat.log(
                f"GalTransl batch fail, retry one-by-one: {type(exc).__name__}: {exc}"
            )
            out: list[str] = []
            for src in batch:
                try:
                    got = _translate_once(
                        [src],
                        model,
                        local_qwen.GALTRANSL_SYSTEM,
                        task_glossary(unity_xuat.fill_glossary_text(folder, srcs=[src])),
                    )
                    out.append(got[0] if got else "")
                except Exception as inner:  # noqa: BLE001
                    unity_xuat.log(
                        f"GalTransl one fail, skip: {type(inner).__name__}: {inner}"
                    )
                    out.append("")
            return out

    def translate_lines(batch: list[str]) -> list[str]:
        return translate_display_segments(batch, translate_raw_lines)

    def translate_batch(batch: list[str]) -> list[str]:
        if not any("\n" in src or "\r" in src for src in batch):
            return translate_lines(batch)
        # GalTransl uses one physical line per input. Retain each game's original
        # separators so one multiline entry cannot shift the replies for its neighbours.
        rows = [re.split(r"(\r\n|\r|\n)", src) for src in batch]
        positions = [(i, j) for i, row in enumerate(rows)
                     for j in range(0, len(row), 2) if unity_xuat.looks_jp(row[j])]
        failed = set()
        chunk = local_qwen.fill_chunk()
        for start in range(0, len(positions), chunk):
            group = positions[start:start + chunk]
            translations = translate_lines([rows[i][j] for i, j in group])
            for k, (i, j) in enumerate(group):
                if k < len(translations) and translations[k]:
                    rows[i][j] = translations[k]
                else:
                    failed.add(i)
        return ["" if i in failed else "".join(row) for i, row in enumerate(rows)]

    return translate_batch


def fill_naninovel_english(root: Path, records) -> int:
    """Translate only reader-verified empty Japanese Naninovel fallbacks."""
    return fill_english_sources(root, [record.source for record in records], "00_naninovel_english.txt")


def fill_english_sources(root: Path, sources: list[str], dictionary_name: str, *, on_saved=None) -> int:
    """Preserve each verified English source as an exact XUnity lookup key."""
    if not sources:
        return 0
    folder = unity_xuat.text_dir(root)
    path = folder / dictionary_name
    mapping = unity_xuat.parse_xuat(path)
    safe = (native_assets.english_translation if dictionary_name == native_assets.ENGLISH_DICTIONARY
            else unity_nani_community._english_fallback_is_safe)
    pending = [source for source in dict.fromkeys(sources)
               if not safe(source, mapping.get(source, ""))]
    positions = None
    if "HANHUA_API_BATCH" in os.environ:
        from workspace_api import positions_for
        positions = positions_for(folder, os.environ.get("HANHUA_API_SCOPE", ""), "English", shared_unity=True)
        pending = positions.pending(pending)
    if not pending:
        return 0
    engine = selected_engine()
    # The Local AI launcher owns the service and model selection. Isolating
    # spans prevents line shifts for either supported local reply protocol.
    model = local_qwen.fill_local_model()

    def translate(batch: list[str]) -> list[str]:
        if engine == "aliyun":
            return cloud_lines(root, batch, task_glossary(), "English")
        try:
            return _translate_once(
                batch, model, NANINOVEL_EN_SYSTEM,
                task_glossary(unity_xuat.fill_glossary_text(folder, srcs=batch)),
            )
        except Exception as exc:  # noqa: BLE001
            # An English prose answer can make the local backend depart from its
            # normal array envelope. Keep already translated lines and retry
            # each remaining statement independently instead of abandoning the
            # verified native queue.
            unity_xuat.log(
                f"Naninovel 英文批次失败，逐句重试: {type(exc).__name__}: {exc}"
            )
            values: list[str] = []
            for source in batch:
                try:
                    answer = _translate_once(
                        [source], model, NANINOVEL_EN_SYSTEM,
                        task_glossary(unity_xuat.fill_glossary_text(folder, srcs=[source])),
                    )
                    values.append(answer[0] if answer else "")
                except Exception as inner:  # noqa: BLE001
                    unity_xuat.log(
                        f"Naninovel 英文单句跳过: {type(inner).__name__}: {inner}"
                    )
                    values.append("")
            return values

    changed = 0
    # Translate each source through the single-span path.  A model may produce
    # a syntactically valid same-length JSON array while merging prose lines;
    # no cardinality check can recover its original row alignment afterwards.
    chunk = min(local_qwen.fill_chunk(), 3)
    for start in range(0, len(pending), chunk):
        batch = pending[start:start + chunk]
        batch_changed = 0
        for source in batch:
            if positions:
                positions.change([source], "unknown")
            try:
                value = translate_english_display_segments(source, translate, safe=safe)
            except Exception as exc:
                if positions:
                    positions.failed([source], exc)
                raise
            if safe(source, value):
                mapping[source] = value
                changed += 1
                batch_changed += 1
            if positions:
                if safe(source, mapping.get(source, "")):
                    unity_xuat.write_xuat(path, mapping, list(mapping))
                from workspace_api import saved_batch
                saved_batch(safe(source, mapping.get(source, "")))
                positions.change([source], "saved")
        # write_xuat itself atomically replaces the file. Persist every safe
        # small batch so a model timeout cannot discard earlier verified work.
        if batch_changed:
            unity_xuat.write_xuat(path, mapping, list(mapping))
            if on_saved is not None:
                on_saved(changed)
    if not changed:
        unity_xuat.write_xuat(path, mapping, list(mapping))
    return changed


def dictionary_notes(root: Path) -> str:
    """Check the base dictionaries even when catch-up found zero new keys."""
    import story_context as sc
    from story_formats import DICTIONARIES
    from collections import Counter
    folder = unity_xuat.text_dir(root)
    table, counts = {}, Counter()
    for name in DICTIONARIES:
        table.update(unity_xuat.parse_xuat(folder/name))
    for src,dst in table.items():
        if not dst or dst==src or unity_xuat.is_regex_key(src):
            continue
        if not unity_xuat.sprites_match(src,dst):
            counts[sc.ICON] += 1
        if local_qwen.payload_problem(src,dst):
            counts["译文异常"] += 1
        if len(src)<=150 and len(dst)<=150:
            counts.update(k for k in set(sc.flags(src,dst)) if k in (sc.PERSON,sc.DRIFT,sc.NUMBER))
    if not counts:
        return ""
    details = "、".join(f"{kind} {counts[kind]} 处" for kind in sorted(counts))
    return f"基础词典中有{details}。请打开剧情审校，结合游戏画面核对。"


def run_fill(root: Path, *, catch_up: bool = False, assets_prepared: bool = False, prepare_terms: bool = False) -> int:
    # Naninovel's supported community provider uses stable compiled statement
    # IDs. Stage its intact display lines before the generic fill pass; this is
    # independent of (and does not alter) the XUnity asset parser.
    native = unity_nani_community.stage_records(root)
    native_records = native["record_objects"]
    native_managed = unity_nani_community.stage_managed_records(root)
    native_managed_documents = native_managed["documents"]
    requeued = unity_nani_community.requeue_unsafe_records(root, native_records, native_managed_documents)
    native_pending_before_fill = set(
        unity_nani_community.community_pending(root, native_records, [])
    )
    if native["records"]:
        unity_xuat.log(
            f"Naninovel 原生预译：records={native['records']} unique={native['unique']} staged={native['staged']}"
        )
    if native_managed["records"]:
        unity_xuat.log(
            f"Naninovel 原生UI：records={len(native_managed['records'])} unique={native_managed['unique']} staged={native_managed['staged']}"
        )
    if requeued:
        unity_xuat.log(f"Naninovel 结构损坏译文重新入队：{requeued}")
    # Establish the official provider before deciding whether a failed XUnity
    # hook is fatal.  This writes only tool-owned statement-ID documents; any
    # missing or structurally damaged model result remains Japanese there.
    native_bootstrap = unity_nani_community.write_community_localization(root, native_records, native_managed_documents)
    native_ready = bool(native_records) and unity_nani_community.prepared_community(
        root, native_records, native_managed_documents
    ).get("ready", False)
    playing = os.environ.get("HANHUA_UNITY_AUTO_FILL") == "1"
    scene_manifest = {}
    if not native_ready and any(root.glob("*_Data")):
        try:
            scene_manifest = native_assets.stage(root, playing=playing)
        except (ImportError, OSError, ValueError, RuntimeError) as exc:
            unity_xuat.log(f"原生资源读取未完成：{exc}")
    scene_records = scene_manifest.get("records", [])
    scene_english = native_assets.english_sources(scene_manifest)
    english_map = unity_xuat.parse_xuat(unity_xuat.text_dir(root) / native_assets.ENGLISH_DICTIONARY)
    scene_pending = [s for s in dict.fromkeys([*scene_english, *english_map])
                     if not native_assets.english_translation(s, english_map.get(s, ""))]
    if scene_records:
        unity_xuat.log(f"离线识别 {len(scene_records)} 处原生剧情。")

    def publish_scene() -> str:
        return native_assets.publish(root, scene_manifest, playing=playing)
    if native["records"]:
        unity_xuat.log(
            f"Naninovel 原生归属：{native_bootstrap.get('status')} ready={native_ready} "
            f"{native_bootstrap.get('reason', '')}"
        )
    if catch_up:
        unity_xuat.log("补翻译读取游玩记录和待填词条。")
    elif not assets_prepared:
        dumped = unity_xuat.dump_addressable_jp(root)
        unity_xuat.log(f"预抽新增 {dumped} 句")
    ingested = unity_xuat.ingest_unmatched_log(root, preserve_existing=catch_up)
    unity_xuat.log(f"unmatched 收进 {ingested} 句")
    hooks = unity_xuat.diagnose_hooks(root)
    if not hooks.ok:
        unity_xuat.log(hooks.message)
        if not native_ready and not scene_records:
            local_qwen.emit("error", "translate", message=hooks.message)
            return 1
        unity_xuat.log("运行时插件未就绪，继续处理已识别的原生剧情。")
    pending = unity_xuat.pending_count(root, preserve_existing=catch_up, prepare_terms=prepare_terms)
    english_pending = [
        record for record in native["english_records"]
        if not unity_nani_community._english_fallback_is_safe(
            record.source,
            unity_xuat.runtime_known_translation(root, record.source) or "",
        )
    ]
    collected = f"本次从游玩记录新增 {ingested} 条原文。" if ingested else ""
    if pending == 0 and not english_pending and not scene_pending:
        frames = unity_xuat.build_tskt_full_frame_cache(root)
        if frames["added"] or frames["updated"] or frames["removed"]:
            unity_xuat.log(
                "TSKT 整框缓存 "
                f"eligible={frames['eligible']} new={frames['added']} updated={frames['updated']} removed={frames['removed']} preserved={frames['preserved']}"
            )
        native_result = unity_nani_community.write_community_localization(root, native_records, native_managed_documents)
        unity_xuat.log(f"Naninovel 原生输出：{native_result.get('status')} {native_result.get('reason', '')}")
        message = collected + "当前词库没有待填词条。" + publish_scene() + dictionary_notes(root)
        unity_xuat.log(message)
        local_qwen.emit(
            "done",
            "translate",
            done=0,
            total=0,
            empty=0,
            output=str(root),
            outcome="dictionary_updated" if ingested else "no_new",
            message=message,
        )
        return 0
    try:
        engine = selected_engine()
        if engine == "local":
            ok, detail = local_qwen.probe()
            if not ok:
                unity_xuat.log("本机模型没开: " + detail)
                local_qwen.emit("error", "translate", message="本机模型没开，填字无法继续。不用点右上角启动。")
                return 2
            unity_xuat.log(detail)
        else:
            import translate_direct

            _url, _key, model = translate_direct.load_upstream()
            unity_xuat.log(f"使用 Local AI 选择的翻译服务模型 {model}。")
    except (OSError, RuntimeError, ValueError, KeyError, json.JSONDecodeError) as exc:
        unity_xuat.log(f"翻译服务不可用: {exc}")
        local_qwen.emit("error", "translate", message="翻译服务不可用。")
        return 1
    total_pending = pending + len(english_pending) + len(scene_pending)
    local_qwen.emit("phase", "translate", done=0, total=total_pending, message=f"开始预填 {total_pending} 句")

    def on_progress(done: int, total: int) -> None:
        local_qwen.emit("progress", "translate", done=done, total=total_pending, message=f"{done}/{total_pending}")

    def publish_native_batch() -> None:
        unity_nani_community.write_community_localization(root, native_records, native_managed_documents)

    try:
        if pending:
            filled, _ = unity_xuat.fill_dump(
                root,
                make_translate(root),
                on_progress=on_progress,
                on_batch_saved=publish_native_batch if native_ready and os.environ.get("HANHUA_UNITY_AUTO_FILL") == "1" else None,
                preserve_existing=catch_up,
                prepare_terms=prepare_terms,
            )
        else:
            filled = 0
        english_filled = fill_naninovel_english(root, native["english_records"])
        previous_filled = filled + english_filled
        english_filled += fill_english_sources(
            root, scene_pending, native_assets.ENGLISH_DICTIONARY,
            on_saved=lambda count: on_progress(previous_filled + count, total_pending),
        )
        if scene_pending and not playing and not cloud_translation():
            saved = unity_xuat.parse_xuat(unity_xuat.text_dir(root) / native_assets.ENGLISH_DICTIONARY)
            retry = [s for s in scene_pending if not native_assets.english_translation(s, saved.get(s, ""))]
            if retry:
                unity_xuat.log(f"重试 {len(retry)} 条尚未通过格式校验的英文原文。")
                previous_filled = filled + english_filled
                english_filled += fill_english_sources(
                    root, retry, native_assets.ENGLISH_DICTIONARY,
                    on_saved=lambda count: on_progress(previous_filled + count, total_pending),
                )
    except Exception as exc:  # noqa: BLE001
        unity_xuat.log(f"填字暂未完成: {type(exc).__name__}: {exc}")
        local_qwen.emit("error", "translate", message="API 翻译未完成，请先核对服务记录。" if
                        cloud_translation() else "翻译暂未完成，将在本局继续重试。")
        return 3
    remaining = unity_xuat.pending_count(root, preserve_existing=catch_up, prepare_terms=prepare_terms)
    # TSKT's structured manifest is positive evidence that these are story
    # segments.  Some model batches leave isolated complete sentences intact;
    # during the one-shot prefill, retry only those still-pending exact keys as
    # single requests.  Do not alter the runtime/catch-up retry policy.
    # The normal installer also preserves existing dictionaries on a repeat
    # one-click run. It still prepares terms and should recover its missing
    # story rows. The in-game watcher uses its own retry policy.
    if remaining and not playing and (not catch_up or prepare_terms) and not cloud_translation():
        report_path = unity_xuat.text_dir(root) / unity_xuat.PREEXTRACT_SOURCES_NAME
        try:
            report = json.loads(report_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            report = {}
        tskt_sources = set()
        for group in report.get("tskt_story_assets", []):
            if not isinstance(group, dict):
                continue
            for asset in group.get("assets", []):
                if not isinstance(asset, dict):
                    continue
                for continuation in asset.get("continuations", []):
                    if isinstance(continuation, dict):
                        tskt_sources.update(
                            source for source in continuation.get("segment_keys", [])
                            if isinstance(source, str)
                        )
        folder = unity_xuat.text_dir(root)
        han_only_review = unity_xuat.tskt_han_only_review_keys(folder)
        tskt_sources.update(han_only_review)
        if tskt_sources:
            table_keys, accepted = unity_xuat.japanese_string_table_review(folder)
            pending_tskt = set(unity_xuat.pending_for_fill(
                unity_xuat.load_all_maps(folder),
                japanese_string_table_keys=table_keys,
                accepted_same_form_keys=accepted,
                contextual_only_keys=unity_xuat.contextual_only_string_table_keys(folder),
                tskt_han_only_review_keys=han_only_review,
            )).intersection(tskt_sources)
            retry_filled = 0
            if pending_tskt:
                selected_translate = make_translate(root)

                def translate_one_by_one(batch: list[str]) -> list[str]:
                    """Use one sentence per request without reloading the text folder."""
                    out: list[str] = []
                    for source in batch:
                        translated = selected_translate([source])
                        out.append(str(translated[0]) if translated else "")
                    return out

                try:
                    retry_filled, _ = unity_xuat.fill_dump(
                        root,
                        translate_one_by_one,
                        preserve_existing=True,
                        only_sources=pending_tskt,
                    )
                except Exception as exc:  # preserve the normal temporary-failure path
                    unity_xuat.log(
                        f"TSKT 冷启动单句恢复暂未完成: {type(exc).__name__}: {exc}"
                    )
            if retry_filled:
                unity_xuat.log(f"TSKT 冷启动缺口单句恢复 {retry_filled} 句")
                filled += retry_filled
                remaining = unity_xuat.pending_count(
                    root, preserve_existing=catch_up, prepare_terms=prepare_terms
                )
    # A local model can occasionally leave a valid display key unchanged in a
    # batch. Retry only this run's still-pending, complete Naninovel lines;
    # never re-submit successful keys or unrelated user dictionaries.
    retry_sources = {
        record.source
        for record in native_records
        if not record.english_fallback
        and record.source in native_pending_before_fill
        and not unity_nani_community._translation_is_safe(
            record.source,
            unity_xuat.runtime_known_translation(root, record.source) or "",
        )
    }
    if retry_sources and not cloud_translation():
        unity_xuat.log(f"Naninovel 本轮未通过，结构化重试 {len(retry_sources)} 句")
        retry_filled, _ = unity_xuat.fill_dump(
            root,
            make_translate(root),
            on_progress=on_progress,
            preserve_existing=True,
            only_sources=retry_sources,
        )
        filled += retry_filled
        remaining = unity_xuat.pending_count(root, preserve_existing=catch_up, prepare_terms=prepare_terms)
    native_result = unity_nani_community.write_community_localization(root, native_records, native_managed_documents)
    unity_xuat.log(f"Naninovel 原生输出：{native_result.get('status')} {native_result.get('reason', '')}")
    english_remaining = len(unity_nani_community.community_pending(root, native["english_records"], []))
    if scene_pending:
        english_map = unity_xuat.parse_xuat(unity_xuat.text_dir(root) / native_assets.ENGLISH_DICTIONARY)
        english_remaining += sum(not native_assets.english_translation(s, english_map.get(s, ""))
                                 for s in scene_pending)
    remaining_total = remaining + english_remaining
    total = total_pending
    completed = filled + english_filled
    unity_xuat.log(
        f"预填读回 filled={completed} initial={total} remaining={remaining_total}"
    )
    message = collected + f"已填 {completed} 句。" + publish_scene() + dictionary_notes(root)
    if remaining_total:
        message += f"读回后还有 {remaining_total} 个原文或术语待处理。"
    if completed:
        message += "从汉化启动器进入游戏可使用新词库。"
    local_qwen.emit(
        "done",
        "translate",
        done=completed,
        total=total,
        empty=remaining_total,
        output=str(root),
        outcome="dictionary_updated" if completed else "needs_attention",
        message=message,
    )
    return 0


def run_install(root: Path, *, emit_done: bool = True) -> int:
    allowed, preflight = unity_xuat.installation_preflight(root)
    if not allowed:
        unity_xuat.log(preflight)
        local_qwen.emit("error", "copy", message=preflight)
        return 1
    before_install = unity_xuat.capture_managed_snapshot(root)
    local_qwen.emit("phase", "copy", message="正在安装翻译插件")
    try:
        info = unity_xuat.setup_game(root, created_runtime=before_install.created_runtime)
    except (RuntimeError, FileNotFoundError, OSError) as exc:
        try:
            unity_xuat.record_managed_install(root, before_install)
        except OSError as record_error:
            unity_xuat.log(f"部分安装记录未写入：{record_error}")
        unity_xuat.log(str(exc))
        local_qwen.emit("error", "copy", message=str(exc))
        return 1
    state = unity_xuat.record_managed_install(root, before_install)
    plugin_warning = info.get("plugin_warning", "")
    unity_xuat.log(
        f"backend={info['backend']} exe={info['exe']} "
        f"identities_removed={info['identities_removed']}"
    )
    unity_xuat.log("启动: 游戏目录里的 点我启动汉化版.bat")
    unity_xuat.log("词库: BepInEx\\Translation\\zh-CN\\Text\\")
    if state["entries"]:
        unity_xuat.log(f"本轮可安全撤回的文件: {len(state['entries'])} 个。")
    scene_manifest = {}
    try:
        scene_manifest = native_assets.stage(root, playing=False)
        english_sources = native_assets.english_sources(scene_manifest)
        if english_sources:
            dictionary = unity_xuat.text_dir(root) / native_assets.ENGLISH_DICTIONARY
            staged = unity_xuat.parse_xuat(dictionary)
            order = list(staged)
            for source in english_sources:
                if source not in staged:
                    # XUAT deliberately omits empty destinations.  Keep an
                    # identity entry so Local AI's UnityHasDump gate starts
                    # --prepared-fill; fill_english_sources treats it as
                    # pending until a verified Chinese destination replaces it.
                    staged[source] = source
                    order.append(source)
            unity_xuat.write_xuat(dictionary, staged, order)
            unity_xuat.log(f"离线识别 {len(english_sources)} 条英语原生剧情，已建立预填入口。")
    except (ImportError, OSError, ValueError, RuntimeError) as exc:
        unity_xuat.log(f"原生资源读取未完成：{exc}")
    hooks = unity_xuat.diagnose_hooks(root)
    if hooks.exists and not hooks.ok:
        unity_xuat.log(hooks.message)
        if emit_done and not scene_manifest.get("records"):
            local_qwen.emit(
                "done",
                "copy",
                output=str(root),
                outcome="hooks_need_game_run",
                message="插件已装，但上次启动钩子没挂上。" + hooks.message + plugin_warning,
            )
            return 0
    if emit_done:
        report = unity_xuat.text_dir(root) / unity_xuat.PREEXTRACT_SOURCES_NAME
        if report.is_file():
            scan = json.loads(report.read_text(encoding="utf-8"))
            failures = sum(a["status"] in {"failed", "unavailable", "empty_environment"} for a in scan["audits"])
            partial = sum(a["status"] in {"partial", "opaque"} for a in scan["audits"])
            excluded = sum(a["status"] == "skipped" and a.get("error") != "declared non-Japanese locale" for a in scan["audits"])
            message = f"通用资源扫描发现 {len(scan['sources'])} 个原文键，本次新增 {info['preextracted']} 条词库记录。"
            if failures:
                message += f"{failures} 个资源未读出对象。"
            if partial:
                message += f"{partial} 个资源含未完整解析的对象。"
            if excluded:
                message += f"{excluded} 个资源跳过了读取，原因见提取记录。"
        else:
            message = "本次未取得通用资源提取记录。"
        if scene_manifest.get("records"):
            message += f"剧情组件另识别 {len(scene_manifest['records'])} 处对白和选项，将自动预填。"
        if hooks.exists and not hooks.ok:
            message += "本次可以预译已识别的剧情。游玩时自动补译仍需游戏成功加载翻译插件。"
        local_qwen.emit(
            "done",
            "copy",
            output=str(root),
            outcome="installed",
            message=message + plugin_warning,
        )
    else:
        local_qwen.emit(
            "phase",
            "copy",
            output=str(root),
            message="插件已装，接着预填抽出的句子。" + plugin_warning,
        )
    return 0


def run_play(root: Path, game_args: list[str] | None = None) -> int:
    """Launch exactly this prepared game and own automatic catch-up lifetime."""
    exe = unity_xuat.find_game_exe(root)
    if exe is None:
        unity_xuat.log("这一层找不到游戏 exe。")
        return 1
    try:
        import unity_auto_play

        return unity_auto_play.launch_and_watch(root, exe.name, game_args=game_args)
    except (OSError, RuntimeError) as exc:
        unity_xuat.log(f"汉化启动失败: {exc}")
        return 1


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv[:1] == ["--trace"]:
        if len(argv) != 3 or (game := unity_xuat.find_unity_root(Path(argv[1]))) is None:
            unity_xuat.log('用法：one_click_unity.py --trace "Unity 游戏目录" "完整原文"')
            return 1
        print(json.dumps(unity_xuat.trace_text(game, argv[2]), ensure_ascii=False, indent=2))
        return 0
    if argv[:1] == ["--play"]:
        if len(argv) < 2 or (len(argv) > 2 and argv[2] != "--") or (game := unity_xuat.find_unity_root(Path(argv[1]))) is None:
            unity_xuat.log('用法：one_click_unity.py --play "Unity 游戏目录" [-- 游戏启动参数]')
            return 1
        return run_play(game, argv[3:])
    argv, jsonl = local_qwen.take_flag(argv, "--progress-jsonl")
    local_qwen.enable_progress(jsonl)
    argv, fill_only = local_qwen.take_flag(argv, "--fill")
    argv, prepared_fill = local_qwen.take_flag(argv, "--prepared-fill")
    argv, install_only = local_qwen.take_flag(argv, "--install-only")
    argv = [a for a in argv if a != "--local"]
    os.environ.setdefault("PYTHONUTF8", "1")
    os.environ.setdefault("NO_PROXY", "127.0.0.1,localhost")
    do_fill = not install_only

    src = Path(argv[0]) if argv else pick_folder()
    if src is None:
        unity_xuat.log("没有选择文件夹。")
        return 1
    root = unity_xuat.find_unity_root(src)
    if root is None:
        unity_xuat.log(f"没认出 Unity 游戏: {src}")
        unity_xuat.log("选到有 UnityPlayer.dll 或 GameAssembly.dll、旁边有 *_Data 的那一层。")
        return 1
    unity_xuat.log(f"游戏目录: {root}")
    import unity_auto_play

    lock = unity_auto_play.acquire_lock(root)
    if lock is None:
        local_qwen.emit("error", "copy", message="这个游戏正在汉化或游玩。游玩中的新句会自动补译。")
        return 1
    try:
        has_filled_dictionary = (unity_xuat.text_dir(root) / "01_filled.txt").is_file()
        if not fill_only and not prepared_fill:
            install_rc = run_install(root, emit_done=not do_fill)
            if install_rc != 0:
                return install_rc
        if not do_fill:
            return 0
        return run_fill(root, catch_up=fill_only or has_filled_dictionary, assets_prepared=not fill_only,
                        prepare_terms=not fill_only)
    except (OSError, RuntimeError, ValueError) as exc:
        unity_xuat.log(f"原生资源准备未完成：{exc}")
        local_qwen.emit("error", "translate", message=f"原生资源准备未完成：{exc}")
        return 1
    finally:
        unity_auto_play.release_lock(root, lock)


if __name__ == "__main__":
    raise SystemExit(main())
