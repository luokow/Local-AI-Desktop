"""Continuity checks for the isolated desktop. No model weights or user data."""
from pathlib import Path
import argparse
import json
import os
import re
import subprocess
import tempfile
import time
import traceback
from contextlib import contextmanager

from PIL import Image

import run
import operations
import model_quick_switch as models
from chat_continuity import fixture, session
from chat_reference import choose
from image_studio import SCRIPT
from image_generation import until, pressed


PASSAGE_COMMANDS = ("ReviseSelectedText", "QuoteSelectedText", "ConfirmSelectedText",
                    "AddSelectedTextToManuscript", "SendSelectedTextToVideo",
                    "SendSelectedTextToImage", "VoiceReadSelection", "StudioPassage")


def passage_bounds(c):
    previous = None

    def settled():
        nonlocal previous
        bounds = c.req("rects")["bounds"]
        current = {k: bounds.get(k) for k in (*PASSAGE_COMMANDS, "TranscriptList", "MessageInput")}
        ready = previous == current and all(current.values())
        previous = current
        return current if ready else None

    return until(settled, 5)


def check_passage_buttons(c, b, span):
    view = b["TranscriptList"]
    for key in PASSAGE_COMMANDS:
        rect = b[key]
        assert rect["w"] > 0 and rect["h"] > 0, (key, b)
        assert rect["y"] + rect["h"] <= max(view["y"], span["top"]) + 1 or \
            rect["y"] >= min(view["y"] + view["h"], span["bottom"]) - 1, ("selection covered", key, rect, view, span)
        assert rect["x"] >= view["x"] - 1 and rect["x"] + rect["w"] <= view["x"] + view["w"] + 1, (key, rect)
        assert rect["y"] + rect["h"] <= b["MessageInput"]["y"] + 1, (key, rect, b)
        hit = c.req("hit-test-point", key, f'{rect["x"]+rect["w"]/2},{rect["y"]+rect["h"]/2}')
        assert hit["ownsFirst"], (key, hit)


def resize_selection(exe, out, evidence):
    """Keep one native range across font breakpoints. Never select it again."""
    phrase = "从西边的长廊走来，她停在站台旁，仔细看了看手里的那封信。" * 62
    original = "首句。" + phrase + "尾声。"
    evidence["cases"] = []
    for lang, font in (("zh-CN", 14), ("en-US", 22)):
        def configure(folder):
            data = folder / "local-chat/data"
            (data / "ui-language.txt").write_text(lang, encoding="utf-8")
            run.put(data / "reading-layout.json", dict(UiFontSize=font, InputFontSize=font,
                                                       InterfaceMotion=False, NavigationDock="top"))
            return [session("A", ["示例", original], draftInput="请保留这句话")]

        case = dict(lang=lang, font=font, windows=[])
        evidence["cases"].append(case)
        with fixture(exe, configure) as (c, root, doc, req):
            c.resize(1120, 820)
            c.req("scroll-transcript-offset", "", "248")
            until(lambda: c.req("transcript-scroll-state")["offset"] > 205)
            initial = c.req("select-rich-range", "focus", phrase)
            assert initial.pop("selected") == phrase
            case["initial"] = initial
            for width, height in ((1120, 820), (470, 735), (735, 775), (1150, 815)):
                c.resize(width, height)
                b = passage_bounds(c)
                span = c.req("inspect-rich-range", "", phrase)
                actual = span.pop("selected")
                assert actual == phrase, (width, span, initial, len(actual), actual[:12], actual[-12:])
                assert all(span[k] == initial[k] for k in ("startOffset", "endOffset")), (span, initial)
                view = b["TranscriptList"]
                assert view["h"] > 100 and span["top"] < view["y"] < view["y"] + view["h"] < span["bottom"], (view, span)
                check_passage_buttons(c, b, span)
                case["windows"].append(dict(width=width, height=height, span=span, buttons=b, dpi=c.dpi,
                                            rows=len({b[k]["y"] for k in PASSAGE_COMMANDS}), hitCount=len(PASSAGE_COMMANDS)))
                if width in (470, 1150):
                    c.shot(out / f"{lang}-{width}.png")
            c.click("ReviseSelectedText")
            actual = until(lambda: c.req("value", "ChatRevisionDraft")["value"])
            if actual != phrase:
                c.shot(out / f"{lang}-revision.png")
                raise AssertionError(("revision differs", len(phrase), len(actual), actual[:16], actual[-16:]))
            choose(c, "cancel")
            assert c.req("value", "MessageInput")["value"] == "请保留这句话"
            assert not req.exists()
            case.update(unchangedSelection=True, preservedDraft=True, requests=0)


