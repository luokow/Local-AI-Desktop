"""Exercise background-image choices through the real ComboBox popup route."""

import argparse
import time
import tempfile
from pathlib import Path

import run
import theme_pairs
from footer_actions import reveal_preset, wait_until
from operations import wait_for_workspace


GLOBAL_PICKER = "AppearanceArtworkPicker"
ICON_PICKER = "AppearanceIconPicker"
WORKSPACE_PICKER = "WorkspaceArtworkPicker"


def _wait_for_choice(client, preferences_path, artwork_id, palette_id, icon_id, started):
    """Wait for persistence while reporting an exited app immediately."""
    deadline = time.monotonic() + 6
    last = None
    while time.monotonic() < deadline:
        client.ensure_running()
        try:
            preferences = run.get(preferences_path)
            last = (preferences.get("ArtworkId"), preferences.get("PaletteId"), preferences.get("IconId"))
            if last == (artwork_id, palette_id, icon_id):
                break
        except (OSError, ValueError):
            # AppearanceStore replaces JSON atomically. A transient unreadable
            # file is retryable only while the application still runs.
            pass
        time.sleep(.06)
    else:
        client.ensure_running()
        raise AssertionError(
            f"background choice did not persist {(artwork_id, palette_id, icon_id)!r}; last={last!r}")
    elapsed = time.monotonic() - started
    # Client.req itself has a bounded response deadline. Record elapsed time for
    # diagnostics without treating a slower CI renderer as a functional failure.
    client.ensure_running()
    return elapsed


def _popup_choose(client, preferences_path, picker, selected_id, artwork_id, palette_id, icon_id):
    started = time.monotonic()
    result = client.popup_select(picker, selected_id)
    if result.get("route") != "uia-popup-selection-item" or not result.get("popupOpened"):
        raise AssertionError(f"{picker}: did not use the real popup selection route: {result}")
    elapsed = _wait_for_choice(client, preferences_path, artwork_id, palette_id, icon_id, started)
    selected = client.req("selected", picker)
    if selected.get("id") != selected_id:
        raise AssertionError(f"{picker}: UI selection did not stay on {selected_id}: {selected}")
    return {"elapsedSeconds": elapsed, "closedBySelection": result.get("closedBySelection"),
            "forcedTestCollapse": result.get("forcedTestCollapse")}


def _expanded_submit(client, preferences_path, picker, selected_id, artwork_id, palette_id, icon_id):
    """Keep the real popup open while the selector receives a new choice.

    This is deliberately different from the popup item's normal UIA route. It
    replays the ordering that triggered the reported failure, where a refresh
    rebuilt the open picker's items during its selection notification.
    """
    client.expand(picker)
    expanded = client.info(picker)
    if not expanded.get("expanded"):
        raise AssertionError(f"{picker}: popup did not open before selector submit: {expanded}")
    started = time.monotonic()
    client.select(picker, selected_id)
    # Crossing the UI message queue after the submit distinguishes an orderly
    # selection from a later WER-reported process exit. Do this before looking
    # at the persisted JSON file.
    submitted = client.req("selected", picker)
    if submitted.get("id") != selected_id:
        raise AssertionError(f"{picker}: selector did not accept {selected_id}: {submitted}")
    elapsed = _wait_for_choice(client, preferences_path, artwork_id, palette_id, icon_id, started)
    state = client.info(picker)
    forced_test_collapse = False
    if state.get("expanded"):
        # This selection route deliberately submits while a popup is open. It
        # is not a physical click. Close an otherwise open test popup so later
        # checks model the committed final selection without changing product
        # selection behavior.
        client.req("collapse", picker)
        time.sleep(.12)
        forced_test_collapse = True
        state = client.info(picker)
    if state.get("expanded"):
        raise AssertionError(f"{picker}: popup remained open after selector submit: {state}")
    return {"elapsedSeconds": elapsed, "expandedBeforeSubmit": True,
            "route": "expanded-selector-submit", "forcedTestCollapse": forced_test_collapse}


