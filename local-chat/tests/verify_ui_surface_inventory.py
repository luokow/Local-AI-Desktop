#!/usr/bin/env python3
"""Keep every in-app WinUI surface visible to the Local AI design review.

The manifest is deliberately an allow-list.  A new dialog, popup, page, settings
section, or named overlay makes this command fail until its owner, shared visual
relationship, independent state and real-window route are recorded.  It is not a
pixel test.  The matching WindowProbe route remains the proof of composition.
"""
from __future__ import annotations

import argparse
import ast
import hashlib
import json
import re
from pathlib import Path


KIND_PATTERNS = {
    "native-window": re.compile(r"\bclass\s+\w+\s*:\s*(?:\w+\.)*Window\b|\bnew\s+(?:\w+\.)*Window\s*\("),
    # ReviewWork resolves a path. ReviewImageLocations emits --locations-json only.
    "review-entry": re.compile(r"\bHanhuaCommand\.Review(?!(?:Work|ImageLocations)\b)\w*\s*\("),
    "content-dialog": re.compile(r"(?:\bnew\s+(?:\w+\.)*ContentDialog\b|\bContentDialog\??\s+\w+\s*=\s*new\s*\()"),
    "xaml-content-dialog": re.compile(r"<(?:\w+:)?ContentDialog(?=\s|/?>)"),
    "content-dialog-factory": re.compile(r"\bContentDialog\s+\w+\s*\("),
    "dialog-factory-call": re.compile(r"\b(?:ChatDialog|GameDialogAsync)\s*\("),
    "content-dialog-subclass": re.compile(r"\bclass\s+\w+\s*:\s*(?:\w+\.)*ContentDialog\b"),
    "menu-flyout": re.compile(r"(?:\bnew\s+(?:\w+\.)*MenuFlyout\b|\bMenuFlyout\??\s+\w+\s*=\s*new\s*\()"),
    "flyout": re.compile(r"(?:\bnew\s+(?:\w+\.)*Flyout\b|\bFlyout\??\s+\w+\s*=\s*new\s*\()"),
    "popup": re.compile(r"(?:\bnew\s+(?:\w+\.)*Popup\b|\bPopup\??\s+\w+\s*=\s*new\s*\()"),
    "xaml-menu-flyout": re.compile(r"<(?:\w+:)?MenuFlyout(?=\s|/?>)"),
    "xaml-flyout": re.compile(r"<(?:\w+:)?Flyout(?=\s|/?>)"),
    "xaml-popup": re.compile(r"<(?:\w+:)?Popup(?=\s|/?>)"),
    "user-control": re.compile(r"<(?:\w+:)?UserControl(?=\s|/?>)", re.MULTILINE),
    "page": re.compile(r"<(?:\w+:)?Page(?=\s|/?>)", re.MULTILINE),
    "window": re.compile(r"<(?:\w+:)?Window(?=\s|/?>)", re.MULTILINE),
    # Individual SettingsCard rows are content, while a SelectorBar item and its
    # matching named section are navigable surfaces.  Both patterns are generic
    # so a later eighth section cannot inherit a prior section's approval.
    "settings-selector": re.compile(r'<SelectorBarItem\b[^>]*\bx:Name="[^"]+"', re.DOTALL),
    "settings-section": re.compile(r'x:Name="\w*SettingsSection"'),
    "embedded-editor-confirm": re.compile(r'<(?:Grid|StackPanel|Border)\b[^>]*\bx:Name="[^"]*(?:EditorGrid|Editor|ConfirmBar|Confirmation|Confirm)[^"]*"', re.DOTALL),
    "overlay": re.compile(r"x:Name=\"[^\"]*(?:Overlay|OverlayHost|CloseOverlay)[^\"]*\""),
}

POPUP_KINDS = {"content-dialog", "xaml-content-dialog", "content-dialog-factory", "content-dialog-subclass", "dialog-factory-call", "menu-flyout", "flyout", "popup", "xaml-menu-flyout", "xaml-flyout", "xaml-popup"}
REQUIRED_FIELDS = ("id", "path", "kind", "locator", "group")
REQUIRED_GROUP_FIELDS = ("id", "owner", "shared_relation", "independent_purpose", "real_window")


