"""Geometry of the approved study at desktop scale, with the revised common start.
Use actual native bounds. Visual review still covers colour, materials, typography
and motion; this module cannot sign off a screenshot by itself.
"""
from __future__ import annotations

CARDS = {"chat": "ChatComposerSurface", "video": "StudioHomeCard", "hanhua": "StudioHomeCard", "image": "ImageComposerSurface"}
ACTIONS = {"chat": "SendButton", "video": "BeginVideoStudio", "hanhua": "BeginHanhuaStudio", "image": "ImageSubmit"}


def model_group_errors(page, frame):
    """The label must identify the settings target, not just a nearby summary or menu."""
    from geometry import contains
    b = frame["bounds"]
    name = {"image": "ImageModel", "video": "VideoModelSummaryText"}.get(page, "TextModelSummaryText")
    main, menu = "ComposerModelButton", "WorkspaceModelMenu"
    missing = [key for key in (main, name, menu) if key not in b]
    if missing:
        return [f"{page}: missing model name, settings or switch action: {missing}"]
    button, label, arrow = b[main], b[name], b[menu]
    errors = []
    if label["w"] < 24 or label["h"] < 10 or not contains(button, label):
        errors.append(f"{page}: profile name outside the settings target: {label}, {button}")
    gap = arrow["x"] - button["x"] - button["w"]
    if not -1 <= gap <= 4 or abs(arrow["y"] + arrow["h"]/2 - button["y"] - button["h"]/2) > 2:
        errors.append(f"{page}: menu detached from model settings: {button}, {arrow}")
    for key in main, menu:
        r = b[key]
        if min(r["w"], r["h"]) < 31 or r["x"] < -1 or r["y"] < -1 or (
                r["x"] + r["w"] > frame["width"] + 1 or r["y"] + r["h"] > frame["height"] + 1):
            errors.append(f"{page}: small or clipped {key}: {r}")
    if page == "image":
        values = [b[key] for key in ("ImageNext", "ImageCompactSettings") if key in b]
        if len(values) != 1 or values[0]["w"] < 64 or values[0]["h"] < 10:
            errors.append(f"image: missing or duplicate parameter readout: {values}")
        if "ImageNext" in b and ("ImageParameters" not in b or not contains(b["ImageParameters"], b["ImageNext"])):
            errors.append("image: the inline parameter readout must open the parameter editor")
    return errors


def recent_route_errors(page, bounds):
    if "ResumeRecentChat" in bounds and any(key.startswith("RailHistory_") for key in bounds):
        return [f"{page}: recent items appear in both the rail and the landing page"]
    return []


def action_route_errors(page, bounds, menu):
    """Check commands that lead to the same object and outcome, including open flyouts."""
    visible = set(bounds) | set(menu)
    errors = recent_route_errors(page, bounds)
    def one(action, *keys):
        found = sorted(visible.intersection(keys))
        if len(found) != 1:
            errors.append(f"{page}: expected one {action} route, found {found}")

    if page == "chat":
        one("new chat", "NewSessionButton", "NewChatFromComposer")
        one("clips", "OpenClipsButton", "ClipsFromComposer")
        one("delete chat", "DeleteSessionButton", "DeleteChatFromComposer")
        one("all chats", "SessionPicker", "BrowseRecentChats", "ChatHistoryMenu")
        if "ReferenceHistoryButton" not in visible:
            errors.append("chat: referencing a prior chat must stay separate from opening it")
    elif "StudioHomeCard" in bounds or page == "image":
        one("new session", "NewSessionButton", "StudioHomeNew")
        one("history", "BrowseRecentChats", "StudioHomeHistory")
        if page == "hanhua":
            one("single image", "StarterModule_hanhua-single-image", "StudioSingleImage")
    elif page == "hanhua":
        one("glossary", "HanhuaGlossaryQuickButton", "HanhuaMoreGlossaryItem", "HanhuaComposerGlossaryMenuItem")
        one("guidance", "HanhuaComposerInfoButton", "HanhuaMoreInfoItem", "HanhuaComposerInfoMenuItem")
        if {"HanhuaResultToolsButton", "HanhuaInlineReviewButton", "HanhuaMoreOptionsItem"} & visible:
            errors.append("hanhua: redundant result, review or task option command")
        if {"HanhuaComposerMoreButton", "HanhuaMoreButton"} <= visible:
            errors.append("hanhua: two task menus")
    return errors


