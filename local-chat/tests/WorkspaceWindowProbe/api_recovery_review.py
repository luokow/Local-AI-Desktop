"""UI half of the managed Python acceptance run. No direct product state mutations."""
from pathlib import Path

from api_recovery_checks import active, read
from api_recovery_desktop import (contains, dialog, popup, pressed, proof, seen, select, stable,
                                  until, value, wait_dialog)
from api_recovery_hanhua import (DECIDED, EXTRA, HAND, INLINE, LOCK, MANUAL, PARTIAL, PRESERVE, RELEASE,
                                  SESSION, check_delta, key)
from api_recovery_receiver import MODELS, TRANSLATE, require


def owner(p):
    row = active(p.data, "hanhua")
    jobs = read(p.data / "hanhua-jobs.json")["jobs"]
    require(len(jobs) == 1 and row["Id"] == SESSION, "translation.job-count")
    job = jobs[0]
    require(row["JobId"] == job["id"] and row["ResultStatus"] == job["status"] == "failed"
            and not job.get("game_ready") and job["api_scope_id"] == row["ResultApiScopeId"] == p.scopes["hanhua"]
            and Path(row["SourcePath"]) == Path(job["source_path"]) == p.game.selected
            and job["kind"] == "game" and job["api_policy"]["Limit"] == 10, "translation.job-binding")
    return job["id"], row["Id"], job["api_scope_id"]


def approve(p, c, phase, *, cancel_only=False):
    before = p.peer.records()
    first = phase == "initial"
    if not first and p.case == "hanhua-locked":
        # The worker writes the receipt before the panel has re-read remaining rows.
        button = "HanhuaComposerStartButton"
        was_enabled = c.info(button)["enabled"]
        until(lambda: c.info(button)["enabled"], 12)
        require(before == p.peer.records(), "locked.sent-before-ready")
        p.mark("resume-ready", enabledAtReceipt=was_enabled)
    snapshot = None if first else p.game.snapshot()
    for action in (["cancel"] if cancel_only else ["cancel", "primary"]):
        p.scope("hanhua")
        pressed(c, "HanhuaComposerStartButton")
        if not first and seen(c, "HanhuaDuplicateContinueButton"):
            pressed(c, "HanhuaDuplicateContinueButton")
        wait_dialog(c, "HanhuaApiSend", MODELS["hanhua"], p.peer.base + TRANSLATE, "游戏文件留在本机")
        require(value(c, "HanhuaApiRequestLimit") == "10" and seen(c, "HanhuaApiDomain", True)
                and seen(c, "HanhuaApiExamples", True) and contains(c, "请用英文"), "translation.approval-policy")
        if not first and p.case == "hanhua-locked":
            wait_dialog(c, "HanhuaApiSend", "已有请求预留 7/10", "收到 7，已落盘 6", "另已核对保存 20 条", "曾有 0 次结果未知")
        elif not first:
            unknown = int(not p.case.endswith("-rejected"))
            require(contains(c, "已有请求预留 7/10") and contains(c, "收到 6，已落盘 6")
                    and contains(c, f"曾有 {unknown} 次结果未知"), "translation.approval-stale-count")
        require(before == p.peer.records(), "translation.premature-send")
        if action == "cancel":
            proof(c, p.out, phase + "-mt-cancel")
            dialog(c, action)
            stable(c, p.peer, before)
            if first:
                require(not list(p.game.batches.glob("*.json")), "translation.cancel-created-job")
            else:
                require(snapshot == p.game.snapshot(), "translation.cancelled-resume-side-effects")
            p.mark(phase + "-approval-cancelled")
        else:
            c.set_value("HanhuaApiRequestLimit", "10")
            proof(c, p.out, phase + "-mt-approve")
            p.peer.set_phase(phase)
            require(dialog(c)["label"] == "允许本次翻译", "translation.approve")
            p.mark(phase + "-approved")