def selection(exe, out, evidence):
    excerpt = "从站台尽头往回看，玻璃顶棚下的雨滴在灯光里连成一条亮线。" * 26
    original = "开篇。" + excerpt + "收尾。"
    with fixture(exe, lambda _: [session("A", ["续写", original], draftInput="保留输入")]) as (c, root, doc, req):
        evidence["windows"] = []
        c.resize(985, 760)
        c.req("scroll-transcript-top")
        start = c.req("select-rich-range", "focus", "开篇。")
        assert start["selected"] == "开篇。"
        short = until(lambda: c.req("rects")["bounds"].get("QuoteSelectedText"))
        assert short["y"]+short["h"] <= start["top"] or short["y"] >= start["bottom"], (short, start)
        c.focus("QuoteSelectedText")
        c.window_key(run.con.VK_ESCAPE)
        until(lambda: "QuoteSelectedText" not in c.req("rects")["bounds"])
        assert c.req("value", "MessageInput")["value"] == "保留输入"
        c.resize(520, 750)
        assert "QuoteSelectedText" not in c.req("rects")["bounds"], "Resize reopened a dismissed toolbar"
        evidence["short"] = dict(span=start, quote=short, escape=True, stayedClosed=True)
        for width, height in [(1080, 740), (560, 730), (1040, 820)]:
            c.resize(width, height)
            c.req("scroll-transcript-offset", "", "232")
            until(lambda: c.req("transcript-scroll-state")["offset"] > 210)
            span = c.req("select-rich-range", "focus", excerpt)
            assert span.pop("selected") == excerpt
            b = passage_bounds(c)
            c.shot(out / f"selection-{width}.png")
            record = dict(width=width, height=height, span=span, buttons=b, dpi=c.dpi)
            evidence["windows"].append(record)
            check_passage_buttons(c, b, span)
        c.click("ReviseSelectedText")
        until(lambda: c.req("value","ChatRevisionDraft")["value"] == excerpt)
        choose(c, "cancel")
        assert c.req("value", "MessageInput")["value"] == "保留输入"
        assert not req.exists()


@contextmanager
def workspaces(exe, history=False, configure=models.configure):
    with tempfile.TemporaryDirectory(prefix="local-ai-flow-", ignore_cleanup_errors=True) as temp:
        root = Path(temp)
        (root/"generate.py").write_text(SCRIPT, encoding="utf-8")
        (root/"mode.txt").write_text("hold-1")
        Image.new("RGB", (1024, 1024), "#1f8b76").save(root/"sample.png")
        c = run.Client(exe, root, False, history=history)
        c.extra_env.update(LOCAL_AI_USER_ROOT=str(root/"test-user"), LOCAL_AI_IMAGE_FIXTURE="1")
        try:
            c.start(configure=configure)
            operations.wait_for_workspace(c)
            c.resize(1050, 810)
            port = run.get(root/"runtime/model-service.json")["port"]
            yield c, root, port
        finally:
            (root/"resume").touch()
            (root/"reply-to-chat").touch()
            (root/"enable-model-fixture").unlink(missing_ok=True)
            for marker in root.glob("listener-*.pid"):
                (root/("exit-fixture-" + marker.read_text().strip())).touch()
            c.stop()


