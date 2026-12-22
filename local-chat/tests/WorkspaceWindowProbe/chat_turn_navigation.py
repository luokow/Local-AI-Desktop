"""Background semantic checks for transcript navigation.

The default route owns a private non-input desktop and uses the StartupHook's
UIA routes.  It never switches desktops, foregrounds a window, moves the
cursor, or sends input.  The physical pointer experiment is separately gated
for a dedicated test workstation or VM.
"""
import argparse
import time
from pathlib import Path

import win32api
import win32con as con
import win32gui

import chat_pointer_actions as pointer
import run
from interaction_checks import require_prompt
import tempfile
import traceback
import win32service as svc


QUESTIONS = [f"第 {i} 问，应该如何处理？" for i in range(1, 13)]
QUESTIONS[3] = QUESTIONS[8] = "同样的问题，分别在哪一轮？"


def prepare(root, theme_id="pine", language="zh-CN"):
    transcript = [{"label": "系统", "text": "对话开头的提示。"}]
    history = []
    for i, question in enumerate(QUESTIONS):
        answer = "\n".join(f"第 {i + 1} 个回复的第 {j + 1} 行。" for j in range([1, 5, 26][i % 3]))
        transcript.extend([{"label": "你", "text": question}, {"label": "Qwen", "text": answer}])
        history.extend([{"role": "user", "content": question}, {"role": "assistant", "content": answer}])
    run.put(root / "local-chat/data/sessions.json", {"version": 1, "activeId": "turns", "sessions": [
        {"id": "turns", "title": "长短混合", "transcript": transcript, "history": history},
        {"id": "other", "title": "另一个会话", "transcript": [{"label": "你", "text": "单独一问"}],
         "history": [{"role": "user", "content": "单独一问"}]}]})
    run.put(root / "local-chat/data/appearance.json", {
        "PaletteId": theme_id, "ArtworkId": theme_id, "IconId": theme_id,
    })
    (root / "local-chat/data/ui-language.txt").write_text(language, encoding="utf-8")


def point(client, scale, x, y):
    return win32gui.ClientToScreen(client.hwnd, (round(x * scale), round(y * scale)))


def mouse_button(guard, flag):
    guard.check("mouse button", win32api.GetCursorPos())
    win32api.mouse_event(flag, 0, 0, 0, 0)


def fraction(layout):
    return layout["offset"] / layout["maximum"]


def current_prompt_marker(client):
    """Return the marked prompt while retaining all statuses for the receipt."""
    controls = []
    for ordinal in range(1, len(QUESTIONS) + 1):
        info = client.info("TranscriptQuestionJump_" + str(ordinal))
        mark = info.get("navigatorMark") or {}
        controls.append({"ordinal": ordinal, "itemStatus": info.get("itemStatus"),
                         "accessibleName": info.get("accessibleName"),
                         "inkWidth": mark.get("renderedWidth"),
                         "inkScaleX": mark.get("scaleX"),
                         "inkBaseWidth": mark.get("width")})
    marked = [control for control in controls
              if control["itemStatus"] in ("当前提问", "Current prompt")]
    assert len(marked) == 1, controls
    return marked[0]["ordinal"], controls


def assert_current_prompt(client, expected):
    actual, controls = current_prompt_marker(client)
    assert actual == expected, (expected, actual, controls)
    return {"ordinal": actual, "controls": controls}


def wait_for_workspace(client):
    deadline = time.monotonic() + 12
    while time.monotonic() < deadline:
        if client.req("workspace-ready")["loaded"]:
            return
        time.sleep(.15)
    raise AssertionError("The workspace did not finish initializing")


def assert_ink_width(control, expected, *, allowed=()):
    actual = control["inkWidth"]
    options = (expected, *allowed)
    assert actual is not None and any(abs(actual - value) < .3 for value in options), (control, options)


