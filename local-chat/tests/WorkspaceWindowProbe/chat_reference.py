"""References must be selected in the app and checked at the model boundary."""
import time

import run
from chat_continuity import (find, fixture, menu_item, normal_close, pairs, request, restart,
                             run_cases, session, wait_for_workspace, wait_json)


def read(c, key, expected=None, seconds=6):
    end = time.monotonic() + seconds
    last = None
    while time.monotonic() < end:
        try:
            last = c.req("value", key)["value"]
            if expected is None or expected in last:
                return last
        except RuntimeError as error:
            last = str(error)[:220]
        time.sleep(.09)
    raise AssertionError((key, expected, last))


def check_selected_action(c, boxes, key, span=None):
    # XAML returns each transform independently. Compare actual pixel edges,
    # including the reserved tool row, then check what a pointer would hit.
    area = boxes["TranscriptShell"]
    button = boxes[key]
    def px(dip):
        return round(dip * c.dpi / 96)
    for pos, size in (("x", "w"), ("y", "h")):
        assert px(area[pos]) <= px(button[pos]) < px(button[pos]+button[size]) <= px(area[pos]+area[size]), (key, button, area)
    if span is not None:
        assert px(button["y"]+button["h"]) <= px(span["top"]) or px(button["y"]) >= px(span["bottom"]), (key, button, span)
    point = f"{button['x']+button['w']/2},{button['y']+button['h']/2}"
    assert c.req("hit-test-point",key,point)["ownsFirst"], (key, point)
    return button


def choose(c, action="primary"):
    result = c.req("dialog-choice", action)
    time.sleep(.24)
    return result


def select(c, sentence):
    assert c.req("select-range", "ChatReferenceText", sentence)["selected"] == sentence


def direct(exe):
    sentence = "给出相关位置，保留不同用途的例外。"
    text = "前一段不带走。" + sentence + "后一段也不要。"
    def configure(root):
        return [session("A", ["先前的问题", text], draftInput="原对话没写完"),
                session("B", ["同名的讨论", "同名的旧回复"])]
    with fixture(exe, configure) as (c, root, doc, req):
        c.click("QuoteAssistantMessage")
        assert read(c, "ChatReferenceText", sentence) == text
        select(c, sentence)
        c.select("ChatReferencePurpose", "method")
        choose(c)
        data = wait_json(doc, lambda d: d["activeId"] not in ("A", "B")
                         and find(d, d["activeId"]).get("draftReference"))
        new_id = data["activeId"]
        quote = find(data, new_id)["draftReference"]
        assert quote["excerpt"] == sentence and quote["purpose"] == "method", quote
        assert quote["sessionId"] == "A" and quote["speaker"] == "AI"
        assert find(data)["draftInput"] == "原对话没写完" and pairs(find(data))[1][1] == text
        assert not req.exists()
        c.set_value("MessageInput", "换成周报怎么做？")
        c.select("SessionPicker", "A")
        run.wait_value(c, "MessageInput", "原对话没写完")
        c.select("SessionPicker", new_id)
        run.wait_value(c, "MessageInput", "换成周报怎么做？")
        restart(c)
        c.click("ReviewChatReference")
        read(c, "ChatReferenceText", sentence)
        choose(c, "cancel")
        (root / "reply-to-chat").touch()
        c.click("SendButton")
        sent = request(req)
        wire = sent[-1]["content"]
        assert all(w not in str(sent) for w in ("前一段", "后一段", "同名的旧回复", "先前的问题"))
        assert sentence in wire and "思路" in wire and "换成周报怎么做？" in wire, sent
        data = wait_json(doc, lambda d: len(find(d, new_id)["history"]) == 2)
        s = find(data, new_id)
        assert not s.get("draftReference") and s["history"][0]["sources"]["reference"] == quote
        assert "引用" in pairs(s)[0][1] and "同名测试" in pairs(s)[0][1]
        restart(c)
        c.click("ViewChatSource")
        assert read(c, "SentChatExcerpt") == sentence
        choose(c, "secondary")
        run.wait_value(c, "MessageInput", "原对话没写完")
        c.select("SessionPicker", new_id)
        c.click("EditUserMessageButton")
        assert read(c, "EditUserMessageInput") == "换成周报怎么做？"
        c.set_value("EditUserMessageInput", "换成提醒？")
        req.unlink()
        c.click("RegenerateUserMessageButton")
        resent = request(req)[-1]["content"]
        assert sentence in resent and "换成提醒？" in resent and "前一段" not in resent
        wait_json(doc, lambda d: "换成提醒？" in find(d, new_id)["history"][0]["content"])
        return dict(selected=sentence, request=wire, edited=resent, original=pairs(find(data)))


