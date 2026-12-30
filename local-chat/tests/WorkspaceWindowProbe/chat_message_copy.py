"""Verify message-level copy actions without accessing the user's clipboard.

The application runs on a private desktop.  Its system clipboard still belongs
to the user's window station, so the probe replaces MessageCopyButton's testable
writer through StartupHook and asserts the exact value the control would write.
"""

import argparse
import json
import tempfile
import time
import traceback
from pathlib import Path

import win32con as con
import win32service as svc
from PIL import Image

import run
from interaction_checks import require_action


USER_TEXT = "请保留这条提问的原始 Markdown：**重点**。"
LONG_PROMPT = "\n".join(
    f"第 {index:03d} 个提问行。请保留这一整段提问，方便在回复很长时继续核对。"
    for index in range(1, 54)
)
CODE_TEXT = "\n".join([
    "def render_records(records):",
    "    summary = []",
    "    for index, record in enumerate(records):",
    "        label = f\"第 {index:03d} 条记录\"",
    "        summary.append(f\"{label}: {record['title']}\")",
    "    return summary",
    "",
    "# A long source line verifies that the action remains reachable after both",
    "# vertical reading and horizontal code scrolling.",
    # Expand the text in the fixture itself. A literal "* 6" in the code
    # sample only measured 564 DIP and never overflowed the reading column.
    "message = '" + "这一行故意比代码块阅读列长，用来检查长行不会挤走块末尾的复制操作。" * 6 + "'",
] + [
    f"    # 第 {index:03d} 行保留缩进，用于模拟需要读到最后一行的长代码。"
    for index in range(1, 76)
])
LONG_REPLY = "长回复开头。\n\n" + "\n".join(
    f"第 {index:03d} 段内容用于验证回复末尾的复制入口。" for index in range(1, 90)
) + f"\n\n```python\n{CODE_TEXT}\n```\n\n长回复结尾。"
LONG_REPLY_PLAIN = "长回复开头。\n\n" + "\n".join(
    f"第 {index:03d} 段内容用于验证回复末尾的复制入口。" for index in range(1, 90)
) + f"\n\n{CODE_TEXT}\n\n长回复结尾。"
SHORT_REPLY = "另一条会话的回复。"
SHORT_USER = "请保留字面 **粗体**，不要转纯文本。"
EARLIER_USER = "第一问，后面还会继续问。"
EARLIER_REPLY = "第一答，应能独立展开阅读。"
CROSS_OWNER_PROMPT = "请保留这条短提问，作为相邻消息路径的归属检查。"
CROSS_OWNER_REPLY = "\n\n".join([
    "这是需要复制的长回复开头。",
    *[f"长回复第 {index:03d} 行，用于让页尾保持在视口外。" for index in range(1, 105)],
])
VISIBLE_READING_COPY = "TranscriptVisibleMessageCopyAction"
VISIBLE_CODE_COPY = "TranscriptVisibleCodeCopyAction"
RAIL_ACTIONS = "TranscriptRailActions"
LATEST_BUTTON = "GoToLatestTranscriptButton"
RAIL = "TranscriptQuestionNavigator"


def rect_close(first, second, *, tolerance=.75):
    return all(abs(first[key] - second[key]) <= tolerance for key in ("x", "y", "w", "h"))


def same_surface_extent(first, second, *, tolerance=.75):
    """A transcript scroll may move a message vertically, but must not resize it."""
    return all(abs(first[key] - second[key]) <= tolerance for key in ("x", "w", "h"))


def point_in(bounds, x_fraction=.5):
    return (bounds["x"] + max(2, min(bounds["w"] - 2, bounds["w"] * x_fraction)),
            bounds["y"] + bounds["h"] / 2)


def rail_geometry(bounds):
    """Keep the navigation rail fixed while copy icons appear in its reserved slots."""
    required = (RAIL, RAIL_ACTIONS, LATEST_BUTTON)
    assert all(identifier in bounds for identifier in required), bounds.keys()
    tracked = {identifier: bounds[identifier] for identifier in bounds
               if identifier in required or identifier.startswith("TranscriptQuestionJump_")
               or identifier == "TranscriptGoToConversationStart"}
    return tracked


def assert_rail_unchanged(before, after):
    assert before.keys() == after.keys(), (before, after)
    for identifier in before:
        assert rect_close(before[identifier], after[identifier]), (identifier, before[identifier], after[identifier])


def assert_action_below_latest(action, bounds, *, previous=None):
    """The transient actions use the rail's column below its down arrow, never body width."""
    latest = bounds[LATEST_BUTTON]
    rail_actions = bounds[RAIL_ACTIONS]
    assert abs((action["x"] + action["w"] / 2) - (latest["x"] + latest["w"] / 2)) <= 1, (action, latest)
    assert action["y"] >= latest["y"] + latest["h"] - .75, (action, latest)
    assert (action["x"] >= rail_actions["x"] - .75
            and action["x"] + action["w"] <= rail_actions["x"] + rail_actions["w"] + .75
            and action["y"] >= rail_actions["y"] - .75
            and action["y"] + action["h"] <= rail_actions["y"] + rail_actions["h"] + .75), (action, rail_actions)
    if previous is not None:
        assert action["y"] >= previous["y"] + previous["h"] - .75, (previous, action)


def visible_prose_marker(client, *, excluded=()):
    """Choose realized prose rather than relying on a line number changed by layout width."""
    viewport = client.req("rects")["bounds"]["TranscriptList"]
    candidates = []
    for index in range(1, 90):
        marker = f"第 {index:03d} 段内容用于验证回复末尾的复制入口。"
        if marker in excluded:
            continue
        text = client.req("text-bounds", value=marker)
        if (text["found"] and text["source"] == "RichTextRun"
                and text["y"] >= viewport["y"] and text["y"] + text["h"] <= viewport["y"] + viewport["h"]):
            candidates.append((marker, text))
    assert candidates, (viewport, excluded)
    return candidates[0]


def clear_copy_capture(client):
    """Make every assertion prove a new writer call, not an earlier matching copy."""
    return client.req("clear-captured-message-copy")["count"]


