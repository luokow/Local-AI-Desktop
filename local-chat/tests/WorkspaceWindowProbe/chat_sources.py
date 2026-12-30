"""Select actual excerpts in private WinUI windows, inspect the local request and reopened state."""
from chat_reference import read, choose, select
from chat_continuity import fixture, session, named, find, request, run_cases, wait_json, restart, menu_item, normal_close
import run


def combined(exe, *, retry=False):
    prompt = "参考《周五评审》的结论，借用《上周的通知》的口吻。"
    decision = "定在周五 16:30，到 312 室。"
    voice = "麻烦您看下，方便时回一句。"
    def configure(_):
        return [session("A", [], draftInput=prompt),
                named("B","周五评审",decision+"内部联系人不得带入。","好"),
                named("C","上周的通知",voice+"旧日期也不带入。","明白。")]
    with fixture(exe, configure) as (c, root, doc, req):
        c.click("SendButton")
        assert read(c,"ChatReferenceQuery")=="周五评审"
        select(c,decision)
        choose(c)
        assert not req.exists(), "first choice sent before the second source was reviewed"
        assert read(c,"ChatReferenceQuery","上周的通知")=="上周的通知"
        select(c,voice)
        choose(c,"cancel")
        assert read(c,"MessageInput")==prompt and not req.exists()
        assert not find(run.get(doc)).get("draftReference")
        c.click("SendButton")
        read(c,"ChatReferenceQuery","周五评审")
        select(c,decision)
        choose(c)
        read(c,"ChatReferenceQuery","上周的通知")
        select(c,voice)
        (root/"reply-to-chat").touch()
        choose(c)
        content=request(req)[-1]["content"]
        assert all(x in content for x in [decision,voice,"采用结论","只借写法"])
        assert all(x not in content for x in ["内部联系人","旧日期也不带入"])
        data=wait_json(doc,lambda d:len(find(d)["history"])==2)
        ref=find(data)["history"][0]["sources"]["reference"]
        assert ref["purpose"]=="decision" and ref["additional"][0]["purpose"]=="style"
        restart(c)
        c.click("ViewChatSource")
        read(c,"SentChatExcerpt",decision)
        read(c,"SentChatExcerpt_1",voice)
        choose(c,"cancel")
        c.click("EditUserMessageButton")
        c.set_value("EditUserMessageInput","改成一句话。")
        req.unlink()
        c.click("RegenerateUserMessageButton")
        edited=request(req)[-1]["content"]
        assert "改成一句话" in edited and decision in edited and voice in edited
        wait_json(doc,lambda d:"改成一句话" in find(d)["history"][0]["content"])
        # A name left in the question does not undo a deliberate removal.
        # Keep the hand-picked second passage and the independent footer draft.
        c.set_value("MessageInput", "甲的另一份草稿")
        c.click("EditUserMessageButton")
        c.set_value("EditUserMessageInput", prompt)
        c.click("ReviewEditQuote")
        read(c, "ReferencePreview_0", decision)
        c.select("ReferenceDisposition_0", "drop")
        choose(c)
        c.select("SessionPicker", "B")
        c.select("SessionPicker", "A")
        assert read(c, "EditUserMessageInput", prompt) == prompt
        req.unlink()
        if retry:
            # Stop the edit after the fixture receives C without B. The old
            # sent turn still contains both. Reopening must use the pending edit.
            (root / "reply-to-chat").unlink()
            c.click("RegenerateUserMessageButton")
            interrupted = request(req)[-1]["content"]
            assert voice in interrupted and decision not in interrupted and "内部联系人" not in interrupted
            c.click("SendButton")
            read(c, "EditUserMessageInput", prompt)
            pending = find(wait_json(doc, lambda d: find(d).get("retryEdit")))
            assert pending["retryEdit"]["sources"]["reference"] == ref["additional"][0]
            assert pending["history"][0]["sources"]["reference"] == ref
            (root / "reply-to-chat").touch()
            restart(c)
            assert read(c, "EditUserMessageInput", prompt) == prompt
            assert read(c, "MessageInput", "甲的另一份草稿") == "甲的另一份草稿"
            req.unlink()
        c.click("RegenerateUserMessageButton")
        reduced=request(req)[-1]["content"]
        assert voice in reduced and decision not in reduced and "内部联系人" not in reduced
        assert "旧日期" not in reduced and "甲的另一份草稿" not in reduced
        kept=find(wait_json(doc, lambda d: find(d)["history"][0]["sources"]["reference"]["sessionId"] == "C"))
        assert kept["history"][0]["sources"]["reference"] == ref["additional"][0]
        assert kept["draftInput"] == "甲的另一份草稿"
        if retry:
            assert not kept.get("retryEdit") and interrupted == reduced
        return dict(body=content,edited=edited,keptAfterRemoval=reduced,retried=retry)


def add_passage(c, query, purpose):
    menu_item(c, "MoreActionsButton", "ReferenceHistoryButton", "引用旧对话…")
    c.click("ReferenceHistoryButton")
    c.set_value("ChatReferenceQuery", query)
    read(c,"ChatReferenceText",query)
    c.select("ChatReferencePurpose",purpose)
    choose(c)


