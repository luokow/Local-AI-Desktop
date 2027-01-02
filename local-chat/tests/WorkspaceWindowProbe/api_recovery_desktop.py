"""Drive existing isolated WinUI probe controls. Imported by the opt-in desktop command only."""
from __future__ import annotations

from contextlib import contextmanager
from pathlib import Path
import shutil
import sys
import time

from api_recovery_checks import (active, check_clip, check_deadline, check_images, check_no_leaks,
                                 check_pending, guid, read, status_counts)
from api_recovery_receiver import IMAGE, IMAGE_PROMPT, MODELS, VIDEO, VIDEO_PROMPT, now, put, require
from image_generation import pressed, run, until
from workspace_actions import press_summary
from workspace_api_flow import dialog, opened, proof


def value(c, control):
    return c.req("value", control)["value"]


def contains(c, text):
    return c.req("contains", text)["contains"]


def seen(c, control, popup=False):
    view = c.req("interactive-rects" if popup else "rects")
    r = view["bounds"].get(control)
    return bool(r and min(r["w"], r["h"]) > 0)


def click_entry(c, control):
    until(lambda: seen(c, control, True))
    require(c.info(control)["enabled"], control + ".disabled")
    c.click(control)


def popup(c, button, item):
    pressed(c, button)
    click_entry(c, item)


def select(c, control, identity):
    until(lambda: seen(c, control, True))
    c.select(control, identity)
    until(lambda: c.req("selected", control)["id"] == identity)


def wait_dialog(c, name, *details):
    until(lambda: c.req("dialog-surface", "count")["count"] == 1)
    until(lambda: seen(c, name, True))
    for needle in details:
        require(contains(c, needle), name + ".details")


def stable(c, peer, before):
    # Wait for dialog dismissal and dispatch, then require the entire journal to be unchanged.
    until(lambda: c.req("dialog-surface", "count")["count"] == 0)
    time.sleep(.35)
    c.ensure_running()
    peer.clean()
    require(peer.records() == before, "unapproved-traffic")


