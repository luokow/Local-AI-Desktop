"""Probe the ordinary Send action. Uses synthetic chats and a private loopback fixture only."""
import re
import time
import run
from chat_continuity import fixture, find, request, run_cases, session, wait_json

FIRST = "我把两根线标为银杏和松树，银杏接左边，松树接右边。记得吗？"
FOLLOW = "那第二根接哪边？"
OLD = ["以后给老师发微信，用口语短句，称呼后直接说事，不寒暄，不署名。", "好。",
       "以后写周报先写一句结论，再分点写依据。", "明白。"]


def observe(exe, history, questions, window=8192, output=4096, narrow=False, pair_cost=500, decision=False):
    def configure(root):
        (root / "chat-test-window").write_text(str(window), encoding="ascii")
        (root / "chat-test-pair-cost").write_text(str(pair_cost), encoding="ascii")
        settings_path = root / "local-chat/data/settings.json"
        settings = run.get(settings_path)
        settings.update(max_output_tokens=output, max_history_rounds=40)
        run.put(settings_path, settings)
        theme = "orbit" if narrow else "folio"
        run.put(root / "local-chat/data/appearance.json", dict(PaletteId=theme, ArtworkId=theme, IconId=theme))
        other = session("B", OLD)
        other["title"] = "别的会话"
        return [session("A", history), other]

    with fixture(exe, configure) as (c, root, doc, req):
        if narrow:
            c.resize(810, 665)
        (root / "reply-to-chat").touch()
        trace = root / "chat-service-requests.txt"
        observed = []
        for i, question in enumerate(questions):
            c.set_value("MessageInput", question)
            before = trace.read_text().splitlines() if trace.exists() else []
            req.unlink(missing_ok=True)
            start = time.monotonic()
            c.req("click", "SendButton")
            sent = request(req)
            elapsed = round(time.monotonic() - start, 3)
            saved = find(wait_json(doc, lambda d: len(find(d)["history"]) == len(history) + (i+1)*2))
            paths = trace.read_text().splitlines()[len(before):]
            assert saved["history"][-2]["content"] == question
            assert [m["content"] for m in saved["history"][:len(history)]] == history
            assert sent[-1] == dict(role="user", content=question)
            system = [m["content"] for m in sent if m["role"] == "system"]
            expected = "以下是本次对话的部分原文。请根据用户最后确认的更正直接完成当前要求，保留没改的条件。只输出用户要求的结果。"
            assert system == ([expected] if decision else []), sent
            assert all(m["content"] not in OLD[::2] for m in sent)
            assert [m["content"] for m in saved["history"][len(history)::2]] == questions[:i+1]
            assert all(m["role"] != "system" for m in saved["history"])
            assert paths.count("/v1/chat/completions") == 1, paths
            native = paths.count("/v1/chat/completions/input_tokens")
            observed.append(dict(messages=sent, maxTokens=run.get(req)["max_tokens"],
                                 tokenCounts=paths.count("/tokenize")+native, sendToRequest=elapsed,
                                 countRequests=paths.count("/apply-template")+paths.count("/tokenize")+native,
                                 generationCalls=paths.count("/v1/chat/completions"),
                                 savedMessages=len(saved["history"])))
        return observed


def normal(exe):
    first, second = observe(exe, [], [FIRST, FOLLOW], narrow=True)
    assert first["messages"] == [dict(role="user", content=FIRST)]
    assert [m["content"] for m in second["messages"]] == [FIRST, "private-window-ok", FOLLOW]
    assert first["tokenCounts"] == second["tokenCounts"] == 1
    return [first, second]


def constrained(exe):
    previous = ["鱼缸里有三条灯鱼和一只螺。", "那就是三条鱼和一只螺。"]
    sample, = observe(exe, previous, ["如果再加两条同样的鱼，现在一共有几条鱼？"], window=4096)
    assert [m["content"] for m in sample["messages"][:-1]] == previous, sample
    assert sample["maxTokens"] == 4096 - 256 - 532, sample
    return sample


def pronoun(exe):
    previous = ["我把临时项目取名叫雾岛，路径是 north。", "记好了。"]
    sample, = observe(exe, previous, ["它的代号是什么？"], window=2048)
    assert [m["content"] for m in sample["messages"][:-1]] == previous, sample
    assert sample["maxTokens"] == 2048 - 256 - 532, sample
    return sample


def long_history(exe):
    history = [s for i in range(40) for s in (f"我把第{i}号文件放在哪儿？", f"在第{i}层。")]
    sample, = observe(exe, history, ["最后那一个呢？"])
    assert [m["content"] for m in sample["messages"][:-1]] == history[-14:], sample
    assert 1 <= sample["tokenCounts"] == sample["countRequests"] <= 3 and sample["savedMessages"] == 82, sample
    return sample


