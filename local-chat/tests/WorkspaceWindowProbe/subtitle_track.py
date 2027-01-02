"""D06 private candidate only. Native pickers + existing synthetic text service. No media playback."""
import base64
import hashlib
import json

import run
from chat_continuity import fixture, restart, run_cases, session, wait_json
from chat_reference import choose, read
from footer_actions import wait_until


def review(exe):
    # First and last must stay outside the authorized range, including when context is enabled.
    source = ("1\r\n00:00:00,000 --> 00:00:01,000\r\nPRIVATE-OPEN\r\n首行\r\n\r\n"
              "2\r\n00:00:01,000 --> 00:00:02,000\r\nA-TWO\r\n\r\n"
              "3\r\n00:00:01,000 --> 00:00:02,000\r\nA-THREE\r\n\r\n"
              "4\r\n00:00:02,000 --> 00:00:03,001\r\nPRIVATE-END")
    content = source.encode("utf-8-sig")
    with fixture(exe, lambda _: [session("A", [], draftInput="PRIVATE-DRAFT")]) as (c, root, doc, req):
        path = root / "渡船.srt"
        path.write_bytes(content)
        ledger = root / "local-chat/data/creative-studio.json"
        trace = root / "chat-service-requests.txt"
        (root / "chat-test-window").write_text("8192", encoding="ascii")
        (root / "reply-to-chat").touch()

        def click(key):
            wait_until(c, lambda: c.info(key)["enabled"])
            c.click(key)

        def menu():
            c.click("HanhuaModeItem")
            actions = wait_until(c, lambda: {"StudioAction", "StudioHomeMore"} &
                                 c.req("interactive-rects")["bounds"].keys())
            if "StudioAction" in actions:
                click("StudioAction")
            else:
                click("StudioHomeMore")
                click("StudioHomeWork")
            click("StudioTranslations")

        def requests():
            if not trace.exists():
                return 0
            return trace.read_text(encoding="utf-8-sig").splitlines().count("/v1/chat/completions")

        def import_source():
            menu()
            click("StudioImportSrt")
            assert run.drive_native_file_picker(c, path) == "selected"
            read(c, "StudioSrtFirst", "PRIVATE-OPEN")
            c.set_value("StudioSrtLanguage", "English")

        import_source()
        choose(c, "cancel")
        assert not ledger.exists() or not run.get(ledger).get("subtitleTracks")
        import_source()
        choose(c)
        read(c, "StudioSrtName", "渡船")
        track, = wait_json(ledger, lambda b: b.get("subtitleTracks"))["subtitleTracks"]
        key = track["id"]
        assert base64.b64decode(track["original"]) == content and not req.exists()
        c.set_value("StudioSrtFrom", "2")
        c.set_value("StudioSrtThrough", "3")
        assert not c.info("StudioSrtTranslate")["enabled"]
        click("StudioSrtPreview")
        read(c, "StudioSrtOriginal2", "A-TWO")
        click("StudioSrtTranslate")
        read(c, "StudioSrtScope", "2–3")
        c.set_value("StudioSrtTerms", "CANCELLED")
        choose(c, "cancel")
        read(c, "StudioSrtRange", "2–3")
        assert not req.exists() and requests() == 0
        click("StudioSrtTranslate")
        assert read(c, "StudioSrtTerms") == ""
        assert not c.req("check", "StudioSrtContext")["isChecked"]
        c.req("check", "StudioSrtContext", "toggle")
        assert c.req("check", "StudioSrtContext")["isChecked"]
        c.set_value("StudioSrtTerms", "captain=船长")
        choose(c)
        read(c, "StudioSrtText2", "private-window-ok", seconds=20)
        assert requests() == 2
        messages = run.get(req)["messages"]
        assert len(messages) == 2 and "PRIVATE" not in str(messages) and "CANCELLED" not in str(messages)
        payload = json.loads(messages[-1]["content"])
        assert payload == dict(targetLanguage="English", terminology="captain=船长", previous="A-TWO",
                               next=None, subtitle="A-THREE")
        click("StudioSrtAdopt2")
        click("StudioSrtEdit3")
        read(c, "StudioSrtWording", "private-window-ok")
        c.set_value("StudioSrtWording", "手改三")
        choose(c)
        read(c, "StudioSrtText3", "手改三")
        choose(c, "cancel")
        restart(c)
        c.resize(880, 720)
        menu()
        click("StudioSrtTrack" + key)
        read(c, "StudioSrtText2", "private-window-ok")
        read(c, "StudioSrtText3", "手改三")
        latest, = run.get(ledger)["subtitleTracks"]
        assert latest["id"] == key and latest["choices"]["3"]["locked"]
        assert latest["choices"]["2"]["accepted"] == "private-window-ok"
        assert base64.b64decode(latest["original"]) == content
        click("StudioSrtExport")
        read(c, "StudioSrtExportScope", "4")
        c.set_value("StudioSrtDuration", "3")
        wait_until(c, lambda: not c.req("dialog-primary-enabled")["enabled"])
        read(c, "StudioSrtBounds", "4")
        c.set_value("StudioSrtDuration", "3.001")
        wait_until(c, lambda: c.req("dialog-primary-enabled")["enabled"])
        choose(c)
        output = root / "final.srt"
        assert run.drive_native_file_picker(c, output, saving=True) == "selected"
        read(c, "StudioSrtNotice", str(output))
        expected = source.replace("A-TWO", "private-window-ok").replace("A-THREE", "手改三").encode("utf-8-sig")
        assert output.read_bytes() == expected and path.read_bytes() == content and requests() == 2
        choose(c, "cancel")
        return dict(source=hashlib.sha256(content).hexdigest(), result=hashlib.sha256(output.read_bytes()).hexdigest(), requests=requests(),
                    selected=[2, 3], same_time=True, original_retained=True, locked_at_reopen=True,
                    boundary_ms=3001, transport="private ModelFixture", control="UI Automation + native file picker")


if __name__ == "__main__":
    run_cases({"srt": review})
