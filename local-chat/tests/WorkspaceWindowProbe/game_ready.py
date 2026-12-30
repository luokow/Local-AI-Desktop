"""Play and stop scanning are different actions. Exercise both states in the real panel."""
import argparse
import json
from pathlib import Path
import sys
import time

import run
from hanhua_queue import choose_folder, read_snapshot, wait_until
from operations import wait_for_workspace

WORKER = r"""
from pathlib import Path
import json, time, sys
pack=Path(__file__).parents[1]
source=Path(sys.argv[-1])
output=pack/"demo-cn"
(output/"data").mkdir(parents=True,exist_ok=True)
(output/"data/System.json").write_text('{"gameTitle":"中文"}',encoding="utf8")
(output/"来源.txt").write_text(str(source),encoding="utf8")
(output/"Game.exe").write_bytes((source/"Game.exe").read_bytes())
def send(kind,outcome):
    message="QA ready" if outcome=="game_ready" and (pack/"busy-reader").is_file() else "QA"
    print(json.dumps(dict(type=kind,phase="inject",outcome=outcome,output=str(output),message=message)),flush=True)
def wait(name):
    for _ in range(750):
        if (pack/name).is_file():return
        time.sleep(.1)
    raise RuntimeError(name)
if (pack/"progress").is_file():
    print("="*60,flush=True)
    print(f"正在复制游戏到: {output}",flush=True)
    print("翻译走填字口 127.0.0.1:7770。先开 Local AI，不要同时开 MiniMax H3。",flush=True)
    print("开始翻译 32 句，可以去干别的，别关这个窗口。",flush=True)
    print(json.dumps(dict(type="phase",phase="translate",total=32,message="开始翻译 32 句")),flush=True)
    print("translate 32/743 empty keys engine=local model=unit-test",flush=True)
    print("batch failed, trying one by one: GaltranslLineCountError: unexpected galtransl reply length",flush=True)
    for n in (8,16,24,32):
        text=f"已处理 {n}/32，有效 1，待复核 0，同形短词 {n-1}"
        if n==32:text+="，预计剩余 0 秒"
        print(json.dumps(dict(type="progress",phase="translate",done=n,total=32,message=text)),flush=True)
    print("done filled=1 attention=31 total=743",flush=True)
    print("正在写回游戏文件…",flush=True)
    print(json.dumps(dict(type="phase",phase="inject",message="正在写回游戏文件")),flush=True)
    print("已保留原文，有 2 处需要确认。",flush=True)
send("phase","not_ready")
wait("ready")
if (pack/"unverified").is_file():
    send("done","writeback_review")
    raise SystemExit(0)
send("phase","game_ready")
if (pack/"busy-reader").is_file():
    wait("released")
    for index in range(1,32):
        print(json.dumps(dict(type="phase",phase="inject",message=f"正在本机识别第 {index} 张游戏贴图")),flush=True)
    (pack/"counters").touch()
    wait("checked")
print(json.dumps(dict(type="phase",phase="inject",message="正在识别第 2 张贴图")),flush=True)
wait("end")
send("done","writeback_complete")
"""