def long_reply(exe):
    # A real long message is saved and displayed. The fixture supplies its
    # deterministic token cost so this boundary test is independent of vocabulary.
    body = "第一项找叶子，第二项辨鸟声，第三项看云。\n" + "\n".join(
        f"第{i}次观察，记录地点、周围的声音和天气，与上一次对照。" for i in range(1, 151))
    previous = ["给我一组适合徒步时玩的观察游戏，附观察清单。", body]
    sample, = observe(exe, previous, ["第三项怎么玩？"], pair_cost=4050)
    assert [m["content"] for m in sample["messages"][:-1]] == previous, sample
    assert sample["maxTokens"] == 8192 - 410 - 4082 and sample["tokenCounts"] == 1, sample
    return sample


def recall_after_list(exe):
    history = ["原计划在青石桥碰头。", "好的。", "改一下，最后在银杏亭碰头。", "明白。",
               "列一份露营清单。", "x" * 4100, "明天可能有小雨。", "记得带伞。"]
    ask = "我后来改成在哪里碰头了？只说地点。"
    sample, = observe(exe, history, [ask], pair_cost=0)
    sent = sample["messages"]
    assert [m["content"] for m in sent if m["role"] == "user"] == history[::2] + [ask], sample
    assert sent[-2] == dict(role="assistant", content="记得带伞。") and all(m["content"] != history[5] for m in sent)
    # This fixture also requests 1024 tokens of thinking beyond the 4096 answer.
    assert sample["tokenCounts"] == 2 and sample["maxTokens"] == 5120
    return sample


def apply_correction(exe):
    history = ["周三去青石桥。", "好。", "改一下，在银杏亭集合，日期不变。", "明白。",
               "列一份清单。", "x" * 4100, "明天有小雨。", "记得带伞。"]
    ask = "那就按刚才改的来，写出集合日期和地点。"
    sample, = observe(exe, history, [ask], pair_cost=0, decision=True)
    sent = sample["messages"]
    user = [m["content"] for m in sent if m["role"] == "user"]
    assert history[0] in user and history[2] in user and user.index(history[0]) < user.index(history[2]), sample
    assert [m["content"] for m in sent[-3:]] == history[-2:] + [ask], sample
    assert sample["savedMessages"] == 10 and all(m["content"] != history[5] for m in sent)
    return sample


def carry_choice(exe):
    history = ["发货有几种装法？", "甲每盒6个，乙每盒8个。", "先选甲。", "好。", "更正，最后换成乙。", "好的。",
               "列一下周末安排。", "x" * 4200, "明天下雨。", "记得带伞。"]
    questions = ["那就按刚才改的来，两盒一共几个？", "那三盒呢？", "那五盒呢？只答数字。"]
    samples = observe(exe, history, questions, pair_cost=0, decision=True)
    for i, sample in enumerate(samples):
        sent = sample["messages"]
        assert [m["content"] for m in sent[1:9]] == history[:6] + history[-2:], sample
        assert [m["content"] for m in sent[9::2]] == questions[:i+1]
        assert sample["countRequests"] == 2 and sample["savedMessages"] == 12+i*2
    return samples


def guided_correction(exe):
    history = ["Our label is green with white letters.", "Understood.",
               "Correction: make it orange. Keep the white letters.", "OK.",
               "List the camping supplies.", "x" * 5400, "It might rain tomorrow.", "Pack a raincoat."]
    ask = "Use the revised plan. Which color is the background of the label? Answer with one lowercase word."

    def configure(root):
        (root / "chat-test-window").write_text("8192", encoding="ascii")
        (root / "chat-test-pair-cost").write_text("0", encoding="ascii")
        path = root / "local-chat/data/settings.json"
        run.put(path, dict(run.get(path), max_output_tokens=4096, max_history_rounds=40))
        return [session("A", history)]

    with fixture(exe, configure) as (c, root, doc, req):
        run.put(root / "private-advice-response.json",
                dict(choices=[dict(message=dict(role="assistant", content="orange"), finish_reason="stop")]))
        (root / "reply-to-chat").touch()
        c.set_value("MessageInput", ask)
        c.req("click", "SendButton")
        sent = request(req)
        saved = find(wait_json(doc, lambda d: len(find(d)["history"]) == len(history) + 2))
        assert [m["content"] for m in saved["history"]] == history + [ask, "orange"]
        body = [m for m in sent if m["role"] != "system"]
        assert body[:-1] == session("A", history[:4] + history[-2:])["history"], sent
        assert body[-1]["role"] == "user" and body[-1]["content"].startswith(ask + "\n\n")
        assert "lowercase word" in body[-1]["content"][len(ask):]
        return dict(messages=sent, savedMessages=len(saved["history"]))


