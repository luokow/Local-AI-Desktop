"""Check the exact user action count against real windows, persisted history and local requests."""
import time

from PIL import Image

import run
from chat_continuity import find, fixture, named, pairs, request, restart, run_cases, session, wait_json
from chat_reference import choose, read


def no_question(c, req):
    """No picker/confirmation may stand between Send and the model."""
    limit = time.monotonic() + 12
    while not req.exists() and time.monotonic() < limit:
        try:
            c.req("dialog-primary-enabled")
        except RuntimeError:
            c.ensure_running()
        else:
            raise AssertionError("Unnecessary dialog after Send; no model request yet")
        time.sleep(.07)
    return request(req)


def combined(exe):
    prompt = "参考《周五评审》的结论，借用《上周通知》的口吻，给邓老师写一句提醒。"
    decision = "已确认周五 16:30 在 312 室开会，带新版图纸。"
    tone = "林老师好，上次的材料我收到啦，谢谢！"
    def configure(_):
        return [session("A", [], draftInput=prompt),
                named("B", "周五评审", decision, "收到。"),
                named("C", "上周通知", "帮我写一句通知。", tone),
                named("D", "周五评审草案", "周三去西楼，不应引用。", "明白。")]
    with fixture(exe, configure) as (c, root, doc, req):
        (root / "reply-to-chat").touch()
        c.click("SendButton")
        sent = no_question(c, req)
        wire = sent[-1]["content"]
        assert all(s in wire for s in (prompt, decision, tone, "只借写法", "采用结论")), wire
        assert not any(s in str(sent) for s in ("帮我写一句通知。","不应引用","收到。")), sent
        data = find(wait_json(doc, lambda d: len(find(d)["history"]) == 2))
        reference = data["history"][0]["sources"]["reference"]
        assert reference["sessionId"]=="B" and reference["additional"][0]["sessionId"]=="C"
        assert not data.get("draftReference")
        restart(c)
        c.click("ViewChatSource")
        read(c, "SentChatExcerpt", decision)
        read(c, "SentChatExcerpt_1", tone)
        choose(c, "cancel")
        return dict(question=prompt, modelInput=wire, confirmations=0, sourcesAfterRestart=True)


def single(exe):
    title = "梳理 mayflyMods 与视频信息"
    prompt = f"你参考“{title}”里面的优化思路，看对话有什么能优化的"
    idea = "先定位共同原因，再检查别处能否复用，同时保留不适用的例外。"
    def configure(_):
        return [session("A", [], draftInput=prompt),
                named("B", title, "怎么排查？", idea),
                named("C", "临时对照", "同样提到" + title, "不准带入的另一段")]
    with fixture(exe, configure) as (c, root, doc, req):
        (root / "reply-to-chat").touch()
        c.click("SendButton")
        wire = no_question(c, req)[-1]["content"]
        assert idea in wire and "只借思路" in wire and "同样提到" not in wire and "不准带入" not in wire
        data=find(wait_json(doc,lambda d:len(find(d)["history"])==2))
        assert data["history"][0]["sources"]["reference"]["excerpt"]==idea
        return dict(question=prompt, modelInput=wire, confirmations=0)


def passage(exe):
    chosen = "我这边核实好就给您回话。"
    before = ["问一下时间", "开头不带。" + chosen + "尾注也别带。"]
    def configure(_):
        return [session("A", before, draftInput="正在写的回复")]
    with fixture(exe, configure) as (c, root, doc, req):
        assert c.req("select-rich-range", "", chosen)["selected"] == chosen
        c.click("QuoteAssistantMessage")
        data = wait_json(doc, lambda d: d["activeId"]!="A" and find(d,d["activeId"]).get("draftReference"), 4)
        target = data["activeId"]
        assert find(data,target)["draftReference"]["excerpt"] == chosen and not req.exists()
        assert find(data)["draftInput"]=="正在写的回复" and [t for _,t in pairs(find(data))]==before
        (root/"reply-to-chat").touch()
        c.set_value("MessageInput", "只借这句话的口吻，告诉刘老师货到了。")
        c.click("SendButton")
        wire=no_question(c,req)[-1]["content"]
        assert chosen in wire and "只借写法" in wire and "尾注" not in wire and "开头不带" not in wire
        wait_json(doc, lambda d: len(find(d,target)["history"])==2)
        return dict(selected=chosen, modelInput=wire, confirmations=0)