def wait_copy(client, expected, label, *, after_count=None):
    deadline = time.monotonic() + 4
    while time.monotonic() < deadline:
        captured = client.req("captured-message-copy")
        copied = captured.get("text")
        if copied == expected and (after_count is None or captured["count"] > after_count):
            return copied
        time.sleep(.04)
    raise AssertionError(f"{label} did not send the expected text to the copy writer")


def assert_icon_copy_presentation(presentation):
    """Copy is a small icon. Its meaning lives in the tooltip and accessibility name."""
    assert presentation["hasIcon"], presentation
    assert presentation["visibleText"] == [], presentation


def copy_and_check(client, button_id, expected, copied_label, accessible_name, tooltip="复制", require_focus=True):
    info = client.info(button_id)
    assert info["control"] == "Button" and info["enabled"], info
    assert info["tooltip"] == tooltip, info
    assert info["accessibleName"] == accessible_name, info
    assert info["isTabStop"], info
    assert info["textArgument"] is not None, info
    presentation = client.req("copy-presentation", button_id)
    if button_id == "AssistantMessageCopyAction":
        # The text-labelled footer is distinct from the compact rail, code and user icons.
        assert presentation["hasIcon"] and presentation["visibleText"] == ["复制"], presentation
        assert all(label["fullyVisible"] for label in presentation["labels"]), presentation
    else:
        assert_icon_copy_presentation(presentation)
    if require_focus:
        focused = client.focus(button_id)
        assert focused["focused"] and focused["id"] == button_id, focused
    copy_count = clear_copy_capture(client)
    client.click(button_id)
    copied = wait_copy(client, expected, button_id, after_count=copy_count)
    feedback = client.info(button_id)
    assert feedback["label"] == copied_label, feedback
    return {"expectedLength": len(expected), "feedback": feedback["label"], "presentation": presentation}


def scroll_to_tail_and_check_visibility(client, button_ids):
    scroll = client.req("scroll-transcript-bottom")
    assert scroll["maximum"] > 0 and scroll["offset"] >= scroll["maximum"] - 1, scroll
    bounds = client.req("rects")["bounds"]
    viewport = bounds["TranscriptList"]
    buttons = {button_id: bounds[button_id] for button_id in button_ids}
    for button_id, button in buttons.items():
        assert (button["x"] >= viewport["x"]
                and button["x"] + button["w"] <= viewport["x"] + viewport["w"]
                and button["y"] >= viewport["y"]
                and button["y"] + button["h"] <= viewport["y"] + viewport["h"]), (button_id, button, viewport)
    copy_texts = {button_id: client.info(button_id)["textArgument"] for button_id in button_ids}
    assert copy_texts["CopyCodeButton"] == CODE_TEXT, copy_texts
    # The duplicate AutomationId belongs to every realized assistant footer.
    # At the tail we must have resolved the current long reply, not a recycled
    # offscreen earlier footer with the same ID.
    assert copy_texts["AssistantMessageCopyAction"] == LONG_REPLY, copy_texts
    # When the normal message footer is already visible, do not also show a
    # second whole-message action over the same reading position.
    assert VISIBLE_READING_COPY not in bounds, bounds
    return {"scroll": scroll, "buttons": buttons, "viewport": viewport}


def save_action_crop(client, output, filename, action, scale):
    frame = output / f"{filename}.png"
    crop = output / f"{filename}-crop.png"
    client.shot(frame)
    with Image.open(frame) as image:
        inset = 12
        left = max(0, round((action["x"] - inset) * scale))
        top = max(0, round((action["y"] - inset) * scale))
        right = min(image.width, round((action["x"] + action["w"] + inset) * scale))
        bottom = min(image.height, round((action["y"] + action["h"] + inset) * scale))
        image.crop((left, top, right, bottom)).save(crop)
    return {"frame": frame.name, "crop": crop.name}


def body_hover(client, marker, *, x_fraction=.35):
    """Resolve a real, hit-tested transcript visual through the product hover route.

    WinUI on a private desktop can decline a window-level WM_MOUSEMOVE. The
    StartupHook therefore calls the product's own source resolver with the actual
    visual from XAML hit testing. The receipt names this test-hook route and never
    treats it as a physical mouse result.
    """
    text = client.req("text-bounds", value=marker)
    assert text["found"], (marker, text)
    if text["w"] > 8:
        point = (text["x"] + max(1, min(text["w"] - 1, text["w"] * x_fraction)),
                 text["y"] + text["h"] / 2)
    else:
        # A zero-width TextPointer rectangle still belongs to a realized
        # RichTextBlock. Resolve its host without changing hover state, then
        # sample through that rendered body/code area rather than its left edge.
        geometry = body_geometry(client, marker, x_fraction=.01)["geometry"]
        host = geometry["codeViewport"] or geometry["messageSurface"]
        assert host is not None, geometry
        point = (host["x"] + host["w"] * x_fraction, text["y"] + text["h"] / 2)
    result = client.req("transcript-hover-point", value=f"{point[0]:.3f},{point[1]:.3f}")
    assert result["route"] == "test-hook-shared-hover-resolution", result
    assert result["sourceInTranscript"] and not result["sourceIsMessageAction"], result
    assert result["messageSurface"] is not None, result
    assert result["source"]["Type"] in ("RichTextBlock", "TextBlock"), result
    return {"marker": text, "point": point, "route": result,
            "horizontalFraction": x_fraction}


def body_geometry(client, marker, *, x_fraction=.35):
    """Read the realized body/code bounds without changing hover visibility."""
    text = client.req("text-bounds", value=marker)
    assert text["found"], (marker, text)
    point = (text["x"] + max(1, min(text["w"] - 1, text["w"] * x_fraction)),
             text["y"] + text["h"] / 2)
    geometry = client.req("transcript-point-geometry", value=f"{point[0]:.3f},{point[1]:.3f}")
    return {"marker": text, "point": point, "geometry": geometry}


def leave_message(client):
    result = client.req("transcript-body-leave")
    assert result["route"] == "test-hook-shared-hover-resolution", result
    return result