def line_of(text: str, index: int) -> int:
    return text.count("\n", 0, index) + 1


def locator_of(match: re.Match[str]) -> str:
    # A token plus its occurrence is resilient to harmless copy changes while
    # still making a later second control in the same file an unreviewed entry.
    return re.sub(r"\s+", " ", match.group(0)).strip()


def mask_noncode(text: str, is_xaml: bool) -> str:
    """Mask comments and C# literals while preserving offsets and line numbers."""
    chars = list(text)

    def blank(start: int, end: int) -> None:
        for position in range(start, end):
            if chars[position] != "\n":
                chars[position] = " "

    if is_xaml:
        for match in re.finditer(r"<!--.*?-->", text, re.DOTALL):
            blank(match.start(), match.end())
        return "".join(chars)

    index = 0
    length = len(text)
    while index < length:
        if text.startswith("//", index):
            end = text.find("\n", index)
            blank(index, length if end < 0 else end)
            index = length if end < 0 else end
        elif text.startswith("/*", index):
            end = text.find("*/", index + 2)
            end = length if end < 0 else end + 2
            blank(index, end)
            index = end
        elif text.startswith('$@"', index) or text.startswith('@$"', index):
            start, verbatim, index = index, True, index + 3
            while index < length:
                if text[index] == '"':
                    if index + 1 < length and text[index + 1] == '"':
                        index += 2
                        continue
                    index += 1
                    break
                index += 1
            blank(start, min(index, length))
        elif text.startswith('@"', index):
            start, verbatim, index = index, True, index + 2
            while index < length:
                if text[index] == '"':
                    if index + 1 < length and text[index + 1] == '"':
                        index += 2
                        continue
                    index += 1
                    break
                index += 1
            blank(start, min(index, length))
        elif text.startswith('$"', index) or text[index] in {'"', "'"}:
            start = index
            delimiter = "'" if text[index] == "'" else '"'
            index += 2 if text.startswith('$"', index) else 1
            while index < length:
                if text[index] == delimiter:
                    index += 1
                    break
                if text[index] == '\\':
                    index += 2
                else:
                    index += 1
            blank(start, min(index, length))
        else:
            index += 1
    return "".join(chars)


