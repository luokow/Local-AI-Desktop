"""Use a real returned draft, without invoking any translator or model."""
import run
from chat_continuity import fixture, session, find, restart, run_cases, wait_json
from chat_reference import read, choose
from footer_actions import wait_until
from window_layout import normal_close


def exercise(exe, original="", link_only=False, english=False):
    text = "The ship is here."
    answer = "船到了。"
    untouched = "尚未发出的旁稿。"
    language = "en-US" if english else "zh-CN"

    def setup(root):
        (root / "local-chat/data/ui-language.txt").write_text(language, encoding="utf-8")
        return [session("A", [], draftInput=untouched), session("B", [], draftInput="同名另一稿")]

    with fixture(exe, setup) as (c, root, doc, request):
        if english:
            c.resize(530, 730)
        store = root / "local-chat/data/creative-studio.json"

        def click(key):
            wait_until(c, lambda: c.info(key)["enabled"])
            c.click(key)

        def studio(chat=False):
            quick = "MoreActionsButton" if chat else "StudioHomeMore"
            available = wait_until(c, lambda: {"StudioAction", quick} & c.req("interactive-rects")["bounds"].keys())
            if "StudioAction" in available:
                c.click("StudioAction")
            else:
                c.click(quick)
                click("StudioChatHome" if chat else "StudioHomeWork")

        def assert_saved(content, choice):
            book = run.get(store)
            draft, = book["translations"]
            assert draft["id"] == target and draft["text"] == content and draft["original"]["text"] == text
            assert list(book["choices"].values()) == ([item] if choice else []), book["choices"]
            assert find(run.get(doc), "A")["draftInput"] == untouched
            assert find(run.get(doc), "B")["draftInput"] == "同名另一稿"
            assert not request.exists()

        click("HanhuaModeItem")
        studio()
        click("StudioNewTranslation")
        read(c, "StudioOriginal")
        c.set_value("StudioOriginal", text)
        c.set_value("StudioLanguage", "简体中文")
        choose(c)
        assert read(c, "StudioTranslation") == ""
        if original:
            c.set_value("StudioTranslation", original)
        click("StudioTranslateInChat")
        read(c, "MessageInput", original or text)
        c.set_value("MessageInput", answer)
        assert read(c, "MessageInput", answer) == answer
        studio(chat=True)
        click("StudioReturn")
        assert read(c, "StudioAfterText", answer) == answer
        saved = run.get(store)
        target = saved["translations"][0]["id"]
        item = saved["returns"][0]["id"]
        trip = saved["returns"][0]["tripId"]
        assert_saved(original, False)
        if link_only:
            click("StudioAdopt")
            wait_until(c, lambda: c.info("StudioUndo")["enabled"])
            assert_saved(original, True)
            click("StudioUndo")
            wait_until(c, lambda: c.info("StudioAdopt")["enabled"])
            assert_saved(original, False)
            click("StudioAdopt")
            wait_until(c, lambda: c.info("StudioUndo")["enabled"])
            assert_saved(original, True)
            click("StudioBack")
            assert read(c, "StudioTranslation") == original
            click("StudioFill" + item)
        else:
            click("StudioAdoptAndFill")
        if original:
            # No hand edit is replaced until explicitly accepted, even on the old fill path.
            assert read(c, "StudioTranslation") == original
            click("StudioKeepTranslation")
            assert read(c, "StudioTranslation") == original
            click("StudioFill" + item)
            click("StudioReplaceTranslation")
        assert read(c, "StudioTranslation", answer) == answer
        assert_saved(original, link_only)
        click("StudioRevertTranslation")
        assert read(c, "StudioTranslation") == original
        assert_saved(original, link_only)
        click("StudioFill" + item)
        if original:
            click("StudioReplaceTranslation")
        assert read(c, "StudioTranslation", answer) == answer
        edited = "船已到岸。"
        c.set_value("StudioTranslation", edited)
        # Deny file replacement. Both the text and the link must stay unchanged on disk.
        with store.open("rb"):
            # dialog-choice replies only on Closed. A failed save must cancel
            # closing, so press the actual Save draft button and inspect the editor.
            c.click("CloseButton")
            assert c.req("dialog-surface", "count")["count"] == 1
            read(c, "StudioSaveWarning", "Not saved" if english else "未保存")
            assert read(c, "StudioTranslation", edited) == edited
            assert_saved(original, link_only)
        choose(c, "cancel")
        wait_json(store, lambda book: book["translations"][0]["text"] == edited)
        assert_saved(edited, True)
        normal_close(c)
        restart(c)
        if english:
            c.resize(530, 730)
        assert_saved(edited, True)
        click("HanhuaModeItem")
        studio()
        click("StudioTranslations")
        click("StudioDraft" + target)
        assert read(c, "StudioTranslation", edited) == edited
        choose(c, "cancel")
        assert_saved(edited, True)
        studio()
        click("StudioTrips")
        click("StudioTrip" + trip)
        click("StudioCompare" + item)
        read(c, "StudioConflict", "for comparison only" if english else "仅供对照")
        assert not {"StudioAdoptAndFill", "StudioUndo", "StudioAdopt"} & c.req("interactive-rects")["bounds"].keys()
        assert_saved(edited, True)
        return dict(language=language, original=original, linked_first=link_only, restored=True, history_read_only=True, failed_write_preserved=True,
                    saved=edited, reopened=True, sent=False)


if __name__ == "__main__":
    run_cases({"empty": exercise, "hand": lambda exe: exercise(exe, "码头手改。"),
               "link": lambda exe: exercise(exe, "另一份手改。", link_only=True, english=True)})