def typo(exe):
    before, after = "已收到您发来的材科。", "已收到您发来的材料。"
    def configure(_):
        return [session("A", ["代写一句回信。", before], draftInput="稍后再发"),
                session("B", ["另一个人。", before])]
    with fixture(exe, configure) as (c, root, doc, req):
        c.click("ReviseAssistantMessage")
        read(c, "ChatRevisionDraft", before)
        c.set_value("ChatRevisionDraft", after)
        choose(c)
        data = wait_json(doc, lambda d: pairs(find(d))[1][1] == after, 4)
        assert find(data)["history"][1]["content"]==after and not data.get("chatRules")
        assert pairs(find(data,"B"))[1][1]==before and not req.exists()
        restart(c)
        c.click("ReviseAssistantMessage")
        read(c,"ChatRevisionDraft",after)
        choose(c,"secondary")
        read(c,"ChatRevisionBefore",before)
        choose(c)
        restored=find(wait_json(doc,lambda d:pairs(find(d))[1][1]==before))
        assert restored["draftInput"]=="稍后再发" and restored["history"][1]["content"]==before
        assert not req.exists()
        return dict(original=before, saved=after, confirmationsAfterSave=0, undoAfterRestart=True)


def resume(exe):
    original="当前目标：送封样册。已确认：周二 15:20 在兰苑 203 室交付 8 份。暂缓：对账。下一步：给宋老师写一句送达提醒。"
    def configure(_):
        return [session("A", [original, "建议换到周日。"] + ["存档材料。", "记下了。"] * 41, draftInput="继续")]
    with fixture(exe,configure) as (c,root,doc,req):
        (root/"reply-to-chat").touch()
        c.click("SendButton")
        sent=no_question(c,req)
        assert all(s in sent[-1]["content"] for s in ("15:20","8 份","宋老师","继续"))
        system="\n".join(s["content"] for s in sent if s["role"]=="system")
        assert "周日" not in str(sent) and "对账" in system and "暂缓" in system
        data=find(wait_json(doc, lambda d:len(find(d)["history"])==86))
        assert data["history"][-2]["content"]=="继续"
        return dict(prompt=sent[-1]["content"], confirmations=0, persisted="继续")


def ambiguous_next(exe):
    message="目标：安排试印。已确认：两箱。暂缓：发票。下一步：寄出样张或者先装订。"
    def configure(_):
        return [session("A",[message,"我建议先寄。"],draftInput="继续")]
    with fixture(exe,configure) as (c,root,doc,req):
        c.click("SendButton")
        read(c,"ProgressNext","寄出样张或者先装订")
        assert not req.exists() and not c.req("dialog-primary-enabled")["enabled"]
        try:
            c.req("value","ProgressGoal")
        except RuntimeError:
            pass
        else:
            raise AssertionError("unrelated fields in the follow-up")
        choose(c,"cancel")
        assert read(c,"MessageInput")=="继续" and not find(run.get(doc)).get("taskProgress")
        c.click("SendButton")
        read(c,"ProgressNext","或者")
        c.set_value("ProgressNext","先装订这两箱。")
        (root/"reply-to-chat").touch()
        choose(c)
        actual=no_question(c,req)[-1]["content"]
        assert all(s in actual for s in ("安排试印","先装订这两箱")) and "或者" not in actual
        item=find(wait_json(doc,lambda d:len(find(d)["history"])==4))
        assert not item.get("taskProgress")
        return dict(followUp=1, keptTemporary=True, current=actual)


def check_mark(c, control, checked):
    assert c.req("check",control)["isChecked"] is checked
    info=c.req("capture-element",control)
    with Image.open(c.dir/"frame.png") as image:
        scale=image.width/info["width"]
        y=round((info["height"]-20)*scale/2)
        mark=run.checkbox_mark(image.convert("RGB"),scale,0,y)
    if checked:
        assert mark["widthDip"]>=5 and mark["heightDip"]>=4,(control,mark)
    else:
        assert mark["count"]==0,(control,mark)
    return mark


def local_links(exe):
    original="周五评审会 09:30 在 312 室开始。\n周五评审会提醒 09:15，提前 15 分钟。\n周四 09:15 回访。"
    corrected=original.replace("09:30","16:30")
    expected=corrected.replace("提醒 09:15","提醒 16:15")
    def configure(_):
        return [session("A", ["写周五评审会和提前 15 分钟的提醒。", original])]
    with fixture(exe,configure) as (c,root,doc,req):
        c.click("ReviseAssistantMessage")
        c.set_value("ChatRevisionDraft",corrected)
        read(c,"ChatAutoAdjustments","16:15",seconds=3)
        marks={"linked":check_mark(c,"ChatAutoLink",True),
               "detailed":check_mark(c,"ChatRevisionMore",False)}
        choose(c)
        stored=find(wait_json(doc,lambda d:pairs(find(d))[1][1]==expected,4))
        assert stored["history"][1]["content"]==expected and len(stored["revisions"])==1
        assert not req.exists()
        c.click("ReviseAssistantMessage")
        choose(c,"secondary")
        read(c,"ChatRevisionBefore","09:30")
        choose(c)
        wait_json(doc,lambda d:pairs(find(d))[1][1]==original)
        c.click("ReviseAssistantMessage")
        c.set_value("ChatRevisionDraft",corrected)
        assert not c.req("check","ChatAutoLink","toggle")["isChecked"]
        marks["optedOut"]=check_mark(c,"ChatAutoLink",False)
        choose(c)
        wait_json(doc,lambda d:pairs(find(d))[1][1]==corrected)
        return dict(original=original, adjusted=expected, optedOut=corrected, confirmationsAfterSave=0, marks=marks)