def native_window_hover_diagnostic(client, marker):
    """Record the best-effort WM_MOUSEMOVE route without calling it a hover proof."""
    text = client.req("text-bounds", value=marker)
    assert text["found"], (marker, text)
    point = (text["x"] + max(1, min(text["w"] - 1, text["w"] * .35)),
             text["y"] + text["h"] / 2)
    scale = client.req("rects")["scale"]
    client.req("trace-pointer", "start")
    message = client.move_pointer(point[0], point[1], scale)
    state = client.req("pointer-trace-state")
    client.req("trace-pointer", "stop")
    return {
        "route": "native-window-message-diagnostic",
        "message": message,
        "point": point,
        "routedEvents": state["events"],
        "productRoute": state["surface"]["productRoute"],
    }


def assert_visible_hover_action(client, expected_text, expected_name, *, action_id=VISIBLE_READING_COPY,
                                message_surface=None, rail_before=None, allow_feedback=False):
    bounds = client.req("rects")["bounds"]
    action = bounds.get(action_id)
    viewport = bounds["TranscriptList"]
    require_action(action, bounds.keys())
    assert (action["x"] >= viewport["x"]
            and action["x"] + action["w"] <= viewport["x"] + viewport["w"]
            and action["y"] >= viewport["y"]
            and action["y"] + action["h"] <= viewport["y"] + viewport["h"]), (action, viewport)
    assert_action_below_latest(action, bounds)
    if rail_before is not None:
        assert_rail_unchanged(rail_before, rail_geometry(bounds))
    info = client.info(action_id)
    assert info["control"] == "Button" and info["enabled"], info
    if info["tooltip"] == "已复制":
        assert allow_feedback and info["accessibleName"] == "已复制", info
    else:
        assert info["tooltip"] == expected_name and info["accessibleName"] == expected_name, info
    assert info["textArgument"] == expected_text, info
    assert_icon_copy_presentation(client.req("copy-presentation", action_id))
    return action, info


def approach_rail_action_in_two_legs(client, start, action, expected_text, expected_name, *, action_id=VISIBLE_READING_COPY,
                                     rail_before):
    """Follow the ordinary L-shaped route a reader uses to reach the right rail.

    A diagonal can remain over the message surface until it reaches the icon.
    Moving right first, then down, crosses the deliberately empty reading space
    above the rail.  The action must keep its current message binding through
    that gap, otherwise the visible control disappears before it can be clicked.
    """
    action_center = (action["x"] + action["w"] / 2, action["y"] + action["h"] / 2)
    horizontal = (action_center[0], start[1])
    trace = []
    for name, target in (("right", horizontal), ("down", action_center)):
        for fraction in (.2, .45, .7, 1):
            point = tuple(a + (b - a) * fraction for a, b in zip(start if name == "right" else horizontal, target))
            step = client.req("transcript-hover-point", value=f"{point[0]:.3f},{point[1]:.3f}")
            action_now, _ = assert_visible_hover_action(
                client, expected_text, expected_name, action_id=action_id, rail_before=rail_before)
            trace.append({"leg": name, "fraction": fraction, "point": point,
                          "source": step["source"], "action": action_now})
    return trace, action_center


def check_mid_reply_hover_copy(client, output):
    """Any visible prose in a long reply reveals one small whole-message icon."""
    assert client.focus("MessageInput")["focused"]
    tail = client.req("scroll-transcript-bottom")
    assert tail["maximum"] > 0, tail
    midpoint = client.req("scroll-transcript-offset", value=str(tail["maximum"] / 2))
    assert 1 < midpoint["offset"] < midpoint["maximum"] - 1, midpoint
    initial = client.req("rects")["bounds"]
    initial_rail = rail_geometry(initial)
    assert VISIBLE_READING_COPY not in initial and VISIBLE_CODE_COPY not in initial, initial

    first_marker, _ = visible_prose_marker(client)
    leave_message(client)
    assert VISIBLE_READING_COPY not in client.req("rects")["bounds"]
    first = body_hover(client, first_marker, x_fraction=.2)
    action, info = assert_visible_hover_action(
        client, LONG_REPLY, "复制回复", message_surface=first["route"]["messageSurface"], rail_before=initial_rail)
    assert VISIBLE_CODE_COPY not in client.req("rects")["bounds"], "Normal prose must not show code copy."
    first_frame = save_action_crop(client, output, "message-action-body-hover", action, client.req("rects")["scale"])

    # Normal reading may move the viewport while the same message remains under
    # the pointer. The action must follow that message without changing copy text.
    continued = client.req("scroll-transcript-offset", value=str(midpoint["offset"] + 58))
    time.sleep(.10)
    continued_marker, _ = visible_prose_marker(client)
    # Re-hit actual visible prose after scrolling; the pre-scroll point no
    # longer identifies the same rendered location.
    continued_hover = body_hover(client, continued_marker, x_fraction=.5)
    action, _ = assert_visible_hover_action(client, LONG_REPLY, "复制回复", rail_before=initial_rail)

    # The direct diagonal route from prose to the rail must retain the icon at
    # every intermediate point, not only while inside a former body-side gutter.
    action_point = (action["x"] + action["w"] / 2, action["y"] + action["h"] / 2)
    for fraction in (.25, .5, .75, .9, .96):
        point = tuple(a + (b - a) * fraction for a, b in zip(continued_hover["point"], action_point))
        step = client.req("transcript-hover-point", value=f"{point[0]:.3f},{point[1]:.3f}")
        assert VISIBLE_READING_COPY in client.req("rects")["bounds"], ("reply icon lost on approach", fraction, step)
    action_hover = client.req("transcript-hover-point", value=f"{action_point[0]:.3f},{action_point[1]:.3f}")
    assert action_hover["route"] == "test-hook-shared-hover-resolution", action_hover
    assert action_hover["sourceIsMessageAction"], action_hover
    action_after, _ = assert_visible_hover_action(client, LONG_REPLY, "复制回复")
    copy_count = clear_copy_capture(client)
    client.click(VISIBLE_READING_COPY)
    wait_copy(client, LONG_REPLY_PLAIN, VISIBLE_READING_COPY, after_count=copy_count)
    copied = client.info(VISIBLE_READING_COPY)
    assert copied["label"] == "已复制", copied

    # Readers normally move to the right edge first and then down to the
    # control. This route enters the blank area above the rail, which the
    # previous diagonal-only check did not cover.
    second_marker, _ = visible_prose_marker(client, excluded=(first_marker,))
    second_start = body_hover(client, second_marker, x_fraction=.5)
    current_action, _ = assert_visible_hover_action(client, LONG_REPLY, "复制回复", rail_before=initial_rail,
                                                     allow_feedback=True)
    orthogonal_trace, action_center = approach_rail_action_in_two_legs(
        client, second_start["point"], current_action, LONG_REPLY, "复制回复", rail_before=initial_rail)
    action_hit = client.req("hit-test-point", value=f"{action_center[0]:.3f},{action_center[1]:.3f}")
    assert any(hit["Id"] == VISIBLE_READING_COPY for hit in action_hit["hits"]), action_hit
    copy_count = clear_copy_capture(client)
    clicked = client.req("click-point", value=f"{action_center[0]:.3f},{action_center[1]:.3f}")
    assert clicked["id"] == VISIBLE_READING_COPY, clicked
    wait_copy(client, LONG_REPLY_PLAIN, "two-leg whole-reply action", after_count=copy_count)

    second = body_hover(client, second_marker, x_fraction=.78)
    assert same_surface_extent(first["route"]["messageSurface"], second["route"]["messageSurface"]), (first, second)
    assert_visible_hover_action(client, LONG_REPLY, "复制回复", rail_before=initial_rail, allow_feedback=True)
    time.sleep(2.1)
    assert_visible_hover_action(client, LONG_REPLY, "复制回复")
    left = leave_message(client)
    final = client.req("rects")["bounds"]
    assert VISIBLE_READING_COPY not in final and VISIBLE_CODE_COPY not in final, final
    # Scrolling to a different turn must not leave a stale whole-reply target in
    # the viewport. It becomes available only after another body hover.
    top = client.req("scroll-transcript-offset", value="0")
    time.sleep(.10)
    after_other_turn = client.req("rects")["bounds"]
    assert VISIBLE_READING_COPY not in after_other_turn and VISIBLE_CODE_COPY not in after_other_turn, after_other_turn
    return {"scroll": midpoint, "initial": initial,
            "firstProse": first, "firstMarker": first_marker, "continuedReading": continued,
            "continuedMarker": continued_marker, "continuedProse": continued_hover,
            "secondProse": second, "twoLegApproach": orthogonal_trace,
            "actionHit": action_hit, "afterOtherTurn": after_other_turn,
            "actionHover": action_hover, "leave": left, "shown": first_frame, "info": info}