def _assert_header(client, artwork_id):
    state = client.req("artwork-state")
    header = state.get("header") or ""
    filename = Path(theme_pairs.load_pairs()[artwork_id]["artwork"]["path"]).name
    if not header.endswith(filename):
        raise AssertionError(f"{artwork_id}: workspace header did not load the selected artwork: {state}")
    return state


def _assert_no_header(client):
    state = client.req("artwork-state")
    if state.get("header") is not None or state.get("backdrop") is not None:
        raise AssertionError(f"hidden background still has a rendered image: {state}")
    return state


def _open_appearance(client):
    client.click("SettingsButton")
    client.click("AppearanceSettingsSectionItem")
    client.req("scroll-into-view", GLOBAL_PICKER, "center")


def verify(client, root):
    """Switch artwork repeatedly from paper, keep its palette/icon, then reopen."""
    data = Path(root) / "local-chat" / "data"
    preferences_path = data / "appearance.json"

    # The reported failure begins from paper layout. Applying that preset also
    # makes the expected independent palette and icon explicit.
    _open_appearance(client)
    reveal_preset(client, "AppearancePresetFolio")
    client.click("AppearancePresetFolio")
    wait_until(client, lambda: run.get(preferences_path).get("PaletteId") == "folio")
    folio = run.get(preferences_path)
    if folio.get("ArtworkId") != "folio" or folio.get("IconId") != "folio":
        raise AssertionError(f"paper preset is not a paired starting point: {folio}")

    # Reproduce the reported input first, without a prior popup route or app
    # restart: paper, maximized settings, picker scrolled into view, then submit
    # pine while the real ComboBox popup is still expanded.
    client.resize("maximize", None)
    client.req("scroll-into-view", GLOBAL_PICKER, "center")
    timings = {"expandedSelectorPine": _expanded_submit(
        client, preferences_path, GLOBAL_PICKER, "pine", "pine", "folio", "folio")}
    client.click("CloseSettingsButton")
    _assert_header(client, "pine")
    _open_appearance(client)

    # The normal UIA popup item route is independently checked after the bad
    # ordering for every built-in artwork. The catalog comes from the reviewed
    # pair list, so a newly added built-in cannot silently skip this route.
    for artwork_id in theme_pairs.load_pairs():
        timings["uiaPopup_" + artwork_id] = _popup_choose(
            client, preferences_path, GLOBAL_PICKER, artwork_id, artwork_id, "folio", "folio")
        client.click("CloseSettingsButton")
        _assert_header(client, artwork_id)
        _open_appearance(client)

    # Continue with the same ordering later in the session. A corrected build
    # must persist paper and remain responsive after each such submission.
    timings["expandedSelectorFolio"] = _expanded_submit(
        client, preferences_path, GLOBAL_PICKER, "folio", "folio", "folio", "folio")
    client.click("CloseSettingsButton")
    _assert_header(client, "folio")
    _open_appearance(client)

    # A workspace picker is editable before its Apply action. A global refresh
    # must not overwrite that pending choice just because the workspace still
    # follows the global artwork.
    client.expand("WorkspaceArtworkBackgroundExpander")
    client.select("WorkspaceArtworkWorkspacePicker", "video")
    client.req("scroll-into-view", WORKSPACE_PICKER, "center")
    client.select(WORKSPACE_PICKER, "cinema")
    client.click("WorkspaceArtworkPlacementHeader")
    timings["globalWithVideoDraft"] = _popup_choose(
        client, preferences_path, GLOBAL_PICKER, "pine", "pine", "folio", "folio")
    draft_artwork = client.req("selected", WORKSPACE_PICKER)
    if draft_artwork.get("id") != "cinema":
        raise AssertionError(f"global artwork refresh lost the video draft: {draft_artwork}")
    timings["restoreAfterVideoDraft"] = _popup_choose(
        client, preferences_path, GLOBAL_PICKER, "folio", "folio", "folio", "folio")

    # The visible page must clear both header and backdrop for `不显示`, then
    # restore a live preview when a real artwork is selected again.
    client.click("AppearanceNoArtworkButton")
    timings["hideArtwork"] = {"route": "invoke-no-artwork-button", "elapsedSeconds": _wait_for_choice(
        client, preferences_path, "none", "folio", "folio", time.monotonic())}
    client.click("CloseSettingsButton")
    _assert_no_header(client)
    _open_appearance(client)
    timings["restoreArtwork"] = _popup_choose(
        client, preferences_path, GLOBAL_PICKER, "folio", "folio", "folio", "folio")
    client.click("CloseSettingsButton")
    _assert_header(client, "folio")
    _open_appearance(client)

    # The companion icon picker also publishes a synchronous refresh. Exercise
    # both its normal popup route and the reported expanded-selector ordering.
    timings["uiaPopupIconPine"] = _popup_choose(
        client, preferences_path, ICON_PICKER, "pine", "folio", "folio", "pine")
    icon_after_popup = run.get(preferences_path)
    if icon_after_popup.get("IconId") != "pine" or icon_after_popup.get("ArtworkId") != "folio":
        raise AssertionError(f"icon popup changed the wrong appearance fields: {icon_after_popup}")
    timings["expandedSelectorIconFolio"] = _expanded_submit(
        client, preferences_path, ICON_PICKER, "folio", "folio", "folio", "folio")

    # Compare the nearest page-level operation. Its popup choice must only
    # affect the selected workspace and must leave global paper alone.
    client.popup_select("WorkspaceArtworkWorkspacePicker", "video")
    client.req("scroll-into-view", WORKSPACE_PICKER, "center")
    client.popup_select(WORKSPACE_PICKER, "cinema")
    client.click("WorkspaceArtworkPlacementHeader")
    client.click("ApplyWorkspaceArtwork")
    wait_until(client, lambda: run.get(preferences_path).get("WorkspaceArtworkOverrides", {}).get("video", {}).get("ArtworkId") == "cinema")
    saved = run.get(preferences_path)
    if (saved.get("ArtworkId"), saved.get("PaletteId"), saved.get("IconId")) != ("folio", "folio", "folio"):
        raise AssertionError(f"workspace artwork changed the global paper choice: {saved}")

    client.click("CloseSettingsButton")
    client.click("VideoModeItem")
    _assert_header(client, "cinema")
    client.stop()
    client.start(preserve_settings=True)
    wait_for_workspace(client)
    client.click("VideoModeItem")
    _assert_header(client, "cinema")
    client.click("SettingsButton")
    client.click("AppearanceSettingsSectionItem")
    client.req("scroll-into-view", GLOBAL_PICKER, "center")
    reopened = client.req("selected", GLOBAL_PICKER)
    if reopened.get("id") != "folio":
        raise AssertionError(f"global paper artwork was not retained after restart: {reopened}")

    return {
        "globalPopupRoute": "uia-popup-selection-item",
        "timingsSeconds": timings,
        "globalAfterRestart": reopened,
        "videoWorkspaceArtwork": "cinema",
    }


def main(exe, out):
    out.mkdir(parents=True, exist_ok=True)
    name = "LocalAIArtworkPicker" + run.uuid.uuid4().hex[:8]
    desktop = run.svc.CreateDesktop(name, 0, run.con.MAXIMUM_ALLOWED, None)
    receipt = {"status": "RUNNING", "sha256": run.sha(exe)}
    try:
        with tempfile.TemporaryDirectory(prefix="localai-artwork-picker-", ignore_cleanup_errors=True) as temp:
            client = run.Client(exe, Path(temp), False, desktop=(name, desktop))
            try:
                client.start()
                wait_for_workspace(client)
                client.resize(960, 740)
                receipt["result"] = verify(client, Path(temp))
            finally:
                client.stop()
        if receipt["sha256"] != run.sha(exe):
            raise AssertionError("package changed during artwork picker check")
        receipt["status"] = "PASS"
    except Exception as error:
        receipt.update(status="FAIL", exception=str(error))
        raise
    finally:
        desktop.CloseDesktop()
        run.put(out / "receipt.json", receipt)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--exe", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    arguments = parser.parse_args()
    main(arguments.exe, arguments.out)
