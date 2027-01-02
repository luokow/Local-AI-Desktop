"""Native edit, review, project matching, model request, undo and export checks."""
import time

import run
from chat_continuity import (export, find, fixture, menu_item, pairs, request, restart, run_cases, session, wait_json)
from chat_reference import check_selected_action, choose, read


def flat(text):
    return text.replace("\r\n", "\n").replace("\r", "\n")


def start_edit(c, before, after, reason=""):
    c.click("ReviseAssistantMessage")
    assert flat(read(c, "ChatRevisionDraft", before.splitlines()[0])) == flat(before)
    assert not c.req("dialog-primary-enabled")["enabled"]
    c.set_value("ChatRevisionDraft", after)
    assert c.req("check", "ChatRevisionMore", "toggle")["isChecked"]
    if reason:
        c.set_value("ChatRevisionReason", reason)
    choose(c)
    assert flat(read(c, "ChatRevisionPreview")) == flat(after)
    assert c.req("selected", "ChatRevisionScope")["id"] == "once"


def check(c, index=0):
    key = f"ChatLinkedChange_{index}"
    return c.req("check", key, "toggle")["isChecked"]


def accept(c, scope="once", project="", trigger="", instruction=""):
    if scope != "once":
        c.select("ChatRevisionScope", scope)
        if scope == "project":
            c.set_value("ChatRevisionProject", project)
        c.set_value("ChatRevisionTrigger", trigger)
        c.set_value("ChatRevisionInstruction", instruction)
    choose(c)


def revision(exe):
    before = "周五现场检查 10:30，在 312 室。\n周五检查提醒 10:05，提前 25 分钟。\n周三 10:30 访谈。\n原话「周五检查还是 10:30」。"
    first = before.replace("现场检查 10:30", "现场检查 15:10")
    final = first.replace("10:05", "14:45")
    def configure(_):
        return [session("A", ["写检查和访谈日程", before], draftInput="留着的新草稿"),
                session("B", ["写检查和访谈日程", before])]
    with fixture(exe, configure, exports=True) as (c, root, doc, req):
        start_edit(c, before, first, "只动周五现场检查")
        assert "周三" in read(c, "ChatKeptPositions", "周三")
        assert check(c) and flat(read(c, "ChatRevisionPreview", "14:45")) == final
        assert not check(c) and flat(read(c, "ChatRevisionPreview")) == first
        assert check(c)
        assert not req.exists() and find(run.get(doc))["history"][1]["content"] == before
        accept(c)
        d = wait_json(doc, lambda d: len(find(d).get("revisions", [])) == 1)
        a = find(d)
        assert not d.get("chatRules") and pairs(a)[1][1] == a["history"][1]["content"] == final, d
        assert pairs(find(d, "B"))[1][1] == before and not req.exists()
        restart(c)
        run.wait_value(c, "MessageInput", "留着的新草稿")
        body = export(c, root)
        assert final in body and "10:05" not in body, body
        c.click("ReviseAssistantMessage")
        read(c, "ChatRevisionDraft", "14:45")
        choose(c, "secondary")
        assert flat(read(c, "ChatRevisionBefore", "10:05")) == before
        choose(c)
        after_undo = find(wait_json(doc, lambda d: not find(d).get("revisions")))
        assert pairs(after_undo)[1][1] == after_undo["history"][1]["content"] == before
        assert after_undo["draftInput"] == "留着的新草稿"
        assert not req.exists()
        return dict(before=before, after=final, undo=pairs(after_undo)[1], export=body)