def exercise(exe, out, *, cancel=False, english=False, unverified=False, custom=False, busy_reader=False, brief_reader=False):
    assert not (busy_reader and brief_reader)
    reader = busy_reader or brief_reader
    pack = out/"private"/"pack"
    (pack/"tools").mkdir(parents=True)
    if unverified:
        (pack/"unverified").touch()
    if reader:
        (pack/"busy-reader").touch()
    if not (english or unverified or custom or reader):
        (pack/"progress").touch()
    (pack/"tools/one_click_rm.py").write_text(WORKER, "utf8")
    (pack/"tools/one_click_unity.py").write_text("", "utf8")
    source = out/"demo"
    (source/"data").mkdir(parents=True)
    (source/"data/System.json").write_text('{"gameTitle":"テスト"}',"utf8")
    # This fixture only tests enablement. The separate game run exercises launch.
    (source/"Game.exe").write_bytes(b"demo")
    path = out/"private/local-chat/data/hanhua-jobs.json"

    def configure(root):
        settings = root/"local-chat/data/settings.json"
        options = run.get(settings)
        options.update(hanhua_engine="aliyun",hanhua_pack_root=str(pack),hanhua_python_exe=sys.executable)
        if english:
            (settings.parent/"ui-language.txt").write_text("en-US",encoding="utf8")
        run.put(settings,options)
        if not cancel:
            appearance=dict(PaletteId="lemon",ArtworkId="lemon")
            if custom:
                appearance["PageTextOverrides"]={"hanhua":dict(Section="PLAY",Heading="自定标题",Description="保留我的说明",Idle="准备")}
            run.put(root/"local-chat/data/appearance.json",appearance)

    def job():
        return (read_snapshot(path).get("jobs") or [{}])[0] if path.is_file() else {}

    def button():
        return client.req("info","OpenHanhuaOutputButton")

    receipt = {}
    client = run.Client(exe,out/"private",cancel)
    try:
        client.start(configure=configure)
        client.resize(460 if cancel else 960,675 if cancel else 740)
        wait_for_workspace(client)
        client.click("HanhuaModeItem")
        choose_folder(client,source)
        client.click("HanhuaComposerStartButton")
        wait_until(lambda:job().get("message")=="QA")
        before = client.req("rects")["bounds"]
        assert "HanhuaComposerStartButton" in before and "OpenHanhuaOutputButton" not in before, before
        receipt["before"] = {"outputVisible": False, "startVisible": True}
        if (pack/"progress").exists():
            wait_until(lambda:"有 2 处需要确认" in client.req("value","JobLogText")["value"])
            visible=client.req("value","JobLogText")["value"]
            receipt["visibleProgress"]=visible
            assert "已处理 32/32，有效 1，待复核 0，同形短词 31" in visible,visible
            assert visible.count("已处理 ")==visible.count("正在写回游戏文件")==1,visible
            assert "done filled=" not in visible and "预计剩余 0 秒" not in visible,visible
            assert visible.count("开始翻译 32 句")==1 and "逐条重试" in visible,visible
            assert not any(part in visible for part in ("127.0.0.1", "empty keys", "batch failed", "====", "正在复制游戏到:")),visible
        if reader:
            # The elapsed-time tick can enable Play while PersistJob is still
            # retrying. The distinct log line is queued *after* that attempt.
            # Exercise release during retry and release after retries separately.
            receipt["readerMode"]="brief" if brief_reader else "extended"
            with path.open("rb") as held:
                previous = held.read()
                started=time.monotonic()
                (pack/"ready").touch()
                if brief_reader:
                    while not any(path.parent.glob(path.name+".*.tmp")):
                        assert time.monotonic()-started < 8, "expected a pending replacement"
                        time.sleep(.002)
                    receipt["pendingReplacement"]=True
                else:
                    wait_until(lambda: "OpenHanhuaOutputButton" in client.req("rects")["bounds"] and button()["enabled"])
                    receipt["lockedButton"]=button()
                    assert receipt["lockedButton"]["label"]=="启动汉化版"
                    wait_until(lambda:"QA ready" in client.req("value","JobLogText")["value"].splitlines())
                    receipt["attemptFinishedWhileLocked"]=True
                assert path.read_bytes()==previous
            receipt["heldMs"]=round((time.monotonic()-started)*1000,3)
            if brief_reader:
                wait_until(lambda:job().get("game_ready") is True)
                receipt["beforeCounters"]=job()
                assert receipt["beforeCounters"]["message"]=="QA ready",receipt
            else:
                assert job().get("game_ready") is not True
            (pack/"released").touch()
            wait_until(lambda:(pack/"counters").exists() and job().get("game_ready") is True)
            wait_until(lambda:"正在本机识别第 31 张游戏贴图" in client.req("value","JobLogText")["value"].splitlines())
            receipt["afterRelease"]=job()
            expected_checkpoint="QA ready" if brief_reader else "正在本机识别第 1 张游戏贴图"
            assert receipt["afterRelease"]["message"]==expected_checkpoint,receipt
            assert not any(path.parent.glob(path.name+".*.tmp"))
            (pack/"checked").touch()
        else:
            (pack/"ready").touch()
        if unverified:
            wait_until(lambda:job().get("status")=="succeeded" and button()["enabled"])
            assert button()["label"]=="打开结果" and job().get("game_ready") is False
            receipt["terminal"]=job()
            client.stop()
            client=run.Client(exe,out/"private",False)
            client.start(configure=configure,preserve_settings=True)
            wait_for_workspace(client)
            client.click("HanhuaModeItem")
            receipt["restored"]=button()
            assert receipt["restored"]["label"]=="打开结果" and receipt["restored"]["enabled"]
            receipt["status"]="PASS"
            return
        wait_until(lambda:job().get("message")=="正在识别第 2 张贴图")
        time.sleep(.35)
        receipt["ready"] = button()
        receipt["start"] = client.req("info","HanhuaComposerStartButton")
        receipt["scanDetail"] = client.req("value","HanhuaStatusDetails")["value"]
        assert "预计总剩余" not in receipt["scanDetail"],receipt["scanDetail"]
        expected = "Launch translated game" if english else "启动汉化版"
        assert receipt["ready"]["enabled"] and receipt["ready"]["label"]==expected,receipt
        assert receipt["start"]["label"]==("Stop scan" if english else "停止扫描"),receipt
        client.shot(out/"scan.png")
        client.click("HanhuaMoreButton")
        receipt["more"] = client.req("info","HanhuaMoreResultItem")
        assert receipt["more"]["enabled"] and receipt["more"]["label"]==("Open result folder" if english else "打开结果目录"),receipt
        client.click("HanhuaMoreLogItem")
        if cancel:
            client.click("HanhuaComposerStartButton")
        else:
            (pack/"end").touch()
        wait_until(lambda:job().get("status")==("cancelled" if cancel else "succeeded"))
        receipt["terminal"] = job()
        if cancel:
            assert "贴图" in job()["message"] or "scan" in job()["message"],job()
        wait_until(lambda:button()["enabled"])
        assert button()["label"]==expected
        client.stop()
        client=run.Client(exe,out/"private",cancel)
        client.start(configure=configure,preserve_settings=True)
        wait_for_workspace(client)
        client.click("HanhuaModeItem")
        receipt["restored"] = button()
        assert receipt["restored"]["enabled"] and receipt["restored"]["label"]==expected,receipt
        restored_bounds = client.req("rects")["bounds"]
        if "ChapterTitle" in restored_bounds:
            receipt["heading"]=client.req("value","ChapterTitle")["value"]
            receipt["description"]=client.req("value","ChapterSubtitle")["value"]
            if custom:
                assert (receipt["heading"],receipt["description"])==("自定标题","保留我的说明"),receipt
            else:
                assert receipt["heading"]==("Ready to play" if english else "汉化版已就绪"),receipt
        else:
            # Restored jobs with a log show the result canvas, not the empty landing.
            assert "HanhuaJobLog" in restored_bounds and "HanhuaJobStatus" in restored_bounds,restored_bounds
            receipt["restoredStatus"]=client.req("value","HanhuaJobStatus")["value"]
            assert receipt["restoredStatus"] == job()["message"].splitlines()[0] and job().get("game_ready") is True,receipt
        again=client.req("info","HanhuaComposerStartButton")
        assert again["label"]==("Retranslate" if english else "重新汉化"),again
        client.shot(out/"restored.png")
        if custom:
            client.click("NewSessionButton")
            wait_until(lambda:"ChapterTitle" in client.req("rects")["bounds"])
            receipt["customLanding"]=[client.req("value",key)["value"] for key in ("ChapterTitle","ChapterSubtitle")]
            assert receipt["customLanding"]==["自定标题","保留我的说明"],receipt
        assert (pack/"demo-cn/data/System.json").read_text("utf8")=='{"gameTitle":"中文"}'
        receipt["status"]="PASS"
    finally:
        (pack/"ready").touch()
        if reader:
            (pack/"released").touch()
            (pack/"checked").touch()
        (pack/"end").touch()
        client.stop()
        run.put(out/"receipt.json",receipt)


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--exe",type=Path,required=True)
    parser.add_argument("--out",type=Path,required=True)
    args=parser.parse_args()
    exercise(args.exe,args.out/"complete")
    exercise(args.exe,args.out/"cancel",cancel=True)
    exercise(args.exe,args.out/"english",english=True)
    exercise(args.exe,args.out/"unverified",unverified=True)
    exercise(args.exe,args.out/"custom",custom=True)
    exercise(args.exe,args.out/"reader",busy_reader=True)
    exercise(args.exe,args.out/"brief-reader",brief_reader=True)
    print("PASS game ready, stop scan, reopen, unverified result, customized landing text and both reader durations")
