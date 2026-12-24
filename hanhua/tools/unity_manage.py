"""Read Unity preparation state and narrowly restore tracked Local AI files.

This command never starts a game or contacts a model.  It only trusts a
manifest written by this tool, and restores an entry when its current digest
still equals the digest recorded immediately after installation.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import sys
import uuid
from pathlib import Path

import unity_xuat


STATE_NAME = unity_xuat.MANAGED_STATE_NAME
PLATFORM_MARKERS = (
    "steam_appid.txt", "steam_api.dll", "steam_api64.dll", "eossdk-win64-shipping.dll",
    "galaxy64.dll", "epic_online_services.dll",
)


def state_path(root: Path) -> Path:
    return root / STATE_NAME


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def resolve_root(value: str) -> Path:
    selected = Path(value).expanduser()
    if unity_xuat._managed_reparse_point(selected):
        raise ValueError("所选目录本身是链接或联接点，拒绝在其目标目录读写。")
    root = unity_xuat.find_unity_root(selected)
    if root is None:
        raise ValueError("没有识别到 Unity 游戏目录。请选择含游戏 exe 与 Unity 数据文件的目录。")
    if unity_xuat.managed_has_reparse_points(root):
        raise ValueError("游戏目录含链接或联接点，拒绝在无法界定的目录范围内操作。")
    return root.resolve()


def relative_file(root: Path, value: str) -> Path | None:
    candidate = (root / value).resolve()
    try:
        candidate.relative_to(root)
    except ValueError:
        return None
    return candidate


def load_state(root: Path) -> dict | None:
    return unity_xuat.trusted_managed_state(root)


def untrusted_state_present(root: Path) -> bool:
    return state_path(root).is_file() and load_state(root) is None


def write_scope() -> list[str]:
    return [
        "BepInEx/plugins（XUnity 与必要依赖）",
        "BepInEx/config（翻译器与字体配置）",
        "BepInEx/Translation/zh-CN/Text（词表与译文）",
        "winhttp.dll、doorstop_config.ini、汉化启动脚本与本工具标记",
    ]


def chinese_evidence(root: Path) -> list[str]:
    evidence: list[str] = []
    folder = unity_xuat.text_dir(root)
    translated = 0
    if folder.is_dir():
        for dictionary in unity_xuat.dictionary_paths(folder):
            for source, target in unity_xuat.parse_xuat(dictionary).items():
                if target and target != source and any("\u4e00" <= char <= "\u9fff" for char in target):
                    translated += 1
        if translated:
            evidence.append(f"现有 XUnity 中文词库约 {translated} 条非原文译文")
    for relative in ("BepInEx/Translation/zh-CN", "Localization/zh-CN", "StreamingAssets/Localization/zh-CN"):
        if (root / relative).is_dir():
            evidence.append(f"发现中文目录 {relative}")
    if not evidence:
        evidence.append("未在保守检查范围发现中文词库或语言目录；这不等于游戏没有自带中文")
    return evidence


def inspect(root: Path) -> dict:
    backend = unity_xuat.detect_backend(root)
    executable = unity_xuat.find_game_exe(root)
    state = load_state(root)
    xuat = unity_xuat.xuat_installed(root)
    legacy_marker = (root / "hanhua_unity.txt").is_file()
    untrusted_state = untrusted_state_present(root)
    copy_ok, _copy_reason = copy_eligible(root)
    install_ok, install_reason = unity_xuat.installation_preflight(root)
    blocked = backend not in {"mono", "il2cpp"} or executable is None or not install_ok
    conflict = not install_ok and backend in {"mono", "il2cpp"} and executable is not None
    if backend not in {"mono", "il2cpp"}:
        message = "未识别出 Mono 或 IL2CPP Unity 运行环境，未进行任何写入。"
    elif executable is None:
        message = "未找到游戏 exe，未进行任何写入。"
    elif not install_ok:
        suffix = "检测到游戏目录内未验证的 managed 清单，不能据此认定归属。" if untrusted_state else ""
        message = install_reason + suffix
    elif state is not None:
        message = "检测到本工具记录的 Unity 汉化文件。可继续补译、查漏句，或按记录安全撤回。"
    elif xuat or legacy_marker:
        message = "检测到已有 Local AI / XUnity 准备痕迹，但没有外部可验证记录；不会自动覆盖或撤回。"
    else:
        message = "已识别 Unity 游戏，尚未发现 BepInEx 冲突。安装会先记录本轮新增或改写的文件。"
    message += " 实际写入范围：" + "；".join(write_scope()) + "。中文线索：" + "；".join(chinese_evidence(root)) + "。"
    return {
        "root": str(root),
        "backend": backend,
        "executable": executable.name if executable else None,
        "blocked": blocked,
        "conflict": conflict,
        "xuat_installed": xuat,
        "managed_entries": len(state["entries"]) if state else 0,
        "can_copy": copy_ok,
        "will_write": write_scope(),
        "chinese_evidence": chinese_evidence(root),
        "message": message,
    }


def has_reparse_points(root: Path) -> bool:
    """Avoid dereferencing symlinked game data into a supposedly isolated copy."""
    return unity_xuat.managed_has_reparse_points(root)


def game_size(root: Path) -> int:
    total = 0
    for current, _dirs, files in os.walk(root, topdown=True, followlinks=False):
        for name in files:
            path = Path(current) / name
            if unity_xuat._managed_reparse_point(path):
                raise ValueError("游戏目录含链接或联接点，不能计算独立副本大小。")
            total += path.stat().st_size
    return total


def copy_eligible(root: Path) -> tuple[bool, str]:
    """Return whether a full sibling copy can remain self-contained and recoverable."""
    if has_reparse_points(root):
        return False, "游戏目录含链接或联接点，无法安全复制为独立副本。"
    if (root / "BepInEx").exists() or state_path(root).exists() or any((root / name).exists() for name in unity_xuat.MANAGED_ROOT_FILES):
        return False, "已检测到插件或汉化安装痕迹；副本的可信登记不能跨绝对路径复用，请从干净版创建副本。"
    for marker in PLATFORM_MARKERS:
        if (root / marker).is_file():
            return False, "检测到外部平台运行时依赖，无法保证副本能独立启动。"
    needed = game_size(root) * 12 // 10
    try:
        free = shutil.disk_usage(root.parent).free
    except OSError:
        return False, "无法读取目标磁盘剩余空间。"
    if free < needed:
        return False, "同级磁盘空间不足以创建完整游戏副本。"
    return True, "可创建独立副本。"


def next_copy_path(root: Path) -> Path:
    base = root.with_name(root.name + "-简中")
    if not base.exists():
        return base
    for index in range(2, 1000):
        candidate = root.with_name(f"{root.name}-简中-{index}")
        if not candidate.exists():
            return candidate
    raise RuntimeError("找不到可用的中文副本目录名。")


def copy_game(root: Path) -> dict:
    allowed, reason = copy_eligible(root)
    if not allowed:
        return {"root": str(root), "blocked": True, "message": reason}
    destination = next_copy_path(root)
    temporary = root.parent / (".localai-unity-copy-" + uuid.uuid4().hex)
    try:
        shutil.copytree(root, temporary, copy_function=shutil.copy2)
        temporary.rename(destination)
    except (OSError, shutil.Error) as error:
        if temporary.exists() and temporary.parent == root.parent and temporary.name.startswith(".localai-unity-copy-"):
            shutil.rmtree(temporary)
        return {"root": str(root), "blocked": True, "message": f"未完成副本创建：{error}"}
    return {"root": str(destination), "source": str(root), "blocked": False,
            "message": "已创建独立中文副本，原游戏未改动。请在副本上安装汉化。"}


def parse_task_terms(value: str) -> list[tuple[str, str]]:
    terms: list[tuple[str, str]] = []
    for line in value.replace("\r", "").split("\n"):
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        for separator in ("->", "=", "，", ","):
            if separator in line:
                source, target = (part.strip() for part in line.split(separator, 1))
                if source and target:
                    terms.append((source, target))
                break
    return terms


def terms_impact(root: Path) -> dict:
    terms = parse_task_terms(os.environ.get("HANHUA_GLOSSARY", ""))
    found: list[dict] = []
    for dictionary in unity_xuat.dictionary_paths(unity_xuat.text_dir(root)):
        for source, translation in unity_xuat.parse_xuat(dictionary).items():
            for term, wanted in terms:
                if term not in source:
                    continue
                status = "already_matches" if wanted in translation else "review_or_retranslate"
                found.append({"source": source, "translation": translation, "dictionary_file": dictionary.name,
                              "term": term, "wanted": wanted, "status": status})
    review = [row for row in found if row["status"] == "review_or_retranslate"]
    message = f"术语表命中 {len(found)} 项，其中 {len(review)} 项与当前译名不一致。没有改动现有词库。"
    for row in review[:100]:
        message += (f"\n\n{row['source']}\n现译　{row['translation']}\n"
                    f"期望译名　{row['term']} → {row['wanted']}　·　{row['dictionary_file']}")
    if len(review) > 100:
        message += "\n仅显示前 100 项。可缩小任务词表后再次检查。"
    return {"root": str(root), "count": len(found), "items": found, "blocked": False, "message": message}


def restore(root: Path) -> dict:
    state = load_state(root)
    if state is None:
        return {"root": str(root), "restored": 0, "preserved": 0, "blocked": True,
                "message": "没有本工具的可验证安装记录，拒绝自动撤回。"}
    restored = 0
    preserved = 0
    unsupported = 0
    remaining: list[dict] = []
    for entry in state["entries"]:
        if not isinstance(entry, dict) or not isinstance(entry.get("path"), str):
            preserved += 1
            remaining.append(entry)
            continue
        path = relative_file(root, entry["path"])
        if path is None or path.is_dir():
            preserved += 1
            remaining.append(entry)
            continue
        kind = entry.get("kind")
        after = entry.get("after_sha256")
        if not isinstance(after, str) or not path.is_file() or sha256(path) != after:
            preserved += 1
            remaining.append(entry)
            continue
        if kind == "created":
            path.unlink()
            restored += 1
        elif kind == "modified" and isinstance(entry.get("before"), str):
            try:
                original = bytes.fromhex(entry["before"])
            except ValueError:
                preserved += 1
                remaining.append(entry)
                continue
            path.write_bytes(original)
            restored += 1
        else:
            unsupported += 1
            remaining.append(entry)
    if not remaining:
        state_path(root).unlink(missing_ok=True)
        unity_xuat.managed_registry_path(root).unlink(missing_ok=True)
        if state.get("bepinex_existed_before") is False:
            bepinex = root / "BepInEx"
            if bepinex.is_dir() and not unity_xuat._managed_reparse_point(bepinex):
                for current, _dirs, _files in os.walk(bepinex, topdown=False):
                    try:
                        Path(current).rmdir()
                    except OSError:
                        pass
    elif restored:
        # Completed entries are permanently removed from the trusted record.
        # A second restore must only reconsider files we deliberately preserved.
        state["entries"] = remaining
        rendered = json.dumps(state, ensure_ascii=False, indent=2) + "\n"
        unity_xuat.write_utf8_atomic(state_path(root), rendered)
        registry = unity_xuat.managed_registry_path(root)
        record = json.loads(registry.read_text(encoding="utf-8-sig"))
        record["manifest_sha256"] = hashlib.sha256(state_path(root).read_bytes()).hexdigest()
        unity_xuat.write_utf8_atomic(registry, json.dumps(record, ensure_ascii=False, indent=2) + "\n")
    message = f"已恢复 {restored} 个本轮文件。"
    if preserved:
        message += f" {preserved} 个文件在安装后被修改、缺失或无法确认，已保留。"
    if unsupported:
        message += f" {unsupported} 个大文件没有可验证的原始副本，未自动处理。"
    return {"root": str(root), "restored": restored, "preserved": preserved,
            "unsupported": unsupported, "blocked": bool(preserved or unsupported), "message": message}


def trace(root: Path, source: str) -> dict:
    report = unity_xuat.trace_text(root, source)
    translation = report.get("translation")
    observed = bool(report.get("runtime_observed"))
    hook = report.get("last_game_log")
    offline = report.get("offline_sources") or []
    if translation and translation != source:
        message = f"词库命中 {report.get('dictionary_file')}，当前译文为“{translation}”。"
    elif observed or offline:
        message = "尚无有效译文，可执行补翻译。"
    else:
        message = "尚未找到这句原文，请在游戏里触发后再查。"
    scan = "、".join(map(str, offline[:5])) if offline else ("未匹配" if report.get("offline_scan_available") else "没有扫描记录")
    runtime = str(report.get("runtime_origin") or "已记录") if observed else "没有漏句记录，待启动确认"
    message += f"\n\n原文　{source}\n静态提取　{scan}\n游玩记录　{runtime}\n最近插件日志　{hook or '待启动确认'}"
    if translation and translation != source:
        message += "\n如果游戏里仍空白，请检查字体、文字控件和场景刷新。"
    report["message"] = message
    return report


def emit(report: dict) -> None:
    print(json.dumps(report, ensure_ascii=False, sort_keys=True))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--inspect", metavar="GAME")
    group.add_argument("--restore", metavar="GAME")
    group.add_argument("--trace", nargs=2, metavar=("GAME", "SOURCE"))
    group.add_argument("--terms-impact", metavar="GAME")
    group.add_argument("--copy", metavar="GAME")
    args = parser.parse_args(argv)
    try:
        if args.inspect:
            report = inspect(resolve_root(args.inspect))
        elif args.restore:
            report = restore(resolve_root(args.restore))
        elif args.copy:
            report = copy_game(resolve_root(args.copy))
        elif args.terms_impact:
            report = terms_impact(resolve_root(args.terms_impact))
        else:
            root, source = args.trace
            report = trace(resolve_root(root), source)
    except (OSError, ValueError, RuntimeError) as error:
        emit({"blocked": True, "message": str(error)})
        return 2
    emit(report)
    return 2 if report.get("blocked") else 0


if __name__ == "__main__":
    raise SystemExit(main())
