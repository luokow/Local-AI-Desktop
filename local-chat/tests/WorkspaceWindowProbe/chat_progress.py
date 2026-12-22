"""Checkpoint scope, actual model request, successful send versus stop, and later user corrections."""
import time

import run
from chat_continuity import (committed, find, fixture, menu_item, normal_close, request,
                             restart, run_cases, session, wait_for_workspace, wait_json)
from chat_reference import choose, read


def open_progress(c):
    menu_item(c, "MoreActionsButton", "ChatProgressMenuButton", "会话进度…")
    c.click("ChatProgressMenuButton")
    read(c, "ProgressGoal")


def open_saved_progress(c, expected):
    # History may already be saved while the input area's buttons are being
    # rebuilt. Wait for the expected label and click it exactly once.
    until = time.monotonic() + 6
    info = None
    while time.monotonic() < until:
        try:
            info = c.info("ReviewChatProgress")
        except RuntimeError as exc:
            if "No interactive element has id ReviewChatProgress" not in str(exc):
                raise
        else:
            if info.get("enabled") and expected in (info.get("accessibleName") or ""):
                c.click("ReviewChatProgress")
                read(c, "ProgressGoal")
                return
        time.sleep(.08)
    raise AssertionError(("ReviewChatProgress", expected, info))


def send(c, root, doc, req, question, key="A"):
    size = len(find(run.get(doc), key)["history"])
    (root / "reply-to-chat").touch()
    req.unlink(missing_ok=True)
    c.set_value("MessageInput", question)
    c.click("SendButton")
    messages = request(req)
    wait_json(doc, lambda d: len(find(d, key)["history"]) == size + 2)
    return messages


def fixture_progress(**patch):
    return dict(dict(goal="安排样册寄送", done="已核清数量", confirmed="只发青色版",
                     paused="外包装改色", next="准备运单", mode="use"), **patch)


def system(messages):
    return "\n".join(m["content"] for m in messages if m["role"] == "system")


def status_then_resume(exe):
    """Ask about the task without accidentally inheriting the deliverable's format."""
    next_step = "给家委会写一封邀请函，告诉大家地点。只给信件正文。"
    def configure(_):
        history = ["旧安排作废，请不要再引用。", "好的。"]
        for i in range(41):
            history += [f"存档材料第{i+1}条。", "记下了。"]
        card = fixture_progress(goal="准备下周学校义卖的报名表。", done="各班已报齐人数。",
                                confirmed="家委会已收齐各班报名人数，统一在西楼举行。",
                                paused="先别安排车辆。", next=next_step, seenRows=len(history))
        return [session("A", history, taskProgress=card, systemInstruction="简短作答")]
    with fixture(exe, configure) as (c, root, doc, req):
        question = "接下来到哪了"
        check = send(c, root, doc, req, question)
        instructions, last = system(check), check[-1]["content"]
        assert "只给信件正文" not in str(check), (instructions, last)
        assert all(s in instructions for s in ["简短作答", "各班已报齐人数", "西楼", "先别安排车辆", "写一封邀请函"])
        assert "只汇报" in last and "写一封邀请函" in last and last.endswith(question), last
        restart(c)
        saved = find(run.get(doc))
        assert saved["taskProgress"]["next"] == next_step
        assert saved["history"][-2]["content"] == saved["transcript"][-2]["text"] == question
        continued = send(c, root, doc, req, "继续")
        assert next_step in system(continued) and next_step in continued[-1]["content"], continued[-1]
        assert find(run.get(doc))["taskProgress"]["next"] == next_step
        return dict(statusInstruction=instructions, statusRequest=last, resumeRequest=continued[-1]["content"],
                    persistedNext=next_step, restarted=True)


