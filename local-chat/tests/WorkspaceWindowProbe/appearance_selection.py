"""Verify that imported appearance assets show their effective global selection.

The check uses two seeded background images and two seeded icons.  It avoids the
native picker so the assertions stay limited to persisted selection, the visible
row mark, accessibility status, a workspace override, and a restart.
"""

from __future__ import annotations

import argparse
import shutil
import tempfile
import time
from pathlib import Path

import run as default_run
from operations import wait_for_workspace


ARTWORK_IDS = ("image-" + "1" * 64, "image-" + "2" * 64)
ICON_IDS = ("icon-" + "3" * 64, "icon-" + "4" * 64)


def _wait_for_preferences(run, path: Path, expected: dict[str, str]) -> dict:
    deadline = time.monotonic() + 5
    last = None
    while time.monotonic() < deadline:
        try:
            preferences = run.get(path)
            last = {key: preferences.get(key) for key in expected}
            if last == expected:
                return preferences
        except (OSError, ValueError):
            pass
        time.sleep(.06)
    raise AssertionError(f"appearance preferences did not persist {expected}; last={last}")


def _prepare_fixture(run, executable: Path, root: Path) -> tuple[Path, dict[str, list[str]]]:
    data = root / "local-chat" / "data"
    assets = executable.parent / "Assets"
    sources = {
        "artwork": (assets / "ConversationCoast.png", assets / "ConversationFolio.png"),
        "icon": (assets / "BrandCoast.png", assets / "BrandFolio.png"),
    }
    for kind, identifiers in (("artwork", ARTWORK_IDS), ("icon", ICON_IDS)):
        destination = data / ("appearance-artwork" if kind == "artwork" else "appearance-icon")
        destination.mkdir(parents=True, exist_ok=True)
        for source, identifier in zip(sources[kind], identifiers):
            if not source.is_file():
                raise AssertionError(f"missing reviewed fixture asset: {source}")
            shutil.copyfile(source, destination / f"{identifier}.png")
    appearance = {
        "PaletteId": "pine",
        "ArtworkId": ARTWORK_IDS[0],
        "IconId": ICON_IDS[0],
        "Library": [
            {"Id": identifier, "Name": f"背景 {index + 1}", "FileName": f"{identifier}.png"}
            for index, identifier in enumerate(ARTWORK_IDS)
        ],
        "IconLibrary": [
            {"Id": identifier, "Name": f"标识 {index + 1}", "FileName": f"{identifier}.png"}
            for index, identifier in enumerate(ICON_IDS)
        ],
    }
    path = data / "appearance.json"
    run.put(path, appearance)
    return path, {"artwork": list(ARTWORK_IDS), "icon": list(ICON_IDS)}


def _open_libraries(client) -> None:
    if "CloseSettingsButton" not in client.req("rects")["bounds"]:
        client.click("SettingsButton")
    client.click("AppearanceSettingsSectionItem")
    client.req("scroll-into-view", "AppearanceLibraryExpander", "center")
    client.expand("AppearanceLibraryExpander")
    client.req("scroll-into-view", "AppearanceIconLibraryExpander", "center")
    client.expand("AppearanceIconLibraryExpander")


def _selection_rows(client, prefix: str, identifiers: list[str]) -> dict[str, dict]:
    peers = client.req("visual-peers")
    rows = {}
    for peer in peers:
        identifier = str(peer.get("id") or peer.get("name") or "")
        if identifier.startswith(prefix):
            rows[identifier.removeprefix(prefix)] = peer
    if set(rows) != set(identifiers):
        raise AssertionError(f"{prefix}: expected {identifiers}, found {sorted(rows)}")
    return rows


def _assert_current_row(client, kind: str, identifiers: list[str], expected: str) -> dict:
    prefix = "AppearanceArtwork_" if kind == "artwork" else "AppearanceIcon_"
    rows = _selection_rows(client, prefix, identifiers)
    marked = [identifier for identifier, row in rows.items() if "\ue73e" in [str(icon).lower() for icon in row.get("icons", [])]]
    if marked != [expected]:
        raise AssertionError(f"{kind}: expected visible check on {expected}, got {marked}; rows={rows}")
    info = client.info(prefix + expected)
    status = str(info.get("itemStatus") or "")
    accessible_name = str(info.get("accessibleName") or "")
    current_words = ("当前正在使用", "Currently in use")
    if not any(word in status or word in accessible_name for word in current_words):
        raise AssertionError(f"{kind}: selected row lacks accessible current status: {info}")
    for identifier in identifiers:
        if identifier == expected:
            continue
        other = client.info(prefix + identifier)
        if other.get("itemStatus"):
            raise AssertionError(f"{kind}: unselected row still has status: {identifier} {other}")
    return {"marked": marked, "selectedInfo": info}


def _assert_no_imported_mark(client, kind: str, identifiers: list[str]) -> dict:
    prefix = "AppearanceArtwork_" if kind == "artwork" else "AppearanceIcon_"
    rows = _selection_rows(client, prefix, identifiers)
    marked = [identifier for identifier, row in rows.items() if "\ue73e" in [str(icon).lower() for icon in row.get("icons", [])]]
    if marked:
        raise AssertionError(f"{kind}: theme selection left imported marks: {marked}")
    return {"marked": marked}


