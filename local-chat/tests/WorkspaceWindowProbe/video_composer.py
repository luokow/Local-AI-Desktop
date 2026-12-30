"""Check the three composers and their real landing, toolbar and save paths.

Use an isolated executable and synthetic workspaces. Never submit a job.
"""
import argparse
import hashlib
import itertools
from pathlib import Path
import tempfile
import traceback

import run
from footer_actions import enter_studio, wait_until
from operations import wait_for_workspace
from window_layout import normal_close


MORE = "VideoComposerMoreButton"
TEMPLATE = "InsertVideoPromptTemplateButton"
HEADER_TEMPLATE = "StudioInsertTemplate"
WORKFLOW = "VideoWorkflowsButton"
MODE = "VideoConditioningMode"
PARAMETERS = "VideoJobParametersExpander"
WORKBENCH = {"video": ("VideoLayoutRoot", "VideoPreviewSurface", 420),
             "hanhua": ("HanhuaLayoutRoot", "HanhuaPrimarySurface", 440)}
SEGMENTS = ("HanhuaGameSegment", "HanhuaImageSegment", "HanhuaLocalSegment", "HanhuaCloudSegment")


def check_commands(bounds, keys, container, errors, minimum=0):
    visible = {k: bounds[k] for k in keys if k in bounds}
    for k, rect in visible.items():
        if not run.geometry.contains(container, rect) or min(rect["w"], rect["h"]) < minimum:
            errors.append(f"{k} is clipped or too small")
    for a, b in itertools.combinations(visible, 2):
        if run.geometry.intersects(visible[a], visible[b]):
            errors.append(f"{a} overlaps {b}")
    return visible