def title(exe):
    title = "梳理 mayflyMods 与视频信息"
    prompt = f"你参考“{title}”里面的优化思路，看对话有什么能优化的"
    text = "找到其他应该做同样处理的地方，同时知道哪些地方应该保持原样。"
    def configure(_):
        old = session("B", ["这份呢？", "内部内容甲。" + text + "内部内容乙。"])
        other = session("C", ["另一个同名任务", "完全不同的说明"])
        old["title"] = other["title"] = title
        return [session("A", [], draftInput=prompt), old, other]
    with fixture(exe, configure) as (c, root, doc, req):
        c.click("SendButton")
        assert read(c, "ChatReferenceQuery") == title
        assert "多条" in read(c, "ChatReferenceInfo")
        assert not c.req("dialog-primary-enabled")["enabled"]
        assert not req.exists()
        c.select("ChatReferenceMatches", "B:1")
        read(c, "ChatReferenceText", text)
        select(c, text)
        (root / "reply-to-chat").touch()
        choose(c)
        body = request(req)[-1]["content"]
        assert text in body and "只借思路" in body and prompt in body
        assert "内部内容" not in body and "完全不同" not in body
        a = find(wait_json(doc, lambda d: len(find(d)["history"]) == 2))
        quote = a["history"][0]["sources"]["reference"]
        assert quote["sessionId"] == "B" and quote["purpose"] == "method"
        assert not a["title"].startswith("以下是用户")

        # Restore a subsequent in-place edit without guessing which of two
        # identical edit buttons is visible. Its prefix still owns the quote.
        normal_close(c)
        data = run.get(doc)
        a = find(data)
        tail = session("tail", ["下一条问题", "下一条回答"])
        for key in ("history", "transcript"):
            a[key].extend(dict(row, turnId="tail") for row in tail[key])
        a["questionDraft"] = dict(turnId="tail", prompt="只改后一条", sourcesChanged=False)
        run.put(doc, data)
        req.unlink(missing_ok=True)
        (root / "reply-to-chat").unlink(missing_ok=True)
        c.start(preserve_settings=True)
        wait_for_workspace(c)
        run.wait_value(c, "EditUserMessageInput", "只改后一条")
        c.click("RegenerateUserMessageButton")
        assert request(req)[-1]["content"] == "只改后一条"
        c.click("ViewChatSource")
        assert read(c, "SentChatExcerpt") == text
        assert find(run.get(doc))["history"][-2]["content"] == "下一条问题"
        choose(c, "cancel")
        (root / "reply-to-chat").touch()
        saved = find(wait_json(doc, lambda d: find(d)["history"][-2]["content"] == "只改后一条"))
        assert saved["history"][0]["sources"]["reference"] == quote
        c.click("ViewChatSource")
        assert read(c, "SentChatExcerpt") == text
        choose(c, "secondary")
        wait_json(doc, lambda d: d["activeId"] == "B")
        return dict(query=prompt, selection=quote, request=body, prefixSource="B")


