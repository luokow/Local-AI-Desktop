"""Private desktop only. Simulate text, never invoke playback, Win+H or audio capture."""
import run
from chat_continuity import committed, find, fixture, menu_item, restart, run_cases, session
from chat_reference import choose, read
from chat_revision import flat
from footer_actions import wait_until
from overlay_theme import check_dialog_surface


def voice(exe):
    chosen = "渡船回港。"
    original = "未选的前段。" + chosen + "另一处不动。"
    attachment = "甲的设定.txt"
    initial = "结局 A 已手改"
    alternate = "结局 B 保持不变"
    appended = initial + "\n明早出发。"

    def setup(root):
        path = root / attachment
        path.write_text("仅供甲使用。", encoding="utf-8")
        return [session("A", ["继续。", original], draftInput=initial, draftAttachmentPaths=[str(path)]),
                session("B", ["继续。", "留在渡口。"], draftInput=alternate)]

    with fixture(exe, setup) as (c, root, doc, req):
        def menu(item, label):
            menu_item(c, "MoreActionsButton", item, label)
            c.click(item)

        def dictate(action):
            menu("VoiceDictate", "口述草稿…")
            assert read(c, "VoiceBuffer") == ""
            wait_until(c, lambda: c.req("focused")["id"] == "VoiceBuffer")
            c.set_value("VoiceBuffer", "明早出法。")
            c.set_value("VoiceBuffer", "明早出发。")
            if action == "cancel":
                check_dialog_surface(c, preview=False)
            assert read(c, "VoiceBuffer") == "明早出发。"
            assert read(c, "MessageInput") == initial
            assert not req.exists()
            choose(c, action)
            wait_until(c, lambda: c.req("focused")["id"] == "MessageInput")
            assert not req.exists()

        seen = []
        for width in (1110, 545):
            c.resize(width, 765)
            c.req("scroll-transcript-top")
            c.req("select-rich-range", "", "未选的前段。")
            assert c.req("select-rich-range", "", chosen)["selected"] == chosen
            c.click("VoiceReadSelection")
            assert read(c, "VoicePreview", chosen) == chosen
            assert read(c, "VoiceStatus")
            if "VoiceStop" in c.req("interactive-rects")["bounds"]:
                assert not c.info("VoiceStop")["enabled"]
            check_dialog_surface(c, preview=True)
            assert c.req("select-range", "MessageInput", "已手改")["selected"] == "已手改"
            menu("VoiceReadInput", "朗读输入选段…")
            assert read(c, "VoicePreview", "已手改") == "已手改"
            choose(c, "cancel")
            assert c.req("text-selection", "MessageInput")["selected"] == "已手改"
            dictate("cancel")
            assert read(c, "MessageInput") == initial
            dictate("primary")
            assert flat(read(c, "MessageInput", "明早出发。")) == appended
            menu("VoiceUndo", "撤回上次口述")
            assert read(c, "MessageInput") == initial
            assert attachment in c.info("PreviewChatAttachment_0")["accessibleName"]
            seen.append(dict(width=width, preview=chosen, undo=initial))

        c.resize(1110, 810)
        c.req("select-rich-range", "", "未选的前段。")
        c.req("select-rich-range", "", chosen)
        c.click("AddSelectedTextToManuscript")
        c.click("ReviewManuscript")
        assert read(c, "ManuscriptBody", chosen) == chosen
        choose(c)
        assert read(c, "ManuscriptEdit", chosen) == chosen
        changed = "渡船悄悄回港。"
        c.set_value("ManuscriptEdit", changed)
        assert c.req("select-range", "ManuscriptEdit", "悄悄")["selected"] == "悄悄"
        c.click("ManuscriptReadSelection")
        assert read(c, "VoicePreview", "悄悄") == "悄悄"
        check_dialog_surface(c, preview=False)
        assert read(c, "ManuscriptEdit") == changed
        choose(c, "cancel")
        assert read(c, "ManuscriptBody", chosen) == chosen
        choose(c, "cancel")
        dictate("primary")
        committed(doc, lambda s: flat(s["draftInput"]) == appended)
        c.select("SessionPicker", "B")
        assert read(c, "MessageInput", alternate) == alternate
        c.select("SessionPicker", "A")
        assert flat(read(c, "MessageInput", "明早出发。")) == appended
        restart(c)
        assert flat(read(c, "MessageInput", "明早出发。")) == appended
        data = run.get(doc)
        assert find(data, "B")["draftInput"] == alternate
        assert find(data)["history"][1]["content"] == original
        assert find(data)["manuscript"]["parts"][0]["text"] == chosen
        assert len(find(data)["history"]) == 2 and not req.exists()
        assert find(data)["draftAttachmentPaths"] == [str(root / attachment)]
        return dict(checks=seen, restored=appended, requests=0, audio="not invoked")


def reading_speed(exe, english=False):
    sample = "渡船回港。"
    title = "只在本机校读。"

    def configure(root):
        if english:
            (root / "local-chat/data/ui-language.txt").write_text("en-US", encoding="utf-8")
        return [session("A", ["下一句", sample], draftInput=title)]

    with fixture(exe, configure) as (c, root, doc, req):
        c.resize(525 if english else 1020, 765)
        assert c.req("select-rich-range", "", sample)["selected"] == sample
        c.click("VoiceReadSelection")
        assert read(c, "VoicePreview", sample) == sample
        status = read(c, "VoiceStatus")
        if "VoiceChoice" not in c.req("interactive-rects")["bounds"]:
            assert ("No local voice" if english else "本机朗读不可用") in status
            choose(c, "cancel")
            assert not req.exists()
            return dict(voices="unavailable", status=status, requests=0)
        assert "VoiceSpeed" in c.req("interactive-rects")["bounds"], "No speaking rate in the review dialog"
        def speed():
            return c.req("selected", "VoiceSpeed")["id"]
        assert speed() == "100"
        for key in ("125", "80"):
            c.select("VoiceSpeed", key)
            assert speed() == key and read(c, "VoicePreview") == sample
            assert not c.info("VoiceStop")["enabled"] and not req.exists()
        choose(c, "cancel")
        assert read(c, "MessageInput") == title
        c.req("select-range", "MessageInput", title)
        c.click("MoreActionsButton")
        c.expose_chat_menu_item("VoiceReadInput")
        wait_until(c, lambda: "VoiceReadInput" in c.req("interactive-rects")["bounds"])
        c.click("VoiceReadInput")
        assert read(c, "VoicePreview", title) == title and speed() == "80"
        assert not c.info("VoiceStop")["enabled"] and not req.exists()
        choose(c, "cancel")
        assert find(run.get(doc))["draftInput"] == title
        return dict(default=100, selected=[125, 80], nextSelection=80, status=status, requests=0, playback=False)


if __name__ == "__main__":
    run_cases({"voice": voice, "speed": reading_speed, "speed_en": lambda exe: reading_speed(exe, True)})
