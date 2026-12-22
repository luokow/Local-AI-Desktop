"""Everyday chat paths, exercised through the published UI and isolated data."""
import time

import run
from chat_continuity import find, fixture, named, pairs, restart, run_cases, session, wait_json
from chat_reference import choose, read


def visible(c, key, expected=True):
    until = time.monotonic()+3
    while time.monotonic() < until:
        box = c.req("rects")["bounds"].get(key)
        if bool(box) == expected:
            return box
        time.sleep(.09)
    raise AssertionError((key, expected, box))


def no_dialog(c):
    try:
        c.req("dialog-primary-enabled")
    except RuntimeError:
        c.ensure_running()
        return
    raise AssertionError("Unexpected blocking dialog")


def confirm_passage(exe):
    selected = "守闸人用青铜顶针开闸。"
    source = "开头。" + selected + "结尾。"
    def configure(_):
        return [session("A", ["写一段。", source], draftInput="留稿",
                        taskProgress=dict(confirmed="旧设定", paused="后记", mode="pause")),
                session("B", ["甲", "乙"], taskProgress=dict(confirmed="另一份"))]
    with fixture(exe, configure) as (c, root, doc, req):
        c.resize(840,700)
        for action in ("cancel","primary"):
            if action == "primary":
                c.req("select-rich-range","","开头。")
            assert c.req("select-rich-range","",selected)["selected"] == selected
            visible(c,"QuoteSelectedText")
            visible(c,"ConfirmSelectedText")
            c.click("ConfirmSelectedText")
            assert read(c,"SelectedConfirmedDraft",selected) == selected
            choose(c,action)
            if action == "cancel":
                assert find(run.get(doc))["taskProgress"]["confirmed"] == "旧设定"
        saved = wait_json(doc,lambda d:find(d)["taskProgress"]["confirmed"] == selected)
        assert find(saved)["taskProgress"]["mode"] == "pause"
        assert find(saved)["taskProgress"]["paused"] == "后记"
        assert find(saved)["history"][1]["content"] == source and find(saved)["draftInput"] == "留稿"
        assert find(saved,"B")["taskProgress"]["confirmed"] == "另一份" and not req.exists()
        return dict(selected=selected,otherChatUnchanged=True)


def passage(exe, question=False):
    chosen = "周五上午十点在东楼二层见。"
    original = "先给我打电话。" + chosen + "散会后我自己回家。"
    before = [original, "知道了。"] if question else ["帮我写活动通知。", original]
    def configure(_):
        return [dict(session("A", before, draftInput="要补一句停车提示"),title="活动通知"),
                named("B", "同事聚会", "下周三 11:00", "收到。")]
    with fixture(exe, configure) as (c, root, doc, req):
        c.resize(840,700)
        visible(c, "QuoteSelectedText", False)
        assert c.req("select-rich-range","",chosen)["selected"] == chosen
        bounds = visible(c,"QuoteSelectedText")
        assert "引用到新对话" in c.req("info","QuoteSelectedText")["accessibleName"]
        c.click("QuoteSelectedText")
        saved=wait_json(doc,lambda d:d["activeId"]!="A" and find(d,d["activeId"]).get("draftReference"),4)
        key=saved["activeId"]
        draft=find(saved,key)
        assert draft["draftReference"]["excerpt"]==chosen and not draft["history"] and not req.exists()
        assert [v for _,v in pairs(find(saved))]==before and find(saved)["draftInput"]=="要补一句停车提示"
        visible(c, "QuoteSelectedText", False)
        assert chosen in read(c, "ChatReferenceExcerptPreview")
        title=c.req("selected","SessionPicker")["selected"]
        assert "草稿" in title and "活动通知" in title, title
        no_dialog(c)
        if question:
            c.click("ReviewChatReference")
            read(c,"ChatReferenceText",chosen)
            choose(c,"cancel")
            c.click("RemoveChatReference")
            visible(c,"ChatReferenceExcerptPreview",False)
            assert "草稿" not in c.req("selected","SessionPicker")["selected"]
            assert not req.exists()
        else:
            restart(c)
            assert chosen in read(c,"ChatReferenceExcerptPreview")
            assert "草稿" in c.req("selected","SessionPicker")["selected"]
            c.set_value("MessageInput","用这个时间和地点给我写一句提醒。")
            (root/"reply-to-chat").touch()
            c.click("SendButton")
            from chat_automatic import no_question
            text=no_question(c,req)[-1]["content"]
            assert chosen in text and "打电话" not in text and "自己回家" not in text
            data=wait_json(doc,lambda d:len(find(d,key)["history"])==2)
            assert "草稿" not in c.req("selected","SessionPicker")["selected"]
            assert find(data,key)["history"][0]["sources"]["reference"]["excerpt"]==chosen
            assert find(data)["draftInput"]=="要补一句停车提示"
        return dict(selected=chosen,title=title,button=bounds,removed=question,sentAfterRestart=not question)


