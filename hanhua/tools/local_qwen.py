# Local AI chat Qwen (llama-server on loopback). Never prints API keys.
# Direct /v1/chat/completions — do not send this model through qwen_mt_proxy.py.
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from pathlib import Path
from typing import Any

LOCAL_HOST = "127.0.0.1"
CHAT_PORT = 18135


def configured_local_port() -> int:
    raw = os.environ.get("HANHUA_LOCAL_PORT", "").strip()
    if raw.isdigit():
        port = int(raw)
        if 1 <= port <= 65535:
            return port
    return CHAT_PORT


LOCAL_PORT = configured_local_port()
LOCAL_BASE = f"http://{LOCAL_HOST}:{LOCAL_PORT}/v1"
LOCAL_CHAT = f"{LOCAL_BASE}/chat/completions"
LOCAL_HEALTH = f"http://{LOCAL_HOST}:{LOCAL_PORT}/health"
LOCAL_MODEL = "qwen3.5:9b-uncensored-local"
HANHUA_FILL_MODEL = "sakura-galtransl-7b-v3-7"
LOCAL_KEY = "local"
# Sakura-GalTransl-7B-v3.7 card asks for 7-10 sentences per request.
# GalTransl's generic gpt.numPerRequestTranslate cap is 16 (range 1-32).
FILL_CHUNK_DEFAULT = 8
FILL_CHUNK_MIN = 1
FILL_CHUNK_MAX = 32
CHUNK = FILL_CHUNK_DEFAULT
TIMEOUT = 300
PROGRESS_JSONL = False


def default_mit_root() -> Path:
    # tools/local_qwen.py → 内嵌汉化 → workspace/tools/manga-image-translator
    return Path(__file__).resolve().parents[2] / "tools" / "manga-image-translator"


DEFAULT_MIT_ROOT = str(default_mit_root())


def take_flag(argv: list[str], flag: str) -> tuple[list[str], bool]:
    if flag in argv:
        return [a for a in argv if a != flag], True
    return argv, False


def fill_chunk() -> int:
    raw = str(os.environ.get("HANHUA_FILL_CHUNK") or "").strip()
    if not raw:
        return FILL_CHUNK_DEFAULT
    try:
        n = int(raw)
    except ValueError:
        return FILL_CHUNK_DEFAULT
    return max(FILL_CHUNK_MIN, min(FILL_CHUNK_MAX, n))


def enable_progress(enabled: bool) -> None:
    global PROGRESS_JSONL
    PROGRESS_JSONL = bool(enabled)


def log(msg: str) -> None:
    stream = sys.stderr if PROGRESS_JSONL else sys.stdout
    print(msg, flush=True, file=stream)


def emit(kind: str, phase: str, **kwargs: Any) -> None:
    if not PROGRESS_JSONL:
        return
    rec = {
        "type": kind,
        "phase": phase,
        "done": int(kwargs.get("done", 0) or 0),
        "total": int(kwargs.get("total", 0) or 0),
        "message": str(kwargs.get("message") or ""),
        "output": str(kwargs.get("output") or ""),
        "empty": int(kwargs.get("empty", 0) or 0),
        "outcome": str(kwargs.get("outcome") or ""),
        "image_pages": int(kwargs.get("image_pages", 0) or 0),
    }
    if kwargs.get("review_state"):
        rec["review_state"] = str(kwargs["review_state"])
    sys.stdout.write(json.dumps(rec, ensure_ascii=False) + "\n")
    sys.stdout.flush()


def mit_root() -> Path:
    env = str(os.environ.get("HANHUA_MIT_ROOT") or "").strip()
    return Path(env) if env else default_mit_root()


IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".webp", ".bmp"}
_HIRA_RE = re.compile(r"[\u3041-\u3096]")
_KATA_RE = re.compile(r"[\u30A1-\u30FA\u30FC]")
_HAN_RE = re.compile(r"[\u4e00-\u9fff]")
_HIRA_KEEP_RE = re.compile(r"[っ]")
_OCR_BANG_RE = (
    (re.compile(r"\s*1!+"), "！"),
    (re.compile(r"\s*1！+"), "！"),
    (re.compile(r"\s*1\?+"), "？"),
    (re.compile(r"\s*1？+"), "？"),
    (re.compile(r"1⁉"), "⁉"),
)
_DIGIT_BANG_RE = re.compile(
    r"(?<![0-9０-９])[ 　]*[1１][ 　\n\r]*([!！⁉?？]+)"
)
_KANA_TWELVE_RE = re.compile(
    r"(?<=[\u3041-\u3096\u30A1-\u30FA♥♡])[ 　]*12(?![0-9０-９])"
)
_KANA_TWO_Q_RE = re.compile(
    r"(?<=[\u3041-\u3096\u30A1-\u30FA♥♡])[ 　]*[2２]$"
)
_PROTECT_NUM_RE = re.compile(r"第[0-9０-９]+[話话]|[0-9０-９]+人")
_HAA_OCR_RE = re.compile(r"^[４4][０0][：:…．.]*[♥♡]?$")
_KANA_COLON_RE = re.compile(r"(?<=[\u3040-\u30ff])[：:](?=[\u3040-\u30ff])")
_REPEAT_RE = re.compile(r"(.)\1{5,}")
_SKIP_KEYS = {"", "trans", "text"}
_TITLE_SPLIT_RE = re.compile(r"(?<=〉)(?=[0-9０-９]+[PpＰｐ])")
_MOAN_YEN_RE = re.compile(r"([♡♥…]+)[0-9０-９]{2,}\s*万?円([♡♥]*)")
_COPYRIGHT_YEN_RE = re.compile(r"罰金|懲役|著作|配信")
_ESSAY_OCR_RE = re.compile(r"東京を開いて|学年ぜ|ビジャントライ")
_PLACEHOLDER_RE = re.compile(r"○+")
_KURUMI_WRONG_RE = re.compile(
    r"小久留美|久留美|小久美|九琉璃|九琉瑞|九琉|来海|来实|小玖瑠|玖瑠"
)
_PEN_NAME_RE = re.compile(r"^[ぁ-ん]{4}$")
_COMMON_HIRA_WORDS = {
    "だから",
    "しかし",
    "そして",
    "あなた",
    "わたし",
    "みんな",
    "ごめん",
    "お願い",
    "ちょっと",
    "すごい",
    "わかる",
    "できる",
    "なんで",
    "どうして",
    "いつも",
    "ほんと",
    "まさか",
    "よろしく",
    "おはよう",
    "こんにちは",
    "こんばんは",
    "ありがとう",
    "すみません",
    "これから",
    "それで",
    "でもね",
    "かしら",
    "だろう",
    "ください",
    "なさい",
    "とりあえず",
    "あとがき",
}


def list_image_files(folder: Path) -> list[Path]:
    if not folder.is_dir():
        return []
    return sorted(
        p
        for p in folder.iterdir()
        if p.is_file() and p.suffix.lower() in IMAGE_SUFFIXES
    )


def copy_images(src: Path, dest: Path) -> list[Path]:
    dest.mkdir(parents=True, exist_ok=True)
    copied: list[Path] = []
    for img in list_image_files(src):
        target = dest / img.name
        shutil.copy2(img, target)
        copied.append(target)
    return copied


def output_image_exists(folder: Path, stem: str) -> bool:
    return any((folder / f"{stem}{ext}").is_file() for ext in IMAGE_SUFFIXES)


def output_image_mtime(folder: Path, stem: str) -> float | None:
    latest: float | None = None
    for ext in IMAGE_SUFFIXES:
        path = folder / f"{stem}{ext}"
        if not path.is_file():
            continue
        stamp = path.stat().st_mtime
        if latest is None or stamp > latest:
            latest = stamp
    return latest


def snapshot_output_mtimes(
    images: list[Path], output_dirs: list[Path]
) -> dict[str, float]:
    snap: dict[str, float] = {}
    for img in images:
        for folder in output_dirs:
            stamp = output_image_mtime(folder, img.stem)
            if stamp is None:
                continue
            prev = snap.get(img.stem)
            if prev is None or stamp > prev:
                snap[img.stem] = stamp
    return snap


def ocr_json_complete(path: Path, *, image: Path | None = None) -> bool:
    """True when OCR ran: has text, or an explicit skip after empty retry."""
    if not path.is_file():
        return False
    try:
        parsed = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, json.JSONDecodeError):
        return False
    rows = parsed if isinstance(parsed, list) else [parsed] if isinstance(parsed, dict) else []
    has_text = False
    has_skip = False
    for row in rows:
        if isinstance(row, dict):
            if str(row.get("text") or "").strip():
                has_text = True
            if (row.get("skip") and row.get("state")=="skip-no-regions" and image and image.is_file()
                  and row.get("sha256")):
                from translation_memory import file_revision
                has_skip = has_skip or row["sha256"] == file_revision(image)
        elif isinstance(row, str) and row.strip():
            has_text = True
    return has_text or has_skip