def conflict(exe):
    a="周二到货 12 台，单价 300 元。"
    b="周二到货 18 台，单价 320 元。"
    def configure(_):
        return [session("A",[],draftInput="按选中的方案列数量和单价。"),
                named("B","初稿",a,"先等等。"),named("C","复核",b,"已经核对。")]
    with fixture(exe,configure) as (c,root,doc,req):
        add_passage(c,a,"decision")
        add_passage(c,b,"decision")
        saved=wait_json(doc,lambda d:(find(d).get("draftReference") or {}).get("additional"))
        restart(c)
        assert not req.exists()
        # Multiple quotes have individual chips. Combined conflict review
        # opens before submission, with no model request until confirmed.
        for index, expected in enumerate((a, b)):
            c.click("ReviewChatReferencePart_0_" + str(index))
            read(c, "ChatReferenceText", expected)
            choose(c, "cancel")
        assert not req.exists()
        c.click("SendButton")
        read(c,"QuoteConflict","金额")
        c.click("QuoteReviewMore")
        read(c,"QuoteConflict","请核对")
        assert not req.exists()
        read(c,"ReferencePreview_0",a)
        read(c,"ReferencePreview_1",b)
        c.select("ReferenceDisposition_0","drop")
        choose(c,"cancel")
        assert find(run.get(doc))["draftReference"]==find(saved)["draftReference"]
        c.click("SendButton")
        read(c,"QuoteConflict","数量")
        read(c,"QuoteQuickNote","发送")
        c.click("QuoteReviewMore")
        read(c,"QuoteConflict","请核对")
        assert not req.exists()
        c.select("ReferenceDisposition_0","drop")
        read(c,"QuoteConflict","使用 1 段")
        (root/"reply-to-chat").touch()
        choose(c)
        wire=request(req)[-1]["content"]
        assert b in wire and a not in wire and "12 台" not in wire
        final=find(wait_json(doc,lambda d:len(find(d)["history"])==2))
        assert final["history"][0]["sources"]["reference"]["sessionId"]=="C"
        return dict(heard=wire,priorSources=2,kept=1)


def correction(exe):
    old="周五 16:30 会议在 312 室。"
    current="更正，会议最终改到 17:00 在 405 室。"
    def configure(_):
        return [session("A",[], draftInput="按最后确认的安排写通知。"),
                named("B","现场安排",old,"明白。"),
                named("C","现场安排","最终定在 18:45，另外的地点。","好。")]
    with fixture(exe,configure) as (c,root,doc,req):
        add_passage(c,old,"decision")
        wait_json(doc,lambda d:(find(d).get("draftReference") or {}).get("sessionId")=="B")
        normal_close(c)
        data=run.get(doc)
        extra=session("D",[current,"收到，收到。"])
        for key in ("transcript","history"):
            find(data,"B")[key].extend(extra[key])
        run.put(doc,data)
        c.start(preserve_settings=True)
        run.wait_value(c,"MessageInput","按最后确认的安排写通知。")
        c.click("SendButton")
        read(c,"ReferencePreview_0",old)
        read(c,"QuoteLater_0_1",current)
        choose(c,"cancel")
        assert not req.exists() and find(run.get(doc))["draftReference"]["excerpt"]==old
        c.click("SendButton")
        read(c,"QuoteUpdate_0","后文")
        read(c,"QuoteQuickNote","发送")
        (root/"reply-to-chat").touch()
        choose(c,"secondary")
        heard=request(req)[-1]["content"]
        assert current in heard and old not in heard and "18:45" not in heard
        saved=wait_json(doc,lambda d:len(find(d)["history"])==2)
        assert find(saved)["history"][0]["sources"]["reference"]["excerpt"]==current
        assert find(saved,"B")["transcript"][0]["text"]==old
        return dict(heard=heard,old=old)


def mixed(exe):
    timing="本次在东楼 410 室集合。"
    style="小齐，确认后和我说一声。"
    def configure(_):
        return [session("A",[],draftInput="按《集合地点》的安排，照《通知样稿》的语气。"),
                named("B","集合地点",timing,"明白"),named("C","通知样稿",style,"好。")]
    with fixture(exe,configure) as (c,root,doc,req):
        add_passage(c,timing,"decision")
        (root/"reply-to-chat").touch()
        c.click("SendButton")
        body=request(req)[-1]["content"]
        assert body.count(timing)==1 and body.count(style)==1
        wait_json(doc,lambda d:len(find(d)["history"])==2)
        return dict(body=body)


def retained(exe):
    before="周四修补课14:20在蓝厅开场，限12组家庭。"
    after="更正，周四修补课开场时间由14:20改为15:10，地点和名额不变。"
    def configure(_):
        return [session("A",[],draftInput="给家长写通知。"),
                named("B","修补课",before+"内部备注 B-29 不带走。","收到。",after,"知道了。")]
    with fixture(exe,configure) as (c,root,doc,req):
        menu_item(c,"MoreActionsButton","ReferenceHistoryButton","引用旧对话…")
        c.click("ReferenceHistoryButton")
        c.set_value("ChatReferenceQuery","蓝厅")
        read(c,"ChatReferenceText",before)
        select(c,before)
        c.select("ChatReferencePurpose","decision")
        choose(c)
        c.click("SendButton")
        read(c,"QuoteTerms_0_1","原条件")
        c.select("ReferenceDisposition_0","later1")
        (root/"reply-to-chat").touch()
        choose(c)
        actual=request(req)[-1]["content"]
        assert before in actual and after in actual and "B-29" not in actual
        state=wait_json(doc,lambda x:len(find(x)["history"])==2)
        saved=find(state)["history"][0]["sources"]["reference"]
        assert saved["retained"]["excerpt"]==before and saved["excerpt"]==after
        restart(c)
        c.click("ViewChatSource")
        read(c,"SentChatExcerpt","蓝厅")
        read(c,"SentChatExcerpt","15:10")
        choose(c,"cancel")
        return dict(updated=after,kept=before,transmitted=actual)


CASES={"mixed":mixed,"combined":combined,"combined_retry":lambda exe:combined(exe,retry=True),
       "conflict":conflict,"correction":correction,"retained":retained}
if __name__=="__main__":
    run_cases(CASES)
