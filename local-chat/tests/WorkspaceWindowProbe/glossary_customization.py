"""Private UI acceptance for per-task Hanhua glossaries.

The caller owns the isolated client lifecycle.  This keeps the check usable
from the normal workspace probe without creating a real translation request.
"""

import time

from operations import wait_for_workspace


def _wait_value(client, identifier, expected, seconds=4):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if identifier in client.req("rects")["bounds"]:
            if client.req("value", identifier).get("value", "").splitlines() == expected.splitlines():
                return expected
        time.sleep(.06)
    raise AssertionError(f"{identifier} did not retain {expected!r}")


def verify(client, root):
    """Edit two existing Hanhua tasks and prove their values stay isolated.

    The caller may restart the client after this function, then use the
    persisted `hanhua-sessions.json` values as its restart assertion.
    """
    del root  # the UI writes into the client's isolated root
    def check_editor(source="", translation="", search=""):
        for field, expected in (("Source", source), ("Translation", translation), ("Search", search)):
            _wait_value(client, "HanhuaGlossary" + field, expected)

    client.click("HanhuaModeItem")
    client.select("HanhuaSessionPicker", "hanhua-same-title")
    client.click("HanhuaGlossaryQuickButton")
    # A rejected term remains editable. Shortening it to exactly the limit must work.
    large = "#" + "南" * 11993
    client.set_value("HanhuaGlossaryText", large)
    client.set_value("HanhuaGlossarySource", "A")
    client.set_value("HanhuaGlossaryTranslation", "风铃")
    client.click("HanhuaGlossarySaveEntry")
    _wait_value(client, "HanhuaGlossaryText", large)
    check_editor("A", "风铃")
    bounds = client.req("rects")["bounds"]
    status = bounds["HanhuaGlossaryEntryStatus"]
    bulk = bounds["HanhuaGlossaryText"]
    delete = bounds["HanhuaGlossaryDeleteEntry"]
    assert status["w"] > 0 and status["x"] >= delete["x"] + delete["w"] - 1, (status, delete)
    assert status["x"] + status["w"] <= bulk["x"] + bulk["w"] + 1, (status, bulk)
    client.set_value("HanhuaGlossaryTranslation", "北")
    client.click("HanhuaGlossarySaveEntry")
    _wait_value(client, "HanhuaGlossaryText", large + "\nA = 北")
    check_editor()

    first = "アリス = 爱丽丝\n剣 = 圣剑"
    client.set_value("HanhuaGlossaryText", first)
    _wait_value(client, "HanhuaGlossaryText", first)

    panel = client.req("panel-state", "HanhuaGlossaryClose")
    assert panel["gripHit"] and panel["fieldHit"], panel
    client.focus("HanhuaGlossaryText")
    client.window_key(27)
    time.sleep(.38)
    assert "HanhuaGlossaryText" not in client.req("rects")["bounds"], "Esc left the glossary over the translation"
    assert client.req("focused")["id"] == "HanhuaGlossaryQuickButton"
    client.click("HanhuaGlossaryQuickButton")
    _wait_value(client, "HanhuaGlossaryText", first)
    client.set_value("HanhuaGlossarySearch", "剣")
    client.select("HanhuaGlossaryList", "剣 = 圣剑")
    client.set_value("HanhuaGlossaryTranslation", "宝剑")
    client.select("HanhuaSessionPicker", "hanhua-history")
    check_editor()
    second = "王 = 国王"
    _wait_value(client, "HanhuaGlossaryText", "")
    client.set_value("HanhuaGlossaryText", second)
    _wait_value(client, "HanhuaGlossaryText", second)

    client.set_value("HanhuaGlossarySource", "未确认")
    client.select("HanhuaSessionPicker", "hanhua-same-title")
    _wait_value(client, "HanhuaGlossaryText", first)
    check_editor("剣", "宝剑", "剣")
    client.click("HanhuaGlossarySaveEntry")
    first = first.replace("圣剑", "宝剑")
    _wait_value(client, "HanhuaGlossaryText", first)
    client.select("HanhuaSessionPicker", "hanhua-history")
    check_editor("未确认")
    _wait_value(client, "HanhuaGlossaryText", second)
    client.stop()
    client.history = False
    client.preserve_reading = True
    client.start(preserve_settings=True)
    wait_for_workspace(client)
    client.click("HanhuaModeItem")
    client.select("HanhuaSessionPicker", "hanhua-same-title")
    client.click("HanhuaGlossaryQuickButton")
    _wait_value(client, "HanhuaGlossaryText", first)
    check_editor()
    client.select("HanhuaSessionPicker", "hanhua-history")
    _wait_value(client, "HanhuaGlossaryText", second)
    check_editor()
    return {"firstTask": first, "secondTask": second, "isolated": True, "restart": True}