def missing_ocr_pages(images: list[Path], ocr_dirs: list[Path]) -> list[Path]:
    missing: list[Path] = []
    for img in images:
        if not any(ocr_json_complete(folder / f"{img.stem}_ocr.json",image=img)
                   for folder in ocr_dirs):
            missing.append(img)
    return missing


def _digit_bang_repl(match: re.Match[str]) -> str:
    marks = match.group(1)
    if "⁉" in marks:
        return "⁉"
    has_q = "?" in marks or "？" in marks
    has_b = "!" in marks or "！" in marks
    if has_q and has_b:
        return "！？"
    if has_q:
        return "？"
    return "！"


def repair_ocr_bang(text: str) -> str:
    """manga-ocr often reads ！ as 1 and ？ as 2. Keep real numbers like 第1話."""
    out = str(text or "")
    held: list[str] = []

    def protect(match: re.Match[str]) -> str:
        held.append(match.group(0))
        return f"\x00N{len(held) - 1}\x00"

    out = _PROTECT_NUM_RE.sub(protect, out)
    for pat, repl in _OCR_BANG_RE:
        out = pat.sub(repl, out)
    out = _DIGIT_BANG_RE.sub(_digit_bang_repl, out)
    out = _KANA_TWELVE_RE.sub("！？", out)
    out = _KANA_TWO_Q_RE.sub("？", out)
    stripped = out.strip()
    if stripped in {"1", "１"}:
        out = "！"
    elif stripped in {"12", "１2", "1２", "１２"}:
        out = "！？"
    for i, val in enumerate(held):
        out = out.replace(f"\x00N{i}\x00", val)
    out = _KANA_COLON_RE.sub("", out)
    stripped = out.strip()
    if _HAA_OCR_RE.match(stripped):
        heart = "♥" if ("♥" in stripped or "♡" in stripped) else ""
        out = "はぁ…" + heart
    if _HAN_RE.search(out):
        out = out.replace("...", "…")
        out = re.sub(r"[.．]{2,}", "…", out)
        out = re.sub(r"…{2,}", "…", out)
        out = out.replace("!?", "！？")
        out = out.replace("?!", "？！")
    out = out.replace("パナナ", "バナナ")
    out = out.replace("のだめに", "のために")
    out = out.replace("ネタト", "ネット")
    if not _COPYRIGHT_YEN_RE.search(out):
        out = _MOAN_YEN_RE.sub(lambda m: m.group(1) + (m.group(2) or ""), out)
    return out


def has_ocr_digit_artifact(text: str) -> bool:
    value = text or ""
    if value.strip() in {"1", "１", "12", "１2", "1２", "１２"}:
        return True
    if _HAA_OCR_RE.match(value.strip()):
        return True
    if _DIGIT_BANG_RE.search(value) or re.search(r"[1１]\s*[!！⁉?？]", value):
        if _PROTECT_NUM_RE.search(value) and not re.search(
            r"(?<![第0-9０-９話话人])[1１]\s*[!！⁉?？]", value
        ):
            return False
        return True
    if _KANA_TWELVE_RE.search(value):
        return True
    return False


def is_repetition_hallucination(dst: str, src: str) -> bool:
    value = dst or ""
    for run in _REPEAT_RE.finditer(value):
        # Duration marks and SFX can genuinely be repeated by the original.
        # A long source does not excuse a new wall of identical characters.
        if run[0] not in (src or "") and (len(run[0]) >= 12 or len(value) > len(src or "") + 3):
            return True
    return False


def has_hiragana(text: str) -> bool:
    return bool(_HIRA_RE.search(text or ""))


def _latin_or_digit(text: str) -> bool:
    core = re.sub(r"[^\w]", "", text or "", flags=re.UNICODE)
    core = re.sub(r"[\u3040-\u30ff\u4e00-\u9fff]", "", core)
    return bool(core) and not _HIRA_RE.search(text or "") and not _KATA_RE.search(
        text or ""
    ) and not _HAN_RE.search(text or "")


def _short_sfx(text: str) -> bool:
    if is_short_vocal(text):
        return False
    if _HIRA_RE.search(text or "") or _HAN_RE.search(text or ""):
        return False
    core = "".join(_KATA_RE.findall(text or ""))
    return 1 <= len(core) <= 3


_KATA_HIRA = str.maketrans(
    "ァアィイゥウェエォオカキクケコサシスセソタチツテトナニヌネノ"
    "ハヒフヘホマミムメモヤユヨラリルレロワヲンッー",
    "ぁあぃいぅうぇえぉおかきくけこさしすせそたちつてとなにぬねの"
    "はひふへほまみむめもやゆよらりるれろわをんっー",
)
_VOCAL_CHAR_RE = re.compile(
    r"[ぁあぃいぅうぇえぉおんっッふはひへほー〜～つ♥♡❤！!？?…。．.\s]"
)
_NOT_VOCAL_WORD = frozenset(
    {"はい", "いいえ", "ええ", "おい", "いい", "うん", "ほら", "は", "お", "え"}
)
_VOCAL_MAP = {
    "あ": "啊",
    "ぁ": "啊",
    "い": "咿",
    "ぃ": "咿",
    "う": "呜",
    "ぅ": "呜",
    "え": "欸",
    "ぇ": "欸",
    "お": "哦",
    "ぉ": "哦",
    "ん": "嗯",
    "は": "哈",
    "ひ": "嘻",
    "へ": "嘿",
    "ほ": "吼",
    "ふ": "呼",
}

# An earlier automatic short-vocal rule mistranslated the normal negative
# answer as phonetic Chinese.  Keep this narrow legacy signature so existing
# jobs can retry it, while any user/model translation with a different value
# remains untouched.
_LEGACY_SEMANTIC_VOCALS = {"いいえ": "咿咿欸"}


def _vocal_compact(src: str) -> str:
    compact = "".join(str(src or "").split()).translate(_KATA_HIRA)
    return re.sub(r"[．.]{2,}", "…", compact)


def is_legacy_semantic_vocal(src: str, dst: str) -> bool:
    """True only for the old automatic phonetic value of a semantic answer."""
    source = _vocal_compact(src)
    core = re.sub(r"[っッつ！!？?…。．.ー〜～]", "", _ocr_core(source))
    expected = _LEGACY_SEMANTIC_VOCALS.get(core)
    if expected is None:
        return False
    value = re.sub(r"[！!？?…。．.ー〜～]", "", str(dst or ""))
    return value == expected


def is_short_vocal(src: str) -> bool:
    compact = _vocal_compact(src)
    if not compact or any(not _VOCAL_CHAR_RE.fullmatch(ch) for ch in compact):
        return False
    core = re.sub(r"[っッつ！!？?…。．.ー〜～]", "", _ocr_core(compact))
    if core in _NOT_VOCAL_WORD or not (1 <= len(core) <= 8):
        return False
    return bool(re.search(r"[♥♡❤っッー]", compact) or len(set(core)) <= 2)


def short_vocal_dest(src: str) -> str:
    """Phonetic Chinese for short moans. Empty when src is dialogue, not a vocal."""
    if not is_short_vocal(src):
        return ""
    chars = list(_vocal_compact(src))
    out: list[str] = []
    i = 0
    while i < len(chars):
        ch = chars[i]
        if ch == "ふ":
            n = 1
            while i + n < len(chars) and chars[i + n] == "ふ":
                n += 1
            out.append(("呵" if n >= 2 else "呼") * n)
            i += n
            continue
        if ch in {"っ", "ッ", "つ"}:
            nxt = chars[i + 1] if i + 1 < len(chars) else ""
            if nxt in {"♥", "♡", "❤", "！", "!", "？", "?", "…", ""}:
                i += 1
                continue
            out.append("っ")
            i += 1
            continue
        mapped = _VOCAL_MAP.get(ch)
        if mapped:
            out.append(mapped)
        elif ch in {"♥", "♡", "❤", "！", "!", "？", "?", "…", "。", "．", ".", "ー", "〜", "～"}:
            out.append(ch)
        i += 1
    text = "".join(out)
    text = re.sub(r"啊{3,}", "啊啊", text)
    text = re.sub(r"欸{2,}", "欸", text)
    return text


def _cjk_name_or_sign(text: str) -> bool:
    """Kanji-only names/signs already read as Chinese (怜奈, 保健室). Keep 更衣室-length lines out."""
    value = text or ""
    if _HIRA_RE.search(value) or _KATA_RE.search(value):
        return False
    han = _HAN_RE.findall(value)
    return 2 <= len(han) <= 4


def keep_source_art(text: str) -> bool:
    """Hiragana-only pen names like たらかん. Short dialogue (あとで / だから) must not match."""
    compact = re.sub(r"^[-－—~〜～©]+|[-－—~〜～]+$", "", "".join((text or "").split()))
    if not _PEN_NAME_RE.fullmatch(compact):
        return False
    return compact not in _COMMON_HIRA_WORDS