def missing(exe):
    prompt = "参考《不存在的讨论》里的方法写周报"
    def configure(_):
        return [session("A", []), session("B", ["旧资料", "私有内容"])]
    with fixture(exe, configure) as (c, root, doc, req):
        c.set_value("MessageInput",prompt)
        c.click("SendButton")
        from chat_everyday import no_dialog, visible
        read(c, "ChatWorkspaceStatus", "未找到")
        no_dialog(c)
        assert not req.exists() and read(c, "MessageInput") == prompt
        visible(c, "SendWithoutReference")
        draft = find(wait_json(doc, lambda d: find(d).get("draftInput")==prompt, 4))
        assert not draft["history"] and not draft.get("draftReference")
        restart(c)
        assert read(c,"MessageInput")==prompt and not req.exists()
        c.click("SendButton")
        visible(c,"SendWithoutReference")
        c.set_value("MessageInput","换一个问题")
        visible(c, "SendWithoutReference",False)
        c.set_value("MessageInput",prompt)
        c.click("SendButton")
        read(c, "ChatWorkspaceStatus", "未找到")
        assert not req.exists()
        (root / "reply-to-chat").touch()
        c.click("SendWithoutReference")
        sent = request(req)
        assert sent[-1]["content"] == prompt and "未提供点名" in str(sent) and "私有内容" not in str(sent)
        wait_json(doc, lambda d: len(find(d)["history"]) == 2)
        return dict(prompt=prompt, draftKept=True, modal=False, fallback=sent[0]["content"][-80:])


def rich(exe):
    target = "只选白桦林。"
    def configure(_):
        return [session("A", ["前面的提问。" + target + "后面是例外。", "两条都保留"])]
    with fixture(exe, configure) as (c, root, doc, req):
        assert c.req("select-rich-range", "", target)["selected"] == target
        c.click("QuoteUserMessage")
        wait_json(doc, lambda d: d["activeId"] != "A")
        c.click("ReviewChatReference")
        read(c, "ChatReferenceSummary", f"{len(target)} 字")
        choose(c)
        d = wait_json(doc, lambda d: d["activeId"] != "A" and find(d,d["activeId"]).get("draftReference"))
        key = d["activeId"]
        q = find(d,key)["draftReference"]
        assert q["excerpt"] == target and q["speaker"] == "你", q
        c.set_value("MessageInput", "保留草稿")
        c.click("RemoveChatReference")
        wait_json(doc, lambda d: not find(d, key).get("draftReference") and find(d,key)["draftInput"] == "保留草稿")
        (root / "reply-to-chat").touch()
        c.click("SendButton")
        assert request(req)[-1]["content"] == "保留草稿"
        return dict(excerpt=q["excerpt"], removed=True)


def edit_quote(exe):
    named_request = "引用《同名测试》的原文，换成两句"
    def configure(root):
        paper = root / "图纸.txt"
        paper.write_text("保留纸张 A3", encoding="utf-8")
        return [session("A", [], draftInput="写一条消息", draftAttachmentPaths=[str(paper)]),
                session("B", ["会议在哪里？", "会议在北楼，按 16:30 办。"])]
    with fixture(exe, configure) as (c, root, doc, req):
        menu_item(c, "MoreActionsButton", "ReferenceHistoryButton", "引用旧对话…")
        c.click("ReferenceHistoryButton")
        c.set_value("ChatReferenceQuery", "会议在北楼")
        read(c,"ChatReferenceText","16:30")
        select(c,"按 16:30 办。")
        choose(c)
        (root / "reply-to-chat").touch()
        c.click("SendButton")
        old = request(req)[-1]["content"]
        assert "北楼" not in old and "16:30" in old and "保留纸张 A3" in old
        wait_json(doc, lambda d: len(find(d)["history"]) == 2)
        c.set_value("MessageInput", "保留另一份草稿")
        normal_close(c)
        d = run.get(doc)
        b = find(d, "B")
        b["transcript"][1]["text"] = b["history"][1]["content"] = "会议在南楼，按 18:20 办。"
        run.put(doc,d)
        req.unlink()
        c.start(preserve_settings=True)
        wait_for_workspace(c)
        run.wait_value(c, "MessageInput", "保留另一份草稿")
        c.click("EditUserMessageButton")
        c.set_value("EditUserMessageInput", named_request)
        c.click("RegenerateUserMessageButton")
        read(c,"ChatReferenceChanged","已变化")
        assert not req.exists()
        choose(c,"cancel")
        assert read(c,"EditUserMessageInput") == named_request and not req.exists()
        c.click("ReviewEditQuote")
        read(c,"ChatReferenceChanged","已变化")
        choose(c,"secondary")
        read(c,"ChatReferenceInfo","多条")
        c.select("ChatReferenceMatches","B:1")
        read(c,"ChatReferenceText","南楼")
        select(c,"按 18:20 办。")
        choose(c)
        assert not req.exists()
        c.click("RegenerateUserMessageButton")
        new = request(req)[-1]["content"]
        assert "18:20" in new and not any(t in new for t in ["16:30","南楼","另一份草稿"])
        assert "保留纸张 A3" in new and "换成两句" in new
        wait_json(doc,lambda d:"18:20" in find(d)["history"][0]["content"])
        c.click("EditUserMessageButton")
        c.click("RemoveEditQuote")
        c.select("SessionPicker", "B")
        c.select("SessionPicker", "A")
        run.wait_value(c, "EditUserMessageInput", named_request)
        assert "RemoveEditQuote" not in c.req("rects")["bounds"]
        restart(c)
        run.wait_value(c, "EditUserMessageInput", named_request)
        assert "RemoveEditQuote" not in c.req("rects")["bounds"]
        req.unlink(missing_ok=True)
        c.click("RegenerateUserMessageButton")
        removed = request(req)[-1]["content"]
        assert named_request in removed and "保留纸张 A3" in removed
        assert not any(t in removed for t in ["18:20", "16:30", "南楼", "摘录结束"]), removed
        d = wait_json(doc, lambda d:"18:20" not in find(d)["history"][0]["content"])
        assert not find(d)["history"][0]["sources"].get("reference")
        assert find(d)["draftInput"] == "保留另一份草稿" and not find(d).get("draftReference")
        return dict(original=old, updated=new, removed=removed)