def discover(source_root: Path) -> list[dict[str, object]]:
    findings: list[dict[str, object]] = []
    for path in sorted(source_root.rglob("*")):
        if path.suffix not in {".cs", ".xaml"} or any(part in {"bin", "obj"} for part in path.relative_to(source_root).parts):
            continue
        raw_text = path.read_text(encoding="utf-8-sig")
        text = mask_noncode(raw_text, path.suffix == ".xaml")
        relative = path.relative_to(source_root).as_posix()
        for kind, pattern in KIND_PATTERNS.items():
            if kind.startswith("xaml") or kind in {"user-control", "page", "window", "settings-selector", "settings-section", "embedded-editor-confirm", "overlay"}:
                if path.suffix != ".xaml":
                    continue
            elif path.suffix != ".cs":
                continue
            for match in pattern.finditer(text):
                if kind == "dialog-factory-call":
                    line = raw_text.splitlines()[line_of(text, match.start()) - 1]
                    if re.search(r"\b(?:private|public|protected|internal)\b.*\b(?:ChatDialog|GameDialogAsync)\s*\(", line):
                        continue
                locator = locator_of(match)
                findings.append({
                    "path": relative,
                    "kind": kind,
                    "locator": locator,
                    "line": line_of(text, match.start()),
                })
    # Include the actual review tools. Ordinary CLI file prompts and stand-alone
    # editors are recorded too, so each new use must be classified by its caller.
    tools = source_root.resolve().parent.parent.parent / "hanhua" / "tools"
    if (source_root / "HanhuaPanel.Vision.cs").is_file() and tools.is_dir():
        for path in sorted(tools.rglob("*.py")):
            relative = path.relative_to(tools)
            if path.name.startswith("test_") or set(relative.parts[:-1]) & {"vendor", "tests", ".venv", "__pycache__"}:
                continue
            code = path.read_text(encoding="utf-8-sig")
            if "tkinter" not in code:
                continue
            tree = ast.parse(code, filename=str(path))
            aliases = {alias.asname: alias.name for n in ast.walk(tree)
                       if isinstance(n, ast.ImportFrom) and n.module == "tkinter"
                       for alias in n.names if alias.asname and alias.name in {"Tk", "Toplevel"}}
            for call in (n for n in ast.walk(tree) if isinstance(n, ast.Call)):
                name = ast.unparse(call.func).split(".")[-1]
                name = aliases.get(name, name)
                if name in {"Tk", "Toplevel"}:
                    findings.append({"path": "../hanhua/tools/" + relative.as_posix(),
                                     "kind": "tool-window", "locator": name, "line": call.lineno})
    # Two controls may deliberately have the same compact source line.  Preserve
    # their occurrence so that adding a second copy in an already reviewed file
    # cannot silently reuse the first entry's approval.
    occurrences: dict[tuple[str, str, str], int] = {}
    for finding in findings:
        base = (str(finding["path"]), str(finding["kind"]), str(finding["locator"]))
        occurrences[base] = occurrences.get(base, 0) + 1
        if occurrences[base] > 1:
            finding["locator"] = f"{finding['locator']} [occurrence {occurrences[base]}]"
        seed = f"{finding['path']}:{finding['kind']}:{finding['locator']}".encode("utf-8")
        finding["id"] = f"{finding['kind']}-{hashlib.sha256(seed).hexdigest()[:12]}"
    return findings


def group_for(finding: dict[str, object]) -> str:
    kind = str(finding["kind"])
    if kind in {"tool-window", "review-entry"} or finding["path"] == "ReviewWindow.cs":
        return "reviews"
    if kind in {"settings-selector", "settings-section"}:
        return "settings-navigation"
    if kind in {"content-dialog", "xaml-content-dialog", "content-dialog-factory", "content-dialog-subclass", "dialog-factory-call"}:
        return "dialogs"
    if kind in {"menu-flyout", "flyout", "popup", "xaml-menu-flyout", "xaml-flyout", "xaml-popup"}:
        return "popups"
    return "shell"


GROUPS = [
    {"id": "reviews", "owner": "汉化复核与独立工具", "shared_relation": "客户端内由 ReviewSession 承载，沿用原生窗口和公共资源。", "independent_purpose": "保留各副本、编辑器及独立脚本的运行方式。", "real_window": "tests/WorkspaceWindowProbe/native_review.py"},
    {"id": "dialogs", "owner": "各工作区和设置的调用方", "shared_relation": "弹窗共享应用主题资源、主次操作层级和键盘焦点。", "independent_purpose": "保留各任务的取消、确认和持久化范围。", "real_window": "tests/WorkspaceWindowProbe/overlay_theme.py"},
    {"id": "popups", "owner": "各工作区和设置的调用方", "shared_relation": "菜单和浮层共享弹出层表面、边框、文字与反馈。", "independent_purpose": "保留局部选择和命令对象，不跨工作区写入。", "real_window": "tests/WorkspaceWindowProbe/overlay_theme.py"},
    {"id": "settings-navigation", "owner": "设置页", "shared_relation": "选择器与对应内容区成对出现，维持设置列宽和窄窗可达性。", "independent_purpose": "每个分区保留自己的偏好和保存范围。", "real_window": "tests/WorkspaceWindowProbe/settings_layout.py"},
    {"id": "shell", "owner": "三工作区共用壳层", "shared_relation": "页面、用户控件和覆盖层保持既有工作区几何、文字和可达性。", "independent_purpose": "保留对应任务状态和关闭语义。", "real_window": "tests/WorkspaceWindowProbe/run.py"},
]