def continuation_label_errors(bounds):
    errors = []
    for prefix in ("WorkspaceContinue", "ImageContinue"):
        button, label = (bounds.get(prefix + part) for part in ("Shortcut", "Label"))
        if button and label:
            # An Auto label can extend under the button clip even when the button fits.
            # Both shortcuts use 7 DIP side insets. Allow one DIP for rounding.
            if label["x"] < button["x"] + 6 or label["x"] + label["w"] > button["x"] + button["w"] - 6:
                errors.append(f"{prefix}: continuation action text clipped")
    return errors


def home_errors(frame, page):
    b = frame["bounds"]
    host = b.get("WorkspaceLayoutHost")
    card = b.get(CARDS[page])
    errors = []
    for key in ("WorkspaceLayoutHost", CARDS[page], ACTIONS[page]):
        if key not in b:
            errors.append(f"{page}: missing home {key}")
    for key in ("VideoPreviewSurface", "HanhuaPrimarySurface", "SessionPicker", "VideoSessionPicker",
                "HanhuaSessionPicker", "VideoComposerSurface", "HanhuaComposerSurface", "ChatCommandSurface"):
        if key in b:
            errors.append(f"{page}: working control on new page {key}")
    if page == "image":
        for key in ("WorkspaceModeToolbar", "ImageHistory", "ImageStatus", "ImageOpen", "ImageOriginalHost"):
            if key in b:
                errors.append(f"image: unexpected task control on default home {key}")
    if not host or not card:
        return errors
    if host["w"] >= 1180:
        if abs(card["w"] - 840) > 2:
            errors.append(f"{page}: expected a shared 840-DIP home")
        art, title = b.get("ChapterArtwork"), b.get("ChapterTitle")
        introduction = b.get({"chat": "ChatEmptyState", "image": "ImageIntroduction"}.get(page, "StudioIntroduction"))
        # The title's required clearance must not depend only on the measured
        # illustration: shrinking it by a few pixels used to bypass this check.
        if art and title and title["h"] <= 65 and (art["h"] >= 160 or
                (introduction and introduction["h"] >= 235)):
            gap = card["y"] - title["y"] - title["h"]
            if abs(gap - 44) > 4:
                errors.append(f"{page}: expected 44 DIP between title and card, measured {gap:.1f}")
    strip = b.get("RecentChatStrip")
    first, second = b.get("ResumeRecentChat"), b.get("SecondRecentChat")
    quick, browse = b.get("ImageContinueShortcut"), b.get("BrowseRecentChats")
    errors.extend(continuation_label_errors(b))
    if strip and any(abs(strip[k]-card[k]) > 2 for k in ("x", "w")):
        errors.append(f"{page}: recents diverged from the card")
    if strip and "ImageInspiration" in b:
        errors.append(f"{page}: inspiration competes with recents")
    if second and (not first or first["x"] + first["w"] > second["x"] + 1
                   or any(abs(first[k]-second[k]) > 2 for k in ("y", "w", "h"))):
        errors.append(f"{page}: recent entries must be separate equal columns")
    if quick and (page != "image" or not strip or not first or not browse
                  or quick["x"] < strip["x"] - 1 or quick["y"] < strip["y"] - 1
                  or quick["x"] + quick["w"] > browse["x"] + 1
                  or quick["y"] + quick["h"] > first["y"] + 1):
        errors.append(f"{page}: Continue must fit in its own header space before Browse")
    if host["h"] >= 480 and host["w"] > 500:
        for key in ("ChapterArtwork","ChapterTitle"):
            if key not in b:
                errors.append(f"{page}: missing default {key}")
    def bottom(r): return r["y"] + r["h"]
    center = host["x"] + host["w"]/2
    prior = None
    for label in ("ChapterArtwork","ChapterTitle",CARDS[page]):
        r=b.get(label)
        if not r: continue
        if abs(r["x"] + r["w"]/2 - center) > 4:
            errors.append(f"{page}: off-centre {label}")
        if prior and bottom(prior) > r["y"] + 1:
            errors.append(f"{page}: overlapping {label}")
        if r["x"] < host["x"]-1 or r["x"]+r["w"] > host["x"]+host["w"]+1 or r["y"] < host["y"]-1 or bottom(r)>bottom(host)+1:
            errors.append(f"{page}: clipped {label}")
        prior=r
    action=b.get(ACTIONS[page])
    if action and (action["x"]<card["x"]-1 or action["x"]+action["w"]>card["x"]+card["w"]+1
                   or action["y"]<card["y"]-1 or bottom(action)>bottom(card)+1):
        errors.append(f"{page}: primary action outside card")
    return errors