def change(exe):
    def configure(_):
        return [session("A", [], draftInput="写个通知"), session("B", ["换成附件：评审议程.txt", "周五 16:30"])]
    with fixture(exe, configure) as (c, root, doc, req):
        menu_item(c, "MoreActionsButton", "ReferenceHistoryButton", "引用旧对话…")
        c.click("ReferenceHistoryButton")
        c.set_value("ChatReferenceQuery", "评审议程.txt")
        read(c, "ChatReferenceText", "附件：评审议程.txt")
        c.set_value("ChatReferenceQuery", "周五 16:30")
        read(c, "ChatReferenceText", "周五 16:30")
        c.select("ChatReferencePurpose", "decision")
        choose(c)
        wait_json(doc, lambda d: (find(d).get("draftReference") or {}).get("sessionId") == "B")
        normal_close(c)
        d = run.get(doc)
        find(d, "B")["transcript"][1]["text"] = "周五 18:30"
        find(d, "B")["history"][1]["content"] = "周五 18:30"
        run.put(doc, d)
        c.start(preserve_settings=True)
        wait_for_workspace(c)
        c.click("SendButton")
        read(c, "ChatReferenceChanged", "已变化")
        assert read(c, "ChatReferenceText") == "周五 16:30" and not req.exists()
        choose(c, "secondary")
        read(c, "ChatReferenceInfo", "多条")
        c.select("ChatReferenceMatches", "B:1")
        read(c, "ChatReferenceText", "18:30")
        (root / "reply-to-chat").touch()
        choose(c)
        wire = request(req)[-1]["content"]
        assert "周五 18:30" in wire and "16:30" not in wire and "采用所选结论" in wire
        return dict(before="16:30", requested=wire)


