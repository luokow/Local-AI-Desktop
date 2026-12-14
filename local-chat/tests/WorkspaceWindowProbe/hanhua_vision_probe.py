"""Run an isolated real Local AI review from WinUI. Only the non-private RPG demo is supported here."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import socket
import sys
import time
from types import SimpleNamespace

import run
import translation_memory_review as review
from operations import wait_for_workspace
from first_question import close_test_server
from hanhua_queue import wait_until
from image_single_file_export import _dialog


def digest(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


def configure(root, args):
    kind = "image" if args.kind=="image" else "game"
    review.prepare(root,SimpleNamespace(kind=kind,theme=args.theme,tools=args.tools,mit=args.mit,
                    sample=args.sample,model=None,render=False,repeat_event=False))
    pack=root/"pack"
    script=pack/"tools"
    data=root/"local-chat/data"
    settings=run.get(data/"settings.json")
    settings.update(startup_model="none",onboarding_seen=True,use_memos=False,save_chat_logs=False)
    if args.vision:
        spec=run.get(args.vision)
        profile,card=spec["profile"],spec["card"]
        service=profile["service"]
        for field in ("server_executable","model_path"):
            service[field]=str((args.project/service[field]).resolve(strict=True))
        service["port"]=args.port
        name=profile["id"]
        run.put(root/"runtime/model-service.json",service)
        run.put(root/"runtime/model-profiles.json",dict(schema_version=1,default_id=name,profiles=[profile]))
        settings.update(selected_text_profile_id=name,text_model_cards={name:card},chat_attachments=card["chat_attachments"])
    run.put(data/"settings.json",settings)
    if kind=="game":
        path=pack/"work/简中/ManualTransFile.json"
        table=run.get(path)
        table.update({"はい":"可以","いいえ":"不要","スキルツリーを開くよ。":"现在为你打开技能树。"})
        run.put(path,table)
        if args.kind=="standalone":
            (pack/"work/简中/正文复核.json").rename(pack/"work/简中/demo-review.json")
    if kind=="image":
        path=pack/"work/_local_ai/active/translations.json"
        table=run.get(path)
        assert "スキルツリーを開くよ。" in table
        table["スキルツリーを開くよ。"]="旧译待改"
        run.put(path,table)
    # Instrument only the private entry script. All actual windows, HTTP calls, OCR and edits are release code.
    harness=Path(__file__).with_name("vision_review_child.py")
    config=dict(kind=args.kind,light=args.theme,vision=bool(args.vision),cancel=args.cancel,render=args.render,
                menu=args.menu,toolroot=str(args.tools),legacy=args.legacy)
    bootstrap="cfg="+repr(config)+"\n"+harness.read_text("utf8")
    entry="image_text_review.py" if kind=="image" else "rm_text_review.py"
    (script/entry).write_text(bootstrap,"utf8")
    (script/"vision_window.py").write_text(bootstrap,"utf8")


def run_test(args):
    args.out.mkdir(exist_ok=False,parents=True)
    root=args.out/"private"
    if args.vision:
        with socket.socket() as sock:
            sock.bind(("127.0.0.1",0))
            args.port=sock.getsockname()[1]
    client=run.Client(args.exe,root,False)
    result=dict(version_file=args.exe.name,winui_sha256=digest(args.exe.with_suffix(".dll")),kind=args.kind,
                screenshot_menu=args.menu,port=getattr(args,"port",None),theme=args.theme)
    start=time.monotonic()
    try:
        client.start(configure=lambda folder:configure(folder,args))
        client.resize(955,710)
        wait_for_workspace(client)
        if args.legacy and args.vision:
            from operations import wait_button
            wait_button(client,"StartTextModelPageButton","启动模型")
            client.click("StartTextModelPageButton")
            wait_button(client,"StartTextModelPageButton","关闭模型")
        client.click("HanhuaModeItem")
        result["loaded"]=round(time.monotonic()-start,3)
        if args.menu:
            client.click("HanhuaMoreButton")
            item=client.info("HanhuaScreenshotItem")
            assert item["enabled"] and item["control"]=="MenuFlyoutItem",item
            result["menu_label"]=item["label"]
            client.click("HanhuaScreenshotItem")
        else:
            assert client.info("HanhuaReviewButton")["enabled"]
            client.click("HanhuaReviewButton")
        if args.kind!="image":
            result["native_picker"]=_dialog(client,args.screen,seconds=20)
        report=root/"pack/vision-result.json"
        deadline=time.monotonic()+400
        while not report.is_file():
            client.ensure_running()
            errors=root/"pack/callback.txt"
            if errors.is_file():
                raise AssertionError(errors.read_text("utf8"))
            if time.monotonic()>deadline:
                raise TimeoutError("Review window did not finish")
            time.sleep(.15)
        value=run.get(report)
        result.update(value)
        if value.get("result")!="PASS":
            raise AssertionError(value)
        if args.kind!="standalone":
            wait_until(lambda:client.info("HanhuaReviewButton")["enabled"],seconds=15)
        result["unblocked"]=True
        for path in (root/"pack").glob("*.png"):
            shutil.copy2(path,args.out/path.name)
        result["elapsed"]=round(time.monotonic()-start,3)
    finally:
        if client.process and run.proc.GetExitCodeProcess(client.process)==259 and args.vision:
            try:
                close_test_server(client)
                result["shutdown_exit"]=run.proc.GetExitCodeProcess(client.process)
            except Exception as exc:
                result["close_error"]=repr(exc)
        client.stop()
        data=root/"local-chat/data"
        if (data/"settings.json").exists():
            saved=run.get(data/"settings.json")
            result["memos"]=saved.get("use_memos",False)
            result["active_profile"]=saved.get("selected_text_profile_id")
        result["chat_logs"]=[x.name for x in data.glob("*chat*.jsonl")]
        run.put(args.out/"receipt.json",result)
    assert not result["memos"] and not result["chat_logs"]
    print(json.dumps(result,ensure_ascii=False),flush=True)


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    for name in ("exe","tools","project","out","sample","mit"):
        parser.add_argument("--"+name,type=Path,required=True)
    parser.add_argument("--vision",type=Path)
    parser.add_argument("--screen",type=Path)
    parser.add_argument("--kind",choices=["game","standalone","image"],required=True)
    for flag in ("menu","cancel","render","legacy"):
        parser.add_argument("--"+flag,action="store_true")
    parser.add_argument("--theme",default="pine")
    args=parser.parse_args()
    assert args.kind=="image" or args.screen and args.screen.is_file()
    assert args.kind!="standalone" or args.menu
    run_test(args)
