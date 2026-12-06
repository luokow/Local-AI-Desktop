"""Exercise every Settings page across real window widths on a private desktop.

The acceptance contract is deliberately geometric instead of screenshot-baseline
based: all coordinates are transformed from the same XAML root.  A capped
settings column is acceptable only when its unused left and right workspace is
balanced; wide reading must materially increase the usable column on a viewport
where room exists.
"""

import argparse
from pathlib import Path
import tempfile
import time
import traceback

import run
from operations import wait_for_workspace


PAGES = (
    ("general", "GeneralSettingsSectionItem", "StartupSettingsExpander"),
    ("text", "TextSettingsSectionItem", "TextModelProfileSetting"),
    ("video", "VideoSettingsSectionItem", "VideoModelProfileSetting"),
    ("hanhua", "HanhuaSettingsSectionItem", "HanhuaDefaultEngineSetting"),
    ("reading", "ReadingSettingsSectionItem", "ReadingBodyFontSizeSetting"),
    ("appearance", "AppearanceSettingsSectionItem", "CurrentAppearancePreview"),
    ("starter", "StarterSettingsSectionItem", "StarterModulePicker"),
)

WIDE_VIEWPORT = (1700, 920)
NARROW_VIEWPORT = (500, 720)
LAYOUT_TOLERANCE = 5
WIDE_READING_DELTA = 120
STANDARD_WIDE_DELTA = 240
GENERAL_ONLY_CONTROLS = (
    "StartupSettingsExpander",
    "ShowChatWorkspace",
    "ShowVideoWorkspace",
    "ShowHanhuaWorkspace",
    "WorkspaceRecentCount",
    "SessionSortModeSetting",
    "ChatCtrlEnterSetting",
    "VideoCtrlEnterSetting",
)


def right(rect):
    return rect["x"] + rect["w"]


def contains(outer, inner, tolerance=LAYOUT_TOLERANCE):
    return (inner["x"] >= outer["x"] - tolerance
            and inner["y"] >= outer["y"] - tolerance
            and right(inner) <= right(outer) + tolerance
            and inner["y"] + inner["h"] <= outer["y"] + outer["h"] + tolerance)


def require_rect(value, label):
    if not isinstance(value, dict):
        raise AssertionError(f"{label} is not visible")
    return value


def settings_layout(client):
    return client.req("settings-layout")


def open_settings(client):
    if "CloseSettingsButton" not in client.req("rects")["bounds"]:
        client.click("SettingsButton")


def select_page(client, selector, representative):
    client.click(selector)
    client.req("scroll-into-view", representative, "center")
    # The scroll request is asynchronous on short pages; retain a bounded
    # observable wait rather than using an arbitrary long sleep.
    deadline = time.monotonic() + 4
    while time.monotonic() < deadline:
        bounds = client.req("rects")["bounds"]
        if representative in bounds:
            return bounds
        time.sleep(.08)
    raise AssertionError(f"{representative} did not become visible")


def wait_for_settled_bounds(client, identifier):
    """Avoid capturing a XAML transition frame after expanding General."""
    deadline = time.monotonic() + 4
    previous = None
    stable_samples = 0
    while time.monotonic() < deadline:
        rect = client.req("rects")["bounds"].get(identifier)
        if rect is None:
            stable_samples = 0
        elif rect == previous:
            stable_samples += 1
            if stable_samples >= 3:
                # Layout equality alone can arrive one compositor frame before
                # glyph painting; cross that frame before RenderTargetBitmap.
                time.sleep(.35)
                return rect
        else:
            previous = rect
            stable_samples = 0
        time.sleep(.12)
    raise AssertionError(f"{identifier} did not settle after expansion")


def layout_snapshot(client, section, representative):
    bounds = select_page(client, section, representative)
    layout = settings_layout(client)
    required = ("window", "workspace", "pageColumn", "header", "title", "tabs", "contentViewport", "content")
    items = {name: require_rect(layout.get(name), f"{section} {name}") for name in required}
    tab = require_rect(bounds.get(section), f"{section} tab")
    item = require_rect(bounds.get(representative), f"{section} representative setting")
    return {
        "layout": items,
        "tab": tab,
        "representative": item,
        "generalOnlyVisible": {identifier: identifier in bounds for identifier in GENERAL_ONLY_CONTROLS},
    }