def focus_marker_profile(client, output, theme_id):
    """Focus a real marker and inspect its Scale-backed ink, then release focus."""
    target = "TranscriptQuestionJump_9"
    client.focus(target)
    time.sleep(.30)
    current, focused = current_prompt_marker(client)
    assert current == len(QUESTIONS), focused
    by_ordinal = {item["ordinal"]: item for item in focused}
    assert_ink_width(by_ordinal[9], 26)
    for ordinal, expected in ((8, 20), (10, 20), (7, 14), (11, 14)):
        assert_ink_width(by_ordinal[ordinal], expected)
    # The latest prompt is also current. Current state may preserve its 14 DIP
    # minimum even though it is the third neighboring marker.
    assert_ink_width(by_ordinal[6], 10)
    assert_ink_width(by_ordinal[12], 10, allowed=(14,))
    assert_ink_width(by_ordinal[1], 6)
    popups = client.req("open-tooltips")["popups"]
    preview = [popup for popup in popups if popup.get("isOpen") and QUESTIONS[8] in
               (str(popup.get("tooltipContent")) + str(popup.get("text")))]
    assert preview, {"focused": focused, "openTooltips": popups}
    client.shot(output / f"conversation-navigation-focus-{theme_id}.png")
    client.focus("MessageInput")
    time.sleep(.22)
    _, restored = current_prompt_marker(client)
    restored_by_ordinal = {item["ordinal"]: item for item in restored}
    for ordinal in (6, 7, 8, 9, 10, 11):
        assert_ink_width(restored_by_ordinal[ordinal], 6)
    assert_ink_width(restored_by_ordinal[12], 14)
    return {"focused": focused, "previewPopups": popups, "restored": restored}


def visible_row_reading(layout):
    viewport = layout["viewport"]
    top = viewport["y"]
    bottom = top + viewport["h"]
    rows = [row for row in layout["rows"]
            if row["bounds"]["y"] + row["bounds"]["h"] > top + 1
            and row["bounds"]["y"] < bottom]
    assert rows, layout
    first = min(rows, key=lambda row: row["bounds"]["y"])
    prompt_item_indexes = layout["promptItemIndexes"]
    assert prompt_item_indexes, layout
    preceding = [index for index, prompt_index in enumerate(prompt_item_indexes, start=1)
                 if prompt_index <= first["index"]]
    ordinal = preceding[-1] if preceding else 1
    return {"firstVisibleRow": first["index"], "firstVisibleLabel": first.get("label"),
            "firstVisibleCanEdit": first.get("canEdit"), "currentPrompt": ordinal,
            "promptItemIndexes": prompt_item_indexes,
            "visibleRows": [row["index"] for row in rows]}


def settle_at_latest(client):
    """Materialize long rows, then use the product's latest action if needed."""
    for attempt in range(1, 6):
        client.req("scroll-transcript-bottom")
        time.sleep(.12)
        state = client.req("transcript-scroll-state")
        if state["maximum"] - state["offset"] <= .5:
            return {"attempts": attempt, "route": "scroll-viewer", **state}
        latest = client.info("GoToLatestTranscriptButton")
        if latest.get("enabled"):
            client.click("GoToLatestTranscriptButton")
        else:
            # Extent can grow while the last variable-height row is realized.
            # Let that layout complete before the next absolute bottom request.
            time.sleep(.12)
    state = client.req("transcript-scroll-state")
    assert state["maximum"] - state["offset"] <= .5, state
    return {"attempts": 5, "route": "scroll-viewer", **state}