def manuscript(exe):
    original="麻烦您附上退换申请原件。"
    edited="请附上退换申请的原件。"
    def configure(_):
        return [session("A",["给客户写回信。",original],draftInput="无关的草稿")]
    with fixture(exe,configure) as (c,root,doc,req):
        c.click("QuoteAssistantMessage")
        read(c,"ChatReferenceText",original)
        choose(c,"secondary")
        wait_json(doc,lambda d:find(d).get("manuscript"))
        c.click("ReviewManuscript")
        read(c,"ManuscriptBody",original)
        choose(c)
        read(c,"ManuscriptEdit",original)
        c.set_value("ManuscriptEdit",edited)
        choose(c)
        read(c,"ManuscriptBody",edited,seconds=3)
        c.click("ManuscriptUndo")
        read(c,"ManuscriptBody",original)
        choose(c,"cancel")
        state=find(run.get(doc))
        assert state["draftInput"]=="无关的草稿" and state["history"][1]["content"]==original and not req.exists()
        return dict(edited=edited,original=original,undo=True)


def natural(exe):
    prompt="请参考上次的巡检记录里的处理思路，看看退货流程怎么优化。"
    lesson="先逐个确认遗漏的环节，再把共同的检查提前。"
    def configure(_):
        return [session("A",[],draftInput=prompt),
                named("B","巡检记录","到场签到了吗？","已经签到了。","应该怎样减少漏检？",lesson,
                      "发票呢？","发票下周才能开。"),
                named("C","巡检记录草稿","无关旧版","不要采用。")]
    with fixture(exe,configure) as (c,root,doc,req):
        (root/"reply-to-chat").touch()
        c.click("SendButton")
        wire=no_question(c,req)[-1]["content"]
        assert "只借思路" in wire and lesson in wire and not any(x in wire for x in ("票下周","签到","无关旧版")),wire
        wait_json(doc,lambda d:len(find(d)["history"])==2)
        return dict(heard=wire, confirmations=0)


def edit_source(exe):
    question="参考《早班记录》的结论，写一条提醒。"
    before="确认 08:25 在南厅集合。"
    after="确认 20:40 在北楼集合。"
    def configure(_):
        return [session("A",[],draftInput=question), named("B","早班记录",before,"好的。"),
                named("C","晚班记录",after,"好的。")]
    with fixture(exe,configure) as (c,root,doc,req):
        (root/"reply-to-chat").touch()
        c.click("SendButton")
        assert before in no_question(c,req)[-1]["content"]
        wait_json(doc,lambda d:len(find(d)["history"])==2)
        req.unlink()
        c.set_value("MessageInput","明天发的草稿")
        c.click("EditUserMessageButton")
        c.set_value("EditUserMessageInput",question.replace("早班","晚班"))
        c.click("RegenerateUserMessageButton")
        wire=no_question(c,req)[-1]["content"]
        assert after in wire and before not in wire and "明天发" not in wire,wire
        data=find(wait_json(doc,lambda d:after in find(d)["history"][0]["content"]))
        visible=read(c,"MessageInput")
        assert visible=="明天发的草稿", (visible,data.get("draftInput"),data.get("draftReference"))
        data=find(wait_json(doc,lambda d:find(d).get("draftInput")==visible,4))
        assert not data.get("draftReference"),data["draftReference"]
        restart(c)
        read(c,"MessageInput","明天发的草稿")
        return dict(replaced=wire, unchangedDraft=True)