def compare_homes(frames):
    errors=[]
    for page in ("video","hanhua", "image"):
        if page == "image" and page not in frames:
            continue
        for key in ("ChapterArtwork","ChapterTitle","card"):
            a=frames["chat"]["bounds"].get(CARDS["chat"] if key=="card" else key)
            b=frames[page]["bounds"].get(CARDS[page] if key=="card" else key)
            if (a is None)!=(b is None):
                errors.append(f"{page}: inconsistent {key} visibility")
            if not a or not b: continue
            attrs=("y","h") if key=="ChapterTitle" else ("x","y","w","h")
            if any(abs(a[k]-b[k])>2 for k in attrs):
                errors.append(f"{page}: common {key} moved {a} -> {b}")
    if "image" in frames:
        for chat_key, image_key, fields in (("MessageInput", "ImagePrompt", "xywh"),
                                             ("SendButton", "ImageSubmit", "yh")):
            a = frames["chat"]["bounds"].get(chat_key)
            b = frames["image"]["bounds"].get(image_key)
            if not a or not b or any(abs(a[k]-b[k])>3 for k in fields):
                errors.append(f"image: {image_key} diverges from {chat_key}: {a} -> {b}")
    return errors


def studio_title_errors(left, right, ui_size=14):
    """Check effective XAML text after the user's interface scale has been applied."""
    a, b = left["typography"], right["typography"]
    if any(abs(t["size"] - 18 * ui_size / 14) > .15 or t["weight"] < 600 for t in (a, b)):
        return [f"studio: expected scaled semibold section titles, got {a} and {b}"]
    if a["family"] != b["family"] or abs(left["baseline"] - right["baseline"]) > 3:
        return [f"studio: mismatched title families or baselines {left}, {right}"]
    return []


def disclosure_errors(gallery, more):
    if not gallery or not more:
        return ["settings: missing gallery or closed theme disclosure"]
    if (abs(gallery["x"] + gallery["w"]/2 - more["x"] - more["w"]/2) > 2
            or gallery["y"] + gallery["h"] > more["y"] + 1):
        return ["settings: more themes must be centered below the gallery"]
    return []


def video_header_errors(b):
    label = b.get("StudioDescriptionLabel")
    actions = [b[k] for k in ("StudioInsertTemplate", "StudioExpandPrompt") if k in b]
    if label and any(label["x"] + label["w"] + 3 > a["x"] and
                     label["y"] < a["y"] + a["h"] and a["y"] < label["y"] + label["h"] for a in actions):
        return ["video: the description label collides with its actions"]
    return []


