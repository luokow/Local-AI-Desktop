"""Native motion regression for the workspace selector and activity drawer.

Use ``--receipt`` to inspect an existing capture without opening the client, or
``--exe ... --out ...`` to make an isolated private-desktop capture.
"""
from pathlib import Path
import argparse
import json
import tempfile
import threading
import time
import traceback

from PIL import Image, ImageChops, ImageStat
import win32gui as gui

# Receipt replay runs in the suite process. Loading the interactive client
# there would change its DPI context and invalidate its display baseline.
def native_frame(hwnd):
    from theme_caption import native_frame as capture_frame
    return capture_frame(hwnd)


# A whole surface must differ materially from both endpoints.  This is the
# same native PrintWindow measurement used by the .44 investigation, with the
# stricter 18% threshold chosen from its .44 (jump) and .45 (slide) receipts.
MIN_ENDPOINT_FRACTION = .18
MAX_ENDPOINT_FRACTION = 1.10
MIN_SURFACE_DIFFERENCE = 2.0
MIN_FRAMES = 10
MIN_CAPTURE_MS = 500
MAX_SAMPLE_GAP_MS = 90


def _frames(state):
    """Return validated samples and frame candidates independent of capture code."""
    try:
        delta = float(state["difference"])
        samples = [(int(ms), float(start), float(end)) for ms, start, end in state["frames"]]
    except (KeyError, TypeError, ValueError) as error:
        raise AssertionError(f"malformed motion state: {error}") from error
    if delta < MIN_SURFACE_DIFFERENCE:
        raise AssertionError(f"surface change {delta:.3f} is too small to distinguish a whole-card motion")
    if not samples:
        raise AssertionError("empty motion capture")
    if len(samples) < MIN_FRAMES or samples[-1][0] - samples[0][0] < MIN_CAPTURE_MS:
        raise AssertionError(f"capture is too short or sparse ({len(samples)} frames, {samples[-1][0] - samples[0][0]}ms)")
    gaps = [later[0] - earlier[0] for earlier, later in zip(samples, samples[1:])]
    if max(gaps, default=MAX_SAMPLE_GAP_MS + 1) > MAX_SAMPLE_GAP_MS:
        raise AssertionError(f"sampling gap {max(gaps)}ms can skip the motion")
    return delta, [sample for sample in samples if
                   sample[1] > MIN_ENDPOINT_FRACTION * delta and
                   sample[2] > MIN_ENDPOINT_FRACTION * delta and
                   max(sample[1], sample[2]) < MAX_ENDPOINT_FRACTION * delta]


def assess_receipt(receipt):
    """Return observable failures; suitable for offline receipt regression checks."""
    failures = []
    if receipt.get("status") != "CAPTURED":
        return [f"capture status is {receipt.get('status')!r}"]
    states = receipt.get("states")
    if not isinstance(states, dict):
        return ["receipt has no states map"]
    for surface in ("navigation", "drawer"):
        for enabled in (True, False):
            name = f"{surface}-{enabled}"
            state = states.get(name)
            if not isinstance(state, dict):
                failures.append(f"missing {name}")
                continue
            try:
                _, middle = _frames(state)
            except AssertionError as error:
                failures.append(f"{name}: {error}")
                continue
            if enabled and not middle:
                failures.append(f"{name}: no whole-surface intermediate frame")
            if not enabled and middle:
                failures.append(f"{name}: motion remained when disabled")
    return failures


def assert_receipt(receipt):
    failures = assess_receipt(receipt)
    if failures:
        raise AssertionError("; ".join(failures))


def _focus_only(frame, end, prompt, stroke):
    # On focus WinUI repaints the prompt and the editor's single thin
    # vertical outline. Both tool rows must already be pixel-identical to
    # the settled editor. Do not excuse any other moving surface.
    if not prompt:
        return False
    difference = ImageChops.difference(frame, end)
    if difference.crop(prompt).getbbox() is None:
        return False
    difference.paste((0, 0, 0), prompt)
    rest = difference.getbbox()
    return rest is None or (rest[2] - rest[0] <= stroke and rest[2] <= prompt[0])


