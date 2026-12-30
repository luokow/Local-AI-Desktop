"""Exercise nested WinUI wheel routing without switching desktops or moving the user's mouse."""
import argparse
from pathlib import Path
import tempfile
import time
import win32gui as gui
import win32process as proc

import run


def fixture(root, case, english):
    data = root / "local-chat/data"
    if english:
        (data / "ui-language.txt").write_text("en-US", encoding="utf-8")
    run.put(data / "appearance.json", dict(PaletteId="orbit" if english else "pine"))
    run.put(data / "reading-layout.json", dict(WrapCode=case == "wrapped"))
    if case in ("code", "wrapped"):
        block = "```python\n" + ('print("' + "x" * 170 + '")\n') * 23 + "```"
    elif case == "fields":
        block = """| 模式 | 适用场景 | 核心字段 (Local AI 需手动写) | 特殊要求 |
| --- | --- | --- | --- |
| T2VA (文生视频) | 纯文字生成 | `integrated_multimodal_description`<br>`overall_soundscape`<br>`non_diegetic_music` | 无参考图 |
| I2VA (首帧) | 图 1=视频第 0 秒 | 先写 首帧对齐句<br>再写上述三个字段 | 锁定首帧构图/人物 |
| FL2VA (首尾帧) | 图 1=开头，图 2=结尾 | 先写 首尾对齐句<br>再写中间过程 | 描述从 A 到 B 的过渡 |
| Ref2VA (参考) | 图/视频/音频仅做特征参考 | `subject_definitions`<br>`summary`<br>`retention_analysis`<br>`detailed_description`<br>`overall_soundscape`<br>`non_diegetic_music` | 图/视频不一定是首帧，侧重特征提取（主体/动作/运镜） |"""
    else:
        # Seven short columns now fit the narrow reading area. Exercise real overflow.
        count = 2 if case == "fit" else 8
        rows = [["字段"] * count, ["---"] * count] + [[f"记录{i}"] * count for i in range(13)]
        block = "\n".join("| " + " | ".join(row) + " |" for row in rows)
    text = "前文，继续阅读。\n\n" * 8 + block + "\n\n" + "接着读下一段。\n\n" * 25
    session = dict(id="read", title="滚轮阅读", createdAt="2026-12-18T12:00:00+08:00",
                   updatedAt="2026-12-18T12:00:00+08:00",
                   history=[dict(role="user", content="整理一下"), dict(role="assistant", content=text)],
                   transcript=[dict(label="你", text="整理一下"), dict(label="Qwen", text=text)])
    run.put(data / "sessions.json", dict(version=1, activeId="read", sessions=[session]))