def stop(exe):
    def configure(root):
        path = root / "新资料.txt"
        path.write_text("本轮是梅园", encoding="utf-8")
        return [session("A", [], draftInput="@白桦林 的写法", draftAttachmentPaths=[str(path)]),
                session("B", ["我在白桦林等你。", "收到了。"])]
    with fixture(exe, configure) as (c, root, doc, req):
        c.click("SendButton")
        # The unique visible sentence is sufficient even without an exact
        # title. Check the automatic request before stopping it.
        from chat_automatic import no_question
        sent = no_question(c,req)
        assert sent[0]["role"] == "system" and "不增加任何内容" in sent[0]["content"]
        wire = sent[-1]["content"]
        assert "只借写法" in wire and "我在白桦林等你。" in wire and "本轮是梅园" in wire
        c.click("SendButton")
        read(c, "ChatWorkspaceStatus", "停止")
        d = wait_json(doc, lambda d: find(d).get("draftReference") and find(d).get("draftAttachmentPaths")
                      and find(d)["draftInput"] == "@白桦林 的写法")
        (root / "reply-to-chat").touch()
        restart(c)
        c.click("ReviewChatReference")
        assert read(c, "ChatReferenceText", "白桦林")=="我在白桦林等你。"
        choose(c, "cancel")
        req.unlink(missing_ok=True)
        c.click("SendButton")
        assert request(req)[-1]["content"] == wire
        try:
            saved = find(wait_json(doc, lambda x: len(find(x)["history"]) == 2))
        except AssertionError:
            raise AssertionError((find(run.get(doc)), read(c, "ChatWorkspaceStatus"), c.info("SendButton")))
        assert "生成中" not in read(c, "ChatWorkspaceStatus")
        source = saved["history"][0]["sources"]
        assert len(source["files"]) == 1 and source["reference"]["purpose"] == "style"
        return dict(draft=find(d)["draftInput"], restored=wire)


def retry(exe, *, scenario="keep"):
    def configure(root):
        path = root / "日程.txt"
        path.write_text("白桦林这次在 312", encoding="utf-8")
        a = session("A", [], draftInput="参考《同名测试》的思路处理日程", draftAttachmentPaths=[str(path)])
        b = session("B", ["举个例子", "按字段核对，然后保留例外。"])
        if scenario in ("clear", "another"):
            other = root / "底稿.txt"
            other.write_text("这份底稿不随改问发送", encoding="utf-8")
            a["pendingRecoveries"] = [dict(input="甲的底稿", attachmentPaths=[str(other)], isFailedSubmission=False)]
            b["draftInput"] = "乙的独立底稿"
        return [a, b]
    with fixture(exe, configure) as (c, root, doc, req):
        (root / "reply-to-chat").touch()
        c.click("SendButton")
        wire = request(req)[-1]["content"]
        assert "按字段核对，然后保留例外。" in wire and "只借思路" in wire
        first = find(wait_json(doc, lambda d: len(find(d)["history"]) == 2))
        if scenario == "another":
            req.unlink()
            c.set_value("MessageInput", "再写一份清单")
            c.click("SendButton")
            assert request(req)[-1]["content"] == "再写一份清单"
            first = find(wait_json(doc, lambda d: len(find(d)["history"]) == 4))
        (root / "reply-to-chat").unlink()
        (root / "日程.txt").unlink()
        if scenario in ("clear", "another"):
            c.click("RestoreSavedChatSubmissionInlineButton")
            run.wait_value(c, "MessageInput", "甲的底稿")
        c.set_value("MessageInput", "无关的新草稿")
        if scenario == "another":
            original_id, other_id = (t["turnId"] for t in first["history"] if t["role"] == "user")
            assert original_id and other_id and original_id != other_id
            c.req("edit-question", original_id)
            assert read(c, "EditUserMessageInput") == "参考《同名测试》的思路处理日程"
            assert {"RemoveEditFile", "RemoveEditQuote"} <= c.req("rects")["bounds"].keys()
        else:
            c.click("EditUserMessageButton")
        if scenario == "quote":
            return retry_without_named_quote(c, root, doc, req, first)
        c.set_value("EditUserMessageInput", "改写成简短通知")
        req.unlink()
        c.click("RegenerateUserMessageButton")
        pending = request(req)[-1]["content"]
        assert "白桦林这次在 312" in pending and "保留例外" in pending
        c.click("SendButton")
        read(c, "EditUserMessageInput", "改写成简短通知")
        (root / "reply-to-chat").touch()
        restart(c)
        assert read(c, "MessageInput") == "无关的新草稿"
        assert read(c, "EditUserMessageInput") == "改写成简短通知"
        assert find(run.get(doc))["history"] == first["history"]
        req.unlink(missing_ok=True)
        if scenario == "clear":
            return retry_without_materials(c, root, doc, req, first)
        if scenario == "another":
            # A stopped rewrite must stay protected until explicitly cancelled.
            c.req("edit-question", other_id)
            assert read(c, "EditUserMessageInput") == "改写成简短通知"
            c.click("CancelEditUserMessageButton")
            c.select("SessionPicker", "B")
            run.wait_value(c, "MessageInput", "乙的独立底稿")
            c.select("SessionPicker", "A")
            run.wait_value(c, "MessageInput", "无关的新草稿")
            assert "EditUserMessageInput" not in c.req("rects")["bounds"]
            c.req("edit-question", original_id)
            assert read(c, "EditUserMessageInput") == "参考《同名测试》的思路处理日程"
            assert {"RemoveEditFile", "RemoveEditQuote"} <= c.req("rects")["bounds"].keys()
            c.req("edit-question", other_id)
            assert read(c, "EditUserMessageInput") == "再写一份清单"
            c.click("CancelEditUserMessageButton")
            saved = find(run.get(doc))
            assert not saved.get("retryEdit") and saved["history"] == first["history"]
            assert saved["transcript"] == first["transcript"] and not saved.get("questionDraft")
            assert saved["draftAttachmentPaths"] == [str(root / "底稿.txt")]
            assert saved["draftInput"] == "无关的新草稿" and not req.exists()
            return dict(protected=True, cancelled=True, untouchedSwitch=True)
        c.click("RegenerateUserMessageButton")
        assert request(req)[-1]["content"] == pending
        last = find(wait_json(doc, lambda d: "改写成简短通知" in find(d)["history"][0]["content"]))
        assert not last.get("retryEdit") and last["draftInput"] == "无关的新草稿"
        return dict(unrelated=last["draftInput"], retry=pending)


