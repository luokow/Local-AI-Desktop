"""Package the actual downloaded video. Start once more from the restored copy, offline."""
from pathlib import Path

from api_recovery_checks import active, check_no_leaks, read
from api_recovery_receiver import digest, now, require
from chat_reference import choose, read as text
from image_generation import pressed, run, until
from search_sources import click_path
from workspace_api_flow import opened


def package(probe, c, result):
    probe.mark("saving-work")
    click_path(c, "StudioAction", "StudioKeep")
    until(lambda: "StudioWorkName" in c.req("interactive-rects")["bounds"])
    c.set_value("StudioWorkName", "纸船过桥")
    c.set_value("StudioItemName", "取回的成片")
    choose(c)
    until(lambda: "StudioEditCard" in c.req("interactive-rects")["bounds"])
    book = read(probe.data / "creative-studio.json")
    work, = [work for work in book["works"] if work["name"] == "纸船过桥"]
    item, = work["items"]
    source = item["versions"][0]["source"]
    require(source["area"] == "Video" and source["session"] == result["owner"], "pack.wrong-source")
    choose(c, "cancel")
    probe.mark("saved-work", work=work["id"])
    click_path(c, "StudioAction", "StudioWorks", "StudioWork" + work["id"], "ArchiveWork")
    details = text(c, "ArchiveDetails", "#" + result["owner"])
    require("#video-same-title" not in details and "#video-history" not in details, "pack.neighbor")
    target = probe.root / "boats.laipack"
    choose(c)
    run.drive_native_file_picker(c, target, saving=True)
    text(c, "ArchiveSavedPath", target.name, seconds=18)
    require(target.is_file(), "pack.file")
    click_path(c, "ArchiveCheckCopy")
    text(c, "ArchiveDetails", "#" + result["owner"])
    dest = probe.root / "returns"
    dest.mkdir()
    choose(c)
    run.drive_native_folder_picker(c, dest)
    restored = Path(text(c, "ArchiveCopyPath", "LocalAI-", seconds=18)).resolve(strict=True)
    require(restored.parent == dest and (restored / "LocalAI-copy.json").is_file(), "pack.location")
    choose(c, "cancel")
    probe.mark("copy-ready", package=digest(target.read_bytes()), owner=result["owner"])
    return restored


def check_copy(probe, root, result, first, original):
    data = root / "local-chat/data"
    book = read(data / "video-sessions.json")
    require([r["id"] for r in book["sessions"]] == [result["owner"]], "pack.scope")
    row = active(data, "video")
    take, = row["versions"]
    request = take["request"]
    require(not row.get("apiScopeId") and not row.get("apiPending") and not take.get("promptId")
            and not request["apiOrigin"].get("scopeId") and request["apiReceipt"] == "API"
            and not request.get("resumeRequested"), "pack.resume-or-identity")
    require(take["id"] == row["selectedVersionId"] == result["version"]
            and request["prompt"] == original["prompt"]
            and request["settings"] == original["settings"], "pack.recipe")
    require(not any(data.glob("*-api.bin")) and not any((data / "api-usage").glob("**/*")), "pack.connection")
    for name in ("creative-studio.json", "video-sessions.json"):
        receipt = (data / name).read_text(encoding="utf-8-sig")
        require(all(v not in receipt for v in (probe.peer.task_id, probe.scopes["video"],
                                               probe.scopes["image"], probe.peer.ticket)), "pack.identity")
    for name, expected in ((row["firstFramePath"], first), (request["media"]["firstFramePath"], first),
                           (row["lastOutputPath"], result["sha256"]), (take["outputPath"], result["sha256"])):
        path = Path(name).resolve(strict=True)
        require(path.is_relative_to(root) and digest(path.read_bytes()) == expected, "pack.asset")
    check_no_leaks(root, probe.peer)
    return row


def reopen(probe, root, result, first):
    original = active(probe.data, "video")["versions"][0]["request"]
    saved = check_copy(probe, root, result, first, original)
    calls = probe.peer.records()
    probe.mark("open-recovered-copy")
    with opened(probe.exe, root, probe.out, False) as c:
        window = dict(pid=run.proc.GetProcessId(c.process), desktop=c.dname, opened=now(), normalExit=False)
        probe.receipt["windows"].append(window)
        if "StartVideoButton" not in c.req("rects")["bounds"]:
            pressed(c, "VideoModeItem")
        until(lambda: c.req("selected", "VideoSessionPicker")["id"] == result["owner"])
        until(lambda: "VideoPreview" in c.req("rects")["bounds"])
        c.shot(probe.out / "video-return.png")
        c.edit_video_draft()
        until(lambda: "StartVideoButton" in c.req("rects")["bounds"])
        require("查询任务" not in c.info("StartVideoButton")["accessibleName"], "pack.lookup")
        require(text(c, "VideoPromptInput", saved["draftPrompt"]) == saved["draftPrompt"], "pack.draft")
    window.update(normalExit=True, closed=now())
    probe.peer.clean()
    row = check_copy(probe, root, result, first, original)
    require(row["draftPrompt"] == saved["draftPrompt"] and probe.peer.records() == calls, "pack.reopened")
    probe.mark("copy-reopened", version=result["version"], video=result["sha256"], frame=first,
               submissions=0, credentialFiles=0)
