"""Exercise the empty three-page composer, toolbar reachability and draft round trip.

On-disk input is synthetic, and no render service or model is started.
"""
import argparse
import hashlib
import itertools
from pathlib import Path
import tempfile
import time
import traceback

import run

EXTRAS = ("InsertVideoPromptTemplateButton", "VideoWorkflowsButton")
PRIMARY = "StartVideoButton"
WORKBENCH_STAGES = {"video": "VideoPreviewSurface", "hanhua": "HanhuaPrimarySurface"}
HANHUA_SETTINGS = ("HanhuaGameSegment", "HanhuaImageSegment", "HanhuaLocalSegment",
                   "HanhuaCloudSegment", "HanhuaGlossaryQuickButton", "HanhuaComposerMoreButton", "HanhuaComposerInfoButton")

def snapshot(client, out, name, errors, *, capture=False, english=False):
    result = {}
    for mode, (item, _, __, card, footer, action) in run.MODES.items():
        client.click(item)
        frame = client.req("rects")
        rects = frame["bounds"]
        content, _ = run.COMPOSER_INNER[mode]
        tool_id = run.COMPOSER_TOOLS[mode]
        panel = result[mode] = {
            "composer": rects[card],
            "footer": rects.get(footer),
            "workspace": rects.get("WorkspaceLayoutHost"),
            "stage": rects.get(WORKBENCH_STAGES.get(mode, "ChatEmptyState")),
            "inner": {"content": rects[content], "action": rects[action],
                      **run.composer_tools(mode, rects)}
        }
        if panel["footer"] and run.geometry.bottom(rects[card]) > panel["footer"]["y"] + 1:
            errors.append(f"{mode} footer overlaps composer")
        if name == 'narrow':
            client.shot(out / f'compact-{mode}.png')
        if mode in ("chat","hanhua"):
            extra = ("ChatInstructionButton","MoreActionsButton") if mode == "chat" else HANHUA_SETTINGS
            keys = (*run.COMPOSER_TOOL_ITEMS[mode], *extra, action) if mode == "chat" else (*extra, action)
            visible = panel["visible"] = {k: rects[k] for k in keys if k in rects}
            if len(visible) < (4 if mode == "chat" else 6):
                errors.append(f"{mode} tool row lost a command")
            for key, rect in visible.items():
                if not run.geometry.contains(rects[card],rect):
                    errors.append(f"{key} extends out of its card")
            for k1, k2 in itertools.combinations(visible, 2):
                if run.geometry.intersects(visible[k1],visible[k2]):
                    errors.append(f"{k1} overlaps {k2}")
        if mode == "video":
            if capture:
                client.shot(out / f"{name}.png")
            keys = (*run.COMPOSER_TOOL_ITEMS[mode], *EXTRAS, action)
            visible = panel["visible"] = {k: rects[k] for k in keys if k in rects}
            for k, r in visible.items():
                if not run.geometry.contains(rects[card], r) or min(r["w"], r["h"]) < 22:
                    errors.append(f"{k} is clipped or too small")
                if k != action and not run.geometry.contains(rects[tool_id], r):
                    errors.append(f"{k} is outside the shared tool row")
            for k1, k2 in itertools.combinations(visible, 2):
                if run.geometry.intersects(visible[k1], visible[k2]):
                    errors.append(f"{k1} overlaps {k2}")
            for k in ("VideoConditioningMode", "VideoJobParametersExpander", action):
                if k not in visible:
                    errors.append(f"missing {k}")
            if not all(k in visible for k in EXTRAS):
                if "VideoComposerMoreButton" not in visible or (name=="ordinary" and not english):
                    errors.append("missing direct or overflow commands")
            if not client.info(action).get("label"):
                errors.append("primary action missing its accessible name")
    errors.extend(run.geometry.composer_errors(result, common_vertical=True))
    for mode in ("video", "hanhua"):
        panel = result[mode]
        workspace, stage, composer = panel["workspace"], panel["stage"], panel["composer"]
        if workspace and workspace["w"] >= 840:
            if not stage:
                errors.append(f"{mode} is missing its left work canvas")
                continue
            overlap = min(run.geometry.bottom(stage), run.geometry.bottom(composer)) - max(stage["y"], composer["y"])
            if stage["x"] + stage["w"] > composer["x"] + 2 or overlap < 48:
                errors.append(f"{mode} wide workbench lost its left canvas / right settings split")
    prompt = result["video"]["inner"]["content"]
    if prompt["w"] < 160 or prompt["h"] < 40:
        errors.append("the default video editor lost usable space")
    return {"pages": result, "dpi": client.dpi, "errors": errors}