def check_panel(mode, bounds, popup, errors):
    """Validate a captured workbench. A welcome page is never a substitute."""
    _, _, _, card, footer, action = run.MODES[mode]
    content, _ = run.COMPOSER_INNER[mode]
    required = {card, content, action}
    if mode in WORKBENCH:
        required.update(WORKBENCH[mode][:2])
    missing = sorted(required - bounds.keys())
    if missing:
        raise AssertionError(f"{mode} editor missing after entry: {missing}")

    surface = bounds[card]
    panel = dict(composer=surface, footer=bounds.get(footer) or bounds.get("WorkspaceModelFooter"),
                 workspace=bounds.get("WorkspaceLayoutHost"), stage=bounds.get("ChatEmptyState"),
                 inner={"content": bounds[content], "action": bounds[action],
                        **run.composer_tools(mode, bounds)})
    if panel["footer"] and run.geometry.bottom(surface) > panel["footer"]["y"] + 1:
        errors.append(f"{mode} footer overlaps composer")
    if mode in WORKBENCH:
        root, stage_id, min_height = WORKBENCH[mode]
        layout = panel["layout"] = bounds[root]
        stage = panel["stage"] = bounds[stage_id]
        split = panel["split"] = layout["w"] >= 860 and layout["h"] >= min_height
        if split:
            overlap = min(run.geometry.bottom(stage), run.geometry.bottom(surface)) - max(stage["y"], surface["y"])
            if run.geometry.right(stage) > surface["x"] + 2 or overlap < 48:
                errors.append(f"{mode} wide workbench lost its left canvas / right settings split")
        elif run.geometry.bottom(stage) > surface["y"] + 2:
            errors.append(f"{mode} stacked workspace overlaps or obscures its editor")

    if mode == "chat":
        keys = (*run.COMPOSER_TOOL_ITEMS[mode], "ChatInstructionButton", "MoreActionsButton", action)
        panel["visible"] = check_commands(bounds, keys, surface, errors)
        if len(panel["visible"]) < 4:
            errors.append("chat tool row lost a command")
    elif mode == "hanhua":
        compact = ("HanhuaKind", "HanhuaEngine")
        helpers = ("HanhuaGlossaryQuickButton", "HanhuaComposerMoreButton", "HanhuaComposerInfoButton")
        keys = (*SEGMENTS, *compact, *helpers, action)
        panel["visible"] = check_commands(bounds, keys, surface, errors)
        if not (set(SEGMENTS) <= bounds.keys() or set(compact) <= bounds.keys()):
            errors.append("translation type or engine is not available")
        if not (set(helpers) & bounds.keys()):
            errors.append("translation settings lost their quick actions")
    else:
        if bounds[content]["w"] < 160 or bounds[content]["h"] < 40:
            errors.append("the default video editor lost usable space")
        header = bounds.get("VideoStudioHeader")
        header_keys = ("VideoStudioTextMode", "VideoStudioImageMode", HEADER_TEMPLATE, "StudioExpandPrompt")
        keys = (*header_keys, MODE, PARAMETERS, TEMPLATE, "ExpandVideoInputButton", MORE, WORKFLOW, action)
        visible = panel["visible"] = check_commands(bounds, keys, surface, errors, 22)
        for key in (PARAMETERS, MORE):
            if key not in visible:
                errors.append(f"missing {key}")
        for key, rect in visible.items():
            if key == action:
                continue
            owner = header if header and key in (*header_keys, MORE) else panel["inner"]["tools"]
            if not owner or not run.geometry.contains(owner, rect):
                errors.append(f"{key} is outside its toolbar")
        if not header and MORE in visible:
            for key in (TEMPLATE, "ExpandVideoInputButton"):
                if key in visible and visible[key]["x"] > visible[MORE]["x"]:
                    errors.append(f"{key} moved past More after a resize")
        if header and not set(header_keys) <= visible.keys():
            errors.append("video studio header lost a direct command")
        if not header and panel["split"]:
            errors.append("wide video workbench lost its header")
        menu = popup.get("VideoOverflowActions")
        if not menu:
            errors.append("video tools did not open")
        panel["overflow"] = check_commands(popup, (MODE, WORKFLOW, TEMPLATE, "ExpandVideoInputButton"),
                                            menu or {}, errors, 22) if menu else {}
        # A command can move from the card into the menu. It must be operable
        # in exactly one place, including the alternate studio-header controls.
        for equivalents in ((MODE,), (WORKFLOW,), (TEMPLATE, HEADER_TEMPLATE),
                            ("ExpandVideoInputButton", "StudioExpandPrompt")):
            count = sum(key in group for key in equivalents for group in (visible, panel["overflow"]))
            if count != 1:
                errors.append(f"expected one route for {equivalents}, observed {count}")
    return panel


def menu_items(client):
    before = client.req("rects")["bounds"]
    client.click(MORE)
    wait_until(client, lambda: WORKFLOW in client.req("interactive-rects")["bounds"])
    return {k: box for k, box in client.req("interactive-rects")["bounds"].items() if k not in before}


def dismiss_menu(client):
    client.window_key(27)
    wait_until(client, lambda: WORKFLOW not in client.req("interactive-rects")["bounds"])


def snapshot(client, out, name, errors, *, capture=False, english=False):
    result = {}
    for mode, (item, _, __, card, footer, action) in run.MODES.items():
        client.click(item)
        before = client.req("rects")["bounds"]
        landing = {"video": "BeginVideoStudio", "hanhua": "BeginHanhuaStudio"}.get(mode)
        if landing in before:
            if name not in ("ordinary", "306"):
                raise AssertionError(f"{mode} returned to its welcome page after entry")
            enter_studio(run, client, mode)
        wait_until(client, lambda: card in client.req("rects")["bounds"])
        bounds = client.req("rects")["bounds"]
        popup = {}
        if name == "narrow":
            client.shot(out / f"compact-{mode}.png")
        if mode == "video":
            if capture:
                client.shot(out / f"{name}.png")
            if not client.info(action).get("label"):
                errors.append("primary action missing its accessible name")
            popup = menu_items(client)
            dismiss_menu(client)
        panel = result[mode] = check_panel(mode, bounds, popup, errors)
        panel["entry"] = landing if landing in before else "editor"
        if mode in WORKBENCH and name in ("ordinary", "back", "split"):
            if panel["split"] != (name == "split"):
                errors.append(f"{mode} did not reach the requested {name} layout")
        if mode == "video":
            hits = panel["buttonHits"] = {}
            for key in (PARAMETERS, MORE, TEMPLATE, "ExpandVideoInputButton"):
                if key not in bounds:
                    continue
                box = bounds[key]
                y = box["y"] + box["h"] / 2
                points = (box["x"] + box["w"] / 2, run.geometry.right(box) - 2)
                hits[key] = [client.req("hit-test-point", key, f"{x:.3f},{y:.3f}")["ownsFirst"] for x in points]
                if not all(hits[key]):
                    errors.append(f"{key} cannot be reached at its center or right edge")
    errors.extend(run.geometry.composer_errors(result, common_vertical=True))
    return {"pages": result, "dpi": client.dpi, "errors": errors}