def image_from_chat(exe, out, evidence):
    with workspaces(exe) as (c, root, port):
        text = lambda key: c.req("value",key)["value"]
        models.click_menu_action(c, "提前加载模型")
        operations.wait_model_action(c, "释放当前模型")
        evidence["chatPid"] = models.wait_listener(root,port)
        c.shot(out/"chat-loaded.png")
        pressed(c, "ImageDockButton")
        prompt = "山顶的白色小屋"
        c.set_value("ImagePrompt", prompt)
        assert operations.listening(port), "Browsing or typing stopped the model"
        pressed(c, "ImageSubmit")
        until(lambda: "正在等待" in text("ImageStatus"))
        evidence["chatAliveAtImageStart"] = operations.listening(port)
        progress = lambda: f"{text('ImageStatus')} {text('ImageElapsed')}"
        evidence["progress"] = [progress()]
        c.shot(out/"image-running.png")
        pressed(c, "ChatModeItem")
        time.sleep(1.2)
        pressed(c, "ImageDockButton")
        evidence["progress"].append(progress())
        c.shot(out/"image-return.png")
        (root/"resume").touch()
        until(lambda: "种子" in text("ImageStatus"))
        evidence["completed"] = text("ImageStatus")
        evidence["received"] = [json.loads(line)["prompt"] for line in (root/"received.jsonl").read_text().splitlines()]
        assert evidence["received"] == [prompt] and "3.5" in evidence["completed"], evidence
        assert not evidence["chatAliveAtImageStart"], ("idle chat service still running with image job", evidence)
        elapsed = [re.search(r"\d+:\d{2}:\d{2}", s) for s in evidence["progress"]]
        assert all(elapsed) and elapsed[1].group() > elapsed[0].group(), evidence


def fill_replacement(exe, out, evidence):
    with workspaces(exe, history=True) as (c, root, _):
        models.open_working_page(c, "chat")
        models.choose_option(c, "QuickModel_" + models.TEXT_B)
        until(lambda: models.selected(root)["text"] == models.TEXT_B)
        ports = {i["id"]: i["service"]["port"] for i in run.get(root / "runtime/model-profiles.json")["profiles"]}
        evidence["ports"] = ports
        models.open_working_page(c, "hanhua")
        models.click_menu_action(c, "提前加载模型")
        operations.wait_model_action(c, "释放当前模型")
        evidence["owned"] = models.wait_listener(root, ports[models.TEXT_A])
        c.shot(out/"loaded.png")
        models.choose_option(c, "QuickModel_" + models.TEXT_B)
        try:
            until(lambda: models.selected(root)["hanhuaFill"] == models.TEXT_B, 4)
            operations.wait_model_action(c, "释放当前模型")
            evidence["shared"] = models.wait_listener(root, ports[models.TEXT_B])
            assert not operations.listening(ports[models.TEXT_A])
            models.open_working_page(c, "chat")
            operations.wait_model_action(c, "释放当前模型")
            assert evidence["shared"] == models.wait_listener(root, ports[models.TEXT_B])
        finally:
            c.shot(out/"replacement.png")
            evidence["after"] = models.selected(root)
            evidence["portsAfter"] = [p for p in ports.values() if operations.listening(p)]
            if "HanhuaJobStatus" in c.req("rects")["bounds"]:
                evidence["statusText"] = c.req("value","HanhuaJobStatus")["value"]