def meeting(exe):
    before = "周五评审会 09:30，312 会议室不变。\n会前提醒 09:15 检查投影。\n周四 09:30 客户回访。\n旧通知原文「周五评审会 09:30」。"
    edit = before.replace("09:30，312", "16:30，312")
    expected = edit.replace("09:15", "16:15")
    def configure(_):
        return [session("A", ["周五评审会提前 15 分钟检查投影。请写通知和提醒。", before])]
    with fixture(exe, configure) as (c, root, doc, req):
        c.click("ReviseAssistantMessage")
        assert flat(read(c, "ChatRevisionDraft", "312")) == before
        c.set_value("ChatRevisionDraft", edit)
        assert c.req("check", "ChatRevisionMore", "toggle")["isChecked"]
        c.set_value("ChatRevisionReason", "地点不变")
        t = time.monotonic()
        choose(c)
        assert flat(read(c,"ChatRevisionPreview", "16:30")) == edit
        preview_time = round(time.monotonic()-t,3)
        assert "周四" in read(c, "ChatKeptPositions")
        assert check(c)
        assert flat(read(c,"ChatRevisionPreview","16:15")) == expected
        accept(c)
        d = wait_json(doc, lambda d: len(find(d).get("revisions", [])) == 1)
        assert pairs(find(d))[1][1] == find(d)["history"][1]["content"] == expected
        assert not d.get("chatRules") and not req.exists()
        return dict(before=before, edited=edit, selected=expected, previewSeconds=preview_time,
                    confirmedSeconds=round(time.monotonic()-t,3), manualEdits=1, acceptedSuggestions=1)


def selection(exe):
    chosen = "麻烦您明天给一下进度。"
    replacement = "明天方便说说进度吗？\n有问题再联系。"
    before = "第一段保留。\r\n\r\n" + chosen + "\n\n末段有 **格式** 和 42 台。"
    expected = before.replace(chosen, replacement)
    def configure(_):
        return [session("A", ["给对方写一封短信", before], draftInput="已有草稿")]
    with fixture(exe, configure) as (c, root, doc, req):
        span = c.req("select-rich-range", "", chosen)
        assert span["selected"] == chosen
        actions = c.req("rects")["bounds"]
        assert "ReviseSelectedText" in actions, "The selection has no local edit action"
        check_selected_action(c, actions, "ReviseSelectedText", span)
        c.click("ReviseSelectedText")
        shown = flat(read(c, "ChatRevisionDraft", chosen))
        assert shown == chosen, shown
        c.set_value("ChatRevisionDraft", replacement)
        assert c.req("check", "ChatRevisionMore", "toggle")["isChecked"]
        choose(c)
        assert flat(read(c, "ChatRevisionPreview", "方便")) == flat(expected)
        choose(c,"secondary")
        assert flat(read(c, "ChatRevisionDraft", "方便")) == replacement
        choose(c)
        accept(c)
        a = find(wait_json(doc, lambda d: len(find(d).get("revisions", [])) == 1))
        assert a["history"][1]["content"] == pairs(a)[1][1] == expected, repr(a["history"][1]["content"])
        assert not req.exists() and a["draftInput"] == "已有草稿"
        restart(c)
        c.click("ReviseAssistantMessage")
        read(c, "ChatRevisionDraft", "方便")
        choose(c, "secondary")
        assert flat(read(c,"ChatRevisionBefore", chosen)) == flat(before)
        choose(c)
        a = find(wait_json(doc, lambda d: not find(d).get("revisions")))
        assert pairs(a)[1][1] == before
        return dict(before=before, selected=chosen, preview=expected, undo=pairs(a)[1][1])


