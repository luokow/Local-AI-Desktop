"""Exercise a genuinely new workspace through every navigation dock.

This is intentionally separate from the broad workspace probe.  It covers the
empty landing transition that previously passed ordinary containment checks
while its illustration, title and composer occupied unrelated horizontal
columns.
"""

from __future__ import annotations

import json
import tempfile
import time
import traceback
from pathlib import Path
import design_parity
from geometry import WIDE_SPLIT_MINIMUM


DOCKS = ("Top", "Right", "Bottom", "Left")
SIZES = (("wide", 1720, 1026), ("medium", 960, 740), ("narrow", 460, 675))
WORKSPACES = {
    "chat": ("ChatModeItem", "SessionPicker", "ChatComposerSurface", "ChatCommandSurface", "ChatTaskStatusSurface"),
    "video": ("VideoModeItem", "VideoSessionPicker", "VideoComposerSurface", "VideoCommandSurface", "VideoTaskStatusSurface"),
    "image": ("ImageDockButton", "ImageHistory", "ImageComposerSurface", None, "ImageStatus"),
    "hanhua": ("HanhuaModeItem", "HanhuaSessionPicker", "HanhuaComposerSurface", "HanhuaCommandSurface", "HanhuaTaskStatusSurface"),
}

# Four welcome pages use the same geometry. The original split is still
# required when a user opens a real video or translation workspace.
WORKBENCH_STAGES = {
    "video": "VideoPreviewSurface",
    "hanhua": "HanhuaPrimarySurface",
}
WORKBENCH_PRIMARY_ACTIONS = {
    "video": "StartVideoButton",
    "hanhua": "HanhuaComposerStartButton",
}


def _right(rect):
    return rect["x"] + rect["w"]


def _bottom(rect):
    return rect["y"] + rect["h"]


def _center_x(rect):
    return rect["x"] + rect["w"] / 2


def _contains(outer: dict, inner: dict, tolerance: float = 1) -> bool:
    return (inner["x"] >= outer["x"] - tolerance
            and _right(inner) <= _right(outer) + tolerance
            and inner["y"] >= outer["y"] - tolerance
            and _bottom(inner) <= _bottom(outer) + tolerance)


def _vertical_overlap(first: dict, second: dict) -> float:
    return min(_bottom(first), _bottom(second)) - max(first["y"], second["y"])


def _prepare(run, root: Path) -> None:
    """Use the normal history fixture while making all initial drafts empty."""
    data = root / "local-chat" / "data"
    for filename, empty_id in (("sessions", "chat-draft"), ("video-sessions", "video-empty"), ("hanhua-sessions", "hanhua-empty")):
        path = data / f"{filename}.json"
        payload = run.get(path)
        payload["active_id" if filename == "hanhua-sessions" else "activeId"] = empty_id
        for session in payload["sessions"]:
            if session["id"] == empty_id:
                session["title"] = "新建验收空白页"
                if "draftInput" in session:
                    session["draftInput"] = ""
        if filename == "video-sessions":
            # A normal error view is a preservation control.  Landing assertions
            # must not be generalized into hiding useful task feedback.
            history = next(item for item in payload["sessions"] if item["id"] == "video-history")
            history["lastStatus"] = "生成失败"
            history["lastError"] = "私有验收用的已知失败状态"
        run.put(path, payload)
    run.put(data / "appearance.json", {"PaletteId": "orbit", "ArtworkId": "orbit", "IconId": "orbit"})
    run.put(data / "reading-layout.json", {"NavigationDock": "top", "InterfaceMotion": True})


