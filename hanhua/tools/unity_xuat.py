# Reusable Unity display-layer wrap around BepInEx + XUnity.AutoTranslator.
# Official path: install XUAT, dump Addressable MonoBehaviour/TextAsset
# (UnityPy typed parse + object-bytes UTF-8), fill Text\*.txt, restart to display.
# Do not UTF-16-scan whole bundles (textures become garbage keys).
# No per-game hardcoded lines.
from __future__ import annotations

import ast
import base64
import bisect
import csv
import hashlib
import http.client
import io
import os
import json
import mmap
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import urllib.request
import uuid
import zipfile
import zlib
from dataclasses import dataclass
from pathlib import Path

import unity_l10n_tables as l10n
import unity_naninovel as naninovel

TOOLS = Path(__file__).resolve().parent
PACK = TOOLS.parent

JP_RE = re.compile(r"[\u3040-\u30ff\u4e00-\u9fff]")
HIRA_RE = re.compile(r"[\u3041-\u3096]")
KATA_RE = re.compile(r"[\u30A1-\u30FA\u30FC]")
HAN_RE = re.compile(r"[\u4e00-\u9fff]")
# TSKT and some other Japanese visual-novel frameworks encode furigana as
# `{base:reading}`.  This is display markup, not a .NET/Smart String field.
# Keep the grammar deliberately narrow: Latin `{var:format}` and ordinary
# application templates must continue through the strict format guard below.
JAPANESE_RUBY_RE = re.compile(
    r"\{(?P<base>[\u3400-\u9fff々〆ヶ]+):"
    r"(?P<reading>[\u3041-\u3096\u30a1-\u30fa\u30fc]+)\}"
)
CTRL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")
JP_RAW_U8 = re.compile(
    rb"(?:[\xe3][\x80-\xbf][\x80-\xbf]|[\xe4-\xe9][\x80-\xbf][\x80-\xbf]|[\xef][\xbc-\xbd][\x80-\xbf]){2,}"
)
# Some Unity builds misuse TextAsset for encrypted BGM blobs.  They are not
# text merely because an accidental byte run happens to decode as kana.
OPAQUE_BGM_TEXTASSET_RE = re.compile(r"^bgm_\d+$", re.IGNORECASE)
OPAQUE_BGM_TEXTASSET_MIN_BYTES = 1024 * 1024
UNITY_STREAMING_CONTAINER_EXTENSIONS = frozenset(
    {".assets", ".bundle", ".unity3d", ".assetbundle", ".ab"}
)
UNITY_STREAMING_TEXT_EXTENSIONS = frozenset(
    {".csv", ".json", ".tsv", ".txt", ".yaml", ".yml"}
)
UNITY_STREAMING_TEXT_MAX_BYTES = 8 * 1024 * 1024
STREAMING_TEXT_DOC_NAMES = frozenset(
    {"changelog", "license", "notice", "readme", "third-party-notices"}
)
STREAMING_NON_TEXT_FIELD_NAMES = frozenset(
    {"address", "asset", "assetname", "file", "filename", "guid", "hash", "id",
     "key", "path", "resource", "shader", "sprite", "texture"}
)
UNITY_CONTAINER_SIGNATURES = (b"UnityFS", b"UnityRaw", b"UnityWeb")
UNITYFS_HEADER_SCAN_BYTES = 1024
UNITYFS_XOR_READ_CHUNK_BYTES = 4 * 1024 * 1024
UNITYFS_PREFIX_XOR_BYTES = 64
MIN_UNITYPY_VERSION = (1, 25, 4)
DUMP_SKIP = (
    "shader",
    "uniform",
    "float",
    "vector",
    "texture",
    "material",
    "addressable",
    "m_script",
)
PREEXTRACT_NAME = "00_preextract.txt"
PREEXTRACT_SOURCES_NAME = "00_preextract_sources.json"
TSKT_FULL_FRAME_NAME = "02_tskt_full_frames.txt"
TSKT_FULL_FRAME_META_NAME = "02_tskt_full_frames.generated.json"
TERMS_NAME = "00_terms.txt"
VARIANT_NAME = "07_variants.txt"
UNMATCHED_NAME = "08_unmatched.txt"
TSKT_RUBY_NAME = "06_tskt_ruby.txt"
GALTRANSL_DICT_DIR = TOOLS / "vendor" / "galtransl_dict"
GPT_DICT_FILE = GALTRANSL_DICT_DIR / "GPT字典.txt"
# Official dests that fight galge H, or substring-hit オーダーメイド.
GPT_DICT_SKIP = frozenset({"責め", "膣", "メイド"})
GLOSSARY_HAYSTACK_SKIP = frozenset({TERMS_NAME, VARIANT_NAME, "00_missing_loc.txt"})
TERMS_STUB = (
    "# 本盘术语，预填时交给 GalTransl（src->dst）。\n"
    "# 只写短词/专名，不要写整句对白。下一盘另写一份。\n"
    "# 格式与词库相同：\n"
    "# 固有名词=译名\n"
)
UNMATCHED_PREFIX = "unmatched "
RUNTIME_UNMATCHED_LEDGER = "AutoTranslator.BruteForceFix.unmatched-v1.tsv"
MANAGED_STATE_NAME = ".localai-unity-managed.json"
MANAGED_SNAPSHOT_MAX_BYTES = 4 * 1024 * 1024
BEPINEX_ROOT_FILES = frozenset({
    "winhttp.dll", "doorstop_config.ini", "doorstop_version", ".doorstop_version", "changelog.txt",
})
MANAGED_ROOT_FILES = BEPINEX_ROOT_FILES | frozenset({
    "hanhua_unity.txt", ".hanhua-unity-runtime.json", "点我启动汉化版.bat",
})
ELLIPSIS_PREFIXES = ("……", "…", "⋯", "...")
TRAILING_PUNCT = ("?", "？", "!", "！")
SPRITE_TAIL_RE = re.compile(r"[\ue000-\uf8ff♡♥❤]+$")
SPRITE_TAG_RE = re.compile(r"(?:<sprite\\?=\d+>)+$", re.I)
SPRITE_TAG_ANY_RE = re.compile(r"<sprite\\?=\d+>", re.I)
_SPRITE = re.compile(r"<sprite(?=[\s\\=>])[^<>\r\n]*>|[\ue000-\uf8ff]",re.I)


def sprites_match(source: str, translated: str) -> bool:
    """Compare TMP icon identity, multiplicity and order, ignoring dictionary escapes."""
    def tokens(text):
        return [t.replace("\\=", "=") for t in _SPRITE.findall(text)]
    return tokens(source)==tokens(translated)


def safe_body(source: str, translated: str) -> bool:
    """Use the same guard for model answers, cached lines and derived keys."""
    from local_qwen import payload_problem
    return sprites_match(source,translated) and not payload_problem(source,translated)
COLOR_OPEN_RE = re.compile(r"<color=[^>]+>", re.I)
COLOR_CLOSE_RE = re.compile(r"</color>", re.I)
STRAY_COLOR_RE = re.compile(r"<color>(?!=)", re.I)
TMP_TAG_RE = re.compile(r"</?[^>]+>")
# Ruby, TMP and other brace display fields are renderer syntax.  A term can be
# visible beside one, but its reading/token contents must never be rewritten.
PROTECTED_DISPLAY_TOKEN_RE = re.compile(r"\{[^{}]*\}|<[^>]*>")
# A deliberately narrow user-term shape: a short katakana name, optionally
# ending in its written Han character (for example, アヤ子).  Hiragana words,
# generic Han terms and complete prose are not candidates.
EXPLICIT_KATAKANA_NAME_RE = re.compile(
    r"(?=.{2,12}$)(?=.*[\u30a1-\u30fa\u30fc])[\u30a1-\u30fa\u30fc\u3400-\u9fff々〆ヶ]+$"
)
KATAKANA_NAME_EDGE_RE = r"[\u30a1-\u30fa\u30fc]"
NAME_ROLE_SUFFIXES = ("さん", "君", "ちゃん", "様", "先輩", "後輩", "先生", "兄", "姉")
# JP decorative TMP fonts often have 達/屍 but not 达/尸. Only swap these pairs.
MISSING_LOC_RE = re.compile(
    r"^No translation found for ['‘'](.+)['’'] in ([A-Za-z0-9_]+)$"
)
SKIP_EXE = {
    "unitycrashhandler32.exe",
    "unitycrashhandler64.exe",
    "unitycrashhandler.exe",
    "unityplayer.exe",
}

# Shared UI only. Game names / story lines stay in that game's Text\*.txt.
UI_GLOSSARY = {
    "はい": "是",
    "いいえ": "否",
    "話す": "对话",
    "はじめる": "开始",
    "つづきから": "继续",
    "おまけ": "附录",
    "とじる": "关闭",
    "閉じる": "关闭",
    "もどる": "返回",
    "戻る": "返回",
    "設定": "设置",
    "せってい": "设置",
    "タイトルに戻る": "返回标题",
    "タイトルへ戻る": "返回标题",
    "ゲームに戻る": "返回游戏",
    "ゲームを終了する": "结束游戏",
    "終了する": "结束",
    "フルスクリーン": "全屏",
    "セーブ": "存档",
    "ロード": "读档",
    "マニュアルセーブ": "手动存档",
    "オートセーブ": "自动存档",
    "プロローグ": "序章",
    "エピローグ": "终章",
}

# Review references are deliberately separate from 00_ui. A single occurrence
# of ライセンス can also be an in-game qualification, e.g. a driver's licence.
_LICENSE_UI = {
    "ライセンス": "许可证",
    "ライセンス表記": "许可证声明",
    "ライセンス情報": "许可证信息",
}
_DOCUMENT_UI = {**_LICENSE_UI, "プライバシーポリシー": "隐私政策", "利用規約": "使用条款"}
UI_REFERENCES = {**UI_GLOSSARY, **_DOCUMENT_UI, "クイックセーブ": "快速存档", "クイックロード": "快速读档"}
_SAVE_ACTIONS = {src for src in UI_REFERENCES if src.endswith(("セーブ","ロード"))}


def ui_review_hint(source: str, visible: str) -> str:
    """Check whole UI labels against an independent reference. Never rewrite a match."""
    reference = UI_REFERENCES.get(source)
    if not reference or visible == reference or not 2 <= len(visible) <= 8:
        return ""
    if source in _SAVE_ACTIONS:
        # Accept the usual alternatives. Distinguish saving from loading and
        # a missing or reversed qualifier from a different acceptable wording.
        action = re.fullmatch(r"(手动|自动|快速|快捷)?(存档|保存|读档|读取|加载)", visible)
        if action:
            mode, verb = action.groups()
            prefix = reference[:-2]
            if ((verb in ("存档","保存")) != reference.endswith("存档")
                    or (prefix and prefix != ("快速" if mode=="快捷" else mode))):
                return reference
    elif source in _DOCUMENT_UI:
        # Only a missing meaningful part of the expected wording. Do not
        # turn a paraphrase, a permission verb or a line of dialogue into a UI key.
        gap = len(reference)-len(visible)
        if gap > 0 and any(reference[:i]+reference[i+gap:] == visible for i in range(len(visible)+1)):
            return reference
    return ""


def ui_review_reason(source: str) -> str:
    if source in _LICENSE_UI:
        return "若打开的是软件或素材的许可条款，请核对入口与页面标题。表示允许某项操作或持有资质时另按语境判断。"
    if source in _SAVE_ACTIONS:
        return "请核对实际执行的是存档还是读档，以及是否漏掉手动、自动或快速等限定。"
    return "请打开相应页面，核对入口名称是否完整表达了用途。"


# Generic galge terms for GalTransl + dest polish. Not a game's story lines.
DEFAULT_TERM_GLOSSARY = {
    "おちんちん": "肉棒",
    "おちんぽ": "肉棒",
    "ディルド君": "假阳具",
    "ディルド": "假阳具",
    "サキュバス": "魅魔",
    "お口マンコ": "嘴穴",
    "サンドバッグ": "泄欲沙袋",
    "どうしよっか": "做什么好呢",
    "はむあみゅ": "唔呣唔",
    "はむはみゅ": "唔呣唔呣",
    "はむはむ": "唔呣唔呣",
    "はむ": "唔呣",
    "ビクビク": "一抽一抽",
    "ビクンビクン": "一抽一抽",
    "ヒクヒク": "一抽一抽",
    "ドクドク": "一股股",
    "どくどく": "一股股",
    "れろれろ": "舔舔",
    "はいはい": "好啦好啦",
    "オカズ": "配菜",
    "これこれ": "对对",
    "ストローク": "套弄",
    "生挿入": "无套插入",
    "デカブラ": "大号胸罩",
    "オナホ": "飞机杯",
    "我慢汁": "前液",
    "おっぱい": "奶子",
    "タマタマ": "蛋蛋",
    "キンタマ": "蛋蛋",
    "ヒクつく": "抽动",
}

# GalTransl often uses these dests for the JP term. Longest slip first.
TERM_DEST_SLIPS: dict[str, tuple[str, ...]] = {
    "教習": ("驾驶课程", "驾校", "驾驶", "讲习", "培训"),
    "お口マンコ": ("嘴巴小穴",),
    "はいはい": ("好好好",),
    "オカズ": ("助兴品", "助兴剂", "助兴对象"),
    "これこれ": ("这个这个",),
    "生挿入": ("中途插入", "生插入", "生插"),
    "デカブラ": (
        "巨大鸡巴",
        "大鸡鸡",
        "大奶罩",
        "大奶炮",
        "大奶子",
        "大胸脯",
        "大屁股",
        "大炮",
        "大屌",
        "巨乳",
        "大奶",
    ),
    "ディルド": (
        "假鸡君",
        "假鸡炮",
        "假鸡巴",
        "假鸡儿",
        "假鸡鸡",
        "假屌",
        "自慰棒",
        "假鸡",
    ),
    "サキュバス": ("梦魔",),
    "オナホ": ("自慰器",),
    "我慢汁": ("先走液", "忍耐汁"),
    "おっぱい": ("胸部",),
    "タマタマ": ("睾丸",),
    "キンタマ": ("睾丸",),
}

# (src needles, bad dest, good dest). Only rewrite when src actually has the JP.
COMMON_DEST_FIXES: tuple[tuple[tuple[str, ...], str, str], ...] = (
    (("おちんちん", "おちんぽ"), "小鸡鸡", "肉棒"),
    (("おちんちん", "おちんぽ"), "小弟弟", "肉棒"),
    (("おちんちん", "おちんぽ"), "鸡鸡", "肉棒"),
    (("ディルド",), "假鸡炮", "假阳具"),
    (("ディルド",), "假鸡巴", "假阳具"),
    (("ディルド",), "假鸡儿", "假阳具"),
    (("ディルド",), "假屌", "假阳具"),
    (("ディルド",), "假鸡鸡", "假阳具"),
    (("まんこ穴",), "穴口", "小穴"),
    (("サンドバッグ",), "沙包", "泄欲沙袋"),
    (("相棒",), "搭档假阳具", "老搭档假阳具"),
    (("途中脱落",), "中途脱队", "中途撑不住"),
    (("カリ高",), "这么大的龟头", "冠沟这么高"),
    (("二人",), "两个人", "两人"),
    (("どくどく", "ドクドク"), "咕嘟咕嘟", "一股股"),
    (("はむあみゅ",), "哈呣啊咪呜", "唔呣唔"),
    (("はむあみゅ",), "哈呣啊咪啾", "唔呣唔"),
    (("はむあみゅ",), "哈唔啊唔", "唔呣唔"),
    (("はむはみゅ",), "哈呣哈咪啾", "唔呣唔呣"),
    (("はむはみゅ",), "哈呣哈咪", "唔呣唔呣"),
    (("はむはみゅ",), "哈唔哈唔", "唔呣唔呣"),
    (("はむはむ",), "哈呣哈呣", "唔呣唔呣"),
    (("あむあみゅ",), "啊唔啊咪唔", "唔呣唔"),
    (("あむあみゅ",), "啊呣啊咪", "唔呣唔"),
    (("あむあみゅ",), "啊唔啊唔", "唔呣唔"),
    (("あむはみゅ",), "啊唔哈咪", "唔呣唔"),
    (("あむはみゅ",), "啊唔哈唔", "唔呣唔"),
    (("あむはむ",), "啊呣哈呣", "唔呣唔呣"),
    (("あむあみゅ", "あむ"), "啊唔", "唔"),
    (("はむ", "はぁむ", "は〜む", "はーむ", "はみゅ"), "哈呣", "唔呣"),
    (("はむ", "はぁむ", "は〜む", "はーむ", "はみゅ"), "哈唔", "唔呣"),
    (("ビクビク", "ビクンビクン", "ビクッビクッ", "ヒクヒク", "ヒクつ"), "一颤一颤", "一抽一抽"),
    (("ビク",), "一跳一跳", "一抽一抽"),
    (("脈動", "脈打"), "脉动着", "跳动着"),
    (("脈動", "脈打"), "脉动", "跳动"),
    (("ちろちろ",), "舔得滋噜滋噜的", "舔个不停"),
    (("れろ",), "滋噜滋噜", "舔舔"),
    (("れろ",), "滋噜噜", "舔舔"),
    (("れろ",), "滋噜", "舔"),
    (("れろ",), "咧咯咧咯", "舔舔"),
    (("れろ",), "咧咯", "舔"),
    (("ぞりゅ", "ずりゅ"), "滋噜噜", "啾噜噜"),
    (("ぞりゅ", "ずりゅ"), "滋噜", "啾噜"),
    (("れぇ",), "滋噜噜噜", "嗯——"),
    (("れぇ",), "舔～～～", "嗯——"),
    (("れぇ",), "舔～～", "嗯——"),
    (("れぇ",), "来……舔舔……请吧", "来……嗯——……请吧"),
    (("ストローク",), "抽插", "套弄"),
    (("貴方",), "您", "你"),
    (("フェラされる",), "被她口交", "被口交"),
    (("糸",), "丝线", "丝"),
    (("好きにしていい",), "随你处置", "随便用"),
    (("舌",), "这根沾满了唾液的舌头", "这条沾满了唾液的舌头"),
    (("舌",), "这根舌头", "这条舌头"),
    (("作り始め",), "制造起", "酝酿"),
    (("かける用の精子",), "精子", "精液"),
    (("捻り上げ",), "拧转蛋蛋", "往上挤蛋蛋"),
    (("ぶっかけ",), "把精液射出来", "把精液射在身上"),
    (("セックスできる",), "继续做爱", "做爱"),
    (("入れたい", "イれたい"), "想射在", "想放进"),
    (("公開", "開示"), "公開", "公开"),
    (("デカブラ",), "这根", "这件"),
    (("デカブラ",), "那根", "那件"),
    (("怖くない",), "没什么可怕的", "没什么好怕的"),
    (("大丈夫",), "不用担心啦", "放心啦"),
    (("ヒクつ", "ヒクヒク"), "颤抖起来", "抽动起来"),
    (("ヒクつ", "ヒクヒク"), "颤抖", "抽动"),
    (("足が擦れる",), "摩擦着腿", "摩擦着双腿"),
    (("糸",), "牵出一条丝", "拉出一条丝"),
)

MISSING_LOC_NOTE = (
    "# Unity missing-table English is handled per-game in 00_gamecommon.txt.\n"
)

IL2CPP_BEPINEX = "BepInEx-IL2CPP-be785.zip"
IL2CPP_BEPINEX_X64 = "BepInEx-Unity.IL2CPP-win-x64-6.0.0-be.785+6abdba4.zip"
IL2CPP_BEPINEX_X86 = "BepInEx-Unity.IL2CPP-win-x86-6.0.0-be.785+6abdba4.zip"
IL2CPP_XUAT = "XUnity.AutoTranslator-BepInEx-IL2CPP-5.6.2.zip"
MONO_BEPINEX = "BepInEx_win_x64_5.4.23.2.zip"
MONO_BEPINEX_X86 = "BepInEx_win_x86_5.4.23.2.zip"
MONO_XUAT = "XUnity.AutoTranslator-BepInEx-5.6.2.zip"
XUAT_PLUGIN_DIR = "BepInEx/plugins/XUnity.AutoTranslator"
XUAT_ENTRIES = {
    "mono": ("XUnity.AutoTranslator.Plugin.BepInEx.dll",),
    "il2cpp": ("XUnity.AutoTranslator.Plugin.BepInEx-IL2CPP.dll", "XUnity.AutoTranslator.Plugin.IL2CPP.dll"),
}
BEPINEX_CORE = {"mono": "BepInEx/core/BepInEx.dll", "il2cpp": "BepInEx/core/BepInEx.Unity.IL2CPP.dll"}
# Kept out of this repository: this is an optional, upstream-hosted TMP SDF
# package. The installer fetches it from the publisher only for the old Unity
# formats it contains, then copies just the matching asset bundle into a game.
TMP_FONT_BUNDLE_ARCHIVE = "TMP_Font_AssetBundles-v5.4.4.zip"
TMP_FONT_BUNDLE_URL = (
    "https://github.com/bbepis/XUnity.AutoTranslator/releases/download/"
    "v5.4.4/TMP_Font_AssetBundles.zip"
)
TMP_FONT_BUNDLES = {2018: "arialuni_sdf_u2018", 2019: "arialuni_sdf_u2019"}
TMP_FONT_CONFIG_DIR = r"BepInEx\config"
TMP_FONT_DEFAULT = "Microsoft YaHei"
# XUnity's UGUI override uses Unity's dynamic OS-font API, unlike old TMP
# which requires a compatible SDF asset bundle.  Keep this distinct from the
# TMP fallback setting so a missing TMP bundle cannot leave legacy UI.Text
# controls displaying tofu.
UGUI_FONT_DEFAULT = "Microsoft YaHei"
# Official upstream assets. Local vendor wins; download only when missing.
# IL2CPP requires an executable-matched BepInEx BE 785 package.
PLUGIN_DOWNLOADS = {
    MONO_BEPINEX: (
        "https://github.com/BepInEx/BepInEx/releases/download/"
        "v5.4.23.2/BepInEx_win_x64_5.4.23.2.zip"
    ),
    MONO_BEPINEX_X86: (
        "https://github.com/BepInEx/BepInEx/releases/download/"
        "v5.4.23.2/BepInEx_win_x86_5.4.23.2.zip"
    ),
    MONO_XUAT: (
        "https://github.com/bbepis/XUnity.AutoTranslator/releases/download/"
        "v5.6.2/XUnity.AutoTranslator-BepInEx-5.6.2.zip"
    ),
    IL2CPP_XUAT: (
        "https://github.com/bbepis/XUnity.AutoTranslator/releases/download/"
        "v5.6.2/XUnity.AutoTranslator-BepInEx-IL2CPP-5.6.2.zip"
    ),
    IL2CPP_BEPINEX_X64: (
        "https://builds.bepinex.dev/projects/bepinex_be/785/"
        "BepInEx-Unity.IL2CPP-win-x64-6.0.0-be.785%2B6abdba4.zip"
    ),
    IL2CPP_BEPINEX_X86: (
        "https://builds.bepinex.dev/projects/bepinex_be/785/"
        "BepInEx-Unity.IL2CPP-win-x86-6.0.0-be.785%2B6abdba4.zip"
    ),
    "BepInEx-Unity.IL2CPP-win-x64-6.0.0-pre.2.zip": (
        "https://github.com/BepInEx/BepInEx/releases/download/"
        "v6.0.0-pre.2/BepInEx-Unity.IL2CPP-win-x64-6.0.0-pre.2.zip"
    ),
    "BepInEx-Unity.IL2CPP-win-x86-6.0.0-pre.2.zip": (
        "https://github.com/BepInEx/BepInEx/releases/download/"
        "v6.0.0-pre.2/BepInEx-Unity.IL2CPP-win-x86-6.0.0-pre.2.zip"
    ),
}
NAME_HONORIFIC_RE = re.compile(
    r"([\u4e00-\u9fff\u30A1-\u30FA]{2,6})(?:さん|ちゃん|くん|さま)"
)

