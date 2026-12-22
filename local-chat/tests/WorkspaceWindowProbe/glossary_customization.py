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
    client.click("HanhuaModeItem")
    client.select("HanhuaSessionPicker", "hanhua-same-title")
    client.click("HanhuaGlossaryQuickButton")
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
    client.select("HanhuaSessionPicker", "hanhua-history")
    second = "王 = 国王"
    _wait_value(client, "HanhuaGlossaryText", "")
    client.set_value("HanhuaGlossaryText", second)
    _wait_value(client, "HanhuaGlossaryText", second)

    client.select("HanhuaSessionPicker", "hanhua-same-title")
    _wait_value(client, "HanhuaGlossaryText", first)
    client.select("HanhuaSessionPicker", "hanhua-history")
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
    return {"firstTask": first, "secondTask": second, "isolated": True, "restart": True}