def repair_locked_names(src: str, dst: str) -> str:
    """Keep くるみ as 胡桃 when GalTransl invents 来海 / 九琉璃 / 久留美."""
    value = "" if dst is None else str(dst)
    if "くるみ" in str(src or ""):
        value = _KURUMI_WRONG_RE.sub("胡桃", value)
    return value


def apply_locked_names(data: dict[str, str]) -> list[str]:
    changed: list[str] = []
    for key, val in list(data.items()):
        if key in _SKIP_KEYS:
            continue
        fixed = repair_locked_names(key, "" if val is None else str(val))
        if fixed != val:
            data[key] = fixed
            changed.append(key)
    return changed


_JP_TAIL_RE = re.compile(
    r"(?:です|ます|でした|ました|だったのかよ|だった|なのかよ|のかよ|んだよ)[！!？?♡♥…。．.]*$"
)


def scrub_translation(dst: str) -> str:
    """Drop trailing JP copulas GalTransl leaves on otherwise-Chinese lines."""
    value = str(dst or "")
    for _ in range(4):
        nxt = _JP_TAIL_RE.sub("", value)
        if nxt == value:
            break
        value = nxt
    return value


def leftover_japanese(dst: str) -> bool:
    text = scrub_translation(dst)
    hira = _HIRA_KEEP_RE.sub("", text)
    if _HIRA_RE.search(hira):
        return True
    if _HAN_RE.search(text):
        for run in _KATA_RE.findall(text):
            stem = run.replace("ッ", "").replace("ー", "")
            if len(stem) >= 2:
                return True
    return False


def skip_rewrite(src: str) -> bool:
    """True for sfx/names/latin that a rewrite pass should leave alone."""
    source = str(src or "")
    if not source.strip() or len(source.strip()) <= 1:
        return True
    return _short_sfx(source) or _latin_or_digit(source) or _cjk_name_or_sign(source)


_JP_SIMP = str.maketrans(
    {
        "時": "时",
        "済": "济",
        "齊": "齐",
        "話": "话",
        "語": "语",
        "後": "后",
        "來": "来",
        "気": "气",
        "氣": "气",
        "発": "发",
        "對": "对",
        "対": "对",
        "経": "经",
        "經": "经",
        "験": "验",
        "關": "关",
        "関": "关",
        "係": "系",
        "実": "实",
        "從": "从",
        "従": "从",
        "長": "长",
        "門": "门",
        "間": "间",
        "開": "开",
        "東": "东",
        "樂": "乐",
        "楽": "乐",
        "學": "学",
        "國": "国",
        "會": "会",
        "終": "终",
        "無": "无",
        "爲": "为",
        "為": "为",
        "裡": "里",
        "裏": "里",
        "兒": "儿",
        "児": "儿",
        "樣": "样",
        "様": "样",
        "點": "点",
        "電": "电",
        "雲": "云",
        "風": "风",
        "讀": "读",
        "売": "卖",
        "買": "买",
        "場": "场",
        "図": "图",
        "書": "书",
        "見": "见",
        "現": "现",
        "熱": "热",
        "車": "车",
        "転": "转",
        "伝": "传",
    }
)


_PARTICLE_RE = re.compile(r"[はをがにでともの]")
_NAME_KANA_RE = re.compile(r"[\u4e00-\u9fff]{2,}[\u3041-\u3096]{3,}")


def exact_measure(source: str, value: str) -> bool:
    # Technical labels can share the whole noun. Allow a translated measure
    # only when the entire label, including the number, is accounted for.
    compact = "".join(source.split()).translate(_FULLWIDTH_DIGITS)
    measure = re.fullmatch(r"([\u4e00-\u9fff]+[0-9]+(?:\.[0-9]+)?)(単位|時間|日間|年間|円)", compact)
    if measure:
        units = {"単位": "单位", "時間": "小时", "日間": "天", "年間": "年", "円": "日元"}
        expected = measure[1].translate(_JP_SIMP) + units[measure[2]]
        if "".join(value.split()).translate(_FULLWIDTH_DIGITS) == expected:
            return True
    return False


def is_kanji_transliteration(src: str, dst: str) -> bool:
    """True when dst is mostly simplified-kanji copy of OCR, e.g. 推済時→推济时."""
    source = str(src or "")
    value = str(dst or "")
    if (
        _cjk_name_or_sign(source)
        or _NAME_KANA_RE.search(source)
        or _KATA_RE.search(source)
        or len(_HIRA_RE.findall(source)) >= 3
        or re.search(r"[0-9０-９]{4}\s*年", source)
    ):
        return False
    if exact_measure(source, value):
        return False
    src_han = "".join(_HAN_RE.findall(source)).translate(_JP_SIMP)
    dst_han = "".join(_HAN_RE.findall(value))
    if len(src_han) < 3 or not dst_han:
        return False
    copied = 0
    for n in range(min(8, len(src_han)), 2, -1):
        run = src_han[:n]
        if dst_han.startswith(run) or run in dst_han[: n + 2]:
            copied = n
            break
    if copied < 3:
        return False
    compact = "".join(source.split())
    if len(compact) > 16 or _PARTICLE_RE.search(compact):
        extra = max(0, len(dst_han) - copied)
        return extra <= 2
    return True


def dest_too_long_for_source(src: str, dst: str) -> bool:
    """True when GalTransl bound a short OCR key to an unrelated long line."""
    source = _ocr_core(src)
    value = "".join(str(dst or "").split())
    src_n = len(source)
    dst_han = len(_HAN_RE.findall(str(dst or "")))
    if src_n <= 3 and dst_han >= 8:
        return True
    if src_n <= 6 and dst_han >= 10:
        return True
    raw = "".join(str(src or "").split())
    if _latin_or_digit(src) and _HAN_RE.search(str(dst or "")) and len(value) > len(raw) + 2:
        return True
    return False


def payload_problem(source: str, value: str) -> str:
    """High-confidence corruption common to new output and saved translations.

    Do not apply OCR/linguistic guesses to hand edits. Measure the whole cell
    minus formatting so that a long speaker prefix cannot hide a runaway turn.
    """
    if not value or value == source:
        return ""
    if (re.fullmatch(r'\s*\[\s*".*"\s*\]\s*', value, re.S)
            and not re.match(r'\s*\[\s*"',source)):
        return "译文异常，混入整条返回数组"
    if re.search(r"""["']index["']\s*:\s*\d+\s*,\s*["']context["']\s*:""", value):
        return "译文异常，含模型返回的记录"
    # A mismatched chat template can leak control sentinels into otherwise
    # plausible Chinese. They are never game text and must remain retryable.
    if re.search(r"<\|[^|<>]{1,80}\|>|\[/?INST\]|<\|(?:assistant|user|system)\|>", value, re.I):
        return "译文异常，含模型指令标记"
    if re.search(r"(?:根据以上术语表.{0,44}(?:日文翻译成|翻译为)简体中文|参考以下术语表[（(]可为空|"
                 r"你是一个视觉小说翻译模型|(?:^|\n)\s*(?:system|assistant)\s*[:：]\s*你是(?:一名|一个)?(?:专业|翻译))",
                 value, re.S | re.I):
        return "译文异常，混入翻译指令"
    if is_repetition_hallucination(value, source):
        return "译文异常，连续重复"
    if len(value) >= 48:
        def length(text):
            return len(re.sub(r"\s+|</?[a-zA-Z][^<>\r\n]{0,100}>", "", _CODE_RE.sub("", text)))
        original, result = length(source), length(value)
        if result >= 48 and result > 3 * original and result - original >= 36:
            return "译文异常，正文从 %d 字增至 %d 字" % (original, result)
    return ""


def translation_ok(src: str, dst: str, *, structured_game_text: bool = False) -> bool:
    value = "" if dst is None else str(dst)
    if not value.strip():
        return False
    source = str(src or "")
    if not same_game_controls(source, value) or payload_problem(source, value):
        return False
    # The matching RPG slot in e.g. "获得了%1！" is not an OCR error for "！".
    if has_ocr_digit_artifact(_RPG_SLOT_RE.sub("\ufffc", value)):
        return False
    cleaned_src = repair_ocr_bang(source)
    if re.search(r"[0-9０-９]+万?円", value) and not re.search(
        r"[0-9０-９]+万?円", cleaned_src
    ):
        return False
    if value == source or value.strip() == source.strip():
        if has_ocr_digit_artifact(source):
            return False
        return _short_sfx(source) or _latin_or_digit(source) or _cjk_name_or_sign(source)
    # A short database label like 暗黒の魔法 -> 暗黑魔法 legitimately retains
    # its characters. Do not apply this exception to OCR, prose or pure kanji.
    exact_label = (structured_game_text and len(source) <= 40 and _HIRA_RE.search(source)
                   and not re.search(r"[、。，\r\n]", source) and _HAN_RE.search(value)
                   and not re.search(r"[ぁ-んァ-ヺ]", value))
    if not exact_label and is_kanji_transliteration(cleaned_src, value):
        return False
    if dest_too_long_for_source(cleaned_src, value):
        return False
    return not leftover_japanese(value)