# The former UI saved localized confirmations as lastStatus. Keep these literals
# independent of the current UI language, and test before New replaces the record.
OLD_VIDEO_NOTICES = {
    "video-empty": "已新建视频窗口。",
    "old-en": "New video window created.",
    "old-busy": "已新建视频窗口。上一窗口的任务继续在后台跑。",
    "old-busy-en": "New video window created. The previous window's task continues in the background.",
    "old-deleted": "已删除视频窗口。",
    "old-deleted-en": "Video window deleted.",
    "old-cleared": "当前窗口已清空。成片文件仍在输出目录。",
    "old-cleared-en": "The current workspace is cleared. Output files remain in the output folder.",
    "old-idle": "等待开始",
    "old-idle-en": "Waiting to start",
}
CUSTOM_STATUS = "已新建视频窗口。请核对素材路径。"


def _prepare_upgrade(run, root: Path) -> None:
    _prepare(run, root)
    path = root / "local-chat/data/video-sessions.json"
    data = run.get(path)
    empty = next(item for item in data["sessions"] if item["id"] == "video-empty")
    empty["lastStatus"] = OLD_VIDEO_NOTICES["video-empty"]
    for key, text in {**OLD_VIDEO_NOTICES, "external-status": CUSTOM_STATUS}.items():
        if key != empty["id"]:
            data["sessions"].append(dict(empty, id=key, title=key, lastStatus=text))
    run.put(path, data)


def _upgrade_landing(run, client, out: Path, progress: dict | None = None) -> dict:
    """Restore saved windows without issuing New. A fresh window cannot test this."""
    pages, errors, selected = {}, [], []
    if progress is None:
        progress = {}
    # Keep completed picks and the in-flight id if a real menu interaction raises.
    progress.update(selected=selected, errors=errors, pending=None)
    for name in ("chat", "video", "hanhua", "video"):
        client.click(WORKSPACES[name][0])
        label = name if name not in pages else name + "-return"
        if name == "video":
            if client.req("selected", "VideoSessionPicker")["id"] != "video-empty":
                raise AssertionError("upgrade did not restore the active video window")
        frame = _save(run, client, out, "upgrade-" + label)
        errors.extend(_landing_errors(frame, name))
        pages[name] = {"restored": frame}
        if len(pages) == 3:
            errors.extend(_cross_page_errors(run, pages, "wide"))
    for key in [*OLD_VIDEO_NOTICES, "external-status"]:
        progress["pending"] = key
        if key != "video-empty":
            client.select("VideoSessionPicker", key)
        actual = client.req("selected", "VideoSessionPicker")["id"]
        selected.append(actual)
        progress["pending"] = None
        if actual != key:
            errors.append(f"upgrade: wanted {key}, selected {actual}")
        bounds = client.req("rects")["bounds"]
        value = client.req("value", "VideoJobStatus").get("value", "") if "VideoJobStatus" in bounds else ""
        if key == "external-status":
            if value != CUSTOM_STATUS or "VideoTaskStatusSurface" not in bounds:
                errors.append("upgrade: literal external status was hidden or modified")
        elif "VideoTaskStatusSurface" in bounds or value:
            errors.append(f"upgrade: {key} restored an obsolete notification: {value}")
    saved = run.get(client.dir / "local-chat/data/video-sessions.json")
    states = {s["id"]: s.get("lastStatus") for s in saved["sessions"]}
    for key in OLD_VIDEO_NOTICES:
        if key not in states or states[key]:
            errors.append(f"upgrade: {key} lost its record or retained the expired notice on save")
    if states.get("external-status") != CUSTOM_STATUS:
        errors.append("upgrade: lost the user-defined status during save")
    return progress


def _set_dock(client, direction: str) -> None:
    client.click("SettingsButton")
    if "CompactSettingsPagePicker" in client.req("rects")["bounds"]:
        client.popup_select("CompactSettingsPagePicker", "ReadingSettingsSectionItem")
    else:
        client.click("ReadingSettingsSectionItem")
    client.click("NavigationDock" + direction)
    client.click("CloseSettingsButton")


def _save(run, client, out: Path, name: str) -> dict:
    frame = client.req("rects")
    run.put(out / f"{name}.json", frame)
    client.shot(out / f"{name}.png")
    return frame


