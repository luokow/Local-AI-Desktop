"""Exercise video shot preview and media identity in a private native window. No generation."""
import argparse
import hashlib
import json
import shutil
import tempfile
import time
import wave
from pathlib import Path

import run
from operations import wait_for_workspace
from video_real_e2e import configure_real_profile


def inspect(client, predicate=lambda _: True):
    deadline = time.monotonic() + 6
    while True:
        state = client.req("video-plan")
        if predicate(state) or time.monotonic() >= deadline:
            return state
        time.sleep(.12)


def suggestions(c):
    result = {}
    for edit, popup in (("VideoPromptInput", "VideoMentionList"), ("ExpandedEditorText", "ExpandedMentionList")):
        if edit == "ExpandedEditorText":
            c.click("ExpandVideoInputButton")
        for text in ("准备", "请参考 @" if edit == "VideoPromptInput" else "请分别参考 @"):
            c.set_value(edit, text)
            c.req("video-end", edit)
        time.sleep(.16)
        result[edit] = c.req("video-suggestions", popup)["labels"] or []
        if edit == "ExpandedEditorText":
            c.click("ExpandedEditorCloseButton")
    return result


def verify(exe, comfy, first, last, clip, out, theme="pine", compact=False, baseline=False):
    out.mkdir(exist_ok=True, parents=True)
    def setup(root):
        configure_real_profile(root, comfy)
        run.put(root/"local-chat/data/appearance.json", dict(PaletteId=theme, ArtworkId=theme))
        for name, path in [("paper-boat-opening-frame-selected-begin.png", first),
                           ("blue-water-final-position-end.png", last), ("other.png", first), ("boat.mp4", clip)]:
            shutil.copyfile(path, root / name)
        with wave.open(str(root / "studio.wav"), "wb") as f:
            f.setparams((1,2,32000,0,"NONE",""))
            f.writeframes(bytes(192000))
        silent = Path(__file__).resolve().parent / "fixtures/media/neutral-preview.mp4"
        shutil.copyfile(silent, root/"quiet.mp4")
        for folder, source in (("previous", first), ("selected", last)):
            (root/folder).mkdir()
            shutil.copyfile(source, root/folder/"same.png")
        hp = root/"local-chat/data/video-sessions.json"
        data = run.get(hp)
        data["activeId"] = "video-empty"
        for entry in data["sessions"]:
            if entry["id"] in ("video-history", "video-same-title"):
                entry.update(firstFramePath=str(root/"paper-boat-opening-frame-selected-begin.png"),
                             lastFramePath=str(root/"blue-water-final-position-end.png"), durationSeconds=5)
                if entry["id"] == "video-history":
                    entry.update(conditioningMode="first_last_frame")
                else:
                    entry.update(conditioningMode="single_reference_image", referenceImagePaths=[str(root/"other.png")],
                                 referenceVideoPaths=[str(root/"boat.mp4")], referenceAudioPaths=[str(root/"studio.wav")])
        other = next(s for s in data["sessions"] if s["id"] == "video-same-title")
        data["sessions"].append(dict(other, id="video-mix-template", title="混合参考模板",
                                     draftPrompt="参考这艘船。"))
        for key, videos in (("silent", [str(root/"quiet.mp4")]), ("external", [])):
            data["sessions"].append(dict(other, id="video-"+key, title=key, referenceVideoPaths=videos))
        data["sessions"].append(dict(other, id="video-remap", title="同名不同目录",
            draftPrompt="按 <Picture 1> 的颜色。", referenceVideoPaths=[], referenceAudioPaths=[],
            referenceImagePaths=[str(root/"selected/same.png")],
            promptTagSources={"<Picture 1>":str(root/"previous/same.png")}))
        run.put(hp, data)

    data = dict(version=run.get(exe.parent/"release-manifest.json")["Version"],
                app=hashlib.sha256((exe.parent/"QwenLocalChat.WinUI.dll").read_bytes()).hexdigest(),
                theme=theme, compact=compact)
    with tempfile.TemporaryDirectory(prefix="shot-window-", dir=out) as temp:
        c = run.Client(exe, Path(temp), compact, history=True)
        try:
            c.start(configure=setup)
            wait_for_workspace(c)
            c.resize(800 if compact else 1120, 730 if compact else 880)
            c.click("VideoModeItem")
            c.select("VideoSessionPicker", "video-history")
            c.set_value("VideoPromptInput","水彩纸船向右漂，镜头固定，不要推进，只有水声。")
            # The previous session already had a nonempty preview. Wait for the
            # new subject after the editor debounce, then check camera and sound.
            data["initial"] = inspect(c, lambda r: "纸船向右漂" in (r["preview"] or "") or baseline)
            time.sleep(.28)
            c.shot(out/"keyframes.png")
            data["slots"] = {k:v for k,v in c.req("rects")["bounds"].items()
                             if k in ("FirstFramePathText","LastFramePathText","ClearFirstFrameButton","ClearLastFrameButton","VideoComposerSurface")}
            if not baseline:
                c.click("VideoShotPreviewButton")
                c.set_value("ExpandedEditorText","水彩纸船向右漂，固定机位，只有轻微水声。")
                data["edited"] = inspect(c, lambda r: "轻微水声" in (r["expanded"] or ""))
                c.click("ExpandedShotDetailButton")
                data["details"] = inspect(c,lambda r: bool(r["actual"]))
                c.shot(out/"expanded.png")
                c.click("ExpandedEditorCloseButton")
                data["closed"] = inspect(c, lambda r: "轻微水声" in (r["preview"] or ""))
                c.set_value("VideoPromptInput","红色纸船向右漂，镜头缓慢推进，只有水声。")
                time.sleep(.28)
                data["push"] = inspect(c)
                c.set_value("VideoPromptInput","固定机位，镜头快速推进。")
                time.sleep(.25)
                data["contradiction"] = inspect(c)
                c.click("VideoShotPreviewButton")
                data["reviewConflict"] = inspect(c)
                c.set_value("ExpandedEditorText","先固定机位，随后镜头快速推进。")
                data["sequenced"] = inspect(c,lambda r: not r["warning"])
                c.set_value("ExpandedEditorText","水彩风格，纸船向右漂，固定机位，仅保留水声，无配乐。")
                data["styleAction"] = inspect(c,lambda r: "水彩" in (r["expanded"] or ""))
                c.click("ExpandedEditorCloseButton")
            data["pair"] = suggestions(c)
            c.select("VideoSessionPicker", "video-same-title")
            data["mixed"] = inspect(c,lambda r: any("studio.wav" in s for s in r["choices"]))
            data["mixedMenus"] = suggestions(c)
            c.set_value("VideoPromptInput","参考 <Audio 2> 的声音。")
            time.sleep(.3)
            c.shot(out/"mixed.png")
            c.popup_select("VideoConditioningMode", "FirstLastFrame")
            data["invalid"] = inspect(c,lambda r: bool(r["preview"]) or baseline)
            data["switched"] = suggestions(c)
            c.select("VideoSessionPicker","video-empty")
            data["text"] = suggestions(c)
            if not baseline:
                for key in ("silent","external"):
                    c.select("VideoSessionPicker","video-"+key)
                    data[key] = inspect(c,lambda r: any("studio.wav" in s for s in r["choices"]))
                    data[key+"Menus"] = suggestions(c)
                c.select("VideoSessionPicker","video-remap")
                c.click("VideoShotPreviewButton")
                data["remap"] = inspect(c)
                if data["remap"]["warning"]:
                    c.click("ExpandedShotRebindButton")
                data["accepted"] = inspect(c, lambda r: not r["warning"])
                c.click("ExpandedEditorCloseButton")
                c.select("VideoSessionPicker","video-empty")
                c.select("VideoSessionPicker","video-remap")
                data["reopened"] = inspect(c)
                c.select("VideoSessionPicker", "video-history")
                c.set_value("VideoPromptInput", "水彩风格，纸船向右漂，第 2 秒水花溅起，镜头固定，不要推进，仅保留水声，无配乐。")
                c.click("InsertVideoPromptTemplateButton")
                c.click("ConfirmVideoTemplateButton")
                c.click("VideoJobParametersExpander")
                c.set_value("VideoJobDurationSetting", "8")
                c.click("VideoJobParametersExpander")
                data["inserted"] = inspect(c, lambda r: "8 秒" in (r["preview"] or ""))
                c.click("VideoShotPreviewButton")
                c.click("ExpandedShotDetailButton")
                data["insertedFull"] = inspect(c, lambda r: bool(r["actual"]))
                c.click("ExpandedEditorCloseButton")
                c.select("VideoSessionPicker", "video-mix-template")
                inspect(c, lambda r: any("studio.wav" in s and "音频2" in s for s in r["choices"]))
                c.click("ExpandVideoInputButton")
                c.click("ExpandedInsertTemplateButton")
                c.click("ConfirmVideoTemplateButton")
                if "ExpandedShotDetailButton" in c.req("rects")["bounds"]:
                    c.click("ExpandedEditorCloseButton")
                data["mixedInserted"] = inspect(c, lambda r: "<Audio 2>" in r["assembled"])
                c.select("VideoSessionPicker", "video-history")
                data["templateReopened"] = inspect(c, lambda r: "8 秒" in (r["preview"] or ""))
                if (Path(temp)/"local-chat/data/video-job-runtime.json").is_file():
                    state=run.get(Path(temp)/"local-chat/data/video-job-runtime.json")
                    if state.get("running") or state.get("queue"):
                        raise AssertionError("reviewing the prompt unexpectedly queued a job")
        finally:
            c.stop()
            run.put(out/"observed.json",data)
    failures=[]
    for name in ("pair","switched"):
        for editor, labels in data[name].items():
            if len(labels)!=2 or "begin.png" not in labels[0] or "end.png" not in labels[1]:
                failures.append(f"{editor}: {name} has {labels}")
    if any(data["text"].values()): failures.append("text mode retained media")
    if not all(s in (data["initial"]["preview"] or "") for s in ("纸船向右漂", "固定", "水声")):
        failures.append("shooting requirements not visible before generation")
    if not baseline:
        if "移动镜头" not in (data["contradiction"]["preview"] or "") or not data["reviewConflict"]["warning"]:
            failures.append("fixed + push did not warn")
        if data["sequenced"]["warning"]: failures.append("intentional camera sequence was flagged")
        if not all(x in (data["sequenced"]["expanded"] or "") for x in ("先固定", "随后", "快速推进")):
            failures.append("second camera direction was cut off")
        if not all(x in (data["styleAction"]["expanded"] or "") for x in ("水彩", "纸船向右漂", "固定机位", "仅保留水声", "无配乐")):
            failures.append("style, action, camera and sound were not all shown")
        for key in ("silent","external"):
            if not any("studio.wav" in s and "音频1" in s for s in data[key]["choices"]):
                failures.append(f"{key}: external audio must start at 1")
            for editor,labels in data[key+"Menus"].items():
                if not any("studio.wav" in s and "<Audio 1>" in s for s in labels) or any("<Audio 2>" in s for s in labels):
                    failures.append(f"{editor}: {key} remapped the independent audio")
        if not all(x in (data["remap"]["warning"] or "") for x in ("previous", "selected")):
            failures.append("different files with the same name were indistinguishable")
        if data["accepted"]["warning"] or "请核对" in (data["reopened"]["preview"] or ""):
            failures.append("confirmed binding was not remembered")
        if "推进" not in data["push"]["preview"]: failures.append("positive camera direction was omitted in summary")
        slots = data["slots"]
        if len(slots) != 5: failures.append("some media slot controls are unavailable")
        elif (slots["ClearFirstFrameButton"]["x"]+slots["ClearFirstFrameButton"]["w"] > slots["LastFramePathText"]["x"] or
              slots["ClearLastFrameButton"]["x"]+slots["ClearLastFrameButton"]["w"] > slots["VideoComposerSurface"]["x"]+slots["VideoComposerSurface"]["w"]):
            failures.append("long media names push past the neighboring slot or composer")
        if not data["closed"]["preview"] or "轻微水声" not in data["closed"]["preview"]: failures.append("edited preview was stale")
        if data["details"]["actual"] != data["closed"]["assembled"]: failures.append("preview disagrees with committed text")
        if "轻微水声" not in (data["edited"]["expanded"] or ""): failures.append("expanded preview did not respond")
        if "没有对应素材" not in (data["invalid"]["preview"] or ""): failures.append("dangling audio was not flagged")
        submitted = data["insertedFull"]["actual"] or ""
        if submitted != data["inserted"]["assembled"] or submitted.strip() != data["templateReopened"]["assembled"].strip():
            failures.append("inserted template preview changed on commit or reopen")
        if not all(s in submitted for s in ("0.00-second mark", "8.00-second mark", "第 2 秒水花溅起",
                                            "overall_soundscape: 仅保留水声", "non_diegetic_music: N/A")):
            failures.append("inserted template lost timing, action or sound")
        if any(s in submitted for s in ("live-action", "fabric movement", "The person then", "The camera pushes")):
            failures.append("inserted template introduced an incompatible default")
        mixed = data["mixedInserted"]["assembled"]
        if not all(s in mixed for s in ("<Picture 1>", "<Video 1>", "<Audio 2>")) or "<Audio 1>" in mixed:
            failures.append("expanded template misidentified the external audio")
    for editor,labels in data["mixedMenus"].items():
        if not any("studio.wav" in x and "<Audio 2>" in x for x in labels): failures.append(f"{editor}: wrong external tag")
    if not any("studio.wav" in s and "音频2" in s for s in data["mixed"]["choices"]): failures.append("wrong template audio")
    data["failures"]=failures
    run.put(out/"observed.json",data)
    if failures: raise AssertionError(" | ".join(failures))
    print("PASS", out)


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    for name in ("exe","comfy","first","last","clip","out"):parser.add_argument("--"+name, type=Path, required=True)
    parser.add_argument("--baseline",action="store_true")
    parser.add_argument("--compact",action="store_true")
    parser.add_argument("--theme",default="pine")
    verify(**vars(parser.parse_args()))