def assess_video_studio_motion_pair(enabled_state, disabled_state):
    """Assess two captures from the real Video home -> studio entry action.

    This is deliberately separate from the navigation receipt: callers such as
    ``prototype_acceptance.py`` can seed their own home state and store these
    records in a broader receipt without making the historical navigation and
    drawer contract depend on the new landing transition.
    """
    failures = []
    for motion_enabled, state in ((True, enabled_state), (False, disabled_state)):
        label = f"video-studio-{motion_enabled}"
        if not isinstance(state, dict):
            failures.append(f"{label}: missing capture state")
            continue
        if state.get("errors"):
            failures.append(f"{label}: final UI error: {state['errors']}")
        if not state.get("endedInStudio"):
            failures.append(f"{label}: BeginVideoStudio did not reach the editor")
        try:
            _, middle = _frames(state)
        except AssertionError as error:
            failures.append(f"{label}: {error}")
            continue
        if motion_enabled and "reveal" in state and len(reveal_frames(state["reveal"])) < 2:
            failures.append(f"{label}: studio did not expand from the landing card")
        if motion_enabled and not middle:
            failures.append(f"{label}: no whole-surface intermediate frame")
        if not motion_enabled and any(ms not in state.get("focusOnly", []) for ms, _, _ in middle):
            failures.append(f"{label}: motion remained when disabled")
    return failures


def assert_video_studio_motion_pair(enabled_state, disabled_state):
    """Raise one useful assertion when either motion preference violates its contract."""
    failures = assess_video_studio_motion_pair(enabled_state, disabled_state)
    if failures:
        raise AssertionError("; ".join(failures))


def _difference(left, right):
    return round(sum(ImageStat.Stat(ImageChops.difference(left, right)).mean) / 3, 3)


from contextlib import contextmanager


@contextmanager
def _region(client, box, window):
    # Allocate native buffers once and copy only the measured region.
    import ctypes, win32ui
    from PIL import Image
    from contextlib import ExitStack
    x0,y0,x1,y1=box
    w,h=window[2]-window[0],window[3]-window[1]
    with ExitStack() as resources:
        dc=gui.GetWindowDC(client.hwnd)
        resources.callback(gui.ReleaseDC,client.hwnd,dc)
        src=win32ui.CreateDCFromHandle(dc)
        resources.callback(src.DeleteDC)
        def target(width,height):
            dst=src.CreateCompatibleDC()
            resources.callback(dst.DeleteDC)
            bm=win32ui.CreateBitmap()
            bm.CreateCompatibleBitmap(src,width,height)
            resources.callback(gui.DeleteObject,bm.GetHandle())
            old=dst.SelectObject(bm)
            resources.callback(dst.SelectObject,old)
            return dst,bm
        surface,canvas=target(w,h)
        roi,bitmap=target(x1-x0,y1-y0)
        def capture():
            if not ctypes.windll.user32.PrintWindow(ctypes.c_void_p(int(client.hwnd)),ctypes.c_void_p(int(surface.GetSafeHdc())),2):
                raise RuntimeError('PrintWindow failed')
            roi.BitBlt((0,0),(x1-x0,y1-y0),surface,(x0,y0),0xcc0020)
            return Image.frombytes('RGB',(x1-x0,y1-y0),bitmap.GetBitmapBits(True),'raw','BGRX',0,1)
        yield capture