def long_passage(exe):
    chosen="湖畔签到的集合点改到了北岸驿站。"
    prose="这一段是长文的背景，用来确认滚动后仍能看见选段入口。"
    original=prose*75+chosen+prose*75
    def configure(_):
        return [session("A",["帮我整理路线。",original])]
    with fixture(exe,configure) as (c,root,doc,req):
        c.resize(870,715)
        time.sleep(.35)
        maximum=c.req("transcript-scroll-state")["maximum"]
        assert maximum>650,maximum
        c.req("scroll-transcript-offset","",str(maximum/2))
        assert c.req("select-rich-range","",chosen)["selected"]==chosen
        bounds=visible(c,"QuoteSelectedText")
        viewport=c.req("rects")["bounds"]["TranscriptList"]
        assert viewport["x"]<=bounds["x"] and bounds["x"]+bounds["w"]<=viewport["x"]+viewport["w"]
        assert viewport["y"]<=bounds["y"] and bounds["y"]+bounds["h"]<=viewport["y"]+viewport["h"]
        c.req("scroll-transcript-top")
        visible(c,"QuoteSelectedText",False)
        c.req("scroll-transcript-offset","",str(maximum/2))
        visible(c,"QuoteSelectedText")
        c.click("QuoteSelectedText")
        data=wait_json(doc,lambda d:d["activeId"]!="A" and find(d,d["activeId"]).get("draftReference"))
        assert find(data,data["activeId"])["draftReference"]["excerpt"]==chosen and not req.exists()
        return dict(length=len(original),offset=maximum/2,viewport=viewport,button=bounds,excerpt=chosen)


def direct_undo(exe):
    before, after, twice="开会前提前准备一份讲议。","开会前提前准备一份讲义。","开会前准备一份讲义。"
    def configure(_):
        return [session("A",["检查错字",before],draftInput="原来的草稿"),session("B",["换个问题",before])]
    with fixture(exe,configure) as (c,root,doc,req):
        def change(old,new):
            c.click("ReviseAssistantMessage")
            read(c,"ChatRevisionDraft",old)
            c.set_value("ChatRevisionDraft",new)
            choose(c)
            wait_json(doc,lambda d:pairs(find(d))[1][1]==new,4)
            visible(c,"UndoChatRevision")
            no_dialog(c)
        def undo(want):
            c.click("UndoChatRevision")
            d=wait_json(doc,lambda x:pairs(find(x))[1][1]==want,4)
            no_dialog(c)
            visible(c,"UndoChatRevision",False)
            assert find(d)["history"][1]["content"]==want and pairs(find(d,"B"))[1][1]==before
            assert find(d)["draftInput"]=="原来的草稿" and not req.exists()
        change(before,after)
        undo(before)
        change(before,after)
        change(after,twice)
        undo(after)
        change(after,twice)
        c.select("SessionPicker","B")
        visible(c,"UndoChatRevision",False)
        restart(c)
        data=run.get(doc)
        assert pairs(find(data))[1][1]==twice and pairs(find(data,"B"))[1][1]==before
        return dict(firstUndo=before,secondUndo=after,afterSwitch=twice,requests=0)


def colloquial(exe):
    from chat_automatic import no_question
    prompt="上回给白塔展定的时间和地点，帮我再提醒下大家。"
    info="白塔展约好周六 10:25 在西门。"
    def configure(_):
        return [session("A",[],draftInput=prompt), named("B","春季行程","白塔展几点在哪里见？",info,"周日培训定在下午 3 点。","收到。"),
                dict(named("C","白塔展","周三 14:50 在南楼集合。","好。"),project="隔离")]
    with fixture(exe,configure) as (c,root,doc,req):
        (root/"reply-to-chat").touch()
        c.click("SendButton")
        wire=no_question(c,req)[-1]["content"]
        assert info in wire and "14:50" not in wire and "培训" not in wire
        d=wait_json(doc,lambda x:len(find(x)["history"])==2)
        assert find(d)["history"][0]["sources"]["reference"]["excerpt"]==info
        return dict(prompt=prompt,body=wire,questions=0)