def long_resume(exe):
    def configure(_):
        history = ["当前目标：只优化对话。已完成：前三阶段。已确认：选段引用。\n暂缓：虚拟机；下一步：核对提醒。旧话对照-7788",
                   "已确认：发布一个完全不同的版本。"]
        for i in range(41):
            history += [f"第{i+2}个短问题", "好。"]
        return [session("A", history, systemInstruction="只说重点"), session("B", ["另一个聊天", "好。"])]
    with fixture(exe, configure) as (c, root, doc, req):
        c.set_value("MessageInput", "继续")
        open_progress(c)
        read(c, "ProgressGoal", "只优化对话")
        read(c, "ProgressConfirmed", "选段引用")
        read(c, "ProgressDone", "前三阶段")
        read(c, "ProgressPaused", "虚拟机")
        read(c, "ProgressNext", "核对提醒")
        read(c, "ProgressOrigin_confirmed", "选段引用")
        choose(c, "cancel")
        assert not req.exists() and not find(run.get(doc)).get("taskProgress")
        assert read(c, "MessageInput") == "继续"
        open_progress(c)
        c.set_value("ProgressNext", "先查会前提醒的时间")
        choose(c)
        saved = committed(doc, lambda a: a.get("taskProgress", {}).get("next") == "先查会前提醒的时间")
        assert saved["systemInstruction"] == "只说重点" and "next" not in saved["taskProgress"]["origins"]
        c.select("SessionPicker", "B")
        other = send(c, root, doc, req, "继续", "B")
        assert "只优化对话" not in str(other) and not find(run.get(doc), "B").get("taskProgress")
        c.select("SessionPicker", "A")
        restart(c)
        read(c, "MessageInput", "继续")
        open_saved_progress(c, "先查会前提醒的时间")
        read(c, "ProgressNext", "先查会前提醒的时间")
        choose(c, "cancel")
        messages = send(c, root, doc, req, "继续")
        active = system(messages)
        assert all(x in active for x in ["只说重点", "只优化对话", "前三阶段", "选段引用", "虚拟机", "先查会前提醒的时间"]), active
        assert "旧话对照-7788" not in str(messages) and "发布一个" not in str(messages)
        assert messages[-1]["content"].endswith("继续") and "先查会前提醒的时间" in messages[-1]["content"] and len(messages) <= 82
        recorded = find(run.get(doc))
        assert recorded["history"][-2]["content"] == recorded["transcript"][-2]["text"] == "继续"
        assert "先查会前提醒的时间" not in str(recorded["history"])
        assert "旧话对照-7788" in find(run.get(doc))["transcript"][0]["text"]
        return dict(system=active, requestSize=len(messages), originalRounds=42, otherSystem=system(other))


def control(exe):
    def configure(_):
        return [session("A", ["起草运单", "好的"], taskProgress=fixture_progress(), systemInstruction="忠实简短")]
    with fixture(exe, configure) as (c, root, doc, req):
        open_saved_progress(c, "准备运单")
        c.select("ProgressMode", "once")
        choose(c)
        c.set_value("MessageInput", "这轮问别的")
        c.click("SendButton")
        assert system(request(req)) == "忠实简短"
        c.click("SendButton")
        read(c, "ChatWorkspaceStatus", "停止")
        committed(doc, lambda s: s["taskProgress"]["mode"] == "once" and s["draftInput"] == "这轮问别的")
        restart(c)
        assert system(send(c, root, doc, req, "临时问天气")) == "忠实简短"
        committed(doc, lambda a: a["taskProgress"]["mode"] == "use")
        assert "准备运单" in system(send(c, root, doc, req, "继续"))
        open_saved_progress(c, "准备运单")
        c.select("ProgressMode", "pause")
        choose(c)
        restart(c)
        assert system(send(c, root, doc, req, "继续")) == "忠实简短"
        assert system(send(c, root, doc, req, "仍然暂停")) == "忠实简短"
        open_saved_progress(c, "已停用")
        choose(c, "secondary")
        read(c, "RemoveProgressInfo", "保留")
        choose(c)
        final = committed(doc, lambda s: not s.get("taskProgress"))
        assert len(final["history"]) == 10 and final["systemInstruction"] == "忠实简短"
        return dict(historyMessages=len(final["history"]), skippedOnStopAndRetry=True, pausedAfterRestart=True)


def later(exe):
    def configure(_):
        return [session("A", ["原方案", "好的"], taskProgress=fixture_progress(seenRows=2))]
    with fixture(exe, configure) as (c, root, doc, req):
        changed = send(c, root, doc, req, "已确认：只发米白版。")
        assert "青色版" in system(changed) and "米白版" in changed[-1]["content"]
        req.unlink()
        c.set_value("MessageInput", "继续")
        c.click("SendButton")
        read(c, "ProgressConfirmed", "只发青色版")
        read(c, "ProgressNew_confirmed", "米白版")
        assert not req.exists()
        c.click("ProgressUse_confirmed")
        read(c, "ProgressConfirmed", "只发米白版")
        choose(c)
        actual = system(request(req))
        assert "只发米白版" in actual and "青色版" not in actual
        saved = committed(doc, lambda s: len(s["history"]) == 6 and "米白版" in s["taskProgress"]["confirmed"])
        assert saved["taskProgress"]["origins"]["confirmed"]["sessionId"] == "A"
        menu_item(c, "MoreActionsButton", "ClearConversationButton", "清空当前会话")
        c.click("ClearConversationButton")
        assert c.req("dialog-choice", "cancel")["result"] == "None"
        time.sleep(.28)
        menu_item(c, "MoreActionsButton", "ClearConversationButton", "清空当前会话")
        c.click("ClearConversationButton")
        assert c.req("dialog-choice", "primary")["result"] == "Primary"
        time.sleep(.36)
        committed(doc, lambda s: not s.get("taskProgress") and not s["history"])
        return dict(accepted=actual, cleared=True)


CASES = dict(long_resume=long_resume, control=control, later=later, status_then_resume=status_then_resume)

if __name__ == "__main__":
    run_cases(CASES)