def selection_context(exe):
    """A visible selection must never splice another sentence or a hidden URL."""
    before = ("第一处 **北门**，午后。第二处 北门，傍晚。\n\n"
              "手写 星河\\! 故事。旁白 星河! 保留。\n\n"
              "题头 **North**-Gate。\n\n[地图](https://example.org/North-Gate)\n\n"
              "> 停船。放稳。\n\n│ 停船。\n\n---\n\n旁白 ──────────────── 结束。\n\n"
              "- 停靠。\n\n• 停靠。保留\n\n只改这一句。")
    after = before.removesuffix("只改这一句。") + "只改这一行。"
    other = "乙的独立回复。"
    files = {}

    def configure(root):
        for key in ("A", "B"):
            note = root / (key + ".txt")
            note.write_text(key, encoding="utf-8")
            files[key] = [str(note)]
        return [session("A", ["甲的问题", before], draftInput="甲未发", draftAttachmentPaths=files["A"]),
                session("B", ["乙的问题", other], draftInput="乙未发", draftAttachmentPaths=files["B"])]

    def check_saved(data, expected):
        assert sorted(s["id"] for s in data["sessions"]) == ["A", "B"]
        for key, question, answer, draft in (("A", "甲的问题", expected, "甲未发"),
                                              ("B", "乙的问题", other, "乙未发")):
            item = find(data, key)
            assert pairs(item) == [("你", question), ("AI", answer)], item
            assert [m["content"] for m in item["history"]] == [question, answer], item
            assert item["draftInput"] == draft and item["draftAttachmentPaths"] == files[key], item

    with fixture(exe, configure) as (c, root, doc, req):
        spans = []

        def select(paragraph, prefix, chosen):
            c.req("scroll-transcript-top" if len(spans) < 3 else "scroll-transcript-bottom")
            span = c.req("select-rich-context", paragraph, chosen)
            assert span["selected"] == chosen and span["prefix"] == prefix, span
            assert span["actualStart"] == span["requestedStart"] and span["actualEnd"] == span["requestedEnd"], span
            spans.append(span)
            c.click("ReviseSelectedText")
            return flat(read(c, "ChatRevisionDraft", chosen))

        wrong = []
        for paragraph, prefix, chosen in (
                ("第一处 北门，午后。第二处 北门，傍晚。", "第一处 ", "北门，"),
                ("手写 星河! 故事。旁白 星河! 保留。", "手写 ", "星河!"),
                ("题头 North-Gate。", "题头 ", "North-Gate"),
                ("│ 停船。放稳。", "", "│ 停船。"),
                ("────────────────", "", "────────────────"),
                ("• 停靠。", "", "• 停靠。")):
            shown = select(paragraph, prefix, chosen)
            if shown != before:
                wrong.append(dict(selection=spans[-1], editor=shown))
            choose(c, "cancel")
        check_saved(run.get(doc), before)
        assert not wrong, ("Ambiguous selection must open the complete Markdown reply", wrong)

        # Formatting elsewhere in this reply must not disable editing unambiguous plain text.
        assert select("只改这一句。", "只改", "这一句") == "这一句"
        c.set_value("ChatRevisionDraft", "这一行")
        choose(c)
        check_saved(wait_json(doc, lambda d: len(find(d).get("revisions", [])) == 1), after)
        c.select("SessionPicker", "B")
        assert read(c, "MessageInput", "乙未发") == "乙未发"
        c.select("SessionPicker", "A")
        assert read(c, "MessageInput", "甲未发") == "甲未发"
        restart(c)
        c.click("ReviseAssistantMessage")
        assert flat(read(c, "ChatRevisionDraft", "这一行")) == after
        choose(c, "secondary")
        assert flat(read(c, "ChatRevisionBefore", "这一句")) == before
        choose(c)
        check_saved(wait_json(doc, lambda d: not find(d).get("revisions")), before)
        assert not req.exists()
        return dict(selections=spans, original=before, saved=after, undoAfterRestart=True, other=other)


def selection_links(exe):
    """Opening the full source for an ambiguous selection must not expand the edit."""
    prompt = "列出会议和提醒。"
    before = "周五评审会 09:30 在 312 室开始。\n周五评审会提醒 09:15，提前１５分钟。\n\n09:`30`"
    manual = before.replace("09:30", "16:30")
    linked = manual.replace("提醒 09:15", "提醒 16:15")
    other = "乙稿仍在 09:30 开始。"
    files = {}

    def configure(root):
        for key in ("A", "B"):
            files[key] = root / (key + ".txt")
            files[key].write_text(key, encoding="utf-8")
        return [session(key, [prompt, reply], draftInput=key + "的手改稿", draftAttachmentPaths=[str(files[key])])
                for key, reply in (("A", before), ("B", other))]

    with fixture(exe, configure) as (c, root, doc, req):
        def saved(expected, count):
            data = wait_json(doc, lambda d: len(find(d).get("revisions", [])) == count)
            for key, reply in (("A", expected), ("B", other)):
                item = find(data, key)
                assert pairs(item) == [("你", prompt), ("AI", reply)], item
                assert [m["content"] for m in item["history"]] == [prompt, reply]
                assert item["draftInput"] == key + "的手改稿" and item["draftAttachmentPaths"] == [str(files[key])]
                assert files[key].read_text(encoding="utf-8") == key
            assert not find(data, "B").get("revisions") and not req.exists()

        # Only the first clock occupies one Run. The final clock spans prose and inline code.
        assert c.req("select-rich-range", "", "09:30")["selected"] == "09:30"
        c.click("ReviseSelectedText")
        assert flat(read(c, "ChatRevisionDraft", "09:15")) == before
        c.set_value("ChatRevisionDraft", manual)
        choose(c)
        saved(manual, 1)
        c.select("SessionPicker", "B")
        assert read(c, "MessageInput", "B的手改稿") == "B的手改稿"
        c.select("SessionPicker", "A")
        restart(c)
        c.click("ReviseAssistantMessage")
        assert flat(read(c, "ChatRevisionDraft", "16:30")) == manual
        choose(c, "secondary")
        assert flat(read(c, "ChatRevisionBefore", "09:30")) == before
        choose(c)
        saved(before, 0)

        # The identical full-answer edit, started without a selection, still links the reminder.
        c.click("ReviseAssistantMessage")
        c.set_value("ChatRevisionDraft", manual)
        read(c, "ChatAutoAdjustments", "16:15")
        assert c.req("check", "ChatAutoLink")["isChecked"]
        choose(c)
        saved(linked, 1)
        return dict(before=before, selected=manual, full=linked, undoAfterRestart=True, other=other)