def assert_snapshot(label, page, sample, errors):
    layout = sample["layout"]
    workspace, column = layout["workspace"], layout["pageColumn"]
    header, title, tabs = layout["header"], layout["title"], layout["tabs"]
    viewport, content = layout["contentViewport"], layout["content"]
    tab, representative = sample["tab"], sample["representative"]

    def check(condition, message):
        if not condition:
            errors.append(f"{label}/{page}: {message}")

    for name, rect in (("page column", column), ("header", header), ("title", title),
                       ("tabs", tabs), ("content viewport", viewport), ("representative", representative)):
        check(contains(workspace, rect), f"{name} is clipped by settings workspace: {rect}")
    check(contains(header, title), "page title leaves header")
    check(contains(header, tabs), "section tabs leave header")
    check(contains(tabs, tab), "selected section tab leaves tab strip")
    check(contains(viewport, representative), "visible representative setting leaves content viewport")

    # This is intentionally measured from the live window, not just the XAML
    # tree: the v1.0.6 defect rendered the startup expander in text/video/
    # hanhua despite it being one logical preference group.
    general_only = sample["generalOnlyVisible"]
    for identifier, visible in general_only.items():
        expected = page == "general"
        check(visible == expected,
              f"{identifier} visibility is {visible}; General-only expected {expected}")

    # `SettingsCardStack` is vertically larger than its viewport, so its vertical
    # bounds are intentionally not compared.  Its horizontal span is the actual
    # content span users see after scrolling to each representative setting.
    check(content["x"] >= workspace["x"] - LAYOUT_TOLERANCE
          and right(content) <= right(workspace) + LAYOUT_TOLERANCE,
          "content exceeds settings workspace horizontally")
    left_gutter = content["x"] - workspace["x"]
    right_gutter = right(workspace) - right(content)
    check(abs(left_gutter - right_gutter) <= LAYOUT_TOLERANCE,
          f"content is one-sided (left={left_gutter:.1f}, right={right_gutter:.1f})")
    header_center = header["x"] + header["w"] / 2
    content_center = content["x"] + content["w"] / 2
    workspace_center = workspace["x"] + workspace["w"] / 2
    check(abs(header_center - workspace_center) <= LAYOUT_TOLERANCE,
          "header is not centered in settings workspace")
    check(abs(content_center - workspace_center) <= LAYOUT_TOLERANCE,
          "content is not centered in settings workspace")


def sample_pages(client, label, out, errors, *, capture_video=False):
    result = {}
    for page, section, representative in PAGES:
        sample = layout_snapshot(client, section, representative)
        assert_snapshot(label, page, sample, errors)
        result[page] = sample
        if label == "ordinary" and page == "general":
            # Keep an ordinary-window visual witness for the one shared page;
            # geometry remains measured before expansion so every page uses the
            # same representative-item contract.
            client.expand("StartupSettingsExpander")
            wait_for_settled_bounds(client, "StartupPageSetting")
            client.shot(out / "ordinary-general-settings.png")
        if capture_video and page == "video":
            client.shot(out / "maximized-video-settings.png")
    return result


def verify_tab_interaction(client, label, errors):
    """Exercise both ends through the normal automation activation path."""
    first_page, first_tab, first_representative = PAGES[0]
    last_page, last_tab, last_representative = PAGES[-1]
    first = layout_snapshot(client, first_tab, first_representative)
    first_selected = client.req("settings-layout").get("selectedTab")
    last = layout_snapshot(client, last_tab, last_representative)
    last_selected = client.req("settings-layout").get("selectedTab")
    if first_selected != first_tab:
        errors.append(f"{label}: first tab did not select through normal interaction ({first_selected!r})")
    if last_selected != last_tab:
        errors.append(f"{label}: last tab did not select through normal interaction ({last_selected!r})")
    return {
        "first": {"page": first_page, "selected": first_selected, "representative": first["representative"]},
        "last": {"page": last_page, "selected": last_selected, "representative": last["representative"]},
    }