def lock_and_cancel(exe, out, evidence):
    with workspaces(exe) as (c, root, port):
        label = "WorkspaceModelLock"
        request = root / "received.jsonl"
        value = lambda key: c.req("value", key)["value"]
        bounds = lambda: c.req("rects")["bounds"]
        assert label not in bounds()
        operations.click_model_action(c, "提前加载模型")
        operations.wait_model_action(c, "释放当前模型")
        pid = models.wait_listener(root, port)
        evidence["owned"] = pid
        assert "锁定聊天" in c.info(label)["accessibleName"]
        pressed(c, label)
        assert "解锁聊天" in c.info(label)["accessibleName"]
        c.shot(out / "locked-chat.png")
        assert not operations.open_model_menu(c, "QuickModel_" + models.TEXT_B)["enabled"]
        c.req("close-flyout", "ComposerModelButton")
        assert models.selected(root)["text"] == models.TEXT_A
        pressed(c, "ImageDockButton")
        prompt = "湖面倒映着松树"
        c.set_value("ImagePrompt", prompt)
        c.resize(490, 750)
        pressed(c, "ImageSubmit")
        until(lambda: "已锁定" in value("ImageStatus"))
        evidence["lockMessage"] = value("ImageStatus")
        evidence["compact"] = {k: bounds()[k] for k in (label, "ComposerModelButton", "WorkspaceModelMenu")}
        c.shot(out / "unlock-from-image.png")
        assert not request.exists() and value("ImagePrompt") == prompt
        assert pid == models.wait_listener(root, port)
        pressed(c, label)
        assert label not in bounds() and not request.exists() and operations.listening(port)
        (root / "private-text-job").touch()
        pressed(c, "ImageSubmit")
        until(lambda: "仍在处理请求" in value("ImageStatus"))
        evidence["busy"] = value("ImageStatus")
        assert "失败" not in evidence["busy"] and "ImageElapsed" not in bounds()
        assert not request.exists() and value("ImagePrompt") == prompt and pid == models.wait_listener(root, port)
        (root / "private-text-job").unlink()
        pressed(c, "ImageSubmit")
        until(lambda: "正在等待" in value("ImageStatus"))
        assert not operations.listening(port) and len(request.read_text().splitlines()) == 1
        pressed(c, "ChatModeItem")
        c.set_value("MessageInput", "保留这条输入")
        pressed(c, "SendButton")
        assert value("MessageInput") == "保留这条输入" and not operations.listening(port)
        evidence["reverseBlocked"] = c.req("contains", "本机正在生图")["contains"]
        assert evidence["reverseBlocked"]
        pressed(c, "ImageDockButton")
        until(lambda: value("ImageElapsed") >= "00:00:02")
        evidence["elapsedBeforeCancel"] = value("ImageElapsed")
        pressed(c, "ImageSubmit")
        until(lambda: "已取消" in value("ImageStatus"))
        assert "ImageElapsed" not in bounds() and value("ImagePrompt") == prompt
        (root / "mode.txt").write_text("hold-2")
        pressed(c, "ImageSubmit")
        until(lambda: "正在等待" in value("ImageStatus"))
        evidence["elapsedAfterRetry"] = value("ImageElapsed")
        assert evidence["elapsedAfterRetry"] < evidence["elapsedBeforeCancel"]
        (root / "resume").touch()
        until(lambda: "种子" in value("ImageStatus"))
        evidence["received"] = [json.loads(s)["prompt"] for s in request.read_text().splitlines()]
        assert "ImageElapsed" not in bounds() and evidence["received"] == [prompt, prompt]
        pressed(c, "ChatModeItem")
        assert value("MessageInput") == "保留这条输入"
        operations.click_model_action(c, "提前加载模型")
        operations.wait_model_action(c, "释放当前模型")
        assert "锁定聊天" in c.info(label)["accessibleName"] and "解锁" not in c.info(label)["accessibleName"]
        assert pid != models.wait_listener(root, port)


def studio_feedback(exe, out, evidence):
    """A hidden task panel cannot be the only place that explains a blocked start."""
    with workspaces(exe) as (c, root, chat):
        label = "WorkspaceModelLock"
        msg = "HistoryOpenError"
        def bounds():
            return c.req("rects")["bounds"]

        def warning(expected, shot):
            until(lambda: msg in bounds(), 5)
            text = c.req("value", msg)["value"]
            assert expected in text, (text, expected)
            boxes = bounds()
            rect = boxes[msg]
            card = boxes["StudioHomeCard"]
            control = boxes["ComposerModelButton"]
            c.shot(out / (shot + ".png"))
            evidence[shot] = dict(text=text, rect=rect, card=card, model=control)
            assert rect["h"] > 0 and rect["y"] >= card["y"] + card["h"] - 1, (rect, card)
            assert rect["y"] >= control["y"] + control["h"] - 1 or \
                rect["y"] + rect["h"] <= control["y"] + 1, (rect, control)
            assert c.req("hit-test-point", msg, f'{rect["x"]+rect["w"]/2},{rect["y"]+rect["h"]/2}')["ownsFirst"]

        operations.click_model_action(c, "提前加载模型")
        operations.wait_model_action(c, "释放当前模型")
        pid = models.wait_listener(root, chat)
        video = run.get(root / "runtime/video-model-profiles.json")["profiles"][0]["Service"]["port"]
        pressed(c, label)
        pressed(c, "VideoModeItem")
        c.resize(535, 755)
        operations.click_model_action(c, "启动视频服务")
        warning("解锁聊天", "video-locked")
        assert models.wait_listener(root, chat) == pid and not operations.listening(video)
        pressed(c, label)
        until(lambda: msg not in bounds())
        (root / "private-text-job").touch()
        operations.click_model_action(c, "启动视频服务")
        operations.wait_model_action(c, "重试启动视频服务")
        warning("仍在处理请求", "video-busy")
        assert models.wait_listener(root, chat) == pid and not operations.listening(video)
        (root / "private-text-job").unlink()
        operations.click_model_action(c, "重试启动视频服务")
        operations.wait_model_action(c, "停止视频服务")
        until(lambda: msg not in bounds())
        running = models.wait_listener(root, video)
        assert not operations.listening(chat)
        pressed(c, label)
        pressed(c, "HanhuaModeItem")
        operations.click_model_action(c, "提前加载模型")
        warning("解锁视频", "fill-locked")
        assert models.wait_listener(root, video) == running and not operations.listening(chat)
        pressed(c, label)
        until(lambda: msg not in bounds())
        evidence.update(cleared=True, noSpuriousGeneration=not (root / "received.jsonl").exists())
        assert evidence["noSpuriousGeneration"]