def _landing_errors(frame: dict, workspace: str) -> list[str]:
    errors = design_parity.home_errors(frame, workspace)
    if workspace == "chat":
        errors.extend(_work_errors(frame, workspace))
    for key in (WORKSPACES[workspace][4], "OpenVideoOutputButton", "OpenHanhuaOutputButton",
                "CloseVideoJobParametersButton", "TranscriptNavigationRail"):
        if key in frame["bounds"]:
            errors.append(f"{workspace}: stale on welcome page {key}")
    return errors


def _work_errors(frame: dict, workspace: str) -> list[str]:
    bounds = frame["bounds"]
    _, _, composer_id, command_id, status_id = WORKSPACES[workspace]
    host = bounds.get("WorkspaceLayoutHost", {})
    wide_workbench = workspace in WORKBENCH_STAGES and host.get("w", 0) >= WIDE_SPLIT_MINIMUM and host.get("h", 0) >= 520
    required = ["WorkspaceLayoutHost", composer_id]
    if workspace == "chat":
        required += ["ChapterTitle", "MoreActionsButton", "SendButton"]
    if workspace != "chat" and not wide_workbench and WORKBENCH_PRIMARY_ACTIONS[workspace] not in bounds:
        required += [command_id]
    if workspace == "chat" and "ChatCommandSurface" in bounds:
        return ["chat: redundant command footer on the empty conversation"]
    errors = [f"{workspace}: missing {identifier}" for identifier in required if identifier not in bounds]
    if errors:
        return errors
    art, title, composer = (bounds.get(key) for key in ("ChapterArtwork", "ChapterTitle", composer_id))
    for name, rect in (("artwork", art), ("title", title), ("composer", composer)):
        if rect and not _contains(host, rect):
            errors.append(f"{workspace}: {name} leaves the workspace")
    if workspace == "chat":
        # These extra checks cover the chat-specific toolbar and draft actions.
        centers = {"title": _center_x(title), "composer": _center_x(composer), "workspace": _center_x(host)}
        if art:
            centers["artwork"] = _center_x(art)
        elif host["w"] > 500 and host["h"] > 480:
            errors.append("chat: missing default artwork")
        if "SessionPicker" in bounds or "ModeToolbar" in bounds:
            errors.append("chat: redundant session bar on the empty conversation")
        if max(centers.values()) - min(centers.values()) > 4:
            errors.append(f"chat: landing column centers diverge {centers}")
        if art and _bottom(art) > title["y"] + 1:
            errors.append("chat: artwork overlaps the title")
        if _bottom(title) > composer["y"] + 1:
            errors.append("chat: title overlaps the composer")
    elif wide_workbench:
        stage_id = WORKBENCH_STAGES[workspace]
        action_id = WORKBENCH_PRIMARY_ACTIONS[workspace]
        if stage_id not in bounds:
            errors.append(f"{workspace}: missing {stage_id} for wide workbench")
        else:
            stage = bounds[stage_id]
            if not _contains(host, stage):
                errors.append(f"{workspace}: work canvas leaves the workspace")
            if _right(stage) > composer["x"] + 1 or _vertical_overlap(stage, composer) < 48:
                errors.append(f"{workspace}: wide workbench is not split left canvas / right settings")
            # The themed art and heading remain evidence inside the left canvas;
            # they are not a third centred input column.
            if (art and not _contains(stage, art)) or (title and not _contains(stage, title)):
                errors.append(f"{workspace}: landing artwork or title escapes the left work canvas")
            if workspace == "video":
                timeline = bounds.get("VideoPreviewTimelineSurface")
                if timeline is None or not _contains(stage, timeline):
                    errors.append("video: preview timeline is missing from the left canvas")
        action = bounds.get(action_id)
        if action is None:
            errors.append(f"{workspace}: missing {action_id} in right settings")
        elif not _contains(composer, action):
            errors.append(f"{workspace}: primary execution leaves right settings")
    elif workspace in WORKBENCH_STAGES:
        # At narrow widths the same workbench may stack.  Do not force the
        # media and settings columns to share a centre point or a desktop row.
        stage = bounds.get(WORKBENCH_STAGES[workspace])
        if stage is not None and _bottom(stage) > composer["y"] + 1:
            errors.append(f"{workspace}: narrow workbench overlaps its canvas and settings")
    if workspace == "video" and wide_workbench and "VideoPreviewCaption" not in bounds:
        errors.append("video: wide workbench is missing frame preview and size information")
    if workspace in WORKBENCH_STAGES and not wide_workbench and bounds.get(
            "VideoLayoutRoot" if workspace=="video" else "HanhuaLayoutRoot", {}).get("h",0)>=470:
        errors.extend(design_parity.compact_work_errors(frame,workspace))
    if status_id in bounds:
        errors.append(f"{workspace}: empty landing still exposes {status_id}")
    for stale in ("OpenVideoOutputButton", "OpenHanhuaOutputButton", "CloseVideoJobParametersButton", "TranscriptQuestionNavigator", "ChatInputResizeReset", "VideoInputResizeReset", "HanhuaInputResizeReset"):
        if stale in bounds:
            errors.append(f"{workspace}: empty landing still exposes {stale}")
    return errors


