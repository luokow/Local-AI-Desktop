"""Exercise every Settings page across real window widths on a private desktop.

The acceptance contract is deliberately geometric instead of screenshot-baseline
based: all coordinates are transformed from the same XAML root.  A capped
settings column is acceptable only when its unused left and right workspace is
balanced; wide reading must materially increase the usable column on a viewport
where room exists.
"""

import argparse
import json
from pathlib import Path
import tempfile
import time
import traceback

import run
from operations import wait_for_workspace


PAGES = (
    ("general", "GeneralSettingsSectionItem", "StartupSettingsExpander"),
    ("text", "TextSettingsSectionItem", "TextProfileDisplayNameSetting"),
    ("video", "VideoSettingsSectionItem", "VideoProfileDisplayNameSetting"),
    ("hanhua", "HanhuaSettingsSectionItem", "HanhuaDefaultEngineSetting"),
    ("reading", "ReadingSettingsSectionItem", "ReadingBodyFontSizeSetting"),
    ("appearance", "AppearanceSettingsSectionItem", "CurrentAppearancePreview"),
    ("starter", "StarterSettingsSectionItem", "StarterModulePicker"),
    ("image", "ImageSettingsSectionItem", "EditImageDefaults"),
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
    items["verticalBar"] = layout.get("verticalBar")
    tab = require_rect(bounds.get(section), f"{section} tab")
    item = require_rect(bounds.get(representative), f"{section} representative setting")
    return {
        "layout": items,
        "tab": tab,
        "representative": item,
        "appearanceOptions": bounds.get("AppearanceOptionsPanel") if section == "AppearanceSettingsSectionItem" else None,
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
    check(right(viewport) - right(content) >= 16, "no room for the expanded vertical scrollbar")
    if layout.get("verticalBar"):
        check(layout["verticalBar"]["x"] - right(content) >= 4,
              "vertical scrollbar encroaches on the card edges")
    header_center = header["x"] + header["w"] / 2
    content_center = content["x"] + content["w"] / 2
    workspace_center = workspace["x"] + workspace["w"] / 2
    check(abs(header_center - workspace_center) <= LAYOUT_TOLERANCE,
          "header is not centered in settings workspace")
    if page == "appearance" and content["w"] >= 860:
        preview = representative
        # The tab belongs to the shared header. The two adjacent columns are
        # the live sample and options panel, both below that header.
        options = require_rect(sample.get("appearanceOptions"), "AppearanceOptionsPanel")
        check(right(preview) <= options["x"] - 12,
              "appearance preview extends into the theme options")
        check(abs(preview["y"] - options["y"]) <= LAYOUT_TOLERANCE,
              "appearance preview and theme options do not share a top edge")
        check(preview["y"] >= tabs["y"] + tabs["h"] - LAYOUT_TOLERANCE,
              "appearance preview overlaps the section tabs")
        check(right(options) <= right(content) + LAYOUT_TOLERANCE,
              "theme options leave the settings column")
    else:
        if page == "appearance":
            check(representative["y"] >= tabs["y"]+tabs["h"]-LAYOUT_TOLERANCE,
                  "stacked preview overlaps the tabs")
            check(abs(representative["w"] - content["w"]) <= LAYOUT_TOLERANCE,
                  "stacked preview leaves an empty second column")
        left_gutter = content["x"] - workspace["x"]
        right_gutter = right(workspace) - right(content)
        check(abs(left_gutter - right_gutter) <= LAYOUT_TOLERANCE,
              f"content is one-sided (left={left_gutter:.1f}, right={right_gutter:.1f})")
        check(abs(content_center - workspace_center) <= LAYOUT_TOLERANCE,
              "content is not centered in settings workspace")


def check_previews(client, label, errors):
    b = client.req("rects")["bounds"]
    hero, preview = b.get("AppearanceHeroLayout"), b.get("AppearanceHeroPreview")
    if not hero or not preview:
        errors.append(f"{label}: missing appearance header or preview")
    elif abs(hero["x"] - preview["x"]) < 2 and abs(hero["w"] - preview["w"]) > 2:
        errors.append(f"{label}: stacked appearance preview leaves an empty column")
    cards = client.req("theme-previews")
    if not cards or any(card["fit"] != "Uniform" for card in cards.values()):
        errors.append(f"{label}: expected full, uncropped theme artwork")
    columns = len({round(card["x"]) for card in cards.values()})
    return {"columns": columns, "cards": cards}


def check_reflow(ordinary, wide, errors):
    # The selected layout intentionally fixes the desktop gallery at four
    # equal tracks.  A wider window must not invent extra columns or require
    # the first four themes to reflow merely to fill space; additional themes
    # stay behind the explicit "more themes" disclosure.
    if wide["columns"] != 4:
        errors.append(f"wide appearance gallery must keep four theme columns, got {wide['columns']}")
    if ordinary["columns"] > 4:
        errors.append(f"ordinary appearance gallery must not exceed four theme columns, got {ordinary['columns']}")
    for key, old in ordinary["cards"].items():
        new = wide["cards"].get(key)
        if not new or new["w"] <= 0 or new["h"] <= 0:
            errors.append(f"{key}: card disappeared or lost its clickable area at wide width")


def check_number(client, key, errors, expected=None):
    client.req("scroll-into-view", key, "center")
    before = client.req("number-layout", key)
    client.focus(key)
    # Read the native text viewport after the focus state has introduced its buttons.
    after = client.req("number-layout", key)
    deadline = time.monotonic() + 2
    while time.monotonic() < deadline:
        next_sample = client.req("number-layout", key)
        if after == next_sample:
            break
        after = next_sample
    else:
        errors.append(f"{key}: editor layout did not settle")
    if not after["focused"] or (expected is not None and after["text"] != expected):
        errors.append(f"{key}: expected focused editor with {expected or 'current value'}")
    if before["focused"] or before["text"] != after["text"]:
        errors.append(f"{key}: expected the same text before focus and while editing")
    tips = {b["id"] for b in after["buttons"] if b["tip"]}
    if not {"UpSpinButton", "DownSpinButton"}.issubset(tips):
        errors.append(f"{key}: missing inline spinner or field-specific help")
    for phase, view in (("idle", before), ("focused", after)):
        if (not view["text"] or view["view"] <= 0 or view["offset"] > .5
                or view["extent"] > view["view"] + .5):
            errors.append(f"{key} {phase}: {view['text']} needs {view['extent']:.1f} DIP, "
                          f"visible {view['view']:.1f} at offset {view['offset']:.1f}")
    return {"idle": before, "focused": after}


def sample_pages(client, label, out, errors, *, capture_video=False):
    result = {}
    for page, section, representative in PAGES:
        sample = layout_snapshot(client, section, representative)
        if page != "appearance":
            check_opening_actions(client, page, client.req("rects")["bounds"], sample["layout"]["contentViewport"], errors)
        assert_snapshot(label, page, sample, errors)
        result[page] = sample
        if page == "appearance":
            sample["previews"] = check_previews(client, label, errors)
        if page == "text" and label == "narrow":
            bounds = client.req("rects")["bounds"]
            viewport = sample["layout"]["contentViewport"]
            for key in ("TextModelPathPickButton", "TextModelPathEditButton"):
                button = bounds[key]
                if button["w"] <= 0 or right(button) > right(viewport) + 1:
                    errors.append(f"{label}: {key} extends outside the page")
        if page == "hanhua" and label == "narrow":
            bounds = client.req("rects")["bounds"]
            viewport = sample["layout"]["contentViewport"]
            for suffix in ("PackRoot", "PythonExe", "MitRoot", "FillModel", "CloudConfig"):
                key = f"Hanhua{suffix}PickButton"
                button = bounds[key]
                if button["w"] <= 0 or right(button) > right(viewport) + 1:
                    errors.append(f"{label}: {key} extends outside the page")
        if page == "video" and label in ("system-maximized", "narrow"):
            sample["widthEditor"] = check_number(client, "VideoWidthSetting", errors)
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


def check_opening_actions(client, page, bounds, viewport, errors):
    # A command can exist, work and still be several screens below the fold.
    # Run on the untouched page, before selecting/focusing a particular field.
    header_save = bounds.get("EditImageBlankDefaults" if page == "image" else "HeaderSaveSettingsButton")
    if page in ("general", "text", "video", "hanhua", "image"):
        close = bounds["CloseSettingsButton"]
        if (not header_save or header_save["w"] <= 0 or header_save["h"] <= 0
                or header_save["x"] < viewport["x"] - LAYOUT_TOLERANCE
                or right(close) > header_save["x"] or right(header_save) > right(viewport) + LAYOUT_TOLERANCE
                or header_save["y"] < 32
                or header_save["y"] + header_save["h"] > viewport["y"]):
            errors.append(f"{page}: Save must remain visible in the header, to the right of Back")
    elif header_save:
        errors.append(f"{page}: do not show a global Save for independent settings")
    if page == "appearance":
        # The hero contains Save, then the first gallery row begins. Visible
        # card area must be actionable before scrolling to its bottom menu.
        save = require_rect(bounds.get("AppearanceNewStyleButton"), "AppearanceNewStyleButton")
        if not contains(viewport, save):
            errors.append(f"{page}: Save current style is not on the opening screen")
        card = require_rect(bounds.get("AppearancePresetFolio"), "AppearancePresetFolio")
        target = {**card, "h": min(card["h"], 44)}
        if not contains(viewport, target):
            errors.append(f"{page}: first theme has no clickable area on the opening screen")
        for toggle in ("AppearanceArtworkToggle", "AppearanceMotionToggle"):
            control = require_rect(bounds.get(toggle), toggle)
            # In the stacked design the preview precedes the options. Verify
            # both controls after scrolling below, without disturbing this frame.
            if not client.info(toggle)["enabled"] or (viewport["w"] >= 860 and not contains(viewport, control)):
                errors.append(f"{page}: {toggle} is disabled or outside the split opening screen")


def verify_settings_order(client, label, errors, *, screenshots=None):
    # Measure each freshly opened tab before scrolling to any individual field.
    # The ordinary 1.0.7 window put both the prompt editor and Save below the
    # viewport, and put the whole-page reset beside the unrelated height action.
    order = {
        "Reading": ("ReadingBodyFontSizeSetting", "RestoreAutomaticInputHeightButton",
                    "ResetWorkspaceLayoutButton", "ResetReadingLayoutButton"),
        "Appearance": ("AppearanceNewStyleButton", "AppearancePresetFolio", "AppearanceMoreThemesExpander",
                       "AppearanceArtworkToggle", "AppearanceMotionToggle", "AppearanceStyleManagerExpander", "AppearanceArtworkPicker",
                       "AppearanceLibraryExpander", "AppearanceIconPicker", "AppearanceIconLibraryExpander",
                       "WorkspaceArtworkBackgroundExpander", "HomePageTextExpander"),
        "Image": ("ImageModelProfileSetting", "ImageSettingsOwner", "ImageDefaultsSummary",
                  "BlankImageWidth", "BlankImageSeed", "ImageBlankSummary"),
        "Starter": ("StarterModulePicker", "StarterModulePromptSetting", "SaveStarterModuleButton",
                    "StarterPinnedSetting", "StarterOrderList"),
    }
    positions = {}
    for name, section, representative in PAGES:
        page = name.capitalize()
        controls = order.get(page, (representative,))
        client.click(section)
        first = controls[0]
        wait_for_settled_bounds(client, first)
        bounds = client.req("rects")["bounds"]
        viewport = settings_layout(client)["contentViewport"]
        check_opening_actions(client, page.lower(), bounds, viewport, errors)
        measured = {key: require_rect(bounds.get(key), key) for key in controls}
        for earlier, later in zip(controls, controls[1:]):
            if page == "Starter" and later == "StarterPinnedSetting" and viewport["w"] - 40 >= 1040:
                editor = measured["StarterModulePromptSetting"]
                first_order = measured["StarterPinnedSetting"]
                if right(editor) > first_order["x"] or first_order["y"] >= measured["SaveStarterModuleButton"]["y"]:
                    errors.append(f"{label}/{page}: order actions must sit beside the editor")
                continue
            if measured[earlier]["y"] + measured[earlier]["h"] > measured[later]["y"] + LAYOUT_TOLERANCE:
                errors.append(f"{label}/{page}: {earlier} must precede {later}")
        if page == "Image":
            edit = measured["EditImageDefaults"] = require_rect(bounds.get("EditImageDefaults"), "EditImageDefaults")
            owner = measured["ImageSettingsOwner"]
            bottom = edit["y"] + edit["h"]
            if (not contains(viewport, edit) or edit["x"] < right(owner)
                    or edit["y"] >= owner["y"] + owner["h"] or bottom <= owner["y"]
                    or bottom > measured["ImageDefaultsSummary"]["y"] + LAYOUT_TOLERANCE):
                errors.append(f"{label}/Image: edit must be visible beside this draft, above its summary")
        if page == "Starter" and label == "ordinary":
            for control in ("StarterModulePromptSetting", "SaveStarterModuleButton"):
                if not contains(viewport, measured[control]):
                    errors.append(f"{label}/{page}: {control} is not on the opening screen")
        if "HeaderSaveSettingsButton" in bounds:
            measured["HeaderSaveSettingsButton"] = bounds["HeaderSaveSettingsButton"]
        if page == "Appearance":
            for key in ("AppearanceNewStyleButton", "AppearanceMoreThemesExpander"):
                measured[key] = bounds.get(key)
        positions[page] = {"controls": measured, "viewport": viewport}
        if screenshots is not None and page in order:
            client.shot(screenshots / f"ordinary-{page.lower()}-settings.png")
        if page == "Image":
            for key in ("BlankImageSeed", "ImageBlankSummary"):
                client.req("scroll-into-view", key, "center")
                wait_for_settled_bounds(client, key)
                actual = require_rect(client.req("rects")["bounds"].get(key), key)
                assert contains(viewport, actual), (label, key, actual)
                positions[page].setdefault("scrolled", {})[key] = actual
        if page == "Appearance":
            client.expand("WorkspaceArtworkBackgroundExpander")
            wait_for_settled_bounds(client, "WorkspaceArtworkWorkspacePicker")
            assert client.info("WorkspaceArtworkWorkspacePicker")["enabled"]
            client.req("collapse", "WorkspaceArtworkBackgroundExpander")
            wait_for_settled_bounds(client, "WorkspaceArtworkBackgroundExpander")
            # First screen offers a context menu on the visible card. The
            # remaining themes live behind their explicit disclosure; the
            # manager remains the durable edit/reorder entry point.
            client.req("context-menu-open", "AppearancePresetPine")
            assert client.info("StyleEdit_pine")["enabled"]
            client.click("StyleEdit_pine")
            wait_for_settled_bounds(client, "AppearanceCancelStyleEditorButton")
            client.click("AppearanceCancelStyleEditorButton")
            client.expand("AppearanceMoreThemesExpander")
            assert "AppearancePresetCoast" in client.req("rects")["bounds"], (
                label, "more themes did not expose a non-leading preset")
            client.req("collapse", "AppearanceMoreThemesExpander")
            wait_for_settled_bounds(client, "AppearanceMoreThemesExpander")
            for key in ("AppearanceArtworkToggle", "AppearanceMotionToggle",
                        "AppearanceMoreThemesExpander", "AppearanceStyleManagerExpander"):
                client.req("scroll-into-view", key, "center")
                wait_for_settled_bounds(client, key)
                actual = require_rect(client.req("rects")["bounds"].get(key), key)
                assert contains(viewport, actual) and client.info(key)["enabled"], (label, key, actual)
                positions[page].setdefault("scrolled", {})[key] = actual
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


def inspect_large_editors(exe, desktop, receipt):
    # Late-created pages used to scale the already enlarged editor a second time.
    with tempfile.TemporaryDirectory(prefix="localai-large-editors-") as temp:
        client = run.Client(exe, Path(temp), False, desktop=desktop)
        client.ratios = {"UiFontSize": 22, "InputFontSize": 24}
        try:
            client.start()
            wait_for_workspace(client)
            client.resize(460, 675)
            open_settings(client)
            client.popup_select("CompactSettingsPagePicker", "VideoSettingsSectionItem")
            toggle = "VideoRandomSeedSetting"
            start = client.toggle_state(toggle)["isOn"]
            for random in (not start, start):
                client.toggle(toggle)
                assert client.toggle_state(toggle)["isOn"] == random
                name = client.info("VideoSeedSetting")["accessibleName"]
                assert ("未使用" in name or "not used" in name) == random
            for key, value in (("VideoWidthSetting", "1024"), ("VideoSeedSetting", "2147483647")):
                client.set_value(key, value)
                sample = check_number(client, key, receipt["errors"], value)
                receipt.setdefault("largeEditors", {})[key] = sample
                if abs(sample["focused"]["font"] - 22) > .1:
                    receipt["errors"].append(f"{key}: interface size must apply exactly once")
        finally:
            client.stop()


def verify_settings_reach(client):
    """Use the opening position and the bottom of the form, before centering any field."""
    def tab(name, first):
        client.click(name + "SettingsSectionItem")
        wait_for_settled_bounds(client, first)
        return client.req("rects")["bounds"]

    theme = "CurrentAppearancePreview"
    b = tab("Appearance", theme)
    viewport = settings_layout(client)["contentViewport"]
    start = b[theme]
    assert contains(viewport, start) and contains(viewport, b["ActiveThemeLabel"])
    client.req("scroll-into-view", "AppearanceCustomColorsExpander", "center")
    wait_for_settled_bounds(client, "AppearanceCustomColorsExpander")
    end = client.req("rects")["bounds"]
    assert contains(viewport, end["AppearanceCustomColorsExpander"])
    assert end["AppearanceOptionsPanel"]["y"] < b["AppearanceOptionsPanel"]["y"] - 100
    assert contains(viewport, end[theme]) and abs(end[theme]["y"] - start["y"]) <= LAYOUT_TOLERANCE
    b = tab("Text", "TextProfileDisplayNameSetting")
    for key in ("TextModelPathPickButton", "TextModelPathEditButton"):
        assert contains(viewport, b[key]), f"{key} must be in the current model group on the opening screen"
    file_y = b["TextModelPathPickButton"]["y"]
    expander = "VideoProfileParametersExpander"
    b = tab("Video", "VideoProfileDisplayNameSetting")
    assert b[expander]["h"] < 110 and b["VideoPromptPhrasesExpander"]["y"] < b[expander]["y"]
    for left, right_name in (("Width", "Height"), ("Duration", "Steps"),
                             ("Seed", "RandomSeed"), ("OutputFormat", "Codec")):
        first, second = (b["Video" + name + "Setting"] for name in (left, right_name))
        assert right(first) <= second["x"] and abs(first["y"] + first["h"] / 2
            - second["y"] - second["h"] / 2) <= LAYOUT_TOLERANCE, (left, right_name, first, second)
    client.expand(expander)
    field = "VideoProfileFpsSetting"
    client.req("scroll-into-view", field, "center")
    anchor = wait_for_settled_bounds(client, field)
    tab("Hanhua", "HanhuaDefaultEngineSetting")
    again = tab("Video", field)
    assert again[expander]["h"] > viewport["h"] and abs(again[field]["y"] - anchor["y"]) <= LAYOUT_TOLERANCE
    client.req("collapse", expander)
    wait_for_settled_bounds(client, expander)
    tab("Hanhua", "HanhuaDefaultEngineSetting")
    assert tab("Video", expander)[expander]["h"] < 110
    client.expand(expander)
    client.req("scroll-into-view", field, "center")
    wait_for_settled_bounds(client, field)
    scroll_pair=[anchor["y"], again[field]["y"]]
    field = "VideoProfileDisplayNameSetting"
    saved_name = client.req("value", field)["value"]
    # Names are always editable outside the expander. Validation from another
    # page must bring both the field and its actual error message into view.
    for attempt in range(3):
        client.set_value(field, " ")
        if attempt == 0: client.req("collapse", expander)
        if attempt == 0:
            tab("Starter", "StarterModulePicker")
            assert "其他分区有未保存" in client.info("SaveScopeHint")["accessibleName"]
        tab("Text", "TextProfileDisplayNameSetting")
        assert "未保存" in client.info("SaveScopeHint")["accessibleName"]
        client.click("HeaderSaveSettingsButton")
        wait_for_settled_bounds(client, "VideoModelOperationStatus")
        invalid = client.req("rects")["bounds"]
        assert "显示名" in client.req("value", "VideoModelOperationStatus")["value"]
        for key in ("VideoModelOperationStatus", field):
            assert contains(viewport, invalid[key]), (attempt, key, invalid[key], viewport)
        client.set_value(field, saved_name)
        wait_for_settled_bounds(client, field)
        assert "未保存" not in client.info("SaveScopeHint")["accessibleName"]
    b = tab("Starter", "StarterModulePicker")
    assert right(b["StarterModulePromptSetting"]) < b["StarterOrderList"]["x"]
    baseline = Path(__file__).resolve().parents[2] / "docs" / "winui-ui-baseline.json"
    sizes = json.loads(baseline.read_text(encoding="utf-8-sig"))["workspaceVisuals"]["settings"]
    client.resize(*sizes["compactPreviewWindowDip"])
    b = tab("Appearance", "AppearancePreviewSize")
    viewport = settings_layout(client)["contentViewport"]
    first_row = [r for key, r in b.items() if key.startswith("AppearancePreset")]
    assert len(first_row) == 4 and all(contains(viewport, r) for r in first_row)
    assert max(r["y"] for r in first_row) - min(r["y"] for r in first_row) < LAYOUT_TOLERANCE
    assert b[theme]["h"] < viewport["h"] * .4
    client.click("AppearancePreviewSize")
    full = wait_for_settled_bounds(client, "AppearancePreviewReply")
    assert full["h"] > 0 and client.req("rects")["bounds"][theme]["h"] > b[theme]["h"]
    client.click("AppearancePreviewSize")
    client.resize(*WIDE_VIEWPORT, allow_offscreen=True)
    return {"top": start, "scrolled": end[theme], "compact": b[theme], "fullReply": full,
            "firstRow": first_row, "fileY": file_y, "invalidName": invalid[field],
            "validationInfo": invalid["VideoModelOperationStatus"], "videoScroll": scroll_pair}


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
                receipt["fullTabLabels"] = verify_tab_density(client, "ordinary", {
                    "GeneralSettingsSectionItem": "通用", "TextSettingsSectionItem": "文本模型",
                    "VideoSettingsSectionItem": "视频模型", "HanhuaSettingsSectionItem": "汉化模型",
                    "ReadingSettingsSectionItem": "阅读与布局", "AppearanceSettingsSectionItem": "外观",
                    "StarterSettingsSectionItem": "快捷模块", "ImageSettingsSectionItem": "生图模型",
                }, errors)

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
                receipt["settingsReach"] = verify_settings_reach(client)
                check_reflow(receipt["states"]["ordinary"]["appearance"]["previews"],
                             standard_wide["appearance"]["previews"], errors)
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
                    "ImageSettingsSectionItem": "生图",
                }, errors)

                # Closing through the product control is deliberately the final action;
                # a stale settings panel would otherwise hide a successful geometry run.
                client.click("CloseSettingsButton")
                final_bounds = client.req("rects")["bounds"]
                if "CloseSettingsButton" in final_bounds or "WorkspaceLayoutHost" not in final_bounds:
                    errors.append("settings close did not return to a workspace")
                client.click("VideoModeItem")
                if "BeginVideoStudio" in client.req("rects")["bounds"]:
                    client.click("BeginVideoStudio")
                client.click("VideoJobParametersExpander")
                client.set_value("VideoJobSeedSetting", "2147483647")
                receipt["jobSeed"] = check_number(client, "VideoJobSeedSetting", errors, "2147483647")
                bounds = client.req("rects")["bounds"]
                if not contains(bounds["VideoJobParametersScroller"], bounds["VideoJobSeedSetting"]):
                    errors.append("Narrow video pane cannot scroll the entire seed editor into view")
            except Exception:
                try:
                    client.shot(out / "failure-window.png")
                except Exception:
                    pass
                raise
            finally:
                client.stop()
        inspect_large_editors(exe, (name, desktop), receipt)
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