def recall_or_adapt(exe, adapt=False):
    from chat_automatic import no_question
    topic="水獭救护站值班交接"
    evidence=topic+"时，把蓝边记录簿交给接班人。"
    prompt=("上次水獭救护站值班交接定下来的做法，能不能也用到植物园巡查？请用一句话。" if adapt else
            "咱们之前聊过水獭救护站值班交接，帮我把当时定下来的做法写成一句提醒。")
    def configure(_):
        return [session("A",[]), named("B","新志愿者答疑整理","我们上回聊的水獭救护站值班怎么交接？",evidence)]
    with fixture(exe,configure) as (c,root,doc,req):
        (root/"reply-to-chat").touch()
        c.set_value("MessageInput",prompt)
        c.click("SendButton")
        wire=no_question(c,req)[-1]["content"]
        assert evidence in wire and prompt in wire and "一处应该跟着改" not in wire,wire
        assert ("只借思路" in wire)==adapt and ("采用所选结论" in wire)!=adapt,wire
        d=wait_json(doc,lambda x:len(find(x)["history"])==2)
        quote=find(d)["history"][0]["sources"]["reference"]
        assert quote["excerpt"]==evidence and quote["purpose"]==("method" if adapt else "decision")
        return dict(prompt=prompt,body=wire,questions=0,purpose=quote["purpose"])


def selected_procedure(exe):
    from chat_automatic import no_question
    chosen="开店前，先核对红色登记卡，再打开东侧门。"
    def configure(_):
        return [named("A","东岸书店","开店步骤是什么？","要带钥匙。"+chosen+"下班记得锁窗。")]
    with fixture(exe, configure) as (c, root, doc, req):
        assert c.req("select-rich-range","",chosen)["selected"]==chosen
        c.click("QuoteSelectedText")
        state=wait_json(doc,lambda d:d["activeId"]!="A" and find(d,d["activeId"]).get("draftReference"))
        key=state["activeId"]
        assert chosen in read(c,"ChatReferenceExcerptPreview") and not req.exists()
        c.set_value("MessageInput","把当时定下来的做法写成一句提醒。")
        (root/"reply-to-chat").touch()
        c.click("SendButton")
        wire=no_question(c,req)[-1]["content"]
        assert chosen in wire and "采用所选结论" in wire
        assert all(x not in wire for x in ["锁窗","钥匙","只借思路"])
        saved=wait_json(doc,lambda d:len(find(d,key)["history"])==2)
        quote=find(saved,key)["history"][0]["sources"]["reference"]
        assert quote["purpose"]=="decision" and quote["excerpt"]==chosen
        return dict(questions=0,body=wire,purpose=quote["purpose"])


def two_options(c, expected):
    previews=[read(c,"ChatReferenceChoicePreview_"+str(i)) for i in (0,1)]
    assert set(previews)==set(expected),previews
    assert not c.req("dialog-primary-enabled")["enabled"]
    return "ChatReferenceChoice_"+str(previews.index(expected[0]))


def edit_no_match(exe):
    from chat_automatic import no_question
    prompt="把上次写给旧书店的开业邀请里的要求列一下。"
    backup="今天回去后才要发的草稿"
    def configure(_):
        return [session("A",["写句早安", "早上好。"],draftInput=backup),
                dict(named("B","旧书店的开业邀请","请于七点到门口集合。","好的。"),project="其他项目")]
    with fixture(exe,configure) as (c,root,doc,req):
        c.click("EditUserMessageButton")
        c.set_value("EditUserMessageInput",prompt)
        c.click("RegenerateUserMessageButton")
        read(c,"ChatWorkspaceStatus","未找到")
        visible(c,"SendWithoutReference")
        assert read(c,"EditUserMessageInput")==prompt and read(c,"MessageInput")==backup
        assert not req.exists()
        c.set_value("EditUserMessageInput",prompt+"尽量短。")
        visible(c,"SendWithoutReference",False)
        c.click("RegenerateUserMessageButton")
        visible(c,"SendWithoutReference")
        no_dialog(c)
        (root/"reply-to-chat").touch()
        c.click("SendWithoutReference")
        wire=no_question(c,req)
        assert wire[-1]["content"]==prompt+"尽量短。" and all(word not in str(wire) for word in ("七点",backup))
        assert "未提供点名" in str(wire)
        data=wait_json(doc,lambda d:find(d)["history"][0]["content"]==prompt+"尽量短。")
        assert not (find(data)["history"][0].get("sources") or {}).get("reference")
        assert read(c,"MessageInput")==backup
        return dict(prompt=prompt,final=wire[-1]["content"],preservedComposer=True,questions=0)