def decision_format(exe):
    history = ["周四在东湖见面。", "好。", "地点改到文华桥，日期不变。", "明白。",
               "想了想，还是去白杏园吧。", "行。", "列一份清单。", "x" * 4200, "查一下天气。", "看预报。"]
    ask = "按最后确认的来，只答星期和地点，用斜杠隔开，保留“周”字。"
    sample, = observe(exe, history, [ask], pair_cost=0, decision=True)
    assert [m["content"] for m in sample["messages"][1:]] == history[:6] + history[-2:] + [ask]
    assert sample["countRequests"] == 2 and sample["savedMessages"] == 12
    return [sample, guided_correction(exe)]


def switch_topic(exe):
    history = [s for i in range(40) for s in (f"约好去第{i}站。", "好。")]
    ask = "换个话题，青蛙是哺乳动物吗？"
    one, two = observe(exe, history, [ask, "那之前约了哪几站？"])
    assert [m["content"] for m in one["messages"]] == history[-2:] + [ask]
    assert one["countRequests"] == 2 and len(two["messages"]) == 15
    assert [m["content"] for m in two["messages"][:12]] == history[-12:], two
    return [one,two]


def no_implicit_style(exe):
    questions = ["帮我给李老师写一条微信，样品已经收到，测试时间还没定。",
                 "帮我整理一份周报，接口已联通，导入失败的原因还在查，明天下午再同步结果。"]
    answers = observe(exe, [], questions)
    assert [len(a["messages"]) for a in answers] == [1, 3]
    return answers


def observe_wait(exe):
    with fixture(exe, lambda _: [session("A", [])]) as (c, root, doc, req):
        c.set_value("MessageInput", "小行星和彗星有哪些区别？")
        c.click("SendButton")
        request(req)
        start = time.monotonic()
        status = lambda: c.req("value", "ChatWorkspaceStatus")["value"]
        before = status()
        c.set_value("MessageInput", "再简单一点")
        time.sleep(2.35)
        during = status()
        waited = round(time.monotonic() - start, 3)
        assert not find(run.get(doc))["history"], "did not hold the first response"
        (root / "reply-to-chat").touch()
        wait_json(doc, lambda d: len(find(d)["history"]) == 2)
        time.sleep(.25)
        after = status()
        time.sleep(1.1)
        assert status() == after and c.req("value", "MessageInput")["value"] == "再简单一点"
        return dict(before=before, during=during, after=after, waited=waited)


def waiting(exe):
    sample = observe_wait(exe)
    elapsed = re.search(r"(\d+)s", sample["during"])
    assert elapsed and 1 <= int(elapsed[1]) <= sample["waited"] + 1, sample
    return sample


def wait_elapsed_label(status):
    # The label truncates elapsed seconds. A first dispatcher tick just
    # before 1.000s can still render zero. Require a real, plausible update
    # within the same two-tick budget as observe_wait, returning immediately.
    start = time.monotonic()
    first = current = status()
    while True:
        waited = time.monotonic() - start
        match = re.match(r"Generating, (\d+)s elapsed\b", current)
        if waited <= 2.35 and match and 1 <= int(match[1]) <= waited + 1:
            return dict(first=first, current=current, waited=round(waited, 3))
        if waited >= 2.35:
            raise AssertionError(dict(first=first, current=current, waited=waited))
        time.sleep(min(.08, 2.35 - waited))
        current = status()


def wait_stop(exe):
    def configure(root):
        (root / "local-chat/data/ui-language.txt").write_text("en-US", encoding="utf-8")
        return [session("A", []), session("B", ["旧问题", "旧回答"], draftInput="另一份草稿")]
    with fixture(exe, configure) as (c, root, doc, req):
        c.resize(810, 665)
        c.set_value("MessageInput", "What is an eclipse?")
        c.click("SendButton")
        request(req)
        status = lambda: c.req("value", "ChatWorkspaceStatus")["value"]
        elapsed = wait_elapsed_label(status)
        c.select("SessionPicker", "B")
        run.wait_value(c, "MessageInput", "另一份草稿")
        away = status()
        time.sleep(1.25)
        assert status() == away and "Generating" not in away, (away, status())
        c.select("SessionPicker", "A")
        c.click("SendButton")
        (root / "reply-to-chat").touch()
        run.wait_value(c, "MessageInput", "What is an eclipse?")
        stopped = status()
        time.sleep(1.25)
        assert "stopped" in stopped.lower() and status() == stopped, (stopped, status())
        assert not find(run.get(doc))["history"]
        return dict(**elapsed, away=away, stopped=stopped)