def _sample(client, control, name, out, states):
    """Capture one user-visible control transition using the .44 native ROI method."""
    rects = client.req("rects")
    bounds, scale = rects["bounds"], rects["scale"]
    width, height = gui.GetClientRect(client.hwnd)[2:]
    if control == "VideoModeItem":
        first, last = bounds["ChatModeItem"], bounds["HanhuaModeItem"]
        roi = (first["x"] * scale, first["y"] * scale,
               (last["x"] + last["w"]) * scale, (first["y"] + first["h"]) * scale)
    else:
        # This deliberately covers the panel, not its label, so focus/text repaint
        # alone cannot be interpreted as the drawer moving.
        roi = (width * .70, height * .21, width * .94, height * .91)
    origin, window = gui.ClientToScreen(client.hwnd, (0, 0)), gui.GetWindowRect(client.hwnd)
    box = tuple(round(value + origin[index % 2] - window[index % 2]) for index, value in enumerate(roi))
    with _region(client, box, window) as capture:
        time.sleep(.34)
        before, errors = capture(), []

        def click():
            try:
                client.req("click", control)
            except BaseException:
                errors.append(traceback.format_exc())

        action = threading.Thread(target=click)
        started = time.perf_counter()
        action.start()
        images = []
        while time.perf_counter() - started < .88 or action.is_alive():
            image = capture()
            images.append((round(1000 * (time.perf_counter() - started)), image))
            time.sleep(.003)
        action.join()
        if errors:
            raise AssertionError(errors)
        after = capture()
    delta = _difference(before, after)
    states[name] = {"difference": delta,
                    "frames": [(ms, _difference(image, before), _difference(image, after)) for ms, image in images]}
    before.save(out / f"{name}-start.png")
    after.save(out / f"{name}-end.png")
    if delta > 0:
        chosen = max(range(len(images)), key=lambda i: min(states[name]["frames"][i][1:]))
        for i in range(max(0, chosen - 1), min(len(images), chosen + 2)):
            ms, image = images[i]
            image.save(out / f"{name}-{ms}ms.png")


def _capture_action(client, box, window, action, duration=.88, reduce=1, *, preserve_start=False):
    with _region(client, box, window) as grab:
        def capture():
            return grab().reduce(reduce) if reduce > 1 else grab()
        time.sleep(.20)
        before, click_errors = capture(), []

        def click():
            nonlocal ended
            try:
                action()
            except BaseException:
                click_errors.append(traceback.format_exc())
            finally:
                # PrintWindow can block across the entire click. Count the
                # settling interval from completion on the action thread.
                ended = time.perf_counter()

        worker = threading.Thread(target=click)
        started = ended = time.perf_counter()
        worker.start()
        images = []
        while time.perf_counter() - started < duration or worker.is_alive() or time.perf_counter() - ended < .56:
            # Folder confirmation can take longer than a click. Retain the
            # frames adjacent to the task, not an unbounded queue of bitmaps.
            # The six-tab cycle uses a cropped strip and requires every visit.
            # A trailing buffer can drop the first visit on fast captures.
            if preserve_start:
                if len(images) >= 192:
                    worker.join()
                    raise AssertionError("tab cycle exceeded its 192-frame capture budget")
            elif len(images) >= 64:
                del images[0]
            image = capture()
            images.append((round(1000 * (time.perf_counter() - started)), image))
            time.sleep(.003)
        worker.join()
        if click_errors:
            raise AssertionError(click_errors)
        after = capture()
    return before, images, after


def _reveal(images, before, after, middle, outside):
    """A reveal settles the submitted strip before the far edge of the editor."""
    def strip(im, span):
        return im.crop((0, round(im.height * span[0]), im.width, round(im.height * span[1])))
    def distances(im):
        return [_difference(strip(im, bounds), strip(after, bounds)) for bounds in (middle, outside)]
    center, edge = distances(before)
    if min(center, edge) < MIN_SURFACE_DIFFERENCE:
        raise AssertionError("transition has no distinguishable source/target")
    rows = []
    for ms, image in images:
        a, b = distances(image)
        rows.append([ms, round(a / center, 3), round(b / edge, 3)])
    return rows


def reveal_frames(rows):
    return [ms for ms, inside, outside in rows if inside < .30 and outside > .60]