def retry_without_named_quote(c, root, doc, req, first):
    # The prompt itself still names the unique source. An absent chip alone
    # does not prove that automatic lookup won't send the excerpt again.
    prompt = "参考《同名测试》的思路处理日程"
    c.click("RemoveEditQuote")
    c.select("SessionPicker", "B")
    c.select("SessionPicker", "A")
    run.wait_value(c, "EditUserMessageInput", prompt)
    assert "RemoveEditQuote" not in c.req("rects")["bounds"]
    req.unlink()
    c.click("RegenerateUserMessageButton")
    sent = request(req)[-1]["content"]
    assert prompt in sent and "白桦林这次在 312" in sent and "保留例外" not in sent, sent
    c.click("SendButton")
    read(c, "EditUserMessageInput", prompt)
    (root / "reply-to-chat").touch()
    restart(c)
    run.wait_value(c, "EditUserMessageInput", prompt)
    assert find(run.get(doc))["history"] == first["history"]
    req.unlink(missing_ok=True)
    c.click("RegenerateUserMessageButton")
    assert request(req)[-1]["content"] == sent
    last = find(wait_json(doc, lambda d: not find(d)["history"][0]["sources"].get("reference")))
    assert not last.get("retryEdit") and last["draftInput"] == "无关的新草稿"
    sources = last["history"][0]["sources"]
    assert not sources.get("reference") and [f["name"] for f in sources["files"]] == ["日程.txt"]
    return dict(removedQuote=True, keptAttachment=True, retry=sent)


def check_removed_retry(data, first, other, draft_path, prompt):
    a, b = find(data), find(data, "B")
    assert data["activeId"] == "A" and len(data["sessions"]) == 2
    assert a["history"] == first["history"] and a["transcript"] == first["transcript"]
    assert not a.get("retryEdit") and not a.get("questionDraft"), "A removed edit source reopened"
    assert a["draftInput"] == "无关的新草稿" and a["draftAttachmentPaths"] == [str(draft_path)]
    assert not a.get("draftReference")
    for key in ("title", "history", "transcript", "draftInput", "draftAttachmentPaths", "draftReference",
                "pendingRecoveries", "retryEdit", "questionDraft"):
        assert b.get(key) == other.get(key), key
    saved, = a["pendingRecoveries"]
    assert saved["isFailedSubmission"] and saved["input"] == prompt
    assert not saved["attachmentPaths"] and not saved.get("reference")