def selection_toolbar(exe):
    chosen = "站台上只剩一把蓝伞。"
    repeated = "末班车已经开走了。"
    original = chosen + "\n\n" + "\n\n".join(f"第{i}段。{repeated}雨落在站台的玻璃棚上。" for i in range(2, 27))
    with fixture(exe, lambda _: [session("A", ["续写", original], draftInput="别动底稿")]) as (c, root, doc, req):
        checks = []
        for width in (1130, 545):
            c.resize(width, 765)
            c.req("scroll-transcript-top")
            if checks:
                # The first selection survives reflow, but Cancel dismissed its
                # commands. A new drag first collapses the old range.
                assert "ReviseSelectedText" not in c.req("rects")["bounds"]
                assert c.req("collapse-rich-range", "", chosen)["selected"] == ""
            span = c.req("select-rich-range", "", chosen)
            assert span["selected"] == chosen
            actions = c.req("rects")["bounds"]
            view = actions["TranscriptList"]
            assert actions["ReviseAssistantMessage"]["y"] > view["y"] + view["h"]
            for name in ("ReviseSelectedText", "QuoteSelectedText", "ConfirmSelectedText",
                         "AddSelectedTextToManuscript", "SendSelectedTextToVideo"):
                check_selected_action(c, actions, name, span)
            c.click("ReviseSelectedText")
            assert read(c, "ChatRevisionDraft", chosen) == chosen
            choose(c, "cancel")
            assert read(c, "MessageInput") == "别动底稿"
            checks.append(dict(width=width, selection=span, edit=actions["ReviseSelectedText"]))
        c.req("scroll-transcript-top")
        c.req("select-rich-range", "", repeated)
        c.click("ReviseSelectedText")
        assert flat(read(c, "ChatRevisionDraft", chosen)) == original
        choose(c, "cancel")
        assert not req.exists() and find(run.get(doc))["history"][1]["content"] == original
        return dict(positions=checks, repeated="full context", cancelled=True)


def money(exe):
    before = "泵 A 数量 2 台，单价 2,200 元保持不变，小计 4,400 元。\n泵 B 数量 2 台，单价 900 元，小计 1,800 元。\n历史报价 4,400 元。"
    one = before.replace("泵 A 数量 2", "泵 A 数量 3")
    expected = one.replace("小计 4,400", "小计 6,600")
    def configure(_):
        return [session("A", ["请更新设备报价", before])]
    with fixture(exe, configure) as (c, root, doc, req):
        c.resize(780, 630)
        start_edit(c, before, one)
        assert check(c) and flat(read(c, "ChatRevisionPreview", "6,600")) == expected
        choose(c, "cancel")
        assert not find(run.get(doc)).get("revisions") and pairs(find(run.get(doc)))[1][1] == before
        start_edit(c, before, one)
        check(c)
        accept(c)
        a = find(wait_json(doc, lambda d: len(find(d).get("revisions", [])) == 1))
        assert a["history"][1]["content"] == expected and not req.exists()
        return dict(expected=expected, saved=pairs(a)[1], cancelFirst=True)



def manage(c):
    menu_item(c, "MoreActionsButton", "ChatRuleMenuButton", "项目与约定…")
    c.click("ChatRuleMenuButton")
    read(c, "ChatProjectName")