def suggested_entry(finding: dict[str, object]) -> dict[str, object]:
    return {
        "id": finding["id"], "path": finding["path"], "kind": finding["kind"], "locator": finding["locator"],
        "group": group_for(finding),
    }


def load_manifest(path: Path) -> list[dict[str, object]]:
    document = json.loads(path.read_text(encoding="utf-8-sig"))
    if document.get("schema_version") != 1 or not isinstance(document.get("surfaces"), list) or not isinstance(document.get("groups"), list):
        raise ValueError("surface inventory must have schema_version=1 plus groups and surfaces arrays")
    groups = {entry.get("id"): entry for entry in document["groups"]}
    for group in groups.values():
        missing = [field for field in REQUIRED_GROUP_FIELDS if not str(group.get(field, "")).strip()]
        if missing:
            raise ValueError(f"surface inventory group is incomplete: {group.get('id', '<unnamed>')} missing {', '.join(missing)}")
    surfaces = document["surfaces"]
    for entry in surfaces:
        missing = [field for field in REQUIRED_FIELDS if not str(entry.get(field, "")).strip()]
        if missing:
            raise ValueError(f"surface inventory entry is incomplete: {entry.get('id', '<unnamed>')} missing {', '.join(missing)}")
        if entry["group"] != group_for(entry):
            raise ValueError(f"surface inventory entry {entry['id']} has an unrelated group")
        if entry["group"] not in groups:
            raise ValueError(f"surface inventory entry {entry['id']} references an unknown group {entry['group']}")
    return surfaces


def style_errors(source_root: Path, findings: list[dict[str, object]]) -> list[str]:
    errors: list[str] = []
    route = source_root / "HanhuaPanel.Vision.cs"
    if route.is_file():
        code = mask_noncode(route.read_text(encoding="utf-8-sig"), False)
        if not re.search(r"new\s+ReviewSession\(start\)[^{}]*?Process\.Start\(start\)", code, re.S):
            errors.append("ReviewSession must attach the native UI before the review process starts.")
    app = (source_root / "App.xaml").read_text(encoding="utf-8-sig")
    if any(f["kind"] in POPUP_KINDS for f in findings):
        required_fragments = (
            '<Style TargetType="ContentDialog" BasedOn="{StaticResource',
            '<Style TargetType="FlyoutPresenter" BasedOn="{StaticResource',
            '<Style TargetType="MenuFlyoutPresenter" BasedOn="{StaticResource',
        )
        for fragment in required_fragments:
            if fragment not in app:
                errors.append(f"App.xaml must apply a shared implicit {fragment} style.")
    for finding in findings:
        if finding["kind"] != "content-dialog":
            continue
        text = (source_root / str(finding["path"])).read_text(encoding="utf-8-sig")
        lines = text.splitlines()
        line_number = int(finding["line"])
        # Limit this check to the creation expression, not a later media canvas.
        window = mask_noncode("\n".join(lines[line_number - 1:]), False).split(";", 1)[0]
        if re.search(r"\b(?:Background|Foreground|BorderBrush)\s*=\s*new\s+SolidColorBrush", window):
            errors.append(f"{finding['path']}:{finding['line']} gives a ContentDialog local color; use the shared overlay resource instead.")
    for finding in findings:
        if finding["kind"] != "content-dialog-subclass":
            continue
        path = source_root / str(finding["path"])
        text = path.read_text(encoding="utf-8-sig")
        if not re.search(r'(?<![.\w])(?:this\.)?Style\s*=\s*\(Style\)Application\.Current\.Resources\["ProductDialogStyle"\]', text):
            errors.append(f"{finding['path']}:{finding['line']} is a ContentDialog subclass and must explicitly select the shared product dialog style.")
    return errors