def retry_without_materials(c, root, doc, req, first):
    prompt = "只写两句。"
    draft_path = root / "底稿.txt"
    other = find(run.get(doc), "B")
    (root / "reply-to-chat").unlink()
    c.set_value("EditUserMessageInput", prompt)
    c.click("RemoveEditFile")
    c.click("RemoveEditQuote")
    c.click("RegenerateUserMessageButton")
    assert request(req)[-1]["content"] == prompt
    # Deny the atomic replacement on Windows. The next save after unlocking
    # must retain the new text, not revive the previous material-bearing retry.
    with doc.open("rb") as held:
        previous = held.read()
        c.click("SendButton")
        read(c, "ChatWorkspaceStatus", "重新生成已停止")
        c.select("SessionPicker", "B")
        run.wait_value(c, "MessageInput", "乙的独立底稿")
        read(c, "ChatWorkspaceStatus", "会话保存失败")
        assert doc.read_bytes() == previous
    c.select("SessionPicker", "A")
    run.wait_value(c, "MessageInput", "无关的新草稿")
    check_removed_retry(run.get(doc), first, other, draft_path, prompt)
    (root / "reply-to-chat").touch()
    restart(c)
    run.wait_value(c, "MessageInput", "无关的新草稿")
    check_removed_retry(run.get(doc), first, other, draft_path, prompt)
    assert "EditUserMessageInput" not in c.req("rects")["bounds"]
    restore = "RestoreSavedChatSubmissionInlineButton"
    c.click(restore)
    run.wait_value(c, "MessageInput", prompt)
    current = find(run.get(doc))
    assert current["draftInput"] == prompt and not current["draftAttachmentPaths"] and not current.get("draftReference")
    c.click(restore)
    run.wait_value(c, "MessageInput", "无关的新草稿")
    assert find(run.get(doc))["draftAttachmentPaths"] == [str(draft_path)]
    return dict(removed=True, saveRejected=True, restored=prompt, footer="无关的新草稿", other=other["draftInput"])


def expanded(exe):
    excerpt = "这段只借用写法。"
    def configure(_):
        return [session("A", ["我想写一段话", "前面的例子。\n**" + excerpt + "**\n另外的例子。"], draftInput="原有草稿")]
    with fixture(exe, configure) as (c, root, doc, req):
        c.click("AssistantMessageReadAction")
        read(c, "ExpandedEditorText", excerpt)
        assert c.req("select-range", "ExpandedEditorText", excerpt)["selected"] == excerpt
        c.click("ExpandedQuoteButton")
        wait_json(doc, lambda d: d["activeId"] != "A")
        c.click("ReviewChatReference")
        read(c, "ChatReferenceSummary", f"{len(excerpt)} 字")
        c.select("ChatReferencePurpose", "style")
        choose(c)
        data = wait_json(doc, lambda d: d["activeId"] != "A" and find(d,d["activeId"]).get("draftReference"))
        quote = find(data,data["activeId"])["draftReference"]
        assert quote["excerpt"] == excerpt and quote["purpose"] == "style" and not req.exists()
        assert find(data)["draftInput"] == "原有草稿" and not find(data,data["activeId"])["history"]
        c.set_value("MessageInput", "加一句新内容")
        c.click("RemoveChatReference")
        return dict(excerpt=quote["excerpt"], purpose=quote["purpose"])


CASES = {"direct": direct, "edit_quote": edit_quote, "title": title, "missing": missing, "rich": rich, "change": change, "stop": stop,
         "retry": retry, "retry_clear": lambda exe: retry(exe, scenario="clear"),
         "retry_remove_quote": lambda exe: retry(exe, scenario="quote"),
         "retry_another": lambda exe: retry(exe, scenario="another"), "expanded": expanded}


if __name__ == "__main__":
    run_cases(CASES)