def check_long_prompt_two_leg_copy(client):
    """The same route works for a long user prompt and keeps its original text."""
    client.select("SessionPicker", "long-prompt")
    client.req("scroll-transcript-offset", value="0")
    time.sleep(.10)
    marker = "第 006 个提问行。请保留这一整段提问，方便在回复很长时继续核对。"
    prompt = body_hover(client, marker, x_fraction=.5)
    action, _ = assert_visible_hover_action(client, LONG_PROMPT, "复制提问")
    trace, action_center = approach_rail_action_in_two_legs(
        client, prompt["point"], action, LONG_PROMPT, "复制提问", rail_before=rail_geometry(client.req("rects")["bounds"]))
    hit = client.req("hit-test-point", value=f"{action_center[0]:.3f},{action_center[1]:.3f}")
    assert any(item["Id"] == VISIBLE_READING_COPY for item in hit["hits"]), hit
    copy_count = clear_copy_capture(client)
    clicked = client.req("click-point", value=f"{action_center[0]:.3f},{action_center[1]:.3f}")
    assert clicked["id"] == VISIBLE_READING_COPY, clicked
    wait_copy(client, LONG_PROMPT, "two-leg long prompt action", after_count=copy_count)
    client.req("transcript-body-leave")
    assert VISIBLE_READING_COPY not in client.req("rects")["bounds"]
    return {"marker": marker, "hover": prompt, "twoLegApproach": trace, "actionHit": hit}


class InterruptedPointerSweep(Exception):
    """The test driver left the pointer stationary long enough to switch owners."""