def background_navigation(client, report, output, theme_id, language):
    """Check navigation controls and offsets without claiming pointer evidence."""
    report["latestSettlement"] = settle_at_latest(client)
    names = {target: client.info(target)["accessibleName"] for target in (
        "TranscriptQuestionNavigator", "TranscriptGoToConversationStart", "GoToLatestTranscriptButton")}
    report["language"] = language
    report["accessibleNames"] = names
    expected = {
        "zh-CN": ("按提问浏览当前对话", "回到当前对话开头", "回到最新消息"),
        "en-US": ("Browse prompts in this chat", "Go to conversation start", "Go to latest message"),
    }
    assert tuple(names.values()) == expected[language], (language, names)
    bounds = client.req("rects")["bounds"]
    transcript, composer, rail = (bounds[key] for key in
                                  ("TranscriptList", "ChatComposerSurface", "TranscriptQuestionNavigator"))
    bar = client.req("transcript-native-layout")["bar"]
    outset = transcript["x"] + transcript["w"] - composer["x"] - composer["w"]
    gap = bar["x"] - rail["x"] - rail["w"]
    reset = bounds["ChatInputResizeReset"]
    alignment = (rail["x"] + rail["w"] / 2) - (reset["x"] + reset["w"] / 2)
    assert abs(alignment) < 1 and gap >= 0 and abs(outset - 12) < 1, (alignment, gap, outset)
    report["rightEdgeLayout"] = {"transcriptOutset": outset, "gapBeforeScrollbar": gap,
                                 "distanceFromResetCenter": alignment}
    report["currentPromptAtLatest"] = assert_current_prompt(client, len(QUESTIONS))
    report["focusProfile"] = focus_marker_profile(client, output, theme_id)
    report["questionControls"] = []
    for ordinal in (4, 9):
        target = "TranscriptQuestionJump_" + str(ordinal)
        info = client.info(target)
        assert QUESTIONS[ordinal - 1] in (info.get("tooltip") or ""), info
        assert QUESTIONS[ordinal - 1] in (info.get("accessibleName") or ""), info
        client.click(target)
        if ordinal == 4:
            client.shot(output / f"conversation-navigation-{theme_id}.png")
        time.sleep(.15)
        layout = client.req("transcript-native-layout")
        index = 1 + (ordinal - 1) * 2
        row = next(r for r in layout["rows"] if r["index"] == index)
        relative = row["bounds"]["y"] - layout["viewport"]["y"]
        assert abs(relative) < 24, (ordinal, relative, layout)
        report["questionControls"].append({"ordinal": ordinal, "relativeY": relative,
                                           "tooltip": info.get("tooltip"),
                                           "currentPrompt": assert_current_prompt(client, ordinal)})
    for target, expected in (("TranscriptGoToConversationStart", 0),
                             ("GoToLatestTranscriptButton", 1)):
        info = client.info(target)
        assert info["accessibleName"] and info["tooltip"], info
        client.click(target)
        time.sleep(.15)
        actual = fraction(client.req("transcript-native-layout"))
        assert abs(expected - actual) < .01, (target, actual)
        prompt = 1 if expected == 0 else len(QUESTIONS)
        report[target] = {"fraction": actual, "tooltip": info["tooltip"],
                          "currentPrompt": assert_current_prompt(client, prompt)}
    # An unloaded ListView can still report the last long session's scroll extent.
    client.click("NewSessionButton")
    for phase in ("new", "settled"):
        bounds = client.req("rects")["bounds"]
        assert "ChatEmptyState" in bounds and "MessageInput" in bounds
        leaked = {"TranscriptQuestionNavigator", "GoToLatestTranscriptButton", "TranscriptGoToConversationStart",
                  "ChatTaskStatusSurface", "ChatInputResizeReset"} & bounds.keys()
        assert not leaked, (phase, leaked)
        if phase == "new":
            client.shot(output / f"home-after-scroll-{theme_id}.png")
    report["emptyAfterLongChat"] = True
    client.select("SessionPicker", "other")
    assert "TranscriptQuestionJump_9" not in client.req("rects")["bounds"]
    report["singlePromptSessionHasNoNavigator"] = True