def verify_settings_order(client, label, errors, *, screenshots=None):
    # Measure each freshly opened tab before scrolling to any individual field.
    # The ordinary 1.0.7 window put both the prompt editor and Save below the
    # viewport, and put the whole-page reset beside the unrelated height action.
    order = {
        "Reading": ("ReadingBodyFontSizeSetting", "RestoreAutomaticInputHeightButton",
                    "ResetWorkspaceLayoutButton", "ResetReadingLayoutButton"),
        "Appearance": ("AppearancePresetPine", "AppearanceArtworkPicker", "AppearanceIconPicker",
                       "WorkspaceArtworkWorkspacePicker", "AppearanceStyleManagerExpander"),
        "Starter": ("StarterModulePicker", "StarterModulePromptSetting", "SaveStarterModuleButton",
                    "StarterPinnedSetting", "StarterOrderList"),
    }
    positions = {}
    for page, controls in order.items():
        client.click(page + "SettingsSectionItem")
        first = controls[0]
        wait_for_settled_bounds(client, first)
        bounds = client.req("rects")["bounds"]
        viewport = settings_layout(client)["contentViewport"]
        measured = {key: require_rect(bounds.get(key), key) for key in controls}
        for earlier, later in zip(controls, controls[1:]):
            if measured[earlier]["y"] + measured[earlier]["h"] > measured[later]["y"] + LAYOUT_TOLERANCE:
                errors.append(f"{label}/{page}: {earlier} must precede {later}")
        if page == "Starter" and label == "ordinary":
            for control in ("StarterModulePromptSetting", "SaveStarterModuleButton"):
                if not contains(viewport, measured[control]):
                    errors.append(f"{label}/{page}: {control} is not on the opening screen")
        positions[page] = {"controls": measured, "viewport": viewport}
        if screenshots is not None:
            client.shot(screenshots / f"ordinary-{page.lower()}-settings.png")
    return positions


def verify_tab_density(client, label, expected, errors):
    layout = settings_layout(client)
    labels = layout.get("tabLabels") or {}
    actual = {key: labels.get(key) for _, key, _ in PAGES}
    if actual != expected:
        errors.append(f"{label}: tab labels do not match expected density: {actual}")
    return actual


def wide_enabled(client):
    open_settings(client)
    select_page(client, "ReadingSettingsSectionItem", "WideSettingsSetting")
    return client.toggle_state("WideSettingsSetting")["isOn"]


def set_wide_reading(client, expected):
    current = wide_enabled(client)
    if current != expected:
        changed = client.toggle("WideSettingsSetting")
        if changed.get("isOn") is not expected:
            raise AssertionError(f"wide-reading toggle stayed {changed}")