def video_exchange(exe, out, evidence):
    with workspaces(exe) as (c, root, port):
        label = "WorkspaceModelLock"
        start = "提前加载模型"
        ready = "释放当前模型"
        operations.click_model_action(c, start)
        operations.wait_model_action(c, ready)
        evidence["chat"] = models.wait_listener(root, port)
        pressed(c, "VideoModeItem")
        video = run.get(root / "runtime/video-model-profiles.json")["profiles"][0]["Service"]["port"]
        assert operations.listening(port) and not operations.listening(video)
        operations.click_model_action(c, "启动视频服务")
        operations.wait_model_action(c, "停止视频服务")
        evidence["video"] = models.wait_listener(root, video)
        assert not operations.listening(port)
        pressed(c, label)
        pressed(c, "ChatModeItem")
        assert "解锁视频" in c.info(label)["accessibleName"]
        c.set_value("MessageInput", "保留草稿")
        pressed(c, "SendButton")
        assert "已锁定" in c.req("value", "ChatWorkspaceStatus")["value"]
        assert c.req("value", "MessageInput")["value"] == "保留草稿"
        assert models.wait_listener(root, video) == evidence["video"]
        assert not operations.listening(port)
        pressed(c, label)
        (root / "private-video-job").touch()
        operations.click_model_action(c, start)
        until(lambda: c.req("contains","视频服务仍有任务")["contains"])
        assert not operations.listening(port)
        assert models.wait_listener(root, video) == evidence["video"]
        assert not (root / "video-free-request").exists()
        (root / "private-video-job").unlink()
        operations.click_model_action(c, "重试加载模型")
        operations.wait_model_action(c, ready)
        evidence["newChat"] = models.wait_listener(root, port)
        assert not operations.listening(video)
        assert c.req("value", "MessageInput")["value"] == "保留草稿"
        pressed(c, "VideoModeItem")
        operations.click_model_action(c, "启动视频服务")
        def second_ready():
            action = operations.open_model_menu(c)
            c.req("close-flyout", "ComposerModelButton")
            if action["label"] == "重试启动视频服务":
                c.shot(out / "second-start.png")
                b = c.req("rects")["bounds"]
                evidence["listeners"] = [p for p in (port, video) if operations.listening(p)]
                evidence["videoError"] = {k: c.req("value", k)["value"] for k in
                    ("VideoJobStatus", "VideoJobPhase", "VideoStatusDetails", "HomeShortcutStatus", "HistoryOpenError") if k in b}
                evidence["service"] = c.info("ComposerModelButton")
                raise AssertionError(evidence["videoError"])
            return action["enabled"] and action["label"] == "停止视频服务"
        until(second_ready, 18)
        evidence["nextVideo"] = models.wait_listener(root, video)
        assert not operations.listening(port)
        # A listener can persist briefly after the owned process exits. Keep
        # the same window and ports; a fresh root for every hop hides this.
        evidence["roundTrips"] = []
        for _ in range(2):
            pressed(c, "ChatModeItem")
            operations.click_model_action(c, start)
            operations.wait_model_action(c, ready)
            chat_pid = models.wait_listener(root, port)
            assert not operations.listening(video)
            assert c.req("value", "MessageInput")["value"] == "保留草稿"
            pressed(c, "VideoModeItem")
            operations.click_model_action(c, "启动视频服务")
            until(second_ready, 18)
            current = models.wait_listener(root, video)
            assert not operations.listening(port)
            evidence["roundTrips"].append(dict(chat=chat_pid, video=current))
        pressed(c, "ImageDockButton")
        c.set_value("ImagePrompt", "海边的站台")
        pressed(c, "ImageSubmit")
        until(lambda: "正在等待" in c.req("value", "ImageStatus")["value"])
        assert not operations.listening(video) and not operations.listening(port)
        (root / "resume").touch()
        until(lambda: "种子" in c.req("value", "ImageStatus")["value"])
        evidence["received"] = [json.loads(s)["prompt"] for s in (root / "received.jsonl").read_text().splitlines()]
        assert evidence["received"] == ["海边的站台"]


