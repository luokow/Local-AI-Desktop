"""Exercise the task-local visual glossary and image-result entry points.

This runs against a private Local AI root. It intentionally does not launch a
translation engine, game copy, file picker, or external review tool.
"""

from pathlib import Path

from footer_actions import wait_until
import run


GLOSSARY_INPUTS = (
    "HanhuaGlossarySearch",
    "HanhuaGlossarySource",
    "HanhuaGlossaryTranslation",
    "HanhuaGlossaryText",
)
NON_DEFAULT_INPUT_FONT_SIZE = 23


def prepare_working_hanhua(root):
    """Seed a selected source so the glossary is tested from a real task state."""
    source = root / "visual-glossary-source"
    source.mkdir()
    sessions_path = root / "local-chat/data/hanhua-sessions.json"
    sessions = run.get(sessions_path)
    active = sessions["active_id"]
    session = next(item for item in sessions["sessions"] if item["id"] == active)
    session.update(sourcePath=str(source), kind="image", jobId=None,
                   resultStatus=None, resultOutputPath=None, resultMessage=None)
    run.put(sessions_path, sessions)


def _normal_lines(value):
    return value.replace("\r\n", "\n").replace("\r", "\n")


def _require_input_font_size(client, expected):
    """Assert the user-visible input-size preference reaches every glossary editor.

    `text-layout` is intentionally a narrow test-hook operation: it reports the
    realized TextBox FontSize rather than inspecting XAML or the binding graph.
    The literal expected value comes from this isolated fixture, not the product
    conversion helper, so removal of any one input binding remains observable.
    """
    observed = {}
    for control in GLOSSARY_INPUTS:
        client.req("scroll-into-view", control, "center")
        layout = client.req("text-layout", control)
        font = layout["font"]
        if abs(font - expected) > .1:
            raise AssertionError(
                f"{control}: input font was {font}, expected {expected}")
        observed[control] = font
    return observed


def verify(client, root, out=None):
    client.click("HanhuaModeItem")
    bounds = client.req("rects")["bounds"]
    assert "HanhuaSourcePath" in bounds, "glossary must start from a selected source"
    assert "HanhuaGlossaryQuickButton" in bounds, "selected source did not enter the editable task state"
    client.click("HanhuaGlossaryQuickButton")
    for control in ("HanhuaGlossaryText", "HanhuaGlossarySearch", "HanhuaGlossaryList",
                    "HanhuaGlossarySource", "HanhuaGlossaryTranslation",
                    "HanhuaGlossarySaveEntry", "HanhuaGlossaryNewEntry",
                    "HanhuaGlossaryDeleteEntry"):
        assert control in client.req("rects")["bounds"], f"Missing visual glossary control {control}"
    expected = run.get(root / "local-chat/data/reading-layout.json").get("InputFontSize", 15)
    input_fonts = _require_input_font_size(client, expected)

    # Keep CRLF support explicit: visual edits must not lose comment or unknown
    # lines when a glossary originated in an imported Windows text file.
    original = "# keep this comment\r\nアリス = 爱丽丝\r\nアリス = 艾丽丝\r\nthis line is deliberately not parsed"
    client.set_value("HanhuaGlossaryText", original)
    wait_until(client, lambda: _normal_lines(client.req("value", "HanhuaGlossaryText")["value"])
               == _normal_lines(original))
    if out:
        client.shot(out / "glossary.png")
    client.set_value("HanhuaGlossarySearch", "爱丽丝")
    wait_until(client, lambda: client.info("HanhuaGlossaryList")["enabled"])
    client.select("HanhuaGlossaryList", "アリス = 爱丽丝")
    client.set_value("HanhuaGlossaryTranslation", "爱丽丝（更新）")
    client.click("HanhuaGlossarySaveEntry")
    updated = wait_until(client, lambda: client.req("value", "HanhuaGlossaryText")["value"])
    assert "アリス = 爱丽丝（更新）" in updated and "アリス = 艾丽丝" in updated
    client.set_value("HanhuaGlossarySearch", "更新")
    wait_until(client, lambda: client.info("HanhuaGlossaryList")["enabled"])
    client.set_value("HanhuaGlossarySource", "ボブ")
    client.set_value("HanhuaGlossaryTranslation", "鲍勃")
    client.click("HanhuaGlossarySaveEntry")
    result = wait_until(client, lambda: client.req("value", "HanhuaGlossaryText")["value"])
    assert "# keep this comment" in result and "this line is deliberately not parsed" in result
    assert "ボブ = 鲍勃" in result
    return {"visualGlossary": True, "preservedUnknownLines": True, "crlf": True,
            "updatedTerm": True, "addedTerm": True, "inputFonts": input_fonts}


def main() -> int:
    """Run the glossary check alone on a fresh private desktop."""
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
    with tempfile.TemporaryDirectory(prefix="localai-visual-translation-", ignore_cleanup_errors=True) as temporary:
        client = None
        try:
            client = run.Client(args.exe, Path(temporary), False)
            client.ratios = {"InputFontSize": NON_DEFAULT_INPUT_FONT_SIZE}
            client.start(configure=prepare_working_hanhua)
            from operations import wait_for_workspace
            wait_for_workspace(client)
            client.resize(960, 740)
            receipt["checks"] = verify(client, Path(temporary), args.out)
            assert set(receipt["checks"]["inputFonts"].values()) == {NON_DEFAULT_INPUT_FONT_SIZE}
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