def select_project(c, doc, key, project):
    c.select("SessionPicker", key)
    manage(c)
    c.set_value("ChatProjectName", project)
    choose(c)
    wait_json(doc, lambda d: find(d, key).get("project") == project)


def send(c, doc, req, key, question, yes=(), no=(), skip=False):
    before = len(find(run.get(doc), key)["history"])
    c.set_value("MessageInput", question)
    if skip:
        c.click("ReviewChatRules")
        assert "周报" in read(c, "ChatRuleMatch_0")
        assert not c.req("check", "UseChatRule_0", "toggle")["isChecked"]
        choose(c)
    req.unlink(missing_ok=True)
    c.click("SendButton")
    messages = request(req)
    assert messages[-1]["content"] == question
    assert all(x in str(messages) for x in yes) and all(x not in str(messages) for x in no), messages
    saved = find(wait_json(doc, lambda d: len(find(d, key)["history"]) == before + 2), key)
    assert all(x not in str(saved["history"]) for x in yes), "system rule became a normal message"
    return [m["content"] for m in messages if m["role"] == "system"]


def project(exe):
    before = "旧项目的北辰公司收到了 6600 元，细节如下。"
    updated = "本周先说成果，其他细节放在后面。"
    rule = "开头先写本周结论，不补公司名和数字。"
    correction = "开头先写一项具体风险。"
    def configure(_):
        return [session("A", ["写周报", before]), session("B", [], systemInstruction="使用简洁中文。"),
                session("C", [], project="另一个项目")]
    with fixture(exe, configure) as (c, root, doc, req):
        start_edit(c, before, updated)
        accept(c, "project", "松林", "周报、周小结", rule)
        d = wait_json(doc, lambda d: len(d.get("chatRules", [])) == 1)
        assert find(d)["project"] == d["chatRules"][0]["project"] == "松林" and not req.exists()
        restart(c)
        select_project(c, doc, "B", "松林")
        (root / "reply-to-chat").touch()
        first = send(c, doc, req, "B", "请写设备周小结", [rule, "使用简洁中文。"], ["北辰公司", "6600", "松林"])
        skipped = send(c, doc, req, "B", "写一份周报", [], [rule], skip=True)
        send(c, doc, req, "B", "再写一份周报", [rule])
        send(c, doc, req, "B", "说说天气", [], [rule])
        c.select("SessionPicker", "C")
        other = send(c, doc, req, "C", "请写设备周小结", [], [rule, "北辰公司", "松林"])
        c.select("SessionPicker", "B")
        manage(c)
        c.click("ManageChatRule_0")
        read(c, "RuleEditInstruction", rule)
        c.set_value("RuleEditInstruction", correction)
        choose(c)
        wait_json(doc, lambda d: d["chatRules"][0]["instruction"] == correction)
        edited = send(c, doc, req, "B", "改写周报", [correction], [rule])
        manage(c)
        c.click("ManageChatRule_0")
        # The project dialog closes before its asynchronous editor opens.
        # Read the actual rule before toggling or removing it, including after restart.
        read(c, "RuleEditInstruction", correction)
        assert not c.req("check", "RuleEnabled", "toggle")["isChecked"]
        choose(c)
        wait_json(doc, lambda d: not d["chatRules"][0]["enabled"])
        restart(c)
        send(c, doc, req, "B", "写周报", [], [rule, correction])
        manage(c)
        c.click("ManageChatRule_0")
        read(c, "RuleEditInstruction", correction)
        assert not c.req("check", "RuleEnabled")["isChecked"]
        choose(c, "secondary")
        read(c, "ChatRuleRemoval", correction)
        choose(c)
        wait_json(doc, lambda d: not d.get("chatRules"))
        return dict(sameProject=first, skip=skipped, independentProject=other, corrected=edited,
                    disabledAfterRestart=True, removed=True)


