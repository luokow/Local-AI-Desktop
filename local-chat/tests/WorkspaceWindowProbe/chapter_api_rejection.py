"""A failed approved passage can restore only its request, never a material authorization."""
import argparse
import json
from pathlib import Path
import tempfile

import chapter_api_selection as ch
from chapter_api_selection import api, dialog, opened, read, run, proof


def verify(exe, out, english):
    out.mkdir(parents=True, exist_ok=True)
    api.require(not any(out.iterdir()), "use_empty_output_folder")
    log = dict(english=english, passed=False, stage="start", directories=[], posts=0, received=[], failures=[])

    def stage(name):
        log["stage"] = name
        run.put(out / "receipt.json", log)

    def kept():
        owner = ch.assert_drafts(root, True)
        item, = owner["pendingRecoveries"]
        api.require(item["input"] == ch.QUESTION and not item.get("attachmentPaths") and
                    not item.get("reference") and item["chapterSource"] == ch.WORK + "/" + version,
                    "chapter_request_missing")
        api.require(not any(x in json.dumps(item, ensure_ascii=False) for x in
                            (ch.PASSAGE, ch.CARD, ch.REFERENCE, ch.MANUSCRIPT, *api.KEYS.values())),
                    "unauthorized_recovery_data")
        api.require(len(owner["history"]) == 2 and log["posts"] == 1 and not log["failures"],
                    "unexpected_retry_or_commit")
        return item

    try:
        with tempfile.TemporaryDirectory(dir=out, prefix="private-") as temp, ch.receiver(log, reject_first=True) as (base, approved):
            root = Path(temp)
            data = root / "local-chat/data"
            ledger = data / "creative-studio.json"
            with opened(exe, root, out, True, lambda home, packaged: ch.prepare(home, packaged, english)) as c:
                ch.connect(c, base, "A")
                version = ch.edit_second(c, ledger, english)
                before = ledger.read_bytes()
                stage("reject")
                approved.append(ch.review(c, out, version, base, english, False))
                dialog(c)
                api.wait(lambda: log["posts"] == 1, "first_request")
                api.wait(lambda: api.chat(api.sessions(root), "A").get("pendingRecoveries"), "request_was_lost", 12)
                original = kept()
                c.shot(out / "saved.png")
            stage("recover")
            with opened(exe, root, out, False) as c:
                api.selected(c)
                api.require(kept() == original, "restart_altered_pending")
                api.click(c, "RestoreSavedChatSubmissionInlineButton")
                api.wait(lambda: c.req("contains", ch.QUESTION)["contains"], "missing_prompt")
                proof(c, out, "prompt-only")
                dialog(c)
                read(c, "BookText", ch.PASSAGE)
                api.require(c.req("selected", "BookChapter")["id"] == version
                            and not c.info("BookApiSelection")["enabled"], "automatic_selection")
                c.req("select-range", "BookText", ch.PASSAGE)
                api.click(c, "BookApiSelection")
                api.require(read(c, "BookApiRequest", ch.QUESTION) == ch.QUESTION
                            and c.req("selected", "BookApiCard")["id"] == "", "wrong_recovery_choice")
                changed = ch.QUESTION + " / 只看这句话"
                c.set_value("BookApiRequest", changed)
                dialog(c)
                expected = ch.expected_text(english, False).replace(ch.QUESTION, changed)
                api.require(ch.lf(read(c, "BookApiPreview", changed)) == expected
                            and kept() == original, "wrong_retry")
                proof(c, out, "review-new-text")
                approved.append(expected)
                dialog(c)
                api.wait(lambda: len(api.chat(api.sessions(root), "A")["history"]) == 4, "no_reply", 12)
                api.wait(lambda: not api.chat(api.sessions(root),"A").get("pendingRecoveries"), "stale_recovery")
            stage("reopen")
            with opened(exe, root, out, False) as c:
                owner = ch.assert_drafts(root, True)
                api.require(not owner.get("pendingRecoveries") and owner["history"][-2]["content"] == changed
                            and owner["history"][-1]["content"] == ch.REPLIES[1] and len(owner["history"]) == 4
                            and ledger.read_bytes() == before and not log["failures"] and log["posts"] == 2
                            and len(log["received"]) == 2, "lost_after_retry")
                entries = [run.get(p) for p in (data / "api-usage").glob("*.json")]
                counts = {k: sum(row[k] for row in entries) for k in ("Attempted","Rejected","Received","Unknown")}
                api.require(counts == dict(Attempted=2, Rejected=1, Received=1, Unknown=0), "incorrect_retry_cost")
                log.update(ledger=counts, originalDraftKept=True, restoredRequestOnly=True,
                           savedApproval=False, passed=True, stage="complete")
    finally:
        run.put(out / "receipt.json", log)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--exe", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--english", action="store_true")
    args = parser.parse_args()
    verify(args.exe.resolve(), args.out.resolve(), args.english)