def inspect(exe, out, receipt):
    name = "LocalAISettingsLayout" + run.uuid.uuid4().hex[:8]
    desktop = run.svc.CreateDesktop(name, 0, run.con.MAXIMUM_ALLOWED, None)
    errors = receipt["errors"]
    try:
        with tempfile.TemporaryDirectory(prefix="localai-settings-layout-", ignore_cleanup_errors=True) as temp:
            client = run.Client(exe, Path(temp), False, desktop=(name, desktop))
            try:
                client.start()
                wait_for_workspace(client)
                client.resize(960, 740)
                open_settings(client)
                set_wide_reading(client, False)
                receipt["states"]["ordinary"] = sample_pages(client, "ordinary", out, errors)
                receipt["states"]["ordinarySettingsOrder"] = verify_settings_order(client, "ordinary", errors, screenshots=out)
                receipt["states"]["ordinaryTabInteraction"] = verify_tab_interaction(client, "ordinary", errors)

                # Windows system maximize is a distinct state from an artificially large
                # viewport and therefore remains a separate sample.
                client.resize("maximize", 0)
                receipt["states"]["systemMaximized"] = sample_pages(
                    client, "system-maximized", out, errors, capture_video=True)

                client.resize("restore", 0)
                restored = sample_pages(client, "restored", out, errors)
                receipt["states"]["restored"] = restored
                ordinary = receipt["states"]["ordinary"]["reading"]["layout"]["window"]
                restored_window = restored["reading"]["layout"]["window"]
                if abs(ordinary["w"] - restored_window["w"]) > LAYOUT_TOLERANCE or abs(ordinary["h"] - restored_window["h"]) > LAYOUT_TOLERANCE:
                    errors.append(f"restore did not recover ordinary size: {ordinary} -> {restored_window}")

                # CI's virtual desktop can be small.  The existing probe client uses
                # SWP_NOSENDCHANGING here, still giving XAML a real wide viewport.
                client.resize(*WIDE_VIEWPORT, allow_offscreen=True)
                set_wide_reading(client, False)
                standard_wide = sample_pages(client, "wide-standard", out, errors)
                receipt["states"]["wideStandard"] = standard_wide
                ordinary_width = receipt["states"]["ordinary"]["reading"]["layout"]["content"]["w"]
                standard_width = standard_wide["reading"]["layout"]["content"]["w"]
                receipt["standardWideDeltaDip"] = standard_width - ordinary_width
                if standard_width < ordinary_width + STANDARD_WIDE_DELTA:
                    errors.append(
                        f"standard wide viewport did not expand settings content: "
                        f"{ordinary_width:.1f} -> {standard_width:.1f}")
                set_wide_reading(client, True)
                wide_reading = sample_pages(client, "wide-reading", out, errors)
                receipt["states"]["wideReading"] = wide_reading
                wide_width = wide_reading["reading"]["layout"]["content"]["w"]
                receipt["wideReadingDeltaDip"] = wide_width - standard_width
                if wide_width < standard_width + WIDE_READING_DELTA:
                    errors.append(
                        f"wide reading did not materially expand the settings content: "
                        f"{standard_width:.1f} -> {wide_width:.1f}")

                client.resize(*NARROW_VIEWPORT)
                set_wide_reading(client, False)
                receipt["states"]["narrow"] = sample_pages(client, "narrow", out, errors)
                receipt["states"]["narrowTabInteraction"] = verify_tab_interaction(client, "narrow", errors)
                receipt["states"]["narrowSettingsOrder"] = verify_settings_order(client, "narrow", errors)
                receipt["narrowCompactLabels"] = verify_tab_density(client, "narrow", {
                    "GeneralSettingsSectionItem": "通用",
                    "TextSettingsSectionItem": "文本",
                    "VideoSettingsSectionItem": "视频",
                    "HanhuaSettingsSectionItem": "汉化",
                    "ReadingSettingsSectionItem": "阅读",
                    "AppearanceSettingsSectionItem": "外观",
                    "StarterSettingsSectionItem": "快捷",
                }, errors)

                # Closing through the product control is deliberately the final action;
                # a stale settings panel would otherwise hide a successful geometry run.
                client.click("CloseSettingsButton")
                final_bounds = client.req("rects")["bounds"]
                if "CloseSettingsButton" in final_bounds or "WorkspaceLayoutHost" not in final_bounds:
                    errors.append("settings close did not return to a workspace")
            except Exception:
                try:
                    client.shot(out / "failure-window.png")
                except Exception:
                    pass
                raise
            finally:
                client.stop()
    finally:
        desktop.CloseDesktop()


def main(exe, out):
    out.mkdir(parents=True, exist_ok=True)
    receipt = {"status": "RUNNING", "sha256": run.sha(exe), "states": {}, "errors": []}
    run.put(out / "receipt.json", receipt)
    try:
        inspect(exe, out, receipt)
        if receipt["sha256"] != run.sha(exe):
            receipt["errors"].append("package changed during settings-layout probe")
        receipt["status"] = "PASS" if not receipt["errors"] else "FAIL"
    except Exception:
        receipt.update(status="FAIL", exception=traceback.format_exc())
    finally:
        run.put(out / "receipt.json", receipt)
    if receipt["status"] != "PASS":
        raise SystemExit(f"Settings layout probe failed. See {out / 'receipt.json'}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--exe", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args()
    main(args.exe, args.out)