def general(exe):
    before = "现将总结告知如下。\n王老师说：“现将总结告知如下。”\n现将总结告知如下。"
    revised = before.replace("现将总结告知如下", "我说下要点", 1)
    rule = "开头用自然口吻，末尾保留原话。"
    def configure(_):
        return [session("A", ["写总结", before], project="西山"), session("B", [], project="东海")]
    with fixture(exe, configure) as (c, root, doc, req):
        start_edit(c, before, revised)
        assert check(c)
        preview = flat(read(c, "ChatRevisionPreview", "王老师"))
        assert preview == "我说下要点。\n王老师说：“现将总结告知如下。”\n我说下要点。"
        accept(c, "global", "", "总结", rule)
        d = wait_json(doc, lambda d: len(d.get("chatRules", [])) == 1)
        assert d["chatRules"][0]["project"] == "" and find(d)["project"] == "西山"
        restart(c)
        c.select("SessionPicker", "B")
        (root / "reply-to-chat").touch()
        active = send(c, doc, req, "B", "写学期总结", [rule], ["王老师", "西山"])
        c.select("SessionPicker", "A")
        c.click("ReviseAssistantMessage")
        read(c, "ChatRevisionDraft")
        choose(c, "secondary")
        read(c, "ChatRevisionBefore")
        choose(c)
        d = wait_json(doc, lambda d: not d.get("chatRules") and not find(d).get("revisions"))
        assert pairs(find(d))[1][1] == before
        c.select("SessionPicker", "B")
        after = send(c, doc, req, "B", "换一个总结", [], [rule])
        return dict(revised=preview, matchedOtherProject=active, afterUndo=after)



def advice(exe):
    import json
    before = "现将结果告知如下。\n烦请于今天回复。\n王老师说：“请务必回复”。\n数量 2 台。"
    after = before.replace("现将结果告知如下", "我说下结果")
    def configure(root):
        proposal = dict(reason="让客户更容易看懂。", trigger="客户回信", instruction="把公文套话改成日常用语，原话除外。",
            suggestions=[dict(before="烦请于今天回复", after="今天方便回我一下吗", reason="同类书面语"),
                         dict(before="请务必回复", after="记得回复", reason="引语"),
                         dict(before="数量 2 台", after="数量 4 台", reason="改数量"),
                         dict(before="并不存在", after="凭空增加", reason="错误位置")])
        run.put(root / "private-advice-response.json", dict(choices=[
            dict(message=dict(role="assistant", content=json.dumps(proposal,ensure_ascii=False)), finish_reason="stop")]))
        return [session("A", ["写一封回信", before], draftInput="私有的另一份草稿"),
                session("B", ["其他会话", "不相关的合同"])]
    with fixture(exe, configure) as (c, root, doc, req):
        start_edit(c, before, after, "语气自然点")
        assert not req.exists()
        c.click("AnalyzeChatRevision")
        messages = request(req)
        response_format = run.get(req)["response_format"]
        assert response_format["type"] == "json_schema"
        schema = response_format["json_schema"]["schema"]
        assert schema["properties"]["suggestions"]["maxItems"] == 3 and not schema["additionalProperties"]
        assert len(messages) == 2 and "原稿" in str(messages) and "用户改稿" in str(messages)
        assert "私有的另一份草稿" not in str(messages) and "不相关的合同" not in str(messages)
        assert "停止" in c.info("AnalyzeChatRevision")["accessibleName"]
        c.click("AnalyzeChatRevision")
        read(c, "ChatAdviceStatus", "已停止")
        assert flat(read(c, "ChatRevisionPreview")) == after
        req.unlink(missing_ok=True)
        (root / "reply-to-chat").touch()
        c.click("AnalyzeChatRevision")
        request(req)
        status = read(c, "ChatAdviceStatus", "1 处", 20)
        assert "3 处" in status and "更容易" in status
        assert flat(read(c, "ChatRevisionPreview")) == after
        assert check(c)
        chosen = after.replace("烦请于今天回复","今天方便回我一下吗")
        assert flat(read(c, "ChatRevisionPreview")) == chosen
        assert len(find(run.get(doc))["history"]) == 2
        accept(c)
        d = wait_json(doc, lambda d: len(find(d).get("revisions", [])) == 1)
        assert pairs(find(d))[1][1] == chosen and not d.get("chatRules")
        assert find(d)["draftInput"] == "私有的另一份草稿"
        return dict(status=status, selected=chosen, cancel=True, request=messages, schema=schema)


CASES = {"edit": revision, "meeting": meeting, "selection": selection, "selection_context": selection_context,
         "selection_toolbar": selection_toolbar, "selection_links": selection_links,
         "money": money, "project": project, "general": general, "advice": advice}


if __name__ == "__main__":
    run_cases(CASES)
