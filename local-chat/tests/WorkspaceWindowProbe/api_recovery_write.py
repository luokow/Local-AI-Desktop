"""Exercise paid replies that miss the table write. Keep the same job across closes."""
from api_recovery_checks import active, read
from api_recovery_desktop import (click_entry, contains, dialog, popup, pressed, proof, seen, select, until, wait_dialog)
from api_recovery_hanhua import HAND, LOCK, ORIGINAL, PRESERVE, RELEASE, SESSION, hashes, key
from api_recovery_receiver import SOURCES, TARGETS, require
from api_recovery_review import approve, owner


def task(p, c, count, *labels):
    # A successful job moves from attention to searchable history.
    pressed(c, "SearchDockButton" if count == 10 else "TasksDockButton")
    until(lambda: seen(c, "ActivityDrawerSearch", True))
    try:
        node = "ActivityItem_hanhua_" + SESSION
        until(lambda: seen(c, node, True))
        text = c.info(node)["accessibleName"]
        p.mark("task-counts", attempts=count, label=text)
        for item in (str(count) + "/10", f"收到 {count}", f"已落盘 {count-1}", "曾有 0 次结果未知", *labels):
            require(item in text, "translation.drawer-hold-" + item)
        require(not any(v in text for v in (RELEASE, HAND, TARGETS[120])), "translation.drawer-leak")
    finally:
        pressed(c, "ActivityDrawerClose")
        until(lambda: not seen(c, "ActivityDrawerClose", True))


def records(p, n, identity):
    p.peer.clean()
    attempts = p.peer.records("translation")
    require(len(attempts) == n, "locked.count")
    for i, row in enumerate(attempts, 1):
        expected = dict(job_id=identity[0], session_id=identity[1], scope_id=identity[2], limit=10,
                        sent=i, received=i-1, saved=i-1-int(i>7), unknown=1)
        require(row["owner"] == expected and row["reply"] == "translated", "locked.owner-or-outcome")
    ledger, position = p.game.files()
    data = read(ledger)
    require(tuple(data[k] for k in ("sent", "received", "saved", "unknown")) == (n, n, n-1, 0),
            "locked.ledger")
    require(hashes(p.game.source / "data") == p.game.source_bytes, "locked.source-written")
    return read(position)


def open_review(p, c, detail):
    popup(c, "HanhuaComposerMoreButton" if seen(c, "HanhuaComposerMoreButton") else "HanhuaMoreButton",
          "HanhuaApiReconcileItem")
    wait_dialog(c, "HanhuaApiReconcileDialog", detail, "本批原连接")
    select(c, "HanhuaApiReviewList", key(PRESERVE))
    require(not c.req("dialog-primary-enabled")["enabled"], "locked.release-enabled")


def state(p, status):
    p.peer.clean()
    return (active(p.data, "hanhua").get("ResultStatus") == status
            and read(p.data / "hanhua-jobs.json")["jobs"][0]["status"] == status)