def first_fragment(exe):
    def configure(root):
        path = root / "local-chat/data/settings.json"
        run.put(path, dict(run.get(path), stream_responses=True))
        (root / "enable-stream-reading").touch()
        (root / "one-stream-fragment").touch()
        return [session("A", [])]
    with fixture(exe, configure) as (c, root, doc, req):
        c.set_value("MessageInput", "请举一个例子。")
        c.click("SendButton")
        request(req)
        try:
            deadline = time.monotonic() + 3
            while not c.req("contains", "流式内容")["contains"]:
                if time.monotonic() >= deadline:
                    raise AssertionError("The first fragment is waiting for another part to arrive")
                time.sleep(.04)
            assert not find(run.get(doc))["history"]
        finally:
            (root / "stream-continue").touch()
        reply = find(wait_json(doc, lambda d: len(find(d)["history"]) == 2))["history"][1]["content"]
        assert reply.count("流式内容") == 1 and reply.endswith("最终一段。")
        return dict(visibleBeforeNext=True, answer=reply)


def automatic_effort(exe):
    """Check what ordinary Send actually requests, without loading a model."""
    profile_id = "qwen4-35b-vision"
    alias = "atomicchat:qwen4-35b-a3b-uncensored-vision"

    def configure(root):
        (root / "chat-test-window").write_text("8192", encoding="ascii")
        profiles_path = root / "runtime/model-profiles.json"
        profiles = run.get(profiles_path)
        first = profiles["profiles"][0]
        first.update(id=profile_id, display_name="Qwen4 35B 看图")
        first["service"].update(model_alias=alias, reasoning_enabled=False)
        profiles["default_id"] = profile_id
        run.put(profiles_path, profiles)
        run.put(root / "runtime/model-service.json", first["service"])
        path = root / "local-chat/data/settings.json"
        settings = run.get(path)
        settings.update(selected_text_profile_id=profile_id, text_model_cards={
            profile_id: dict(auto_reasoning=True, stream_responses=False)})
        run.put(path, settings)
        return [session("A", [])]

    cases = [
        ("今天是星期三，往后推45天是星期几？", True, 1),
        ("从第1页到第120页，数字1出现多少次？", True, 1),
        ("那第二个呢？", False, 1),
        ("直接回答。今天是星期三，往后推45天是星期几？", False, 1),
        ("翻译成英文：星期六再过100天是星期几？", False, 1),
        ("写一段100到150字的短文，主题是海边。", False, 2),
    ]
    with fixture(exe, configure) as (c, root, doc, req):
        (root / "reply-to-chat").touch()
        trace = root / "chat-service-requests.txt"
        observed = []
        for index, (question, low, calls) in enumerate(cases):
            before = trace.read_text().splitlines() if trace.exists() else []
            req.unlink(missing_ok=True)
            c.set_value("MessageInput", question)
            c.req("click", "SendButton")
            saved = find(wait_json(doc, lambda d: len(find(d)["history"]) == (index + 1) * 2))
            sent = run.get(req)
            template = sent.get("chat_template_kwargs", {})
            count = trace.read_text().splitlines()[len(before):].count("/v1/chat/completions")
            assert sent["model"] == alias and saved["history"][-2]["content"] == question
            assert saved["history"][-1]["content"] == "private-window-ok"
            assert count == calls, (question, count, calls)
            assert template.get("enable_thinking") is low, (question, template)
            assert template.get("reasoning_effort") == ("low" if low else None), template
            if low:
                assert sent["reasoning_budget_tokens"] > 0, sent
            if calls == 2:
                assert "100" in sent["messages"][-1]["content"]
            observed.append(dict(question=question, template=template, calls=count))
        return observed


CASES = dict(general_effort=automatic_effort, general_normal=normal, general_constrained=constrained, general_pronoun=pronoun,
             general_long=long_history, general_long_reply=long_reply, general_recall=recall_after_list,
             general_apply_correction=apply_correction, general_carry_choice=carry_choice, general_switch=switch_topic,
             general_decision_format=decision_format, general_no_implicit_style=no_implicit_style, general_waiting=waiting,
             general_wait_stop=wait_stop, general_first_fragment=first_fragment)

if __name__ == "__main__":
    run_cases(CASES)