def inspect_task(p, c, count):
    """Read the existing task center. A stop may leave a paid request even after restart."""
    entry = "ActivityItem_hanhua_" + SESSION
    pressed(c, "TasksDockButton")
    until(lambda: seen(c, "ActivityDrawerSearch", True))
    try:
        until(lambda: seen(c, entry, True))
        text = c.info(entry)["accessibleName"]
        p.mark("task-counts", attempts=count, label=text)
        rejected = int(p.case.endswith("-rejected"))
        for expected in (f"{count}/10", f"已落盘 {count-1}", f"拒绝 {rejected}", f"曾有 {1-rejected} 次结果未知"):
            require(expected in text, "translation.drawer-count-missing-" + expected)
        if not rejected:
            require("待核对" in text, "translation.drawer-missing-review")
        require(all(secret not in text for secret in (LOCK, RELEASE, p.scope("hanhua"))), "translation.drawer-exposed-payload")
    finally:
        pressed(c, "ActivityDrawerClose")
        until(lambda: not seen(c, "ActivityDrawerClose", True))


def stopped(p, c, count):
    def terminal():
        p.peer.clean()
        if len(p.peer.records("translation")) != count:
            return False
        row = active(p.data, "hanhua")
        if row.get("ResultStatus") != "failed":
            return False
        return read(p.data / "hanhua-jobs.json")["jobs"][0]["status"] == "failed"
    until(terminal, 50)
    p.peer.set_phase("idle")
    identity = owner(p)
    result = p.game.check(p.peer, count, *identity)
    job = read(p.data / "hanhua-jobs.json")["jobs"][0]
    message = "\n".join(x for x in (job.get("message"), job.get("error")) if x)
    reason = "访问权限" if p.case.endswith("-rejected") else "回执异常" if count == 7 else "20 条结果待核"
    require(reason in message or contains(c, reason), "translation.wrong-stop")
    status = {control: value(c, control) for control in ("HanhuaJobStatus", "HanhuaStatusDetails") if seen(c, control)}
    c.shot(p.out / f"mt-{count}.png")
    p.mark("stopped-" + str(count), counts=result, ui=status, message=message)
    inspect_task(p, c, count)
    return identity


def review_list(p, c, text, title):
    more = "HanhuaComposerMoreButton" if seen(c, "HanhuaComposerMoreButton") else "HanhuaMoreButton"
    popup(c, more, "HanhuaApiReconcileItem")
    wait_dialog(c, "HanhuaApiReconcileDialog", "重投仍可能重复计费", "本批原连接", MODELS["hanhua"])
    select(c, "HanhuaApiReviewList", key(text))
    require(value(c, "HanhuaApiManualTranslation") == "", "translation.unrequested-edit")
    proof(c, p.out, title + "-list")


def review(p, c, title, text, *, keep=False, blocked=False, cancel=False, existing=HAND):
    journal = p.peer.records()
    before = p.game.snapshot()
    original_job = owner(p)
    review_list(p, c, text, title)
    action = "keep_manual" if keep else "not_accepted"
    if blocked:
        require(not c.req("dialog-primary-enabled")["enabled"], "translation.unsafe-release-enabled")
        proof(c, p.out, title + "-blocked")
        dialog(c, "cancel")
    else:
        choice = dialog(c, "secondary" if keep else "primary")
        require(choice["label"] == ("保留人工译文" if keep else "确认未受理"), "translation.review-choice")
        warning = "不会覆盖原件或锁定" if keep else "原尝试次数不会清零"
        wait_dialog(c, "HanhuaApiReconcileConfirm", text, "Map001.json", warning, "本批原连接", MODELS["hanhua"])
        if keep:
            require(contains(c, existing), "translation.kept-edit-not-shown")
        require(p.game.snapshot() == before and journal == p.peer.records(), "translation.before-confirm")
        proof(c, p.out, title + "-confirmation")
        if cancel:
            dialog(c, "cancel")
        else:
            require(dialog(c)["label"] == "确认", "translation.review-confirm")
            # Poll the UI, not the table being replaced. A Windows reader can
            # prevent os.replace even with FILE_SHARE_DELETE.
            until(lambda: contains(c, "已记录本次核对"), 12)
            require(len(p.game.snapshot()["positions"].get("decisions", [])) ==
                    len(before["positions"].get("decisions", [])) + 1, "translation.missing-decision")
    stable(c, p.peer, journal)
    require(owner(p) == original_job, "translation.review-switched-owner")
    after = p.game.snapshot()
    if cancel or blocked:
        require(after == before, "translation.cancel-or-denial-side-effect")
    else:
        check_delta(before, after, text, action)
    p.mark(title, item=key(text), action=action, blocked=blocked, cancelled=cancel,
           ledgerUnchanged=before["ledger"] == after["ledger"], unchangedWire=True)


