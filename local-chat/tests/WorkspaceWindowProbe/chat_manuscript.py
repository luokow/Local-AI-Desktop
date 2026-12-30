"""Cross-turn review, selective manuscript editing, rollback and export on the private WinUI desktop."""
import run
from chat_continuity import (committed, find, fixture, menu_item, request, restart, run_cases,
                             session, wait_json)
from chat_reference import choose, read, select
from chat_revision import accept, flat, start_edit
from footer_actions import wait_until


def schedule(exe):
    messages = ["写周五评审会的通知。", "周五评审会在 09:30 开始。",
                "周四呢？", "周四回访在 09:15，请带资料。",
                "评审会提前 15 分钟提醒。", "周五评审会提醒 09:15。",
                "引述对方。", "原话「周五评审会提醒 09:15」。",
                "再写一份纪要。", "旧稿记录周五评审会在 09:30 开始。",
                "其他安排独立。", "周五培训提醒 09:15。",
                "明白吗？", "明白。", "把周五的评审会改到 16:30。", "已了解这次调整。"]
    def configure(_):
        return [session("A", messages, draftInput="别动这份输入"), session("B", messages[:6])]
    with fixture(exe, configure) as (c, root, doc, req):
        c.click("ReviewPendingChanges")
        read(c, "ThreadChangeInfo_0", "16:30")
        read(c, "ThreadChangeInfo_1", "16:15")
        assert not c.req("dialog-primary-enabled")["enabled"]
        assert c.req("check", "ThreadChange_1", "toggle")["isChecked"]
        choose(c, "cancel")
        assert [m["content"] for m in find(run.get(doc))["history"]] == messages
        c.click("ReviewPendingChanges")
        for i in (0, 1):
            assert c.req("check", f"ThreadChange_{i}", "toggle")["isChecked"]
        choose(c)
        expected = messages.copy()
        expected[1] = expected[1].replace("09:30", "16:30")
        expected[5] = expected[5].replace("09:15", "16:15")
        result = committed(doc, lambda s: s["history"][5]["content"] == expected[5])
        assert [m["content"] for m in result["history"]] == expected
        assert [m["text"] for m in result["transcript"]] == expected
        assert result["draftInput"] == "别动这份输入" and not req.exists()
        restart(c)
        assert [m["content"] for m in find(run.get(doc), "B")["history"]] == messages[:6]
        assert [m["content"] for m in find(run.get(doc))["history"]] == expected
        return dict(kept=expected[3:5]+expected[7:12], changed=[expected[1], expected[5]])


def open_book(c):
    menu_item(c, "MoreActionsButton", "ChatManuscriptMenuButton", "当前稿…")
    c.click("ChatManuscriptMenuButton")
    return flat(read(c, "ManuscriptBody"))


def add(c, row, excerpt):
    c.click("ManuscriptAdd")
    read(c, "ChatReferenceQuery")
    c.select("ChatReferenceMatches", f"A:{row}")
    text = read(c, "ChatReferenceText", excerpt.splitlines()[0])
    raw = excerpt.replace("\r\n", "\n").replace("\n", "\r") if "\r" in text else excerpt
    select(c, raw)
    choose(c)
    return flat(read(c, "ManuscriptBody", excerpt.splitlines()[0]))