def background_scrollbar(client, report):
    """Use the ScrollViewer/UIA offset route, distinct from a physical drag."""
    samples = []
    for requested in (.16, .40, .68, .87, .94, 1., .85, .62, .34):
        measured = client.req("transcript-scroll-state")
        # ChangeView takes an absolute DIP offset. Materializing a tall reply
        # can change the extent. Re-read it before asking for the same location.
        for attempt in range(1, 6):
            measured = client.req("scroll-transcript-offset", value=str(measured["maximum"] * requested))
            actual = fraction(measured)
            if abs(actual - requested) <= .02:
                break
        assert abs(actual - requested) <= .02, (requested, actual, measured)
        time.sleep(.12)
        layout = client.req("transcript-native-layout")
        reading = visible_row_reading(layout)
        ordinal, controls = current_prompt_marker(client)
        assert ordinal == reading["currentPrompt"], (ordinal, reading, layout)
        if actual >= .99:
            assert ordinal == len(QUESTIONS), (ordinal, reading, layout)
        samples.append({"requested": requested, "actual": actual, "attempts": attempt,
                        "currentPrompt": ordinal, "promptStatuses": controls,
                        "reading": reading})
    report["programmaticScrollPositions"] = samples


def check_background(executable, output):
    output.mkdir(parents=True, exist_ok=True)
    report = {"status": "FAIL", "sha256": run.sha(executable),
              "verificationMode": "background-ui-automation",
              "physicalPointerVerified": False}
    report["themes"] = {}
    desktop_name = "LocalAITurnNavigation" + run.uuid.uuid4().hex[:8]
    desktop = (desktop_name, svc.CreateDesktop(desktop_name, 0, con.MAXIMUM_ALLOWED, None))
    try:
        for theme_id, language in (("pine", "zh-CN"), ("orbit", "en-US")):
            with tempfile.TemporaryDirectory(prefix="localai-turn-navigation-", ignore_cleanup_errors=True) as temp:
                client = run.Client(executable, Path(temp), False, desktop=desktop)
                try:
                    client.start(configure=lambda root: prepare(root, theme_id, language))
                    client.resize(760, 680)
                    wait_for_workspace(client)
                    theme_report = report["themes"][theme_id] = {}
                    background_navigation(client, theme_report, output, theme_id, language)
                    client.select("SessionPicker", "turns")
                    background_scrollbar(client, theme_report)
                finally:
                    client.stop()
        report["status"] = "PASS"
    except Exception as error:
        report["error"] = str(error)
        report["trace"] = traceback.format_exc()
        raise
    finally:
        desktop[1].CloseDesktop()
        run.put(output / "receipt.json", report)


def drag(client, guard, report, output):
    scale = client.req("rects")["scale"]
    client.req("scroll-transcript-top")
    time.sleep(.2)
    layout = client.req("transcript-native-layout")
    parts = {p["name"]: p["bounds"] for p in layout["parts"]}
    thumb = parts["VerticalThumb"]
    x = thumb["x"] + thumb["w"] / 2
    start = thumb["y"] + thumb["h"] / 2
    travel = parts["VerticalSmallIncrease"]["y"] - thumb["h"] / 2 - start
    assert travel > 80, (travel, layout)
    guard.move("acquire scrollbar thumb", point(client, scale, x, start))
    mouse_button(guard, con.MOUSEEVENTF_LEFTDOWN)
    samples = []
    try:
        for requested in [.16, .40, .68, .87, .94, 1., .85, .62, .34]:
            guard.move(f"drag to {requested}", point(client, scale, x, start + travel * requested))
            measured = client.req("transcript-native-layout")
            samples.append({"requested": requested, "actual": round(fraction(measured), 4),
                            "offset": measured["offset"], "maximum": measured["maximum"],
                            "viewportHeight": measured["viewport"]["h"], "drag": measured["dragState"]})
    finally:
        mouse_button(guard, con.MOUSEEVENTF_LEFTUP)
    report["drag"] = samples
    assert all(abs(s["actual"] - s["requested"]) <= .07 for s in samples), samples
    assert samples[3]["actual"] < samples[4]["actual"] < .985, samples
    assert samples[5]["actual"] >= .985, samples