def protected(exe, out, evidence):
    # A listener that was not launched by this client must survive even if
    # it answers the same health and model identity requests.
    with workspaces(exe) as (c, root, port):
        alias = run.get(root / "runtime/model-service.json")["model_alias"]
        external = subprocess.Popen([str(root / "llama-server.exe"), "--port", str(port), "--alias", alias],
            env={**os.environ, "LOCAL_AI_FRAME_TEST": str(root)}, creationflags=subprocess.CREATE_NO_WINDOW)
        try:
            until(lambda: operations.listening(port))
            # Opening the menu may already discover the external listener.
            action = operations.open_model_menu(c)
            if action["enabled"] and action["label"] == "提前加载模型":
                c.click(operations.MODEL_ACTION)
            else:
                c.req("close-flyout", operations.COMPOSER_MODEL)
            operations.wait_model_action(c, "释放当前模型")
            assert "WorkspaceModelLock" not in c.req("rects")["bounds"]
            pressed(c, "ImageDockButton")
            c.set_value("ImagePrompt", "晚霞")
            pressed(c, "ImageSubmit")
            evidence["external"] = c.req("value", "ImageStatus")["value"]
            assert "其他程序" in evidence["external"] and "失败" not in evidence["external"]
            assert external.poll() is None and operations.listening(port)
            assert not (root / "received.jsonl").exists()
            assert c.req("value", "ImagePrompt")["value"] == "晚霞"
        finally:
            (root / f"exit-fixture-{external.pid}").touch()
            external.wait(timeout=4)

    def coexist(root):
        models.configure(root)
        path = root / "local-chat/data/settings.json"
        prefs = run.get(path)
        prefs["enforce_text_video_model_exclusivity"] = False
        run.put(path, prefs)
    with workspaces(exe, configure=coexist) as (c, root, port):
        operations.click_model_action(c, "提前加载模型")
        operations.wait_model_action(c, "释放当前模型")
        pid = models.wait_listener(root, port)
        pressed(c, "VideoModeItem")
        video = run.get(root / "runtime/video-model-profiles.json")["profiles"][0]["Service"]["port"]
        operations.click_model_action(c, "启动视频服务")
        operations.wait_model_action(c, "停止视频服务")
        vid = models.wait_listener(root, video)
        assert models.wait_listener(root, port) == pid
        evidence["coexist"] = [pid, vid]
        pressed(c, "ImageDockButton")
        c.set_value("ImagePrompt", "山谷的晨雾")
        (root / "private-video-job").touch()
        pressed(c, "ImageSubmit")
        until(lambda: "视频服务仍有任务" in c.req("value", "ImageStatus")["value"])
        assert models.wait_listener(root, port) == pid and models.wait_listener(root, video) == vid
        assert not (root / "received.jsonl").exists()
        (root / "private-video-job").unlink()
        pressed(c, "ImageSubmit")
        until(lambda: "正在等待" in c.req("value", "ImageStatus")["value"])
        assert not operations.listening(port) and not operations.listening(video)
        (root / "resume").touch()
        until(lambda: "种子" in c.req("value", "ImageStatus")["value"])
        evidence["images"] = len((root / "received.jsonl").read_text().splitlines())
        assert evidence["images"] == 1


CASES = {"selection": selection, "resize": resize_selection, "handoff": image_from_chat, "fill": fill_replacement, "lock": lock_and_cancel,
         "video": video_exchange, "feedback": studio_feedback, "protected": protected}


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--exe", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--case", choices=CASES, required=True)
    opt = parser.parse_args()
    opt.out.mkdir(parents=True,exist_ok=True)
    proof = dict(case=opt.case, status="FAIL", executable=str(opt.exe), sha256=run.sha(opt.exe))
    try:
        CASES[opt.case](opt.exe, opt.out, proof)
        proof["status"] = "PASS"
        print("PASS", opt.case)
    except Exception:
        proof["error"] = traceback.format_exc()
        raise
    finally:
        run.put(opt.out/"receipt.json",proof)