def check_cross_owner_slow_path(client):
    """Cross a short prompt slowly, then deliberately rest to change owner.

    Every movement uses the same rendered XAML hit-test and production hover
    resolver as the normal body check.  No physical pointer, desktop switch or
    real clipboard is involved.
    """
    client.select("SessionPicker", "cross-owner")
    client.resize(960, 720, allow_offscreen=True)
    client.focus("MessageInput")
    client.req("transcript-body-leave")
    client.req("scroll-transcript-offset", value="0")
    time.sleep(.12)
    initial = client.req("rects")["bounds"]
    viewport = initial["TranscriptList"]
    prompt = client.req("text-bounds", value=CROSS_OWNER_PROMPT)
    reply = client.req("text-bounds", value="长回复第 002 行，用于让页尾保持在视口外。")
    assert prompt["found"] and reply["found"], (prompt, reply)
    # The approved answer font is taller than the old shared 14 DIP style.
    # Scroll just enough to show both markers. Keep the original viewport,
    # slow path and ownership checks, and remeasure the rendered positions.
    overflow = reply["y"] + reply["h"] - viewport["y"] - viewport["h"]
    if overflow > 0:
        client.req("scroll-transcript-offset", value=str(overflow + 2))
        time.sleep(.15)
        initial = client.req("rects")["bounds"]
        viewport = initial["TranscriptList"]
        prompt = client.req("text-bounds", value=CROSS_OWNER_PROMPT)
        reply = client.req("text-bounds", value="长回复第 002 行，用于让页尾保持在视口外。")
        assert prompt["found"] and reply["found"], (prompt, reply)
    assert prompt["y"] >= viewport["y"] and reply["y"] + reply["h"] <= viewport["y"] + viewport["h"], (
        prompt, reply, viewport)
    assert "UserMessageCopyAction" in initial and VISIBLE_READING_COPY not in initial, initial.keys()

    reply_start = (reply["x"] + max(2, reply["w"] * .48), reply["y"] + reply["h"] / 2)
    first = client.req("transcript-hover-point", value=f"{reply_start[0]:.3f},{reply_start[1]:.3f}")
    assert first["sourceRole"] == "Qwen", first
    action, _ = assert_visible_hover_action(client, CROSS_OWNER_REPLY, "复制回复")
    prompt_y = prompt["y"] + prompt["h"] / 2
    prompt_probe = client.req("transcript-point-geometry", value=f"{prompt['x'] + 6:.3f},{prompt_y:.3f}")
    prompt_surface = prompt_probe["messageSurface"]
    assert prompt_surface is not None, prompt_probe
    prompt_left = prompt_surface["x"] + 10
    prompt_right = min(prompt_surface["x"] + prompt_surface["w"] - 20, prompt_left + 225)
    assert prompt_right - prompt_left >= 120, prompt_surface

    # Keep the original slow crossing and add small but distinct movements
    # near its far end. One screen pixel can be less than one XAML unit.
    rail_point = point_in(action)
    scale = prompt_probe["scale"]
    assert scale > 0
    path = [("into-prompt", prompt_left, reply_start[1] + (prompt_y - reply_start[1]) * i / 4, 60)
            for i in range(1, 5)]
    path += [("across-prompt", prompt_left + (prompt_right - prompt_left) * i / 9,
              prompt_y, 75 if i < 9 else 142) for i in range(1, 10)]
    path += [("one-pixel", prompt_right + i / scale, prompt_y, 142) for i in range(1, 6)]
    path += [("to-rail", x, y, 50) for x, y in (
        (viewport["x"] + viewport["w"] - 9, prompt_y),
        (viewport["x"] + viewport["w"] - 9, rail_point[1]), rail_point)]
    samples = client.req("transcript-hover-path", value=json.dumps([r[1:] for r in path]))["samples"]
    assert len(samples) == len(path)
    steps = []
    intervals = []
    previous = None
    for (phase, x, y, _), sample in zip(path, samples):
        delivered = sample["delivered"]
        if previous is not None:
            intervals.append(delivered - previous)
        previous = delivered
        state = sample["surface"]
        step = dict(phase=phase, point=sample["point"], source=sample["source"],
                    sourceRole=sample["sourceRole"], owner=state["hoveredRole"],
                    visibility=state["messageAction"]["visibility"],
                    delivered=delivered, sampled=sample["sampled"])
        steps.append(step)
        # Measure when WinUI actually processed movement, not when a remote
        # file request was queued. A real pause is a separate stationary case.
        if max(intervals or [0]) >= .26 or sample["sampled"] - delivered >= .26:
            raise InterruptedPointerSweep(f"UI stalled during movement: {steps!r}")
        assert abs(step["point"][0] - x) < .01 and abs(step["point"][1] - y) < .01, step
        if phase in ("across-prompt", "one-pixel"):
            assert step["sourceRole"] == "你", step
        assert step["visibility"] == "Visible" and step["owner"] == "Qwen", steps
    crossing_seconds = steps[12]["delivered"] - steps[3]["delivered"]
    assert crossing_seconds > .26 and max(intervals) < .26, (crossing_seconds, intervals)

    time.sleep(1.05)
    before_click = client.req("rects")["bounds"]
    copy_count = clear_copy_capture(client)
    x, y = point_in(before_click[VISIBLE_READING_COPY])
    clicked = client.req("click-point", value=f"{x:.3f},{y:.3f}")
    assert clicked["id"] == VISIBLE_READING_COPY, clicked
    copied = wait_copy(client, CROSS_OWNER_REPLY, "cross-owner reply action", after_count=copy_count)

    # Re-enter the prompt and remain still. The dwell timer may keep the reply
    # during a crossing, then must hand ownership to the prompt the user reads.
    resting_point = ((prompt_left + prompt_right) / 2, prompt_y)
    rested = client.req("transcript-hover-point", value=f"{resting_point[0]:.3f},{resting_point[1]:.3f}")
    assert rested["sourceRole"] == "你", rested
    time.sleep(.46)
    after_rest = client.req("rects")["bounds"]
    assert VISIBLE_READING_COPY not in after_rest and "UserMessageCopyAction" in after_rest, after_rest.keys()
    copy_count = clear_copy_capture(client)
    x, y = point_in(after_rest["UserMessageCopyAction"])
    clicked = client.req("click-point", value=f"{x:.3f},{y:.3f}")
    assert clicked["id"] == "UserMessageCopyAction", clicked
    prompt_copy = wait_copy(client, CROSS_OWNER_PROMPT, "cross-owner prompt footer", after_count=copy_count)
    client.resize(720, 640)
    return {"initial": {"viewport": viewport, "prompt": prompt, "reply": reply},
            "steps": steps, "rasterizationScale": scale, "crossingSeconds": round(crossing_seconds, 3),
            "maxMovementInterval": round(max(intervals), 3), "replyCopy": copied,
            "promptFooterCopy": prompt_copy, "rested": rested}


def scroll_to_visible_text(client, marker):
    """Find a realized line without bringing it into view through focus.

    The fixture is deliberately taller than the viewport.  Stepping the
    transcript scroll offset exercises the actual reading route, rather than
    calling Focus or an item-level automation method that would materialize a
    hidden action as a side effect.
    """
    tail = client.req("scroll-transcript-bottom")
    assert tail["maximum"] > 0, tail
    viewport = client.req("rects")["bounds"]["TranscriptList"]
    for fraction in tuple(index / 24 for index in range(1, 24)):
        state = client.req("scroll-transcript-offset", value=str(tail["maximum"] * fraction))
        text = client.req("text-bounds", value=marker)
        if (text["found"] and text["y"] >= viewport["y"] and
                text["y"] + text["h"] <= viewport["y"] + viewport["h"]):
            return {"scroll": state, "text": text, "fraction": fraction}
    raise AssertionError(f"Could not reach fixture text through ordinary transcript scrolling: {marker!r}")