def _card_edges(images, bounds, scale, start, end):
    # The Orbit fixture has a light rim. Sample through a text-free horizontal
    # strip, excluding both the resize handle and the left-hand draft text.
    x, width = bounds["x"], bounds["w"]
    left, right = (round((x + fraction * width) * scale) for fraction in (.27, .43))
    rows = []
    for ms, im in images:
        strip = im.crop((left, 0, right, im.height)).convert("L")
        data = strip.resize((1, im.height), Image.Resampling.BOX).tobytes()
        lo, hi = round((start - 5) * scale), round((end + 5) * scale)
        edge = next((y for y in range(lo, hi) if data[y] - data[y - 4] >= 11), None)
        rows.append([ms, None if edge is None else round(edge / scale, 1)])
    return rows


def capture_home_action(client, out, name, action, references=None):
    frame = client.req("rects")
    host = frame["bounds"]["WorkspaceLayoutHost"]
    card = frame["bounds"]["StudioHomeCard" if name == "hanhua" else "ChatComposerSurface"]
    origin, window = gui.ClientToScreen(client.hwnd,(0,0)), gui.GetWindowRect(client.hwnd)
    area = (host["x"], host["y"], host["x"] + host["w"], host["y"] + host["h"])
    if name == "cycle":
        # Native paint covers the window. Copy only the card and surrounding
        # rows on rapid switches, leaving time to capture the next frame.
        area = (area[0], max(area[1], card["y"] - 76), area[2], min(area[3], card["y"] + card["h"] + 58))
    scale = frame["scale"]
    box = tuple(round(value*scale + origin[i%2] - window[i%2]) for i, value in enumerate(area))
    before, images, after = _capture_action(client, box, window, action, 1.32 if name == "cycle" else 1.18,
                                            reduce=2 if name == "hanhua" else 1, preserve_start=name == "cycle")
    final = client.req("rects")["bounds"]
    before.save(out / f"{name}-start.png")
    after.save(out / f"{name}-end.png")
    if name == "hanhua":
        start = (card["y"] - host["y"]) / host["h"]
        height = card["h"] / host["h"]
        rows = _reveal(images, before, after, (start + .08*height, start + .65*height), (.85,.97))
        middle = reveal_frames(rows)
    else:
        start = card["y"] - area[1]
        end = final["ChatComposerSurface"]["y"] - area[1]
        rows = _card_edges(images, dict(card, x=card["x"] - host["x"]), scale, start, end)
        if name == "cycle":
            # For tab changes the rim must stay present on every sampled frame.
            middle = [ms for ms, y in rows if y is None or abs(y - start) > 2]
            if not middle:
                middle = [rows[len(rows)//2][0]]
        else:
            middle = [ms for ms, y in rows if y is not None and start + 8 < y < end - 8]
    times = middle if middle else [images[len(images)//2][0]]
    chosen = times[len(times)//2]
    index = next(i for i,(ms,_) in enumerate(images) if ms == chosen)
    for ms, im in images[max(0,index-1):index+2]:
        im.save(out / f"{name}-middle-{ms}ms.png")
    if len(rows) < MIN_FRAMES or rows[-1][0] - rows[0][0] < MIN_CAPTURE_MS:
        raise AssertionError(f"{name}: sparse capture")
    visited = []
    if name == "cycle":
        # Check what appeared during rapid switching without pausing the UI
        # thread to walk the visual tree between clicks.
        samples = {key: image.crop(box).reduce(3) for key, image in references.items()}
        cutoff = min(_difference(a,b) for k,a in samples.items() for j,b in samples.items() if k != j) * .45
        for ms, image in images:
            small = image.reduce(3)
            delta, page = min((_difference(small, ref), k) for k, ref in samples.items())
            if delta < cutoff and (not visited or visited[-1][1] != page):
                visited.append([ms, page])
        if [page for _,page in visited] not in (
                ["Chat","Video","Hanhua","Video","Chat","Hanhua","Chat"],
                ["Video","Hanhua","Video","Chat","Hanhua","Chat"]):
            raise AssertionError(f"did not see all six tab switches: {visited}")
        if any(y is None or abs(y - start) > 2 for _,y in rows):
            raise AssertionError(f"card jumps or fades between tabs: {start} -> {rows}")
        if max(ms - last for (last,_),(ms,_) in zip(rows,rows[1:])) > MAX_SAMPLE_GAP_MS:
            raise AssertionError(f"interrupted tab sampling: {rows}")
    else:
        if len(middle) < 3 or not any(b-a <= MAX_SAMPLE_GAP_MS for a,b in zip(middle,middle[1:])):
            raise AssertionError(f"{name}: missing card-to-task movement: {rows}")
        if name == "chat":
            positions = [y for _,y in rows if y is not None]
            if (end-start < 35 or min(positions) > start+3 or max(positions) < end-3
                    or any(b < a-3 for a,b in zip(positions,positions[1:]))):
                raise AssertionError(f"chat editor did not move smoothly to the working column: {rows}")
    return dict(rows=rows, intermediate=middle if name != "cycle" else [], stable=name=="cycle", visited=visited)


def _return_positions(images, after, button, host):
    """Track the actual landing action at its screen x. A plain fade stays at home."""
    scale = after.height / host["h"]
    x = round((button["x"] - host["x"]) * scale)
    y = round((button["y"] - host["y"]) * scale)
    width, height = round(button["w"] * scale), round(button["h"] * scale)
    def strip(im):
        return im.crop((x, 0, x + width, im.height)).resize((32, im.height), Image.Resampling.BOX)
    target = strip(after).crop((0, y, 32, y + height))
    rows = []
    for ms, image in images:
        surface = strip(image)
        def distance(t):
            delta = ImageChops.difference(surface.crop((0, t, 32, t + height)), target)
            return delta.convert("L").resize((1, 1), Image.Resampling.BOX).getpixel((0, 0))
        score, top = min((distance(t), t) for t in range(max(0, y - 8), image.height - height + 1))
        rows.append([ms, round(top / scale, 1), round((top + height) / scale, 1)] if score <= 10
                    else [ms, None, None])
    return rows


def _return_steps(rows):
    home = rows[-1][1]
    return [ms for ms, top, _ in rows if top is not None and top > home + 5]


def assert_studio_return(state):
    rows = state["positions"]
    if (state["control"] != "NewSessionButton" or not state["settled"]
            or len(rows) < MIN_FRAMES or rows[-1][0] - rows[0][0] < MIN_CAPTURE_MS
            or rows[-1][1] is None or any(not 0 < b[0] - a[0] <= MAX_SAMPLE_GAP_MS
                                          for a, b in zip(rows, rows[1:]))):
        raise AssertionError(f"missing or interrupted return capture: {rows}")
    steps = _return_steps(rows)
    if steps != state["intermediate"]:
        raise AssertionError("return positions do not match the reported frames")
    if not state["enabled"]:
        delta, _ = _frames(state)
        if steps or any(min(first, last) > MIN_ENDPOINT_FRACTION * delta for _, first, last in state["frames"]):
            raise AssertionError("disabled motion still animates the return")
        return
    positions = [(ms, top) for ms, top, _ in rows if top is not None]
    moving = [(ms, y) for ms, y in positions if ms in steps]
    if (len(moving) < 3 or moving[0][1] - moving[-1][1] < 20
            or any(b > a + 3 or t - s > MAX_SAMPLE_GAP_MS for (s, a), (t, b) in zip(positions, positions[1:]))
            or sum(a - b > 2 for (_, a), (_, b) in zip(moving, moving[1:])) < 2):
        raise AssertionError(f"{state['page']}: no continuous movement back to the landing card: {rows}")


def capture_studio_return(client, out, page, enabled):
    """Observe New from a real task. The caller continues on the same workspace's home."""
    task, action = {"video": ("VideoPromptInput", "BeginVideoStudio"),
                    "hanhua": ("HanhuaPickFolderSurface", "BeginHanhuaStudio")}[page]
    frame = client.req("rects")
    bounds = frame["bounds"]
    if task not in bounds or "NewSessionButton" not in bounds or action in bounds:
        raise AssertionError(f"{page}: not in a visible task")
    import landing_continuity as landing
    import run
    result = dict(page=page, enabled=enabled, control="NewSessionButton")
    errors = landing.check_pointer_targets(client, frame, ["NewSessionButton"], "task", result)
    if errors:
        raise AssertionError(errors)
    host = bounds["WorkspaceLayoutHost"]
    origin, window = gui.ClientToScreen(client.hwnd, (0, 0)), gui.GetWindowRect(client.hwnd)
    area = (host["x"], host["y"], host["x"] + host["w"], host["y"] + host["h"])
    box = tuple(round(v * frame["scale"] + origin[i%2] - window[i%2]) for i, v in enumerate(area))
    before, images, after = _capture_action(client, box, window,
        lambda: client.req("click", "NewSessionButton"), reduce=2)
    home = client.req("rects")
    final = home["bounds"]
    name = f"{page}-return-{enabled}"
    before.save(out / f"{name}-start.png")
    after.save(out / f"{name}-end.png")
    rows = _return_positions(images, after, final[action], host)
    middle = _return_steps(rows) if rows[-1][1] is not None else []
    pivot = middle[len(middle)//2] if middle else images[len(images)//2][0]
    i = next(i for i, (ms, _) in enumerate(images) if ms == pivot)
    for ms, image in images[max(0, i-1):i+2]:
        image.save(out / f"{name}-middle-{ms}ms.png")
    controls = ["StudioHomePrompt" if page == "video" else "HomeGameKind", action]
    errors = landing.check_pointer_targets(client, home, controls, "home", result)
    result.update(positions=rows, intermediate=middle,
                  settled="StudioHomeCard" in final and task not in final and not errors)
    if not enabled:
        result.update(difference=_difference(before, after),
                      frames=[[ms, _difference(im, before), _difference(im, after)] for ms, im in images])
    run.put(out / f"{name}.json", result)
    assert_studio_return(result)
    return result


def capture_video_studio_transition(client, out: Path, *, motion_enabled: bool,
                                    name: str | None = None):
    """Capture the real ``BeginVideoStudio`` landing transition.

    The caller must have selected video and prepared a fresh shared landing
    page.  This helper intentionally does not toggle preferences or create a
    session: the caller owns those preconditions.  It writes the start, chosen
    middle, and end frames to ``out`` and returns a JSON-serializable state for
    :func:`assert_video_studio_motion_pair`.
    """
    out.mkdir(parents=True, exist_ok=True)
    name = name or f"video-studio-{motion_enabled}"
    before_bounds = client.req("rects")["bounds"]
    if "BeginVideoStudio" not in before_bounds:
        raise AssertionError("BeginVideoStudio is unavailable; capture must begin on the video landing page")
    host = before_bounds.get("WorkspaceLayoutHost") or before_bounds["BeginVideoStudio"]
    scale = client.req("rects")["scale"]
    origin, window = gui.ClientToScreen(client.hwnd, (0, 0)), gui.GetWindowRect(client.hwnd)
    roi = ((host["x"] + .62 * host["w"]) * scale, (host["y"] + .16 * host["h"]) * scale,
           (host["x"] + .96 * host["w"]) * scale, (host["y"] + .88 * host["h"]) * scale)
    box = tuple(round(value + origin[index % 2] - window[index % 2]) for index, value in enumerate(roi))
    before, images, after = _capture_action(client, box, window,
        lambda: client.req("click", "BeginVideoStudio"))
    final_bounds = client.req("rects")["bounds"]
    errors = []
    # Details is only made visible for a real error. A model that is not yet
    # running is not an entry error, so it must remain valid here.
    if "VideoErrorDetailsButton" in final_bounds:
        errors.append("VideoErrorDetailsButton is visible")
    if "ErrorDialog" in final_bounds:
        errors.append("ErrorDialog is visible")
    prompt = final_bounds.get("VideoPromptInput")
    if prompt:
        x = prompt["x"] * scale + origin[0] - window[0] - box[0]
        y = prompt["y"] * scale + origin[1] - window[1] - box[1]
        prompt = (max(0, round(x)-2), max(0, round(y)-2),
                  min(after.width, round(x + prompt["w"] * scale)+2),
                  min(after.height, round(y + prompt["h"] * scale)+2))
    state = {
        "prompt": prompt,
        "focusOnly": [ms for ms, image in images if not motion_enabled
                      and _focus_only(image, after, prompt, max(1, round(scale)))],
        "difference": _difference(before, after),
        "frames": [(ms, _difference(image, before), _difference(image, after)) for ms, image in images],
        "endedInStudio": "VideoPromptInput" in final_bounds and "VideoPreviewSurface" in final_bounds,
        "errors": errors,
        "control": "BeginVideoStudio",
        "motionEnabled": motion_enabled,
        "reveal": _reveal(images, before, after, (.45,.62), (.84,.98)),
    }
    before.save(out / f"{name}-start.png")
    after.save(out / f"{name}-end.png")
    if images:
        chosen = max(range(len(images)), key=lambda i: min(state["frames"][i][1:]))
        for ms, frame in images[max(0,chosen-1):chosen+2]:
            frame.save(out / f"{name}-middle-{ms}ms.png")
    return state


def capture(exe, out):
    import operations
    import run
    out.mkdir(parents=True, exist_ok=False)
    states = {}
    receipt = {"status": "RUNNING", "method": "Native WinUI PrintWindow, private test desktop",
               "sha": run.sha(exe), "states": states}
    with tempfile.TemporaryDirectory(prefix="navigation-motion-", ignore_cleanup_errors=True) as folder:
        client = run.Client(exe, Path(folder), False, history=True)
        try:
            def seed(root):
                run.put(root / "local-chat/data/appearance.json",
                        {"PaletteId": "folio", "IconId": "folio", "ArtworkId": "folio", "Placement": "header"})
            client.start(configure=seed)
            operations.wait_for_workspace(client)
            client.resize(960, 720, allow_offscreen=True)
            for enabled in (True, False):
                client.click("ChatModeItem")
                client.click("SettingsButton")
                client.click("AppearanceSettingsSectionItem")
                if client.toggle_state("AppearanceMotionToggle")["isOn"] != enabled:
                    client.toggle("AppearanceMotionToggle")
                if client.toggle_state("AppearanceMotionToggle")["isOn"] != enabled:
                    raise AssertionError("AppearanceMotionToggle did not retain requested state")
                client.click("CloseSettingsButton")
                client.select("SessionPicker", "chat-history")
                client.click("VideoModeItem")
                client.click("ChatModeItem")
                _sample(client, "VideoModeItem", f"navigation-{enabled}", out, states)
                client.click("ChatModeItem")
                if "ClipReplyButton" not in client.req("rects")["bounds"]:
                    raise AssertionError("ClipReplyButton is unavailable")
                _sample(client, "ClipReplyButton", f"drawer-{enabled}", out, states)
                if "ActivityDrawerRestoreClip" not in client.req("rects")["bounds"]:
                    raise AssertionError("activity drawer did not open")
                client.click("OpenClipsButton")
                if "ActivityDrawerRestoreClip" in client.req("rects")["bounds"]:
                    raise AssertionError("activity drawer did not close")
            receipt["status"] = "CAPTURED"
            assert_receipt(receipt)
        except Exception:
            receipt["status"] = "FAIL"
            receipt["error"] = traceback.format_exc()
            raise
        finally:
            client.stop()
            run.put(out / "receipt.json", receipt)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--exe", type=Path)
    parser.add_argument("--out", type=Path)
    parser.add_argument("--receipt", type=Path, help="offline: assess an existing receipt")
    args = parser.parse_args()
    if args.receipt:
        if args.exe or args.out:
            parser.error("--receipt is offline-only; do not combine it with --exe/--out")
        receipt = json.loads(args.receipt.read_text(encoding="utf-8"))
        assert_receipt(receipt)
        print("PASS", args.receipt)
        return
    if not args.exe or not args.out:
        parser.error("--exe and --out are required for a native capture")
    capture(args.exe, args.out)
    print("PASS", args.out / "receipt.json")


if __name__ == "__main__":
    main()