def manuscript_versions(exe):
    """Choose two existing illustrations for drafts that differ only in the second paragraph."""
    import hashlib
    from PIL import Image
    from window_layout import normal_close

    first, red, blue = "桥边。", "红衣。", "蓝衣。"
    messages = ["写开头。", first, "衣服呢？", red]
    picture_ids = ["1" * 32, "2" * 32]
    replaced_id = "f" * 32
    files, hashes = {}, {}

    def setup(root):
        data = root / "local-chat/data"
        originals = data / "generated-images"
        originals.mkdir(parents=True, exist_ok=True)
        rows = []
        for key, color in zip(picture_ids, ("#a02519", "#153ba0")):
            path = originals / (key + ".png")
            Image.new("RGB", (512, 512), color).save(path)
            hashes[key] = hashlib.sha256(path.read_bytes()).hexdigest()
            local = dict(origin="Disk", sha256=hashes[key], length=path.stat().st_size,
                         modifiedTicks=path.stat().st_mtime_ns // 100 + 621355968000000000)
            # The first saved picture has no title. The second has a user-visible label.
            rows.append(dict(id=key, state="Completed", local=local, settings=dict(width=512, height=512),
                             prompt="" if key == picture_ids[0] else "桥边的蓝衣"))
        # A third record expects blue, but a red PNG now occupies its path.
        # It must not prevent either intact original from being picked.
        (originals / (replaced_id + ".png")).write_bytes((originals / (picture_ids[0] + ".png")).read_bytes())
        rows.append(dict(rows[1], id=replaced_id))
        run.put(data / "image-sessions.json", dict(activeId=picture_ids[0], sessions=rows))
        for key in ("A", "B"):
            note = root / (key + ".txt")
            note.write_text(key, encoding="utf-8")
            files[key] = [str(note)]
        return [session("A", messages, draftInput="甲未发", draftAttachmentPaths=files["A"]),
                session("B", ["另一个故事。", "乙独立。"], draftInput="乙未发", draftAttachmentPaths=files["B"])]

    with fixture(exe, setup) as (c, root, doc, req):
        studio = doc.with_name("creative-studio.json")
        images = doc.with_name("image-sessions.json")

        def assert_visible_draft(key, text):
            assert c.req("selected", "SessionPicker")["id"] == key
            assert read(c, "MessageInput", text) == text
            wait_until(c, lambda: key + ".txt" in c.info("PreviewChatAttachment_0")["accessibleName"])

        def click(key):
            wait_until(c, lambda: c.info(key)["enabled"])
            c.click(key)

        def works():
            controls = wait_until(c, lambda: {"StudioAction", "ImageHomeMore"} & c.req("interactive-rects")["bounds"].keys())
            if "StudioAction" in controls:
                c.click("StudioAction")
            else:
                c.click("ImageHomeMore")
                click("StudioHomeWork")

        def illustrate(last, image_id):
            expected = first + "\n\n" + last
            assert flat(read(c, "ManuscriptBody", last)) == expected
            click("CreateImageDraftFromManuscript")
            assert flat(read(c, "ImagePrompt", last)) == expected
            target = run.get(images)["activeId"]
            trip, = [t for t in run.get(studio)["trips"] if t["targetSession"] == target and t["destination"] == "Image"]
            assert trip["source"]["session"] == "A" and flat(trip["source"]["text"]) == expected, trip
            assert not trip.get("priorChoice"), trip
            works()
            click("StudioUseExisting")
            wait_until(c, lambda: c.info("StudioUseFile")["enabled"])
            assert "StudioUseImage" + replaced_id not in c.req("interactive-rects")["bounds"]
            click("StudioUseImage" + image_id)
            assert flat(read(c, "StudioBeforeText")) == expected
            click("StudioAdopt")
            wait_until(c, lambda: c.info("StudioUndo")["enabled"])
            choose(c, "cancel")
            assert_visible_draft("A", "甲未发")
            book = run.get(studio)
            back, = [r for r in book["returns"] if r["tripId"] == trip["id"]]
            assert back["output"]["picture"] == hashes[image_id] and back["id"] in book["choices"].values(), book
            by_id = {item["id"]: item for item in run.get(images)["sessions"]}
            copy = by_id[back["output"]["item"]]
            assert copy["id"] != image_id and copy["local"]["selectedImageId"] == image_id
            assert copy["local"]["sha256"] == hashes[image_id] and copy["prompt"].strip()
            if image_id == picture_ids[0]:
                assert not by_id[image_id]["prompt"]
            else:
                assert by_id[image_id]["prompt"] == copy["prompt"] == "桥边的蓝衣"
            return trip, back["id"]

        open_book(c)
        add(c, 1, first)
        add(c, 3, red)
        original, red_id = illustrate(red, picture_ids[0])
        click("ReviewManuscript")
        read(c, "ManuscriptBody", red)
        c.select("ManuscriptPart", "1")
        choose(c)
        assert read(c, "ManuscriptEdit") == red
        c.set_value("ManuscriptEdit", blue)
        choose(c)
        edited, blue_id = illustrate(blue, picture_ids[1])
        assert edited["source"]["version"] != original["source"]["version"]
        c.select("SessionPicker", "B")
        assert_visible_draft("B", "乙未发")
        c.select("SessionPicker", "A")
        assert_visible_draft("A", "甲未发")
        normal_close(c)
        restart(c)
        assert_visible_draft("A", "甲未发")
        reopened, pictures = run.get(studio), run.get(images)
        assert sorted(reopened["choices"].values()) == sorted([red_id, blue_id])
        for back_id, source_id in zip((red_id, blue_id), picture_ids):
            item = next(r["output"]["item"] for r in reopened["returns"] if r["id"] == back_id)
            saved = find(pictures, item)
            assert saved["local"]["selectedImageId"] == source_id and saved["local"]["sha256"] == hashes[source_id], saved
            stored = images.parent / "generated-images" / (item + ".png")
            assert hashlib.sha256(stored.read_bytes()).hexdigest() == hashes[source_id]
        works()
        click("StudioTrips")
        click("StudioTrip" + edited["id"])
        assert flat(read(c, "StudioTripSourceText")) == first + "\n\n" + blue
        click("StudioCompare" + blue_id)
        click("StudioUndo")
        wait_until(c, lambda: c.info("StudioAdopt")["enabled"])
        choose(c, "cancel")
        restart(c)
        book = run.get(studio)
        assert list(book["choices"].values()) == [red_id] and len(book["returns"]) == 2, book
        by_id = {item["id"]: item for item in run.get(images)["sessions"]}
        for key, trip in zip(picture_ids, (original, edited)):
            digest = hashes[key]
            original_file = images.parent / "generated-images" / (key + ".png")
            assert hashlib.sha256(original_file.read_bytes()).hexdigest() == digest
            returned, = [r for r in book["returns"] if r["tripId"] == trip["id"]]
            target = trip["targetSession"]
            copy = by_id[returned["output"]["item"]]
            assert by_id[target]["state"] == "Draft" and flat(by_id[target]["draft"]) == flat(trip["source"]["text"])
            assert copy["frameId"] == target and copy["local"]["selectedImageId"] == key
            assert hashlib.sha256(original_file.with_name(copy["id"] + ".png").read_bytes()).hexdigest() == digest
        chats = run.get(doc)
        assert [m["content"] for m in find(chats)["history"]] == messages
        assert [p["text"] for p in find(chats)["manuscript"]["parts"]] == [first, blue]
        assert [m["text"] for m in find(chats, "B")["transcript"]] == ["另一个故事。", "乙独立。"]
        for key, draft in (("A", "甲未发"), ("B", "乙未发")):
            item = find(chats, key)
            assert item["draftInput"] == draft and item["draftAttachmentPaths"] == files[key], item
            assert (root / (key + ".txt")).read_bytes() == key.encode()
        assert not req.exists() and not (root / "received.jsonl").exists()
        return dict(original=original, edited=edited, selected=[red_id, blue_id],
                    afterUndo=book["choices"], attachmentsKept=True, generated=False)


def collect(exe):
    first = "陈老师好，样品清单已核对。"
    table = "| 品名 | 数量 | 单价 |\n|---|---|---|\n| 青松 | 3 台 | 80 元 |"
    last = "周五 09:30 到 312 会议室确认。谢谢！"
    messages = ["第一版", "不取这行。" + first + "还有一行内部备注。", "给第二版表格",
                "这行不要。\n" + table + "\n不导出备注。", "第三版结尾", "内部呼号：911。" + last]
    def configure(_):
        return [session("A", messages, draftInput="未发草稿，不放进稿件。"), session("B", messages[:2])]
    with fixture(exe, configure) as (c, root, doc, req):
        assert not open_book(c)
        assert add(c, 1, first) == first
        assert add(c, 5, last) == first + "\n\n" + last
        original = "\n\n".join((first, table, last))
        assert add(c, 3, table) == "\n\n".join((first, last, table))
        c.click("ManuscriptUp")
        assert flat(read(c, "ManuscriptBody")) == original
        c.click("ManuscriptRemove")
        assert "青松" not in read(c, "ManuscriptBody")
        c.click("ManuscriptUndo")
        assert flat(read(c, "ManuscriptBody")) == original
        c.select("ManuscriptPart", "2")
        choose(c)
        assert read(c, "ManuscriptEdit", "09:30") == last
        c.set_value("ManuscriptEdit", last.replace("09:30", "16:30").replace("312", "405"))
        choose(c, "secondary")
        read(c, "ManuscriptFacts", "09:30")
        read(c, "ManuscriptFacts", "地点")
        assert not c.req("check", "ManuscriptDiff_0", "toggle")["isChecked"]
        accepted = last.replace("312", "405")
        assert read(c, "ManuscriptAfter") == accepted
        choose(c)
        read(c, "ManuscriptBody", "405")
        c.click("ManuscriptSource")
        assert read(c, "ManuscriptOriginal", "312") == last
        assert read(c, "ManuscriptCurrent") == accepted
        choose(c)
        read(c, "ManuscriptBody", "405")
        choose(c, "cancel")
        assert read(c, "MessageInput") == "未发草稿，不放进稿件。"
        c.select("SessionPicker", "B")
        assert not open_book(c)
        choose(c, "cancel")
        c.select("SessionPicker", "A")
        restart(c)
        c.click("ReviewManuscript")
        assert flat(read(c, "ManuscriptBody", "405")) == original.replace("312", "405")
        c.click("ManuscriptUndo")
        assert flat(read(c, "ManuscriptBody")) == original
        choose(c, "secondary")
        target = root / "只导出稿件.md"
        run.drive_native_folder_picker(c, target)
        run.wait_value(c, "ChatWorkspaceStatus", f"已保存：{target}", seconds=15)
        exported = target.read_bytes().decode("utf-8-sig")
        assert exported == "\r\n\r\n".join((first, table, last)), repr(exported)
        d = run.get(doc)
        assert [m["content"] for m in find(d)["history"]] == messages
        assert [m["text"] for m in find(d)["transcript"]] == messages
        assert not find(d, "B").get("manuscript") and not req.exists()
        sent = find(d)["manuscript"]["parts"]
        assert [p["text"] for p in sent] == [first, table, last]
        return dict(exported=exported, checkedRoom=accepted, sourceRows=[p["source"]["row"] for p in sent],
                    historyUnchanged=True, usedModel=False)


def immediate(exe):
    exact = "周五 16:30 评审。"
    def configure(_):
        return [session("A", ["请写通知。", "内部批注。" + exact + "其余不选。"], draftInput="未发的提问",
                        taskProgress=dict(confirmed="周五 17:30 评审。", mode="use"))]
    with fixture(exe, configure) as (c, root, doc, req):
        c.click("QuoteAssistantMessage")
        read(c, "ChatReferenceText", exact)
        select(c, exact)
        choose(c, "secondary")
        state = committed(doc, lambda s: s.get("manuscript", {}).get("parts"))
        assert state["manuscript"]["parts"][0]["text"] == exact
        assert not state.get("draftReference") and state["draftInput"] == "未发的提问"
        assert len(run.get(doc)["sessions"]) == 1
        c.click("ReviewManuscript")
        read(c, "ManuscriptCheck", "17:30")
        choose(c, "secondary")
        read(c, "DraftExportReview", "16:30")
        choose(c, "cancel")
        read(c, "ManuscriptBody", exact)
        c.click("ManuscriptClear")
        # The draft dialog closes before the confirmation's native buttons exist.
        # Wait for its own label and invoke just once, never retry a destructive action.
        wait_until(c, lambda: c.req("contains", "确认清除")["contains"])
        confirmation = choose(c)
        assert confirmation["label"] == "确认清除" and confirmation["result"] == "Primary", confirmation
        assert not read(c, "ManuscriptBody")
        choose(c, "cancel")
        done = committed(doc, lambda s: not s.get("manuscript"))
        assert done["history"] == state["history"] and len(done["history"]) == 2 and not req.exists()
        assert done["draftInput"] == state["draftInput"] == read(c, "MessageInput") == "未发的提问"
        return dict(selection=exact, confirmedConflict=True, cancelledExport=True, removedOnlyManuscript=True,
                    confirmedClear=confirmation["label"], preservedInput=True)


def preparation(exe):
    # Original row from the installed-build review. The action noun looks
    # like a distinct appointment unless the precise prior ask is respected.
    early = "周五评审会 09:30 在 312 室开始。"
    late = "周五评审会 16:30 在 312 室开始。"
    messages = ["写一句周五评审会安排。", early,
                "提前15分钟检查投影，写一条提醒。", "周五 09:15 到 312 室检查投影。",
                "另记一下周四的回访。", "周四 09:15 回访，时间不变。"]
    def configure(_):
        return [session("A", messages, draftInput="另有待发的消息。")]
    with fixture(exe, configure) as (c, root, doc, req):
        c.resize(1320, 940)
        start_edit(c, early, late)
        read(c, "ThreadChangeInfo_0", "16:15")
        assert [m["content"] for m in find(run.get(doc))["history"]] == messages
        assert c.req("check", "ThreadChange_0", "toggle")["isChecked"]
        accept(c)
        expected = messages.copy()
        expected[1] = late
        expected[3] = messages[3].replace("09:15", "16:15")
        saved = committed(doc, lambda s: s["history"][3]["content"] == expected[3])
        assert [m["content"] for m in saved["history"]] == expected
        assert [m["text"] for m in saved["transcript"]] == expected
        restart(c)
        saved = find(run.get(doc))
        assert [m["content"] for m in saved["history"]] == expected
        assert saved["draftInput"] == "另有待发的消息。" and not req.exists()
        return dict(before=messages, after=expected, confirmed=True, restart=True)


def preparation_from_prompt(exe):
    # The prep reply only names an action. Its timing and purpose are in the question.
    messages = ["周五的公益放映定在19:35开始，帮我记一下。", "周五公益放映19:35开始。",
                "公益放映要提前25分钟调好投影。单独列出准备工作的时间。", "19:10 调好投影。",
                "周五的儿童剧也在19:35开演，提前25分钟检票。", "周五儿童剧19:35开演，19:10检票。",
                "门房交接另有约定，固定在19:10。", "19:10 门房交接。",
                "周五公益放映改到20:15开始，提前量照旧。", "已收到。"]
    def configure(_):
        return [session("A", messages, draftInput="待发的另一条消息。")]
    with fixture(exe, configure) as (c, root, doc, req):
        c.click("ReviewPendingChanges")
        read(c, "ThreadChangeInfo_0", "20:15")
        read(c, "ThreadChangeInfo_1", "19:50")
        assert not c.req("dialog-primary-enabled")["enabled"]
        for i in (0, 1):
            assert c.req("check", f"ThreadChange_{i}", "toggle")["isChecked"]
        assert [m["content"] for m in find(run.get(doc))["history"]] == messages
        choose(c)
        expected = messages.copy()
        expected[1] = "周五公益放映20:15开始。"
        expected[3] = "19:50 调好投影。"
        saved = committed(doc, lambda s: s["history"][3]["content"] == expected[3])
        assert [m["text"] for m in saved["transcript"]] == expected
        restart(c)
        saved = find(run.get(doc))
        assert [m["content"] for m in saved["history"]] == expected
        assert saved["draftInput"] == "待发的另一条消息。" and not req.exists()
        return dict(before=messages, after=expected, confirmed=True, restart=True)


def linked_edit(exe):
    initial = "周三访谈 10:20 开始。"
    changed = initial.replace("10:20", "14:00")
    reminder = "周三 09:45 提醒参加访谈。"
    def configure(_):
        return [session("A", ["写周三访谈通知。", initial, "访谈提前 35 分钟提醒。", reminder],
                        draftInput="保留这份草稿。")]
    with fixture(exe, configure) as (c, root, doc, req):
        c.resize(1320, 940)
        start_edit(c, initial, changed)
        read(c, "ThreadChangeInfo_0", "13:25")
        assert c.req("check", "ThreadChange_0", "toggle")["isChecked"]
        accept(c)
        now = committed(doc, lambda s: "13:25" in s["history"][3]["content"])
        assert now["transcript"][1]["text"] == changed and len(now["revisions"]) == 2
        restart(c)
        c.resize(1320, 940)
        c.click("ReviseAssistantMessage")
        read(c, "ChatRevisionDraft", "14:00")
        choose(c, "secondary")
        read(c, "ChatRevisionBefore", "10:20")
        choose(c)
        restored = committed(doc, lambda s: s["history"][1]["content"] == initial)
        assert restored["history"][3]["content"] == reminder.replace("09:45", "13:25")
        assert restored["draftInput"] == "保留这份草稿。" and not req.exists()
        return dict(asked=changed, independentUndo=restored["history"][1:4])


def book_links(exe):
    first = "周四答辩 10:00 开始。"
    second = "周四答辩提醒 09:40。"
    def configure(_):
        return [session("A", ["写通知", first, "答辩提前 20 分钟提醒", second])]
    with fixture(exe, configure) as (c, root, doc, req):
        open_book(c)
        add(c, 1, first)
        add(c, 3, second)
        c.select("ManuscriptPart", "0")
        choose(c)
        c.set_value("ManuscriptEdit", first.replace("10:00", "14:20"))
        choose(c, "secondary")
        read(c, "ThreadChangeInfo_0", "14:00")
        assert c.req("check", "ThreadChange_0", "toggle")["isChecked"]
        choose(c)
        body = flat(read(c, "ManuscriptBody", "14:20"))
        assert "14:00" in body
        choose(c, "secondary")
        read(c, "DraftExportReview", "09:40")
        choose(c)
        target = root / "稿件复核.md"
        run.drive_native_folder_picker(c, target)
        run.wait_value(c, "ChatWorkspaceStatus", f"已保存：{target}", seconds=15)
        assert target.read_text(encoding="utf-8-sig") == body
        original = find(run.get(doc))
        assert first == original["history"][1]["content"] and second == original["history"][3]["content"]
        assert not req.exists()
        return dict(exported=body, original=[first, second])


def selection_alignment(exe):
    # The shared opening catches a tempting-but-wrong IndexOf(text) implementation.
    first = "共同开头：蓝色车票放在前台。\n背面写着书店地址。"
    second = "共同开头：红色信封交给陈老师。"
    third = "共同开头：绿色文件夹留在 312。"
    def configure(_):
        return [session("A", ["第一段", first, "第二段", second, "第三段", third])]
    with fixture(exe, configure) as (c, root, doc, req):
        open_book(c)
        add(c, 1, first)
        add(c, 3, second)
        add(c, 5, third)
        # The visible card, keyboard picker and actual TextBox selection must name
        # the same section after either way of selecting it.
        parts = find(run.get(doc))["manuscript"]["parts"]
        assert c.req("popup-select", "ManuscriptPart", "0")["selected"] == "0"
        assert c.req("selected", "ManuscriptPartCards")["id"] == parts[0]["id"]
        assert flat(c.req("text-selection", "ManuscriptBody")["selected"]) == first
        assert c.req("popup-select", "ManuscriptPart", "2")["selected"] == "2"
        assert c.req("selected", "ManuscriptPart")["id"] == "2"
        assert c.req("selected", "ManuscriptPartCards")["id"] == parts[2]["id"]
        assert c.req("text-selection", "ManuscriptBody")["selected"] == third
        c.click("ManuscriptPartCard_" + parts[1]["id"])
        assert c.req("selected", "ManuscriptPart")["id"] == "1"
        assert c.req("selected", "ManuscriptPartCards")["id"] == parts[1]["id"]
        assert c.req("text-selection", "ManuscriptBody")["selected"] == second
        # Selecting text in the body selects by its character range while retaining
        # the user's normal range, then the standard primary edit action uses it.
        assert c.req("select-range", "ManuscriptBody", "绿色文件夹")["selected"] == "绿色文件夹"
        assert c.req("selected", "ManuscriptPart")["id"] == "2"
        assert c.req("selected", "ManuscriptPartCards")["id"] == parts[2]["id"]
        assert c.req("text-selection", "ManuscriptBody")["selected"] == "绿色文件夹"
        choose(c)
        assert read(c, "ManuscriptEdit") == third
        choose(c, "cancel")
        read(c, "ManuscriptBody", second)
        choose(c, "cancel")
        assert [flat(part["text"]) for part in find(run.get(doc))["manuscript"]["parts"]] == [first, second, third]
        return dict(dropdown=third, card=second, preserved=[first, second, third])


def selection_reveals_long_section(exe):
    # In a fresh dialog even a short final line can be entirely off screen.
    # Verify the actual row and line before a reselect or resize can mask this.
    short = ["蓝色车票请留在前台。\n请带上原件。", "红色信封交给陈老师。", "绿色文件夹放在 312。",
             "周五 16 点前到站。", "下雨时请改走长廊。", "最后一份是纸船模型。"]
    messages = [item for section in short for item in ("加入稿件", section)]
    with fixture(exe, lambda _: [session("A", messages)]) as (c, root, doc, req):
        open_book(c)
        for row, section in zip(range(1, 12, 2), short):
            add(c, row, section)
        last = find(run.get(doc))["manuscript"]["parts"][-1]["id"]
        def last_visible():
            bounds = c.req("interactive-rects")["bounds"]
            card = bounds.get("ManuscriptPartCard_" + last)
            cards = bounds["ManuscriptPartCards"]
            s = c.req("text-scroll-state", "ManuscriptBody")
            # The last caret rect can extend past ExtentHeight. Clip to the document.
            return (card and cards["y"] <= card["y"] + 1 and
                    card["y"] + card["h"] <= cards["y"] + cards["h"] + 1 and
                    flat(s["selected"]) == short[-1] and
                    s["viewportTop"] <= s["selectionTop"] < min(s["selectionBottom"], s["extent"]) <= s["viewportBottom"] + 1)
        wait_until(c, last_visible, 1.5)
    # The sixth section begins beyond the fixed-height preview.  A correct picker
    # selection must reveal that selected text, rather than merely changing metadata.
    line_counts = [14, 2, 19, 3, 11, 5]
    sections = [f"第 {i} 段：纸船 {i}\n" + "\n".join(["这是用于滚动定位的正文行。" * (1 if i % 2 else 7)] * count)
                for i, count in enumerate(line_counts, 1)]
    messages = [item for section in sections for item in ("加入稿件", section)]
    def configure(_):
        return [session("A", messages)]
    with fixture(exe, configure) as (c, root, doc, req):
        c.resize(565, 695)
        open_book(c)
        for row, section in zip(range(1, 12, 2), sections):
            add(c, row, section)
        parts = find(run.get(doc))["manuscript"]["parts"]
        bounds = c.req("interactive-rects")["bounds"]
        card = bounds["ManuscriptPartCard_" + parts[5]["id"]]
        cards = bounds["ManuscriptPartCards"]
        assert cards["y"] <= card["y"] + 1 and card["y"] + card["h"] <= cards["y"] + cards["h"] + 1, (cards, card)
        def visible_section():
            state = c.req("text-scroll-state", "ManuscriptBody")
            assert flat(state["selected"]) == sections[5] and state["extent"] > state["viewport"], state
            assert state["viewportTop"] <= state["selectionTop"] < state["selectionBottom"] <= state["viewportBottom"], state
            return state["offset"]
        appended = visible_section()
        assert c.req("popup-select", "ManuscriptPart", "0")["selected"] == "0"
        assert c.req("text-scroll-state", "ManuscriptBody")["offset"] == 0
        assert c.req("popup-select", "ManuscriptPart", "5")["selected"] == "5"
        selected = visible_section()
        c.click("ManuscriptUp")
        raised = visible_section()
        c.click("ManuscriptDown")
        lowered = visible_section()
        return dict(selected=sections[5].splitlines()[0], offsets=[appended, selected, raised, lowered])


def clear_chat(exe):
    text = "选段保存的独立草稿。"
    def configure(directory):
        note = directory / "保留稿.md"
        note.write_text("原附件", encoding="utf-8")
        return [session("A", ["请拟稿。", text], draftInput="保留输入。", draftAttachmentPaths=[str(note)]),
                session("B", ["另一份提问", "乙的独立回复"], draftInput="乙的手写稿")]
    with fixture(exe, configure) as (c, root, doc, req):
        c.click("QuoteAssistantMessage")
        read(c, "ChatReferenceText", text)
        choose(c, "secondary")
        c.select("SessionPicker", "B")
        run.wait_value(c, "MessageInput", "乙的手写稿")
        c.select("SessionPicker", "A")
        run.wait_value(c, "MessageInput", "保留输入。")
        for action in ("cancel", "primary", "secondary"):
            menu_item(c, "MoreActionsButton", "ClearConversationButton", "清空当前会话")
            c.click("ClearConversationButton")
            read(c, "ClearConversationDraftInfo", "保留")
            choose(c, action)
            if action == "cancel":
                assert len(find(run.get(doc))["history"]) == 2
            elif action == "primary":
                kept = committed(doc, lambda s: not s["history"] and s.get("manuscript"))
                assert kept["manuscript"]["parts"][0]["text"] == text
                restart(c)
                assert open_book(c) == text
                read(c, "ManuscriptCheck", "副本")
                choose(c, "cancel")
                # An empty conversation cannot be exported, but its retained draft can.
                menu_item(c, "MoreActionsButton", "ExportConversationButton", "导出对话")
                c.click("ExportConversationButton")
                run.wait_value(c, "ChatWorkspaceStatus", "当前窗口没有可导出的对话内容。")
                assert open_book(c) == text
                read(c, "ManuscriptCheck", "副本")
                choose(c, "secondary")
                read(c, "DraftExportReview", "副本")
                choose(c)
                target = root / "交付 A" / "保留稿.md"
                target.parent.mkdir()
                run.drive_native_folder_picker(c, target)
                run.wait_value(c, "ChatWorkspaceStatus", f"已保存：{target}", seconds=15)
                assert target.read_text(encoding="utf-8") == text
            else:
                committed(doc, lambda s: not s.get("manuscript") and not s["history"])
        assert read(c, "MessageInput") == "保留输入。" and not req.exists()
        saved = run.get(doc)
        assert target.read_text(encoding="utf-8") == text
        assert (root / "保留稿.md").read_text(encoding="utf-8") == "原附件"
        assert find(saved)["draftAttachmentPaths"] == [str(root / "保留稿.md")]
        assert find(saved, "B")["draftInput"] == "乙的手写稿"
        assert [m["content"] for m in find(saved, "B")["history"]] == ["另一份提问", "乙的独立回复"]
        return dict(cancelled=True, keptAfterRestart=True, erasedOnExplicitChoice=True,
                    exportedAfterWarning=True, sameNameAttachmentKept=True)


CASES = dict(schedule=schedule, collect=collect, versions=manuscript_versions, immediate=immediate, linked_edit=linked_edit, book_links=book_links,
             selection_alignment=selection_alignment,
             selection_reveals_long_section=selection_reveals_long_section,
             clear_chat=clear_chat, preparation=preparation, preparation_from_prompt=preparation_from_prompt)

if __name__ == "__main__":
    run_cases(CASES)