def session_header_errors(page, b, *, local=True, new_in_bar=True, expect_notice=False):
    """Compare session controls and the one visible model block for a workspace."""
    from itertools import combinations
    from geometry import contains, intersects, right
    picker, remove = {
        "chat": ("SessionPicker", "DeleteSessionButton"),
        "video": ("VideoSessionPicker", "VideoSessionMenuButton"),
        "hanhua": ("HanhuaSessionPicker", "DeleteHanhuaSessionButton"),
    }[page]
    model = "VideoModelSummaryText" if page == "video" else "TextModelSummaryText"
    required = [picker, remove]
    if page == "chat":
        required.append("OpenClipsButton")
    if new_in_bar:
        required.append("NewSessionButton")
    bar = b.get("WorkspaceSessionBar")
    if not bar:
        return [f"{page}: missing work header"]
    errors = []
    for key in required:
        if key not in b or min(b[key]["w"], b[key]["h"]) < 1 or not contains(bar, b[key]):
            errors.append(f"{page}: {key} missing or outside header")
    for a, c in combinations([k for k in required if k in b], 2):
        if intersects(b[a], b[c]):
            errors.append(f"{page}: {a} overlaps {c}")

    # Lifecycle detail belongs in the selected-model control's hover/accessible
    # state, not as a permanently visible line or a second power command.
    # Chat keeps the compact model block in the input card while it fits;
    # video and hanhua use the aligned footer.
    model_required = [model]
    group = b.get("WorkspaceModelsHost")
    footer = b.get("WorkspaceModelFooter")
    if not group:
        errors.append(f"{page}: missing model work block")
    else:
        if intersects(bar, group):
            errors.append(f"{page}: model block must not overlap session header")
        owner = footer
        if page == "chat" and not footer:
            owner = b.get("ChatComposerSurface")
        if not owner:
            errors.append(f"{page}: missing model footer")
        else:
            if page == "chat":
                card = b.get("ChatComposerSurface")
                if footer and (not card or any(abs(footer[axis] - card[axis]) > 2 for axis in ("x", "w"))):
                    errors.append("chat: model footer detached from reading column")
            for key in model_required:
                if key not in b or min(b[key]["w"], b[key]["h"]) < 1 or not contains(owner, b[key]):
                    errors.append(f"{page}: {key} missing or outside model work block")
        for key in model_required:
            if key in b and not contains(group, b[key]):
                errors.append(f"{page}: {key} detached from model work block")
        if all(key in b for key in model_required):
            for left, next_item in zip(model_required, model_required[1:]):
                if right(b[left]) > b[next_item]["x"] + 1:
                    errors.append(f"{page}: model name, feedback and action must read left to right")
                # Text and the action have different heights, so compare their
                # center lines instead of their top edges.
                left_center = b[left]["y"] + b[left]["h"] / 2
                right_center = b[next_item]["y"] + b[next_item]["h"] / 2
                if abs(left_center - right_center) > max(b[left]["h"], b[next_item]["h"]) / 2:
                    errors.append(f"{page}: model name, feedback and action are not on one row")
        if "WorkspaceSignal" in b and not contains(group, b["WorkspaceSignal"]):
            errors.append(f"{page}: model indicator detached from model work block")
    for key in ("StartTextModelPageButton", "StartVideoModelPageButton"):
        if key in b:
            errors.append(f"{page}: obsolete independent model power command {key}")
    for key in ("QwenStatusText", "VideoModelStatusText", "QwenStatusBorder", "VideoStatusBorder"):
        if key in b:
            errors.append(f"{page}: model lifecycle status must be hover-only, not a persistent {key}")
    if page == "chat":
        card = b.get("ChatComposerSurface")
        if "ComposerModelName" in b:
            errors.append("chat: duplicate model name in composer")
        if "ChatHomeModelStatus" in b:
            errors.append("chat: duplicate home model status")
        if model in b and "ComposerModelButton" not in b:
            errors.append("chat: model name must remain in the composer model button")
        if all(key in b for key in ("ComposerModelButton", model)) and not contains(b["ComposerModelButton"], b[model]):
            errors.append("chat: model name detached from composer model button")
        if expect_notice and not {"ChatTaskStatusSurface", "ChatWorkspaceStatus"} <= b.keys():
            errors.append("chat: missing active notice")
        for key in ("WorkspaceSessionBar", "ChatTaskStatusSurface", "ChatCommandSurface"):
            if key in b and (not card or any(abs(card[axis]-b[key][axis])>2 for axis in ("x","w"))):
                errors.append(f"chat: {key} detached from reading column")
        for key in ("ChatWorkspaceStatus", "ChatNoticeAction"):
            if key in b and (not card or "ChatTaskStatusSurface" not in b or not contains(b["ChatTaskStatusSurface"], b[key])
                             or abs(b[key]["x"]-card["x"])>2 and key == "ChatWorkspaceStatus"):
                errors.append(f"chat: {key} not aligned to reading column")
    if page in ("video", "hanhua") and model in b and "ComposerModelButton" not in b:
        errors.append(f"{page}: model name must remain in the composer model button")
    if model in b and "ComposerModelButton" in b and not contains(b["ComposerModelButton"], b[model]):
        errors.append(f"{page}: model name detached from composer model button")
    return errors