def shot_controls(c, bounds):
    """The preview and detach command must be usable even if the toolbar below fits."""
    keys = ("VideoShotPreviewButton", "AppliedTemplateText", "ClearAppliedTemplateButton")
    errors = []
    boxes = check_commands(bounds, keys, bounds["VideoComposerSurface"], errors)
    assert set(boxes) == set(keys) and not errors, (boxes, errors)
    for key in ("VideoShotLabel", "VideoShotSummary"):
        box = bounds[key]
        assert box["w"] > 0 and run.geometry.contains(boxes[keys[0]], box), (key, box, boxes)
    for key in (keys[0], keys[2]):
        box = boxes[key]
        y = box["y"] + box["h"] / 2
        assert min(box["w"], box["h"]) >= 22
        for x in (box["x"] + 2, box["x"] + box["w"] / 2, run.geometry.right(box) - 2):
            assert c.req("hit-test-point", key, f"{x:.3f},{y:.3f}")["ownsFirst"], (key, x, y)
    return boxes


def actions(c, report, out):
    results = report["actions"] = {}
    c.click("VideoModeItem")
    c.resize(306, 700)
    owner = c.req("selected", "VideoSessionPicker")["id"]
    assert owner
    draft = "日落前，木船慢慢驶过石桥。"

    def bounds():
        return c.req("rects")["bounds"]

    def invoke(control):
        current = bounds()
        if control == TEMPLATE and HEADER_TEMPLATE in current:
            control = HEADER_TEMPLATE
        route = "direct"
        if control not in current:
            assert control in menu_items(c), f"{control} not reachable from creation tools"
            route = "overflow"
        assert c.info(control)["enabled"], f"{control} disabled"
        c.click(control)
        return route

    def editor(expected, focus, escape):
        if "StudioExpandPrompt" in bounds():
            route = invoke("StudioExpandPrompt")
        else:
            route = invoke("ExpandVideoInputButton")
        wait_until(c, lambda: "ExpandedEditorText" in bounds() and
                   WORKFLOW not in c.req("interactive-rects")["bounds"] and
                   c.req("focused")["id"] == "ExpandedEditorText")
        actual = c.req("value", "ExpandedEditorText")["value"]
        results.setdefault("editorText", []).append({"route": route, "actual": actual, "expected": expected})
        # WinUI TextBox exposes paragraph breaks as CR, the assembled prompt uses LF.
        assert actual.replace("\r\n", "\n").replace("\r", "\n") == expected
        assert not c.info("ExpandedEditorText")["readOnly"]
        if escape:
            c.window_key(27)
        else:
            c.click("ExpandedEditorCloseButton")
        wait_until(c, lambda: "ExpandedEditorText" not in bounds() and c.req("focused")["id"] == focus)
        assert c.req("selected", "VideoSessionPicker")["id"] == owner
        return route

    results["plainExpand"] = editor("", "VideoPromptInput", True)
    assert results["plainExpand"] == "overflow"
    c.set_value("VideoPromptInput", draft)
    run.wait_value(c, "VideoPromptInput", draft)
    c.resize(350, 700)
    results["draftExpand"] = editor(draft, "VideoPromptInput", False)
    if not report["english"] and not report["compact"]:
        assert results["draftExpand"] == "direct"
    c.resize(460, 675)

    for size, width, height in (("narrow", 460, 675), ("wide", 960, 740)):
        if size == "wide":
            c.resize(width, height)
        run.wait_value(c, "VideoPromptInput", draft)
        results[size + "Workflow"] = invoke(WORKFLOW)
        assert results[size + "Workflow"] == "overflow"
        wait_until(c, lambda: "WorkflowClose" in bounds() and c.info("WorkflowClose")["enabled"])
        c.click("WorkflowClose")
        run.wait_value(c, "VideoPromptInput", draft)
        results[size + "Template"] = invoke(TEMPLATE)
        assert results[size + "Template"] == ("overflow" if size == "narrow" else "direct")
        wait_until(c, lambda: "ConfirmVideoTemplateButton" in bounds())
        assert c.info("ConfirmVideoTemplateButton")["enabled"]
        if size == "narrow":
            c.shot(out / "template.png")
            invoke(TEMPLATE)
            assert "ConfirmVideoTemplateButton" not in bounds()
            run.wait_value(c, "VideoPromptInput", draft)
            c.click(PARAMETERS)
            wait_until(c, lambda: "VideoJobWidthSetting" in bounds())
            c.click("CloseVideoJobParametersButton")
            wait_until(c, lambda: "VideoJobWidthSetting" not in bounds() and PARAMETERS in bounds())
            results["parameters"] = True
            for mode in ("HanhuaModeItem", "ChatModeItem", "VideoModeItem"):
                c.click(mode)
            run.wait_value(c, "VideoPromptInput", draft)
        else:
            c.click("ConfirmVideoTemplateButton")
            wait_until(c, lambda: "ClearAppliedTemplateButton" in bounds())
            run.wait_value(c, "ExtraActionBox", draft)
            current = active_row(c.dir, owner)
            assert current["draftTemplate"] and current["draftTemplateTitle"] and current["extraAction"] == draft
            assert current.get("assembledOverride") is None
            assembled = c.req("video-plan")["assembled"]
            assert draft in assembled and assembled != draft
            results["appliedTitle"] = current["draftTemplateTitle"]
            c.resize(350, 700)
            current_bounds = bounds()
            results["shotControls"] = shot_controls(c, current_bounds)
            popup = TEMPLATE not in current_bounds and HEADER_TEMPLATE not in current_bounds
            if popup:
                assert TEMPLATE in menu_items(c)
            control = HEADER_TEMPLATE if HEADER_TEMPLATE in current_bounds else TEMPLATE
            label = c.info(control)
            results["templateAction"] = label["label"]
            if report["english"]:
                assert label["label"] == ("Change" if control == HEADER_TEMPLATE else "Change template")
                assert label["accessibleName"] == "Change prompt template"
            else:
                assert label["label"] == "更换模板" and label["accessibleName"] == "更换提示词模板"
            if popup:
                dismiss_menu(c)
            results["templateExpand"] = editor(assembled, "ExtraActionBox", False)
            if not report["english"] and not report["compact"]:
                assert results["templateExpand"] == "direct"
            run.wait_value(c, "ExtraActionBox", draft)
            c.resize(960, 740)
            assert c.req("video-plan")["assembled"] == assembled
            current = active_row(c.dir, owner)
            assert current["draftTemplateTitle"] == results["appliedTitle"] and current["draftTemplate"]
            assert current["extraAction"] == draft and current.get("assembledOverride") is None
            c.resize(306, 700)
            results["smallestShotControls"] = shot_controls(c, bounds())
            c.click("ClearAppliedTemplateButton")
            wait_until(c, lambda: c.req("focused")["id"] == "VideoPromptInput")
            run.wait_value(c, "VideoPromptInput", draft)
            saved(c.dir, {"owner": owner, "draft": draft})
            results.update(draftSurvived=True, templateActivatedAndCleared=True)
    c.resize(460, 675)
    assert WORKFLOW in menu_items(c) and c.info(WORKFLOW)["enabled"]
    c.resize(960, 740)
    # The tools button is reparented when the studio header returns.
    wait_until(c, lambda: WORKFLOW not in c.req("interactive-rects")["bounds"])
    assert HEADER_TEMPLATE in bounds() and WORKFLOW in menu_items(c)
    dismiss_menu(c)
    run.wait_value(c, "VideoPromptInput", draft)
    assert c.req("selected", "VideoSessionPicker")["id"] == owner
    results.update(resizeWhileOpen=True, owner=owner, draft=draft)
    run.put(out / "receipt.json", report)