def check(run, exe: Path, out: Path, desktop) -> dict:
    """Run in a caller-owned private desktop and return a JSON-safe receipt."""
    out.mkdir(parents=True, exist_ok=True)
    receipt = {"status": "RUNNING", "sha256": run.sha(exe), "checks": []}
    with tempfile.TemporaryDirectory(prefix="localai-appearance-selection-", ignore_cleanup_errors=True) as temporary:
        root = Path(temporary)
        preferences_path: Path | None = None

        def configure(directory: Path) -> None:
            nonlocal preferences_path
            preferences_path, _ = _prepare_fixture(run, exe, directory)

        client = run.Client(exe, root, False, desktop=desktop)
        try:
            client.start(configure=configure)
            wait_for_workspace(client)
            client.resize(960, 740, allow_offscreen=True)
            assert preferences_path is not None
            identifiers = {"artwork": list(ARTWORK_IDS), "icon": list(ICON_IDS)}
            _open_libraries(client)
            receipt["checks"].append({"initial": {
                "artwork": _assert_current_row(client, "artwork", identifiers["artwork"], ARTWORK_IDS[0]),
                "icon": _assert_current_row(client, "icon", identifiers["icon"], ICON_IDS[0]),
            }})

            client.click("AppearanceArtwork_" + ARTWORK_IDS[1])
            _wait_for_preferences(run, preferences_path, {"ArtworkId": ARTWORK_IDS[1]})
            _open_libraries(client)
            receipt["checks"].append({"secondArtwork": _assert_current_row(client, "artwork", identifiers["artwork"], ARTWORK_IDS[1])})

            client.click("AppearanceIcon_" + ICON_IDS[1])
            _wait_for_preferences(run, preferences_path, {"IconId": ICON_IDS[1]})
            _open_libraries(client)
            receipt["checks"].append({"secondIcon": _assert_current_row(client, "icon", identifiers["icon"], ICON_IDS[1])})

            client.expand("WorkspaceArtworkBackgroundExpander")
            client.req("scroll-into-view", "WorkspaceArtworkWorkspacePicker", "center")
            client.popup_select("WorkspaceArtworkWorkspacePicker", "video")
            client.popup_select("WorkspaceArtworkPicker", ARTWORK_IDS[0])
            client.click("WorkspaceArtworkPlacementHeader")
            client.click("ApplyWorkspaceArtwork")
            deadline = time.monotonic() + 5
            while time.monotonic() < deadline:
                saved = run.get(preferences_path)
                override = saved.get("WorkspaceArtworkOverrides", {}).get("video", {})
                if override.get("ArtworkId") == ARTWORK_IDS[0]:
                    break
                time.sleep(.06)
            else:
                raise AssertionError("video workspace artwork override did not persist")
            if saved.get("ArtworkId") != ARTWORK_IDS[1]:
                raise AssertionError(f"workspace override changed global artwork: {saved}")
            _open_libraries(client)
            receipt["checks"].append({"workspaceOverrideKeepsGlobal": _assert_current_row(client, "artwork", identifiers["artwork"], ARTWORK_IDS[1])})

            client.click("AppearanceFollowThemeIconButton")
            _wait_for_preferences(run, preferences_path, {"IconId": "pine", "ArtworkId": ARTWORK_IDS[1]})
            _open_libraries(client)
            receipt["checks"].append({"followThemeIcon": {
                "icon": _assert_no_imported_mark(client, "icon", identifiers["icon"]),
                "artwork": _assert_current_row(client, "artwork", identifiers["artwork"], ARTWORK_IDS[1]),
            }})

            client.click("AppearanceIcon_" + ICON_IDS[1])
            _wait_for_preferences(run, preferences_path, {"IconId": ICON_IDS[1], "ArtworkId": ARTWORK_IDS[1]})
            client.stop()
            client = run.Client(exe, root, False, desktop=desktop)
            client.start(preserve_settings=True)
            wait_for_workspace(client)
            client.resize(960, 740, allow_offscreen=True)
            _open_libraries(client)
            restored = run.get(preferences_path)
            if restored.get("WorkspaceArtworkOverrides", {}).get("video", {}).get("ArtworkId") != ARTWORK_IDS[0]:
                raise AssertionError(f"workspace override did not survive restart: {restored}")
            receipt["checks"].append({"restart": {
                "artwork": _assert_current_row(client, "artwork", identifiers["artwork"], ARTWORK_IDS[1]),
                "icon": _assert_current_row(client, "icon", identifiers["icon"], ICON_IDS[1]),
            }})
            client.shot(out / "appearance-selection.png")
            if receipt["sha256"] != run.sha(exe):
                raise AssertionError("package changed during appearance selection check")
            receipt["status"] = "PASS"
            return receipt
        finally:
            client.stop()


def main(exe: Path, out: Path) -> dict:
    out.mkdir(parents=True, exist_ok=True)
    name = "LocalAIAppearanceSelection" + default_run.uuid.uuid4().hex[:8]
    desktop_handle = default_run.svc.CreateDesktop(name, 0, default_run.con.MAXIMUM_ALLOWED, None)
    try:
        try:
            result = check(default_run, exe, out, (name, desktop_handle))
        except Exception as error:
            default_run.put(out / "receipt.json", {"status": "FAIL", "exception": str(error)})
            raise
        else:
            default_run.put(out / "receipt.json", result)
            return result
    finally:
        default_run.close_desktop(desktop_handle)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--exe", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    arguments = parser.parse_args()
    main(arguments.exe, arguments.out)