def work_errors(page,b):
    if page == "video" and (errors := video_header_errors(b)):
        return errors
    if page=="hanhua":
        if "InspectorGlossaryLabel" in b and "HanhuaGlossaryQuickButton" in b:
            return ["hanhua: duplicate glossary heading above the named action"]
        kind=b.get("HanhuaGameSegment")
        directory=b.get("HanhuaPickFolderSurface")
        caption = b.get("HanhuaFolderCaption", directory)
        if not kind or not directory or kind["y"] + kind["h"] > caption["y"] + 1 or caption["y"] > directory["y"] + 1:
            return ["hanhua: the type must precede the source picker"]
        if "SourceSampleRow0" in b:
            for header,row in (("SourceOriginalHeader","SourceSampleRow0"),("SourceTranslationHeader","SourcePendingRow0")):
                if header not in b or row not in b or abs(b[header]["x"]-b[row]["x"])>2 or b[header]["y"]>=b[row]["y"]:
                    return [f"hanhua: {header} detached from sample"]
            if any(key not in b for key in ("SourceLineNumber0","SourceSampleCount","HanhuaSourceNameText")):
                return ["hanhua: missing numbering, count or source name"]
    if page=="chat":
        return session_header_errors(page, b)
    if page in ("video","hanhua") and b.get("WorkspaceLayoutHost",{}).get("w",0)>=1180:
        stage, panel = (("VideoPreviewSurface","VideoComposerSurface") if page=="video"
                        else ("HanhuaPrimarySurface","HanhuaComposerSurface"))
        a,c=b.get(stage),b.get(panel)
        if not a or not c or abs(c["w"]-386)>2 or abs(c["x"]-a["x"]-a["w"]-20)>2:
            return [page+": wide inspector must occupy 386 DIP after a 20-DIP gap"]
    if page=="video" and "StudioArtwork" in b:
        art=b["StudioArtwork"]
        if art["w"]>348 or art["h"]>175:
            return ["video: empty artwork competes with the composition"]
    if page=="settings":
        pane=b.get("CurrentAppearancePreview")
        tabs=b.get("AppearanceSettingsSectionItem")
        options=b.get("AppearanceOptionsPanel")
        if not pane or not tabs or not options or options["x"]<pane["x"]+pane["w"]-1 or abs(pane["y"]-options["y"])>2:
            return ["settings: preview and options must form two columns"]
        if tabs["y"]+tabs["h"]>min(options["y"],pane["y"])+1:
            return ["settings: tabs overlap options or preview"]
        for key in ("AppearancePreviewComposer","AppearancePreviewSend","PreviewQuestion","AppearancePreviewReply"):
            if key not in b or b[key]["x"] < pane["x"]-1 or b[key]["x"]+b[key]["w"] > pane["x"]+pane["w"]+1:
                return [f"settings: missing or detached {key}"]
    return []