def active_row(root, owner):
    document = run.get(root / "local-chat/data/video-sessions.json")
    rows = [s for s in document["sessions"] if s["id"] == owner]
    assert document["activeId"] == owner and len(rows) == 1
    assert not rows[0].get("versions") and not rows[0].get("lastOutputPath")
    return rows[0]


def saved(root, actions):
    row = active_row(root, actions["owner"])
    assert row["draftPrompt"] == actions["draft"]
    assert row.get("assembledOverride") is None
    for key in ("draftTemplateTitle", "draftTemplate", "extraAction", "extraIdentity", "extraSound", "extraMusic"):
        assert not row.get(key), f"unexpected saved {key} on a detached draft"


def verify(exe, out, english=False, compact=False, layout_only=False):
    report = {"sha256": hashlib.sha256(exe.read_bytes()).hexdigest(), "english": english,
              "compact": compact, "status": "FAIL", "errors": [], "cases": {}, "normalExits": 0}
    out.mkdir(parents=True, exist_ok=False)
    with tempfile.TemporaryDirectory(prefix="video-toolbar-") as tmp:
        root = Path(tmp)

        def setup(folder):
            if english:
                (folder / "local-chat/data/ui-language.txt").write_text("en-US", encoding="utf-8")

        def launch():
            app = run.Client(exe, root, compact)
            app.extra_env["LOCAL_AI_USER_ROOT"] = str(root / "test-user")
            return app

        c = launch()
        try:
            c.start(setup)
            wait_for_workspace(c)
            sizes = [("ordinary", 960, 740), ("narrow", 460, 675), ("rail", 615, 700),
                     ("mid", 710, 700), ("break", 720, 700), ("roomy", 820, 720),
                     ("back", 960, 740), ("split", 1110, 810)]
            for name, w, h in sizes:
                report["step"] = name
                c.resize(w, h)
                record = snapshot(c, out, name, [], capture=name in ("ordinary", "narrow", "break", "split"),
                                  english=english)
                report["cases"][name] = record
                report["errors"].extend(f"{name}: {e}" for e in record["errors"])
                run.put(out / "receipt.json", report)
            if not layout_only:
                report["step"] = "actions"
                actions(c, report, out)
            normal_close(c)
            report["normalExits"] += 1
            if not layout_only:
                report["step"] = "reopen"
                edits = report["actions"]
                saved(root, edits)
                c = launch()
                c.start(preserve_settings=True)
                wait_for_workspace(c)
                c.click("VideoModeItem")
                # Do not open a blank studio on a failed restore.
                run.wait_value(c, "VideoPromptInput", edits["draft"])
                assert c.req("selected", "VideoSessionPicker")["id"] == edits["owner"]
                normal_close(c)
                report["normalExits"] += 1
                saved(root, edits)
                edits["restored"] = True
            report["step"] = "complete"
            report["status"] = "FAIL" if report["errors"] else "PASS"
        except Exception:
            report["traceback"] = traceback.format_exc()
            raise
        finally:
            if c.process is not None:
                c.stop()
            run.put(out / "receipt.json", report)
    print(report["status"], len(report["errors"]), report["errors"][:6], flush=True)
    return int(report["status"] != "PASS")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--exe", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--english", action="store_true")
    parser.add_argument("--compact", action="store_true")
    parser.add_argument("--layout-only", action="store_true")
    raise SystemExit(verify(**vars(parser.parse_args())))