def check_mid_code_and_reply_copy(client, output):
    """Hovering code reveals distinct code and whole-reply actions."""
    code_middle = "    # 第 038 行保留缩进，用于模拟需要读到最后一行的长代码。"
    code_tail = "    # 第 075 行保留缩进，用于模拟需要读到最后一行的长代码。"
    reached = scroll_to_visible_text(client, code_middle)
    bounds = client.req("rects")["bounds"]
    viewport = bounds["TranscriptList"]
    code_line = reached["text"]
    assert code_line["source"] == "RichTextRun", code_line
    assert (code_line["x"] >= viewport["x"]
            and code_line["x"] + code_line["w"] <= viewport["x"] + viewport["w"]
            and code_line["y"] >= viewport["y"]
            and code_line["y"] + code_line["h"] <= viewport["y"] + viewport["h"]), (code_line, viewport)
    # The terminal source line and reply footer are deliberately outside the
    # reading viewport.  A fixed footer-only implementation fails here.
    assert not client.req("text-bounds", value=code_tail)["found"], bounds
    assert not client.req("text-bounds", value="长回复结尾。")["found"], bounds
    for footer_id in ("CopyCodeButton", "AssistantMessageCopyAction"):
        footer = bounds.get(footer_id)
        assert (footer is None or footer["y"] + footer["h"] <= viewport["y"] or
                footer["y"] >= viewport["y"] + viewport["h"]), (footer_id, footer, viewport)

    initial = client.req("rects")["bounds"]
    initial_rail = rail_geometry(initial)
    assert VISIBLE_READING_COPY not in initial and VISIBLE_CODE_COPY not in initial, initial
    before_hover = body_geometry(client, code_middle, x_fraction=.62)
    hover = body_hover(client, code_middle, x_fraction=.62)
    bounds = client.req("rects")["bounds"]
    code_action = bounds.get(VISIBLE_CODE_COPY)
    assert code_action is not None, (
        "Long code needs a normal visible copy entry at the current line; "
        "do not require scrolling to its terminal action.", bounds.keys())
    assert_action_below_latest(code_action, bounds)
    assert_rail_unchanged(initial_rail, rail_geometry(bounds))
    code_viewport = hover["route"]["codeViewport"]
    code_surface = hover["route"]["messageSurface"]
    assert code_viewport is not None and code_surface is not None, hover
    assert rect_close(before_hover["geometry"]["codeViewport"], code_viewport), (before_hover, hover)
    assert rect_close(before_hover["geometry"]["messageSurface"], code_surface), (before_hover, hover)
    # The code host uses its full reading width: it cannot retain the old 40-DIP
    # action column just because a copy icon is visible in the separate rail.
    assert code_surface["x"] <= code_viewport["x"]
    assert code_surface["x"] + code_surface["w"] - (code_viewport["x"] + code_viewport["w"]) <= 28, (code_surface, code_viewport)
    code_info = client.info(VISIBLE_CODE_COPY)
    assert code_info["textArgument"] == CODE_TEXT, code_info
    assert code_info["accessibleName"] == "复制代码" and code_info["tooltip"] == "复制代码", code_info
    code_presentation = client.req("copy-presentation", VISIBLE_CODE_COPY)
    assert_icon_copy_presentation(code_presentation)
    code_shown = save_action_crop(client, output, "code-action-visible", code_action, client.req("rects")["scale"])
    code_action_point = (code_action["x"] + code_action["w"] / 2, code_action["y"] + code_action["h"] / 2)
    for fraction in (.25, .5, .75, .9, .94, .96, .98):
        point = tuple(a + (b - a) * fraction for a, b in zip(hover["point"], code_action_point))
        step = client.req("transcript-hover-point", value=f"{point[0]:.3f},{point[1]:.3f}")
        assert VISIBLE_CODE_COPY in client.req("rects")["bounds"], ("code icon lost on approach", fraction, step)
    code_action_hover = client.req(
        "transcript-hover-point", value=f"{code_action_point[0]:.3f},{code_action_point[1]:.3f}")
    assert code_action_hover["route"] == "test-hook-shared-hover-resolution", code_action_hover
    assert code_action_hover["sourceIsMessageAction"], code_action_hover
    assert VISIBLE_CODE_COPY in client.req("rects")["bounds"], "Code action disappeared before its icon could be used."
    # Code uses the same right-first, then-down approach. The final invocation
    # is resolved from that real visual point, never by the action's ID.
    code_two_leg, code_center = approach_rail_action_in_two_legs(
        client, hover["point"], code_action, CODE_TEXT, "复制代码",
        action_id=VISIBLE_CODE_COPY, rail_before=initial_rail)
    code_hit = client.req("hit-test-point", value=f"{code_center[0]:.3f},{code_center[1]:.3f}")
    assert any(item["Id"] == VISIBLE_CODE_COPY for item in code_hit["hits"]), code_hit
    copy_count = clear_copy_capture(client)
    clicked = client.req("click-point", value=f"{code_center[0]:.3f},{code_center[1]:.3f}")
    assert clicked["id"] == VISIBLE_CODE_COPY, clicked
    wait_copy(client, CODE_TEXT, "mid-code visible code action", after_count=copy_count)

    message_action = bounds.get(VISIBLE_READING_COPY)
    assert message_action is not None, (
        "Long reply needs its whole-message action while the reader is in a code block.", bounds.keys())
    message_info = client.info(VISIBLE_READING_COPY)
    assert message_info["textArgument"] == LONG_REPLY, message_info
    message_presentation = client.req("copy-presentation", VISIBLE_READING_COPY)
    assert_icon_copy_presentation(message_presentation)
    assert_action_below_latest(message_action, bounds)
    assert_action_below_latest(code_action, bounds, previous=message_action)
    copy_count = clear_copy_capture(client)
    client.click(VISIBLE_READING_COPY)
    wait_copy(client, LONG_REPLY_PLAIN, "mid-code whole-reply action", after_count=copy_count)

    # Keep the whole-message target while reading onward, but do not leave a
    # stale code target on the rail after the code block has left the viewport.
    after_code_scroll = client.req("scroll-transcript-offset", value="850")
    time.sleep(.10)
    prose_after_code, _ = visible_prose_marker(client)
    assert not client.req("text-bounds", value=code_middle)["found"], after_code_scroll
    after_code_bounds = client.req("rects")["bounds"]
    assert VISIBLE_READING_COPY in after_code_bounds, after_code_bounds.keys()
    assert VISIBLE_CODE_COPY not in after_code_bounds, after_code_bounds.keys()
    assert client.info(VISIBLE_READING_COPY)["textArgument"] == LONG_REPLY
    copy_count = clear_copy_capture(client)
    client.click(VISIBLE_READING_COPY)
    wait_copy(client, LONG_REPLY_PLAIN, "whole-reply action after code leaves viewport", after_count=copy_count)
    leave = leave_message(client)
    after_leave = client.req("rects")["bounds"]
    assert VISIBLE_READING_COPY not in after_leave and VISIBLE_CODE_COPY not in after_leave, after_leave
    return {
        "reached": reached,
        "beforeHover": before_hover,
        "hover": hover,
        "viewport": viewport,
        "codeAction": code_action,
        "codeShown": code_shown,
        "codePresentation": code_presentation,
        "codeActionHover": code_action_hover,
        "codeTwoLegApproach": code_two_leg,
        "codeActionHit": code_hit,
        "messageAction": message_action,
        "messagePresentation": message_presentation,
        "afterCodeScroll": after_code_scroll,
        "proseAfterCode": prose_after_code,
        "leave": leave,
    }