def self_test() -> dict:
    """Keep no-desktop examples for the selected desktop and narrow layouts."""
    normal = {"width": 1000, "height": 700, "bounds": {
        "WorkspaceLayoutHost": {"x": 0, "y": 0, "w": 1000, "h": 700},
        "HanhuaPrimarySurface": {"x": 24, "y": 50, "w": 590, "h": 500},
        "ChapterArtwork": {"x": 195, "y": 105, "w": 250, "h": 120},
        "ChapterTitle": {"x": 150, "y": 240, "w": 340, "h": 48},
        "HanhuaComposerSurface": {"x": 638, "y": 50, "w": 338, "h": 500},
        "HanhuaComposerStartButton": {"x": 860, "y": 500, "w": 104, "h": 40},
        "HanhuaCommandSurface": {"x": 638, "y": 580, "w": 338, "h": 64},
    }}
    old = {**normal, "bounds": {**normal["bounds"],
        "HanhuaPrimarySurface": {"x": 0, "y": 50, "w": 1000, "h": 250},
        "HanhuaComposerSurface": {"x": 120, "y": 340, "w": 760, "h": 160},
        "HanhuaComposerStartButton": {"x": 764, "y": 448, "w": 104, "h": 40},
    }}
    passing = _work_errors(normal, "hanhua")
    rejected = _work_errors(old, "hanhua")
    if passing or not any("wide workbench is not split" in error for error in rejected):
        raise AssertionError(f"landing continuity self-test failed: normal={passing}, old={rejected}")
    return {"normal": passing, "old": rejected}


def check_pointer_targets(client, frame, ids, label, record):
    """A peer invocation can succeed even when the place the user sees hits the background."""
    failures = []
    samples = record.setdefault("pointerTargets", {}).setdefault(label, [])
    for key in ids:
        rect = frame["bounds"].get(key)
        if not rect:
            failures.append(f"{label}: missing pointer target {key}")
            continue
        x = rect["x"] + rect["w"] / 2
        y = rect["y"] + rect["h"] / 2
        hit = client.req("hit-test-point", key, f"{x:.3f},{y:.3f}")
        native = client.hit(x, y, frame["scale"])
        samples.append(dict(target=key, x=x, y=y, ownsFirst=hit["ownsFirst"],
                            source=hit["hits"][:1], native=native))
        if native != 1 or not hit["ownsFirst"]:  # HTCLIENT, then topmost XAML source or its parent
            failures.append(f"{label}: {key} missed at ({x:.1f},{y:.1f}): "
                            f"native={native}, first={hit['hits'][:1]}")
    body = frame["bounds"].get("ChatComposerBody")
    if "MessageInput" in ids and body and "ChatAttachmentsHost" not in frame["bounds"]:
        # Use the outer body as the reference. Center-only sampling of the
        # TextBox misses blank space that is visually part of the editor.
        x, y = body["x"] + body["w"] * .42, body["y"] + body["h"] * .83
        hit = client.req("hit-test-point", "MessageInput", f"{x:.3f},{y:.3f}")
        samples.append(dict(target="chat-lower-body", x=x, y=y, ownsFirst=hit["ownsFirst"], source=hit["hits"][:1]))
        if not hit["ownsFirst"]:
            failures.append(f"{label}: composer blank area missed the editor at ({x:.1f},{y:.1f})")
    return failures