def split_merged_titles(text: str) -> list[str]:
    src = str(text or "").strip()
    if not src:
        return []
    parts = [p for p in _TITLE_SPLIT_RE.split(src) if p]
    if len(parts) >= 2:
        return parts
    return [src]


def suspicious_ocr(text: str) -> bool:
    src = str(text or "")
    compact = "".join(src.split())
    if _ESSAY_OCR_RE.search(compact):
        return True
    if _MOAN_YEN_RE.search(src) and not _COPYRIGHT_YEN_RE.search(src):
        return True
    if re.search(r"[12１２][0-9０-９]{3}\s*年", src) and not _COPYRIGHT_YEN_RE.search(
        src
    ):
        return True
    return False


def _ocr_core(text: str) -> str:
    return re.sub(r"[○\s♥♡❤]", "", repair_ocr_bang(text))


def _placeholder_match(pattern: str, value: str) -> bool:
    raw = repair_ocr_bang(pattern)
    if "○" not in raw:
        return False
    escaped = re.escape(raw)
    wildcard = _PLACEHOLDER_RE.sub(r".+", escaped)
    return bool(re.fullmatch(wildcard, repair_ocr_bang(value)))


def preferred_ocr_key(data: dict[str, str], key: str) -> str:
    if not data or key in _SKIP_KEYS:
        return key
    core = _ocr_core(key)
    best = key
    best_len = len(core)
    for other in data:
        if other in _SKIP_KEYS or other == key:
            continue
        other_core = _ocr_core(other)
        if core and other_core.startswith(core) and len(other_core) > best_len:
            best, best_len = other, len(other_core)
            continue
        if "○" in key and "○" not in other and _placeholder_match(key, other):
            if len(other_core) > best_len:
                best, best_len = other, len(other_core)
    return best


def prepare_ocr_mapping(data: dict[str, str]) -> dict[str, str]:
    normalize_mapping(data)
    for key in list(data):
        if key in _SKIP_KEYS:
            continue
        for part in split_merged_titles(key):
            data.setdefault(part, "")
        cleaned = repair_ocr_bang(key)
        if cleaned != key:
            data.setdefault(cleaned, data.get(key, ""))
    return data


def normalize_mapping(data: dict[str, str]) -> list[str]:
    """Repair OCR 1/12 artifacts in place and alias cleaned keys. Returns changed keys."""
    changed: list[str] = []
    for raw, dst in list(data.items()):
        if raw in _SKIP_KEYS:
            continue
        cleaned = repair_ocr_bang(raw)
        value = repair_ocr_bang("" if dst is None else str(dst))
        if data.get(raw) != value:
            data[raw] = value
            changed.append(raw)
        if cleaned != raw:
            prev = data.get(cleaned, "")
            if not prev or not translation_ok(cleaned, prev):
                if data.get(cleaned) != value:
                    data[cleaned] = value
                    changed.append(cleaned)
            elif not translation_ok(raw, data.get(raw, "")):
                data[raw] = prev
                if raw not in changed:
                    changed.append(raw)
    return changed


def name_glossary(data: dict[str, str], limit: int = 24) -> str:
    rows: list[str] = []
    seen: set[str] = set()
    for key, val in data.items():
        if key in _SKIP_KEYS or not translation_ok(key, val):
            continue
        if leftover_japanese(val) or val.strip() == key.strip():
            continue
        honorific = bool(re.search(r"(君|ちゃん|さん|様)$", key))
        short_name = 2 <= len(key) <= 4 and (
            _HIRA_RE.search(key) or _KATA_RE.search(key) or _HAN_RE.search(key)
        )
        if not honorific and not short_name:
            continue
        item = f"{key}={val}"
        if item in seen:
            continue
        seen.add(item)
        rows.append(item)
        if len(rows) >= limit:
            break
    return "；".join(rows)


def pack_root() -> Path:
    return Path(__file__).resolve().parent.parent


def selected_pack_root() -> Path | None:
    """User data only. Keep scripts and the MIT interpreter on their own paths."""
    raw = os.environ.get("HANHUA_PACK_ROOT", "").strip()
    return Path(raw).resolve() if raw else None


def launcher_path(script: Path) -> Path:
    """Only verified old entry points can redirect a generated launcher."""
    script = script.resolve()
    forwarded = getattr(__loader__, "local_ai_launchers", {}).get(script.name)
    if forwarded:
        return forwarded
    pack = selected_pack_root()
    if not pack or script.parent != Path(__file__).resolve().parent:
        return script
    # The companion receipt is outside both selected data and application code.
    # A copied directory, an edited shim or a restored original cannot opt in.
    try:
        home = Path(os.environ["LOCALAPPDATA"])
        state = pack / ".local-ai-tools/link.json"
        old = pack / "tools" / script.name
        if (not home.is_absolute() or state.resolve(strict=True) != state or state.stat().st_size > 512_000
                or old.resolve(strict=True) != old or old.stat().st_size > 32_768):
            return script
        stamp = hashlib.sha256(state.read_bytes()).hexdigest()
        proof = home / "LocalAI/hanhua-links" / (stamp + ".json")
        if proof.resolve(strict=True) != proof or proof.is_relative_to(pack):
            return script
        record = json.loads(proof.read_text("utf-8"))
        if (Path(record["pack"]) == pack
                and Path(record["install"]) / "Resources/hanhua/tools" == script.parent
                and hashlib.sha256(old.read_bytes()).hexdigest() == record["wrapper"]):
            return old
    except (OSError, ValueError, KeyError, TypeError, RuntimeError):
        pass
    return script


def mtool_config() -> Path:
    """MTool is a sibling of the user's standalone pack, never a managed API profile."""
    return (selected_pack_root() or pack_root()).parent / "MTool/Tool/plugins/deepseek_config.json"


def mit_resource(*defaults: Path) -> Path | None:
    """Try the selected copy of each file before the same bundled default."""
    selected = selected_pack_root()
    for default in defaults:
        if selected is not None:
            candidate = selected / default.name
            if candidate.is_file():
                return candidate
        if default.is_file():
            return default
    return None


def mit_dict_args() -> list[str]:
    args: list[str] = []
    for flag, name in (("--pre-dict", "mit_pre_dict.txt"), ("--post-dict", "mit_post_dict.txt")):
        path = mit_resource(pack_root() / name)
        if path is not None:
            args.extend([flag, str(path)])
    return args


def mapped_translation(mapping: dict[str, str], query: str) -> str:
    raw = "" if query is None else str(query)
    for key in (raw, raw.strip(), repair_ocr_bang(raw), repair_ocr_bang(raw.strip())):
        if key in mapping and mapping[key] is not None:
            return str(mapping[key])
    return ""


def store_translation(data: dict[str, str], raw: str, dst: str) -> None:
    value = repair_ocr_bang("" if dst is None else str(dst))
    cleaned = repair_ocr_bang(raw)
    value = repair_locked_names(raw, value)
    value = scrub_translation(value)
    accepted = value if translation_ok(raw, value) or translation_ok(cleaned, value) else ""
    if not accepted:
        prev = str(data.get(raw) or data.get(cleaned) or "")
        if _HAN_RE.search(prev) and not leftover_japanese(prev) and not payload_problem(raw, prev):
            accepted = prev
    data[raw] = accepted
    data[cleaned] = accepted
    for key in list(data):
        if key in _SKIP_KEYS:
            continue
        if repair_ocr_bang(key) == cleaned:
            data[key] = accepted


def completed_image_pages(
    pngs: list[Path],
    *,
    ocr_dirs: list[Path] | None = None,
    output_dirs: list[Path] | None = None,
    baseline: dict[str, float] | None = None,
) -> int:
    """Count finished pages. Input images themselves do not count as done.

    When baseline is set, output files only count if their mtime is newer than
    the snapshot. Catch-up typeset overwrites existing out/ pages; existence
    alone would report 100% immediately.
    """
    done = 0
    for png in pngs:
        stem = png.stem
        finished = False
        for folder in ocr_dirs or []:
            if ocr_json_complete(folder / f"{stem}_ocr.json", image=png):
                finished = True
                break
        if not finished:
            for folder in output_dirs or []:
                if not output_image_exists(folder, stem):
                    continue
                if baseline is None:
                    finished = True
                    break
                stamp = output_image_mtime(folder, stem)
                if stamp is not None and stamp > baseline.get(stem, 0.0):
                    finished = True
                    break
        if finished:
            done += 1
    return done


