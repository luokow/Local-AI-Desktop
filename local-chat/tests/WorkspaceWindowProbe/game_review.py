"""Private desktop check. Exercises the installed WinUI panel with isolated tools."""
import argparse
import json
import sys
import time
from pathlib import Path

import run
from operations import wait_for_workspace
from hanhua_queue import wait_until


def fixture(root):
    pack = root / "tool pack"
    scripts = pack / "tools"
    scripts.mkdir(parents=True)
    unity = root / "Demo"
    unity.mkdir()
    for name in ("UnityPlayer.dll", ".hanhua-unity-runtime.json"):
        (unity / name).write_text('{}', encoding="utf-8")
    (unity / "Demo_Data").mkdir()
    (unity / ".localai-unity-managed.json").write_text("{}", encoding="utf-8")
    (scripts / "unity_manage.py").write_text(
        "import os,json,sys,pathlib\n"
        "action=sys.argv[1][2:]\n"
        "payload = [sys.argv[1:],os.getenv('HANHUA_GLOSSARY', '')]\n"
        "pathlib.Path(action+'.json').write_text(json.dumps(payload), encoding='utf-8')\n"
        "print(json.dumps({'message':'Check completed '+action,'blocked':action=='inspect'}))\n"
        "sys.exit(2 if action=='inspect' else 0)\n",
        encoding='utf-8')
    (scripts / "one_click_rm.py").touch()
    (scripts / "one_click_unity.py").write_text(
        "import os,json,sys,pathlib\n"
        "result = [sys.argv[1:],os.getenv('HANHUA_GLOSSARY', '')]\n"
        "pathlib.Path('seen.json').write_text(json.dumps(result), encoding='utf-8')\n",
        encoding='utf-8')
    data = root / "local-chat/data"
    settings = run.get(data / "settings.json")
    settings.update(hanhua_pack_root=str(pack), hanhua_python_exe=sys.executable, hanhua_engine="aliyun")
    run.put(data / "settings.json", settings)
    session = dict(id="gloss", title="Demo", sourcePath=str(unity), jobId="archived",
                   kind="game", engine="aliyun", updatedAt="2026-12-10T00:00:00+08:00",
                   resultStatus="succeeded", resultOutputPath=str(unity), resultMessage="Ready")
    run.put(data / "hanhua-sessions.json", dict(version=1, active_id="gloss", sessions=[session], queue=[]))


def verify(exe, out):
    out.mkdir(exist_ok=False, parents=True)
    root = out / "private"
    client = run.Client(exe, root, False)
    evidence = {}
    try:
        client.extra_env['HANHUA_GLOSSARY'] = 'not-for-this-project'
        client.start(configure=fixture)
        client.resize(960, 740)
        wait_for_workspace(client)
        client.click("HanhuaModeItem")
        client.click("HanhuaMoreButton")
        client.click("HanhuaMoreGlossaryItem")
        marker = root / "tool pack/seen.json"
        for i, glossary in enumerate(["ミルノア = 米露诺娅", "ミルノア = 米尔诺雅", ""]):
            client.set_value("HanhuaGlossaryText", glossary)
            run.wait_value(client, "HanhuaGlossaryText", glossary)
            client.click("OpenHanhuaOutputButton")
            wait_until(marker.is_file)
            args, actual = run.get(marker)
            evidence[str(i)] = [args, actual]
            assert args == ["--play", str(root / "Demo")], args
            assert actual == glossary, (actual, glossary)
            marker.rename(marker.with_name(f"seen-{i}.json"))
            time.sleep(.45)
        panel = client.req("rects")["bounds"]
        for control in ['OpenHanhuaOutputButton','HanhuaReviewButton','HanhuaMoreButton']:
            evidence[control] = panel[control]
        client.click("HanhuaReviewButton")
        client.set_value("HanhuaTraceInput","迷子の台詞")
        client.click("PrimaryButton")
        wait_until((marker.parent / "trace.json").is_file)
        evidence["trace"] = run.get(marker.parent / "trace.json")
        assert evidence["trace"] == [["--trace",str(root/"Demo"),"迷子の台詞"],""]
        time.sleep(.5)
        client.click("CloseButton")
        client.set_value("HanhuaGlossaryText","ミルノア = 米露诺娅")
        client.click("HanhuaMoreButton")
        client.click("HanhuaUnityTermsItem")
        wait_until((marker.parent / "terms-impact.json").is_file)
        evidence["terms"] = run.get(marker.parent / "terms-impact.json")
        assert evidence["terms"] == [["--terms-impact",str(root/"Demo")],"ミルノア = 米露诺娅"]
        time.sleep(.5)
        client.click("CloseButton")
        client.click("HanhuaMoreButton")
        client.click("HanhuaUnityRestoreItem")
        client.click("CloseButton")
        assert not (marker.parent / "restore.json").exists()
        client.click("HanhuaMoreButton")
        client.click("HanhuaUnityRestoreItem")
        client.click("PrimaryButton")
        wait_until((marker.parent / "restore.json").is_file)
        evidence["restore"] = run.get(marker.parent / "restore.json")
        assert evidence["restore"] == [["--restore",str(root/"Demo")],""]
        time.sleep(.5)
        client.click("CloseButton")
        client.click("HanhuaComposerStartButton")
        wait_until((marker.parent / "inspect.json").is_file)
        time.sleep(.5)
        client.click("CloseButton")
        assert not marker.exists(), "blocked preflight must not launch the installer"
        evidence["blocked"] = run.get(marker.parent / "inspect.json")
        evidence['passed'] = True
    finally:
        client.stop()
        run.put(out / "receipt.json", evidence)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--exe", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    verify(args.exe, args.out)