def actions(c, report, out):
    results = report["actions"] = {}
    c.click("VideoModeItem")
    c.resize(460,675)
    draft="日落前，木船慢慢驶过石桥。"
    c.set_value("VideoPromptInput",draft)
    time.sleep(.35)
    def bounds():
        return c.req("rects")["bounds"]
    def value():
        return c.req("value","VideoPromptInput")["value"]
    def invoke(key):
        if key in bounds():
            route="direct"
        else:
            assert "VideoComposerMoreButton" in bounds()
            c.click("VideoComposerMoreButton")
            assert c.info(key)["enabled"]
            route="overflow"
        c.click(key)
        return route
    assert value()==draft
    results["narrowWorkflow"]=invoke("VideoWorkflowsButton")
    assert results["narrowWorkflow"]=="overflow" and c.info("WorkflowClose")["enabled"]
    c.click("WorkflowClose")
    assert value()==draft
    results["narrowTemplate"]=invoke("InsertVideoPromptTemplateButton")
    assert results["narrowTemplate"]=="overflow" and c.info("ConfirmVideoTemplateButton")["enabled"]
    c.shot(out/"template.png")
    invoke("InsertVideoPromptTemplateButton")
    assert "ConfirmVideoTemplateButton" not in bounds() and value()==draft
    c.click("VideoJobParametersExpander")
    assert "VideoJobWidthSetting" in bounds()
    c.click("VideoJobParametersExpander")
    assert "VideoJobWidthSetting" not in bounds()
    results["parameters"]=True
    for mode in ("HanhuaModeItem","ChatModeItem","VideoModeItem"):
        c.click(mode)
    assert value()==draft
    c.resize(960,740)
    assert value()==draft
    assert all(key in bounds() for key in EXTRAS)
    results["wideWorkflow"]=invoke("VideoWorkflowsButton")
    assert c.info("WorkflowClose")["enabled"]
    c.click("WorkflowClose")
    results["wideTemplate"]=invoke("InsertVideoPromptTemplateButton")
    assert c.info("ConfirmVideoTemplateButton")["enabled"]
    c.click("ConfirmVideoTemplateButton")
    assert "ClearAppliedTemplateButton" in bounds()
    c.click("ClearAppliedTemplateButton")
    assert "VideoPromptInput" in bounds()
    results.update(draftSurvived=True,templateActivatedAndCleared=True)
    c.resize(460,675)
    c.click("VideoComposerMoreButton")
    assert c.info("VideoWorkflowsButton")["enabled"]
    c.resize(960,740)
    assert all(key in bounds() for key in EXTRAS)
    results["resizeWhileOpen"]=True
    run.put(out/"receipt.json",report)

def verify(exe, out, english=False, compact=False, layout_only=False):
    report = {"sha256": hashlib.sha256(exe.read_bytes()).hexdigest(), "english": english,
              "compact": compact, "status": "FAIL", "errors": [], "cases": {}}
    out.mkdir(parents=True,exist_ok=False)
    with tempfile.TemporaryDirectory(prefix="video-toolbar-", ignore_cleanup_errors=True) as tmp:
        c = run.Client(exe, Path(tmp), compact)
        try:
            def setup(root):
                if english:
                    (root/"local-chat/data/ui-language.txt").write_text("en-US",encoding="utf-8")
            c.start(setup)
            sizes = [("ordinary",960,740), ("narrow",460,675), ("rail",615,700),
                     ("mid",710,700), ("break",720,700), ("roomy",820,720), ("back",960,740)]
            for name, w, h in sizes:
                c.resize(w,h)
                record=snapshot(c,out,name,[],capture=name in ("ordinary","narrow","break"),english=english)
                report["cases"][name]=record
                report["errors"].extend(f"{name}: {e}" for e in record["errors"])
                run.put(out/"receipt.json",report)
            if not layout_only:
                actions(c, report, out)
            report["status"]="FAIL" if report["errors"] else "PASS"
        except Exception:
            report["traceback"]=traceback.format_exc()
            raise
        finally:
            c.stop()
            run.put(out/"receipt.json",report)
    print(report["status"],len(report["errors"]),report["errors"][:6],flush=True)
    return int(report["status"]!="PASS")

if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--exe", type=Path,required=True)
    parser.add_argument("--out", type=Path,required=True)
    parser.add_argument("--english",action="store_true")
    parser.add_argument("--compact",action="store_true")
    parser.add_argument("--layout-only",action="store_true")
    raise SystemExit(verify(**vars(parser.parse_args())))