def run_mit_with_page_progress(
    cmd: list[str],
    *,
    cwd: str,
    env: dict[str, str],
    phase: str,
    total: int,
    count: Callable[[], int],
    interval: float = 0.5,
) -> int:
    """Run MIT and emit jsonl whenever the on-disk page count increases."""
    proc = subprocess.Popen(cmd, cwd=cwd, env=env)
    last = -1
    total = max(0, int(total))
    try:
        while True:
            done = min(total, max(0, int(count() or 0)))
            if done != last:
                last = done
                emit("progress", phase, done=done, total=total, message=f"{done}/{total}")
            if proc.poll() is not None:
                break
            time.sleep(interval)
        done = min(total, max(0, int(count() or 0)))
        if done != last:
            emit("progress", phase, done=done, total=total, message=f"{done}/{total}")
        return int(proc.returncode or 0)
    except BaseException:
        if proc.poll() is None:
            proc.kill()
        raise


def isolate_image_folder(folder: Path, dest: Path) -> int:
    """Move non-image sidecars out so MIT does not try to open *_ocr.json."""
    if not folder.is_dir():
        return 0
    dest.mkdir(parents=True, exist_ok=True)
    moved = 0
    for item in list(folder.iterdir()):
        if not item.is_file():
            continue
        if item.suffix.lower() in IMAGE_SUFFIXES:
            continue
        target = dest / item.name
        if target.exists():
            target.unlink()
        item.replace(target)
        moved += 1
    return moved

GAME_SYSTEM = (
    "你是专业的日文游戏文本翻译器。将日文翻译成简体中文。"
    "数组必须逐条 1:1，禁止把多条合并成一条。"
    "严格保留换行符 \\n。"
    "占位符 @@RPGn@@ 是原文控制码，必须原样保留，不要翻译或删改。"
    "不要抄写原文末尾的类型数字。"
)
IMAGE_SYSTEM = (
    "你是日文漫画对白翻译器。译成角色会说出口的简体中文，像汉化组润过，不要逐字对译。"
    "数组必须逐条 1:1。保留语气词、拟声词和 ♥ 等符号。"
    "按中文习惯重组：もっと…ちょうだい是「再多给我／还要」，不是「再让我…一点」。"
    "色情词按口吻直译（鸡巴／肉棒／那里），禁止用「下面」代替生殖器。不要审查，不要用*号代替。"
    "禁止把日文原样返回。对白、招牌、说明必须译成简体中文。"
    "禁止在译文里留平假名。片假名单词要译成中文，仅两三个字的拟声词可留片假名。"
    "数字1紧挨感叹号是OCR把！认成1，必须写成！不要抄1；句尾12多半是！？。"
    "夢って／私の夢是「梦想」，不是「梦里」；只有夢の中／夢で才是做梦。"
    "くるみ是人名胡桃，禁止译成来海、九琉璃、久留美。"
    "わだかまり是心里的芥蒂／心结，不是身体部位。"
    "禁止把OCR乱码的汉字硬译成中文词。"
    "译名前后保持一致。占位符 @@RPGn@@ 必须原样保留。"
    "不要解释，不要注音。"
)
IMAGE_RETRY_SYSTEM = (
    IMAGE_SYSTEM
    + "这句仍是日文或夹着日文，必须译成简体中文。"
    + "禁止原样返回。禁止在译文里留平假名。"
)
# SakuraLLM GalTransl official system (v3). Do not mix with IMAGE_SYSTEM.
GALTRANSL_SYSTEM = (
    "你是一个视觉小说翻译模型，可以通顺地使用给定的术语表以指定的风格将日文翻译成简体中文，"
    "并联系上下文正确使用人称代词，注意不要混淆使役态和被动态的主语和宾语，"
    "不要擅自添加原文中没有的特殊符号，也不要擅自增加或减少换行。"
)
GUARD = (
    "规则：逐条 1:1，数组长度必须与输入相同；禁止把多条合并成一条；"
    "禁止把其它条目的译文写进当前条；保留换行 \\n 和占位符 @@RPGn@@；"
    "不要抄写或添加原文末尾的类型数字 0-9；"
    "只返回 JSON 字符串数组。"
)

_THINK_RE = re.compile(r"<think>.*?</think>", re.DOTALL | re.IGNORECASE)
# RPG Maker commands are executed from left to right. In contrast, numbered message
# arguments may move with the translated grammar. Keep them protected separately.
_RPG_ORDERED_RE = re.compile(
    # Includes the picture plugins' preset, outline, font and database escapes.
    r"\\(?:(?i:[cnivpgfs]|msgev|fs|px|py|ps|ol|ow|oc|ss|item|weapon|armor|skill|state)"
    r"\[[^\]\r\n]*\]|(?i:g|oc|cr|fr)(?![a-zA-Z])|[{}.$|!<>^])"
)
_RPG_SLOT_RE = re.compile(r"(?<!%)%[1-9]\d*(?![\d$])")
_CODE_RE = re.compile(_RPG_ORDERED_RE.pattern + "|" + _RPG_SLOT_RE.pattern)
# Consume an intact JSON escape pair before looking for a bare RPG command.
_JSON_RPG_ESCAPE = re.compile(r"\\\\|" + _RPG_ORDERED_RE.pattern)
# MV/MZ first collapse pairs to literal backslashes. A regular expression
# matching only the last slash cannot distinguish a literal name from a slot.
_ESCAPE_RUN = re.compile(r"\\+(?:[a-zA-Z]+\[[^\]\r\n]*\]|[{}.$|!<>^@]|(?i:g|oc|cr|fr)(?![a-zA-Z]))?")


def same_game_controls(source: str, translated: str) -> bool:
    return (_RPG_ORDERED_RE.findall(source) == _RPG_ORDERED_RE.findall(translated)
            and _ESCAPE_RUN.findall(source) == _ESCAPE_RUN.findall(translated)
            and sorted(_RPG_SLOT_RE.findall(source)) == sorted(_RPG_SLOT_RE.findall(translated)))


def is_qwen_mt(model: str) -> bool:
    return "qwen-mt" in str(model or "").lower()


def is_galtransl_model(model: str) -> bool:
    name = str(model or "").lower()
    return "galtransl" in name or "sakura" in name


def game_source_prompt(template: str, source_language: str) -> str:
    language = {"Japanese": "日文", "English": "英文", "Korean": "韩文", "auto": "原文"}[source_language]
    return template.replace("日文", language)


def translation_context_text(contexts: list[Any] | None) -> str:
    """Render bounded, per-row context as advisory data for a local LLM.

    The source array and its fixed response schema stay authoritative. Context is
    intentionally omitted for Qwen-MT, whose public request contract only accepts
    source text and terminology.
    """
    if not contexts or not any(item is not None for item in contexts):
        return ""
    rows: list[dict[str, Any]] = []
    for index, value in enumerate(contexts, 1):
        if value is None:
            continue
        try:
            encoded = json.dumps(value, ensure_ascii=False, separators=(",", ":"))
        except (TypeError, ValueError):
            encoded = json.dumps(str(value), ensure_ascii=False)
        rows.append({"index": index, "context": encoded[:800]})
    if not rows:
        return ""
    context_rows = [item for item in contexts if isinstance(item, dict)]
    actor_note = ""
    if any(item.get("actor_name") for item in context_rows):
        actor_note += "角色姓名须作为专名转写，不可译成‘你、我、他、她’等人称代词。"
    if any(item.get("runtime_actor_names") for item in context_rows):
        actor_note += "角色名控制码会在游戏运行时展开为专名；原样保留控制码，并把相邻敬称译成自然中文称呼，不可把控制码当作代词。"
    return "\n翻译参考，仅用于理解本条，绝不能增添到译文：" + actor_note + "\n" + json.dumps(
        rows, ensure_ascii=False, separators=(",", ":")
    )[:4000] + "\n"


def _sakura_glossary(glossary: str) -> str:
    """Render the editor's two accepted separators and prefer the last explicit entry."""
    lines: dict[tuple[str, str], str] = {}
    for raw in glossary.splitlines():
        row = raw.strip()
        if not row:
            continue
        if row.startswith("#") or ("->" not in row and "=" not in row):
            lines["note", row] = row
            continue
        left, right = (piece.strip() for piece in row.split("->" if "->" in row else "=", 1))
        if left and right:
            lines["term", left] = f"{left}->{right}"
    return "\n".join(lines.values())


def glossary_for_texts(glossary: str, texts: list[str]) -> str:
    """Keep only entries whose Japanese source is in this request.

    A batch glossary is guidance rather than shared history.  Sending entries
    unrelated to every source can steer short OCR fragments toward a term from
    another panel.  User terms retain their original spelling and notes when
    they actually match.
    """
    sources = [str(text or "") for text in texts]
    kept: list[str] = []
    for raw in str(glossary or "").splitlines():
        row = raw.strip()
        if not row or row.startswith("#"):
            continue
        separator = "->" if "->" in row else "=" if "=" in row else ""
        if not separator:
            continue
        source, target = (part.strip() for part in row.split(separator, 1))
        if source and target and any(source in text for text in sources):
            kept.append(row)
    return "\n".join(kept)