def check_constrained_rail_copy(client):
    """A low, narrow transcript still keeps the copy slots below the jump rail."""
    client.resize(600, 500)
    tail = client.req("scroll-transcript-bottom")
    midpoint = client.req("scroll-transcript-offset", value=str(tail["maximum"] / 2))
    assert 1 < midpoint["offset"] < midpoint["maximum"] - 1, midpoint
    before = client.req("rects")["bounds"]
    before_rail = rail_geometry(before)
    marker, _ = visible_prose_marker(client)
    hover = body_hover(client, marker, x_fraction=.5)
    action, _ = assert_visible_hover_action(client, LONG_REPLY, "复制回复", rail_before=before_rail)
    assert VISIBLE_CODE_COPY not in client.req("rects")["bounds"], "Prose in the constrained layout exposed a code action."
    action_point = (action["x"] + action["w"] / 2, action["y"] + action["h"] / 2)
    for fraction in (.35, .7, .95):
        point = tuple(a + (b - a) * fraction for a, b in zip(hover["point"], action_point))
        step = client.req("transcript-hover-point", value=f"{point[0]:.3f},{point[1]:.3f}")
        assert VISIBLE_READING_COPY in client.req("rects")["bounds"], ("constrained icon lost on approach", fraction, step)
    copy_count = clear_copy_capture(client)
    client.click(VISIBLE_READING_COPY)
    wait_copy(client, LONG_REPLY_PLAIN, "constrained visible reply action", after_count=copy_count)
    leave_message(client)
    assert VISIBLE_READING_COPY not in client.req("rects")["bounds"], "Constrained icon remained after leaving."
    client.resize(720, 640)
    return {"midpoint": midpoint, "marker": marker, "hover": hover, "action": action}


def check_short_reply_actions(client, expected_reply):
    bounds = client.req("rects")["bounds"]
    assert "AssistantMessageCopyAction" in bounds, bounds.keys()
    # Traverse the complete visible footer in reading order, in both directions.
    order = ["QuoteAssistantMessage", "ClipReplyButton", "AssistantMessageCopyAction",
             "AssistantMessageReadAction"]
    if "SendReplyToVideo" in bounds:
        order.append("SendReplyToVideo")
    assert all(item in bounds for item in order), bounds.keys()
    focused = client.focus(order[0])
    assert focused["id"] == order[0], focused
    for item in order[1:]:
        next_action = client.move_focus()
        assert next_action["moved"] and next_action["id"] == item, (order, item, next_action)
    for item in reversed(order[:-1]):
        previous_action = client.move_focus("previous")
        assert previous_action["moved"] and previous_action["id"] == item, (order, item, previous_action)
    read = client.info("AssistantMessageReadAction")
    assert read["tooltip"] == "展开阅读" and read["accessibleName"] == "阅读完整回复", read
    assert read["isTabStop"], read
    client.click("AssistantMessageReadAction")
    assert client.req("value", "ExpandedEditorText")["value"] == expected_reply
    client.click("ExpandedEditorCloseButton")
    return {"assistantTail": bounds["AssistantMessageCopyAction"], "readAction": read,
            "focusOrder": {"order": order, "next": next_action, "previous": previous_action}}


