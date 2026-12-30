"""Exercise the installed app's style editor against its private appearance store."""
from PIL import Image, ImageColor
import time
import run
from brand_pixels import compare
from footer_actions import reveal_all_presets, reveal_preset, wait_until


# Gallery-only compatibility assets must remain usable in independently saved
# combinations after their matching preset cards are replaced.
LEGACY_ARTWORK = "apricot"
LEGACY_ICON = "tempo"


def check_gallery(client, expected_opening_columns=None):
    frame = client.req("rects")
    cards = {key: box for key, box in frame["bounds"].items() if key.startswith("AppearancePreset")}
    assert cards, "The style gallery has no selectable cards"
    found = []
    for key, rect in cards.items():
        assert rect["w"] > 0 and rect["h"] > 0 and rect["x"] >= 0 and rect["x"] + rect["w"] <= frame["width"] + 1, key
        for other, box in found:
            assert not run.geometry.intersects(rect, box), f"Gallery cards overlap: {key}, {other}"
        found.append((key, rect))
    if expected_opening_columns is not None:
        top = min(box["y"] for box in cards.values())
        first_row = sorted((box for box in cards.values() if abs(box["y"] - top) <= 3), key=lambda box: box["x"])
        assert len(first_row) == expected_opening_columns, (
            f"Opening gallery must expose {expected_opening_columns} theme cards, found {len(first_row)}")
        assert all(first_row[index]["x"] + first_row[index]["w"] <= first_row[index + 1]["x"]
                   for index in range(expected_opening_columns - 1)), (
                       f"Opening theme cards do not form distinct columns: {first_row}")
    return list(cards)


def check_colors(path, colors, artwork_ground):
    with Image.open(path) as image:
        image = image.convert("RGB")
        samples = dict((color, pixels) for pixels, color in image.getcolors(image.width * image.height))
    for role in ("Rail", "Canvas"):
        target = ImageColor.getrgb(colors[role])
        if role == "Canvas":
            # The workspace draws the chosen artwork over the paper at 16% opacity.
            # A transparent corner leaves the selected canvas colour intact.
            alpha = .16 * artwork_ground[3] / 255
            target = tuple(round((1 - alpha) * channel + alpha * over) for channel, over in zip(target, artwork_ground))
        count = sum(area for color, area in samples.items() if max(abs(a-b) for a, b in zip(color, target)) <= 1)
        if count < 1500:
            raise AssertionError(f"{path.name}: {role} {colors[role]} covers only {count} pixels")


def capture_style(client, path, colors, artwork_ground):
    # Saved colors are available before WinUI finishes decoding the artwork and mark.
    deadline = time.monotonic() + 6
    with Image.open(client.exe.parent / "Assets" / "BrandCinema.png") as mark:
        while True:
            frame = client.req("rects")
            client.shot(path)
            try:
                assert "BrandIconImage" in frame["bounds"], f"{path.name}: sidebar mark has not been laid out"
                check_colors(path, colors, artwork_ground)
                with Image.open(path) as image:
                    assert compare(image, mark, frame["bounds"]["BrandIconImage"], frame["scale"])["matched"], path
                return
            except AssertionError:
                if time.monotonic() >= deadline:
                    raise
                time.sleep(.12)