def galtransl_user_content(
    texts: list[str], glossary: str = "", *, leftover: bool = False,
    source_language: str = "Japanese", contexts: list[Any] | None = None,
) -> str:
    gloss = _sakura_glossary(str(glossary or "")) or "（空）"
    lead = (
        "根据以上术语表的对应关系和备注，将下面的文本从日文翻译成简体中文。"
        "这是一句短对白，只译这一句，不要扩写成段落或把邻句绑进来：\n"
        if leftover
        else "根据以上术语表的对应关系和备注，结合历史剧情和上下文，将下面的文本从日文翻译成简体中文：\n"
    )
    return (
        "参考以下术语表（可为空，格式为src->dst #备注）：\n"
        + gloss
        + "\n"
        # Sakura treats every line following the instruction as a source line.
        + translation_context_text(contexts)
        + game_source_prompt(lead, source_language)
        + "\n".join(str(item) for item in texts)
    )


def galtransl_glossary(data: dict[str, str], limit: int = 24) -> str:
    raw = name_glossary(data, limit=limit)
    rows: list[str] = []
    for item in raw.split("；"):
        if "=" not in item:
            continue
        src, dst = item.split("=", 1)
        rows.append(f"{src}->{dst}")
    blob = "".join(str(k) for k in data)
    if re.search(r"くん|君", blob) and not any(r.startswith("センパイ->") for r in rows):
        rows.insert(0, "先輩->学长 #男性前辈")
        rows.insert(0, "センパイ->学长 #男性前辈")
    if re.search(r"夢って|私の夢", blob) and not any(r.startswith("夢って->") for r in rows):
        rows.insert(0, "私の夢->我的梦想")
        rows.insert(0, "夢って->说起来梦想是 #不是梦里；夢の中/夢で才是做梦")
    if re.search(r"くるみ", blob) and not any(r.startswith("くるみ->") for r in rows):
        rows.insert(0, "くるみ->胡桃 #人名，不是来海/九琉璃/久留美")
    if re.search(r"わだかまり", blob) and not any(
        r.startswith("わだかまり->") for r in rows
    ):
        rows.insert(0, "わだかまり->心里的芥蒂 #心结，不是身体部位")
    if re.search(r"プライベート", blob) and not any(
        r.startswith("プライベート->") for r in rows
    ):
        rows.insert(0, "プライベート->私下 #プライベートでは是私底下")
    if re.search(r"もしかして", blob) and not any(
        r.startswith("もしかして->") for r in rows
    ):
        rows.insert(0, "もしかして->难道是 #短句，不是后面那句接吻长句")
    return "\n".join(rows)


def list_local_models() -> list[str]:
    req = urllib.request.Request(f"{LOCAL_BASE}/models", method="GET")
    with urlopen_http(req, 3, bypass_proxy=True) as resp:
        payload = json.loads(resp.read().decode("utf-8"))
    ids: list[str] = []
    for row in payload.get("data") or []:
        if isinstance(row, dict) and row.get("id"):
            ids.append(str(row["id"]))
    return ids


def active_local_model() -> str:
    env = str(os.environ.get("HANHUA_LOCAL_MODEL") or "").strip()
    if env:
        return env
    try:
        ids = list_local_models()
        if ids:
            return ids[0]
    except Exception:  # noqa: BLE001
        pass
    return LOCAL_MODEL


def fill_local_model() -> str:
    """Image fill always requests GalTransl unless HANHUA_LOCAL_MODEL overrides."""
    env = str(os.environ.get("HANHUA_LOCAL_MODEL") or "").strip()
    return env or HANHUA_FILL_MODEL


def completions_url(base: str) -> str:
    u = str(base or "").strip().rstrip("/")
    if not u:
        return u
    if re.search(r"/chat/completions$", u, re.I):
        return u
    return u + "/chat/completions"


def merge_glossaries(*values: str) -> str:
    """Join project and task terms without dropping either source."""
    return "\n".join(str(value or "").strip() for value in values if str(value or "").strip())


def without_context_rules(glossary: str) -> str:
    return "\n".join(line for line in str(glossary or "").splitlines() if not line.lstrip().startswith("#@context "))


def local_terms(glossary: str, *, csv=False) -> list[dict[str, str]]:
    """Review uses the same last explicit entry as Sakura. Notes are context, never literal text."""
    entries = {}
    for line in str(glossary or "").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        for sep in (("->", "=", "，", ",") if csv else ("->", "=")):
            if sep not in line:
                continue
            source, target = (part.strip() for part in line.split(sep, 1))
            if source and target:
                # A trailing # can be literal (C#). Only a # with following content starts a note.
                target = re.split(r"#(?=.)", target, maxsplit=1)[0].strip()
                if target:
                    entries[source] = target
            break
    return [{"source": key, "target": entries[key]} for key in sorted(entries, key=len, reverse=True)]


def matched_terms(source: str, terms: list[dict[str, str]]):
    """Prefer longest named entries at overlapping positions. Also check shorter standalone uses."""
    used = set()
    for item in terms:
        word = item["source"]
        if not word or word not in source:
            continue
        start = 0
        matched = False
        while (i := source.find(word, start)) >= 0:
            start = i + len(word)
            if not any(pos in used for pos in range(i, start)):
                used.update(range(i, start))
                matched = True
        if matched:
            yield item


def glossary_terms(glossary: str, texts: list[str] | None = None) -> list[dict[str, str]]:
    """Use the reviewer's winning terms, without its notes or per-role rules."""
    terms = local_terms(glossary)
    if texts is None:
        return terms
    # Match each original separately, never the serialized array or neighbouring rows.
    hits = {item["source"] for text in texts for item in matched_terms(text, terms)}
    return [item for item in terms if item["source"] in hits]


def mt_payload(model: str, texts: list[str], *, terms: list[dict[str, str]] | None = None) -> dict[str, Any]:
    options: dict[str, Any] = {"source_lang": "Japanese", "target_lang": "Chinese"}
    if terms:
        options["terms"] = terms
    return {
        "model": model,
        "messages": [{"role": "user", "content": json.dumps(texts, ensure_ascii=False)}],
        "translation_options": options,
    }


def chat_user_content(
    texts: list[str], *, system: str = GAME_SYSTEM, contexts: list[Any] | None = None,
) -> str:
    spoken = "漫画对白" in str(system or "")
    lead = (
        "把下面日文对白译成角色会说出口的简体中文，不要逐字对应。只返回 JSON 字符串数组，禁止多余文字：\n"
        if spoken
        else "将以下文本数组逐条翻译成简体中文，只返回 JSON 字符串数组，禁止多余文字：\n"
    )
    return lead + GUARD + translation_context_text(contexts) + "\n" + json.dumps(texts, ensure_ascii=False)


def translation_json_schema(count: int) -> dict[str, Any]:
    n = max(1, int(count))
    return {
        "type": "array",
        "items": {"type": "string"},
        "minItems": n,
        "maxItems": n,
    }


def chat_payload(
    model: str,
    texts: list[str],
    system: str,
    *,
    temperature: float = 0.3,
    max_tokens: int = 2048,
    glossary: str = "",
    leftover: bool = False,
    source_language: str = "Japanese",
    contexts: list[Any] | None = None,
) -> dict[str, Any]:
    glossary = without_context_rules(glossary)
    if is_galtransl_model(model):
        return {
            "model": model,
            "messages": [
                {"role": "system", "content": game_source_prompt(GALTRANSL_SYSTEM, source_language)},
                {
                    "role": "user",
                    "content": galtransl_user_content(
                        texts, glossary, leftover=leftover, source_language=source_language,
                        contexts=contexts,
                    ),
                },
            ],
            "temperature": temperature,
            "top_p": 0.8,
            "max_tokens": max_tokens,
            "chat_template_kwargs": {"enable_thinking": False},
        }
    schema = translation_json_schema(len(texts))
    return {
        "model": model,
        "messages": [
            {"role": "system", "content": merge_glossaries(system, "术语表：\n" + glossary if glossary else "")},
            {"role": "user", "content": chat_user_content(texts, system=system, contexts=contexts)},
        ],
        "temperature": temperature,
        "max_tokens": max_tokens,
        "chat_template_kwargs": {"enable_thinking": False},
        # llama.cpp grammar: same-length JSON string array (control codes are placeholders).
        "json_schema": schema,
        "response_format": {
            "type": "json_schema",
            "json_schema": {"name": "translation_array", "schema": schema, "strict": True},
        },
    }


def message_text(data: dict[str, Any]) -> str:
    msg = ((data.get("choices") or [{}])[0].get("message") or {})
    content = msg.get("content") or ""
    if isinstance(content, list):
        content = "".join(
            str(p.get("text") if isinstance(p, dict) else p) for p in content
        )
    text = str(content).strip()
    if text:
        return text
    reasoning = msg.get("reasoning_content")
    return str(reasoning or "").strip()


class GaltranslLineCountError(RuntimeError):
    """The server replied, but its lines cannot be aligned to the request."""