def exercise(client, case, english, report):
    client.resize(1706 if case == "fields" else 920, 860, allow_offscreen=True)
    children = []
    gui.EnumChildWindows(client.hwnd, lambda h, _: children.append(h), None)
    target = next(h for h in children if gui.GetClassName(h) == "InputSiteWindowClass")
    assert proc.GetWindowThreadProcessId(target)[1] == proc.GetWindowThreadProcessId(client.hwnd)[1]
    scale = client.dpi / 96

    def read(action="", value=None):
        return client.req("reading-wheel-state", action, value)

    def place(offset):
        client.req("scroll-transcript-offset", value=str(offset))

    place(0)
    first = read("observe")
    base = first["y"] - first["oy"] - 160
    place(base)
    initial = report["initial"] = read()
    wide = case in ("wide", "code")
    assert initial["selectable"] and not initial["bodyTip"]
    if case != "fields":
        assert (initial["maxLeft"] > .5) == wide, initial
    x = initial["x"] + 26
    steps = report["wheel"] = []

    def turn(y, delta=-120, shift=False, horizontal=False):
        start = read()
        assert start["oy"] < y < start["oy"] + start["oh"]
        px, py = gui.ClientToScreen(client.hwnd, (round(x * scale), round(y * scale)))
        samples = []
        if shift:
            client.req("reading-shift", "down")
        try:
            gui.PostMessage(target, 0x020E if horizontal else 0x020A,
                            ((delta & 0xffff) << 16) | (4 if shift else 0),
                            (px & 0xffff) | ((py & 0xffff) << 16))
            deadline = time.monotonic() + 3
            while time.monotonic() < deadline:
                state = read()
                samples.append((round(state["top"] - start["top"], 3), round(state["left"] - start["left"], 3)))
                if len(samples) >= 6 and len(set(samples[-4:])) == 1:
                    break
            else:
                raise AssertionError(("unstable", samples))
        finally:
            if shift:
                client.req("reading-shift", "up")
        hit = state["innerWheels"] - start["innerWheels"]
        steps.append(dict(y=y, delta=delta, shift=shift, horizontal=horizontal, hit=hit, samples=samples))
        if hit:
            assert hit == 1 and state["shift"] == shift, steps[-1]
        return samples

    expected = "Hold Shift and use the mouse wheel to scroll horizontally" if english else "按住 Shift，用滚轮左右查看"
    dwell = report["dwell"] = {}
    body_y = initial["y"] + min(54, initial["h"] / 2)

    def hover(dx=0):
        moved = time.monotonic()
        hit = client.req("transcript-hover-point", value=f"{x + dx},{body_y}")
        assert hit["sourceInTranscript"], hit
        dwell["route"] = hit["route"]
        dwell["source"] = hit["source"]
        return moved

    def observe(label, seconds, *, show=False):
        start = time.monotonic()
        while True:
            popups = client.req("open-tooltips")["popups"]
            hints = [p for p in popups if p["isOpen"] and any("Shift" in t for t in p["text"])]
            elapsed = time.monotonic() - start
            dwell[label] = dict(seconds=round(elapsed, 3), hints=hints)
            if show and hints:
                assert len(hints) == 1 and expected in hints[0]["text"], dwell
                return
            assert not hints, dwell
            if elapsed >= seconds:
                assert not show, dwell
                return
            time.sleep(.065)

    # Use the same hit-tested pointer route as message copy, never open the
    # content hint from the test. Scrolling underneath a still mouse is not a move.
    hover()
    if wide:
        observe("brief", .75)
        moved = hover(30)
        observe("moving", .72)
        observe("stopped", 1.4, show=True)
        dwell["delay"] = round(time.monotonic() - moved, 3)
        assert 1.1 <= dwell["delay"] < 2.3, dwell
        turn(body_y)
        observe("wheel-dismissed", 1.45)
        place(base)
        hover(12)
        observe("pending", .35)
        turn(body_y)
        observe("interrupted", 1.45)
        place(base)
        hover(22)
        client.req("transcript-body-leave")
        observe("left", 1.4)
        if case == "wide":
            hover()
            observe("reentered", 2, show=True)
            time.sleep(3.25)
            observe("automatic-close", .1)
            hover(18)
            observe("no-repeat", 1.4)
            client.req("transcript-body-leave")
    else:
        observe("fits", 1.45)
        client.req("transcript-body-leave")
    steps.clear()
    y = initial["y"] - 42
    normal = turn(y)
    distance = normal[-1][0]
    assert distance > 0 and not steps[-1]["hit"], steps
    for _ in range(9 if case in ("fields", "wide", "code") else 2):
        points = turn(y)
        assert abs(points[-1][0] - distance) <= 1 and all(abs(dx) < .5 for _, dx in points), steps[-1]
        assert all(b[0] >= a[0] - .5 for a, b in zip(points, points[1:])), steps[-1]
    assert any(s["hit"] for s in steps), steps
    if len(steps) == 10:
        assert not steps[-1]["hit"], steps[-1]
    place(base)
    if case == "fields" and initial["w"] >= 980:
        assert initial["maxLeft"] < .5, initial
    observe("scroll-past", .15)
    if initial["maxLeft"] <= .5:
        assert not initial["help"] and not any(b["tip"] for b in initial["bars"]), initial
        return
    y = initial["y"] + 82
    for shift, horizontal in [(True, False), (False, True)]:
        for direction in [1, -1]:
            points = turn(y, direction * (120 if horizontal else -120), shift, horizontal)
            assert steps[-1]["hit"] and all(abs(dy) < .5 for dy, _ in points) and points[-1][1] * direction > 0, steps[-1]
            if direction == 1:
                assert all(abs(dx) < .5 for _, dx in turn(y, 120)) and steps[-1]["samples"][-1][0] < 0
                place(base)
    bars = [b for b in initial["bars"] if b["visible"]]
    assert len(bars) == (1 if case == "code" else 2) and all(b["tip"] == expected for b in bars), initial
    assert initial["help"] == expected, initial
    for bar in bars:
        place(base + bar["y"] - initial["oy"] - initial["oh"] / 2)
        name = "top-tip" if bar["top"] else "bottom-tip"
        tip = report[name] = read(name)
        assert tip["hit"] and tip["open"] and tip["width"] > 0 and tip["height"] > 0, tip
        assert tip["popup"] and expected in tip["popup"]["text"], tip
        assert not any("Shift" in str(p) for p in client.req("open-tooltips")["popups"] if p["tooltipIsOpen"])
    place(base)
    if case == "wide":
        read("top-bar", "20")
        moved = read()
        assert abs(moved["left"] - 20) < 1 and all(abs(b["value"] - 20) < 1 for b in moved["bars"]), moved
        client.resize(1450, 860)
        fit = report["widened"] = read()
        assert fit["maxLeft"] < .5 and not fit["help"] and not any(b["tip"] for b in fit["bars"]), fit
        client.resize(920, 860)
        again = report["narrowed"] = read()
        assert again["maxLeft"] > .5 and all(b["tip"] == expected for b in again["bars"]), again


def check(exe, output, case, english):
    output.mkdir(parents=True, exist_ok=True)
    report = dict(status="FAIL", sha256=run.sha(exe), case=case, english=english)
    try:
        with tempfile.TemporaryDirectory(dir=output) as root:
            client = run.Client(exe, Path(root), False)
            try:
                client.start(lambda folder: fixture(folder, case, english))
                exercise(client, case, english, report)
                # Use the native selection and its actual text, after the wheel measurements.
                sample = "print" if case in ("code", "wrapped") else "T2VA" if case == "fields" else "记录0"
                report["selected"] = []
                for text in ("继续阅读", sample):
                    result = client.req("select-rich-range", "", text)
                    report["selected"].append(result["selected"])
                    assert result["selected"] == text, result
                report["status"] = "PASS"
            finally:
                client.stop()
    finally:
        run.put(output / "receipt.json", report)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--exe", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--case", choices=["wide", "fields", "code", "wrapped", "fit"], required=True)
    parser.add_argument("--english", action="store_true")
    args = parser.parse_args()
    check(args.exe.resolve(), args.out.resolve(), args.case, args.english)