def jumps(client, guard, report, output):
    scale = client.req("rects")["scale"]
    report["jumps"] = []
    for ordinal in (4, 9):
        target = "TranscriptQuestionJump_" + str(ordinal)
        rect = client.req("rects")["bounds"][target]
        guard.move("hover question", pointer.rect_center_screen(client, rect, scale))
        deadline = time.monotonic() + 2
        while time.monotonic() < deadline:
            opened = client.req("open-tooltips")["popups"]
            if any(p["isOpen"] and QUESTIONS[ordinal - 1] in
                   (str(p.get("tooltipContent")) + str(p.get("text"))) for p in opened):
                break
            time.sleep(.08)
        else:
            raise AssertionError(("question preview", ordinal, opened))
        mouse_button(guard, con.MOUSEEVENTF_LEFTDOWN)
        mouse_button(guard, con.MOUSEEVENTF_LEFTUP)
        time.sleep(.35)
        layout = client.req("transcript-native-layout")
        index = 1 + (ordinal - 1) * 2
        row = next(r for r in layout["rows"] if r["index"] == index)
        relative = row["bounds"]["y"] - layout["viewport"]["y"]
        report["jumps"].append({"ordinal": ordinal, "index": index, "y": relative,
                                "offset": layout["offset"], "openPopup": opened})
        assert abs(relative) < 24, (ordinal, relative, layout)
    assert report["jumps"][0]["offset"] < report["jumps"][1]["offset"]
    for target, expected in (("TranscriptGoToConversationStart", 0), ("GoToLatestTranscriptButton", 1)):
        client.click(target)
        time.sleep(.4)
        actual = fraction(client.req("transcript-native-layout"))
        assert abs(expected - actual) < .01, (target, actual)
        report[target] = actual
    client.select("SessionPicker", "other")
    assert "TranscriptQuestionJump_9" not in client.req("rects")["bounds"]
    report["switchedSession"] = True