def only_ambiguous(exe):
    prompt="参考《接送通知》的口吻，按《送达时间》的安排写一条短信。"
    right="明早 08:30 在西楼交接。"
    wrong="下午 14:05 在南楼交接。"
    sample="张老师好，您到门口叫我一声就行。"
    def configure(_):
        return [session("A",[],draftInput=prompt),named("B","接送通知",sample,"好。"),
                named("C","送达时间",right,"已记下。"), named("D","送达时间",wrong,"好。")]
    with fixture(exe,configure) as (c,root,doc,req):
        c.click("SendButton")
        from chat_everyday import two_options
        two_options(c,[right,wrong])
        assert not req.exists()
        choose(c,"cancel")
        assert read(c,"MessageInput")==prompt and not find(run.get(doc)).get("draftReference")
        c.click("SendButton")
        option=two_options(c,[right,wrong])
        (root/"reply-to-chat").touch()
        c.click(option)
        heard=no_question(c,req)[-1]["content"]
        assert all(s in heard for s in (right,sample,"只借写法","采用结论")) and wrong not in heard
        wait_json(doc,lambda d:len(find(d)["history"])==2)
        return dict(choicesAfterRetry=1, cancelPreserved=True,heard=heard)


def tentative_change(exe):
    earlier="已确认周一早上 08:30 到北区搬书。"
    pending="可能推迟至 10:40，但还没定。"
    prompt="按《搬书排期》的时间安排，写一句提醒。"
    def configure(_):
        return [session("A",[],draftInput=prompt),
                named("B","搬书排期",earlier,"收到。",pending,"那就等通知。")]
    with fixture(exe,configure) as (c,root,doc,req):
        c.click("SendButton")
        read(c,"ReferencePreview_0",earlier)
        read(c,"QuoteLater_0_1",pending)
        assert not req.exists()
        choose(c,"cancel")
        assert not req.exists() and read(c,"MessageInput")==prompt
        c.click("SendButton")
        read(c,"QuoteLater_0_1",pending)
        read(c,"QuoteQuickNote","发送")
        (root/"reply-to-chat").touch()
        choose(c)
        actual=no_question(c,req)[-1]["content"]
        assert earlier in actual and "10:40" not in actual
        data=find(wait_json(doc,lambda d:len(find(d)["history"])==2))
        assert data["history"][0]["sources"]["reference"]["excerpt"]==earlier
        return dict(cancelPreserved=True, confirmationsOnRetry=1,heard=actual)


def conflict_only(exe):
    prompt="参考《原排期》和《值班表》的时间，借用《样例》的口吻，写一条简短通知。"
    a,b="周二 10:00 开始。","周二 13:20 开始。"
    sample="各位好，下午见。"
    def configure(_):
        return [session("A",[],draftInput=prompt), named("B","原排期",a,"好。"),
                named("C","值班表",b,"好。"),named("D","样例",sample,"好的。")]
    with fixture(exe,configure) as (c,root,doc,req):
        c.click("SendButton")
        read(c,"QuoteConflict","时间")
        # The home page also shows the style sample as a recent conversation
        # behind the dialog. Inspect the two actual choices, not all windows.
        assert read(c,"ReferencePreview_0",a) == a
        assert read(c,"ReferencePreview_1",b) == b
        assert not req.exists(), "sent before resolving the time conflict"
        for key in ("ReferencePreview_2", "QuoteHeading_2"):
            try:
                c.info(key)
            except RuntimeError as error:
                if f"No interactive element has id {key}." not in str(error):
                    raise
            else:
                raise AssertionError("the style source was offered as a conflicting fact")
        read(c,"QuoteQuickNote","发送")
        (root/"reply-to-chat").touch()
        choose(c,"secondary")
        actual=no_question(c,req)[-1]["content"]
        assert a not in actual and b in actual and sample in actual
        wait_json(doc,lambda d:len(find(d)["history"])==2)
        return dict(choices=1, heard=actual)


def plain(exe):
    test="请把“参考《限时活动》的写法”翻译成英文。"
    def configure(_):
        return [session("A",[],draftInput=test),named("B","限时活动","内部旧活动 79 元。","好。")]
    with fixture(exe,configure) as (c,root,doc,req):
        (root/"reply-to-chat").touch()
        c.click("SendButton")
        messages=no_question(c,req)
        assert messages[-1]["content"]==test and "内部旧活动" not in str(messages)
        a=find(wait_json(doc,lambda d:len(find(d)["history"])==2))
        assert not (a["history"][0].get("sources") or {}).get("reference")
        return dict(plain=True, heard=messages[-1]["content"])


CASES = dict(tentative_change=tentative_change,ambiguous_next=ambiguous_next,natural=natural,edit_source=edit_source,only_ambiguous=only_ambiguous,conflict_only=conflict_only,
             plain=plain,local_links=local_links, manuscript=manuscript, combined=combined, single=single, passage=passage, typo=typo, resume=resume)

from chat_everyday import CASES as EVERYDAY_CASES
CASES.update(EVERYDAY_CASES)
from chat_general import CASES as GENERAL_CASES
CASES.update(GENERAL_CASES)

if __name__=="__main__":
    run_cases(CASES)