def manual_edits(p, c):
    """Cancel and revisit a single line, then save two without sending or publishing the game."""
    before, journal = p.game.snapshot(), p.peer.records()
    review_list(p, c, INLINE[0], "manual-unknown")
    editor, entries = "HanhuaApiManualTranslation", "HanhuaApiReviewList"
    decisions = DECIDED
    for index, text in enumerate(INLINE):
        if index:
            wait_dialog(c, "HanhuaApiReconcileDialog", "重投仍可能重复计费")
            require(c.req("selected", entries)["id"] == key(text) and value(c, editor) == MANUAL[text],
                    "translation.not-next-unresolved")
        else:
            c.set_value(editor, MANUAL[text])
        until(lambda: not c.req("dialog-primary-enabled")["enabled"])
        if not index:
            select(c, entries, key(INLINE[1]))
            require(value(c, editor) == "", "translation.manual-text-crossed-items")
            c.set_value(editor, MANUAL[INLINE[1]])
            select(c, entries, key(text))
            require(value(c, editor) == MANUAL[text], "translation.manual-draft-lost")
            require(dialog(c, "secondary")["label"] == "只保存此条", "translation.manual-label")
            wait_dialog(c, "HanhuaApiReconcileConfirm", text, MANUAL[text], "本批原连接",
                        "事件 1 · 第 1 页", "上句", "下句")
            require(not contains(c, '"owner":'), "translation.raw-location")
            view = c.req("dialog-surface", "review-scroll")
            require(view["tab"] == (view["maximum"] > 0), "translation.manual-review-tab-stop")
            proof(c, p.out, "manual-preview")
            dialog(c, "cancel")
            wait_dialog(c, "HanhuaApiReconcileDialog", "重投仍可能重复计费")
            require(c.req("selected", entries)["id"] == key(text) and value(c, editor) == MANUAL[text] and
                    before == p.game.snapshot() and journal == p.peer.records(), "translation.manual-cancel")
        dialog(c, "secondary")
        wait_dialog(c, "HanhuaApiReconcileConfirm", text, MANUAL[text])
        if not index:
            # Hold only our private fixture across the actual confirmation. The
            # application must return the two drafts without silently retrying.
            with p.game.table.open("rb"):
                require(dialog(c)["label"] == "确认", "translation.manual-hold")
                until(lambda: contains(c, "无法读写核对文件"), 14)
                p.mark("manual-io-rejected", drafts=2, tableBlocked=True)
                require(c.req("dialog-surface", "count")["count"] == 1, "translation.error-lost-drafts")
                wait_dialog(c, "HanhuaApiDraftRecovery", "未能确认保存", *MANUAL.values())
                proof(c, p.out, "manual-held")
                require(before == p.game.snapshot() and journal == p.peer.records(), "translation.held-mutated")
            require(dialog(c)["label"] == "重新核对", "translation.recheck-label")
            wait_dialog(c, "HanhuaApiReconcileDialog", "重投仍可能重复计费")
            require(c.req("selected", entries)["id"] == key(text) and value(c, editor) == MANUAL[text],
                    "translation.recheck-draft-lost")
            require(before == p.game.snapshot() and journal == p.peer.records(), "translation.unrequested-retry")
            select(c, entries, key(INLINE[1]))
            require(value(c, editor) == MANUAL[INLINE[1]], "translation.other-draft-lost")
            select(c, entries, key(text))
            dialog(c, "cancel")
            wait_dialog(c, "HanhuaApiDiscardDrafts", "放弃", *MANUAL.values())
            dialog(c, "cancel")
            wait_dialog(c, "HanhuaApiReconcileDialog", "重投仍可能重复计费")
            require(value(c, editor) == MANUAL[text] and before == p.game.snapshot(), "translation.dismissal-lost")
            p.mark("manual-recovered", unsaved=2, changes=0, retryCalls=0)
            dialog(c, "secondary")
            wait_dialog(c, "HanhuaApiReconcileConfirm", text, MANUAL[text])
        require(dialog(c)["label"] == "确认", "translation.manual-confirm")
        decisions += ((text, "manual"),)
        wait_dialog(c, "HanhuaApiReconcileDialog", "重投仍可能重复计费")
        require(len(p.game.snapshot()["positions"].get("decisions", [])) == len(decisions),
                "translation.manual-decision-count")
        p.game.check(p.peer, 10, *owner(p), edited=True, decisions=decisions)
    wait_dialog(c, "HanhuaApiReconcileDialog", "重投仍可能重复计费")
    require(value(c, editor) == "" and c.req("selected", entries)["id"] not in {key(t) for t in INLINE},
            "translation.repeated-manual-entry")
    proof(c, p.out, "manual-next")
    dialog(c, "cancel")
    stable(c, p.peer, journal)
    p.mark("inline-manual", locked=2, nextEmpty=True, cancelledUnchanged=True, unchangedWire=True)
    return decisions