def scrub(client, guard, report, output):
    """Verify continuous rail scrubbing on a dedicated physical-pointer machine."""
    identity = client.req("foreground-test-window")
    assert identity["hwnd"] == client.hwnd and identity["visible"], identity
    rects = client.req("rects")
    scale, bounds = rects["scale"], rects["bounds"]
    scroller = bounds.get("TranscriptQuestionScroller")
    assert scroller and scroller["h"] > 0, bounds
    visible = []
    for ordinal in range(1, len(QUESTIONS) + 1):
        rect = bounds.get("TranscriptQuestionJump_" + str(ordinal))
        if (rect and rect["w"] > 0 and rect["h"] > 0
                and rect["y"] >= scroller["y"]
                and rect["y"] + rect["h"] <= scroller["y"] + scroller["h"]):
            visible.append((ordinal, rect))
    visible.sort(key=lambda item: item[1]["y"])
    assert len(visible) >= 5, visible
    report["scrubWindow"] = identity
    for ordinal, rect in (visible[0], visible[len(visible) // 2], visible[-1]):
        guard.check(f"verify window under prompt {ordinal}", pointer.rect_center_screen(client, rect, scale))

    # Keep all targets in the presently visible rail. A sweep visits every
    # marker between these pivots, so changes cannot be hidden by endpoint-only
    # sampling.
    first_index = 1
    second_index = len(visible) - 2
    third_index = (first_index + second_index) // 2
    first = visible[first_index]
    second = visible[second_index]
    third = visible[third_index]
    assert len({first[0], second[0], third[0]}) == 3, visible

    guard.move("preview first scrub marker", pointer.rect_center_screen(client, first[1], scale))
    before_preview = client.req("transcript-native-layout")
    deadline = time.monotonic() + 2
    while time.monotonic() < deadline:
        opened = client.req("open-tooltips")["popups"]
        if any(p["isOpen"] and QUESTIONS[first[0] - 1] in
               (str(p.get("tooltipContent")) + str(p.get("text"))) for p in opened):
            break
        time.sleep(.08)
    else:
        raise AssertionError(("scrub preview", first[0], opened))
    after_preview = client.req("transcript-native-layout")
    assert abs(after_preview["offset"] - before_preview["offset"]) <= .5, (
        before_preview, after_preview, opened)

    scrub_report = {
        "markers": {"first": first[0], "second": second[0], "third": third[0]},
        "preview": {"beforeOffset": before_preview["offset"], "afterOffset": after_preview["offset"],
                    "openPopup": opened},
        "samples": [],
    }
    # Attach the mutable receipt before the first assertion. A physical-path
    # failure then retains the last observed prompt, marker widths, and timing.
    report["scrub"] = scrub_report

    def observe(stage, target, origin_at, *, full_widths, released=False):
        layout = client.req("transcript-native-layout")
        reading = visible_row_reading(layout)
        target_info = client.info("TranscriptQuestionJump_" + str(target))
        target_mark = target_info.get("navigatorMark") or {}
        target_item_index = layout["promptItemIndexes"][target - 1]
        target_row = next((row for row in layout["rows"]
                           if row["index"] == target_item_index), None)
        target_relative_y = (target_row["bounds"]["y"] - layout["viewport"]["y"]
                             if target_row is not None else None)
        observed = {
            "stage": stage,
            "target": target,
            "afterMoveMs": round((time.monotonic() - origin_at) * 1000),
            "offset": layout["offset"],
            "maximum": layout["maximum"],
            "reading": reading,
            "targetItemStatus": target_info.get("itemStatus"),
            "targetInkWidth": target_mark.get("renderedWidth"),
            "targetItemIndex": target_item_index,
            "targetRelativeY": target_relative_y,
        }
        if full_widths:
            prompt, controls = current_prompt_marker(client)
            observed["currentPrompt"] = prompt
            observed["widestInkWidth"] = max(control["inkWidth"] or 0 for control in controls)
            observed["controls"] = controls
        scrub_report["samples"].append(observed)
        require_prompt(stage, target, reading["currentPrompt"])
        assert observed["targetItemStatus"] in ("当前提问", "Current prompt"), observed
        if released:
            # The pointer can still hover the released mark (26 DIP), while the
            # reading state alone keeps it at 14 DIP. Both are valid, provided
            # that the real question row and current-marker semantics agree.
            assert_ink_width({"inkWidth": observed["targetInkWidth"]}, 26, allowed=(14,))
            assert target_relative_y is not None and abs(target_relative_y) < 24, observed
        else:
            assert_ink_width({"inkWidth": observed["targetInkWidth"]}, 26)
        if full_widths and not released:
            assert observed["currentPrompt"] == target, observed
            assert abs((observed["targetInkWidth"] or 0) - observed["widestInkWidth"]) < .3, observed
        return observed

    ordinal_to_rect = dict(visible)

    def guarded_fast_move(stage, screen_point):
        # Unlike PointerGuard.move this retains the same ownership check but
        # deliberately skips its 120ms settlement delay for the rapid path.
        # SetCursorPos moved the system cursor but did not consistently deliver
        # WinUI's captured pointer stream. SendInput uses the same physical route
        # as the slow-path guard while retaining the rapid sweep cadence.
        guard.check(stage + " destination", screen_point)
        sent = pointer.send_absolute_pointer_move(screen_point)
        guard.expected_cursor = screen_point
        guard.check(stage + " after SendInput", screen_point)
        return sent

    def fast_sweep(stage, start_ordinal, end_ordinal, duration=.024):
        start_point = pointer.rect_center_screen(client, ordinal_to_rect[start_ordinal], scale)
        end_point = pointer.rect_center_screen(client, ordinal_to_rect[end_ordinal], scale)
        ticks = max(2, round(duration / .009))
        started = time.monotonic()
        for tick in range(1, ticks + 1):
            deadline = started + tick * duration / ticks
            time.sleep(max(0, deadline - time.monotonic()))
            proportion = tick / ticks
            point = (round(start_point[0] + (end_point[0] - start_point[0]) * proportion),
                     round(start_point[1] + (end_point[1] - start_point[1]) * proportion))
            guarded_fast_move(f"{stage} {tick}/{ticks}", point)
        return time.monotonic()

    def slow_move_and_observe(stage, ordinal):
        moved_at = time.monotonic()
        guard.move(stage, pointer.rect_center_screen(client, ordinal_to_rect[ordinal], scale))
        return observe(stage, ordinal, moved_at, full_widths=True)

    def sample_after_release(stage, target, released_at, delay, *, full_widths):
        deadline = released_at + delay
        time.sleep(max(0, deadline - time.monotonic()))
        return observe(stage, target, released_at, full_widths=full_widths, released=True)

    down = [ordinal for ordinal, _ in visible[first_index:second_index + 1]]
    back = list(reversed(down[third_index - first_index:]))
    assert len(down) >= 3 and len(back) >= 2, (down, back)

    # The rapid reversal has no IPC or full marker reads while held. The final
    # reverse move is immediately followed by LEFTUP, before measurements begin.
    guard.move("acquire rapid scrub", pointer.rect_center_screen(client, first[1], scale))
    mouse_button(guard, con.MOUSEEVENTF_LEFTDOWN)
    try:
        current = first[0]
        for ordinal in down[1:]:
            fast_sweep("rapid down", current, ordinal)
            current = ordinal
        for ordinal in back[1:]:
            fast_sweep("rapid back", current, ordinal)
            current = ordinal
    finally:
        mouse_button(guard, con.MOUSEEVENTF_LEFTUP)
    released_at = time.monotonic()
    sample_after_release("rapid release", third[0], released_at, 0, full_widths=False)
    sample_after_release("rapid release +250ms", third[0], released_at, .25, full_widths=False)
    sample_after_release("rapid release +900ms", third[0], released_at, .9, full_widths=True)

    # Repeat from a different pivot and deliberately hold still before release.
    slow_path = [ordinal for ordinal, _ in visible[third_index:second_index + 1]]
    assert len(slow_path) >= 2, slow_path
    guard.move("acquire slow scrub", pointer.rect_center_screen(client, third[1], scale))
    mouse_button(guard, con.MOUSEEVENTF_LEFTDOWN)
    try:
        for ordinal in slow_path[1:]:
            slow_move_and_observe("slow down", ordinal)
        held_at = time.monotonic()
        time.sleep(.25)
        observe("slow held +250ms", second[0], held_at, full_widths=True)
    finally:
        mouse_button(guard, con.MOUSEEVENTF_LEFTUP)
    slow_release_at = time.monotonic()
    sample_after_release("slow release", second[0], slow_release_at, 0, full_widths=False)
    sample_after_release("slow release +250ms", second[0], slow_release_at, .25, full_widths=False)
    sample_after_release("slow release +900ms", second[0], slow_release_at, .9, full_widths=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--exe", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--case", choices=("background", "drag", "jumps", "scrub"), default="background")
    parser.add_argument("--physical-input-experiment", action="store_true",
                        help="Run real-pointer checks only on a dedicated test workstation or VM.")
    parser.add_argument("--dedicated-test-workstation", action="store_true")
    args = parser.parse_args()
    if args.case == "background":
        check_background(args.exe, args.out)
    else:
        if not (args.physical_input_experiment and args.dedicated_test_workstation):
            parser.error("physical cases require --physical-input-experiment and --dedicated-test-workstation")
        pointer.run_physical_experiment(args.exe, args.out, dedicated_test_workstation=args.dedicated_test_workstation, configure=prepare,
                      scenario={"drag": drag, "jumps": jumps, "scrub": scrub}[args.case])