def inspect(client, config, out, receipt, open_appearance):
    def manage():
        client.expand("AppearanceStyleManagerExpander")
        bounds = client.req("rects")["bounds"]
        assert any(key.startswith("AppearanceEditStyle_") for key in bounds)
        assert not any(key.startswith("AppearanceManageStyle_") for key in bounds), "Style manager duplicates the gallery's Apply action"

    def field(id, text):
        client.set_value("AppearanceStyle" + id, text)

    def item(prefs, key):
        return next(style for style in prefs["Saved"] if style["Id"] == key)

    def choice(which, name):
        answer = client.req("dialog-choice", which)
        assert name in answer["title"], f"Confirmation targets the wrong style: {answer}"
        assert answer["result"] == ("Primary" if which == "primary" else "None"), answer

    def remove(key, name):
        client.click("AppearanceRemoveStyle_" + key)
        choice("primary", name)

    before = run.get(config)
    open_appearance()
    folio, cinema = "AppearancePresetFolio", "AppearancePresetCinema"
    card = wait_until(client, lambda: client.info(folio))
    assert card["canDrag"] and card["allowDrop"]
    assert run.get(config) == before, "Opening Appearance changed persisted preferences"

    def leading_cards():
        bounds = client.req("rects")["bounds"]
        cards = [key for key in bounds if key.startswith("AppearancePreset")]
        return sorted(cards, key=lambda key: (bounds[key]["y"], bounds[key]["x"]))[:4]

    # Check the displayed order, including the actual neighbour on the first row.
    # The storage catalog also serves other pickers which keep their own order.
    opening = [folio, cinema, "AppearancePresetPine", "AppearancePresetOrbit"]
    wait_until(client, lambda: leading_cards() == opening)
    client.req("scroll-into-view", folio, "center")
    client.req("context-menu-open", folio)
    wait_until(client, lambda: client.info("StyleLater_folio")["enabled"])
    assert not client.info("StyleEarlier_folio")["enabled"], "the first style cannot move earlier"
    client.click("StyleLater_folio")
    wait_until(client, lambda: leading_cards() == [cinema, folio, *opening[2:]])
    moved = run.get(config)
    assert moved["StyleOrder"][:4] == ["cinema", "folio", "pine", "orbit"]
    for name in ("PaletteId", "ArtworkId", "IconId", "Saved"):
        if name in before:
            assert moved[name] == before[name], f"Reordering changed {name}"
    manage()
    client.click("AppearanceResetStyleOrder")
    wait_until(client, lambda: leading_cards() == opening)
    assert not run.get(config).get("StyleOrder"), "Reset left a custom ordering in the store"
    reveal_preset(client, "AppearancePresetFolio")
    client.click("AppearancePresetFolio")
    check_gallery(client, expected_opening_columns=4)
    manage()
    current = run.get(config)
    client.click("AppearanceNewStyleButton")
    field("Name", "独立校色")
    field("RailColor", "#2F2738")
    field("CanvasColor", "#F7F1E6")
    field("AccentColor", "#724955")
    client.select("AppearanceStyleArtworkPicker", LEGACY_ARTWORK)
    client.select("AppearanceStyleIconPicker", LEGACY_ICON)
    client.click("AppearanceSaveStyleButton")
    prefs = run.get(config)
    key = prefs["PaletteId"]
    check_gallery(client, expected_opening_columns=4)
    added = item(prefs, key)
    assert len(prefs["Saved"]) == len(current["Saved"]) + 1
    assert (added["Name"], added["ArtworkId"], added["IconId"]) == (
        "独立校色", LEGACY_ARTWORK, LEGACY_ICON)

    preset_id = "AppearancePreset" + key[:1].upper() + key[1:]
    reveal_preset(client, preset_id)
    client.req("scroll-into-view", preset_id, "center")
    client.req("context-menu-open", preset_id)
    wait_until(client, lambda: client.info("StyleEdit_" + key)["enabled"])
    client.click("StyleEdit_" + key)
    assert client.req("value", "AppearanceStyleName")["value"] == "独立校色"
    client.click("AppearanceStyleAccentSwatch")
    wait_until(client, lambda: client.req("set", "AppearanceStyleAccentSwatchPicker", "#273D59"))
    assert client.req("value", "AppearanceStyleAccentColor")["value"] == "#273D59"
    field("Name", "仅用于取消")
    field("CanvasColor", "#000000")
    client.click("AppearanceCancelStyleEditorButton")
    assert run.get(config) == prefs, "Cancelling an editor draft changed persisted preferences"
    client.click("AppearanceEditStyle_" + key)
    field("Name", "松山")
    client.click("AppearanceSaveStyleButton")
    assert "AppearanceStyleName" in client.req("rects")["bounds"] and run.get(config) == prefs, "Duplicate name lost the draft"
    field("Name", "晚间校色")
    field("CanvasColor", "#EBEFF2")
    field("AccentColor", "#713746")
    client.select("AppearanceStyleArtworkPicker", "folio")
    client.select("AppearanceStyleIconPicker", "cinema")
    client.click("AppearanceStylePlacementBackground")
    # The draft must visibly use its own palette and placement without writing
    # appearance.json.  Before the live-preview change this kept the saved
    # Apricot/header preview until the Save button was pressed.
    wait_until(client, lambda: "AppearancePreviewArtwork" not in client.req("rects")["bounds"])
    assert client.req("value", "CurrentAppearanceText")["value"] in ("预览中，尚未保存", "Previewing, not saved")
    draft_preview = out / "style-editor-draft.png"
    client.shot(draft_preview)
    with Image.open(draft_preview).convert("RGB") as image:
        swatch = client.req("rects")["bounds"]["CurrentAccentSwatch"]
        x = round((swatch["x"] + swatch["w"] / 2) * client.req("rects")["scale"])
        y = round((swatch["y"] + swatch["h"] / 2) * client.req("rects")["scale"])
        assert image.getpixel((x, y)) == ImageColor.getrgb("#713746"), "draft accent did not reach the preview"
    assert run.get(config) == prefs, "Live preview wrote the style before Save"
    client.req("scroll-into-view", "StyleEditor")
    client.click("AppearanceSaveStyleButton")
    prefs = run.get(config)
    edited = item(prefs, key)
    colors = {"Rail": "#2F2738", "Canvas": "#EBEFF2", "Accent": "#713746"}
    assert prefs["PaletteId"] == key and len(prefs["Saved"]) == len(current["Saved"]) + 1
    assert (edited["Name"], edited["Colors"], edited["ArtworkId"], edited["IconId"], edited["Placement"]) == (
        "晚间校色", colors, "folio", "cinema", "background")
    # Cancellation returns the visible preview to the saved combination and
    # does not turn a temporary color into a persisted change.
    client.click("AppearanceEditStyle_" + key)
    field("AccentColor", "#1C5C4A")
    wait_until(client, lambda: client.req("value", "CurrentAppearanceText")["value"] in ("预览中，尚未保存", "Previewing, not saved"))
    client.click("AppearanceCancelStyleEditorButton")
    assert "预览中" not in client.req("value", "CurrentAppearanceText")["value"]
    assert run.get(config) == prefs, "Cancelling a live preview wrote the draft"
    reveal_preset(client, "AppearancePresetCoast")
    client.click("AppearancePresetCoast")
    reveal_preset(client, preset_id)
    client.req("scroll-into-view", preset_id, "center")
    client.click(preset_id)
    assert run.get(config)["IconId"] == "cinema" and run.get(config)["Placement"] == "background"
    client.select("AppearanceIconPicker", "orbit")
    assert run.get(config)["PaletteId"] == key
    client.click("AppearanceFollowThemeIconButton")
    assert run.get(config)["IconId"] == "cinema", "Follow theme lost the saved style's own mark"
    client.click("CloseSettingsButton")
    with Image.open(client.exe.parent / "Assets" / "ConversationFolio.png") as artwork:
        artwork_ground = artwork.convert("RGBA").getpixel((0, 0))
    for mode, (nav, *_) in run.MODES.items():
        client.click(nav)
        path = out / f"custom-style-{mode}.png"
        capture_style(client, path, colors, artwork_ground)

    client.stop()
    client.start()
    client.resize(960, 740)
    path = out / "custom-style-restart.png"
    capture_style(client, path, colors, artwork_ground)
    assert run.get(config)["PaletteId"] == key
    open_appearance()
    manage()
    client.resize(710, 700)
    check_gallery(client)
    last_preset = "AppearancePresetRipple"
    reveal_preset(client, last_preset)
    client.req("scroll-into-view", last_preset)
    time.sleep(.25)
    frame = client.req("rects")
    card = frame["bounds"][last_preset]
    viewport = frame["bounds"]["SettingsContentScrollViewer"]
    assert run.contains(viewport, card), f"The final built-in style is clipped after scrolling: {card}, {viewport}"
    client.shot(out / "style-gallery-narrow.png")
    client.resize(960, 740)
    client.click("AppearanceEditStyle_" + key)
    assert client.req("value", "AppearanceStyleName")["value"] == "晚间校色"
    assert client.req("selected", "AppearanceStyleIconPicker")["id"] == "cinema"
    client.click("AppearanceCancelStyleEditorButton")
    client.click("AppearanceRemoveStyle_" + key)
    choice("cancel", "晚间校色")
    assert run.get(config)["PaletteId"] == key and item(run.get(config), key) == edited
    remove(key, "晚间校色")
    wait_until(client, lambda: key not in {s["Id"] for s in run.get(config)["Saved"]})
    prefs = run.get(config)
    assert prefs["PaletteId"] != key and key not in {s["Id"] for s in prefs["Saved"]}
    assert prefs["IconLibrary"] == current["IconLibrary"] and prefs["Saved"] == current["Saved"]

    reveal_preset(client, "AppearancePresetFolio")
    client.click("AppearancePresetFolio")
    client.click("AppearanceEditStyle_folio")
    field("Name", "纸墨试印")
    client.select("AppearanceStyleIconPicker", LEGACY_ICON)
    client.click("AppearanceSaveStyleButton")
    assert run.get(config)["PaletteId"] == "folio" and run.get(config)["IconId"] == LEGACY_ICON
    assert "纸墨试印" in client.info("AppearancePresetFolio")["accessibleName"]
    client.click("AppearanceRestoreStyle_folio")
    choice("primary", "纸墨试印")
    wait_until(client, lambda: run.get(config)["IconId"] == "folio")
    assert run.get(config)["IconId"] == "folio" and "试印" not in client.info("AppearancePresetFolio")["accessibleName"]
    remove("folio", "纸墨")
    wait_until(client, lambda: "AppearancePresetFolio" not in client.req("rects")["bounds"])
    assert "AppearancePresetFolio" not in client.req("rects")["bounds"] and run.get(config)["PaletteId"] != "folio"
    client.stop()
    client.start()
    client.resize(960, 740)
    open_appearance()
    manage()
    assert "AppearancePresetFolio" not in client.req("rects")["bounds"]
    assert "AppearanceEditStyle_" + key not in client.req("rects")["bounds"]
    # A hidden built-in has a reversible restore action in the management view.
    client.click("AppearanceRestoreStyle_folio")
    reveal_preset(client, "AppearancePresetFolio")
    client.click("AppearancePresetFolio")
    restored = run.get(config)
    assert restored["ArtworkId"] == restored["IconId"] == restored["PaletteId"] == "folio"
    assert client.info("AppearancePresetFolio")["accessibleName"] == "应用纸墨外观"
    receipt["styleLibrary"] = {"id": key, "created": added, "edited": edited, "restoredBuiltIn": "folio"}
    receipt["steps"].extend(["open-without-write", "card-order-reset", "card-edit-color",
                            "create-style", "cancel-edit", "duplicate-name-keeps-draft", "edit-same-id",
                            "apply-three-pages", "persist-after-restart", "remove-active-saved",
                            "edit-active-builtin", "hide-persist-restore-builtin"])