class Probe:
    def __init__(self, exe, hook, folder, peer):
        self.exe, self.out, self.peer = exe, folder, peer
        self.root = folder / "root"
        self.data = self.root / "local-chat/data"
        self.case = peer.case
        self.receipt = dict(case=peer.case, mode="private desktop", windows=[], steps=[])
        self.scopes = {}
        self.game = None
        self.portable_video = False
        self.two_speakers = False
        self.rpg_input = "game"
        run.HOOK = hook

    def mark(self, step, **facts):
        self.receipt["steps"].append(dict(step=step, utc=now(), calls=self.peer.counts(), **facts))
        put(self.out / "steps.json", self.receipt)
        print(self.case, step, flush=True)

    def prepare(self, root, packaged):
        require(root == self.root, "root.changed")
        data = self.data
        put(data / "reading-layout.json", dict(NavigationDock="top", InterfaceMotion=False))
        (data / "ui-language.txt").write_text("zh-CN", encoding="utf-8")
        settings = read(data / "settings.json")
        settings.update(startup_model="none", startup_page="chat", use_memos=False, save_chat_logs=False,
                        hanhua_pack_root=str(root / "pack"), hanhua_python_exe=sys.executable)
        if self.two_speakers:
            settings["hanhua_use_bundled_editors"] = True
        put(data / "settings.json", settings)
        book = read(data / "hanhua-sessions.json")
        seed = book["sessions"][0]
        # A stable valid ID is required for the managed API journal. Discard unrelated path fixtures.
        seed.update(id="b" * 12, title="合成译稿", sourcePath="")
        if self.case.startswith("hanhua"):
            from api_recovery_hanhua import Game, TOOLS
            self.game = Game(root, self.rpg_input)
            self.game.seed()
            if self.two_speakers:
                from api_recovery_speakers import add_speakers
                add_speakers(self.game)
            seed.update(sourcePath=str(self.game.selected))
            if not packaged:
                folder = root / "pack/tools"
                folder.mkdir()
                for script in TOOLS.glob("*.py"):
                    shutil.copyfile(script, folder / script.name)
        put(data / "hanhua-sessions.json", dict(version=1, active_id=seed["id"], sessions=[seed], queue=[]))
        # Keep both same-title video drafts. A new transfer must preserve the two separate owners.
        self.neighbors = self.video_neighbors()

    def video_neighbors(self):
        rows = read(self.data / "video-sessions.json")["sessions"]
        return {r["id"]: [r.get("draftPrompt"), r.get("apiScopeId"), r.get("lastOutputPath")]
                for r in rows if r["id"] in ("video-history", "video-same-title")}

    @contextmanager
    def window(self, kind):
        fresh = not self.receipt["windows"]
        step = len(self.receipt["windows"]) + 1
        if not fresh:
            require(read(self.data / "settings.json")["startup_model"] == "none", "unexpected.startup-model")
        self.peer.set_phase("idle")
        before = self.peer.records()
        self.mark("open-" + str(step))
        with opened(self.exe, self.root, self.out, fresh, self.prepare) as c:
            state = dict(pid=run.proc.GetProcessId(c.process), desktop=c.dname, opened=now(), normalExit=False)
            self.receipt["windows"].append(state)
            self.mark("ready-" + str(step))
            if not seen(c, {"video": "StartVideoButton", "image": "ImageSubmit",
                            "hanhua": "HanhuaComposerStartButton"}[kind]):
                pressed(c, {"video": "VideoModeItem", "image": "ImageDockButton", "hanhua": "HanhuaModeItem"}[kind])
            stable(c, self.peer, before)
            if not fresh:
                self.scope(kind)
            yield c
            self.mark("normal-close-" + str(step))
        # opened() posts WM_CLOSE, clicks CloseKeepModelButton, waits for code 0, closes desktop.
        state.update(normalExit=True, closed=now())
        self.peer.set_phase("idle")
        self.peer.clean()
        self.mark("exited-" + str(step))

    def scope(self, kind):
        key = "ApiScopeId" if kind == "hanhua" else "apiScopeId"
        scope = active(self.data, kind).get(key)
        require(guid(scope) and self.scopes.get(kind, scope) == scope, kind + ".wrong-scope")
        return scope

    def connect(self, c, kind):
        before = self.peer.records()
        self.mark("connect-" + kind)
        pressed(c, "SettingsButton")
        require(c.req("settings-layout")["selectedTab"] == kind.title() + "SettingsSectionItem", kind + ".settings-tab")
        c.click(kind.title() + "ApiOpen")
        until(lambda: seen(c, "WorkspaceApiAddress", True))
        c.set_value("WorkspaceApiName", "Recovery " + kind)
        address = self.peer.base + ("/api/v1" if kind == "video" else "/v1")
        c.set_value("WorkspaceApiAddress", address)
        key = "B" if kind == "video" else "A"
        require(c.req("fixture-chat-api-key", "WorkspaceApiKey", key) is True, "key.fixture")
        c.set_value("WorkspaceApiModel", MODELS[kind])
        require(value(c, "WorkspaceApiModel") == MODELS[kind] and value(c, "WorkspaceApiAddress") == address,
                kind + ".endpoint")
        require(dialog(c)["label"] == "保存并选用", kind + ".save-selection")
        c.click("CloseSettingsButton")
        until(lambda: not seen(c, "CloseSettingsButton"))
        stable(c, self.peer, before)
        require((self.data / (kind + "-api.bin")).is_file() and not (self.data / "chat-api.bin").exists(),
                kind + ".catalog")
        self.scopes[kind] = self.scope(kind)
        c.shot(self.out / (kind + "-connected.png"))
        self.mark("connected-" + kind, scope=self.scopes[kind], model=MODELS[kind])

    def approve_media(self, c, kind, step, *details, forbidden=None):
        button = "ImageSubmit" if kind == "image" else "StartVideoButton"
        path = IMAGE if kind == "image" else VIDEO
        before = self.peer.records()
        for choice in ("cancel", "primary"):
            self.scope(kind)
            pressed(c, button)
            wait_dialog(c, kind.title() + "ApiSend", MODELS[kind], self.peer.base + path, *details)
            require(not forbidden or not contains(c, forbidden), kind + ".unselected-in-confirmation")
            require(self.peer.records() == before, kind + ".sent-before-consent")
            if choice == "cancel":
                dialog(c, choice)
                stable(c, self.peer, before)
                self.mark(step + "-cancelled")
            else:
                proof(c, self.out, step + "-approval")
                self.peer.set_phase(step)
                require(dialog(c)["label"] == "发送并生成", kind + ".approval")
                self.mark(step + "-approved")

    def batch(self, c):
        self.connect(c, "image")
        c.set_value("ImagePrompt", IMAGE_PROMPT)
        if seen(c, "ImageNext"):
            press_summary(c, "ImageParameters", "ImageNext")
        else:
            press_summary(c, "ImageCompactParameters", "ImageCompactSettings")
        until(lambda: seen(c, "ImageBatchCount", True))
        select(c, "ImageBatchCount", "4")
        dialog(c)
        until(lambda: active(self.data, "image")["draftCount"] == 4)
        self.approve_media(c, "image", "initial", "最多 4 次请求", IMAGE_PROMPT)
        full = self.case == "video"
        def finished():
            self.peer.clean()
            row = active(self.data, "image")
            return row["state"] == ("Completed" if full else "Failed") and row["batchIndex"] == (4 if full else 3)
        until(finished, 40)
        until(lambda: seen(c, "ImageOpen") if full else "未发送" in value(c, "ImageStatus"))
        self.peer.set_phase("idle")
        state = check_images(self.data, self.peer, "full" if full else "broken")
        require(state["scope"] == self.scopes["image"], "image.receipt-wrong-service")
        status = value(c, "ImageStatus")
        c.shot(self.out / "batch.png")
        self.mark("initial-result", history=state, status=status)
        return state, status

    def image(self):
        rejected = self.case.endswith("-rejected")
        with self.window("image") as c:
            before, status = self.batch(c)
        require(check_images(self.data, self.peer, "broken") == before, "image.close-changed")
        with self.window("image") as c:
            third = before["ids"][2]
            require(c.req("selected", "ImageHistory")["id"] == third, "image.wrong-reopen-selection")
            require(check_images(self.data, self.peer, "broken") == before, "image.reopen-changed")
            restored = value(c, "ImageStatus")
            entry = "ActivityItem_image_" + third
            pressed(c, "TasksDockButton")
            until(lambda: seen(c, entry, True))
            label = c.info(entry)["accessibleName"]
            self.mark("image-task", label=label)
            status_counts(label, rejected)
            pressed(c, "ActivityDrawerClose")
            until(lambda: not seen(c, "ActivityDrawerClose", True))
            c.shot(self.out / "image-restored.png")
            self.mark("image-restored", status=restored)
            # Opening a fresh-send dialog on the unknown item must warn, cancellation must be inert.
            journal = self.peer.records()
            pressed(c, "ImageSubmit")
            wait_dialog(c, "ImageApiSend", MODELS["image"], IMAGE_PROMPT)
            warned = contains(c, "上一请求结果未知")
            proof(c, self.out, "third-resubmit-cancel")
            dialog(c, "cancel")
            stable(c, self.peer, journal)
            self.mark("third-cancelled", warnedUnknown=warned)
            require(check_images(self.data, self.peer, "broken") == before, "image.cancel-changed")
            if not rejected:
                status_counts(status)
                status_counts(restored)
                require(warned, "image.missing-unknown-warning")
                self.resume_image(c, before)
        if rejected:
            # Record both displays and a clean shutdown before flagging a product discrepancy.
            status_counts(status, True)
            status_counts(restored, True)
            require(not warned, "ImageApiSend.rejection-labelled-unknown")
            return
        with self.window("image") as c:
            require(check_images(self.data, self.peer, "done", continuation=self.fourth) == self.completed,
                    "image.fourth-not-restored")
            select(c, "ImageHistory", third)
            until(lambda: active(self.data, "image")["id"] == third)
            prior = read(self.data / "image-sessions.json")["sessions"]
            until(lambda: "余下图片已另起续稿" in value(c, "ImageStatus"))
            status = value(c, "ImageStatus")
            require("未发送 1" not in status and "结果未知 1" in status and "已完成记录 2" in status,
                    "image.stale-tail-count")
            self.mark("third-after-continuation", status=status)
            c.shot(self.out / "third-after-continuation.png")
            pressed(c, "ImageActions")
            until(lambda: seen(c, "ImageImportFile", True) and seen(c, "ImagePromptFields", True))
            require(not seen(c, "ImageContinueUnsent", True), "image.spent-tail-still-offered")
            after = read(self.data / "image-sessions.json")["sessions"]
            require({r["id"] for r in prior} == {r["id"] for r in after}, "image.another-draft")
            c.shot(self.out / "image-consumed.png")
            self.mark("continuation-consumed", status=value(c, "ImageStatus"), offered=False)
        check_images(self.data, self.peer, "done", continuation=self.fourth)

    def resume_image(self, c, before):
        journal = self.peer.records()
        popup(c, "ImageActions", "ImageContinueUnsent")
        until(lambda: active(self.data, "image")["state"] == "Draft")
        stable(c, self.peer, journal)
        draft = check_images(self.data, self.peer, "prepared")
        self.fourth = draft["continuation"]
        require(value(c, "ImagePrompt") == IMAGE_PROMPT and draft["files"] == before["files"]
                and draft["originalSha256"] == before["originalSha256"], "image.draft-lost")
        c.shot(self.out / "fourth-draft.png")
        self.mark("unsent-prepared", history=draft)
        self.approve_media(c, "image", "resume", "最多 1 次请求", IMAGE_PROMPT, forbidden="上一请求结果未知")
        until(lambda: active(self.data, "image")["state"] == "Completed" and seen(c, "ImageOpen"), 30)
        self.peer.set_phase("idle")
        self.completed = check_images(self.data, self.peer, "done", continuation=self.fourth)
        require(self.completed["active"] == self.fourth and self.completed["ids"][:3] == before["ids"]
                and self.completed["originalSha256"] == before["originalSha256"]
                and before["files"].items() <= self.completed["files"].items(), "image.results-reassigned")
        c.shot(self.out / "fourth-saved.png")
        self.mark("fourth-saved", history=self.completed)

    def transfer(self, c, history):
        second, third = history["ids"][1:3]
        frame = self.data / "generated-images" / (third + ".png")
        sha = history["files"][third]
        before = self.peer.records()
        prior = {r["id"] for r in read(self.data / "video-sessions.json")["sessions"]}
        key = "ImageSibling_" + third
        until(lambda: seen(c, key) or seen(c, "ImageHistory"))
        if seen(c, key):
            pressed(c, key)
        else:
            select(c, "ImageHistory", third)
        until(lambda: active(self.data, "image")["id"] == third and seen(c, "ImageOpen"))
        require(c.req("selected", "ImageHistory")["id"] == third, "image.wrong-third")
        if seen(c, "ImageCompare"):
            pressed(c, "ImageCompare")
        else:
            popup(c, "ImageActions", "ImageCompactCompare")
        select(c, "ImageCompareChoice", second)
        def comparison_loaded():
            text = value(c, "ImageCompareCaption")
            return seen(c, "ImageComparePreview") and text and "正在核对" not in text and "移走" not in text
        until(comparison_loaded)
        require(c.req("selected", "ImageHistory")["id"] == third, "image.compare-changed-owner")
        c.shot(self.out / "third-with-second.png")
        self.mark("comparison", firstFrame=third, comparison=second, caption=value(c, "ImageCompareCaption"))
        pressed(c, "ImageActions")
        until(lambda: not seen(c, "ImageCompareChoice"))
        if seen(c, "ImageToVideo"):
            pressed(c, "ImageToVideo")
        else:
            popup(c, "ImageActions", "ImageCompactVideo")
        until(lambda: seen(c, "StartVideoButton") and active(self.data, "video")["id"] not in prior, 15)
        stable(c, self.peer, before)
        row = active(self.data, "video")
        owner = row["id"]
        require(Path(row["firstFramePath"]) == frame and row["transferredImages"]["firstFrame"].lower() == sha
                and not row.get("draftPrompt") and not row.get("lastOutputPath") and not row.get("apiPending")
                and not row.get("apiScopeId"), "video.transferred-frame")
        require(len(self.neighbors) == 2 and self.video_neighbors() == self.neighbors, "video.draft-overwrite")
        c.shot(self.out / "third-transferred.png")
        self.mark("third-transferred", owner=owner, firstFrame=frame.name, sha256=sha)
        return owner, frame, sha

    def inspect_video_task(self, c, owner, pending):
        entry = "ActivityItem_video_" + owner
        pressed(c, "TasksDockButton")
        until(lambda: seen(c, "ActivityDrawerSearch", True))
        c.shot(self.out / ("pending-task.png" if pending else "finished-tasks.png"))
        found = seen(c, entry, True)
        name = c.info(entry)["accessibleName"] if found else ""
        pressed(c, "ActivityDrawerClose")
        until(lambda: not seen(c, "ActivityDrawerClose", True))
        self.mark("task-check", pending=pending, found=found, label=name)
        require(found == pending, "video.pending-task-presence")
        if pending:
            require("查询" in name and "失败" not in name, "video.pending-task-action")

    def video(self):
        with self.window("image") as c:
            history, _ = self.batch(c)
            owner, frame, sha = self.transfer(c, history)
            c.set_value("VideoPromptInput", VIDEO_PROMPT)
            self.connect(c, "video")
            scope = self.scopes["video"]
            require(scope != history["scope"] and active(self.data, "video")["id"] == owner
                    and value(c, "VideoPromptInput") == VIDEO_PROMPT, "video.editor-changed-draft")
            self.approve_media(c, "video", "submit", "first_frame  " + frame.name, VIDEO_PROMPT,
                               forbidden=history["ids"][1] + ".png")
            def acquired():
                self.peer.clean()
                return self.peer.records("query") and self.peer.task_id in value(c, "VideoJobStatus")
            until(acquired, 25)
            c.shot(self.out / "original-job.png")
            self.mark("closing-while-running", status=value(c, "VideoJobStatus"),
                      pending=check_pending(self.data, self.peer, owner, scope, frame, sha))
            # Deliberately leave the RUNNING poll active. No cancellation shortcut before WM_CLOSE.
        pending = check_pending(self.data, self.peer, owner, scope, frame, sha)
        self.mark("pending-after-exit", pending=pending)
        with self.window("video") as c:
            require("查询任务" in c.info("StartVideoButton")["accessibleName"], "video.missing-lookup")
            require(c.req("selected", "VideoSessionPicker")["id"] == owner, "video.selection")
            require(check_pending(self.data, self.peer, owner, scope, frame, sha) == pending, "video.changed-on-reopen")
            status = value(c, "VideoJobStatus")
            c.shot(self.out / "query-original.png")
            self.mark("reopened-original", status=status)
            check_deadline(status, pending)
            self.inspect_video_task(c, owner, True)
            self.peer.set_phase("resume")
            pressed(c, "StartVideoButton")
            def restored():
                self.peer.clean()
                require(c.req("dialog-surface", "count")["count"] == 0, "video.resubmit-dialog")
                return active(self.data, "video").get("lastOutputPath")
            until(restored, 30)
            self.peer.set_phase("idle")
            result = check_clip(self.data, self.peer, pending, frame, sha)
            c.shot(self.out / "clip-saved.png")
            self.mark("clip-saved", result=result)
        with self.window("video") as c:
            require(c.req("selected", "VideoSessionPicker")["id"] == owner, "video.wrong-reopen-selection")
            require(check_clip(self.data, self.peer, pending, frame, sha) == result, "video.clip-on-reopen")
            self.inspect_video_task(c, owner, False)
            c.shot(self.out / "clip-reopened.png")
            self.mark("clip-reopened", result=result)
            if self.portable_video:
                import api_recovery_return
                restored_copy = api_recovery_return.package(self, c, result)
        require(check_clip(self.data, self.peer, pending, frame, sha) == result, "video.clip-on-exit")
        if self.portable_video:
            api_recovery_return.reopen(self, restored_copy, result, sha)
        require(self.video_neighbors() == self.neighbors, "video.neighbor-changed")
        final = check_images(self.data, self.peer, "full")
        require(final["files"] == history["files"] and final["originalSha256"] == history["originalSha256"],
                "video.images-changed")

    def execute(self):
        if self.case == "video":
            self.video()
        elif self.case.startswith("image"):
            self.image()
        elif self.two_speakers:
            from api_recovery_speakers import repeated_reply
            repeated_reply(self)
        elif self.case == "hanhua-locked":
            from api_recovery_write import locked_reply
            locked_reply(self)
        else:
            from api_recovery_review import hanhua
            hanhua(self)
        require(all(window["normalExit"] for window in self.receipt["windows"]), "exit.abnormal")
        self.peer.clean()
        check_no_leaks(self.root, self.peer)
        self.mark("verified")
        return self.receipt