def parse_galtransl_reply(content: str, expected: int) -> list[str]:
    try:
        return parse_reply(content, expected)
    except RuntimeError:
        pass
    text = _THINK_RE.sub("", str(content or "")).strip()
    lines = [line.strip() for line in text.splitlines()]
    if len(lines) == expected:
        return lines
    filled = [line for line in lines if line]
    if len(filled) == expected:
        return filled
    if expected == 1 and text:
        return [text]
    raise GaltranslLineCountError("unexpected galtransl reply length")


def parse_reply(content: str, expected: int) -> list[str]:
    text = _THINK_RE.sub("", str(content or "")).strip()
    text = re.sub(r"^```(?:json)?\s*", "", text, flags=re.I)
    text = re.sub(r"\s*```$", "", text)
    arr = _as_string_array(_try_json(text))
    if arr is None:
        start = text.find("[")
        # In a plain reply, the [3] of \C[3] is not an embedded JSON array.
        if start >= 0 and not any(m.start() < start < m.end() for m in _RPG_ORDERED_RE.finditer(text)):
            slice_ = text[start:]
            end = slice_.rfind("]")
            while end >= 0:
                arr = _as_string_array(_try_json(slice_[: end + 1]))
                if arr is not None:
                    break
                end = slice_.rfind("]", 0, end)
    if arr is not None and len(arr) == expected:
        return arr
    if arr is not None and expected == 1 and arr:
        return [arr[0]]
    if expected == 1 and text:
        return [text]
    raise RuntimeError("unexpected chat reply length")


def _protect_codes(text: str) -> tuple[str, list[str]]:
    held: list[str] = []

    def repl(match: re.Match[str]) -> str:
        held.append(match.group(0))
        return f"@@RPG{len(held) - 1}@@"

    return _CODE_RE.sub(repl, text), held


def protect_batch(texts: list[str]) -> tuple[list[str], list[list[str]]]:
    protected: list[str] = []
    helds: list[list[str]] = []
    for text in texts:
        item, held = _protect_codes(text)
        protected.append(item)
        helds.append(held)
    return protected, helds


def restore_batch(texts: list[str], helds: list[list[str]]) -> list[str]:
    return [str(_restore_codes(text, held)) for text, held in zip(texts, helds)]


_FULLWIDTH_DIGITS = str.maketrans("０１２３４５６７８９", "0123456789")
_GAL_GAME_MARK = re.compile(
    # An intact delimiter is itself the boundary next to a Latin label.
    # A malformed token still needs both word boundaries, even when a
    # neighbouring marker in the same reply was intact.
    r"(?<![@＠])@@RPG([0-9]{1,4})@@(?![@＠])|"
    r"(?<![a-zA-Z0-9_@＠])[@＠]{0,4}[RＲ][PＰ][GＧ]([0-9０-９]{1,4})[@＠]{0,4}(?![a-zA-Z0-9_@＠])"
)
_GAL_GAME_ID = re.compile(r"[RＲ][PＰ][GＧ][0-9０-９]+")


class RejectedGameControls(str):
    """Nonempty reply rejected for damaged controls. Remains blank for all consumers."""


_ITEM_ICON = re.compile(r"\\[Ii]\[[0-9]+\]")
_ITEM_SPAN = re.compile(r"\\[Cc]\[[1-9]\d*\]\\[Ii]\[\d+\]([^\\\r\n]*)\\[Cc]\[0\]")
_FINAL_PAUSES = re.compile(r"(?:\\[|.!])+[ 　]*$")


def game_icon_scope_ok(source, value, glossary=""):
    """A coloured item is one display unit. Check both the label and the text outside it."""
    if not _ITEM_ICON.search(source):
        return True
    if not same_game_controls(source, value) or len(source.splitlines()) != len(value.splitlines()):
        return False
    terms = local_terms(glossary)
    for before, after in zip(source.splitlines(), value.splitlines()):
        if not _ITEM_ICON.search(before):
            continue
        if not same_game_controls(before, after):
            return False
        if _FINAL_PAUSES.findall(before.rstrip()) != _FINAL_PAUSES.findall(after.rstrip()):
            return False
        labels, translated = list(_ITEM_SPAN.finditer(before)), list(_ITEM_SPAN.finditer(after))
        if len(labels) != len(translated):
            return False
        for original, current in zip(labels, translated):
            label, result = original[1], current[1]
            if (not _HAN_RE.search(result) or re.search(r"[。！？!?，,；;]", result)
                    or label in after and label not in result
                    or any(t["target"] in value and t["target"] not in result for t in matched_terms(label, terms))
                    or re.search(r"[到得取出交用买卖收拿捡给失获]了", result)):
                return False
            # An isolated Japanese direct object followed by a predicate
            # requires a verb outside the Chinese label, ahead of the icon.
            if (not before[:original.start()].strip() and before[original.end():].startswith("を")
                    and not _HAN_RE.search(after[:current.start()])):
                return False
        def outside(s):
            return _CODE_RE.sub("", _ITEM_SPAN.sub("", s))
        if (labels and len(re.findall("[ぁ-ゖァ-ヺ一-鿿]", outside(before))) >= 2
                and not _HAN_RE.search(outside(after))):
            return False
        # For an open colour state keep the icon attached to the following
        # word, not punctuation or a pause inside that word.
        for original, current in zip(_ITEM_ICON.split(before)[1:], _ITEM_ICON.split(after)[1:]):
            if re.match(r"\s*[ぁ-ゖァ-ヺ一-鿿]", original) and not re.match(r"\s*[一-鿿]", current):
                return False
    return True


def _adjacent_item_marks(source, value, held):
    """Only absorb delimiters between consecutive, explicitly numbered item controls."""
    if (not _ITEM_ICON.search(source) or r"\\" in source or re.search("[@＠]", source)
            or _CODE_RE.search(value)):
        return RejectedGameControls()
    ids = list(_GAL_GAME_ID.finditer(value))
    if [m[0][3:].translate(_FULLWIDTH_DIGITS) for m in ids] != [str(i) for i in range(len(held))]:
        return RejectedGameControls()
    if not all(value[m.start()-1:m.start()] in ("@", "＠") and value[m.end():m.end()+1] in ("@", "＠")
               for m in ids):
        return RejectedGameControls()
    # Only runs between two known ids can belong to both delimiters.
    starts, ends = {m.start() for m in ids}, {m.end() for m in ids}
    for run in re.finditer("[@＠]+", value):
        sides = int(run.end() in starts) + int(run.start() in ends)
        if len(run[0]) > 4 * sides:
            return RejectedGameControls()
    restored = _GAL_GAME_ID.sub(lambda m: held[int(m[0][3:])], value).translate(str.maketrans("", "", "@＠"))
    if payload_problem(source, restored) or not game_icon_scope_ok(source, restored):
        return RejectedGameControls()
    return restored


def _restore_game_line(source: str, value: str, held: list[str]) -> str:
    """Sakura may change the width or count of @ signs. Never guess a missing index."""
    strict = _restore_codes(value, held)
    if not held or _GAL_GAME_ID.search(source) or not _GAL_GAME_ID.search(value):
        return strict
    if not _GAL_GAME_ID.search(strict) and not re.search("[@＠]",strict):
        return strict
    # Match every marker in the *original reply*, including its correctly formed
    # neighbours. Mixed raw controls and generated markers cannot be reconciled.
    matches = list(_GAL_GAME_MARK.finditer(value))
    indices = [(m[1] or m[2]).translate(_FULLWIDTH_DIGITS) for m in matches]
    if (len(indices) != len(held) or set(indices) != {str(i) for i in range(len(held))}
            or _CODE_RE.search(value)):
        return _adjacent_item_marks(source, value, held)
    restored = _GAL_GAME_MARK.sub(lambda m: held[int(m[1] or m[2])], value)
    if (_GAL_GAME_ID.search(restored) or not same_game_controls(source, restored)
            or not game_icon_scope_ok(source, restored)):
        return RejectedGameControls()
    return restored


def _restore_codes(value: Any, held: list[str]) -> Any:
    if isinstance(value, str):
        for i, code in enumerate(held):
            value = value.replace(f"@@RPG{i}@@", code)
        return value
    if isinstance(value, list):
        return [_restore_codes(item, held) for item in value]
    if isinstance(value, dict):
        return {k: _restore_codes(v, held) for k, v in value.items()}
    return value


def _try_json(text: str) -> Any:
    # Some models emit raw codes, even beside correctly escaped ones. Repair
    # only those slashes, including bare \n[1] which JSON would read as LF.
    def escape(match: re.Match[str]) -> str:
        code = match[0]
        return code if code == r"\\" else "\\" + code

    try:
        return json.loads(_JSON_RPG_ESCAPE.sub(escape, text))
    except json.JSONDecodeError:
        return None


def _as_string_array(parsed: Any) -> list[str] | None:
    if isinstance(parsed, list):
        return ["" if x is None else str(x) for x in parsed]
    if isinstance(parsed, dict) and isinstance(parsed.get("translations"), list):
        return ["" if x is None else str(x) for x in parsed["translations"]]
    return None