def locked_reply(p, *, hold_receipt=False):
    with p.window("hanhua") as c:
        p.peer.lock_table = p.game.table
        p.connect(c, "hanhua")
        approve(p, c, "initial")
        until(lambda: state(p, "failed") and p.peer.held_table is not None, 45)
        p.peer.set_phase("idle")
        p.peer.held_table.close()
        identity = owner(p)
        records(p, 7, identity)
        ledger, _ = p.game.files()
        blob, stamp = ledger.with_suffix(".pending"), ledger.with_suffix(".review")
        secret = blob.read_bytes()
        require(all(value.encode() not in secret for value in (TARGETS[120], RELEASE)), "locked.plaintext")
        require(not list(p.game.pack.rglob("*.pending")), "locked.in-pack")
        initial = p.game.snapshot()
        p.mark("blocked-write", received=7, saved=6, protectedCopy=True)
        task(p, c, 7, "已收到未保存 1", "待核对")
        open_review(p, c, "已收未存 20 条")
        click_entry(c, "HanhuaApiReplyDiscard")
        wait_dialog(c, "HanhuaApiReplyConfirm", "无法再取回")
        dialog(c, "cancel")
        wait_dialog(c, "HanhuaApiReconcileDialog", "已收未存 20 条")
        click_entry(c, "HanhuaApiReplyPreview")
        wait_dialog(c, "HanhuaApiReplyConfirm", "核对 20 条译文", RELEASE, TARGETS[120], TARGETS[139])
        proof(c, p.out, "valid-preview")
        dialog(c, "cancel")
        wait_dialog(c, "HanhuaApiReconcileDialog", "已收未存 20 条")
        dialog(c, "cancel")
        require(initial == p.game.snapshot() and secret == blob.read_bytes() and not stamp.exists(), "locked.cancel")
    p.game.edit_while_closed(p.exe.parent / "Resources/hanhua/tools")
    with p.window("hanhua") as c:
        require(owner(p) == identity, "locked.reopen")
        open_review(p, c, "已收未存 20 条")
        proof(c, p.out, "edit-kept")
        click_entry(c, "HanhuaApiReplyPreview")
        wait_dialog(c, "HanhuaApiReplyConfirm", "核对 19 条译文", RELEASE, TARGETS[120], TARGETS[139])
        require(not contains(c, TARGETS[121]), "locked.preview-overwrites")
        require(dialog(c)["label"] == "保存译文", "locked.confirm")
        until(lambda: contains(c, "已保存 19 条译文。未重发。"), 12)
        require(not blob.exists() and len(records(p, 7, identity).get("decisions", [])) == 19, "locked.partial-proof")
        require(read(p.game.table)[PRESERVE] == HAND and not stamp.exists(), "locked.edit-lost-or-slot-released")
        p.mark("saved-19", received=7, recovered=19, pending=1, deletedProtectedCopy=True)
        pressed(c, "HanhuaComposerStartButton")
        if seen(c, "HanhuaDuplicateContinueButton"):
            pressed(c, "HanhuaDuplicateContinueButton")
        until(lambda: contains(c, "未确认的请求或未保存的回执"), 12)
        require(not seen(c, "HanhuaApiSend", True) and len(p.peer.records()) == 7, "locked.partial-resume")
        open_review(p, c, "已收未存 1 条")
        require(dialog(c, "secondary")["label"] == "保留人工译文", "locked.keep")
        wait_dialog(c, "HanhuaApiReconcileConfirm", PRESERVE, HAND)
        dialog(c)
        until(stamp.exists, 12)
        c.shot(p.out / "saved-20.png")
        require(read(stamp)["manual_items"] == 20 and initial["ledger"] == p.game.snapshot()["ledger"],
                "locked.false-count")
        task(p, c, 7, "另已核对保存 20 条", "已核对")
        p.mark("confirmed-20", oldCountsUnchanged=True, keptEditedLine=True)
    revised = "第122组按新称呼改好了。"
    old_stamp = read(stamp)
    p.game.edit_while_closed(p.exe.parent / "Resources/hanhua/tools", revised)
    with p.window("hanhua") as c:
        require(owner(p) == identity, "locked.reopen-after-review")
        task(p, c, 7, "另已核对保存 20 条")
        pressed(c, "HanhuaComposerStartButton")
        if seen(c, "HanhuaDuplicateContinueButton"):
            pressed(c, "HanhuaDuplicateContinueButton")
        until(lambda: contains(c, "未确认的请求或未保存的回执"), 12)
        require(not seen(c, "HanhuaApiSend", True) and len(p.peer.records()) == 7, "locked.changed-resume")
        open_review(p, c, "有 1 条已保存的译文需要重新核对")
        require(dialog(c, "secondary")["label"] == "确认现有译文", "locked.recheck")
        wait_dialog(c, "HanhuaApiReconcileConfirm", PRESERVE, revised)
        proof(c, p.out, "recheck-edit")
        if hold_receipt:
            # Simulate another Windows reader holding the derived receipt.
            # The translation and its new decision must remain durable.
            with stamp.open("rb"):
                dialog(c)
                until(lambda: contains(c, "无法读写核对文件"), 12)
                require(read(stamp) == old_stamp, "locked.receipt-overwritten")
            require(any(d.get("rechecked_utc") for d in records(p, 7, identity)["decisions"]),
                    "locked.missing-persisted-edit")
            p.mark("receipt-busy", attempts=7, positionConfirmed=True)
        else:
            dialog(c)
            until(lambda: contains(c, "已记录本次核对"), 12)
            require(read(stamp)["proof"] != old_stamp["proof"], "locked.stale-proof")
        require(read(stamp)["manual_items"] == 20 and len(records(p, 7, identity)["decisions"]) == 20,
                "locked.recheck-counts")
        p.mark("rechecked-edit", attempts=7, changedEntries=1, confirmedEntries=20)
        approve(p, c, "resume")
        until(lambda: state(p, "succeeded"), 45)
        p.peer.set_phase("idle")
        require(read(stamp)["proof"] != old_stamp["proof"], "locked.stale-receipt")
        journal = records(p, 10, identity)
        require(set(journal["items"].values()) == {"saved"}, "locked.pending")
        table = read(p.game.table)
        expected = dict(zip(SOURCES, TARGETS))
        expected[PRESERVE] = revised
        require(all(table[k] == v for k, v in {**ORIGINAL, **expected}.items()), "locked.table")
        require({LOCK, PRESERVE} == set(read(p.game.review)["global_locks"]), "locked.machine-locked")
        require(not blob.exists() and len(journal["decisions"]) == 20, "locked.cleanup")
        p.mark("resumed", received=10, saved=9, confirmedEntries=20, automatic=180,
               retryCalls=0, uniqueInputs=len(expected), recordsUnchanged=True)
        task(p, c, 10, "另已核对保存 20 条")
