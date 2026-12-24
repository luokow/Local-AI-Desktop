"""Verify that realized ToggleSwitch on tracks follow the selected appearance.

This deliberately reads the native template parts through the private-desktop
hook.  Looking only at a resource key would miss the product failure where the
screen kept Windows' violet toggle after the surrounding page changed theme.
"""
from pathlib import Path
import time

import run
from footer_actions import open_settings
from style_library import reveal_preset


TOGGLE = "StreamResponsesSetting"


def seed_custom_palette(root: Path):
    run.put(root / "local-chat" / "data" / "appearance.json", {
        "PaletteId": "custom", "ArtworkId": "pine", "IconId": "pine",
        "CustomColors": {"Rail": "#2F2738", "Canvas": "#F7F1E6", "Accent": "#B34279"}
    })


def _active_track(snapshot: dict) -> str:
    """The on-state track is rendered by SwitchKnobBounds in the WinUI template."""
    if not snapshot.get("isOn"):
        raise AssertionError("streaming response toggle must be on while verifying its on color")
    track = snapshot["switchKnobBounds"]
    if track is None:
        raise AssertionError(f"WinUI ToggleSwitch template no longer exposes SwitchKnobBounds: {snapshot}")
    color = track.get("color")
    if not color:
        raise AssertionError(f"realized on track has no SolidColorBrush: {track}")
    return color.upper()


def _contrast(first: str, second: str) -> float:
    def channel(value: int) -> float:
        normalized = value / 255
        return normalized / 12.92 if normalized <= .04045 else ((normalized + .055) / 1.055) ** 2.4
    def luminance(value: str) -> float:
        rgb = tuple(int(value[index:index + 2], 16) for index in (1, 3, 5))
        return .2126 * channel(rgb[0]) + .7152 * channel(rgb[1]) + .0722 * channel(rgb[2])
    a, b = luminance(first), luminance(second)
    return (max(a, b) + .05) / (min(a, b) + .05)


def _require_thumb_contrast(snapshot: dict):
    track = _active_track(snapshot)
    thumb = snapshot.get("switchKnobOn")
    if thumb is None or not thumb.get("color"):
        raise AssertionError(f"realized on thumb has no SolidColorBrush: {thumb}")
    ratio = _contrast(track, thumb["color"].upper())
    if ratio < 4.5:
        raise AssertionError(f"ToggleSwitch thumb contrast {ratio:.2f} is below 4.5 against {track}")
    return {"track": track, "thumb": thumb["color"].upper(), "ratio": round(ratio, 2)}


def _show_text_settings(client):
    open_settings(client, "TextSettingsSectionItem", TOGGLE)
    if not client.toggle_state(TOGGLE)["isOn"]:
        client.toggle(TOGGLE)
    # ToggleSwitch fades its state tracks. Let the realized on track settle
    # before taking pixels or reading its brush.
    time.sleep(.22)


def _apply_preset(client, preset: str):
    client.click("AppearanceSettingsSectionItem")
    identifier = "AppearancePreset" + preset[0].upper() + preset[1:]
    reveal_preset(client, identifier)
    client.click(identifier)
    client.click("TextSettingsSectionItem")
    time.sleep(.22)
    if not client.toggle_state(TOGGLE)["isOn"]:
        raise AssertionError(f"{preset} reset the streaming toggle while changing theme")
    # Change state through the native toggle route for every palette. The second
    # activation must leave a realized on track, not a cached visual state.
    client.toggle(TOGGLE)
    if client.toggle_state(TOGGLE)["isOn"]:
        raise AssertionError(f"{preset} did not turn the streaming toggle off")
    client.toggle(TOGGLE)
    if not client.toggle_state(TOGGLE)["isOn"]:
        raise AssertionError(f"{preset} did not restore the streaming toggle on")
    return (_active_track(client.toggle_track_colors(TOGGLE)),
            client.selector_active_indicator("SettingsSectionSelector"))


def verify(client, root: Path, out: Path | None = None):
    """Check same-light, dark, and persisted custom emphasis against actual tracks."""
    _show_text_settings(client)
    initial_snapshot = client.toggle_track_colors(TOGGLE)
    initial = _active_track(initial_snapshot)
    if initial != "#B34279":
        raise AssertionError(f"saved custom accent did not reach the realized ToggleSwitch track: {initial}")

    observed = {"initialCustom": initial, "initialContrast": _require_thumb_contrast(initial_snapshot)}
    # Exercise every shipped palette. Pine and Coast prove same-light changes,
    # Folio covers the reported paper theme, and Orbit/Cinema/Gilt cover dark
    # templates with distinct accents.
    presets = (("pine", "#24624F"), ("coast", "#27648B"), ("lemon", "#694309"),
               ("orbit", "#BDACEB"), ("folio", "#C96B45"), ("cinema", "#E45A4E"),
               ("gilt", "#F4CB75"), ("monotype", "#202020"),
               ("localai", "#343565"), ("ripple", "#0B7068"))
    for preset, accent in presets:
        track, selector_indicator = _apply_preset(client, preset)
        contrast = _require_thumb_contrast(client.toggle_track_colors(TOGGLE))
        observed[preset] = track
        observed[preset + "Contrast"] = contrast
        if track != accent:
            raise AssertionError(
                f"{preset} ToggleSwitch on track stayed {track}, expected {accent}")
        if selector_indicator["color"].upper() != accent:
            raise AssertionError(
                f"{preset} selected settings section indicator did not render {accent}: {selector_indicator}")
        if out and preset in ("folio", "orbit"):
            client.shot(out / f"stream-toggle-{preset}.png")

    if observed["pine"] == observed["coast"]:
        raise AssertionError("same-light presets did not recolor the realized ToggleSwitch track")
    if observed["coast"] == observed["orbit"]:
        raise AssertionError("light-to-dark theme switch did not recolor the realized ToggleSwitch track")
    return {"target": TOGGLE, "tracks": observed,
            "coverage": ["custom-at-startup", "same-light-preset", "cross-light-dark"]}


def main() -> int:
    import argparse
    import tempfile
    import traceback

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--exe", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    receipt = {"status": "RUNNING", "sha256": run.sha(args.exe)}
    run.put(args.out / "receipt.json", receipt)
    with tempfile.TemporaryDirectory(prefix="localai-toggle-theme-", ignore_cleanup_errors=True) as temporary:
        root = Path(temporary)
        client = None
        try:
            client = run.Client(args.exe, root, False)
            client.start(configure=seed_custom_palette)
            client.resize(960, 740)
            receipt["checks"] = verify(client, root, args.out)
            receipt["status"] = "PASS"
        except Exception:
            receipt.update(status="FAIL", exception=traceback.format_exc())
        finally:
            if client:
                client.stop()
            run.put(args.out / "receipt.json", receipt)
    return 0 if receipt["status"] == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