HOME_CONTROLS = {
    "chat": ("MessageInput", "AttachChatFileButton", "ChatInstructionButton", "ComposerModelButton",
             "ChatInputInfoButton", "ExpandChatInputButton", "MoreActionsButton", "SendButton"),
    "video": ("StudioHomePrompt", "ExpandHomeVideoPrompt", "ImportFirstFrame", "StudioHomeMore", "BeginVideoStudio"),
    "image": ("ImagePrompt", "ImageParameters", "ExpandImagePrompt", "ImageSubmit"),
    "hanhua": ("HomeGameKind", "HomeImageKind", "StudioHomeMore", "BeginHanhuaStudio"),
}


def draft_alignment(before, after, composer):
    """Short input may hide shortcuts. It must leave the title, artwork and card in place."""
    movement = {}
    for key in ("ChapterArtwork", "ChapterTitle", composer):
        old, new = before["bounds"].get(key), after["bounds"].get(key)
        if not old and not new and key != composer:
            continue
        if not old or not new:
            raise AssertionError(f"{key} disappeared or appeared on short input: {old} → {new}")
        movement[key] = {k: round(new[k] - old[k], 3) for k in ("x", "y", "w", "h")}
    return movement


def _new_command_frames(client, frame, visible):
    # TextChanged moves the shared button to another parent. The first
    # rects reply can precede its measure pass. Never retry a missed hit.
    deadline = time.monotonic() + 1
    while True:
        yield frame
        if ("NewSessionButton" in frame["bounds"]) == visible or time.monotonic() >= deadline:
            return
        time.sleep(.04)
        frame = client.req("rects")


