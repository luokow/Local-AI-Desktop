"""Reading commands change the active transcript, independently of the source and page preferences."""
import run
from operations import wait_for_workspace
from footer_actions import wait_until


def verify(client, root, out):
    data = root / "local-chat/data"
    path = data / "reading-layout.json"
    client.click("ChatModeItem")
    client.click("RailHistory_Chat_chat-history")
    selected = client.req("selected", "SessionPicker")["id"]
    def adjust(font, spacing):
        client.click("MoreActionsButton")
        wait_until(client, lambda: client.info("EditReadingHere")["enabled"])
        client.click("EditReadingHere")
        wait_until(client, lambda: client.info("InlineBodySize")["enabled"])
        client.req("set", "InlineBodySize", str(font))
        client.req("set", "InlineLineSpacing", str(spacing))
        client.select("InlineReadingWidth", "720")
        client.req("set", "InlineInputSize", "18")
        wait_until(client, lambda: run.get(path).get("BodyFontSize") == font)
    original_font = run.get(path).get("BodyFontSize", 17)
    adjust(18, 115)
    client.click("UndoInlineReading")
    wait_until(client, lambda: run.get(path)["BodyFontSize"] == original_font)
    adjust(20, 120)
    client.click("FinishInlineReading")
    prefs = run.get(path)
    assert prefs["ChatReadingWidth"] == 720 and prefs["InputFontSize"] == 18
    assert prefs["LineSpacingPercent"] == 120 and prefs["BodyFontSize"] == 20
    assert client.req("selected", "SessionPicker")["id"] == selected
    client.shot(out / "reading.png")
    client.stop()
    client.history = False
    client.preserve_reading = True
    client.start(preserve_settings=True)
    wait_for_workspace(client)
    client.click("SettingsButton")
    client.click("ReadingSettingsSectionItem")
    assert float(client.req("value","ReadingBodyFontSizeSetting")["value"]) == 20
    return {"body": 20, "line": 120, "width": 720, "undo": True, "sameSession": True}