def partial_manual_save(p, c):
    """Let the locked text commit, but deny the following position replacement."""
    start, journal = p.game.snapshot(), p.peer.records()
    review_list(p, c, EXTRA, "manual-partial")
    c.set_value("HanhuaApiManualTranslation", PARTIAL)
    require(dialog(c, "secondary")["label"] == "核对并保存", "translation.partial-label")
    wait_dialog(c, "HanhuaApiReconcileConfirm", EXTRA, PARTIAL)
    with p.game.files()[1].open("rb"):
        dialog(c)
        wait_dialog(c, "HanhuaApiDraftRecovery", "未能确认保存", "无法读写核对文件", EXTRA, PARTIAL)
        split = p.game.snapshot()
        require(read(p.game.table)[EXTRA] == PARTIAL and EXTRA in read(p.game.review)["global_locks"]
                and split["positions"] == start["positions"] and split["ledger"] == start["ledger"]
                and journal == p.peer.records(), "translation.partial-state")
    require(dialog(c)["label"] == "重新核对", "translation.partial-reload")
    until(lambda: contains(c, "请核对原来的草稿"), 12)
    wait_dialog(c, "HanhuaApiDraftRecovery", "草稿没有填回", EXTRA, PARTIAL)
    proof(c, p.out, "manual-changed")
    require(not seen(c, "HanhuaApiManualTranslation", True) and split == p.game.snapshot()
            and journal == p.peer.records(), "translation.partial-replayed")
    require(dialog(c, "cancel")["label"] == "关闭并放弃草稿", "translation.partial-close")
    until(lambda: c.req("dialog-surface", "count")["count"] == 0)
    review(p, c, "partial-explicit", EXTRA, keep=True, existing=PARTIAL)
    require(journal == p.peer.records(), "translation.partial-retried")
    check_delta(split, p.game.snapshot(), EXTRA, "keep_manual")
    p.mark("manual-already-written", onlyExplicitDecision=True, nextRowUntouched=True, retryCalls=0)