def different_qualifier(exe):
    prompt="上回白沙夏令营的集合地点是哪里？"
    def configure(_):
        return [session("A",[],draftInput=prompt),named("B","海棠夏令营","定在南楼 113 室。","好。"),
                named("C","暑期安排","东湖夏令营在实验楼。","收到。")]
    with fixture(exe,configure) as (c,root,doc,req):
        c.click("SendButton")
        status=read(c,"ChatWorkspaceStatus","未找到")
        no_dialog(c)
        assert "白沙夏令营" in status and not req.exists() and read(c,"MessageInput")==prompt
        c.select("SessionPicker","B")
        visible(c,"SendWithoutReference",False)
        c.select("SessionPicker","A")
        visible(c,"SendWithoutReference",False)
        assert read(c,"MessageInput")==prompt and not req.exists()
        return dict(notice=status,keptDraftOnSwitch=True,noRequest=True)


def competitors(exe):
    from chat_automatic import no_question
    prompt="陶艺课上回约的时间是几点来着？"
    right="已定在周四 10:50。"
    def configure(_):
        return [session("A",[],draftInput=prompt),named("B","东区陶艺课",right,"好。"),
            named("C","西区陶艺课","确认在周一 11:35。","好。"),
            dict(named("D","陶艺课","确认在周二 07:20。","好。"),project="隔离"),
            named("E","象棋比赛","确认在周日 13:55。","好。")]
    with fixture(exe,configure) as (c,root,doc,req):
        c.click("SendButton")
        option=two_options(c,[right,"确认在周一 11:35。"])
        assert not req.exists()
        (root/"reply-to-chat").touch()
        c.click(option)
        text=no_question(c,req)[-1]["content"]
        assert right in text and all(t not in text for t in ("11:35","07:20","13:55"))
        wait_json(doc,lambda x:len(find(x)["history"])==2)
        return dict(prompt=prompt,body=text,questions=1)


def other_source(exe):
    prompt="上次确认过的报名时间，能不能帮我复述一下？"
    def configure(_):
        a=named("B","报名时间","已经确认 11:30。","好。")
        b=named("C","报名时间","确认时间是 13:20。","好。")
        return [session("A",[],draftInput=prompt), a, b]
    with fixture(exe,configure) as (c,root,doc,req):
        c.click("SendButton")
        two_options(c,["已经确认 11:30。","确认时间是 13:20。"])
        c.click("ChatReferenceMore")
        read(c,"ChatReferenceQuery","报名时间")
        c.select("ChatReferenceMatches","C:0")
        read(c,"ChatReferenceText","13:20")
        choose(c,"cancel")
        assert read(c,"MessageInput")==prompt and not req.exists()
        return dict(detailAvailable=True,keptDraft=True)


def skip_missing(exe):
    from chat_automatic import no_question
    prompt="时间照上次《河口观鸟》定的，语气请参考《我的欢迎辞》，拟一条小通知。"
    fact="河口观鸟定在 09:20，木栈道见。"
    def configure(_):
        return [session("A",[],draftInput=prompt),named("B","河口观鸟",fact,"好的。"),
                dict(named("C","我的欢迎辞","隔壁项目欢迎您。","收到。"),project="其他")]
    with fixture(exe,configure) as (c,root,doc,req):
        c.click("SendButton")
        read(c,"ChatWorkspaceStatus","我的欢迎辞")
        no_dialog(c)
        assert read(c,"MessageInput")==prompt and not req.exists()
        (root/"reply-to-chat").touch()
        c.click("SendWithoutReference")
        wire=no_question(c,req)
        assert fact in wire[-1]["content"] and "隔壁项目欢迎您" not in str(wire)
        assert "没有找到" in str(wire)
        data=wait_json(doc,lambda d:len(find(d)["history"])==2)
        assert find(data)["history"][0]["sources"]["reference"]["excerpt"]==fact
        return dict(prompt=prompt,body=wire[-1]["content"],keptAvailable=True)


CASES=dict(confirmed_passage=confirm_passage,everyday_reply=passage,everyday_question=lambda exe:passage(exe,True),
           direct_undo=direct_undo,colloquial=colloquial,competitors=competitors,skip_missing=skip_missing,long_passage=long_passage,other_source=other_source,
           edit_no_match=edit_no_match,different_qualifier=different_qualifier,
           recall_procedure=recall_or_adapt,adapt_procedure=lambda exe:recall_or_adapt(exe,True),
           selected_procedure=selected_procedure)

if __name__=="__main__":
    run_cases(CASES)