def _new_landing(run, client, out: Path, label: str, workspace: str, wait_for_settle: bool) -> dict:
    mode_id, picker, _, _, _ = WORKSPACES[workspace]
    client.click(mode_id)
    # New image reuses a blank draft. Give the outgoing one real work first.
    if workspace == "image":
        client.set_value("ImagePrompt", "保留草稿 " + label)
    prior = client.req("selected", picker).get("id")
    client.click("NewSessionButton")
    selected = client.req("selected", picker)
    errors = []
    if not selected.get("id") or selected.get("id") == prior:
        errors.append(f"{workspace}: NewSessionButton did not create a fresh session")
    if wait_for_settle:
        time.sleep(3.05)
    frame = _save(run, client, out, f"{label}-{workspace}-new")
    errors.extend(_landing_errors(frame, workspace))
    # A page switch is the delayed-callback regression path.  Return through a
    # different workspace before reading the original empty state again.
    alternate = "video" if workspace != "video" else "chat"
    client.click(WORKSPACES[alternate][0])
    client.click(mode_id)
    restored = _save(run, client, out, f"{label}-{workspace}-return")
    errors.extend(_landing_errors(restored, workspace))
    result = {"selected": selected, "frame": frame, "restored": restored, "errors": errors}
    # Every size must expose the editor (or game type) and main action after switching back.
    controls = HOME_CONTROLS[workspace]
    if workspace == "hanhua" and "HomeFolderPicker" in restored["bounds"]:
        errors.append(f"{label}: duplicate source chooser")
    if workspace == "video" and "ExpandHomeVideoPrompt" not in restored["bounds"]:
        errors.append(f"{label}: missing expand action")
    target_frame = restored
    if workspace == "image":
        # A disabled WinUI button passes pointer hits to its background. Record
        # the empty home first, then exercise the same action with a real draft.
        if client.info("ImageSubmit")["enabled"]:
            errors.append(f"{label}: image submit enabled without a prompt")
        client.set_value("ImagePrompt", "生图按钮验证")
        if not client.info("ImageSubmit")["enabled"]:
            errors.append(f"{label}: image submit disabled with a prompt")
        target_frame = client.req("rects")
    errors.extend(check_pointer_targets(client, target_frame, (controls[0], controls[-1]),
                                        f"{label}-{workspace}-return", result))
    if workspace != "hanhua":
        # Keep the original empty/home and hit tests. The high-level click
        # helper can open More, so observe the actual draft before invoking New.
        if workspace != "image":
            client.set_value(controls[0], "保留未发的草稿")
            target_frame = client.req("rects")
        samples = result["draftMeasurements"] = []
        for target_frame in _new_command_frames(client, target_frame, True):
            offsets = draft_alignment(restored, target_frame, design_parity.CARDS[workspace])
            card = target_frame["bounds"][design_parity.CARDS[workspace]]
            button = target_frame["bounds"].get("NewSessionButton")
            samples.append(dict(button=button, card=card, offsets=offsets))
            if (button and label.startswith(("top-", "bottom-"))
                    and abs(button["x"] + button["w"] - card["x"] - card["w"]) > 2):
                errors.append(f"{label}-{workspace}: New must align to the right edge of the input card")
            for key, movement in offsets.items():
                if any(abs(delta) > 2 for delta in movement.values()):
                    errors.append(f"{label}-{workspace}: {key} moved while entering the draft: {movement}")
        result["draftAlignment"] = samples[0]["offsets"]
        command = result["draftCommand"] = client.req("new-command")
        if not command["present"] or not command["IsEnabled"] or not command["name"] or not command["hasDraft"]:
            errors.append(f"{label}-{workspace}: draft has no visible, enabled New command: {command}")
        errors.extend(check_pointer_targets(client, target_frame, ("NewSessionButton",),
                                            f"{label}-{workspace}-draft", result))
        client.set_value(controls[0], "")
        in_rail = label.startswith(("left-", "right-"))
        cleared = result["clearedNewVisibility"] = [
            "NewSessionButton" in sample["bounds"]
            for sample in _new_command_frames(client, client.req("rects"), in_rail)]
        if cleared[-1] != in_rail:
            errors.append(f"{label}-{workspace}: duplicate or missing New after clearing a draft")
    return result


def _cross_page_errors(run, pages: dict[str, dict], size_name: str) -> list[str]:
    """Compare the same landing state after actual page transitions."""
    errors = []
    # Keep the welcome area aligned independently of the working views.
    errors.extend(design_parity.compare_homes({name: page["restored"] for name,page in pages.items()}))
    baseline = next(iter(pages.values()))["restored"]["bounds"]
    for workspace, result in pages.items():
        bounds = result["restored"]["bounds"]
        for key in ("WorkspaceRail", "WorkspaceLayoutHost", "ChatModeItem", "VideoModeItem", "HanhuaModeItem", "ImageDockButton"):
            actual, expected = bounds.get(key), baseline.get(key)
            if not actual or not expected:
                errors.append(f"{workspace}: missing shared {key}")
            elif any(abs(actual[attr] - expected[attr]) > 2 for attr in ("x", "y", "w", "h")):
                errors.append(f"{workspace}: common shell moved on switch {key}: {expected} -> {actual}")
        command = design_parity.ACTIONS[workspace]
        action, host = bounds.get(command), bounds.get("WorkspaceLayoutHost")
        if not action or not host or not _contains(host, action):
            errors.append(f"{workspace}: missing or clipped primary action {command}")
    return errors