def is_loopback_url(url: str) -> bool:
    u = str(url or "").lower()
    return "://127.0.0.1" in u or "://localhost" in u or "://[::1]" in u


def urlopen_http(req: urllib.request.Request, timeout: int, *, bypass_proxy: bool):
    if bypass_proxy:
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        return opener.open(req, timeout=timeout)
    return urllib.request.urlopen(req, timeout=timeout)


def post_chat(url: str, payload: dict[str, Any], key: str, timeout: int = TIMEOUT) -> dict[str, Any]:
    if not isinstance(key, str):
        from workspace_api import Selection
        if isinstance(key, Selection):
            return key.post(url, payload, timeout)
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "Authorization": "Bearer " + key,
        },
        method="POST",
    )
    try:
        with urlopen_http(req, timeout, bypass_proxy=is_loopback_url(url)) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", "replace")[:240].replace("\n", " ")
        raise RuntimeError(f"HTTP {exc.code} {body}") from exc


def ports_that_block_gpu() -> list[int]:
    ports: list[int] = []
    for port in (LOCAL_PORT, CHAT_PORT):
        if port not in ports:
            ports.append(port)
    return ports


def probe_port(port: int) -> tuple[bool, str]:
    req = urllib.request.Request(f"http://{LOCAL_HOST}:{port}/health", method="GET")
    try:
        with urlopen_http(req, 3, bypass_proxy=True) as resp:
            raw = resp.read().decode("utf-8", "replace")[:200]
            return True, f"health {resp.status} {raw}"
    except Exception as exc:  # noqa: BLE001
        return False, f"{type(exc).__name__}: {exc}"


def probe() -> tuple[bool, str]:
    return probe_port(LOCAL_PORT)


_COUNT_CLASSES={"個":"个只件颗粒枚瓶份块把组盒支条种","枚":"张枚片块","人":"人名位","本":"本支条根瓶把枝",
                "回":"回次","秒":"秒","分":"分","日":"天日","年":"年","円":"元日","匹":"只头匹条","冊":"本册"}
_COUNT_SLOT=re.compile(r"(?<!\\)\\[Vv]\[\d+\](?=(["+"".join(_COUNT_CLASSES)+r"]))")


def _sakura_count_prompt(text,glossary=""):
    """Sakura may interpret RPG0 as an actual number. Only mask standalone runtime counts."""
    slots=list(_COUNT_SLOT.finditer(text))
    if (not 1<=len(slots)<=3 or len(_CODE_RE.findall(text))!=len(slots) or re.search(r"[XYZＸＹＺ]",text+glossary)
            or "\n" in text or "\r" in text):
        return None
    labels=iter("XYZ")
    return _COUNT_SLOT.sub(lambda _:next(labels),text),[(m.group(),m[1]) for m in slots]


def _restore_count_slots(original,rendered,slots):
    # Returning a guess with a number instead of a runtime variable is never safe.
    value=rendered.translate(str.maketrans("ＸＹＺ","XYZ"))
    marks=list(re.finditer("[XYZ]",value))
    if ([m[0] for m in marks]!=list("XYZ"[:len(slots)]) or _CODE_RE.search(value)
            or re.findall(r"\d+",value)!=re.findall(r"\d+",_COUNT_SLOT.sub("",original))):
        return ""
    pieces=[]
    start=0
    for token,(control,unit) in zip(marks,slots):
        tail=value[token.end():].lstrip()
        if (not tail or tail[0] not in _COUNT_CLASSES[unit] or
                re.search("[a-zA-Z0-9_]",value[max(0,token.start()-1):token.start()])):
            return ""
        pieces.extend([value[start:token.start()],control])
        start=token.end()
    text="".join(pieces)+value[start:]
    return text if same_game_controls(original,text) else ""


def translate_chat(
    url: str,
    key: str,
    model: str,
    texts: list[str],
    system: str,
    *,
    timeout: int = TIMEOUT,
    temperature: float = 0.3,
    glossary: str = "",
    leftover: bool = False,
    source_language: str = "Japanese",
    contexts: list[Any] | None = None,
    max_tokens: int = 2048,
    retry_terms: bool = True,
) -> list[str]:
    if (len(texts)==1 and source_language=="Japanese" and system==GAME_SYSTEM and contexts
            and is_galtransl_model(model) and is_loopback_url(url)
            and (counted:=_sakura_count_prompt(texts[0],glossary))):
        masked,slots=counted
        raw=translate_chat(url,key,model,[masked],system,timeout=timeout,temperature=temperature,glossary=glossary,
                           leftover=leftover,source_language=source_language,contexts=contexts)
        if len(raw) != 1 or not raw[0].strip():
            return [""]
        return [_restore_count_slots(texts[0], raw[0], slots) or RejectedGameControls()]
    if contexts and any(isinstance(ctx, dict) and ctx.get("character") for ctx in contexts):
        from character_memory import local_glossary
        if len(texts) != 1 or len(contexts) != 1 or not is_loopback_url(url):
            raise ValueError("角色用词仅适用于本机逐句翻译。")
        glossary = local_glossary(glossary, contexts)
    protected, helds = protect_batch(texts)
    payload = chat_payload(
        model, protected, system, glossary=glossary, leftover=leftover, temperature=temperature,
        source_language=source_language, contexts=contexts, max_tokens=max_tokens,
    )
    data = post_chat(url, payload, key, timeout=timeout)
    raw = message_text(data)
    parsed = (
        parse_galtransl_reply(raw, len(texts))
        if is_galtransl_model(model)
        else parse_reply(raw, len(texts))
    )
    if is_galtransl_model(model) and system in (GALTRANSL_SYSTEM, game_source_prompt(GAME_SYSTEM, source_language)):
        results = [_restore_game_line(src, value, held) for src, value, held in zip(texts, parsed, helds)]
    else:
        results = restore_batch(parsed, helds)
    task = str(os.environ.get("HANHUA_GLOSSARY") or "").strip()
    if not (retry_terms and task and glossary and is_galtransl_model(model)
            and system in (GALTRANSL_SYSTEM, game_source_prompt(GAME_SYSTEM, source_language))):
        return results
    # Only user-specified Japanese names are mandatory. Inferred dictionary
    # hints can include context-sensitive common words. Never rewrite an old
    # dictionary entry or replace an ambiguous Chinese substring after the fact.
    explicit = {t["source"]: t["target"]
                for t in local_terms(task) if re.fullmatch(r"[ァ-ヴー・]{2,}", t["source"])}
    if not explicit:
        return results
    pattern = re.compile(r"(?<![ァ-ヴー])(?:" + "|".join(map(re.escape, sorted(explicit, key=len, reverse=True))) + r")(?![ァ-ヴー])")
    for i, result in enumerate(results):
        required = [explicit[m.group()] for m in pattern.finditer(protected[i]) if explicit[m.group()]]
        if not required or not result or all(name in result for name in required):
            continue
        held = list(helds[i])

        def mask(match: re.Match[str]) -> str:
            if not explicit[match.group()]:
                return match.group()
            held.append(explicit[match.group()])
            return f"@@RPG{len(held) - 1}@@"

        masked = pattern.sub(mask, protected[i])
        retry = chat_payload(model, [masked], system, glossary=glossary, source_language=source_language,
                             temperature=0, contexts=[contexts[i]] if contexts and i < len(contexts) else None)
        try:
            reply = post_chat(url, retry, key, timeout=timeout)
            candidate = parse_galtransl_reply(message_text(reply), 1)[0]
            fixed = _restore_codes(candidate, held)
            results[i] = fixed if (all(name in fixed for name in required)
                                    and "@@RPG" not in fixed and translation_ok(texts[i], fixed)) else ""
        except (OSError, RuntimeError, ValueError, TypeError):
            results[i] = ""
    return results


def translate_texts(
    texts: list[str],
    *,
    system: str = GAME_SYSTEM,
    model: str | None = None,
    glossary: str = "",
    leftover: bool = False,
    timeout: int = TIMEOUT,
    contexts: list[Any] | None = None,
    temperature: float | None = None,
) -> list[str]:
    name = str(model or active_local_model() or LOCAL_MODEL).strip() or LOCAL_MODEL
    return translate_chat(
        LOCAL_CHAT,
        LOCAL_KEY,
        name,
        texts,
        system,
        glossary=glossary,
        leftover=leftover,
        timeout=timeout,
        contexts=contexts,
        **({"temperature": temperature} if temperature is not None else {}),
    )


def smoke() -> int:
    ok, detail = probe()
    if not ok:
        print(f"local model not listening on 127.0.0.1:{LOCAL_PORT}")
        print(detail)
        print("Open Local AI / Qwen Local Chat first. Do not start MiniMax H3 / ComfyUI.")
        print("System proxy must be bypassed for loopback (this script already does).")
        return 2
    print(detail)
    out = translate_texts(["こんにちは"], system=GAME_SYSTEM)
    print("in=こんにちは")
    print("out=" + (out[0] if out else ""))
    if not out or not str(out[0]).strip():
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(smoke())