def prepare(directory):
    long_session = {
        "id": "long",
        "title": "长回复",
        "history": [
            {"role": "user", "content": "先前的问题，确认跳转条会显示多个提问。"},
            {"role": "assistant", "content": "先前的回复。"},
            {"role": "user", "content": USER_TEXT},
            {"role": "assistant", "content": LONG_REPLY},
        ],
        "transcript": [
            {"label": "你", "text": "先前的问题，确认跳转条会显示多个提问。"},
            {"label": "Qwen", "text": "先前的回复。"},
            {"label": "你", "text": USER_TEXT},
            {"label": "Qwen", "text": LONG_REPLY},
        ],
    }
    long_prompt_session = {
        "id": "long-prompt",
        "title": "长提问",
        "history": [
            {"role": "user", "content": LONG_PROMPT},
            {"role": "assistant", "content": "已收到这条较长的提问。"},
            {"role": "user", "content": "第二个提问用于显示跳转条。"},
            {"role": "assistant", "content": "已记录。"},
        ],
        "transcript": [
            {"label": "你", "text": LONG_PROMPT},
            {"label": "Qwen", "text": "已收到这条较长的提问。"},
            {"label": "你", "text": "第二个提问用于显示跳转条。"},
            {"label": "Qwen", "text": "已记录。"},
        ],
    }
    cross_owner_session = {
        "id": "cross-owner",
        "title": "相邻消息路径",
        "history": [
            {"role": "user", "content": CROSS_OWNER_PROMPT},
            {"role": "assistant", "content": CROSS_OWNER_REPLY},
        ],
        "transcript": [
            {"label": "你", "text": CROSS_OWNER_PROMPT},
            {"label": "Qwen", "text": CROSS_OWNER_REPLY},
        ],
    }
    short_session = {
        "id": "short",
        "title": "另一会话",
        "history": [
            {"role": "user", "content": EARLIER_USER},
            {"role": "assistant", "content": EARLIER_REPLY},
            {"role": "user", "content": SHORT_USER},
            {"role": "assistant", "content": SHORT_REPLY},
        ],
        "transcript": [
            {"label": "你", "text": EARLIER_USER},
            {"label": "Qwen", "text": EARLIER_REPLY},
            {"label": "你", "text": SHORT_USER},
            {"label": "Qwen", "text": SHORT_REPLY},
        ],
    }
    single_session = {
        "id": "single",
        "title": "当前消息",
        "history": [
            {"role": "user", "content": SHORT_USER},
            {"role": "assistant", "content": SHORT_REPLY},
        ],
        "transcript": [{"label": "你", "text": SHORT_USER}, {"label": "Qwen", "text": SHORT_REPLY}],
    }
    run.put(directory / "local-chat/data/sessions.json", {
        "version": 1,
        "activeId": "long",
        "sessions": [long_session, long_prompt_session, cross_owner_session, short_session, single_session],
    })


def check(executable, output):
    output.mkdir(parents=True, exist_ok=True)
    report = {"status": "FAIL", "sha256": run.sha(executable)}
    desktop_name = "LocalAIMessageCopy" + run.uuid.uuid4().hex[:8]
    desktop = (desktop_name, svc.CreateDesktop(desktop_name, 0, con.MAXIMUM_ALLOWED, None))
    try:
        with tempfile.TemporaryDirectory(prefix="localai-message-copy-", ignore_cleanup_errors=True) as temp:
            client = run.Client(executable, Path(temp), False, desktop=desktop)
            try:
                client.start(prepare)
                client.resize(720, 640)
                client.req("capture-message-copy")
                report["verificationMode"] = "background-control-and-rendered-layout"

                # The long conversation opens at its tail.  Its action must be
                # available there, without moving the reader back to the header.
                report["longReplyTailViewport"] = scroll_to_tail_and_check_visibility(
                    client, ("CopyCodeButton", "AssistantMessageCopyAction"))
                client.shot(output / "message-action-resting.png")
                report["longReplyTail"] = copy_and_check(
                    client, "AssistantMessageCopyAction", LONG_REPLY_PLAIN, "已复制", "复制回复")
                report["codeBlock"] = copy_and_check(
                    client, "CopyCodeButton", CODE_TEXT, "已复制", "复制代码", "复制代码")
                report["longReplyMidpointHover"] = check_mid_reply_hover_copy(client, output)
                report["longCodeMidpointActions"] = check_mid_code_and_reply_copy(client, output)
                report["constrainedRailCopy"] = check_constrained_rail_copy(client)
                report["longPromptMidpointHover"] = check_long_prompt_two_leg_copy(client)
                try:
                    report["crossOwnerSlowPath"] = check_cross_owner_slow_path(client)
                except InterruptedPointerSweep as interruption:
                    report["interruptedSweep"] = str(interruption)
                    report["crossOwnerSlowPath"] = check_cross_owner_slow_path(client)

                # A separate short conversation keeps the original user turn in
                # the realized visual tree and proves it has its own copy action.
                client.select("SessionPicker", "short")
                # This fixture deliberately has two questions. Start at the first
                # one so its own footer is the visible duplicate-ID target.
                client.req("scroll-transcript-offset", value="0")
                report["earlierReplyActions"] = check_short_reply_actions(client, EARLIER_REPLY)
                client.select("SessionPicker", "single")
                report["shortReplyActions"] = check_short_reply_actions(client, SHORT_REPLY)
                report["otherConversation"] = copy_and_check(
                    client, "AssistantMessageCopyAction", SHORT_REPLY, "已复制", "复制回复")
                report["userMessage"] = copy_and_check(
                    client, "UserMessageCopyAction", SHORT_USER, "已复制", "复制提问")
                # Check the rail independently once the startup and resize transitions have settled.
                scope = client.req("workspace-shortcut-owners")
                owners = {(a["owner"], a["key"], a["modifiers"]) for a in scope["shortcuts"]}
                workspace_owners = {owner for owner in owners if owner[0] != "ImageDockButton"}
                for number, module in enumerate(("Chat", "Video", "Hanhua"), 1):
                    assert (module + "ModeItem", "Number" + str(number), "Control") in workspace_owners, scope
                    tip = next(t for t in scope["tips"] if t["id"] == module + "ModeTooltipTarget")
                    assert tip["targetHit"] and f"Ctrl+{number}" in tip["tooltip"], scope
                assert len(workspace_owners) == 3, scope
                assert ("ImageDockButton", "Number4", "Control") in owners, scope
                image_tip = next(t for t in scope["tips"] if t["id"] == "ImageDockButton")
                assert image_tip["targetHit"] and "Ctrl+4" in image_tip["tooltip"], scope
                assert len(owners) == 4, scope
                assert scope["search"] == [{"owner": "MainPage", "placement": "Hidden"}], scope
                assert "Ctrl+K" in client.info("SearchDockButton")["tooltip"]
                report["shortcutRegistrationAndHitTargets"] = scope
                report["status"] = "PASS"
            finally:
                client.stop()
    except Exception as error:
        report["error"] = str(error)
        report["trace"] = traceback.format_exc()
        raise
    finally:
        desktop[1].CloseDesktop()
        run.put(output / "receipt.json", report)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--exe", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    check(args.exe, args.out)