def _confirmation_control(client) -> dict:
    """The deleted session belongs to the isolated fixture, never a daily profile."""
    client.click("ChatModeItem")
    client.click("NewSessionButton")
    temporary = client.req("selected", "SessionPicker")["id"]
    client.click("DeleteSessionButton")
    assert client.req("dialog-choice", "cancel")["result"] == "None"
    time.sleep(.28)
    assert client.req("selected", "SessionPicker")["id"] == temporary
    client.click("DeleteSessionButton")
    assert client.req("dialog-choice", "primary")["result"] == "Primary"
    time.sleep(.36)
    current = client.req("selected", "SessionPicker")["id"]
    shown = client.req("value", "ChatWorkspaceStatus").get("value", "")
    time.sleep(3.05)
    expired = "ChatTaskStatusSurface" not in client.req("rects")["bounds"]
    # Moving the conversation must preserve its identity until the user restores it.
    path = client.dir / "local-chat/data/sessions.json"

    def saved_state():
        saved = json.loads(path.read_text(encoding="utf-8-sig"))
        shelf = [{k.lower(): v for k, v in item.items()} for item in saved.get("shelved") or []]
        return (sum(s["id"] == temporary for s in saved["sessions"]),
                [item["deleted"] for item in shelf if item["session"]["id"] == temporary],
                saved["activeId"] == temporary)

    moved = saved_state() == (0, [True], False)
    restored = False
    if moved:
        client.click("SearchDockButton")
        client.click("HistoryManagerButton")
        client.select("HistoryManagerSelection", temporary)
        detail = client.req("value", "HistoryManagerDetail")["value"]
        assert temporary in detail and "回收站" in detail, detail
        assert client.req("dialog-choice", "primary")["result"] == "Primary"
        restored = (client.req("selected", "SessionPicker")["id"] == temporary
                    and saved_state() == (1, [], True))
    return {"deleted": current != temporary, "shown": shown, "expired": expired,
            "movedToTrash": moved, "restoredById": restored}


def _prompt_control(client) -> dict:
    """Exercise inline rejection without submitting any text to a service."""
    client.click("VideoModeItem")
    client.click("NewSessionButton")
    client.click("BeginVideoStudio")
    if client.req("value", "VideoPromptInput")["value"]:
        raise AssertionError("expected an empty draft before validation")
    client.click("StartVideoButton")
    until = time.monotonic() + 3
    while time.monotonic() < until:
        bounds = client.req("rects")["bounds"]
        if "VideoTaskStatusSurface" in bounds and "VideoJobStatus" in bounds:
            break
        time.sleep(.08)
    visible = "VideoJobStatus" in bounds and "输入" in client.req("value", "VideoJobStatus")["value"]
    client.set_value("VideoPromptInput", "雨天")
    cleared = "VideoTaskStatusSurface" not in client.req("rects")["bounds"]
    return {"visible": visible, "cleared": cleared}


def _error_control(client) -> dict:
    """Confirm that an actual historic failure may still display task feedback."""
    client.click("VideoModeItem")
    client.select("VideoSessionPicker", "video-history")
    bounds = client.req("rects")["bounds"]
    status = client.req("value", "VideoJobStatus").get("value") if "VideoJobStatus" in bounds else ""
    details = client.req("contains", "私有验收用的已知失败状态").get("contains", False)
    return {
        "selected": client.req("selected", "VideoSessionPicker"),
        "statusPresent": "VideoTaskStatusSurface" in bounds,
        "errorDetailsPresent": "VideoErrorDetailsButton" in bounds,
        "statusText": status,
        "detailsTextPresent": details,
    }