HARMONY_UNSUPPORTED = (
    "Harmony is not supported in this runtime and no alternate MonoMod hook"
)
XUAT_LOADING = "Loading [XUnity Auto Translator"
BRUTEFORCE_LOADING = "Loading [AutoTranslator.IL2CPP.BruteForceFix"
SET_TEXT_HOOK_FAIL = "Cannot hook 'TMPro.TMP_Text.set_text'"
HARMONY_FLOOD_MIN = 5
BRUTEFORCE_DLL = "AutoTranslator.IL2CPP.BruteForceFix.dll"
IL2CPP_METADATA_UNSUPPORTED_RE = re.compile(
    r"Unsupported metadata version found!\s*We support\s*"
    r"(?P<minimum>\d+)\s*-\s*(?P<maximum>\d+),\s*got\s*(?P<actual>\d+)",
    re.IGNORECASE,
)
UNITY_RUNTIME_VERSION_RE = re.compile(
    r"(?:Running under Unity|into Unity)\s*\[?(?P<version>[^\]\r\n]+)\]?",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class HookReport:
    exists: bool
    xuat_loaded: bool
    bruteforce_loaded: bool
    harmony_unsupported: int
    set_text_hook_failed: bool
    ok: bool
    code: str
    message: str


def bepinex_log_path(root: Path) -> Path:
    return root / "BepInEx" / "LogOutput.log"


def runtime_unmatched_ledger_path(root: Path) -> Path:
    """Persistent exact runtime misses, independent of BepInEx's rotating log."""
    return root / "BepInEx" / "config" / RUNTIME_UNMATCHED_LEDGER


def runtime_source_allowed(source: str, *, origin: str = "") -> bool:
    if is_kana_chart(source):
        return False
    return unmatched_has_kana(source) or (
        origin == "custom-endpoint" and bool(HAN_RE.search(source))
    )


def record_runtime_unmatched(root: Path, source: str, origin: str = "custom-endpoint") -> None:
    """Durably retain an endpoint request when its model cannot answer yet."""
    if not source or not runtime_source_allowed(source, origin=origin):
        return
    path = runtime_unmatched_ledger_path(root)
    path.parent.mkdir(parents=True, exist_ok=True)
    existing = set(read_runtime_unmatched_ledger(root))
    if source in existing:
        return
    row = "u2\t" + base64.b64encode(source.encode("utf-8")).decode("ascii")
    row += "\t" + base64.b64encode(origin.encode("utf-8")).decode("ascii") + "\n"
    with path.open("a", encoding="utf-8", newline="") as stream:
        stream.write(row)


def record_runtime_translation(root: Path, source: str, translation: str) -> str | None:
    """Persist one endpoint answer using the same exact-key table as catch-up."""
    if is_kana_chart(source):
        return None
    folder = text_dir(root)
    known = load_all_maps(folder).get(source, "")
    if known and not is_identity(source, known) and not HIRA_RE.search(known):
        return known if safe_body(source,known) else None
    text = polish_filled_dest(
        source,
        str(translation or "").strip(),
        terms=load_term_dests(folder),
        explicit_name_terms=parse_xuat(folder / TERMS_NAME),
    )
    if not text or HIRA_RE.search(text) or not safe_body(source,text):
        return None
    if text == source and (HIRA_RE.search(source) or KATA_RE.search(source)):
        return None
    ruby_source = source in tskt_ruby_source_keys(folder)
    if "{" in source or "}" in source or "{" in text or "}" in text:
        if not format_compatible_for_translation(
            source, text, allow_japanese_ruby=ruby_source
        ):
            return None
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / UNMATCHED_NAME
    mapping = parse_xuat(path) if path.is_file() else {}
    mapping[source] = text
    add_japanese_ruby_visible_alias(
        mapping, list(mapping), source, text, allow_japanese_ruby=ruby_source
    )
    write_xuat(path, mapping)
    expand_variant_keys(folder)
    return text


def runtime_known_translation(root: Path, source: str) -> str | None:
    if is_kana_chart(source):
        return None
    value = load_all_maps(text_dir(root)).get(source, "")
    if value and not is_identity(source, value) and not HIRA_RE.search(value) and safe_body(source,value):
        return value
    return None


@dataclass(frozen=True)
class RuntimeUnmatchedLedgerRecord:
    source: str
    origin: str = ""


def parse_runtime_unmatched_ledger_records(text: str) -> list[RuntimeUnmatchedLedgerRecord]:
    """Read v1/v2 plugin records without losing source text or optional origin."""
    found: list[RuntimeUnmatchedLedgerRecord] = []
    seen: set[str] = set()
    for line in text.splitlines():
        fields = line.split("\t")
        if len(fields) < 2 or fields[0] not in {"u1", "u2"}:
            continue
        try:
            src = base64.b64decode(fields[1].encode("ascii"), validate=True).decode("utf-8")
            origin = (
                base64.b64decode(fields[2].encode("ascii"), validate=True).decode("utf-8")
                if fields[0] == "u2" and len(fields) == 3
                else ""
            )
        except (UnicodeDecodeError, ValueError):
            continue
        if not src or src in seen or not runtime_source_allowed(src, origin=origin):
            continue
        seen.add(src)
        found.append(RuntimeUnmatchedLedgerRecord(src, origin))
    return found


def parse_runtime_unmatched_ledger(text: str) -> list[str]:
    """Compatibility view for importers that only need original text."""
    return [record.source for record in parse_runtime_unmatched_ledger_records(text)]


def read_runtime_unmatched_ledger_records(root: Path) -> list[RuntimeUnmatchedLedgerRecord]:
    path = runtime_unmatched_ledger_path(root)
    if not path.is_file():
        return []
    return parse_runtime_unmatched_ledger_records(
        path.read_text(encoding="utf-8-sig", errors="replace")
    )


def read_runtime_unmatched_ledger(root: Path) -> list[str]:
    return [record.source for record in read_runtime_unmatched_ledger_records(root)]


def diagnose_hooks(root: Path, text: str | None = None) -> HookReport:
    """Read an existing BepInEx log. No log is not a failure (game never launched)."""
    path = bepinex_log_path(root)
    if text is None:
        if not path.is_file():
            return HookReport(
                exists=False,
                xuat_loaded=False,
                bruteforce_loaded=False,
                harmony_unsupported=0,
                set_text_hook_failed=False,
                ok=True,
                code="no_log",
                message="",
            )
        text = path.read_text(encoding="utf-8", errors="replace")
    harmony_n = text.count(HARMONY_UNSUPPORTED)
    xuat_loaded = XUAT_LOADING in text
    bruteforce_loaded = BRUTEFORCE_LOADING in text
    set_text_failed = SET_TEXT_HOOK_FAIL in text
    dll = root / "BepInEx" / "plugins" / BRUTEFORCE_DLL
    backend = detect_backend(root)
    metadata_failure = IL2CPP_METADATA_UNSUPPORTED_RE.search(text)

    if metadata_failure:
        runtime = UNITY_RUNTIME_VERSION_RE.search(text)
        game_version = runtime.group("version").strip() if runtime else "未从日志识别到"
        return HookReport(
            exists=True,
            xuat_loaded=xuat_loaded,
            bruteforce_loaded=bruteforce_loaded,
            harmony_unsupported=harmony_n,
            set_text_hook_failed=set_text_failed,
            ok=False,
            code="il2cpp_metadata_unsupported",
            message=(
                "当前 IL2CPP 运行时不支持这款游戏的元数据版本 "
                f"{metadata_failure.group('actual')}（游戏 Unity {game_version}，"
                f"当前包最高支持 {metadata_failure.group('maximum')}）。"
                "这不是安装错误；已抽出的离线词库仍可继续填充和保存。"
                "请等待或选用支持该元数据版本的完整 BepInEx 运行时包后，再进游戏验证。"
            ),
        )

    if not xuat_loaded:
        return HookReport(
            exists=True,
            xuat_loaded=False,
            bruteforce_loaded=bruteforce_loaded,
            harmony_unsupported=harmony_n,
            set_text_hook_failed=set_text_failed,
            ok=False,
            code="xuat_missing",
            message=(
                "BepInEx 日志里没有 XUnity Auto Translator。"
                "用点我启动汉化版.bat 启动，不要直接开 exe。"
            ),
        )
    if harmony_n >= HARMONY_FLOOD_MIN or set_text_failed:
        return HookReport(
            exists=True,
            xuat_loaded=True,
            bruteforce_loaded=bruteforce_loaded,
            harmony_unsupported=harmony_n,
            set_text_hook_failed=set_text_failed,
            ok=False,
            code="harmony_flood",
            message=(
                "XUAT 文本钩全挂（Harmony is not supported）。"
                "IL2CPP 不要开 ForceMonoModHooks。"
                "词库再满也不上屏。完全退出后用点我启动汉化版.bat 再开，"
                "确认 LogOutput 不再出现该警告。"
            ),
        )
    if backend == "il2cpp" and dll.is_file() and not bruteforce_loaded:
        return HookReport(
            exists=True,
            xuat_loaded=True,
            bruteforce_loaded=False,
            harmony_unsupported=harmony_n,
            set_text_hook_failed=set_text_failed,
            ok=False,
            code="bruteforce_missing",
            message=(
                "XUAT 已加载但 BruteForceFix 没加载。"
                "IL2CPP 的 SetCharArray 对白不会上中文。"
                "依赖不要钉 XUAT 版本号。完全退出再开，"
                "确认 LogOutput 有 Loading [AutoTranslator.IL2CPP.BruteForceFix。"
            ),
        )
    return HookReport(
        exists=True,
        xuat_loaded=True,
        bruteforce_loaded=bruteforce_loaded,
        harmony_unsupported=harmony_n,
        set_text_hook_failed=set_text_failed,
        ok=True,
        code="ok",
        message="",
    )


def log(msg: str) -> None:
    print(msg, flush=True)


def vendor_dirs() -> list[Path]:
    """Only read assets here. The selected work pack is never an import path."""
    vendor = os.environ.get("HANHUA_UNITY_VENDOR", "").strip()
    pack = os.environ.get("HANHUA_PACK_ROOT", "").strip()
    dirs = []
    if vendor:
        dirs.append(Path(vendor))
    if pack:
        dirs.append(Path(pack) / "tools" / "vendor" / "unity")
    dirs.append(TOOLS / "vendor" / "unity")
    return list(dict.fromkeys(dirs))


def find_zip(name: str) -> Path | None:
    names = [name]
    if name in {IL2CPP_BEPINEX_X64, IL2CPP_BEPINEX_X86}:
        # Older standalone packs used an architecture-neutral filename.
        names.append(IL2CPP_BEPINEX)
    problem = ""
    caches = _user_cache_dirs("unity-cache")
    for folder in [*vendor_dirs(), *caches]:
        for candidate in names:
            hit = folder / candidate
            if not hit.is_file():
                continue
            reason = _plugin_problem(hit, name)
            if not reason:
                return hit
            if candidate == name and folder in caches:
                log(f"忽略无效插件缓存 {hit}：{reason}")
            elif candidate == name:
                problem = problem or f"{hit}：{reason}"
    if problem:
        raise FileNotFoundError(f"{problem}。请更换插件包，或把正确的 {name} 放到 {unity_cache_dir()}。")
    return None


def _user_cache_dirs(name: str) -> list[Path]:
    local = Path(os.environ.get("LOCALAPPDATA", "").strip())
    paths = [local / "LocalAI" / name] if local.is_absolute() else []
    paths.append(Path.home() / ".local-ai" / name)
    scripts = TOOLS.resolve()
    return [p for p in paths if p.is_absolute() and not p.resolve().is_relative_to(scripts)]


def _user_cache(name: str) -> Path:
    paths = _user_cache_dirs(name)
    if not paths:
        raise FileNotFoundError("找不到独立于脚本目录的用户缓存，请检查 LOCALAPPDATA 和用户目录。")
    return paths[0]


def unity_cache_dir() -> Path:
    return _user_cache("unity-cache")


def tmp_font_cache_dir() -> Path:
    """Per-user cache for upstream font bundles; never a repository asset."""
    return _user_cache("font-cache")


def find_tmp_font_archive() -> Path | None:
    explicit = str(os.environ.get("HANHUA_UNITY_FONT_CACHE") or "").strip()
    candidates = [Path(explicit)] if explicit else []
    vendor_override = str(os.environ.get("HANHUA_UNITY_VENDOR") or "").strip()
    if vendor_override:
        candidates.append(Path(vendor_override))
    candidates.append(tmp_font_cache_dir())
    for folder in candidates:
        hit = folder / TMP_FONT_BUNDLE_ARCHIVE
        if hit.is_file():
            return hit
    return find_zip(TMP_FONT_BUNDLE_ARCHIVE)


PE_MACHINE_X86 = 0x14C
PE_MACHINE_X64 = 0x8664


def pe_machine_bytes(data: bytes) -> int | None:
    """Return a PE machine value without trusting an arbitrary DLL or EXE."""
    if len(data) < 0x40 or data[:2] != b"MZ":
        return None
    offset = struct.unpack_from("<I", data, 0x3C)[0]
    if offset + 6 > len(data) or data[offset:offset + 4] != b"PE\0\0":
        return None
    return struct.unpack_from("<H", data, offset + 4)[0]


def pe_machine(exe: Path) -> int | None:
    try:
        with exe.open("rb") as fh:
            return pe_machine_bytes(fh.read(0x1000))
    except OSError:
        return None


def pe_is_64bit(exe: Path) -> bool:
    # Keep the earlier conservative behavior for unknown/non-PE executables.
    machine = pe_machine(exe)
    if machine not in (None, PE_MACHINE_X86, PE_MACHINE_X64):
        raise RuntimeError(f"不支持游戏架构 0x{machine:04X}，当前仅有 x86 和 x64 插件包。")
    return machine != PE_MACHINE_X86


def _proxy_matches(archive: zipfile.ZipFile, x64: bool) -> bool:
    expected = PE_MACHINE_X64 if x64 else PE_MACHINE_X86
    members = [item for item in archive.infolist() if item.filename.casefold() == "winhttp.dll"]
    if len(members) != 1:
        return False
    with archive.open(members[0]) as stream:
        return pe_machine_bytes(stream.read(0x1000)) == expected


def bepinex_archive_matches_architecture(path: Path, *, x64: bool) -> bool:
    """Validate the proxy DLL in an upstream BepInEx archive before extraction."""
    try:
        with zipfile.ZipFile(path) as archive:
            return _proxy_matches(archive, x64)
    except (OSError, RuntimeError, ValueError, EOFError, zipfile.BadZipFile, zlib.error):
        return False


def _check_plugin_layout(archive: zipfile.ZipFile, name: str) -> None:
    """Check actual entry points and avoid installing files outside the package's role."""
    xuat = name in {MONO_XUAT, IL2CPP_XUAT}
    backend = "mono" if name in {MONO_XUAT, MONO_BEPINEX, MONO_BEPINEX_X86} else "il2cpp"
    other = "il2cpp" if backend == "mono" else "mono"
    plugin_dir = XUAT_PLUGIN_DIR.casefold()
    redirector = "bepinex/plugins/xunity.resourceredirector"
    incompatible = {entry.casefold() for entry in XUAT_ENTRIES[other]}
    if not xuat:
        x64 = name not in {MONO_BEPINEX_X86, IL2CPP_BEPINEX_X86} and "win-x86-" not in name
        if not _proxy_matches(archive, x64):
            raise ValueError(f"BepInEx 包架构不匹配或代理 DLL 无效，需要 {'x64' if x64 else 'x86'}")
    files = {}
    for info in archive.infolist():
        key = info.filename.replace("\\", "/").casefold()
        parts = key.removesuffix("/").split("/")
        if (any(not p or p.endswith((" ", ".")) or re.search(r'[:*?"<>|]', p) for p in parts)
                or (info.external_attr >> 16) & 0o170000 == 0o120000 or key in files):
            raise ValueError("插件包包含不安全或重复的路径")
        if info.is_dir():
            continue
        if xuat:
            parent, _, filename = key.rpartition("/")
            allowed = (key == "bepinex/plugins/readme (autotranslator).md"
                       or key.startswith((plugin_dir + "/", redirector + "/", "bepinex/core/xunity.")))
            if filename.endswith(".dll") and parent in {plugin_dir, redirector}:
                allowed = filename.startswith("xunity.") or filename == "exini.dll"
            if filename in incompatible:
                allowed = False
        else:
            allowed = (key in BEPINEX_ROOT_FILES
                       or key.startswith("bepinex/core/") or backend == "il2cpp" and key.startswith("dotnet/"))
        if not allowed or key.endswith((".py", ".pyc", ".bat", ".cmd", ".ps1")):
            raise ValueError(f"插件包包含非预期文件 {info.filename}")
        files[key] = info.file_size
    entries = ([f"{XUAT_PLUGIN_DIR}/{entry}" for entry in XUAT_ENTRIES[backend]] if xuat else [BEPINEX_CORE[backend]])
    if not any(files.get(entry.casefold()) for entry in entries):
        raise ValueError(f"缺少 {backend} 插件入口 {entries[0]}")


def _plugin_problem(path: Path, name: str) -> str:
    if name not in PLUGIN_DOWNLOADS:
        return ""
    try:
        with zipfile.ZipFile(path) as archive:
            _check_plugin_layout(archive, name)
            if archive.testzip() is not None:
                return "插件包校验失败"
    except (OSError, RuntimeError, ValueError, EOFError, zipfile.BadZipFile, zlib.error) as exc:
        return f"插件包无效（{exc}）"
    return ""


def download_vendor_zip(name: str, url: str) -> Path:
    if not url or PLUGIN_DOWNLOADS.get(name) != url:
        raise ValueError("只支持已配置的 Unity 插件包及发布地址。")
    folders = _user_cache_dirs("unity-cache")
    for folder in folders:
        dest = folder / name
        if dest.is_file() and not _plugin_problem(dest, name):
            return dest
    # Fall back only before starting the transfer. A failed request must not
    # be retried against the network just because two local targets exist.
    for folder in folders:
        try:
            folder.mkdir(parents=True, exist_ok=True)
            out = tempfile.NamedTemporaryFile(dir=folder, prefix=name + ".", suffix=".part", delete=False)
            break
        except OSError as exc:
            log(f"插件缓存不可写 {folder}（{exc}）")
    else:
        raise FileNotFoundError(f"没有可写的用户缓存，无法保存 {name}。请检查 LOCALAPPDATA 和用户目录。")
    dest = folder / name
    tmp = Path(out.name)
    try:
        with out:
            log(f"下载 {name} 到 {folder}")
            req = urllib.request.Request(url, headers={"User-Agent": "hanhua-unity"})
            with urllib.request.urlopen(req, timeout=120) as resp:
                shutil.copyfileobj(resp, out)
        reason = _plugin_problem(tmp, name)
        if reason:
            raise OSError(reason)
        tmp.replace(dest)
    except (OSError, http.client.HTTPException) as exc:
        raise FileNotFoundError(f"获取插件包 {name} 失败（{exc}）。可离线放到 {dest.parent} 后重试。") from exc
    finally:
        tmp.unlink(missing_ok=True)
    return dest


def download_tmp_font_archive() -> Path:
    """Fetch the publisher's original font archive to the current user's cache."""
    dest = tmp_font_cache_dir() / TMP_FONT_BUNDLE_ARCHIVE
    dest.parent.mkdir(parents=True, exist_ok=True)
    if dest.is_file():
        return dest
    log(f"下载官方 TMP 字体缓存到 {dest}")
    request = urllib.request.Request(TMP_FONT_BUNDLE_URL, headers={"User-Agent": "hanhua-unity"})
    descriptor, temporary_name = tempfile.mkstemp(
        dir=dest.parent, prefix=dest.name + ".", suffix=".part"
    )
    temporary = Path(temporary_name)
    try:
        with os.fdopen(descriptor, "wb") as output, urllib.request.urlopen(request, timeout=120) as response:
            shutil.copyfileobj(response, output)
        with zipfile.ZipFile(temporary) as package:
            if not all(name in package.namelist() for name in TMP_FONT_BUNDLES.values()):
                raise FileNotFoundError("官方 TMP 字体包缺少预期的 Unity 2018/2019 资源")
        temporary.replace(dest)
    finally:
        temporary.unlink(missing_ok=True)
    return dest


def unity_release_year(root: Path) -> int | None:
    """Read the game's serialized Unity version without opening the game."""
    try:
        import UnityPy
    except ImportError:
        return None
    for data in root.glob("*_Data"):
        for name in ("globalgamemanagers", "globalgamemanagers.assets"):
            path = data / name
            if not path.is_file():
                continue
            try:
                environment = UnityPy.load(str(path))
                first = next(iter(environment.objects), None)
                version = str(getattr(getattr(first, "assets_file", None), "unity_version", ""))
                matched = re.match(r"(20\d{2})\.", version)
                if matched:
                    return int(matched.group(1))
            except Exception:  # malformed assets are not a reason to block setup
                continue
    return None


def unitypy_version_tuple(value: object) -> tuple[int, ...] | None:
    """Return the numeric part of a UnityPy version without depending on packaging."""
    matched = re.match(r"^(\d+(?:\.\d+)*)", str(value or "").strip())
    if not matched:
        return None
    return tuple(int(part) for part in matched.group(1).split("."))


def ensure_supported_unitypy():
    """Load a UnityPy release able to read current Unity 6 Addressables.

    UnityPy 1.25.3 cannot decode some standard Unity 6000.x UnityFS bundles.
    Upgrade only when the installed package advertises an older version; test
    doubles without package metadata remain usable by the offline unit tests.
    """
    try:
        import UnityPy
    except ImportError:
        UnityPy = None
    installed = unitypy_version_tuple(getattr(UnityPy, "__version__", None)) if UnityPy else None
    if UnityPy is not None and (installed is None or installed >= MIN_UNITYPY_VERSION):
        return UnityPy
    wanted = ".".join(str(part) for part in MIN_UNITYPY_VERSION)
    log(f"升级 UnityPy 到 {wanted}+，以读取 Unity 6 Addressables。")
    try:
        subprocess.check_call(
            [
                sys.executable,
                "-m",
                "pip",
                "install",
                "--disable-pip-version-check",
                "--upgrade",
                f"UnityPy>={wanted},<2",
            ]
        )
    except (OSError, subprocess.CalledProcessError) as exc:
        raise RuntimeError(
            f"需要 UnityPy>={wanted} 才能预读 Unity 6 Addressables；自动安装失败。"
        ) from exc
    import importlib

    importlib.invalidate_caches()
    sys.modules.pop("UnityPy", None)
    import UnityPy as upgraded

    actual = unitypy_version_tuple(getattr(upgraded, "__version__", None))
    if actual is not None and actual < MIN_UNITYPY_VERSION:
        raise RuntimeError(f"需要 UnityPy>={wanted}，当前仍是 {getattr(upgraded, '__version__', '未知版本')}。")
    return upgraded


def game_has_textmeshpro(root: Path) -> bool:
    """Detect TMP in Mono *and* IL2CPP games before selecting an SDF bundle.

    IL2CPP games do not carry ``Managed/Unity.TextMeshPro.dll``.  Their type
    metadata does retain the module name, however, and XUnity can reflect the
    type at runtime.  Without this branch, old IL2CPP TMP receives the bare
    OS font name, which old TMP cannot turn into a compatible font asset.
    """
    for data in root.glob("*_Data"):
        if (data / "Managed" / "Unity.TextMeshPro.dll").is_file():
            return True
        metadata = data / "il2cpp_data" / "Metadata" / "global-metadata.dat"
        try:
            if metadata.is_file() and b"Unity.TextMeshPro\x00" in metadata.read_bytes():
                return True
        except OSError:
            # Keep the install usable when a protected/corrupt metadata file
            # cannot be inspected; it merely skips the optional bundle.
            continue
    return False


def _ini_value(path: Path, section: str, key: str) -> str | None:
    if not path.is_file():
        return None
    wanted = f"[{section}]".casefold()
    in_section = False
    for raw in path.read_text(encoding="utf-8-sig", errors="replace").splitlines():
        line = raw.strip()
        if line.startswith("[") and line.endswith("]"):
            in_section = line.casefold() == wanted
            continue
        if in_section and line.casefold().startswith(key.casefold() + "="):
            return line.split("=", 1)[1].strip()
    return None


def install_old_tmp_fallback(root: Path) -> str | None:
    """Install an upstream SDF fallback only for its matching Unity generation.

    The upstream XUnity release contains prebuilt Arial Unicode SDF bundles for
    Unity 2018 and 2019. It is fetched from the author's release URL instead of
    being redistributed with Local AI. This returns a game-relative bundle path
    suitable for XUnity's FallbackFontTextMeshPro setting.
    """
    if not game_has_textmeshpro(root):
        return None
    name = TMP_FONT_BUNDLES.get(unity_release_year(root))
    if name is None:
        return None
    archive = find_tmp_font_archive()
    try:
        if archive is None:
            archive = download_tmp_font_archive()
        with zipfile.ZipFile(archive) as package:
            info = package.getinfo(name)
            if info.is_dir() or info.file_size <= 0:
                return None
            target = root / TMP_FONT_CONFIG_DIR / f"LocalAI-{name}"
            target.parent.mkdir(parents=True, exist_ok=True)
            temporary = target.with_suffix(".tmp")
            with package.open(info) as source, temporary.open("wb") as destination:
                shutil.copyfileobj(source, destination)
            if not tmp_font_bundle_has_cjk(temporary):
                temporary.unlink(missing_ok=True)
                return None
            temporary.replace(target)
    except (KeyError, OSError, zipfile.BadZipFile, urllib.error.URLError) as error:
        log(f"旧 TMP 字体回退不可用，保留可启动配置：{type(error).__name__}")
        return None
    return str(Path(TMP_FONT_CONFIG_DIR) / f"LocalAI-{name}")


def tmp_font_bundle_has_cjk(path: Path) -> bool:
    """Check an asset bundle declares the unified-CJK range before use."""
    try:
        import UnityPy

        # Passing bytes avoids leaving a Windows handle on the temporary bundle
        # before the caller atomically replaces it.
        environment = UnityPy.load(path.read_bytes())
        for obj in environment.objects:
            if obj.type.name != "MonoBehaviour":
                continue
            data = obj.read_typetree()
            settings = data.get("m_CreationSettings", {})
            sequence = settings.get("characterSequence", "") if isinstance(settings, dict) else ""
            if isinstance(sequence, str) and re.search(r"(?:^|,)4E00-9(?:FFF|FA5)(?:,|$)", sequence):
                return True
    except Exception:
        return False
    return False


def plugin_zip_names(
    backend: str, exe: Path | None = None, *, x64: bool | None = None
) -> list[tuple[str, str | None]]:
    x64 = (True if exe is None else pe_is_64bit(exe)) if x64 is None else x64
    if backend == "il2cpp":
        be = IL2CPP_BEPINEX_X64 if x64 else IL2CPP_BEPINEX_X86
        return [
            (be, PLUGIN_DOWNLOADS.get(be)),
            (IL2CPP_XUAT, PLUGIN_DOWNLOADS.get(IL2CPP_XUAT)),
        ]
    if backend == "mono":
        be = MONO_BEPINEX if x64 else MONO_BEPINEX_X86
        return [
            (be, PLUGIN_DOWNLOADS.get(be)),
            (MONO_XUAT, PLUGIN_DOWNLOADS.get(MONO_XUAT)),
        ]
    return []


def ensure_plugin_zips(
    backend: str, exe: Path | None = None, *, x64: bool | None = None
) -> list[Path]:
    paths = []
    for name, url in plugin_zip_names(backend, exe, x64=x64):
        hit = find_zip(name)
        if hit is None and url:
            hit = download_vendor_zip(name, url)
        if hit is None:
            raise FileNotFoundError(f"缺少插件包 {name}。放到 {unity_cache_dir()} 后再拖一次。")
        paths.append(hit)
    if len(paths) != 2:
        raise FileNotFoundError(f"没有适用于 {backend} 的 BepInEx 和 XUnity.AutoTranslator 插件包。")
    return paths


def find_unity_root(path: Path) -> Path | None:
    path = path.expanduser()
    if path.is_file():
        path = path.parent
    if not path.is_dir():
        return None
    path = path.resolve()
    if path.name.endswith("_Data"):
        path = path.parent
    cur = path
    for _ in range(4):
        if _is_unity_root(cur) and find_game_exe(cur):
            return cur
        if cur.parent == cur:
            break
        cur = cur.parent
    hits = _collect_unity_roots(path, max_depth=2)
    if len(hits) == 1:
        return hits[0]
    return None


def _collect_unity_roots(path: Path, max_depth: int) -> list[Path]:
    hits: list[Path] = []

    def walk(cur: Path, depth: int) -> None:
        if len(hits) > 2 or depth > max_depth:
            return
        try:
            children = list(cur.iterdir())
        except OSError:
            return
        for child in children:
            if not child.is_dir():
                continue
            if _is_unity_root(child) and find_game_exe(child):
                hits.append(child)
                if len(hits) > 2:
                    return
            walk(child, depth + 1)

    if _is_unity_root(path) and find_game_exe(path):
        hits.append(path)
    walk(path, 1)
    return hits


def _is_unity_root(root: Path) -> bool:
    if (root / "UnityPlayer.dll").is_file():
        return True
    if (root / "GameAssembly.dll").is_file():
        return True
    try:
        return any(p.is_dir() and p.name.endswith("_Data") for p in root.iterdir())
    except OSError:
        return False


def detect_backend(root: Path) -> str:
    if (root / "GameAssembly.dll").is_file():
        return "il2cpp"
    data_dirs = [p for p in root.glob("*_Data") if p.is_dir()]
    for data in data_dirs:
        if (data / "Managed").is_dir():
            return "mono"
    if data_dirs:
        return "il2cpp"
    return "unknown"


def find_game_exe(root: Path) -> Path | None:
    data_stems = {p.name[: -len("_Data")] for p in root.glob("*_Data") if p.is_dir()}
    exes = [
        p
        for p in root.glob("*.exe")
        if p.name.lower() not in SKIP_EXE and not p.name.lower().startswith("unity")
    ]
    for exe in exes:
        if exe.stem in data_stems:
            return exe
    return exes[0] if exes else None


def text_dir(root: Path) -> Path:
    return root / "BepInEx" / "Translation" / "zh-CN" / "Text"


def managed_state_path(root: Path) -> Path:
    """The narrow ownership record for one Local AI Unity installation."""
    return root / MANAGED_STATE_NAME


def managed_registry_path(root: Path) -> Path:
    """Return the Local-AI-owned companion record outside an untrusted game.

    A game directory (including an old marker left by another package) is not
    an authority boundary.  The companion record is deliberately stored in the
    user's Local AI state and binds the exact manifest hash to this canonical
    game path.  Tests may redirect it with ``LOCALAI_UNITY_STATE_ROOT``.
    """
    base = os.environ.get("LOCALAI_UNITY_STATE_ROOT")
    if base:
        state_root = Path(base)
    else:
        state_root = Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local")) / "LocalAI" / "unity-install-state"
        if not state_root.is_absolute() or state_root.resolve().is_relative_to(TOOLS.resolve()):
            state_root = _user_cache("unity-install-state")
    key = hashlib.sha256(str(root.resolve()).casefold().encode("utf-8")).hexdigest()
    return state_root / f"{key}.json"


def _managed_reparse_point(path: Path) -> bool:
    try:
        attributes = path.stat(follow_symlinks=False).st_file_attributes
    except (AttributeError, OSError):
        return path.is_symlink()
    return bool(attributes & 0x400)  # FILE_ATTRIBUTE_REPARSE_POINT


def managed_has_reparse_points(root: Path) -> bool:
    """Detect links/junctions without descending into their targets."""
    if _managed_reparse_point(root):
        return True
    for current, dirs, files in os.walk(root, topdown=True, followlinks=False):
        current_path = Path(current)
        retained: list[str] = []
        for name in dirs:
            child = current_path / name
            if _managed_reparse_point(child):
                return True
            retained.append(name)
        dirs[:] = retained
        for name in files:
            if _managed_reparse_point(current_path / name):
                return True
    return False


def _managed_candidate_files(root: Path):
    """List only files setup_game may write.  Never traverse a linked Mod tree."""
    root = root.resolve()
    for name in MANAGED_ROOT_FILES:
        path = root / name
        if path.is_file() and not _managed_reparse_point(path):
            yield path
    bepinex = root / "BepInEx"
    if not bepinex.is_dir() or _managed_reparse_point(bepinex):
        return
    for current, dirs, files in os.walk(bepinex, topdown=True, followlinks=False):
        current_path = Path(current)
        dirs[:] = [name for name in dirs if not _managed_reparse_point(current_path / name)]
        for name in files:
            path = current_path / name
            if not _managed_reparse_point(path):
                yield path


def _managed_digest(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


class ManagedSnapshot(dict):
    """Before-images plus ownership information for runtime cleanup."""

    bepinex_existed_before: bool
    created_runtime: set[Path]


def capture_managed_snapshot(root: Path) -> ManagedSnapshot:
    """Keep an in-memory, bounded before-image for a forthcoming setup_game call.

    This is deliberately not a game backup.  Unchanged files never enter the
    durable state, and an oversized changed file is reported as manual-only.
    """
    root = root.resolve()
    snapshot = ManagedSnapshot()
    snapshot.bepinex_existed_before = (root / "BepInEx").exists()
    snapshot.created_runtime = set()
    for path in _managed_candidate_files(root):
        relative = path.relative_to(root).as_posix()
        size = path.stat().st_size
        snapshot[relative] = {
            "sha256": _managed_digest(path),
            "before": path.read_bytes().hex() if size <= MANAGED_SNAPSHOT_MAX_BYTES else None,
        }
    return snapshot


def record_managed_install(root: Path, before: dict[str, dict[str, str | None]]) -> dict:
    """Persist exact changed files so a later restore cannot touch user changes."""
    root = root.resolve()
    after = {path.relative_to(root).as_posix(): path for path in _managed_candidate_files(root)}
    if isinstance(before, ManagedSnapshot):
        for path in before.created_runtime:
            if path.is_file() and not _managed_reparse_point(path):
                after[path.relative_to(root).as_posix()] = path
    prior_state = trusted_managed_state(root)
    prior_entries = {
        entry.get("path"): entry for entry in (prior_state or {}).get("entries", [])
        if isinstance(entry, dict) and isinstance(entry.get("path"), str)
    }
    entries_by_path: dict[str, dict] = dict(prior_entries)
    for relative in sorted(set(before) | set(after)):
        prior = before.get(relative)
        path = after.get(relative)
        if prior is None and path is not None:
            old = prior_entries.get(relative)
            if old:
                entry = dict(old)
                entry["after_sha256"] = _managed_digest(path)
                entries_by_path[relative] = entry
            else:
                entries_by_path[relative] = {"path": relative, "kind": "created", "after_sha256": _managed_digest(path)}
            continue
        if prior is None or path is None:
            # A setup run should not delete pre-existing BepInEx files.  Leave
            # that anomaly unowned rather than invent a restoration action.
            continue
        current = _managed_digest(path)
        if current == prior["sha256"]:
            continue
        entry = dict(prior_entries.get(relative, {}))
        entry.update({"path": relative, "kind": entry.get("kind", "modified"), "after_sha256": current})
        if not prior_entries.get(relative):
            if prior.get("before") is not None:
                entry["before"] = str(prior["before"])
            else:
                entry["restore"] = "manual"
        entries_by_path[relative] = entry
    entries = [entries_by_path[path] for path in sorted(entries_by_path)]
    state = {
        "schema": 2,
        "root": str(root),
        "install_id": (prior_state or {}).get("install_id", uuid.uuid4().hex),
        "bepinex_existed_before": (prior_state or {}).get(
            "bepinex_existed_before", getattr(before, "bepinex_existed_before", True)
        ),
        "entries": entries,
    }
    if not entries:
        # A missing package may fail before any plugin is written. An empty
        # record must not authorize a future install over someone else's Mod.
        return state
    rendered = json.dumps(state, ensure_ascii=False, indent=2) + "\n"
    write_utf8_atomic(managed_state_path(root), rendered)
    registry = managed_registry_path(root)
    registry.parent.mkdir(parents=True, exist_ok=True)
    registry_value = {
        "schema": 1,
        "root": str(root),
        "install_id": state["install_id"],
        "manifest_sha256": hashlib.sha256(managed_state_path(root).read_bytes()).hexdigest(),
    }
    write_utf8_atomic(registry, json.dumps(registry_value, ensure_ascii=False, indent=2) + "\n")
    return state


def trusted_managed_state(root: Path) -> dict | None:
    """Read a manifest only when the external Local AI binding confirms it."""
    root = root.resolve()
    manifest = managed_state_path(root)
    registry = managed_registry_path(root)
    try:
        raw = manifest.read_bytes()
        state = json.loads(raw.decode("utf-8-sig"))
        record = json.loads(registry.read_text(encoding="utf-8-sig"))
    except (OSError, UnicodeDecodeError, ValueError, json.JSONDecodeError):
        return None
    if not isinstance(state, dict) or not isinstance(record, dict):
        return None
    if state.get("schema") != 2 or record.get("schema") != 1:
        return None
    if state.get("root") != str(root) or record.get("root") != str(root):
        return None
    if not isinstance(state.get("entries"), list) or not state["entries"] or state.get("install_id") != record.get("install_id"):
        return None
    if hashlib.sha256(raw).hexdigest() != record.get("manifest_sha256"):
        return None
    return state


def _installed_digest(root: Path, path: Path) -> str | None:
    relative = path.relative_to(root).as_posix()
    state = trusted_managed_state(root) or {}
    return next((item.get("after_sha256") for item in state.get("entries", [])
                 if isinstance(item, dict) and item.get("path") == relative), None)


def _before_legacy_play(config: Path, expected: str | None) -> bytes | None:
    """The old launcher left an empty Custom section. Require an exact prior hash."""
    if not expected or not config.is_file():
        return None
    data = config.read_bytes()
    for suffix in (b"\r\n[Custom]\r\nUrl=\r\n", b"\n[Custom]\nUrl=\n"):
        if data.endswith(suffix):
            original = data[:-len(suffix)]
            if hashlib.sha256(original).hexdigest() == expected:
                return original
    return None


def installation_preflight(root: Path) -> tuple[bool, str]:
    """Refuse to mix an unknown BepInEx tree with a new Local AI install."""
    root = root.resolve()
    if managed_has_reparse_points(root):
        return False, "游戏目录含链接或联接点，无法确认写入仍在所选目录内。"
    if detect_backend(root) not in {"mono", "il2cpp"} or find_game_exe(root) is None:
        return False, "不是可识别的 Unity 游戏目录，未进行任何写入。"
    bepinex = root / "BepInEx"
    state = trusted_managed_state(root)
    known = state is not None
    sensitive_root = tuple(MANAGED_ROOT_FILES - {"hanhua_unity.txt", ".hanhua-unity-runtime.json"})
    foreign_root_files = [name for name in sensitive_root if (root / name).exists()]
    if (bepinex.exists() or foreign_root_files) and not known:
        return False, "检测到未验证的 BepInEx、代理 DLL 或残留清单，无法确认归属，拒绝与现有 Mod 或配置混写。"
    if known:
        protected_root = set(MANAGED_ROOT_FILES)
        for entry in state["entries"]:
            relative = entry.get("path") if isinstance(entry, dict) else None
            if not isinstance(relative, str) or not (
                relative.startswith("BepInEx/config/") or relative in protected_root
            ):
                continue
            path = root / relative
            expected = entry.get("after_sha256")
            if path.is_file() and isinstance(expected, str) and _managed_digest(path) != expected:
                if (relative == "BepInEx/config/AutoTranslatorConfig.ini"
                        and _before_legacy_play(path, expected) is not None):
                    continue
                return False, "检测到安装后人工修改的受管配置或启动文件；为保护用户设置，未覆盖。请先保留副本或手动处理。"
    return True, "预检通过。"


_XUAT_ESCAPED = re.compile(r"\\(.)",re.S)
_XUAT_CONTROLS = {"n": "\n", "r": "\r", "t": "\t"}


def xuat_unescape(s: str) -> str:
    if "\\" not in s:
        return s
    # The plugin retains the escaped character for an unknown sequence.
    return _XUAT_ESCAPED.sub(lambda m: _XUAT_CONTROLS.get(m[1],m[1]),s)


def xuat_escape(s: str) -> str:
    return (
        s.replace("\\", "\\\\")
        .replace("\r", "\\r")
        .replace("\n", "\\n")
        .replace("\t", "\\t")
        .replace("=", "\\=")
    )


def xuat_split(line: str) -> tuple[str, str] | None:
    i=line.find("=")
    while i>0 and line[i-1]=="\\":
        i=line.find("=",i+1)
    return None if i<0 else (line[:i],line[i+1:])


def parse_xuat(path: Path) -> dict[str, str]:
    data: dict[str, str] = {}
    if not path.is_file():
        return data
    for line in path.read_text(encoding="utf-8-sig").splitlines():
        if not line or line.lstrip().startswith("#") or "=" not in line:
            continue
        parts = xuat_split(line)
        if not parts:
            continue
        src, dst = xuat_unescape(parts[0]), xuat_unescape(parts[1])
        data[src] = dst
    return data


def write_utf8_atomic(path: Path, text: str) -> None:
    """The live plugin may reload its dictionary while the next batch is being saved."""
    handle, filename = tempfile.mkstemp(dir=path.parent, suffix=".tmp")
    temporary = Path(filename)
    try:
        with os.fdopen(handle, "w", encoding="utf-8") as stream:
            stream.write(text)
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def write_xuat(path: Path, mapping: dict[str, str], order: list[str] | None = None) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    keys = order if order is not None else list(mapping)
    lines = ["\ufeff"]
    for src in keys:
        dst = mapping.get(src, "")
        if dst == "":
            continue
        lines.append(f"{xuat_escape(src)}={xuat_escape(dst)}")
    write_utf8_atomic(path, "\n".join(lines) + "\n")


def looks_jp(text: str) -> bool:
    return bool(JP_RE.search(text))


def dump_looks_jp(text: str) -> bool:
    if not text or len(text) < 2 or len(text) > 800:
        return False
    if not text.strip() or CTRL_RE.search(text):
        return False
    low = text.lower()
    if any(x in low for x in DUMP_SKIP):
        return False
    if text.startswith("/") or "://" in text:
        return False
    h = len(HIRA_RE.findall(text))
    k = len(KATA_RE.findall(text))
    n = len(HAN_RE.findall(text))
    if h + k == 0:
        return n >= 2
    return True


def freeform_dump_looks_jp(text: str) -> bool:
    """Accept unlabelled binary text only when it has Japanese kana.

    Loose serialized fields carry no locale. Chinese dialogue uses the same
    CJK range, so accepting a CJK-only sentence here would send already
    localized story text back through the Japanese translation path. Declared
    Japanese localization tables retain their separate, known-locale handling.
    """
    return dump_looks_jp(text) and bool(HIRA_RE.search(text) or KATA_RE.search(text))


def _walk_dump_strings(
    obj, out: set[str], depth: int = 0, *, allow_single_cjk: bool = False
) -> None:
    if depth > 18:
        return
    if isinstance(obj, str):
        single_cjk = (
            allow_single_cjk
            and len(obj.strip()) == 1
            and bool(HAN_RE.fullmatch(obj.strip()))
        )
        if freeform_dump_looks_jp(obj) or single_cjk:
            out.add(obj)
        return
    if isinstance(obj, dict):
        for value in obj.values():
            _walk_dump_strings(value, out, depth + 1, allow_single_cjk=allow_single_cjk)
        return
    if isinstance(obj, (list, tuple)):
        for value in obj:
            _walk_dump_strings(value, out, depth + 1, allow_single_cjk=allow_single_cjk)


def _walk_field_names(obj, out: set[str], depth: int = 0) -> None:
    if depth > 18:
        return
    if isinstance(obj, dict):
        for key, value in obj.items():
            out.add(str(key).lower())
            _walk_field_names(value, out, depth + 1)
    elif isinstance(obj, (list, tuple)):
        for value in obj:
            _walk_field_names(value, out, depth + 1)


def _locale_code(locale_id) -> str | None:
    if not isinstance(locale_id, dict):
        return None
    for key in ("m_Code", "code"):
        value = locale_id.get(key)
        if isinstance(value, str):
            return value.lower()
    return None


def string_table_locale(obj) -> str | None:
    """Read Unity LocalizationTable's direct locale and table-data fields."""
    if not isinstance(obj, dict) or not isinstance(obj.get("m_TableData"), list):
        return None
    for key in ("m_LocaleId", "m_LocaleIdentifier", "localeId", "localeIdentifier"):
        locale = _locale_code(obj.get(key))
        if locale:
            return locale
    return None


def is_japanese_string_table(obj) -> bool:
    locale = string_table_locale(obj)
    return bool(locale and (locale == "ja" or locale.startswith("ja-")))


def string_table_entry_values(obj) -> list[tuple[str, str]]:
    """Return serialized StringTable values with their stable shared-table IDs."""
    found: list[tuple[str, str]] = []
    if not isinstance(obj, dict):
        return found
    for entry in obj.get("m_TableData", []):
        if not isinstance(entry, dict):
            continue
        text = entry.get("m_Localized")
        if not isinstance(text, str):
            continue
        entry_id = entry.get("m_Id", "?")
        found.append((text, str(entry_id)))
    return found


def raw_standard_string_table_values(raw: bytes, obj: dict) -> list[tuple[str, str]]:
    """Recover StringTable entries from their serialized UTF-8 fields.

    UnityPy 1.25.4 can open Unity 6000 bundles, but its generic typetree
    decoder can still replace non-ASCII ``m_Localized`` strings.  A standard
    Unity Localization StringTable exposes a stable row ID for every entry.
    Match that declared row layout in the object's raw bytes, then use only
    the length-prefixed UTF-8 field.  Unknown metadata layouts are rejected
    rather than guessed.
    """
    entries = obj.get("m_TableData") if isinstance(obj, dict) else None
    if not isinstance(raw, bytes) or not isinstance(entries, list) or not entries:
        return []
    ids: list[int] = []
    for entry in entries:
        if not isinstance(entry, dict) or not isinstance(entry.get("m_Id"), int):
            return []
        ids.append(entry["m_Id"])
    first = struct.pack("<Q", ids[0] & ((1 << 64) - 1))
    count = len(ids)
    start = 0
    while True:
        offset = raw.find(first, start)
        if offset < 4 or struct.unpack_from("<I", raw, offset - 4)[0] != count:
            offset = raw.find(first, start + 1)
            if offset < 0:
                return []
            start = offset
            continue
        cursor = offset
        rows: list[tuple[str, str]] = []
        try:
            for entry_id in ids:
                actual = struct.unpack_from("<Q", raw, cursor)[0]
                cursor += 8
                if actual != entry_id & ((1 << 64) - 1):
                    raise ValueError("row ID mismatch")
                size = struct.unpack_from("<i", raw, cursor)[0]
                cursor += 4
                if size < 0 or cursor + size > len(raw):
                    raise ValueError("invalid string length")
                text = raw[cursor : cursor + size].decode("utf-8")
                cursor = (cursor + size + 3) & ~3
                # TableEntry metadata is a vector.  Non-empty vectors need a
                # typed reader, so do not skip unknown item records.
                if struct.unpack_from("<I", raw, cursor)[0] != 0:
                    raise ValueError("non-empty row metadata")
                cursor += 4
                rows.append((text, str(entry_id)))
        except (UnicodeDecodeError, ValueError, struct.error):
            start = offset + 1
            continue
        return rows


@dataclass(frozen=True)
class StandardLocalizationTable:
    collection: str
    locale: str
    path_id: str
    rows: dict[str, str]


def _normalize_external_archive_path(value) -> str | None:
    if not isinstance(value, str):
        return None
    path = value.replace("\\", "/").strip()
    for prefix in ("archive:/", "assets/"):
        if path.casefold().startswith(prefix):
            path = path[len(prefix):]
    path = "/".join(part for part in path.split("/") if part and part != ".")
    return path.casefold() or None


def _external_shared_scope(obj, file_id: int | str, path_id: int | str) -> str | None:
    """Resolve a non-local PPtr using UnityPy's real externals metadata."""
    try:
        external_index = int(file_id)
    except (TypeError, ValueError):
        return None
    if external_index <= 0 or str(path_id) == "0":
        return None
    assets_file = getattr(obj, "assets_file", None)
    externals = getattr(assets_file, "externals", None)
    if not isinstance(externals, list) or external_index > len(externals):
        return None
    external = externals[external_index - 1]
    guid = getattr(external, "guid", None)
    guid_key = (
        bytes(guid).hex()
        if isinstance(guid, (bytes, bytearray)) and len(guid) == 16 and any(guid)
        else None
    )
    path_key = _normalize_external_archive_path(getattr(external, "path", None))
    if guid_key is None and path_key is None:
        return None
    # A GUID is the stronger identity. Archive/CAB path is the fallback used by
    # older metadata that has no useful GUID.
    return f"external:{guid_key or f'path:{path_key}'}:{path_id}"


def standard_localization_collection(
    obj: dict, source_scope: str, external_scope: str | None = None
) -> str | None:
    """Return a collection reference only when its serialized-file scope is known."""
    if not isinstance(obj, dict):
        return None
    for key in ("m_TableCollectionName", "tableCollectionName"):
        name = obj.get(key)
        if isinstance(name, str) and name.strip():
            # Collection names are authoring labels, not global identities.
            # Keep them within one serialized file unless a game-specific
            # adapter resolves a cross-file reference.
            return f"name:{source_scope}:{name}"
    shared = obj.get("m_SharedData") or obj.get("sharedData")
    if not isinstance(shared, dict):
        return None
    file_id = shared.get("m_FileID", shared.get("fileID", 0))
    path_id = shared.get("m_PathID", shared.get("pathID", 0))
    if isinstance(file_id, (int, str)) and isinstance(path_id, (int, str)):
        # m_FileID is an index in this SerializedFile's externals table. It is
        # not a cross-file ID. FileID zero points to this exact source scope.
        if str(file_id) == "0" and str(path_id) != "0":
            return f"shared:{source_scope}:0:{path_id}"
        if external_scope is not None:
            return external_scope
    return None


def standard_localization_table(
    obj: dict, path_id: str, source_scope: str, external_scope: str | None = None,
    entries: list[tuple[str, str]] | None = None,
) -> StandardLocalizationTable | None:
    """Recognize a complete serialized Unity Localization StringTable shape."""
    locale = string_table_locale(obj)
    collection = standard_localization_collection(obj, source_scope, external_scope)
    if locale is None or collection is None:
        return None
    rows: dict[str, str] = {}
    for text, entry_id in entries if entries is not None else string_table_entry_values(obj):
        if entry_id in {"", "?", "None"} or entry_id in rows:
            return None
        rows[entry_id] = text
    if not rows:
        return None
    return StandardLocalizationTable(collection, locale, path_id, rows)


def standard_bilingual_tables(tables: list[StandardLocalizationTable], path: str):
    """Pair exactly one Japanese and simplified-Chinese table per collection."""
    collections = sorted({table.collection for table in tables})
    for collection in collections:
        siblings = [table for table in tables if table.collection == collection]
        japanese = [table for table in siblings if table.locale == "ja" or table.locale.startswith("ja-")]
        simplified = [
            table for table in siblings
            if table.locale in {"zh-hans", "zh-cn"} or table.locale.startswith("zh-hans-")
        ]
        if len(japanese) != 1 or len(simplified) != 1:
            continue
        ja, zh = japanese[0], simplified[0]
        yield {
            "path": path,
            "collection": collection,
            "ja_path_id": ja.path_id,
            "zh_path_id": zh.path_id,
            "rows": {
                key: {"ja": value, "zh-Hans": zh.rows.get(key)}
                for key, value in ja.rows.items()
            },
        }


def iter_unity_asset_files(root: Path) -> list[Path]:
    """Return Unity asset containers, without treating arbitrary bytes as text.

    Addressables normally stores bundles under StreamingAssets/aa.  Some Unity
    games keep scenes and shared assets next to the player data instead.  Those
    containers are safe to hand to UnityPy, unlike every file in the data tree.
    """
    files: set[Path] = set()
    for data in root.glob("*_Data"):
        streaming = data / "StreamingAssets"
        if streaming.is_dir():
            # Not every project puts Addressables under aa.  Limit this walk to
            # Unity container extensions so videos, audio, and arbitrary data
            # beside a custom package are never treated as dialogue sources.
            for path in streaming.rglob("*"):
                if not path.is_file():
                    continue
                if path.suffix.lower() in UNITY_STREAMING_CONTAINER_EXTENSIONS:
                    files.add(path)
                    continue
                # Addressables commonly uses hashes without an extension.  A
                # real Unity header is a sufficient, bounded reason to pass
                # one of those files to UnityPy.  Do not treat arbitrary
                # StreamingAssets bytes as possible dialogue.
                if unity_container_signature(path) in {
                    "UnityFS", "UnityRaw", "UnityWeb", "prefix-xor:UnityFS"
                }:
                    files.add(path)
        for name in (
            "data.unity3d",
            "resources.assets",
            "globalgamemanagers",
            "globalgamemanagers.assets",
        ):
            path = data / name
            if path.is_file():
                files.add(path)
        # Unity's conventional scene and shared containers can be named with a
        # numeric suffix.  Only select known container names and extensions;
        # scanning arbitrary .dat, image, audio, and metadata files produces
        # false dialogue keys.
        for pattern in ("sharedassets*.assets", "level*", "*.unity3d"):
            for path in data.glob(pattern):
                if path.is_file():
                    files.add(path)
    return sorted(files, key=lambda path: str(path).casefold())


def iter_unity_streaming_text_files(root: Path) -> list[Path]:
    """Return bounded UTF-8 data files that can contain developer text.

    This deliberately stays within StreamingAssets and known text extensions.
    A binary file that happens to contain Japanese bytes must continue through
    the Unity object reader, never through a whole-file text scan.
    """
    files: set[Path] = set()
    for data in root.glob("*_Data"):
        streaming = data / "StreamingAssets"
        if not streaming.is_dir():
            continue
        for path in streaming.rglob("*"):
            if (
                path.is_file()
                and path.suffix.lower() in UNITY_STREAMING_TEXT_EXTENSIONS
                and path.stem.casefold() not in STREAMING_TEXT_DOC_NAMES
            ):
                files.add(path)
    return sorted(files, key=lambda path: str(path).casefold())


def iter_unity_managed_assemblies(root: Path) -> list[Path]:
    """Find only game-owned Mono script assemblies, never arbitrary DLLs."""
    files: set[Path] = set()
    for data in root.glob("*_Data"):
        managed = data / "Managed"
        if not managed.is_dir():
            continue
        for path in managed.glob("Assembly-CSharp*.dll"):
            name = path.name.casefold()
            if name in {"assembly-csharp.dll", "assembly-csharp-firstpass.dll"}:
                files.add(path)
    return sorted(files, key=lambda path: str(path).casefold())


def unity_container_signature(path: Path) -> str:
    """Classify a known Unity container extension without scanning media bytes."""
    try:
        with path.open("rb") as stream:
            head = stream.read(32)
    except OSError:
        return "unreadable"
    for signature in UNITY_CONTAINER_SIGNATURES:
        if head.startswith(signature):
            return signature.decode("ascii")
    if _prefix_xor_unityfs_header(path) is not None:
        return "prefix-xor:UnityFS"
    # Some launchers wrap UnityFS payloads. Keep their explicit container
    # extension in the audit, but do not claim the wrapper was verified.
    return "extension_only"


def _unityfs_header_fields(data: bytes) -> tuple[int, int, int, int, int] | None:
    """Read the bounded UnityFS header fields used to recognize an XOR wrapper."""
    if len(data) < 32 or not data.startswith(b"UnityFS\0"):
        return None
    version = struct.unpack_from(">I", data, 8)[0]
    if not 5 <= version <= 9:
        return None
    offset = 12
    for _ in range(2):
        end = data.find(b"\0", offset, min(len(data), offset + 256))
        if end < offset:
            return None
        value = data[offset:end]
        if not value or any(byte < 0x20 or byte > 0x7E for byte in value):
            return None
        offset = end + 1
    if offset + 20 > len(data):
        return None
    declared_size, compressed_size, uncompressed_size, flags = struct.unpack_from(">QIII", data, offset)
    return declared_size, compressed_size, uncompressed_size, flags, offset + 20


def _unityfs_header_is_valid(data: bytes, total_size: int) -> bool:
    """Validate enough of a UnityFS header to avoid guessing an XOR wrapper."""
    fields = _unityfs_header_fields(data)
    if fields is None:
        return False
    declared_size, compressed_size, uncompressed_size, _flags, header_end = fields
    return (
        declared_size == total_size
        and compressed_size > 0
        and uncompressed_size > 0
        and compressed_size <= total_size - header_end
    )


class _XorBufferedReader(io.BufferedReader):
    """Seekable, read-only decoded view for UnityPy's normal stream reader."""

    def __init__(self, path: Path, table: bytes):
        super().__init__(io.FileIO(path, "rb"), buffer_size=UNITYFS_XOR_READ_CHUNK_BYTES)
        self._xor_table = table

    def read(self, size: int = -1) -> bytes:
        return super().read(size).translate(self._xor_table)

    def read1(self, size: int = -1) -> bytes:
        return super().read1(size).translate(self._xor_table)

    def readinto(self, buffer) -> int:
        chunk = self.read(len(buffer))
        buffer[: len(chunk)] = chunk
        return len(chunk)

    def readinto1(self, buffer) -> int:
        chunk = self.read1(len(buffer))
        buffer[: len(chunk)] = chunk
        return len(chunk)


class _PrefixXorBufferedReader(_XorBufferedReader):
    """Decode a fixed encrypted header while leaving the bundle payload raw."""

    def __init__(self, path: Path, table: bytes, prefix_bytes: int):
        super().__init__(path, table)
        self._prefix_bytes = prefix_bytes

    def _decode_prefix(self, start: int, chunk: bytes) -> bytes:
        encrypted = max(0, min(len(chunk), self._prefix_bytes - start))
        if encrypted == 0:
            return chunk
        return chunk[:encrypted].translate(self._xor_table) + chunk[encrypted:]

    def read(self, size: int = -1) -> bytes:
        start = self.tell()
        return self._decode_prefix(start, io.BufferedReader.read(self, size))

    def read1(self, size: int = -1) -> bytes:
        start = self.tell()
        return self._decode_prefix(start, io.BufferedReader.read1(self, size))


class UnityContainerReadError(ValueError):
    """A verified custom container could not be safely parsed."""

    def __init__(self, container_signature: str, detail: str):
        super().__init__(detail)
        self.container_signature = container_signature


def _xor_unityfs_stream(path: Path) -> _XorBufferedReader | None:
    """Return a verified, one-byte-XOR UnityFS stream without writing it to disk.

    A few games store Addressables with one constant byte XOR'd across each
    bundle.  We only accept that form when the decoded UnityFS header, version,
    and declared file size all agree.  Decoding is serial at the caller and
    UnityPy receives a standard seekable buffered stream. It decodes only the
    reads it requests, so the encrypted container is never copied into a
    second whole-file buffer or written beside the game files.
    """
    try:
        size = path.stat().st_size
        with path.open("rb") as stream:
            encoded_head = stream.read(UNITYFS_HEADER_SCAN_BYTES)
    except OSError:
        return None
    if not encoded_head:
        return None
    mask = encoded_head[0] ^ ord("U")
    if mask == 0:
        return None
    table = bytes(value ^ mask for value in range(256))
    decoded_head = encoded_head.translate(table)
    fields = _unityfs_header_fields(decoded_head)
    if fields is not None and fields[0] != size:
        raise UnityContainerReadError(
            "xor:UnityFS",
            f"declared length {fields[0]} does not match physical length {size}",
        )
    if not _unityfs_header_is_valid(decoded_head, size):
        return None
    return _XorBufferedReader(path, table)


def _prefix_xor_unityfs_header(path: Path) -> tuple[bytes, int] | None:
    """Recognize a UnityFS file with only its fixed header prefix XOR-wrapped."""
    try:
        size = path.stat().st_size
        with path.open("rb") as stream:
            encoded = stream.read(UNITYFS_PREFIX_XOR_BYTES)
    except OSError:
        return None
    if len(encoded) != UNITYFS_PREFIX_XOR_BYTES:
        return None
    mask = encoded[0] ^ ord("U")
    if mask == 0:
        return None
    table = bytes(value ^ mask for value in range(256))
    if not _unityfs_header_is_valid(encoded.translate(table), size):
        return None
    return table, size


def _prefix_xor_unityfs_stream(path: Path) -> _PrefixXorBufferedReader | None:
    """Open a verified fixed-prefix wrapper without copying its payload."""
    verified = _prefix_xor_unityfs_header(path)
    if verified is None:
        return None
    table, _size = verified
    return _PrefixXorBufferedReader(path, table, UNITYFS_PREFIX_XOR_BYTES)


def unitypy_load_path(UnityPy, path: Path):
    """Open normal, fixed-prefix XOR, or whole-file XOR UnityFS containers."""
    prefix_stream = _prefix_xor_unityfs_stream(path)
    errors = []
    if prefix_stream is not None:
        try:
            environment = UnityPy.load(prefix_stream)
        except Exception as exc:
            prefix_stream.close()
            errors.append(("prefix-xor:UnityFS", exc))
        else:
            environment._localai_xor_stream = prefix_stream
            return environment, "prefix-xor:UnityFS"
    full_stream = _xor_unityfs_stream(path)
    if full_stream is None:
        if not errors:
            return UnityPy.load(str(path)), unity_container_signature(path)
        signature, exc = errors[-1]
        raise UnityContainerReadError(signature, f"{type(exc).__name__}: {exc}") from exc
    try:
        environment = UnityPy.load(full_stream)
    except Exception as exc:
        full_stream.close()
        errors.append(("xor:UnityFS", exc))
        signature, prior = errors[-1]
        raise UnityContainerReadError(signature, f"{type(prior).__name__}: {prior}") from prior
    else:
        # Nested serialized-file readers can remain lazy after Environment.load.
        # Keep this live read-only stream owned by the environment until it dies.
        environment._localai_xor_stream = full_stream
        return environment, "xor:UnityFS"


def iter_bytecode_strings(data: bytes) -> list[str]:
    """Length-prefixed UTF-8 in Nemk GameScript bytecode (opcode 6 + u32le)."""
    found: list[str] = []
    i = 0
    n = len(data)
    while i + 5 <= n:
        if data[i] != 6:
            i += 1
            continue
        ln = struct.unpack_from("<I", data, i + 1)[0]
        start = i + 5
        if ln < 2 or ln > 800 or start + ln > n:
            i += 1
            continue
        chunk = data[start : start + ln]
        try:
            text = chunk.decode("utf-8")
        except UnicodeDecodeError:
            i += 1
            continue
        if "\x00" in text or not freeform_dump_looks_jp(text):
            i += 1
            continue
        found.append(text)
        i = start + ln
    return found


def bytecode_display_keys(src: str) -> list[str]:
    """Stored script tag vs TMP private-use sprite on screen."""
    keys = [src]
    alt = SPRITE_TAG_ANY_RE.sub("\ue000", src)
    if alt != src:
        keys.append(alt)
    return keys


def raw_object_texts(data: bytes, *, serialized_fields: bool):
    """Prefer Unity's aligned UTF-8 string fields to CJK runs inside those fields."""
    def loose_runs(start, end):
        for match in JP_RAW_U8.finditer(data, start, end):
            text = match.group().decode("utf-8")
            if freeform_dump_looks_jp(text):
                yield text

    cursor = 0
    if serialized_fields and JP_RAW_U8.search(data):
        for offset in range(0, len(data) - 3, 4):
            if offset < cursor:
                continue
            size = struct.unpack_from("<I", data, offset)[0]
            start = offset + 4
            end = start + size
            aligned = (end + 3) & ~3
            if not 2 <= size <= 800 * 4 or aligned > len(data) or any(data[end:aligned]):
                continue
            try:
                text = data[start:end].decode("utf-8")
            except UnicodeDecodeError:
                continue
            if not freeform_dump_looks_jp(text):
                continue
            yield from loose_runs(cursor, offset)
            yield text
            cursor = aligned
    yield from loose_runs(cursor, len(data))


def is_confirmed_opaque_bgm_textasset(name: object, payload: bytes | None) -> bool:
    """Recognize the observed encrypted BGM TextAsset shape without broadening skips.

    A game can legitimately use arbitrary binary TextAssets for structured
    strings, including length-prefixed UTF-8 or UTF-16 without a BOM.  This
    narrow rule therefore requires the build-authored ``bgm_<number>`` name,
    audio-sized payload, no UTF-16 BOM, and invalid whole-payload UTF-8.
    Everything else retains the existing structured and loose-byte readers.
    """
    if (
        not isinstance(name, str)
        or not OPAQUE_BGM_TEXTASSET_RE.fullmatch(name)
        or not isinstance(payload, bytes)
        or len(payload) < OPAQUE_BGM_TEXTASSET_MIN_BYTES
        or payload.startswith((b"\xff\xfe", b"\xfe\xff"))
    ):
        return False
    # Generated Japanese tables are occasionally UTF-16LE/BE without a BOM.
    # Check a bounded prefix before classifying the remaining bytes as audio.
    # This is deliberately a recognizer, not a whole-bundle UTF-16 scan.
    sample = payload[: min(len(payload), 64 * 1024)]
    if len(sample) % 2:
        sample = sample[:-1]
    for encoding in ("utf-16-le", "utf-16-be"):
        try:
            decoded = sample.decode(encoding)
        except UnicodeDecodeError:
            continue
        if decoded and not CTRL_RE.search(decoded) and JP_RE.search(decoded):
            return False
    try:
        payload.decode("utf-8-sig")
    except UnicodeDecodeError:
        return True
    return False


@dataclass
class UnityExtractionAudit:
    path: Path
    status: str
    source_kind: str = "unity_container"
    container_signature: str = ""
    object_count: int = 0
    supported_object_count: int = 0
    key_count: int = 0
    japanese_string_table_count: int = 0
    non_japanese_string_table_count: int = 0
    opaque_object_count: int = 0
    raw_unavailable_object_count: int = 0
    error: str = ""
    key_sources: dict[str, set[str]] | None = None
    japanese_string_table_key_sources: dict[str, set[str]] | None = None
    binary_tables: list[l10n.LocalizationTable] | None = None
    json_localization_tables: list[l10n.JsonLocalizationTable] | None = None
    standard_localization_tables: list[StandardLocalizationTable] | None = None


def _streaming_text_values(
    value, origin: str, found: dict[str, set[str]], *, depth: int = 0
) -> None:
    """Collect Japanese scalar values while retaining a JSON-like field path."""
    if depth > 32:
        return
    if isinstance(value, str):
        if dump_looks_jp(value):
            found.setdefault(value, set()).add(origin)
        return
    if isinstance(value, dict):
        if _declares_other_locale(value):
            return
        for key, item in value.items():
            key_text = str(key)
            language = _language_column(key_text)
            if language is not None and language != "ja":
                continue
            if key_text.casefold().replace("_", "") in STREAMING_NON_TEXT_FIELD_NAMES:
                continue
            _streaming_text_values(
                item,
                f"{origin}.{key_text}",
                found,
                depth=depth + 1,
            )
        return
    if isinstance(value, list):
        for index, item in enumerate(value):
            _streaming_text_values(
                item, f"{origin}[{index}]", found, depth=depth + 1
            )


def _language_column(value: str) -> str | None:
    name = value.strip().casefold().replace("_", "-")
    if name in {"ja", "ja-jp", "japanese", "日本語"}:
        return "ja"
    if name in {"zh-cn", "zh-hans", "zh-hans-cn", "简体中文", "简中", "chinesesimplified"}:
        return "zh-Hans"
    if name in {"en", "english", "zh", "zh-tw", "zh-hant", "zh-hk", "ko", "korean", "fr", "de"} or name.startswith("en-"):
        return "other"
    return None


def _yaml_scalar(value: str) -> str:
    """Extract a simple mapping scalar without treating YAML as executable data."""
    match = re.match(r"^\s*(?:-\s*)?[^:#][^:]*:\s*(.*?)\s*$", value)
    if match is None:
        return value
    scalar = match.group(1)
    if len(scalar) >= 2 and scalar[0] == scalar[-1] and scalar[0] in {"'", '"'}:
        return scalar[1:-1]
    return scalar


def _declares_japanese_locale(value) -> bool:
    if not isinstance(value, dict):
        return False
    for key in ("language", "lang", "locale"):
        declared = value.get(key)
        if isinstance(declared, str):
            return declared.casefold() == "ja" or declared.casefold().startswith("ja-")
    return False


def _declares_other_locale(value) -> bool:
    if not isinstance(value, dict):
        return False
    return any(
        isinstance(value.get(key), str) and not _declares_japanese_locale(value)
        for key in ("language", "lang", "locale")
    )


def dump_streaming_text_with_audit(path: Path) -> tuple[set[str], UnityExtractionAudit]:
    """Read well-bounded UTF-8 data files without treating binary assets as text."""
    try:
        with path.open("rb") as stream:
            raw = stream.read(UNITY_STREAMING_TEXT_MAX_BYTES + 1)
    except OSError as exc:
        return set(), UnityExtractionAudit(path, "failed", source_kind="streaming_text", error=f"{type(exc).__name__}: {exc}"[:300])
    if len(raw) > UNITY_STREAMING_TEXT_MAX_BYTES:
        return set(), UnityExtractionAudit(path, "skipped", source_kind="streaming_text", error="text file exceeds size limit")
    try:
        encoding = "utf-16" if raw.startswith((b"\xff\xfe", b"\xfe\xff")) else "utf-8-sig"
        text = raw.decode(encoding)
    except UnicodeDecodeError:
        return set(), UnityExtractionAudit(path, "opaque", source_kind="streaming_text", error="unrecognized text encoding")

    found: dict[str, set[str]] = {}
    confirmed: dict[str, set[str]] = {}
    language_rows: dict[str, dict[str, str]] = {"ja": {}, "zh-Hans": {}}
    suffix = path.suffix.lower()
    try:
        if suffix == ".json":
            document = json.loads(text)
            if _declares_other_locale(document):
                return set(), UnityExtractionAudit(
                    path, "skipped", source_kind="streaming_text", error="declared non-Japanese locale"
                )
            _streaming_text_values(document, "$", found)
        elif suffix in {".csv", ".tsv"}:
            dialect = csv.excel_tab if suffix == ".tsv" else csv.excel
            rows = list(csv.reader(io.StringIO(text), dialect=dialect))
            header = [cell.casefold().replace("_", "") for cell in rows[0]] if rows else []
            languages = [_language_column(cell) for cell in rows[0]] if rows else []
            paired = languages.count("ja") == 1 and languages.count("zh-Hans") == 1
            locale_columns = [
                index for index, name in enumerate(header) if name in {"lang", "language", "locale"}
            ]
            start = 1 if locale_columns or any(languages) else 0
            for row_index, row in enumerate(rows[start:], start=start):
                if any(
                    index < len(row)
                    and not (row[index].casefold() == "ja" or row[index].casefold().startswith("ja-"))
                    for index in locale_columns
                ):
                    continue
                for column_index, value in enumerate(row):
                    language = languages[column_index] if column_index < len(languages) else None
                    origin = f"row={row_index};column={column_index}"
                    if language == "ja":
                        if dump_looks_jp(value) or HAN_RE.fullmatch(value):
                            found.setdefault(value, set()).add(origin)
                            confirmed.setdefault(value, set()).add(f"{path.name}#{origin}")
                    if paired and language in language_rows:
                        language_rows[language][str(row_index)] = value
                    if language is not None:
                        continue
                    if column_index < len(header) and header[column_index] in STREAMING_NON_TEXT_FIELD_NAMES:
                        continue
                    _streaming_text_values(value, origin, found)
        else:
            for line_number, value in enumerate(text.splitlines(), start=1):
                # YAML is intentionally treated as line-oriented text.  Full
                # YAML has executable-looking tags and anchors and needs a
                # game-specific schema before it is safe to interpret.
                if suffix in {".yaml", ".yml"}:
                    value = _yaml_scalar(value)
                _streaming_text_values(value, f"line={line_number}", found)
    except (ValueError, csv.Error, TypeError, RecursionError) as exc:
        return set(), UnityExtractionAudit(
            path,
            "opaque",
            source_kind="streaming_text",
            object_count=1,
            supported_object_count=1,
            error=f"{type(exc).__name__}: {exc}"[:300],
        )

    keys = set(found)
    sources = {
        key: {f"{path.name}#{origin}" for origin in origins}
        for key, origins in found.items()
    }
    return keys, UnityExtractionAudit(
        path,
        "extracted" if keys else "empty",
        source_kind="streaming_text",
        object_count=1,
        supported_object_count=1,
        key_count=len(keys),
        key_sources=sources,
        japanese_string_table_key_sources=confirmed,
        standard_localization_tables=[
            StandardLocalizationTable(str(path), locale.casefold(), locale, rows)
            for locale, rows in language_rows.items() if rows
        ],
    )


def dump_managed_literals_with_audit(path: Path) -> tuple[set[str], UnityExtractionAudit]:
    """Extract exact ECMA-335 user strings from a game script assembly."""
    try:
        from unity_managed_strings import managed_literal_strings
    except ImportError as exc:
        return set(), UnityExtractionAudit(
            path, "unavailable", source_kind="managed_literals", error=f"{type(exc).__name__}: {exc}"[:300]
        )
    found: set[str] = set()
    sources: dict[str, set[str]] = {}
    try:
        for offset, value in managed_literal_strings(path):
            if not dump_looks_jp(value):
                continue
            found.add(value)
            sources.setdefault(value, set()).add(f"{path.name}#US[{offset}]")
    except (OSError, ValueError) as exc:
        return found, UnityExtractionAudit(
            path,
            "partial" if found else "failed",
            source_kind="managed_literals",
            object_count=1,
            supported_object_count=1,
            key_count=len(found),
            error=f"{type(exc).__name__}: {exc}"[:300],
            key_sources=sources,
        )
    return found, UnityExtractionAudit(
        path,
        "extracted" if found else "empty",
        source_kind="managed_literals",
        object_count=1,
        supported_object_count=1,
        key_count=len(found),
        key_sources=sources,
    )


def _objects_with_xor_stream_closed(env):
    """Yield objects and deterministically release this dump's custom stream."""
    stream = getattr(env, "_localai_xor_stream", None)
    try:
        yield from env.objects
    finally:
        if stream is not None:
            stream.close()


def unity_serialized_file_scope(path: Path, obj) -> str:
    """Distinguish serialized files nested in one Unity bundle conservatively."""
    assets_file = getattr(obj, "assets_file", None)
    for name in ("path", "file_name", "name"):
        value = getattr(assets_file, name, None)
        if isinstance(value, str) and value:
            return f"{path.resolve()}::{value}"
    # UnityPy keeps each serialized file as one object. This fallback is only
    # used for pairing inside the current scan and avoids merging unknown files.
    return f"{path.resolve()}::object-{id(assets_file)}"


def _is_tmp_font_asset(obj) -> bool:
    """A TMP font can contain thousands of UTF-8 glyphs that resemble dialogue."""
    try:
        header = obj.parse_monobehaviour_head()
        if header.m_GameObject.m_PathID or not header.m_Name:
            return False
        script = header.m_Script.read()
        return (script.m_Namespace, script.m_ClassName) == ("TMPro", "TMP_FontAsset")
    except Exception:
        # Stripped games may omit the script. Preserve candidate text in that case.
        return False


def dump_file_jp_with_audit(path: Path) -> tuple[set[str], UnityExtractionAudit]:
    """Extract supported Unity text and retain why a container had no keys."""
    try:
        import UnityPy
    except ImportError:
        return set(), UnityExtractionAudit(
            path, "unavailable", container_signature=unity_container_signature(path), error="UnityPy unavailable"
        )
    found: set[str] = set()
    try:
        env, container_signature = unitypy_load_path(UnityPy, path)
    except Exception as exc:
        return found, UnityExtractionAudit(
            path,
            "failed",
            container_signature=getattr(exc, "container_signature", unity_container_signature(path)),
            error=f"{type(exc).__name__}: {exc}"[:300],
        )
    object_count = 0
    supported_object_count = 0
    japanese_string_table_count = 0
    non_japanese_string_table_count = 0
    opaque_object_count = 0
    raw_unavailable_object_count = 0
    key_sources: dict[str, set[str]] = {}
    japanese_string_table_key_sources: dict[str, set[str]] = {}
    binary_tables: list[l10n.LocalizationTable] = []
    json_localization_tables: list[l10n.JsonLocalizationTable] = []
    standard_tables: list[StandardLocalizationTable] = []
    for obj in _objects_with_xor_stream_closed(env):
        object_count += 1
        if obj.type.name not in ("MonoBehaviour", "TextAsset"):
            continue
        supported_object_count += 1
        object_found: set[str] = set()
        object_source = f"{path.name}#path_id={getattr(obj, 'path_id', '?')}"
        skip_non_japanese_string_table = False
        is_string_table = False
        try:
            parsed = obj.parse_as_dict()
            try:
                structured_entries = raw_standard_string_table_values(obj.get_raw_data(), parsed)
            except Exception:
                structured_entries = []
            if (obj.type.name == "TextAsset" and isinstance(parsed, dict)
                    and parsed.get("m_Name") in ("LineBreaking Leading Characters", "LineBreaking Following Characters")):
                # Unity's TextMesh Pro distributes its line-break character sets as TextAssets.
                continue
            named_table = (
                l10n.TABLE_NAME.fullmatch(parsed.get("m_Name", ""))
                if obj.type.name == "TextAsset" and isinstance(parsed, dict)
                and isinstance(parsed.get("m_Name"), str) else None
            )
            if named_table:
                kind, locale = named_table.groups()
                if locale != "Japanese":
                    non_japanese_string_table_count += 1
                    if locale != "ChineseSimplified":
                        continue
                try:
                    rows = l10n.read_rows(parsed.get("m_Script"))
                except (ValueError, TypeError):
                    opaque_object_count += 1
                    continue
                binary_tables.append(l10n.LocalizationTable(kind, locale, str(obj.path_id), rows))
                if locale == "Japanese":
                    japanese_string_table_count += 1
                    for row_id, value in rows.items():
                        if value.strip() and looks_jp(value) and not CTRL_RE.search(value):
                            found.add(value)
                            origin = f"{object_source}#table_key_id={row_id}"
                            key_sources.setdefault(value, set()).add(origin)
                            japanese_string_table_key_sources.setdefault(value, set()).add(origin)
                # Reading this binary object as loose strings would split lines
                # at ASCII punctuation and import other languages as Japanese.
                continue
            if obj.type.name == "TextAsset" and isinstance(parsed, dict):
                # Naninovel scenario localizations are explicit English-to-
                # Japanese documents.  Their record markers bind a visible
                # Japanese line to the compiled scenario; comments are source
                # English or commands and must never become model candidates.
                table_name = parsed.get("m_Name")
                try:
                    textasset_payload = l10n.textasset_script_bytes(
                        obj.get_raw_data(), table_name if isinstance(table_name, str) else None
                    )
                except (ValueError, TypeError):
                    textasset_payload = None
                if is_confirmed_opaque_bgm_textasset(table_name, textasset_payload):
                    opaque_object_count += 1
                    continue
                naninovel_payload = textasset_payload
                if naninovel_payload is not None and naninovel.is_japanese_localization_document(
                    naninovel_payload.decode("utf-8-sig")
                ):
                    for record in naninovel.read_japanese_localization_records(naninovel_payload):
                        value = record.text
                        if value.strip() and looks_jp(value) and not CTRL_RE.search(value):
                            found.add(value)
                            origin = f"{object_source}#naninovel_record={'|'.join(record.record_ids)}"
                            key_sources.setdefault(value, set()).add(origin)
                    continue
                # Some games keep all locales as JSON columns in one TextAsset.
                # The schema must explicitly name one ID, Japanese and Chinese
                # column; arbitrary JSON is never promoted to a language table.
                try:
                    try:
                        json_payload = textasset_payload
                        if json_payload is None:
                            raise ValueError("TextAsset script payload unavailable")
                    except (ValueError, TypeError):
                        # Synthetic test objects and unusual layouts can still
                        # use UnityPy's decoded field.  Real TextAssets prefer
                        # raw bytes to avoid lossy typetree string decoding.
                        json_payload = parsed.get("m_Script")
                    json_rows = l10n.read_json_localization_rows(json_payload)
                except (ValueError, TypeError, UnicodeDecodeError, json.JSONDecodeError):
                    json_rows = None
                if json_rows is not None:
                    json_localization_tables.append(l10n.JsonLocalizationTable(
                        table_name if isinstance(table_name, str) and table_name else "TextAsset",
                        str(obj.path_id), json_rows,
                    ))
                    japanese_string_table_count += 1
                    for row_id, pair in json_rows.items():
                        value = pair["ja"]
                        # This is an explicitly labelled Japanese column, so
                        # Japanese UI terms composed solely of Han characters
                        # (for example 装備) remain valid source text.
                        if isinstance(value, str) and value.strip() and looks_jp(value) and not CTRL_RE.search(value):
                            found.add(value)
                            origin = f"{object_source}#table_key_id={row_id}"
                            key_sources.setdefault(value, set()).add(origin)
                            japanese_string_table_key_sources.setdefault(value, set()).add(origin)
                    # Avoid the loose object/raw walkers reading this same
                    # explicitly bilingual payload as unlabeled Chinese text.
                    continue
            shared_data = (
                (parsed.get("m_SharedData") or parsed.get("sharedData"))
                if isinstance(parsed, dict)
                else None
            )
            external_scope = (
                _external_shared_scope(
                    obj,
                    shared_data.get("m_FileID", shared_data.get("fileID", 0)),
                    shared_data.get("m_PathID", shared_data.get("pathID", 0)),
                )
                if isinstance(shared_data, dict)
                else None
            )
            standard_table = standard_localization_table(
                parsed,
                str(obj.path_id),
                unity_serialized_file_scope(path, obj),
                external_scope,
                structured_entries or None,
            )
            if standard_table is not None:
                standard_tables.append(standard_table)
            table_locale = string_table_locale(parsed)
            if table_locale and not (table_locale == "ja" or table_locale.startswith("ja-")):
                # A bundle can contain tables for several locales. Never let a
                # raw-byte fallback pull Japanese-looking metadata from a
                # table whose declared locale is not Japanese.
                non_japanese_string_table_count += 1
                skip_non_japanese_string_table = True
            if skip_non_japanese_string_table:
                continue
            is_string_table = is_japanese_string_table(parsed)
            if is_string_table:
                japanese_string_table_count += 1
                for text, entry_id in structured_entries or string_table_entry_values(parsed):
                    if dump_looks_jp(text) or (
                        len(text.strip()) == 1 and bool(HAN_RE.fullmatch(text.strip()))
                    ):
                        object_found.add(text)
                        japanese_string_table_key_sources.setdefault(text, set()).add(
                            f"{object_source}#table_key_id={entry_id}"
                        )
            else:
                _walk_dump_strings(parsed, object_found)
                bc = parsed.get("bytecode") if isinstance(parsed, dict) else None
                if bc is not None:
                    for text in iter_bytecode_strings(bytes(bc)):
                        object_found.update(bytecode_display_keys(text))
        except Exception:
            opaque_object_count += 1
        try:
            raw = obj.get_raw_data()
        except Exception:
            raw = None
            raw_unavailable_object_count += 1
        if not is_string_table:
            for text in iter_bytecode_strings(raw or b""):
                object_found.update(bytecode_display_keys(text))
            object_found.update(raw_object_texts(
                raw or b"", serialized_fields=obj.type.name == "MonoBehaviour"
                and getattr(getattr(obj, "reader", None), "endian", "<") == "<",
            ))
        if object_found and obj.type.name == "MonoBehaviour" and not is_string_table and _is_tmp_font_asset(obj):
            continue
        found.update(object_found)
        for text in object_found:
            key_sources.setdefault(text, set()).add(object_source)
            if is_string_table:
                japanese_string_table_key_sources.setdefault(text, set()).add(object_source)
    if object_count == 0:
        status = "empty_environment"
    elif opaque_object_count:
        status = "partial" if found else "opaque"
    else:
        status = "extracted" if found else "empty"
    return found, UnityExtractionAudit(
        path,
        status,
        container_signature=container_signature,
        object_count=object_count,
        supported_object_count=supported_object_count,
        key_count=len(found),
        japanese_string_table_count=japanese_string_table_count,
        non_japanese_string_table_count=non_japanese_string_table_count,
        opaque_object_count=opaque_object_count,
        raw_unavailable_object_count=raw_unavailable_object_count,
        key_sources=key_sources,
        japanese_string_table_key_sources=japanese_string_table_key_sources,
        binary_tables=binary_tables,
        json_localization_tables=json_localization_tables,
        standard_localization_tables=standard_tables,
    )


def dump_file_jp(path: Path) -> set[str]:
    """Compatibility wrapper for callers that only need the extracted keys."""
    return dump_file_jp_with_audit(path)[0]


def unmatched_has_kana(text: str) -> bool:
    return bool(HIRA_RE.search(text) or KATA_RE.search(text))


def parse_unmatched_log(text: str) -> list[str]:
    found: list[str] = []
    seen: set[str] = set()
    for line in text.splitlines():
        idx = line.find(UNMATCHED_PREFIX)
        if idx < 0:
            continue
        src = xuat_unescape(line[idx + len(UNMATCHED_PREFIX) :].strip())
        if not src or src in seen or not unmatched_has_kana(src):
            continue
        seen.add(src)
        found.append(src)
    return found


def compose_from_map(src: str, mapping: dict[str, str]) -> str | None:
    cur = mapping.get(src, "")
    if cur and not is_identity(src, cur) and not HIRA_RE.search(cur):
        return cur if safe_body(src,cur) else None
    parts = src.split("\n")
    if len(parts) > 1:
        dests: list[str] = []
        for part in parts:
            if not part:
                dests.append("")
                continue
            got = compose_from_map(part, mapping)
            if not got:
                return None
            dests.append(got)
        return "\n".join(dests)
    for pref in ELLIPSIS_PREFIXES:
        if not src.startswith(pref):
            continue
        rest = src[len(pref) :]
        if not rest:
            continue
        got = compose_from_map(rest, mapping)
        if got:
            return pref + got
    for pref in ELLIPSIS_PREFIXES:
        if not src.endswith(pref):
            continue
        rest = src[: -len(pref)]
        if not rest:
            continue
        got = compose_from_map(rest, mapping)
        if got:
            return got + pref
    for punct in TRAILING_PUNCT:
        if not src.endswith(punct):
            continue
        rest = src[: -len(punct)]
        if not rest:
            continue
        got = compose_from_map(rest, mapping)
        if got:
            return got + punct
    sprite = SPRITE_TAIL_RE.search(src)
    if sprite and sprite.start() > 0:
        got = compose_from_map(src[: sprite.start()], mapping)
        if got:
            return got + sprite.group()
    tag = SPRITE_TAG_RE.search(src)
    if tag and tag.start() > 0:
        got = compose_from_map(src[: tag.start()], mapping)
        if got:
            return got + tag.group()
    for sep in ELLIPSIS_PREFIXES:
        if sep not in src:
            continue
        parts = src.split(sep)
        if len(parts) < 2:
            continue
        dests: list[str] = []
        ok = True
        for part in parts:
            if not part:
                dests.append("")
                continue
            got = compose_from_map(part, mapping)
            if not got:
                ok = False
                break
            dests.append(got)
        if ok and any(dests):
            return sep.join(dests)
    return None


def variant_pairs(src: str, dst: str) -> list[tuple[str, str]]:
    """One-level runtime decorations: ellipsis prefix/suffix and trailing punct."""
    if (
        not src
        or not dst
        or is_kana_chart(src)
        or is_regex_key(src)
        or is_identity(src, dst)
        or HIRA_RE.search(dst)
        or not safe_body(src,dst)
    ):
        return []
    out: list[tuple[str, str]] = []
    if not src.startswith(ELLIPSIS_PREFIXES):
        for pref in ELLIPSIS_PREFIXES:
            out.append((pref + src, pref + dst))
    if not src.endswith(ELLIPSIS_PREFIXES):
        for pref in ELLIPSIS_PREFIXES:
            out.append((src + pref, dst + pref))
    if not src.endswith(TRAILING_PUNCT):
        for punct in TRAILING_PUNCT:
            out.append((src + punct, dst + punct))
    if not src.endswith(ELLIPSIS_PREFIXES) and not src.endswith(TRAILING_PUNCT):
        for pref in ELLIPSIS_PREFIXES:
            for punct in TRAILING_PUNCT:
                out.append((src + pref + punct, dst + pref + punct))
    return out


def expand_variant_keys(folder: Path) -> int:
    """Write exact keys for dump dests plus runtime …… / ? / !. Not display matching."""
    if not folder.is_dir():
        return 0
    mapping = load_all_maps(folder, skip_names={VARIANT_NAME})
    variants: dict[str, str] = {}
    for src, dst in mapping.items():
        for vs, vd in variant_pairs(src, dst):
            cur = mapping.get(vs, "")
            if cur and not is_identity(vs, cur) and not HIRA_RE.search(cur):
                continue
            variants[vs] = vd
    write_xuat(folder / VARIANT_NAME, variants)
    log(f"variant keys {len(variants)} -> {VARIANT_NAME}")
    return len(variants)


def migrate_unmatched_file(folder: Path) -> None:
    """00_unmatched sorted before 01_filled and lost to identity dests."""
    old = folder / "00_unmatched.txt"
    dest = folder / UNMATCHED_NAME
    if not old.is_file() or old.resolve() == dest.resolve():
        return
    merged = parse_xuat(old)
    if dest.is_file():
        merged.update(parse_xuat(dest))
    if merged:
        write_xuat(dest, merged)
    old.unlink()


def ingest_unmatched_log(
    root: Path, text: str | None = None, *, preserve_existing: bool = False
) -> int:
    """Turn BruteForceFix unmatched lines into exact glossary keys.

    Dump splits newline / drops runtime ellipsis. Screen text is the joined form.
    Write the exact keys; do not add more display-side matching heuristics.
    """
    folder = text_dir(root)
    folder.mkdir(parents=True, exist_ok=True)
    migrate_unmatched_file(folder)
    ledger_keys = read_runtime_unmatched_ledger(root) if text is None else []
    log_path = bepinex_log_path(root)
    if text is None:
        if not log_path.is_file():
            if not ledger_keys:
                expand_variant_keys(folder)
                return 0
            text = ""
        else:
            text = log_path.read_text(encoding="utf-8", errors="replace")
    keys = [k for k in dict.fromkeys(ledger_keys + parse_unmatched_log(text)) if not is_kana_chart(k)]
    if not keys:
        expand_variant_keys(folder)
        return 0
    mapping = load_all_maps(folder)
    complete_tskt = tskt_complete_display_keys(folder)
    translated_tskt = sorted(
        source for source in complete_tskt
        if tskt_frame_translation_is_safe(source, mapping.get(source, ""))
    )
    extracted = parse_xuat(folder / UNMATCHED_NAME) if (folder / UNMATCHED_NAME).is_file() else {}
    added = 0
    for src in keys:
        # TSKT emits growing typewriter prefixes through the same display hook.
        # Suppress only a strict prefix of a proven complete story/frame key
        # that already has Chinese. A complete script key (including a short
        # sentence) always remains eligible for normal catch-up.
        at = bisect.bisect_left(translated_tskt, src)
        is_typewriter_prefix = (
            src not in complete_tskt
            and at < len(translated_tskt)
            and len(translated_tskt[at]) > len(src)
            and translated_tskt[at].startswith(src)
        )
        if is_typewriter_prefix:
            continue
        cur = mapping.get(src, "")
        if cur and not is_identity(src, cur) and (
            preserve_existing or not HIRA_RE.search(cur)
        ):
            continue
        dst = compose_from_map(src, mapping) or extracted.get(src) or src
        if dst and dst != src:
            dst = polish_filled_dest(src, dst, terms=load_term_dests(folder))
            if not safe_body(src,dst):
                if src in extracted:
                    continue
                dst = src
        if src not in extracted:
            added += 1
        extracted[src] = dst
        mapping[src] = dst
    if extracted:
        write_xuat(folder / UNMATCHED_NAME, extracted)
        log(f"unmatched 收进 {UNMATCHED_NAME} new={added} total={len(extracted)}")
    expand_variant_keys(folder)
    return added


def shipped_display_translation(values: set[str]) -> str | None:
    """Pick a shipped spelling only if all rows agree on the displayed wording."""
    if not values or any(not value or not value.strip() for value in values):
        return None
    if len(values) == 1:
        return next(iter(values))
    if any(re.search(r"[<>{}\r\n]", value) for value in values):
        return None
    # Limit comma equivalence to Chinese prose: numeric separators and command
    # syntax can carry meaning. Keep every original spelling in the row report.
    equivalent = {
        re.sub(r"(?<=[\u3400-\u9fff]),(?=[\u3400-\u9fff])", "，", v).replace("…", "...")
        for v in values
    }
    return min(values, key=lambda v: (v.count("...") + v.count(","), v)) if len(equivalent) == 1 else None


def dump_addressable_jp(root: Path) -> int:
    """Pull local Unity resources and bounded StreamingAssets text before play."""
    asset_files = iter_unity_asset_files(root)
    streaming_text_files = iter_unity_streaming_text_files(root)
    managed_assemblies = iter_unity_managed_assemblies(root)
    if asset_files:
        # Keep this at the preparation boundary so Unity 6 Addressables are
        # never silently recorded as opaque merely because an older parser was
        # already installed on the user's Python.
        ensure_supported_unitypy()
    found: set[str] = set()
    sources: dict[str, set[str]] = {}
    japanese_string_table_sources: dict[str, set[str]] = {}
    audits: list[UnityExtractionAudit] = []
    bilingual = []
    json_bilingual = []
    standard_tables: list[StandardLocalizationTable] = []
    target_candidates: dict[str, set[str | None]] = {}
    tskt_reports: list[dict] = []
    tskt_ruby_readings: set[str] = set()
    tskt_ruby_source_keys: set[str] = set()
    ordinary_source_keys: set[str] = set()
    files = sorted(
        set(asset_files).union(streaming_text_files, managed_assemblies),
        key=lambda path: str(path).casefold(),
    )
    for i, path in enumerate(files):
        if path in managed_assemblies:
            keys, audit = dump_managed_literals_with_audit(path)
        elif path in streaming_text_files:
            keys, audit = dump_streaming_text_with_audit(path)
        else:
            keys, audit = dump_file_jp_with_audit(path)
            ordinary_source_keys.update(keys)
            # TSKT games serialize their story payload in a private field that
            # UnityPy cannot type-read from IL2CPP.  Parse it only after the
            # positive MonoScript identity check; never broaden raw scanning.
            try:
                from unity_tskt import dump_tskt_story_assets
                tskt = dump_tskt_story_assets(path, unitypy_load=unitypy_load_path)
                if tskt.assets:
                    keys = set(keys).union(tskt.keys)
                    tskt_ruby_readings.update(tskt.ruby_readings)
                    tskt_ruby_source_keys.update(
                        source for source in tskt.keys
                        if japanese_ruby_visible_text(source) != source
                    )
                    for src, origins in tskt.sources.items():
                        audit.key_sources.setdefault(src, set()).update(origins)
                    tskt_reports.append({
                        "path": str(path.relative_to(root)).replace("\\", "/"),
                        "assets": tskt.assets,
                        "han_only_review_sources": {src: sorted(origins) for src, origins in sorted(tskt.review_keys.items())},
                    })
            except (ImportError, OSError, ValueError):
                pass
        audits.append(audit)
        relative = str(path.relative_to(root)).replace("\\", "/")
        standard_tables.extend(audit.standard_localization_tables or [])
        for table in l10n.bilingual_tables(audit.binary_tables or [], relative):
            bilingual.append(table)
            for pair in table["rows"].values():
                target_candidates.setdefault(pair["ja"], set()).add(pair["zh-Hans"])
        for table in audit.json_localization_tables or []:
            paired = l10n.json_bilingual_table(table, relative)
            json_bilingual.append(paired)
            for pair in paired["rows"].values():
                if isinstance(pair["ja"], str):
                    target_candidates.setdefault(pair["ja"], set()).add(pair["zh-Hans"])
        for src in keys:
            found.add(src)
            object_sources = (audit.key_sources or {}).get(src, set())
            if object_sources:
                sources.setdefault(src, set()).update(
                    f"{relative}#{source.partition('#')[2]}" for source in object_sources
                )
                table_object_sources = (audit.japanese_string_table_key_sources or {}).get(src, set())
                if table_object_sources:
                    japanese_string_table_sources.setdefault(src, set()).update(
                        f"{relative}#{source.partition('#')[2]}" for source in table_object_sources
                    )
            else:
                sources.setdefault(src, set()).add(relative)
        if i and i % 500 == 0:
            log(f"预抽 {i}/{len(files)} unique={len(found)}")
    standard_bilingual = list(standard_bilingual_tables(standard_tables, "cross_bundle"))
    for table in standard_bilingual:
        for pair in table["rows"].values():
            target_candidates.setdefault(pair["ja"], set()).add(pair["zh-Hans"])
    folder = text_dir(root)
    folder.mkdir(parents=True, exist_ok=True)
    # Do not treat a reading as annotation-only when the ordinary extractor
    # has also found it as an independent original key.
    protected_tskt_ruby_readings = tskt_ruby_readings.difference(ordinary_source_keys)
    write_tskt_ruby_identities(folder, protected_tskt_ruby_readings)
    report_path = folder / PREEXTRACT_SOURCES_NAME
    try:
        previous_report = json.loads(report_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        previous_report = {}
    accepted_same_form = [
        src
        for src in previous_report.get("same_form_accepted", [])
        if isinstance(src, str)
    ]
    # XUnity dictionaries are keyed by visible text. Keep contextual alternatives
    # in the row-level report, and only install a translation all its IDs share.
    shipped = {
        src: selected for src, values in target_candidates.items()
        if src in found and (selected := shipped_display_translation(values)) is not None
    }
    contextual_only = sorted(
        src
        for src, values in target_candidates.items()
        if src not in shipped and len({dst for dst in values if dst and dst.strip()}) > 1
    )
    accepted_same_form.extend(src for src, dst in shipped.items() if src == dst)
    source_report = {
        "schema": 1,
        "candidate_files": len(files),
        "audits": [
            {
                "path": str(audit.path.relative_to(root)).replace("\\", "/"),
                "status": audit.status,
                "source_kind": audit.source_kind,
                "container_signature": audit.container_signature,
                "object_count": audit.object_count,
                "supported_object_count": audit.supported_object_count,
                "key_count": audit.key_count,
                "japanese_string_table_count": audit.japanese_string_table_count,
                "non_japanese_string_table_count": audit.non_japanese_string_table_count,
                "opaque_object_count": audit.opaque_object_count,
                "raw_unavailable_object_count": audit.raw_unavailable_object_count,
                "error": audit.error,
            }
            for audit in audits
        ],
        "sources": {src: sorted(paths) for src, paths in sorted(sources.items())},
        "japanese_string_table_sources": {
            src: sorted(paths) for src, paths in sorted(japanese_string_table_sources.items())
        },
        "same_form_accepted": sorted(set(accepted_same_form)),
        # Static XUnity dictionaries use only visible text as their key. Keep
        # conflicting shipped translations as table rows for an ID-aware
        # resource path and exclude them from context-free model filling.
        "contextual_only_string_table_keys": contextual_only,
        "binary_localization_tables": bilingual,
        "json_localization_tables": json_bilingual,
        "standard_localization_tables": standard_bilingual,
        "tskt_story_assets": tskt_reports,
        # TSKT renders these as furigana widgets, not independently
        # translatable dialogue. The list is emitted only after strict class
        # identity plus the Japanese-ruby grammar have both been confirmed.
        "tskt_ruby_reading_keys": sorted(protected_tskt_ruby_readings),
        "tskt_ruby_source_keys": sorted(tskt_ruby_source_keys),
    }
    write_utf8_atomic(report_path, json.dumps(source_report, ensure_ascii=False, indent=2) + "\n")
    if not found:
        return 0
    # Generated punctuation and whitespace variants may predate discovery of
    # an exact shipped row. They are regenerated after preparation.
    mapping = load_all_maps(folder, skip_names={VARIANT_NAME})
    added = 0
    extracted = parse_xuat(folder / PREEXTRACT_NAME) if (folder / PREEXTRACT_NAME).is_file() else {}
    for src in sorted(found, key=lambda s: (len(s), s)):
        # Keep the extraction evidence above. Even src=src can change the
        # visible string when the plugin falls through to a longer prefix.
        if src not in shipped and is_kana_chart(src):
            continue
        cur = mapping.get(src, "")
        if src in target_candidates and cur and cur != src:
            continue
        if cur and not is_identity(src, cur) and not HIRA_RE.search(cur):
            continue
        composed = shipped.get(src) if src in target_candidates else compose_from_map(src, mapping)
        dst = composed or extracted.get(src) or mapping.get(src) or src
        if src not in extracted:
            added += 1
        extracted[src] = dst
        mapping[src] = dst
    write_xuat(folder / PREEXTRACT_NAME, extracted)
    failed = sum(audit.status == "failed" for audit in audits)
    empty = sum(audit.status == "empty" for audit in audits)
    log(
        f"Unity 预抽 unique={len(found)} new={added} failed={failed} empty={empty} "
        f"-> {PREEXTRACT_NAME}"
    )
    return added


def japanese_string_table_review(folder: Path) -> tuple[set[str], set[str]]:
    """Return confirmed Japanese table keys and accepted same-form translations."""
    path = folder / PREEXTRACT_SOURCES_NAME
    try:
        report = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return set(), set()
    source_map = report.get("japanese_string_table_sources", {})
    accepted = report.get("same_form_accepted", [])
    keys = set(source_map) if isinstance(source_map, dict) else set()
    accepted_keys = {src for src in accepted if isinstance(src, str)} if isinstance(accepted, list) else set()
    # Naninovel managed-text locale documents have the same stable ID/property
    # needed for model-approved same-form handling. They are collected by the
    # dedicated native provider, not the loose string extractor.
    for native_name in ("00_naninovel_sources.json", "00_naninovel_managed_sources.json"):
        native_path = folder / native_name
        try:
            native_report = json.loads(native_path.read_text(encoding="utf-8"))
            native_sources = native_report.get("same_form_sources", {})
            if isinstance(native_sources, dict):
                keys.update(source for source in native_sources if isinstance(source, str))
            native_accepted = native_report.get("same_form_accepted", [])
            if isinstance(native_accepted, list):
                accepted_keys.update(source for source in native_accepted if isinstance(source, str))
        except (OSError, json.JSONDecodeError):
            pass
    return keys, accepted_keys


def contextual_only_string_table_keys(folder: Path) -> set[str]:
    """Keys unsafe for context-free model filling in this verified game."""
    path = folder / PREEXTRACT_SOURCES_NAME
    try:
        report = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return set()
    blocked = {
        src
        for src in report.get("contextual_only_string_table_keys", [])
        if isinstance(src, str)
    }
    # A positively identified TSKT ruby reading is drawn by the framework as a
    # phonetic annotation. XUnity may separately observe it at runtime, but it
    # must stay Japanese instead of becoming a spurious one-word translation.
    blocked.update(
        src for src in report.get("tskt_ruby_reading_keys", []) if isinstance(src, str)
    )
    return blocked


def tskt_ruby_source_keys(folder: Path) -> set[str]:
    """Exact source keys whose ruby grammar was proven in this game's TSKT assets."""
    path = folder / PREEXTRACT_SOURCES_NAME
    try:
        report = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return set()
    values = report.get("tskt_ruby_source_keys", [])
    keys = {value for value in values if isinstance(value, str)} if isinstance(values, list) else set()
    if keys:
        return keys
    # Manifests created before the explicit field still retain the positively
    # identified TSKT continuation segments. Recover only ruby-bearing exact
    # segment keys; never infer from arbitrary generic Unity text.
    assets = report.get("tskt_story_assets", [])
    if not isinstance(assets, list):
        return set()
    for asset_report in assets:
        if not isinstance(asset_report, dict):
            continue
        story_assets = asset_report.get("assets", [])
        if not isinstance(story_assets, list):
            continue
        for story_asset in story_assets:
            if not isinstance(story_asset, dict):
                continue
            for continuation in story_asset.get("continuations", []):
                if not isinstance(continuation, dict):
                    continue
                for source in continuation.get("segment_keys", []):
                    if isinstance(source, str) and japanese_ruby_visible_text(source) != source:
                        keys.add(source)
    return keys


def tskt_complete_display_keys(folder: Path) -> set[str]:
    """Exact structured segments and generated complete TSKT frames only."""
    keys = set(parse_xuat(folder / TSKT_FULL_FRAME_NAME))
    try:
        report = json.loads((folder / PREEXTRACT_SOURCES_NAME).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return keys
    for group in report.get("tskt_story_assets", []):
        if not isinstance(group, dict):
            continue
        for asset in group.get("assets", []):
            if not isinstance(asset, dict):
                continue
            for continuation in asset.get("continuations", []):
                if isinstance(continuation, dict):
                    segments = [
                        japanese_ruby_visible_text(value)
                        for value in continuation.get("segment_keys", [])
                        if isinstance(value, str)
                    ]
                    # Runtime shows ruby bases and keeps the script's existing
                    # newlines/indentation.  Protect both complete segments and
                    # their complete frame even before a cache/translation exists.
                    keys.update(segments)
                    if segments:
                        keys.add("".join(segments))
    return keys


def tskt_han_only_review_keys(folder: Path) -> set[str]:
    """Return exact Han-only TSKT story keys that still require model review.

    These keys have already been tied to a decoded TSKT story asset. They are
    deliberately narrower than arbitrary Han text: a Japanese phrase can be
    written solely with shared Han characters, while generic CJK UI text is
    often already valid Chinese. ``same_form_accepted`` remains the durable
    opt-out after a model has deliberately retained the original spelling.
    """
    path = folder / PREEXTRACT_SOURCES_NAME
    try:
        report = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return set()
    keys: set[str] = set()
    groups = report.get("tskt_story_assets", [])
    if not isinstance(groups, list):
        return keys
    for group in groups:
        if not isinstance(group, dict):
            continue
        review = group.get("han_only_review_sources", {})
        if isinstance(review, dict):
            keys.update(source for source in review if isinstance(source, str))
        # Keep accepting the short-lived nested shape produced by early
        # fixtures, while production manifests store this audit beside
        # ``assets`` in the outer TSKT report record.
        assets = group.get("assets", [])
        if not isinstance(assets, list):
            continue
        for asset in assets:
            if not isinstance(asset, dict):
                continue
            nested_review = asset.get("han_only_review_sources", {})
            if isinstance(nested_review, dict):
                keys.update(source for source in nested_review if isinstance(source, str))
    return keys


def write_tskt_ruby_identities(folder: Path, readings: set[str]) -> None:
    """Keep verified TSKT furigana Japanese unless the user owns that key.

    ``00_terms.txt`` is the explicit user glossary.  It takes priority over
    this generated safety table; machine-generated fill/unmatched files do
    not.  A reading observed as a separate original source is excluded by the
    caller, so this function never suppresses an independent dialogue line.
    """
    path = folder / TSKT_RUBY_NAME
    existing = parse_xuat(path) if path.is_file() else {}
    terms = load_term_dests(folder)
    changed = False
    for reading in sorted(readings):
        user_value = terms.get(reading, "")
        if user_value and user_value != reading:
            if reading in existing:
                del existing[reading]
                changed = True
            continue
        if existing.get(reading) != reading:
            existing[reading] = reading
            changed = True
    if changed or (readings and not path.is_file()):
        write_xuat(path, existing)


def accept_same_form_string_table_translation(folder: Path, src: str) -> None:
    """Persist an explicit model acceptance for a same-glyph Japanese table key."""
    path = folder / PREEXTRACT_SOURCES_NAME
    try:
        report = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        report = {}
    table_sources = report.get("japanese_string_table_sources", {})
    is_tskt_han_review = src in tskt_han_only_review_keys(folder)
    if (not isinstance(table_sources, dict) or src not in table_sources) and not is_tskt_han_review:
        for native_name in ("00_naninovel_sources.json", "00_naninovel_managed_sources.json"):
            native_path = folder / native_name
            try:
                native_report = json.loads(native_path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                continue
            native_sources = native_report.get("same_form_sources", {})
            if not isinstance(native_sources, dict) or src not in native_sources:
                continue
            accepted = native_report.get("same_form_accepted", [])
            accepted_values = {value for value in accepted if isinstance(value, str)} if isinstance(accepted, list) else set()
            if src in accepted_values:
                return
            accepted_values.add(src)
            native_report["same_form_accepted"] = sorted(accepted_values)
            write_utf8_atomic(native_path, json.dumps(native_report, ensure_ascii=False, indent=2) + "\n")
            return
        return
    accepted = report.get("same_form_accepted", [])
    accepted_values = {value for value in accepted if isinstance(value, str)} if isinstance(accepted, list) else set()
    if src in accepted_values:
        return
    accepted_values.add(src)
    report["same_form_accepted"] = sorted(accepted_values)
    write_utf8_atomic(path, json.dumps(report, ensure_ascii=False, indent=2) + "\n")


def is_identity(src: str, dst: str) -> bool:
    return bool(src) and src == dst and looks_jp(src)


def is_regex_key(src: str) -> bool:
    return src.startswith("r:") or src.startswith("sr:")


def dictionary_paths(folder: Path, *, skip_names: set[str] | None = None):
    skip = skip_names or set()
    # The in-game table loads automatic dumps first, then the numbered glossaries.
    for path in sorted(folder.glob("*.txt"), key=lambda p: (not p.name.startswith("_"), p.name)):
        if not path.name.startswith("_Misses") and path.name not in skip:
            yield path


def load_all_maps(folder: Path, *, skip_names: set[str] | None = None) -> dict[str, str]:
    data: dict[str, str] = {}
    for path in dictionary_paths(folder, skip_names=skip_names):
        data.update(parse_xuat(path))
    return data


def trace_text(root: Path, source: str) -> dict:
    """Look up an exact display key using the same precedence as the game plugin."""
    folder = text_dir(root)
    report_path = folder / PREEXTRACT_SOURCES_NAME
    report = json.loads(report_path.read_text(encoding="utf-8")) if report_path.is_file() else {}
    observed = next((r for r in read_runtime_unmatched_ledger_records(root) if r.source == source), None)
    winner = value = None
    for path in dictionary_paths(folder):
        match = parse_xuat(path).get(source)
        if match is not None:
            winner, value = path.name, match
    hooks = diagnose_hooks(root)
    return {
        "source": source,
        "offline_scan_available": bool(report),
        "offline_sources": report.get("sources", {}).get(source, []),
        "runtime_observed": observed is not None,
        "runtime_origin": observed.origin if observed else None,
        "dictionary_file": winner,
        "translation": value,
        "last_game_log": hooks.code,
    }


def xuat_installed(root: Path, backend: str | None = None) -> bool:
    plugin = root / XUAT_PLUGIN_DIR
    entries = XUAT_ENTRIES.get(backend or detect_backend(root), ())
    return any(path.is_file() and path.stat().st_size for path in (plugin / entry for entry in entries))


def _is_bruteforce_image(data: mmap.mmap) -> bool:
    """Check the managed metadata of our helper without importing or executing it."""
    from unity_managed_strings import _metadata_root

    try:
        start, size = _metadata_root(data)
    except ValueError:
        return False
    # Check identifiers in the ECMA-335 #Strings stream. Names appearing
    # only in arbitrary string literals or in an appended blob do not count.
    header = data.find(b"#Strings\0", start, start + size)
    if data[start:start + 4] != b"BSJB" or header < start + 8:
        return False
    offset, length = struct.unpack_from("<II", data, header - 8)
    if offset + length > size:
        return False
    return all(
        data.find(marker, start + offset, start + offset + length) >= 0 for marker in (
            b"AutoTranslator.IL2CPP.BruteForceFix\0", b"AutoTranslatorBruteForceFixPlugin\0",
            b"BepInEx.Unity.IL2CPP\0",
        )
    )


def install_bruteforce_fix(root: Path, backend: str) -> str:
    """The helper DLL references BepInEx.Unity.IL2CPP and cannot load on Mono."""
    if backend != "il2cpp":
        return ""
    dest = root / "BepInEx" / "plugins" / BRUTEFORCE_DLL
    if dest.is_file() and _installed_digest(root, dest) != _managed_digest(dest):
        warning = "已有 BruteForceFix 显示补丁经过修改或归属不明，已保留原文件，未替换。"
        log(warning)
        return warning
    relative = Path("bruteforce/bin/BruteForceFix.dll")
    reason = f"未找到 {relative}"
    for folder in vendor_dirs():
        src = folder / relative
        try:
            if not src.is_file():
                continue
            if src.resolve() != folder.resolve() / relative:
                reason = f"忽略链接到其他位置的 {src}"
                continue
            with src.open("rb") as file, mmap.mmap(file.fileno(), 0, access=mmap.ACCESS_READ) as data:
                if not _is_bruteforce_image(data):
                    reason = f"文件与预期的 IL2CPP 补丁不符（{src}）"
                    continue
                dest.parent.mkdir(parents=True, exist_ok=True)
                handle, temporary = tempfile.mkstemp(dir=dest.parent, suffix=".tmp")
                try:
                    with os.fdopen(handle, "wb") as output:
                        shutil.copyfileobj(data, output)
                    os.replace(temporary, dest)
                finally:
                    Path(temporary).unlink(missing_ok=True)
            log(f"已安装 IL2CPP 显示补丁 {src}")
            return ""
        except (ImportError, ValueError, OSError) as exc:
            reason = f"无法使用 {src}（{exc}）"
    if dest.is_file():
        log(f"{reason}，保留已有的 {BRUTEFORCE_DLL}。")
        return ""
    warning = f"可选显示补丁 BruteForceFix 未安装，部分 IL2CPP 对白可能仍显示原文。{reason}。"
    log(warning)
    return warning


def _check_repair_targets(root: Path, *archives: zipfile.ZipFile) -> None:
    """A missing proxy may trigger full extraction, including manual plugin edits."""
    state = trusted_managed_state(root)
    if state is None:
        return  # Fresh installations have already rejected foreign Mod directories.
    owned = {item["path"].casefold(): item.get("after_sha256") for item in state["entries"]}
    for archive in archives:
        for item in archive.infolist():
            relative = item.filename.replace("\\", "/")
            if item.is_dir() or relative.casefold().startswith("dotnet/"):
                continue  # Shared .NET files have their own byte-for-byte check.
            target = root / relative
            if target.exists() and (not target.is_file()
                                    or owned.get(relative.casefold()) != _managed_digest(target)):
                raise RuntimeError(f"重新安装会覆盖已修改或未托管的文件，已停止：{target}")


def _install_runtime(root: Path, runtime: zipfile.ZipFile, created: set[Path] | None) -> None:
    # A game may already ship .NET. Check collisions before extracting either
    # package and track only the files we actually create in the shared folder.
    regular = []
    additions = []
    for item in runtime.infolist():
        if item.is_dir():
            continue
        target = root / item.filename
        if not item.filename.replace("\\", "/").casefold().startswith("dotnet/"):
            regular.append(item)
        elif not target.exists():
            additions.append((item, target))
        else:
            with runtime.open(item) as stream:
                expected = hashlib.file_digest(stream, "sha256").hexdigest()
            if not target.is_file() or _managed_digest(target) != expected:
                raise RuntimeError(f"游戏已有不同的运行库文件，未覆盖：{target}")
    for item, target in additions:
        target.parent.mkdir(parents=True, exist_ok=True)
        with runtime.open(item) as source, target.open("xb") as output:
            if created is not None:
                created.add(target)
            shutil.copyfileobj(source, output)
    runtime.extractall(root, members=regular)


def install_plugins(root: Path, backend: str, exe: Path | None = None, *, created_runtime: set[Path] | None = None) -> str:
    if backend not in BEPINEX_CORE:
        raise RuntimeError(f"unrecognized Unity backend: {backend}")
    selected_exe = exe or find_game_exe(root)
    x64 = selected_exe is None or pe_is_64bit(selected_exe)
    core = root / BEPINEX_CORE[backend]
    if (pe_machine(root / "winhttp.dll") == (PE_MACHINE_X64 if x64 else PE_MACHINE_X86)
            and core.is_file() and core.stat().st_size and xuat_installed(root, backend)):
        log("插件已在，跳过解压。")
    else:
        be, xuat = ensure_plugin_zips(backend, selected_exe, x64=x64)
        names = plugin_zip_names(backend, x64=x64)
        try:
            # Recheck both open handles before writing: the selected pack may
            # have changed during a download of the other package.
            with zipfile.ZipFile(be) as runtime, zipfile.ZipFile(xuat) as translator:
                _check_plugin_layout(runtime, names[0][0])
                _check_plugin_layout(translator, names[1][0])
                _check_repair_targets(root, runtime, translator)
                log(f"解压 {be}")
                _install_runtime(root, runtime, created_runtime)
                log(f"解压 {xuat}")
                translator.extractall(root, members=(m for m in translator.infolist() if not m.is_dir()))
        except (ValueError, EOFError, zipfile.BadZipFile, zlib.error) as exc:
            raise RuntimeError(f"无法安装 Unity 插件包（{exc}）。") from exc
    return install_bruteforce_fix(root, backend)


def set_ini_key(path: Path, section: str, key: str, value: str) -> None:
    text = path.read_text(encoding="utf-8-sig") if path.is_file() else ""
    lines = text.splitlines()
    sec = f"[{section}]"
    out: list[str] = []
    in_sec = False
    found_sec = False
    found_key = False
    for line in lines:
        stripped = line.strip()
        if stripped.startswith("[") and stripped.endswith("]"):
            if in_sec and not found_key:
                out.append(f"{key}={value}")
                found_key = True
            in_sec = stripped.lower() == sec.lower()
            if in_sec:
                found_sec = True
            out.append(line)
            continue
        if in_sec and stripped.lower().startswith(key.lower() + "="):
            out.append(f"{key}={value}")
            found_key = True
            continue
        out.append(line)
    if in_sec and not found_key:
        out.append(f"{key}={value}")
        found_key = True
    if not found_sec:
        if out and out[-1].strip():
            out.append("")
        out.append(sec)
        out.append(f"{key}={value}")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(out) + "\n", encoding="utf-8")


def write_translator_config(root: Path, backend: str | None = None) -> Path:
    cfg = root / "BepInEx" / "config" / "AutoTranslatorConfig.ini"
    if cfg.is_file():
        original = _before_legacy_play(cfg, _installed_digest(root, cfg))
        if original is not None:
            cfg.write_bytes(original)
    defaults = {
        ("Service", "Endpoint"): "",
        ("Service", "FallbackEndpoint"): "",
        ("General", "Language"): "zh-CN",
        ("General", "FromLanguage"): "ja",
        ("Files", "Directory"): r"Translation\zh-CN",
        ("Files", "OutputFile"): r"Translation\zh-CN\Text\_AutoGeneratedTranslations.txt",
        ("TextFrameworks", "EnableIMGUI"): "False",
        ("TextFrameworks", "EnableUGUI"): "True",
        ("TextFrameworks", "EnableNGUI"): "True",
        ("TextFrameworks", "EnableTextMeshPro"): "True",
        ("TextFrameworks", "EnableFairyGUI"): "True",
        ("TextFrameworks", "EnableUIElements"): "True",
        ("Behaviour", "UseStaticTranslations"): "True",
        # The IL2CPP helper reloads itself in LateUpdate.  Mono relies on the
        # XUnity file watcher for its runtime auto-fill path.
        ("Behaviour", "ReloadTranslationsOnFileChange"): "True" if backend == "mono" else "False",
        ("Behaviour", "MaxRetryCount"): "3",
        ("Behaviour", "EnableSilentMode"): "False",
        ("Behaviour", "IgnoreVirtualTextSetterCallingRules"): "True",
        # IL2CPP XUAT text setters ship Harmony Prefix/Postfix only.
        # True skips Harmony and then fails: "no alternate MonoMod hook".
        ("Behaviour", "ForceMonoModHooks"): "False",
        ("Behaviour", "EnableTextPathLogging"): "False",
    }
    if not cfg.is_file():
        cfg.parent.mkdir(parents=True, exist_ok=True)
        cfg.write_text(
            "[Service]\nEndpoint=\nFallbackEndpoint=\n\n"
            "[General]\nLanguage=zh-CN\nFromLanguage=ja\n",
            encoding="utf-8",
        )
    for (section, key), value in defaults.items():
        set_ini_key(cfg, section, key, value)
    # A bare system-font name only works with dynamic TMP font creation. Old
    # TMP (for example the 1.x line) has no compatible CreateFontAsset API, so
    # XUnity falls back to Resources.Load and leaves Chinese glyphs missing.
    # Preserve a real user choice; replace only our legacy default or a blank
    # value with the matching upstream SDF bundle when one is available.
    configured = _ini_value(cfg, "Behaviour", "FallbackFontTextMeshPro")
    installed_old_tmp_fallback = False
    if configured in {None, "", TMP_FONT_DEFAULT}:
        fallback = install_old_tmp_fallback(root)
        if fallback:
            set_ini_key(cfg, "Behaviour", "FallbackFontTextMeshPro", fallback)
            installed_old_tmp_fallback = True
        elif configured is None:
            # Preserve the established modern-TMP default for a fresh install.
            set_ini_key(cfg, "Behaviour", "FallbackFontTextMeshPro", TMP_FONT_DEFAULT)
        elif configured != TMP_FONT_DEFAULT:
            set_ini_key(cfg, "Behaviour", "FallbackFontTextMeshPro", "")
    # `FallbackFontTextMeshPro` never affects UnityEngine.UI.Text.  The
    # bundled 2018/2019 TMP route is a positive compatibility signal, so only
    # there do we also give translated run-time UGUI title/menu controls a
    # dynamic OS font. This avoids globally restyling newer games and never
    # replaces a user-selected UGUI font.
    if installed_old_tmp_fallback and _ini_value(cfg, "Behaviour", "OverrideFont") in {None, ""}:
        set_ini_key(cfg, "Behaviour", "OverrideFont", UGUI_FONT_DEFAULT)
    return cfg


def silence_bepinex_console(root: Path) -> None:
    cfg = root / "BepInEx" / "config" / "BepInEx.cfg"
    set_ini_key(cfg, "Logging.Console", "Enabled", "false")


def write_ui_glossary(root: Path) -> Path:
    path = text_dir(root) / "00_ui.txt"
    if path.is_file():
        return path
    write_xuat(path, dict(UI_GLOSSARY), list(UI_GLOSSARY))
    return path


def write_terms_stub(root: Path) -> Path:
    path = text_dir(root) / TERMS_NAME
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.is_file():
        return path
    path.write_text(TERMS_STUB, encoding="utf-8")
    return path


def collect_term_keys(mapping: dict[str, str]) -> list[str]:
    """Honorifics and repeated short keys from dump. No per-game names in tools."""
    honor: list[str] = []
    seen: set[str] = set()
    standalones: list[str] = []
    for src in mapping:
        if is_regex_key(src) or is_script_sample(src):
            continue
        vis = tmp_visible_text(src)
        for match in NAME_HONORIFIC_RE.finditer(vis):
            name = match.group(1)
            if name in UI_GLOSSARY or name in seen:
                continue
            seen.add(name)
            honor.append(name)
        if (
            2 <= len(vis) <= 6
            and HAN_RE.search(vis)
            and not HIRA_RE.search(vis)
            and vis not in UI_GLOSSARY
            and vis not in seen
        ):
            standalones.append(vis)
            seen.add(vis)
    frequent: list[str] = []
    for short in standalones:
        hits = 0
        for src in mapping:
            if short in tmp_visible_text(src):
                hits += 1
                if hits >= 3:
                    frequent.append(short)
                    break
    out: list[str] = []
    for key in honor + frequent:
        if key not in out:
            out.append(key)
        if len(out) >= 48:
            break
    return out


def upsert_terms(folder: Path, updates: dict[str, str]) -> Path:
    path = folder / TERMS_NAME
    path.parent.mkdir(parents=True, exist_ok=True)
    existing = parse_xuat(path) if path.is_file() else {}
    comments = TERMS_STUB.rstrip()
    if path.is_file():
        raw = path.read_text(encoding="utf-8-sig")
        kept = [
            line
            for line in raw.splitlines()
            if line.lstrip().startswith("#") or not line.strip()
        ]
        if kept:
            comments = "\n".join(kept).rstrip()
    for src, dst in updates.items():
        cur = existing.get(src, "")
        if cur and not is_identity(src, cur) and not HIRA_RE.search(cur):
            continue
        if dst:
            existing[src] = dst
        elif src not in existing:
            existing[src] = src
    lines = [comments, ""]
    for src, dst in existing.items():
        if not src or not dst:
            continue
        lines.append(f"{xuat_escape(src)}={xuat_escape(dst)}")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def seed_terms_from_mapping(folder: Path, mapping: dict[str, str]) -> int:
    keys = collect_term_keys(mapping)
    if not keys:
        return 0
    before = parse_xuat(folder / TERMS_NAME) if (folder / TERMS_NAME).is_file() else {}
    preextracted = parse_xuat(folder / PREEXTRACT_NAME)
    updates = {}
    for src in keys:
        # An identity term is still pending and can mask the earlier preextract file.
        # Keep edited terms, then prefer an existing translation over a placeholder.
        candidates = (before.get(src), mapping.get(src), preextracted.get(src))
        updates[src] = next((value for value in candidates if value and value != src and safe_body(src,value)), src)
    upsert_terms(folder, updates)
    added = sum(1 for src in keys if src not in before)
    if added:
        log(f"术语候选 {added} 条 -> {TERMS_NAME}")
    return added


def pending_terms(folder: Path, contextual_only: set[str], preserve_existing: bool) -> list[str]:
    path = folder / TERMS_NAME
    if not path.is_file():
        return []
    return [src for src, dst in parse_xuat(path).items() if src and src not in contextual_only
            and (not dst or is_identity(src, dst) or (not preserve_existing and HIRA_RE.search(dst)))]


def fill_term_dests(folder: Path, mapping: dict[str, str], translate, pending: list[str] | None = None) -> int:
    if pending is None:
        pending = pending_terms(folder, contextual_only_string_table_keys(folder), False)
    if not pending:
        return 0
    positions = None
    if "HANHUA_API_BATCH" in os.environ:
        from workspace_api import positions_for
        positions = positions_for(folder, os.environ.get("HANHUA_API_SCOPE", ""), "Japanese", shared_unity=True)
        pending = positions.pending(pending)
        if not pending:
            return 0
    import local_qwen

    chunk = local_qwen.fill_chunk()
    terms = load_term_dests(folder)
    updates: dict[str, str] = {}
    for start in range(0, len(pending), chunk):
        batch = pending[start:start + chunk]
        batch_updates: dict[str, str] = {}
        if positions:
            positions.change(batch, "unknown")
        try:
            results = translate(batch)
        except Exception as exc:
            if positions:
                positions.failed(batch, exc)
            raise
        for src, dst in zip(batch, results):
            text = polish_filled_dest(src, str(dst or "").strip(), terms=terms)
            if text and text != src and not HIRA_RE.search(text) and safe_body(src,text):
                updates[src] = text
                batch_updates[src] = text
                mapping[src] = text
        if positions:
            if batch_updates:
                upsert_terms(folder, batch_updates)
            from workspace_api import saved_batch
            saved_batch(len(batch_updates) == len(batch))
            positions.change(batch, "saved")
    if updates:
        if not positions:
            upsert_terms(folder, updates)
        log(f"术语预填 {len(updates)}/{len(pending)}")
    return len(updates)


def parse_gpt_dict(path: Path | None = None) -> dict[str, str]:
    """GalTransl Dict/GPT字典.txt. Tab src/dst; skip comments and GPT_DICT_SKIP."""
    target = path or GPT_DICT_FILE
    out: dict[str, str] = {}
    if not target.is_file():
        return out
    for raw in target.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("//") or line.startswith("="):
            continue
        line = line.replace("    ", "\t")
        parts = line.split("\t")
        if len(parts) < 2:
            continue
        jp, cn = parts[0].strip(), parts[1].strip()
        if not jp or not cn or jp in GPT_DICT_SKIP:
            continue
        if jp in {
            "pre_jp",
            "post_jp",
            "pre_src",
            "post_src",
            "pre_dst",
            "post_dst",
            "pre_zh",
            "post_zh",
            "mono",
            "diag",
        }:
            continue
        out.setdefault(jp, cn)
    return out


def glossary_haystack(
    folder: Path | None, srcs: list[str] | None = None
) -> str | None:
    """Official CGptDict.gen_prompt: only terms that appear in this batch/dump."""
    if srcs:
        return "\n".join(srcs)
    if folder is None or not folder.is_dir():
        return None
    parts: list[str] = []
    for path in sorted(folder.glob("*.txt")):
        if path.name.startswith("_Misses") or path.name in GLOSSARY_HAYSTACK_SKIP:
            continue
        for src in parse_xuat(path):
            vis = tmp_visible_text(src)
            if vis:
                parts.append(vis)
    return "\n".join(parts) if parts else None


def fill_glossary_text(
    folder: Path, limit: int = 48, srcs: list[str] | None = None
) -> str:
    """Default galge terms + official GPT dict ∩ dump/batch + per-game 00_terms.

    Official GalTransl only sends a dict row when this round's sentences contain
    the search word (CGptDict.gen_prompt) and sorts by key length (sortDict).
    """
    merged: dict[str, str] = dict(DEFAULT_TERM_GLOSSARY)
    haystack = glossary_haystack(folder, srcs)
    if haystack is not None:
        for jp, cn in parse_gpt_dict().items():
            merged.setdefault(jp, cn)
    path = folder / TERMS_NAME
    if path.is_file():
        for src, dst in parse_xuat(path).items():
            if src and dst and not is_identity(src, dst) and not HIRA_RE.search(dst):
                merged[src] = dst
    rows: list[str] = []
    items = sorted(merged.items(), key=lambda kv: len(kv[0]), reverse=True)
    for src, dst in items:
        if not src or not dst or is_identity(src, dst) or HIRA_RE.search(dst):
            continue
        if haystack is not None and src not in haystack:
            continue
        rows.append(f"{src}->{dst}")
        if len(rows) >= limit:
            break
    return "\n".join(rows)


def break_sprite_dest(dst: str) -> str:
    """Keep <sprite=N> hearts, wrap beats so LOG is not one wall of text."""
    if not dst or not SPRITE_TAG_ANY_RE.search(dst):
        return dst
    out: list[str] = []
    last = 0
    for match in SPRITE_TAG_ANY_RE.finditer(dst):
        out.append(dst[last : match.end()])
        last = match.end()
        if last < len(dst) and dst[last] != "\n":
            out.append("\n")
    out.append(dst[last:])
    return "".join(out)


def repair_rich_text_dest(src: str, dst: str) -> str:
    """GalTransl often turns </color> into 』 or a stray <color>."""
    if not dst or not COLOR_OPEN_RE.search(src):
        return dst
    out = dst
    if not COLOR_CLOSE_RE.search(out):
        out = STRAY_COLOR_RE.sub("</color>", out)
    if not COLOR_CLOSE_RE.search(out) and "』" in out:
        out = out.replace("』", "</color>", 1)
    if COLOR_OPEN_RE.search(out) and not COLOR_CLOSE_RE.search(out):
        out = re.sub(
            r"(<color=[^>]+>.*?)(?=(?:<sprite\\?=\d+>|[\ue000])?$)",
            r"\1</color>",
            out,
            count=1,
            flags=re.I | re.S,
        )
    return out


def tmp_visible_text(src: str) -> str:
    return TMP_TAG_RE.sub("", src.replace("\\n", "\n")).replace("\n", "")


def is_tagged_kana_title(src: str) -> bool:
    """Vertical TMP katakana titles (BGM). GalTransl eats <rotate> and invents dest."""
    if "<rotate" not in src.lower():
        return False
    inner = tmp_visible_text(src)
    if len(inner) < 4:
        return False
    kata = len(KATA_RE.findall(inner))
    if kata == 0:
        return False
    hira = len(HIRA_RE.findall(inner))
    han = len(HAN_RE.findall(inner))
    return kata >= hira and kata >= han


def prefer_src_kanji(src: str, dst: str) -> str:
    """Only the pairs that vanish in JP decorative fonts. Do not tradify whole dests."""
    if not src or not dst:
        return dst
    out = dst
    if "達" in src and "达人" in out:
        out = out.replace("达人", "達人")
    if "屍" in src:
        out = out.replace("尸横", "屍横")
    if "スタート" in src and "点击开始" in out:
        out = out.replace("点击开始", "点击スタート")
    return out


def load_term_dests(folder: Path | None) -> dict[str, str]:
    merged = dict(DEFAULT_TERM_GLOSSARY)
    if folder is None:
        return merged
    path = folder / TERMS_NAME
    if not path.is_file():
        return merged
    for src, dst in parse_xuat(path).items():
        if src and dst and not is_identity(src, dst) and not HIRA_RE.search(dst):
            merged[src] = dst
    return merged


def _replace_slip(text: str, old: str, new: str) -> str:
    """Replace old with new. If new is prefix+old, do not stack the prefix."""
    if not old or old not in text or old == new:
        return text
    if new.endswith(old):
        prefix = new[: -len(old)]
        if prefix:
            text = re.sub(
                rf"(?<!{re.escape(prefix)}){re.escape(old)}",
                lambda _match: new,
                text,
            )
            return re.sub(
                rf"(?:{re.escape(prefix)}){{2,}}(?={re.escape(old)})",
                prefix,
                text,
            )
    return text.replace(old, new)


def _display_text_without_protected_tokens(text: str, transform) -> str:
    """Apply ``transform`` only to visible prose, never markup/readings."""
    pieces: list[str] = []
    last = 0
    for match in PROTECTED_DISPLAY_TOKEN_RE.finditer(text):
        pieces.append(transform(text[last : match.start()]))
        pieces.append(match.group(0))
        last = match.end()
    pieces.append(transform(text[last:]))
    return "".join(pieces)


def _has_unprotected_display_match(text: str, pattern: re.Pattern[str]) -> bool:
    last = 0
    for match in PROTECTED_DISPLAY_TOKEN_RE.finditer(text):
        if pattern.search(text[last : match.start()]):
            return True
        last = match.end()
    return bool(pattern.search(text[last:]))


def explicit_katakana_name_terms(terms: dict[str, str] | None) -> dict[str, str]:
    """Return only explicit, safe-to-repair katakana proper-name terms.

    Prompt glossaries may also contain ordinary words and role labels.  This
    post-processing path is intentionally limited to a compact name shape and
    Chinese replacements supplied by the per-game term table.
    """
    if not terms:
        return {}
    names: dict[str, str] = {}
    for source, target in terms.items():
        if (
            not isinstance(source, str)
            or not isinstance(target, str)
            or not EXPLICIT_KATAKANA_NAME_RE.fullmatch(source)
            or source.endswith(NAME_ROLE_SUFFIXES)
            or not HAN_RE.search(target)
            or HIRA_RE.search(target)
            or KATA_RE.search(target)
        ):
            continue
        names[source] = target
    return names


def repair_explicit_katakana_name_residue(
    source: str,
    destination: str,
    explicit_terms: dict[str, str] | None = None,
    *,
    candidate_terms: dict[str, str] | None = None,
) -> str:
    """Repair a model-left name only when it remains visible in Chinese prose.

    The term must be present outside renderer syntax in both source and target;
    katakana-only boundaries prevent ``ヒメ`` from matching ``ヒメジ``.  An
    exact full-sentence term is an intentional user override and wins unchanged.
    """
    if (
        not source
        or not destination
        or not HAN_RE.search(destination)
        or source == destination
        or source in (explicit_terms or {})
    ):
        return destination
    names = candidate_terms if candidate_terms is not None else explicit_katakana_name_terms(explicit_terms)
    if not names:
        return destination
    for japanese, chinese in sorted(names.items(), key=lambda item: len(item[0]), reverse=True):
        pattern = re.compile(
            rf"(?<!{KATAKANA_NAME_EDGE_RE}){re.escape(japanese)}(?!{KATAKANA_NAME_EDGE_RE})"
        )
        if not _has_unprotected_display_match(source, pattern):
            continue
        destination = _display_text_without_protected_tokens(
            destination, lambda value: pattern.sub(chinese, value)
        )
    return destination


def polish_common_dest(
    src: str, dst: str, terms: dict[str, str] | None = None
) -> str:
    """Rewrite common GalTransl slips when the Japanese source actually has that term."""
    if not src or not dst:
        return dst
    out = dst
    vis = tmp_visible_text(src)
    ui = UI_GLOSSARY.get(vis)
    if ui and out == "说":
        out = ui
    for needles, old, new in COMMON_DEST_FIXES:
        if old in out and any(n in src for n in needles):
            out = _replace_slip(out, old, new)
    if (
        "どうしよっか" in src
        and "怎么办好" not in out
        and not out.startswith("该怎么办")
        and (out == "怎么办" or out.startswith("怎么办"))
    ):
        out = "做什么好呢" + out[len("怎么办") :]
    if (
        "動きで" in src
        and "我就用" in out
        and not any(p in src for p in ("私", "僕", "俺", "あたし", "わたし", "わたくし"))
    ):
        out = out.replace("我就用", "用")
    if "れぇ" in src and "れろ" not in src and "舐め" not in src:
        out = out.replace("舔舔", "嗯——")
    mapping = dict(DEFAULT_TERM_GLOSSARY)
    if terms:
        mapping.update(terms)
    for jp, slips in TERM_DEST_SLIPS.items():
        if jp not in src:
            continue
        cn = mapping.get(jp)
        if not cn:
            continue
        for slip in slips:
            if slip in out:
                out = out.replace(slip, cn)
    return out


def restore_missing_sprites(src: str, dst: str) -> str:
    """Put <sprite> back when each Chinese period is one missing heart beat.

    Only when the dest dropped every tag and the period count matches the
    source tag count. A different count has no place to put the tag.
    """
    if not src or not dst or is_tagged_kana_title(src):
        return dst
    src_tags = SPRITE_TAG_ANY_RE.findall(src)
    if not src_tags or SPRITE_TAG_ANY_RE.search(dst):
        return dst
    tag = src_tags[0]
    if any(item != tag for item in src_tags):
        return dst
    if dst.count("。") != len(src_tags):
        return dst
    return dst.replace("。", "。" + tag)


def polish_filled_dest(
    src: str,
    dst: str,
    terms: dict[str, str] | None = None,
    explicit_name_terms: dict[str, str] | None = None,
    candidate_name_terms: dict[str, str] | None = None,
) -> str:
    if not dst:
        return dst
    text = dst.replace("\ufffd", "").rstrip()
    if is_tagged_kana_title(src):
        vis = tmp_visible_text(text)
        if (
            "<rotate" in text.lower()
            and HAN_RE.search(vis)
            and not is_identity(src, text)
        ):
            return text
        return src
    text = prefer_src_kanji(src, text)
    text = polish_common_dest(src, text, terms=terms)
    text = repair_explicit_katakana_name_residue(
        src, text, explicit_name_terms, candidate_terms=candidate_name_terms
    )
    text = restore_missing_sprites(src, text)
    return break_sprite_dest(repair_rich_text_dest(src, text))


def polish_text_folder(folder: Path, *, explicit_name_upgrade_only: bool = False) -> int:
    """Re-polish dests already on disk without rewriting user-owned prose."""
    if not folder.is_dir():
        return 0
    skip = {TERMS_NAME, VARIANT_NAME, "00_missing_loc.txt"}
    n = 0
    terms = load_term_dests(folder)
    explicit_terms = parse_xuat(folder / TERMS_NAME)
    name_terms = explicit_katakana_name_terms(explicit_terms)
    # ``01_filled`` predates ownership metadata.  An unchanged mirror of the
    # generated preextract row is the only safe historical-upgrade signal; a
    # differing row may be a user's complete-sentence correction.
    preextract = parse_xuat(folder / PREEXTRACT_NAME)
    generated_frames = tskt_generated_cache_keys(folder)
    for path in sorted(folder.glob("*.txt")):
        if path.name.startswith("_Misses") or path.name in skip:
            continue
        mapping = parse_xuat(path)
        if not mapping:
            continue
        order = list(mapping)
        changed = False
        for key in order:
            automatic_name_row = (
                path.name == PREEXTRACT_NAME
                or (
                    path.name == "01_filled.txt"
                    and preextract.get(key) == mapping[key]
                )
                or (
                    path.name == TSKT_FULL_FRAME_NAME
                    and key in generated_frames
                )
            )
            if explicit_name_upgrade_only:
                new = (
                    repair_explicit_katakana_name_residue(
                        key, mapping[key], explicit_terms, candidate_terms=name_terms
                    )
                    if automatic_name_row
                    else mapping[key]
                )
            else:
                new = polish_filled_dest(
                    key,
                    mapping[key],
                    terms=terms,
                    explicit_name_terms=explicit_terms if automatic_name_row else None,
                    candidate_name_terms=name_terms if automatic_name_row else None,
                )
            if new != mapping[key] and safe_body(key,new):
                mapping[key] = new
                changed = True
                n += 1
        if changed:
            write_xuat(path, mapping, order)
    return n


def write_missing_loc_regex(root: Path) -> Path:
    path = text_dir(root) / "00_missing_loc.txt"
    path.parent.mkdir(parents=True, exist_ok=True)
    existing = path.read_text(encoding="utf-8-sig") if path.is_file() else ""
    lines = [
        line
        for line in existing.splitlines()
        if not line.startswith('r:"^No translation found')
    ]
    body = "\n".join(lines).rstrip()
    if MISSING_LOC_NOTE.strip() not in body:
        body = (body + ("\n" if body else "") + MISSING_LOC_NOTE).rstrip() + "\n"
    path.write_text(body, encoding="utf-8")
    return path


def rewrite_identities(folder: Path) -> int:
    removed = 0
    if not folder.is_dir():
        return 0
    for path in sorted(folder.glob("*.txt")):
        if path.name.startswith("_Misses") or path.name in {
            PREEXTRACT_NAME,
            UNMATCHED_NAME,
            VARIANT_NAME,
            TERMS_NAME,
        }:
            continue
        raw = path.read_text(encoding="utf-8-sig")
        keep: list[str] = []
        changed = False
        for line in raw.splitlines():
            if not line or line.lstrip().startswith("#") or "=" not in line:
                keep.append(line)
                continue
            parts = xuat_split(line)
            if not parts:
                keep.append(line)
                continue
            src, dst = xuat_unescape(parts[0]), xuat_unescape(parts[1])
            if is_regex_key(src):
                keep.append(line)
                continue
            if is_identity(src, dst):
                if is_tagged_kana_title(src):
                    keep.append(line)
                    continue
                changed = True
                removed += 1
                continue
            keep.append(line)
        if changed:
            text = "\n".join(keep)
            if keep:
                text += "\n"
            path.write_text(text, encoding="utf-8")
    return removed


def launcher_bytes(
    exe_name: str,
    *,
    python_exe: str = "python",
    play_script: str = "one_click_unity.py",
) -> bytes:
    # A prepared game is normally launched after Local AI itself has exited.
    # Prefer the interpreter which prepared it instead of relying on the
    # Python launcher association.  The batch must stay ASCII, so fall back to
    # the Windows launcher for an unrepresentable configured path.
    candidate = str(python_exe or "").strip()
    if (
        candidate
        and candidate.isascii()
        and '"' not in candidate
        and "%" not in candidate
        and "!" not in candidate
        and "\r" not in candidate
        and "\n" not in candidate
    ):
        python_command = f'"{candidate}"'
    else:
        python_command = "py -3"
    body = (
        "@echo off\r\n"
        "setlocal DisableDelayedExpansion\r\n"
        'cd /d "%~dp0" || exit /b 1\r\n'
        # The bridge lives below the game root.  Keeping this batch ASCII makes
        # it work when the trusted tool directory itself has Chinese characters.
        f'start "" /b {python_command} -B -X utf8 -E -P -u "BepInEx\\config\\hanhua_unity_play.py" --play .\r\n'
    )
    return body.encode("ascii")


PLAY_BRIDGE = "BepInEx/config/hanhua_unity_play.py"


def _previous_local_selection(root: Path) -> dict[str, str]:
    """Recover only the two local literals from an unchanged, externally bound bridge."""
    path = root / PLAY_BRIDGE
    if not path.is_file():
        return {}
    expected = _installed_digest(root, path)
    if not expected:
        return {}
    raw = path.read_bytes()
    if hashlib.sha256(raw).hexdigest() != expected:
        return {}
    settings = {}
    for line in raw.decode("utf-8-sig", errors="replace").splitlines():
        match = re.fullmatch(r'os\.environ\["(HANHUA_LOCAL_MODEL|HANHUA_LOCAL_PORT)"\] = (.+)', line)
        if match:
            try:
                value = ast.literal_eval(match[2])
            except (ValueError, SyntaxError):
                continue
            if isinstance(value, str):
                settings[match[1]] = value
    return settings


def write_launcher(
    root: Path,
    exe: Path,
    *,
    python_exe: str | None = None,
    local_model: str | None = None,
    local_port: str | int | None = None,
) -> Path:
    selected_python = str(python_exe or sys.executable or "python").strip()
    previous = _previous_local_selection(root)
    previous_model = previous.get("HANHUA_LOCAL_MODEL", "")
    if local_model is None:
        local_model = os.environ.get("HANHUA_LOCAL_MODEL") or previous_model
    selected_model = local_model.strip()
    if local_port is None:
        local_port = os.environ.get("HANHUA_LOCAL_PORT")
        if not local_port and selected_model == previous_model:
            local_port = previous.get("HANHUA_LOCAL_PORT")
    selected_port = str(local_port or "").strip()
    write_play_bridge(root, local_model=selected_model, local_port=selected_port)
    path = root / "点我启动汉化版.bat"
    path.write_bytes(launcher_bytes(exe.name, python_exe=selected_python))
    return path


def write_play_bridge(root: Path, *, local_model: str = "", local_port: str = "") -> Path:
    """Create an ASCII-only launcher bridge for a Unicode Local AI tool path."""
    target = root / PLAY_BRIDGE
    target.parent.mkdir(parents=True, exist_ok=True)
    # Standalone forwarding preserves the registered entry through regeneration.
    # A plain user-selected work pack is never an import path.
    from local_qwen import launcher_path
    entry_tools = launcher_path(TOOLS / "one_click_unity.py").parent
    settings = {"HANHUA_UNITY_ENGINE": "local"}
    for key in ("HANHUA_PACK_ROOT", "LOCAL_AI_HANHUA_WORK_ROOT", "HANHUA_UNITY_VENDOR",
                "HANHUA_MIT_ROOT", "HANHUA_UNITY_FONT_CACHE"):
        value = os.environ.get(key, "").strip()
        if value:
            settings[key] = str(Path(value).absolute())
    if "HANHUA_PACK_ROOT" in settings:
        settings.setdefault("LOCAL_AI_HANHUA_WORK_ROOT", str(Path(settings["HANHUA_PACK_ROOT"]) / "work"))
    if local_model:
        settings["HANHUA_LOCAL_MODEL"] = local_model
    if re.fullmatch(r"[0-9]{1,5}", local_port) and 0 < int(local_port) <= 65535:
        settings["HANHUA_LOCAL_PORT"] = local_port
    assignments = "".join(f'os.environ["{key}"] = {ascii(value)}\n' for key, value in settings.items())
    missing = "找不到原汉化工具，请在 Local AI 对这个游戏再点一次“开始汉化”以更新启动器。"
    source = (
        "# Generated by Local AI. This file only imports the trusted tool folder.\n"
        "import os\n"
        "import sys\n"
        f"tools = {ascii(str(entry_tools))}\n"
        'if not os.path.isfile(os.path.join(tools, "one_click_unity.py")):\n'
        f"    raise SystemExit({ascii(missing)})\n"
        "sys.path.insert(0, tools)\n"
        "for key in list(os.environ):\n"
        '    if key.startswith("HANHUA_API_") or key.endswith("_API_KEY") or key in ("HANHUA_CLOUD_CONFIG", "API_KEY"):\n'
        "        os.environ.pop(key)\n"
        f"{assignments}"
        "import one_click_unity\n"
        "raise SystemExit(one_click_unity.main(sys.argv[1:]))\n"
    )
    write_utf8_atomic(target, source)
    return target


def write_marker(root: Path) -> Path:
    path = root / "hanhua_unity.txt"
    path.write_text(
        "BepInEx + XUnity.AutoTranslator (zh-CN static files).\n"
        "Use 点我启动汉化版.bat. It automatically fills new runtime text from the selected service.\n"
        "Baked textures are not text.\n",
        encoding="utf-8",
    )
    return path


def write_runtime_marker(root: Path) -> Path:
    """Record preparation state only. Never use game-owned data for service settings."""
    path = root / ".hanhua-unity-runtime.json"
    data = {
        "schema": 1,
        "prepared": True,
        "auto_fill": True,
        "launcher": "点我启动汉化版.bat",
    }
    write_utf8_atomic(path, json.dumps(data, ensure_ascii=False, indent=2) + "\n")
    return path


def short_vocal_dest(src: str) -> str:
    """Phonetic Chinese for short moans. Empty when src is not a vocal."""
    try:
        import local_qwen
    except ImportError:
        return ""
    return local_qwen.short_vocal_dest(src) or ""


def is_kana_chart(src: str) -> bool:
    """Require two separate alphabet runs. Never filter ordinary prose by length alone."""
    if not src or len(src) < 16:
        return False
    body = src.strip("…⋯.?!？！ \t\r\n")
    if not re.fullmatch(r"[ぁ-ゖァ-ヺー]{16,}", body) or len(set(body)) < 16:
        return False
    # Use the same eight-character runs as the pending-translation check.
    for i in range(len(body)-15):
        if is_script_sample(body[i:i+8]) and is_script_sample(body[i+8:]):
            return True
    return False


def is_script_sample(src: str) -> bool:
    """Detect kana charts by their alphabetic runs, including katakana charts."""
    if len(src) < 8 or len(HAN_RE.findall(src)) >= 2:
        return False
    kana = "".join(chr(ord(c) - 0x60) if "ァ" <= c <= "ヶ" else c for c in src
                   if HIRA_RE.fullmatch(c) or KATA_RE.fullmatch(c))
    if (len(set(src)) >= 8 and not re.search(r"[A-Za-z0-9]", src)
            and not set(kana).difference("ぁぃぅぇぉっゃゅょゎゕゖー")):
        return True
    alphabet = "あいうえおかきくけこさしすせそたちつてとなにぬねのはひふへほまみむめもやゆよらりるれろわをん"
    for start in range(len(kana) - 7):
        run = kana[start:start + 8]
        if run in alphabet or all(ord(b) == ord(a) + 1 for a, b in zip(run, run[1:])):
            return True
    return False


# Keep selectors and format specifiers verbatim. In Smart String choice/plural
# branches the words may change, but nested arguments and branch boundaries matter.
_FORMAT_TOKENS = re.compile(
    r"\{[\w.\[\]\-]*(?:,\s*[+-]?\d+)?"
    r"(?::[\w.-]+(?:\([^{}\r\n]*\))?:|:[A-Za-z0-9#.,%+/ -]+(?=\})|:)?|[}|]",
    re.ASCII,
)


def format_signature(text: str) -> tuple[str, ...] | None:
    stack: list[list[str]] = []
    fields: list[str] = []
    for match in _FORMAT_TOKENS.finditer(text):
        token = match.group()
        if token.startswith("{"):
            stack.append([token])
        elif token == "}" and stack:
            field = "".join(stack.pop()) + "}"
            if stack:
                stack[-1].append(field)
            else:
                fields.append(field)
        elif token == "}":
            return None
        elif stack:
            stack[-1].append(token)
    return None if stack else tuple(sorted(fields))


def japanese_ruby_visible_text(text: str) -> str:
    """Return the base text rendered by a proven Japanese ruby token.

    This intentionally does not attempt to interpret general braces.  A token
    is ruby only when it has Japanese Han base text and kana-only reading.
    """
    return JAPANESE_RUBY_RE.sub(lambda match: match.group("base"), text)


def tskt_frame_translation_is_safe(source: str, translated: str) -> bool:
    """Accept only a complete, context-free segment for a TSKT display frame.

    ``talkAppend`` is appended by TSKT before XUnity sees the final UGUI text.
    A partial/identity segment must therefore never be promoted into a larger
    exact-key translation. Japanese ruby is deliberately removed because the
    runtime label exposes its base text, while all ordinary format fields must
    remain exactly compatible.
    """
    if not isinstance(source, str) or not isinstance(translated, str):
        return False
    if not source or not translated.strip() or is_identity(source, translated):
        return False
    if HIRA_RE.search(translated) or KATA_RE.search(translated):
        return False
    visible_source = japanese_ruby_visible_text(source)
    # TSKT ruby is understood above. Any other brace token has no established
    # TSKT display contract, so a full-frame alias must not guess around it.
    if "{" in visible_source or "}" in visible_source:
        return False
    signature = format_signature(visible_source)
    return signature is not None and signature == format_signature(translated) and safe_body(source,translated)


TSKT_LAYOUT_PREFIX_RE = re.compile(r"^[\r\n\t \u3000]+")


def tskt_join_frame_translations(segments: list[str], translated: list[str]) -> str:
    """Join rendered segments while retaining TSKT's exact display layout.

    Models commonly trim the start of a ``talkAppend`` destination, but TSKT
    has already made that CRLF/full-width indentation part of the resulting
    UGUI key. Normalize only that leading layout so it is restored once, never
    doubled when a hand-edited destination already retained it.
    """
    pieces: list[str] = []
    for source, destination in zip(segments, translated):
        prefix = TSKT_LAYOUT_PREFIX_RE.match(source).group(0) if TSKT_LAYOUT_PREFIX_RE.match(source) else ""
        if prefix:
            destination = prefix + destination.lstrip("\r\n\t \u3000")
        pieces.append(destination)
    return "".join(pieces)


def _tskt_generated_fingerprint(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def tskt_generated_cache_keys(folder: Path) -> set[str]:
    """Return only cache rows still proved to be generator-owned."""
    cache = parse_xuat(folder / TSKT_FULL_FRAME_NAME)
    try:
        meta = json.loads((folder / TSKT_FULL_FRAME_META_NAME).read_text(encoding="utf-8"))
        generated = meta.get("generated", {}) if isinstance(meta, dict) else {}
    except (OSError, json.JSONDecodeError):
        generated = {}
    return {
        source for source, fingerprint in generated.items()
        if isinstance(source, str) and isinstance(fingerprint, str)
        and source in cache and _tskt_generated_fingerprint(cache[source]) == fingerprint
    }


def build_tskt_full_frame_cache(root: Path) -> dict[str, int]:
    """Add safe ``talk`` + ``talkAppend`` runtime keys without replacing edits.

    Only continuations reported by the strict TSKT StoryScriptAsset decoder are
    eligible. The cache is additive: a pre-existing full-frame line can be a
    human correction and is never rewritten. This lets later extraction add
    newly complete frames while retaining manual terminology decisions.
    """
    folder = text_dir(root)
    report_path = folder / PREEXTRACT_SOURCES_NAME
    cache_path = folder / TSKT_FULL_FRAME_NAME
    try:
        report = json.loads(report_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {"eligible": 0, "added": 0, "updated": 0, "removed": 0, "preserved": 0}
    assets = report.get("tskt_story_assets", [])
    if not isinstance(assets, list):
        return {"eligible": 0, "added": 0, "updated": 0, "removed": 0, "preserved": 0}
    mapping = load_all_maps(folder, skip_names={VARIANT_NAME, TSKT_FULL_FRAME_NAME})
    cached = parse_xuat(cache_path) if cache_path.is_file() else {}
    filled_path = folder / "01_filled.txt"
    filled = parse_xuat(filled_path) if filled_path.is_file() else {}
    filled_changed = False
    terms = parse_xuat(folder / TERMS_NAME) if (folder / TERMS_NAME).is_file() else {}
    meta_path = folder / TSKT_FULL_FRAME_META_NAME
    try:
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        generated = meta.get("generated", {}) if isinstance(meta, dict) else {}
        generated = generated if isinstance(generated, dict) else {}
    except (OSError, json.JSONDecodeError):
        generated = {}
    order = list(cached)
    eligible = added = updated = removed = preserved = 0
    for report_entry in assets:
        if not isinstance(report_entry, dict):
            continue
        for asset in report_entry.get("assets", []):
            if not isinstance(asset, dict):
                continue
            for continuation in asset.get("continuations", []):
                if not isinstance(continuation, dict):
                    continue
                segments = continuation.get("segment_keys", [])
                if not isinstance(segments, list) or len(segments) < 2 or not all(isinstance(x, str) for x in segments):
                    continue
                translated = [mapping.get(source, "") for source in segments]
                if not all(tskt_frame_translation_is_safe(source, dest) for source, dest in zip(segments, translated)):
                    continue
                source_frame = japanese_ruby_visible_text("".join(segments))
                translated_frame = tskt_join_frame_translations(segments, translated)
                if not tskt_frame_translation_is_safe(source_frame, translated_frame):
                    continue
                eligible += 1
                # A user term is a deliberate complete-frame override.  The
                # cache sorts later in XUnity's directory order, so remove its
                # duplicate rather than shadowing the user entry.
                if source_frame in terms:
                    if source_frame in cached:
                        del cached[source_frame]
                        generated.pop(source_frame, None)
                        removed += 1
                    preserved += 1
                    continue
                # fill_dump used to copy this cache into 01_filled.  A same
                # value is a historical generated mirror, not a user override:
                # remove it so later segment corrections can refresh the cache.
                filled_value = filled.get(source_frame)
                old = cached.get(source_frame)
                known = generated.get(source_frame)
                owned = old is not None and known == _tskt_generated_fingerprint(old)
                if filled_value is not None:
                    if filled_value == translated_frame or (owned and filled_value == old):
                        del filled[source_frame]
                        filled_changed = True
                    else:
                        # A distinct 01_filled full sentence is the only
                        # legacy place users could have edited it; retain it.
                        if source_frame in cached:
                            del cached[source_frame]
                            generated.pop(source_frame, None)
                            removed += 1
                        preserved += 1
                        continue
                if source_frame in cached:
                    if known == _tskt_generated_fingerprint(old):
                        if old != translated_frame:
                            cached[source_frame] = translated_frame
                            generated[source_frame] = _tskt_generated_fingerprint(translated_frame)
                            updated += 1
                        continue
                    # A cache value whose recorded generator fingerprint no
                    # longer matches was edited by a user; keep it permanently.
                    generated.pop(source_frame, None)
                    preserved += 1
                    continue
                cached[source_frame] = translated_frame
                order.append(source_frame)
                generated[source_frame] = _tskt_generated_fingerprint(translated_frame)
                added += 1
    if filled_changed:
        write_xuat(filled_path, filled, list(filled))
    if added or updated or removed:
        write_xuat(cache_path, cached, order)
        write_utf8_atomic(
            meta_path,
            json.dumps({"schema": 1, "generated": generated}, ensure_ascii=False, indent=2) + "\n",
        )
    return {"eligible": eligible, "added": added, "updated": updated, "removed": removed, "preserved": preserved}


def format_compatible_for_translation(
    source: str, translated: str, *, allow_japanese_ruby: bool = False
) -> bool:
    """Allow Japanese ruby to disappear while preserving real format fields."""
    source_for_format = japanese_ruby_visible_text(source) if allow_japanese_ruby else source
    signature = format_signature(source_for_format)
    return signature is not None and signature == format_signature(translated) and safe_body(source_for_format,translated)


def add_japanese_ruby_visible_alias(
    mapping: dict[str, str], order: list[str], source: str, translated: str,
    *, allow_japanese_ruby: bool = False,
) -> None:
    """Seed the renderer-visible spelling without replacing a real translation."""
    if not allow_japanese_ruby:
        return
    visible = japanese_ruby_visible_text(source)
    if visible == source:
        return
    existing = mapping.get(visible, "")
    if existing and not is_identity(visible, existing) and not HIRA_RE.search(existing):
        return
    mapping[visible] = translated
    if visible not in order:
        order.append(visible)


def pending_for_fill(
    mapping: dict[str, str],
    *,
    japanese_string_table_keys: set[str] | None = None,
    accepted_same_form_keys: set[str] | None = None,
    contextual_only_keys: set[str] | None = None,
    tskt_han_only_review_keys: set[str] | None = None,
) -> list[str]:
    japanese_string_table_keys = japanese_string_table_keys or set()
    accepted_same_form_keys = accepted_same_form_keys or set()
    contextual_only_keys = contextual_only_keys or set()
    tskt_han_only_review_keys = tskt_han_only_review_keys or set()
    pending: list[str] = []
    for src, dst in mapping.items():
        if is_regex_key(src):
            continue
        if src in UI_GLOSSARY:
            continue
        if not looks_jp(src):
            continue
        if is_script_sample(src):
            continue
        if is_tagged_kana_title(src):
            continue
        if src in contextual_only_keys:
            continue
        if not dst or HIRA_RE.search(dst):
            pending.append(src)
            continue
        if is_identity(src, dst):
            if src in tskt_han_only_review_keys and src not in accepted_same_form_keys:
                pending.append(src)
                continue
            if not HIRA_RE.search(src) and not KATA_RE.search(src):
                if src not in japanese_string_table_keys or src in accepted_same_form_keys:
                    continue
            pending.append(src)
    return pending


def pending_for_catch_up(
    mapping: dict[str, str],
    *,
    japanese_string_table_keys: set[str] | None = None,
    accepted_same_form_keys: set[str] | None = None,
    contextual_only_keys: set[str] | None = None,
    tskt_han_only_review_keys: set[str] | None = None,
) -> list[str]:
    """Only retry blanks and source-value placeholders during a Unity catch-up.

    A non-identical Japanese destination can be an intentional name or punctuation
    choice from a human editor.  It must not be inferred as a failed translation.
    """
    return [
        src
        for src in pending_for_fill(
            mapping,
            japanese_string_table_keys=japanese_string_table_keys,
            accepted_same_form_keys=accepted_same_form_keys,
            contextual_only_keys=contextual_only_keys,
            tskt_han_only_review_keys=tskt_han_only_review_keys,
        )
        if not mapping.get(src) or is_identity(src, mapping[src])
    ]


def merge_ui_into(mapping: dict[str, str], *, terms=()) -> None:
    # Only seed a *pair already present* in the work. Keep filled entries
    # (including short Chinese), project terminology and catch-up runs intact.
    if "ライセンス" in mapping and any(k in mapping for k in ("ライセンス表記","ライセンス情報")):
        for src,dst in _LICENSE_UI.items():
            if src in mapping and mapping[src] in ("",src) and not any(t and t in src for t in terms):
                mapping[src] = dst
    for src, dst in UI_GLOSSARY.items():
        cur = mapping.get(src, "")
        if not cur or is_identity(src, cur) or HIRA_RE.search(cur):
            mapping[src] = dst


def dump_path(root: Path) -> Path:
    return text_dir(root) / "_AutoGeneratedTranslations.txt"


def has_dump(root: Path) -> bool:
    path = dump_path(root)
    return path.is_file() and path.stat().st_size > 0


def pending_count(root: Path, *, preserve_existing: bool = False, prepare_terms: bool = False) -> int:
    folder = text_dir(root)
    mapping = load_all_maps(folder, skip_names={VARIANT_NAME})
    table_keys, accepted_same_form = japanese_string_table_review(folder)
    contextual_only = contextual_only_string_table_keys(folder)
    ruby_source_keys = tskt_ruby_source_keys(folder)
    han_only_review = tskt_han_only_review_keys(folder)
    if not preserve_existing:
        merge_ui_into(mapping, terms=parse_xuat(folder / TERMS_NAME))
        seed_terms_from_mapping(folder, mapping)
    select_pending = pending_for_catch_up if preserve_existing else pending_for_fill
    pending = set(select_pending(
        mapping,
        japanese_string_table_keys=table_keys,
        accepted_same_form_keys=accepted_same_form,
        contextual_only_keys=contextual_only,
        tskt_han_only_review_keys=han_only_review,
    ))
    if not preserve_existing or prepare_terms:
        pending.update(pending_terms(folder, contextual_only, preserve_existing))
    return len(pending)


def fill_dump(
    root: Path,
    translate,
    on_progress=None,
    *,
    preserve_existing: bool = False,
    prepare_terms: bool = False,
    on_batch_saved=None,
    only_sources: set[str] | None = None,
) -> tuple[int, int]:
    """Fill pending keys, optionally retrying only an exact-key subset."""
    folder = text_dir(root)
    folder.mkdir(parents=True, exist_ok=True)
    migrate_unmatched_file(folder)
    mapping = load_all_maps(folder, skip_names={VARIANT_NAME})
    preextract_before = parse_xuat(folder / PREEXTRACT_NAME)
    filled_before = parse_xuat(folder / "01_filled.txt")
    table_keys, accepted_same_form = japanese_string_table_review(folder)
    contextual_only = contextual_only_string_table_keys(folder)
    ruby_source_keys = tskt_ruby_source_keys(folder)
    han_only_review = tskt_han_only_review_keys(folder)
    if not preserve_existing:
        merge_ui_into(mapping, terms=parse_xuat(folder / TERMS_NAME))
    dump = dump_path(root)
    # Keep dump order first, then append keys found only in the other dictionaries.
    order = list(parse_xuat(dump) | mapping) if dump.is_file() else list(mapping)
    if not preserve_existing:
        seed_terms_from_mapping(folder, mapping)
    # Seeded candidates can become usable terms in this same one-click run.
    # Reload after seeding, then retain the unmerged per-game table for the
    # narrow name-residue repair (default/general glossaries stay prompt-only).
    terms = load_term_dests(folder)
    explicit_name_terms = parse_xuat(folder / TERMS_NAME)

    def pending_sources() -> list[str]:
        select_pending = pending_for_catch_up if preserve_existing else pending_for_fill
        sources = select_pending(
            mapping,
            japanese_string_table_keys=table_keys,
            accepted_same_form_keys=accepted_same_form,
            contextual_only_keys=contextual_only,
            tskt_han_only_review_keys=han_only_review,
        )
        if only_sources is not None:
            return [src for src in sources if src in only_sources]
        return sources

    pending = pending_sources()
    term_keys = pending_terms(folder, contextual_only, preserve_existing) if not preserve_existing or prepare_terms else []
    total = len(set(pending).union(term_keys))
    filled = 0

    def persist() -> None:
        filled_map = {}
        generated_frame_keys = tskt_generated_cache_keys(folder)
        for src in order:
            # A TSKT whole-frame row belongs exclusively to its generated
            # cache. Persisting it again in 01_filled makes a later run mistake
            # its own mirror for an editor-owned full-sentence translation.
            if src in generated_frame_keys:
                continue
            if is_kana_chart(src):
                # A pre-existing entry can be a human decision. Don't mirror
                # a font sample from another file into the active filled table.
                if src in filled_before:
                    filled_map[src] = filled_before[src]
                continue
            dst = mapping.get(src, "")
            if not dst:
                continue
            candidate = (
                polish_filled_dest(src, dst, terms=terms)
                if not preserve_existing
                else dst
            )
            if safe_body(src,candidate):
                filled_map[src] = candidate
            elif src in filled_before:
                # Leave a conflicting historical key in its own file for review.
                # Never propagate it to a different dictionary or generated alias.
                filled_map[src] = filled_before[src]
        write_xuat(folder / "01_filled.txt", filled_map, order)
        for name in (PREEXTRACT_NAME, UNMATCHED_NAME):
            path = folder / name
            if not path.is_file():
                continue
            extracted = parse_xuat(path)
            for src in list(extracted):
                if is_kana_chart(src):
                    continue
                # In catch-up mode a different 01 value is a possible human
                # complete-sentence correction.  Do not copy it backwards
                # into 00_preextract: that would falsely make it look like an
                # automatic mirror eligible for a later terminology upgrade.
                if (
                    preserve_existing
                    and name == PREEXTRACT_NAME
                    and src in preextract_before
                    and src in filled_before
                    and filled_before[src] != preextract_before[src]
                ):
                    continue
                dst = mapping.get(src, "")
                if not dst or not safe_body(src,dst):
                    continue
                if is_tagged_kana_title(src) or (
                    not is_identity(src, dst) and not HIRA_RE.search(dst)
                ):
                    extracted[src] = dst
            write_xuat(path, extracted)

    if term_keys:
        filled += fill_term_dests(folder, mapping, translate, term_keys)
        # Term translations can satisfy keys that were pending in the first pass.
        pending = pending_sources()
        total = max(total, len(pending))
    leftover: list[str] = []
    for src in pending:
        dest = short_vocal_dest(src)
        if dest and dest != src and not HIRA_RE.search(dest) and safe_body(src,dest):
            mapping[src] = dest
            filled += 1
        else:
            leftover.append(src)
    pending = leftover

    if pending:
        import local_qwen

        chunk = local_qwen.fill_chunk()
        for i in range(0, len(pending), chunk):
            batch = pending[i : i + chunk]
            positions = None
            if "HANHUA_API_BATCH" in os.environ:
                from workspace_api import positions_for
                positions = positions_for(folder, os.environ.get("HANHUA_API_SCOPE", ""), "Japanese", shared_unity=True)
                batch = positions.pending(batch)
                if not batch:
                    continue
                positions.change(batch, "unknown")
            translated_batch = [
                japanese_ruby_visible_text(src) if src in ruby_source_keys else src
                for src in batch
            ]
            try:
                out = translate(translated_batch)
            except Exception as exc:
                if positions:
                    positions.failed(batch, exc)
                raise
            for src, dst in zip(batch, out):
                text = polish_filled_dest(
                    src,
                    str(dst or "").strip(),
                    terms=terms,
                    explicit_name_terms=explicit_name_terms,
                )
                if "{" in src or "{" in text or "}" in src or "}" in text:
                    if not format_compatible_for_translation(
                        src, text, allow_japanese_ruby=src in ruby_source_keys
                    ):
                        continue
                if text and text != src and not HIRA_RE.search(text) and safe_body(src,text):
                    mapping[src] = text
                    add_japanese_ruby_visible_alias(
                        mapping, order, src, text,
                        allow_japanese_ruby=src in ruby_source_keys,
                    )
                    filled += 1
                elif text == src and (src in table_keys or src in han_only_review):
                    accept_same_form_string_table_translation(folder, src)
                    accepted_same_form.add(src)
            done = min(i + chunk, len(pending))
            if on_batch_saved is not None or done % 64 == 0 or done == len(pending) or "HANHUA_API_BATCH" in os.environ:
                persist()
                if "HANHUA_API_BATCH" in os.environ:
                    from workspace_api import saved_batch
                    saved_batch(len(out) == len(batch) and all(
                        (mapping.get(src) and mapping[src] != src and not HIRA_RE.search(mapping[src])
                         and safe_body(src, mapping[src])) or src in accepted_same_form for src in batch))
                    positions.change(batch, "saved")
                if on_batch_saved is not None:
                    on_batch_saved()
            if on_progress is not None:
                on_progress(done, len(pending))
    else:
        persist()
    # A repeat one-click run preserves existing prose, but can safely upgrade
    # only rows that still prove they are automatic mirrors/cache entries.
    polish_text_folder(folder, explicit_name_upgrade_only=preserve_existing)
    expand_variant_keys(folder)
    frames = build_tskt_full_frame_cache(root)
    if frames["added"] or frames["updated"] or frames["removed"]:
        log(
            "TSKT 整框缓存 "
            f"eligible={frames['eligible']} new={frames['added']} updated={frames['updated']} removed={frames['removed']} preserved={frames['preserved']}"
        )
    return filled, total


def setup_game(root: Path, *, created_runtime: set[Path] | None = None) -> dict[str, str]:
    backend = detect_backend(root)
    if backend not in {"il2cpp", "mono"}:
        raise RuntimeError("不是可识别的 Unity 目录（需要 GameAssembly.dll 或 *_Data\\Managed）。")
    exe = find_game_exe(root)
    if exe is None:
        raise RuntimeError("这一层找不到游戏 exe。")
    plugin_warning = install_plugins(root, backend, exe, created_runtime=created_runtime)
    write_translator_config(root, backend)
    silence_bepinex_console(root)
    text_dir(root).mkdir(parents=True, exist_ok=True)
    write_ui_glossary(root)
    write_terms_stub(root)
    write_missing_loc_regex(root)
    removed = rewrite_identities(text_dir(root))
    dumped = dump_addressable_jp(root)
    ingest_unmatched_log(root)
    seed_terms_from_mapping(text_dir(root), load_all_maps(text_dir(root), skip_names={VARIANT_NAME}))
    launcher = write_launcher(root, exe)
    write_marker(root)
    write_runtime_marker(root)
    return {
        "backend": backend,
        "plugin_warning": plugin_warning,
        "exe": exe.name,
        "launcher": str(launcher),
        "identities_removed": str(removed),
        "preextracted": str(dumped),
        "text": str(text_dir(root)),
    }