def review_scope_errors(ledger_path: Path, receipt_path: Path | None,
                        findings: list[dict[str, object]]) -> list[str]:
    """Load the desktop-specific scope checker only for a review-window change.

    The ordinary source inventory remains usable in a minimal Python environment.
    """
    try:
        import sys
        probe = Path(__file__).with_name("WorkspaceWindowProbe")
        if str(probe) not in sys.path:
            sys.path.insert(0, str(probe))
        from related_controls import require_review_scope, require_scope
        ledger = json.loads(ledger_path.read_text(encoding="utf-8-sig"))
        receipt = (json.loads(receipt_path.read_text(encoding="utf-8-sig"))
                   if receipt_path is not None else None)
        if not isinstance(ledger, dict) or (receipt_path is not None and not isinstance(receipt, dict)):
            raise ValueError("The change ledger and receipt must be JSON objects")
        require_scope(ledger)
        routes = {item["id"]: item["locator"] for item in findings if item["kind"] == "review-entry"}
        require_review_scope(ledger, routes, receipt)
        # ReviewGame, ReviewImage, etc. use their own named scenario. A different
        # successful scenario (e.g. appearance) cannot stand in for that window.
        for entry in ledger.get("review_scope", {}).get("entrypoints", []):
            command = routes[entry["entry_id"]]
            expected = command.split("Review", 1)[1].split("(", 1)[0].strip().lower()
            if entry["acceptance_check"] != expected:
                raise ValueError(f"{command} expected {expected} receipt check")
    except (ImportError, OSError, ValueError) as error:
        return ["Review scope rejected the change: " + str(error)]
    return []


def verify(source_root: Path, manifest_path: Path, change_ledger: Path | None = None,
           review_receipt: Path | None = None) -> tuple[list[dict[str, object]], list[str]]:
    findings = discover(source_root)
    manifest = load_manifest(manifest_path)
    manifest_keys = {(e["path"], e["kind"], e["locator"]) for e in manifest}
    discovered_keys = {(f["path"], f["kind"], f["locator"]) for f in findings}
    errors = []
    for finding in findings:
        key = (finding["path"], finding["kind"], finding["locator"])
        if key not in manifest_keys:
            errors.append(f"unreviewed UI surface {finding['path']}:{finding['line']} [{finding['kind']}] {finding['locator']}")
    for entry in manifest:
        key = (entry["path"], entry["kind"], entry["locator"])
        if key not in discovered_keys:
            errors.append(f"stale UI inventory entry {entry['id']} no longer matches {entry['path']} [{entry['kind']}]")
    errors.extend(style_errors(source_root, findings))
    if review_receipt is not None and change_ledger is None:
        errors.append("Native review receipt requires a change ledger")
    elif change_ledger is not None:
        errors.extend(review_scope_errors(change_ledger, review_receipt, findings))
    return findings, errors


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--source-root", type=Path, required=True)
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--out", type=Path)
    parser.add_argument("--suggest-out", type=Path, help="Write candidate review entries without changing the approved allow-list.")
    parser.add_argument("--change-ledger", type=Path,
                        help="Bind discovered review routes to affected surfaces for this review-window change.")
    parser.add_argument("--review-receipt", type=Path,
                        help="PASS receipt from native_review.py for the same candidate.")
    args = parser.parse_args()
    findings, errors = verify(args.source_root, args.manifest, args.change_ledger, args.review_receipt)
    document = {"schema_version": 1, "groups": GROUPS, "surfaces": [suggested_entry(item) for item in findings]}
    if any(path and path.resolve() == args.manifest.resolve() for path in (args.suggest_out, args.out)):
        parser.error("Report and suggestion must not overwrite the reviewed manifest")
    if args.suggest_out:
        args.suggest_out.parent.mkdir(parents=True, exist_ok=True)
        args.suggest_out.write_text(json.dumps(document, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    report = {"status": "PASS" if not errors else "FAIL", "surfaces": findings, "errors": errors}
    serialized = json.dumps(report, ensure_ascii=False, indent=2) + "\n"
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(serialized, encoding="utf-8")
    print(serialized, end="")
    return 0 if not errors else 1


if __name__ == "__main__":
    raise SystemExit(main())