def check(run, operations, exe: Path, out: Path, desktop) -> dict:
    """Run the landing transition suite on an already-created private desktop."""
    out.mkdir(parents=True, exist_ok=True)
    receipt = {"status": "RUNNING", "sha256": run.sha(exe), "errors": [], "dockStates": [], "errorControl": None,
               "selfTest": self_test()}
    with tempfile.TemporaryDirectory(prefix="localai-landing-", ignore_cleanup_errors=True) as temporary:
        client = run.Client(exe, Path(temporary), False, True, desktop=desktop)
        try:
            client.start(configure=lambda root: _prepare_upgrade(run, root))
            operations.wait_for_workspace(client)
            client.resize(1720, 1026, allow_offscreen=True)
            receipt["upgrade"] = {}
            _upgrade_landing(run, client, out, receipt["upgrade"])
            receipt["errors"].extend(receipt["upgrade"]["errors"])
            for direction in DOCKS:
                _set_dock(client, direction)
                dock_record = {"direction": direction, "sizes": []}
                for size_name, width, height in SIZES:
                    client.resize(width, height, allow_offscreen=True)
                    state = {"name": size_name, "workspaces": {}}
                    for workspace in WORKSPACES:
                        state["workspaces"][workspace] = _new_landing(
                            run, client, out, f"{direction.lower()}-{size_name}", workspace,
                            wait_for_settle=direction == "Top" and size_name == "wide")
                        receipt["errors"].extend(state["workspaces"][workspace]["errors"])
                    state["crossPageErrors"] = _cross_page_errors(run, state["workspaces"], size_name)
                    receipt["errors"].extend(state["crossPageErrors"])
                    dock_record["sizes"].append(state)
                receipt["dockStates"].append(dock_record)
            receipt["confirmation"] = _confirmation_control(client)
            feedback = receipt["confirmation"]
            if not (feedback["deleted"] and feedback["expired"] and feedback["movedToTrash"]
                    and feedback["restoredById"] and "回收站" in feedback["shown"] and "恢复" in feedback["shown"]):
                receipt["errors"].append(f"deletion confirmation failed to show then expire: {feedback}")
            receipt["promptControl"] = _prompt_control(client)
            if not all(receipt["promptControl"].values()):
                receipt["errors"].append(f"empty video prompt validation failed: {receipt['promptControl']}")
            receipt["errorControl"] = _error_control(client)
            error_control = receipt["errorControl"]
            if not error_control["statusPresent"] or not error_control["errorDetailsPresent"]:
                receipt["errors"].append("historic video error lost its status surface or detail action")
            if "失败" not in error_control["statusText"] or not error_control["detailsTextPresent"]:
                receipt["errors"].append(f"historic video error lost its error text: {error_control}")
            client.ensure_running()
            if receipt["sha256"] != run.sha(exe):
                receipt["errors"].append("executable changed during landing checks")
        except Exception as exc:
            receipt["errors"].append(f"fatal: {type(exc).__name__}: {exc}")
            receipt["traceback"] = traceback.format_exc()
            try:
                _save(run, client, out, "landing-error")
                if receipt.get("upgrade", {}).get("pending"):
                    receipt["afterFailure"] = {
                        "selected": client.req("selected", "VideoSessionPicker")["id"],
                        "popups": [p["childType"] for p in client.req("open-tooltips")["popups"] if p["isOpen"]],
                    }
            except Exception:
                pass
        finally:
            client.stop()
    if not receipt["errors"]:
        import video_entry
        try:
            receipt["videoEntry"] = video_entry.check(exe, out / "video-entry", desktop)
            receipt["errors"].extend(receipt["videoEntry"]["errors"])
        except Exception as exc:
            receipt["errors"].append(f"Video entry: {type(exc).__name__}: {exc}")
    receipt["status"] = "PASS" if not receipt["errors"] else "FAIL"
    run.put(out / "receipt.json", receipt)
    return receipt