def hanhua(p):
    rejected = p.case.endswith("-rejected")
    with p.window("hanhua") as c:
        p.connect(c, "hanhua")
        approve(p, c, "initial")
        identity = stopped(p, c, 7)
    initial = p.game.check(p.peer, 7, *identity)
    with p.window("hanhua") as c:
        require(owner(p) == identity and initial == p.game.check(p.peer, 7, *identity), "translation.restart")
        inspect_task(p, c, 7)
        approve(p, c, "resume", cancel_only=rejected)
        if rejected:
            before = p.game.snapshot()
            review_list(p, c, RELEASE, "rejection")
            label = "拒绝" if any(contains(c, name + "  Map001.json\n" + RELEASE)
                                   for name in ("拒绝", "已拒绝", "未受理")) else (
                "未发" if contains(c, "未发  Map001.json\n" + RELEASE) else "unverified")
            dialog(c, "cancel")
            require(before == p.game.snapshot(), "translation.rejection-review-mutated")
            p.mark("rejection-list", selected=key(RELEASE), label=label)
        else:
            require(identity == stopped(p, c, 10), "translation.fresh-instead-of-resume")
    if rejected:
        require(initial == p.game.check(p.peer, 7, *identity), "translation.rejected-retry")
        require(label == "拒绝", "HanhuaApiReviewList.rejected-" + label)
        return
    before_edit = p.game.check(p.peer, 10, *identity)
    # Simulate an existing, separately saved manual edit using the real review module while closed.
    # The actual decisions below always go through the running UI, including its second confirmation.
    tools = p.exe.parent / "Resources/hanhua/tools"
    pid = p.game.edit_while_closed(tools if tools.is_dir() else p.game.pack / "tools")
    edited = p.game.check(p.peer, 10, *identity, edited=True)
    require(edited["positionsSha256"] == before_edit["positionsSha256"]
            and edited["ledgerSha256"] == before_edit["ledgerSha256"], "translation.edit-altered-attempts")
    p.mark("seed-closed-manual-edit", writerPid=pid, counts=edited)
    with p.window("hanhua") as c:
        require(owner(p) == identity, "translation.review-owner")
        review(p, c, "locked-entry", LOCK, blocked=True)
        review(p, c, "edited-unknown", PRESERVE, blocked=True)
        review(p, c, "release-cancel", RELEASE, cancel=True)
        popup(c, "WorkspaceModelMenu", "QuickWorkspaceApi_Local")
        until(lambda: not active(p.data, "hanhua").get("ApiScopeId"))
        review(p, c, "release", RELEASE)
        require(not active(p.data, "hanhua").get("ApiScopeId"), "translation.review-changed-draft-engine")
        p.mark("review-original-while-local")
        popup(c, "WorkspaceModelMenu", "QuickWorkspaceApi_0")
        until(lambda: active(p.data, "hanhua").get("ApiScopeId") == identity[2])
        p.game.check(p.peer, 10, *identity, edited=True, decisions=DECIDED[:1])
        review(p, c, "manual-cancel", PRESERVE, keep=True, cancel=True)
        review(p, c, "keep", PRESERVE, keep=True)
        decisions = manual_edits(p, c)
        final = p.game.check(p.peer, 10, *identity, edited=True, decisions=decisions)
        require(final["ledgerSha256"] == before_edit["ledgerSha256"], "translation.review-cleared-ledger")
        c.shot(p.out / "reviewed.png")
        p.mark("reviewed", counts=final)
    with p.window("hanhua") as c:
        require(owner(p) == identity and final == p.game.check(p.peer, 10, *identity, edited=True, decisions=decisions),
                "translation.decisions-on-reopen")
        review_list(p, c, PRESERVE, "kept-reopened")
        dialog(c, "cancel")
        p.mark("reviews-reopened")
        require(final == p.game.check(p.peer, 10, *identity, edited=True, decisions=decisions), "translation.final-state")
        partial_manual_save(p, c)
        decisions += ((EXTRA, "keep_manual"),)
        after_partial = p.game.check(p.peer, 10, *identity, edited=True, decisions=decisions)
    with p.window("hanhua"):
        require(owner(p) == identity and after_partial == p.game.check(
            p.peer, 10, *identity, edited=True, decisions=decisions), "translation.partial-on-reopen")
        p.mark("partial-reopened", decisions=len(decisions), duplicateCalls=0)