def aspect_errors(box,ratio):
    if not box or min(box["h"],box["w"])<50 or abs(box["w"]/box["h"]-ratio)>.035:
        return [f"video: expected composition {ratio:.3f}, observed {box}"]
    return []



def type_errors(size, line, *, role='question', custom=None, compact=False):
    target=15 if compact else 19 if role=='reply' else 17
    target,leading=custom or (target, target * (1.95 if role=='reply' else 1.8))
    if abs(size-target) > .1 or abs(line-leading) > .2:
        return [f"chat: expected {role} {target}/{leading:.1f}, observed {size}/{line}"]
    return []


def short_composer_errors(frame, page):
    bounds = frame["bounds"]
    keys = (["VideoPromptInput", "VideoShotPreviewButton", "StartVideoButton"]
            if page == "video" else ["HanhuaPickFolderSurface", "HanhuaComposerStartButton"])
    errors = []
    for key in keys:
        box = bounds.get(key)
        if not box or box["h"] < 1 or box["y"] + box["h"] > frame["height"] + 1:
            errors.append(f"{page}: short composer missing or clipped {key}")
    for first, second in zip(keys, keys[1:]):
        if first in bounds and second in bounds and bounds[first]["y"] + bounds[first]["h"] > bounds[second]["y"] + 1:
            errors.append(f"{page}: {first} overlaps {second}")
    return errors


def compact_work_errors(frame, page):
    # v3-aftervideo / v3-afterhanhua. Inspect the visible native controls
    # in the working window, separately from the shared empty home.
    bounds=frame["bounds"]
    required={
        "video":("VideoPreviewSurface","VideoComposerSurface","VideoCompositionFrame",
                 "VideoPreviewCaption","VideoPreviewMetric","VideoPreviewTimeline","VideoStudioDuration15","VideoStudioPortrait","StartVideoButton"),
        "hanhua":("HanhuaPrimarySurface","HanhuaComposerSurface","HanhuaGameSegment",
                  "HanhuaLocalSegment","HanhuaGlossaryQuickButton","HanhuaPickFolderSurface")}
    stage, form, *controls = required[page]
    errors=[]
    for key in required[page]:
        r=bounds.get(key)
        if not r or r["w"]<1 or r["h"]<1:
            errors.append(f"{page}: compact workbench missing {key}")
        elif r["x"] < -1 or r["y"] < -1 or r["x"]+r["w"]>frame["width"]+1 or r["y"]+r["h"]>frame["height"]+1:
            errors.append(f"{page}: compact workbench clipped {key}")
    if stage in bounds and form in bounds:
        top, lower=bounds[stage],bounds[form]
        if top["y"]+top["h"]>lower["y"]+1:
            errors.append(f"{page}: compact preview overlaps the settings")
    if page == "video":
        errors.extend(video_header_errors(bounds))
    elif "SourceSampleRow0" in bounds and stage in bounds:
        sample = bounds["SourceSampleRow0"]
        # UIA can report an arranged child below the scroll viewport.
        for parent in (bounds[stage], bounds.get("HanhuaSourceSample", bounds[stage])):
            if sample["y"] < parent["y"] - 1 or sample["y"] + sample["h"] > parent["y"] + parent["h"] + 1:
                errors.append("hanhua: first sample is outside the compact preview")
                break
    if page=="video" and "VideoCompositionFrame" in bounds and "VideoPreviewTimeline" in bounds:
        box,track=bounds["VideoCompositionFrame"],bounds["VideoPreviewTimeline"]
        host = bounds.get("VideoStudioCompositionHost")
        if host and (box["y"] < host["y"]-1 or box["y"]+box["h"] > host["y"]+host["h"]+1
                     or box["x"] < host["x"]-1 or box["x"]+box["w"] > host["x"]+host["w"]+1):
            errors.append("video: composition extends outside the compact canvas")
        if box["y"]+box["h"]>track["y"]+1 or box["h"] < 42:
            errors.append("video: compact frame is clipped or overlaps the timeline")
    return errors
