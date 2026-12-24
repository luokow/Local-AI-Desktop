"""Conservative in-place localization for known RPG Maker image textures.

Profiles only match byte-identical decoded source images.  A game copy can use
media junctions to its source game, so this module always replaces a linked
file with a private copy before it writes.  Unknown artwork is reported and
left untouched.
"""
from __future__ import annotations

import base64
import hashlib
import io
import json
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath, PureWindowsPath
from typing import Any

import rm_embed
from game_texture_files import replace_texture_bytes, texture_access


TOOLS = Path(__file__).resolve().parent
DEFAULT_PROFILE_ROOT = TOOLS / "game_texture_profiles"
RPGMV_HEADER = bytes.fromhex("5250474D560000000003010000000000")
Image = None


class TextureApplyError(RuntimeError):
    """A recognized profile could not make a verified safe write."""


@dataclass
class TextureEntry:
    path: str
    status: str
    message: str = ""


@dataclass
class TextureReceipt:
    eligible: int = 0
    updated: int = 0
    already_current: int = 0
    skipped: int = 0
    custom_or_unknown: int = 0
    failed: int = 0
    entries: list[TextureEntry] = field(default_factory=list)

    @property
    def message(self) -> str:
        return (
            f"贴图：可处理 {self.eligible}，已更新 {self.updated}，"
            f"已是新版 {self.already_current}，跳过 {self.skipped}，"
            f"自定义或未知 {self.custom_or_unknown}。"
        )

    def add(self, path: str, status: str, message: str = "") -> None:
        self.entries.append(TextureEntry(path, status, message))


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def require_pillow() -> None:
    """Load Pillow only after a hash-authorized image actually needs rendering."""
    global Image
    if Image is not None:
        return
    try:
        from PIL import Image as pil_image
    except ImportError as exc:
        raise TextureApplyError("此贴图规则需要 Pillow，但当前 Local AI 未安装它") from exc
    Image = pil_image


def profile_files(profile_root: Path) -> list[Path]:
    if not profile_root.is_dir():
        return []
    return sorted(profile_root.glob("*.json"))


def read_profiles(profile_root: Path) -> list[dict[str, Any]]:
    profiles: list[dict[str, Any]] = []
    for path in profile_files(profile_root):
        try:
            profile = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise TextureApplyError(f"贴图配置无法读取 {path.name}: {exc}") from exc
        if not isinstance(profile, dict) or not isinstance(profile.get("rules"), list):
            raise TextureApplyError(f"贴图配置格式无效: {path.name}")
        profiles.append(profile)
    return profiles


def safe_relative_path(value: str) -> Path:
    candidate = PurePosixPath(value)
    if PureWindowsPath(value).anchor or "\\" in value or ".." in candidate.parts or not candidate.parts:
        raise TextureApplyError(f"贴图配置包含不安全路径: {value}")
    return Path(*candidate.parts)


def game_root_for_data(data_dir: Path) -> Path:
    return data_dir.parent.parent if data_dir.parent.name.lower() == "www" else data_dir.parent


def image_root(game_root: Path, data_dir: Path) -> Path:
    return game_root / "www" / "img" if data_dir.parent.name.lower() == "www" else game_root / "img"


def encryption_key(data_dir: Path) -> bytes:
    try:
        data = json.loads((data_dir / "System.json").read_text(encoding="utf-8-sig"))
        value = data["encryptionKey"]
    except (OSError, KeyError, TypeError, json.JSONDecodeError) as exc:
        raise TextureApplyError("无法读取游戏的图片加密密钥") from exc
    if not isinstance(value, str) or len(value) != 32:
        raise TextureApplyError("游戏图片加密密钥无效")
    try:
        return bytes.fromhex(value)
    except ValueError as exc:
        raise TextureApplyError("游戏图片加密密钥无效") from exc


