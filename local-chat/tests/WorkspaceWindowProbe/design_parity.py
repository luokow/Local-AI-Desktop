"""Geometry of the approved study at desktop scale, with the revised common start.
Use actual native bounds. Visual review still covers colour, materials, typography
and motion; this module cannot sign off a screenshot by itself.
"""
from __future__ import annotations

CARDS = {"chat": "ChatComposerSurface", "video": "StudioHomeCard", "hanhua": "StudioHomeCard"}
ACTIONS = {"chat": "SendButton", "video": "BeginVideoStudio", "hanhua": "BeginHanhuaStudio"}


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
    if not host or not card:
        return errors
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
    for page in ("video","hanhua"):
        for key in ("ChapterArtwork","ChapterTitle","card"):
            a=frames["chat"]["bounds"].get(CARDS["chat"] if key=="card" else key)
            b=frames[page]["bounds"].get(CARDS[page] if key=="card" else key)
            if (a is None)!=(b is None):
                errors.append(f"{page}: inconsistent {key} visibility")
            if not a or not b: continue
            attrs=("y","h") if key=="ChapterTitle" else ("x","y","w","h")
            if any(abs(a[k]-b[k])>2 for k in attrs):
                errors.append(f"{page}: common {key} moved {a} -> {b}")
    return errors


def work_errors(page,b):
    if page=="hanhua":
        kind=b.get("HanhuaGameSegment")
        directory=b.get("HanhuaPickFolderSurface")
        caption = b.get("HanhuaFolderCaption", directory)
        if not kind or not directory or kind["y"] + kind["h"] > caption["y"] + 1 or caption["y"] > directory["y"] + 1:
            return ["hanhua: the type must precede the source picker"]
    if page=="settings":
        pane=b.get("CurrentAppearancePreview")
        tabs=b.get("AppearanceSettingsSectionItem")
        if not pane or not tabs or tabs["x"]<pane["x"]+pane["w"]-1 or tabs["y"]<pane["y"]-1:
            return ["settings: preview and option tabs do not share left/right layout"]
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
    if page=="video" and "VideoCompositionFrame" in bounds and "VideoPreviewTimeline" in bounds:
        box,track=bounds["VideoCompositionFrame"],bounds["VideoPreviewTimeline"]
        if box["y"]+box["h"]>track["y"]+1 or box["h"] < 42:
            errors.append("video: compact frame is clipped or overlaps the timeline")
    return errors
