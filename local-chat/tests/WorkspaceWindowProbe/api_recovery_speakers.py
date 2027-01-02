"""The same source line may require two independent translations after a write error."""
import json
from api_recovery_hanhua import hashes, read, put, key, RELEASE, ORIGINAL
from api_recovery_desktop import (click_entry, dialog, popup, proof, select,
                                  until, value, wait_dialog, contains, seen)
from api_recovery_write import records, owner, approve, task, state, require
from api_recovery_receiver import TARGETS

LINES = ["船长说，渡轮就要开了。", "车长说，列车就要开了。"]
PLAYERS = ["Captain", "Conductor"]

def add_speakers(g):
    for folder in (g.source, g.dest):
        file = folder / "data/Map001.json"
        doc = read(file)
        commands = doc["events"][1]["pages"][0]["list"]
        pos, = [i for i, row in enumerate(commands) if row["parameters"] == [RELEASE]]
        commands[pos - 1]["parameters"][-1] = PLAYERS[0]
        commands[-1:-1] = [dict(code=101, indent=0, parameters=["",0,0,2,PLAYERS[1]]),
                           dict(code=401, indent=0, parameters=[RELEASE])]
        put(file, doc)
    g.source_bytes = hashes(g.source / "data")
    g.copy_bytes = hashes(g.dest / "data")
    put(g.review, {**read(g.review), "dest_hashes":g.copy_bytes})
    put(g.root.parent / "seed.json", {**read(g.root.parent / "seed.json"),
        "source":g.source_bytes, "copy":g.copy_bytes, "speakers":PLAYERS, "shared":key(RELEASE)})


def open_review(c, count):
    popup(c, "HanhuaComposerMoreButton" if seen(c, "HanhuaComposerMoreButton") else "HanhuaMoreButton",
          "HanhuaApiReconcileItem")
    wait_dialog(c, "HanhuaApiReconcileDialog", f"已收未存 {count} 条")


def repeated_reply(p):
    with p.window("hanhua") as c:
        p.peer.lock_table = p.game.table
        p.connect(c, "hanhua")
        # The receiver checks the complete translation options and exact source batch on every call.
        local = "#@context " + json.dumps(dict(source=RELEASE, target="本机候选", speaker=PLAYERS[0],
                                            scene="", note="local-only-note", keep=False), ensure_ascii=False)
        c.open_hanhua_glossary()
        c.set_value("HanhuaGlossaryText", local)
        require(value(c, "HanhuaGlossaryText") == local, "split.local-terms")
        c.click("HanhuaGlossaryClose")
        require(not p.peer.records("translation"), "split.unconfirmed")
        p.mark("scoped-local-rule", received=len(p.peer.records("translation")))
        approve(p, c, "initial")
        until(lambda: state(p, "failed") and p.peer.held_table is not None, 45)
        p.peer.set_phase("idle")
        p.peer.held_table.close()
        identity = owner(p)
        records(p, 7, identity)
        ledger, _ = p.game.files()
        stamp = ledger.with_suffix(".review")
        open_review(c, 20)
        click_entry(c, "HanhuaApiReplyPreview")
        wait_dialog(c, "HanhuaApiReplyConfirm", "核对 19 条译文", TARGETS[121], TARGETS[139])
        require(not contains(c, TARGETS[120]), "split.shared-included")
        dialog(c)
        until(lambda: contains(c, "已保存 19 条译文。未重发。"), 12)
        require(len(p.game.snapshot()["positions"]["decisions"]) == 19, "split.partial-proof")
        p.mark("saved-19", protected=1, occurrences=2)
    with p.window("hanhua") as c:
        open_review(c, 1)
        editor = "HanhuaApiManualTranslation"
        select(c, "HanhuaApiReviewList", key(RELEASE))
        for i, text in enumerate(LINES):
            require(not c.req("dialog-primary-enabled")["enabled"], "split.release")
            require(value(c, editor) == "", "split.nonempty")
            c.set_value(editor, text)
            require(dialog(c, "secondary")["label"] == "核对并保存", "split.label")
            wait_dialog(c, "HanhuaApiReconcileConfirm", text, f"本次只补第 {i+1} 处", *PLAYERS)
            if i == 1:
                require(contains(c, LINES[0]), "split.missing-first")
            proof(c, p.out, "speaker-" + str(i+1))
            if not i:
                before = p.game.snapshot()
                dialog(c, "cancel")
                wait_dialog(c, "HanhuaApiReconcileDialog", "已收未存 1 条")
                require(before == p.game.snapshot() and value(c, editor) == text, "split.cancel-mutated")
                dialog(c, "secondary")
                wait_dialog(c,"HanhuaApiReconcileConfirm",text)
            dialog(c)
            if i == 0:
                wait_dialog(c, "HanhuaApiReconcileDialog", "已收未存 1 条")
                require(not stamp.exists() and len(records(p,7,identity)["decisions"]) == 19, "split.premature")
            else:
                until(stamp.exists, 12)
                require(read(stamp)["manual_items"] == 20 and len(records(p,7,identity)["decisions"]) == 20,
                        "split.double-count")
            p.mark("location-saved", occurrence=i+1, requests=7, confirmed=19+i)
        approve(p, c, "resume")
        until(lambda: state(p, "succeeded"), 50)
        p.peer.set_phase("idle")
        records(p, 10, identity)
        actual = read(p.game.dest / "data/Map001.json")["events"][1]["pages"][0]["list"]
        rendered = [x["parameters"][0] for x in actual if x["code"]==401]
        require(all(rendered.count(s) == 1 for s in LINES) and TARGETS[120] not in rendered and RELEASE not in rendered,
                "split.copy")
        require(all(text in rendered for text in ORIGINAL.values()), "split.old-edits")
        c.open_hanhua_glossary()
        require(value(c, "HanhuaGlossaryText") == local, "split.local-rule-lost")
        c.click("HanhuaGlossaryClose")
        p.mark("applied", callsTotal=10, manualReceipt=1, translations=LINES, sourceUnchanged=True,
               localRulePreserved=True, verifiedBodies=len(p.peer.records("translation")))
        task(p,c,10,"另已核对保存 20 条")