def decode_image(path: Path, key: bytes | None = None) -> tuple[bytes, bool]:
    raw = path.read_bytes()
    if raw.startswith(RPGMV_HEADER):
        if key is None:
            raise TextureApplyError(f"加密贴图缺少图片加密密钥: {path.name}")
        if len(raw) < 32:
            raise TextureApplyError(f"加密贴图不完整: {path.name}")
        payload = bytearray(raw[16:])
        for index, byte in enumerate(key):
            payload[index] ^= byte
        if not payload.startswith(b"\x89PNG\r\n\x1a\n"):
            raise TextureApplyError(f"加密贴图解封失败: {path.name}")
        return bytes(payload), True
    if raw.startswith(b"\x89PNG\r\n\x1a\n"):
        return raw, False
    raise TextureApplyError(f"不支持的贴图格式: {path.name}")


def encode_image(png: bytes, encrypted: bool, key: bytes | None = None) -> bytes:
    if not encrypted:
        return png
    if key is None:
        raise TextureApplyError("加密贴图缺少图片加密密钥")
    if not png.startswith(b"\x89PNG\r\n\x1a\n"):
        raise TextureApplyError("只能封装 PNG 贴图")
    header = bytearray(png[:16])
    for index, byte in enumerate(key):
        header[index] ^= byte
    return RPGMV_HEADER + bytes(header) + png[16:]


def image_from_png(png: bytes) -> Image.Image:
    require_pillow()
    with Image.open(io.BytesIO(png)) as opened:
        return opened.convert("RGBA")


def png_from_image(image: Image.Image) -> bytes:
    require_pillow()
    stream = io.BytesIO()
    image.save(stream, format="PNG")
    return stream.getvalue()


def rgba_sha256(png: bytes) -> str:
    image = image_from_png(png)
    return sha256(f"{image.width}x{image.height}:".encode("ascii") + image.tobytes())


def paste_patch(image: Image.Image, rule: dict[str, Any]) -> Image.Image:
    """Paste a compact, verified PNG region without storing a full game asset."""
    require_pillow()
    patch_spec = rule.get("patch")
    if not isinstance(patch_spec, dict) or patch_spec.get("encoding") != "base64-png":
        raise TextureApplyError("局部贴图补丁格式无效")
    try:
        patch_bytes = base64.b64decode(str(patch_spec["data"]), validate=True)
    except (KeyError, ValueError) as exc:
        raise TextureApplyError("局部贴图补丁无法解码") from exc
    expected_patch = str(patch_spec.get("sha256", "")).lower()
    if not expected_patch or sha256(patch_bytes) != expected_patch:
        raise TextureApplyError("局部贴图补丁哈希不匹配")
    box = patch_spec.get("box")
    expected_size = patch_spec.get("expected_size")
    if not (isinstance(box, list) and len(box) == 4 and isinstance(expected_size, list) and len(expected_size) == 2):
        raise TextureApplyError("局部贴图补丁缺少范围或尺寸")
    left, top, right, bottom = (int(value) for value in box)
    if left < 0 or top < 0 or right <= left or bottom <= top or right > image.width or bottom > image.height:
        raise TextureApplyError("局部贴图补丁范围超出画布")
    patch = image_from_png(patch_bytes)
    if patch.size != (right - left, bottom - top) or patch.size != tuple(int(value) for value in expected_size):
        raise TextureApplyError("局部贴图补丁尺寸不匹配")
    out = image.copy()
    out.paste(patch, (left, top))
    return out


def apply_game_textures(
    game_root: Path,
    *,
    source_root: Path | None = None,
    profile_root: Path | None = None,
    inspect_only: bool = False,
) -> TextureReceipt:
    """Apply only hash-authorized texture rules to a generated game copy."""
    if (not inspect_only and source_root is not None and game_root.absolute() != source_root.absolute()
            and game_root.resolve() == source_root.resolve()):
        raise TextureApplyError("副本本身指向原游戏，请更换输出目录")
    with texture_access(game_root, inspect_only=inspect_only):
        return _apply_game_textures(
            game_root, profile_root=profile_root, inspect_only=inspect_only
        )


def _apply_game_textures(
    game_root: Path,
    *,
    profile_root: Path | None = None,
    inspect_only: bool = False,
) -> TextureReceipt:
    game_root = game_root.resolve()
    data_dir = rm_embed.find_data_dir(game_root)
    if data_dir is None:
        raise TextureApplyError("没有找到 RPG Maker data 目录")
    root = game_root_for_data(data_dir)
    images = image_root(root, data_dir)
    if not images.is_dir():
        receipt = TextureReceipt(skipped=1)
        receipt.add("", "skipped", "游戏没有 img 贴图目录")
        return receipt
    profiles = read_profiles(profile_root or DEFAULT_PROFILE_ROOT)
    receipt = TextureReceipt()
    if not profiles:
        receipt.skipped += 1
        receipt.add("", "skipped", "没有匹配该游戏的贴图规则")
        return receipt
    rules_by_path: dict[str, list[dict[str, Any]]] = {}
    for profile in profiles:
        for rule in profile["rules"]:
            relative = safe_relative_path(str(rule.get("path", "")))
            rel_key = relative.as_posix()
            rules_by_path.setdefault(rel_key, []).append(rule)
    present = [(Path(path), rules) for path, rules in rules_by_path.items() if (images / path).is_file()]
    if not present:
        receipt.skipped += 1
        receipt.add("", "skipped", "没有匹配该游戏的贴图资源")
        return receipt
    for relative, candidates in present:
        rel_key = relative.as_posix()
        target = images / relative
        raw = target.read_bytes()
        try:
            key = encryption_key(data_dir) if raw.startswith(RPGMV_HEADER) else None
            payload, encrypted = decode_image(target, key)
        except TextureApplyError as exc:
            # A similarly named resource from another game, a custom asset, or
            # a stale/foreign encryption key cannot be hash-authorized.  It is
            # deliberately preserved rather than blocking text localization.
            receipt.custom_or_unknown += 1
            receipt.add(rel_key, "custom_or_unknown", f"无法识别的资源格式：{exc}")
            continue
        digest = sha256(payload)
        current = next((rule for rule in candidates if digest == str(rule.get("current_sha256", "")).lower()), None)
        rule = next((r for r in candidates if digest in (r.get("source_sha256"), r.get("legacy_sha256"))), None)
        if current is None and rule is None:
            try:
                payload_rgba = rgba_sha256(payload)
            except (OSError, ValueError, TextureApplyError):
                receipt.custom_or_unknown += 1
                receipt.add(rel_key, "custom_or_unknown", "资源无法解码为已验证 PNG")
                continue
            for candidate in candidates:
                expected_rgba = str(candidate.get("current_rgba_sha256", "")).lower()
                if expected_rgba and payload_rgba == expected_rgba:
                    current = candidate
                    break
        if current is not None:
            receipt.already_current += 1
            receipt.add(rel_key, "already_current")
            continue
        if rule is None:
            receipt.custom_or_unknown += 1
            receipt.add(rel_key, "custom_or_unknown", "资源哈希未命中已验证版本")
            continue
        receipt.eligible += 1
        if inspect_only:
            receipt.add(rel_key, "eligible")
            continue
        if rule.get("operation") != "paste_patch":
            receipt.failed += 1
            raise TextureApplyError(f"贴图规则使用未知操作: {rel_key}")
        try:
            rendered = png_from_image(paste_patch(image_from_png(payload), rule))
        except (OSError, ValueError, TextureApplyError) as exc:
            receipt.failed += 1
            receipt.add(rel_key, "failed", str(exc))
            raise TextureApplyError(f"处理贴图失败 {rel_key}: {exc}") from exc
        expected = str(rule.get("current_sha256", "")).lower()
        expected_rgba = str(rule.get("current_rgba_sha256", "")).lower()
        if sha256(rendered) != expected and (not expected_rgba or rgba_sha256(rendered) != expected_rgba):
            receipt.failed += 1
            raise TextureApplyError(f"贴图输出哈希与经验证版本不一致: {rel_key}")
        replacement = encode_image(rendered, encrypted, key)
        replace_texture_bytes(game_root, target, raw, replacement)
        reread, _ = decode_image(target, key)
        if sha256(reread) != expected and (not expected_rgba or rgba_sha256(reread) != expected_rgba):
            receipt.failed += 1
            raise TextureApplyError(f"贴图写回无法复读: {rel_key}")
        receipt.updated += 1
        receipt.add(rel_key, "updated")
    return receipt
