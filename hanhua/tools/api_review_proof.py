"""Bind RPG receipt groups to the current translations and their exact locations."""
from collections import defaultdict, deque

from workspace_api_ledger import unsaved_slots


def manual_at(source, location, edit):
    from rm_text_review import TextReview, writable
    return (not edit.get("automatic") and bool(edit.get("evidence"))
            and TextReview._same_evidence(location, edit["evidence"])
            and (edit.get("keep") or writable(source, edit.get("translation"))))


def retained_value(row, review, edits):
    """Read the effective RPG value. A bare lock with no text is not a save."""
    from rm_text_review import writable
    source = row["source"]
    if row["reason"]:
        return False
    if source in review.get("kept", []):
        row["translation"] = source
        return True
    if edits:
        if len(edits) != 1 or not manual_at(source, row["location"], edits[0]):
            return False
        row["translation"] = source if edits[0].get("keep") else edits[0].get("translation", "")
        return True
    return (row["locked"] or row["translation"] != source) and writable(source, row["translation"])


def review_locations(row, review, edits):
    """Show effective values in order. Manual entry affects one empty occurrence only."""
    from rm_text_review import writable
    source, locations = row["source"], row["location"]
    base = row["translation"]
    keep_all = source in review.get("kept", [])
    if keep_all:
        base = source
    elif not ((source in review.get("global_locks", []) or base != source) and writable(source, base)):
        if base not in ("", source) or source in review.get("global_locks", []):
            return False
        base = ""
    values = [base] * len(locations)
    used = set()
    for edit in edits:
        matches = [i for i, loc in enumerate(locations) if manual_at(source, loc, edit)]
        if len(matches) != 1 or matches[0] in used:
            return False
        used.add(matches[0])
        values[matches[0]] = source if keep_all or edit.get("keep") else edit["translation"]
    row.update(location_values=values, reason="")
    if "" in values:
        row["manual_target"] = values.index("")
        return False
    return True


def lost_manuals_match(work, record, index, keys):
    """Recheck local coverage of lost replies without counting them as received."""
    if not keys:
        return True
    from rm_text_review import _read_json
    review = _read_json(work / "正文复核.json", {})
    edits = defaultdict(list)
    for edit in review.get("overrides", {}).values():
        if isinstance(edit, dict) and isinstance(edit.get("source"), str):
            edits[edit["source"]].append(edit)
    locks = set(review.get("global_locks", [])) | set(review.get("kept", []))
    live = None
    for key in keys:
        row = index.get(key)
        if not row or record["items"].get(key) != "saved":
            return False
        source, locations = row["source"], row["location"]
        if not isinstance(locations, list):
            if not retained_value(dict(row, locked=source in locks), review, edits[source]):
                return False
            continue
        if "location_values" in row:
            if not all(row["location_values"]):
                return False
            continue
        # The read-only sender and completed retry rows omit the per-speaker
        # preview. A shared lock or a count alone cannot identify the speakers.
        if len(locations) < 2 or (len(edits[source]) != len(locations)
                                  and (source not in locks or "groups" not in record)):
            return False
        if live is None:
            from pathlib import Path
            import rm_embed
            data = rm_embed.find_data_dir(Path((work / "source.txt").read_text(encoding="utf-8-sig").strip()))
            if data is None:
                return False
            from api_reply_recovery import menu_branches
            _, live = rm_embed.extract_game(data)
            live.update(menu_branches(data, live, live))
        from translation_memory import fingerprint
        evidence = record.get("evidence", {})
        if (locations != live.get(source) or key in evidence and evidence[key] != fingerprint(locations)
                or not review_locations(dict(row), review, edits[source])):
            return False
    return True


def received_items(pos, slots):
    starts = {}
    for i in slots:
        if i >= len(pos.groups):
            break
        group = pos.groups[i]
        if (isinstance(group, dict) and group.get("job") == pos.batch_job and isinstance(group.get("entries"), list)
                and type(group.get("start")) is int and 0 <= group["start"] <= len(pos.decisions)):
            starts.update((key, group["start"]) for key in group["entries"] if isinstance(key, str))
    return starts


def mark_confirmations(ledger, pos, rows, received, review, data_dir):
    """Bind each displayed confirmation to the current translation and location."""
    from translation_memory import fingerprint
    decisions = {d["item"]: (i, d) for i, d in enumerate(pos.decisions)
                 if isinstance(d, dict) and isinstance(d.get("item"), str) and d["item"] in received}
    legacy = None
    for row, fillable in rows:
        key = row["id"]
        if key not in decisions:
            continue
        i, decision = decisions[key]
        if i < received[key] or not decision.get("utc"):
            continue
        if "save_proof" in decision and decision.get("action") in ("manual", "keep_manual", "restore_reply"):
            matched = decision["save_proof"] == save_proof(ledger, pos, row)
        elif decision.get("action") == "keep_manual" and "location_values" not in row:
            if legacy is None:
                legacy = _legacy_origins(review, data_dir)
            matched = legacy.get(row["source"]) == fingerprint([row["source"], row["translation"]])
        else:
            matched = False
        matched = matched and not fillable
        row.update(received_unsaved=not matched, manual_saved=matched)
        # A later edit can replace the confirmation, never the submission.
        # A copied pack or a moved source cannot inherit this permission.
        if (not matched and decision.get("action") in ("manual", "keep_manual", "restore_reply")
                and "save_proof" in decision and decision.get("origin_proof") == origin_proof(ledger, pos, row)):
            row["can_manual" if fillable else "can_keep"] = True


def _origin(ledger, document, row):
    return [ledger["job_id"], ledger["session_id"], ledger["scope_id"], str(document.path.resolve()),
            (document.path.parent / "source.txt").read_text(encoding="utf-8-sig"),
            document.source_version, row["id"], row["location"]]


def origin_proof(ledger, document, row):
    from translation_memory import fingerprint
    return fingerprint(_origin(ledger, document, row))


def save_proof(ledger, document, row):
    from translation_memory import fingerprint
    return fingerprint([*_origin(ledger, document, row), row.get("location_values", row["translation"]), row["locked"]])


def _legacy_origins(review, data):
    # Earlier workers recorded the decision but not its content binding.
    # Accept only a lock whose own review writer attested to this edition.
    from translation_memory import fingerprint, file_revision
    version = fingerprint({p.name: file_revision(p) for p in data.glob("*.json")})
    return {key: value.get("text") for key, value in review.get("global_origins", {}).items()
            if isinstance(value, dict) and value.get("version") == version and key in review.get("global_locks", [])}


def _new_selection(record, index):
    """Require freshly staged entries. An earlier lost attempt needs its own release."""
    groups, history = record["groups"], record["decisions"]
    selection = groups[-1]
    if selection["start"] != len(history):
        return False
    for key in selection["entries"]:
        row = index[key]
        if (record["items"].get(key) != "unknown" or row["locked"]
                or row["translation"] not in ("", row["source"])):
            return False
        last = next((g for g in reversed(groups[:-1]) if key in g["entries"]), None)
        if last is not None:
            release = next((d for d in reversed(history[last["start"]:]) if isinstance(d, dict)
                            and d.get("item") == key), {})
            if release.get("action") != "not_accepted" or not release.get("utc"):
                return False
    return True


def saved_review(ledger, document, rows, *, through=None, preparing=False):
    """Prove coverage of whole received requests, never infer it from a line count."""
    job = ledger["job_id"]
    gap = ledger["received"] - ledger["saved"]
    work = document.path.parent
    record = document.reviewed_record() if document.path.is_file() else None
    if (gap < 1 or not isinstance(record, dict) or not document.source_version
            or type(record.get("version")) is not int or record["version"] != 1
            or record.get("source_version") != document.source_version
            or record.get("scope") != ledger["scope_id"]
            or set(work.glob(".api-positions-" + job + "-*.json")) != {document.path}):
        return None
    groups = record.get("groups")
    history = record.get("decisions")
    snapshot = through if through is not None else ledger
    count = gap + snapshot["unknown"]
    slots = unsaved_slots(ledger)
    if (not isinstance(groups, list) or len(groups) != gap + ledger["unknown"] + int(preparing)
            or len(slots) != gap or slots[-1] >= count
            or not isinstance(history, list) or not history):
        return None
    index = {row["id"]: row for row in rows}
    for group in groups:
        if (not isinstance(group, dict) or group.get("job") != job
                or type(group.get("start")) is not int or not 0 <= group["start"] <= len(history)
                or not isinstance(group.get("entries"), list) or not group["entries"]):
            return None
        entries = group["entries"]
        if any(not isinstance(key, str) or key not in index for key in entries) or len(set(entries)) != len(entries):
            return None
    # Every reservation is preceded by one new position group. Later lost
    # replies stay outside the previous stamp, including after a restart.
    if preparing and not _new_selection(record, index):
        return None
    pending = {key for group in groups[count:] for key in group["entries"]}
    # A lost request can precede a later reply that could not be saved.
    # Leave these entries in quarantine. Never manufacture a release just
    # to finish confirming the received entries in another group.
    unresolved = {key for key, value in record["items"].items() if value == "unknown" and key not in pending}
    if unresolved:
        if not any(unresolved.intersection(g["entries"]) for g in groups[:slots[-1]]):
            return None
        if any(unresolved.intersection(groups[i]["entries"]) for i in slots):
            return None
    size = sum(len(group["entries"]) for group in groups[:count]) - len(unresolved)
    if len(history) < size or (through is None and len(history) != size):
        return None
    decisions = defaultdict(deque)
    for i, entry in enumerate(history[:size]):
        if (not isinstance(entry, dict) or not isinstance(entry.get("item"), str)
                or not isinstance(entry.get("utc"), str) or not entry["utc"]):
            return None
        decisions[entry["item"]].append((i, entry))
    from translation_memory import fingerprint
    covered = {}
    lost_manuals = set()
    skipped = set()
    for slot, group in enumerate(groups[:count]):
        for key in group["entries"]:
            # One decision cannot cover another attempt for the same source.
            if not decisions[key]:
                if slot not in slots and key in unresolved and key not in skipped:
                    skipped.add(key)
                    continue
                return None
            i, decision = decisions[key].popleft()
            if i < group["start"]:
                return None
            if slot not in slots:
                if decision.get("action") not in ("keep_manual", "manual", "not_accepted") or "save_proof" in decision:
                    return None
                if decision["action"] != "not_accepted":
                    lost_manuals.add(key)
                continue
            row = index[key]
            if (key in covered or key in pending or decision.get("action") not in ("keep_manual", "manual", "restore_reply")
                    or record["items"].get(key) != "saved" or not (row.get("manual_saved") or row["can_keep"])):
                return None
            binding = save_proof(ledger, document, row)
            if "save_proof" in decision and binding != decision["save_proof"]:
                return None
            if "save_proof" not in decision and not row.get("manual_saved"):
                return None
            covered[key] = binding
    stamp = dict(version=2, job_id=job, session_id=ledger["session_id"], scope_id=ledger["scope_id"],
                 sent=snapshot["sent"], received=snapshot["received"], saved=snapshot["saved"], unknown=snapshot["unknown"],
                 resolved_unsaved=gap, manual_items=len(covered))
    if skipped != unresolved or any(decisions.values()) or not lost_manuals_match(work, record, index, lost_manuals):
        return None
    if skipped:
        # Older clients must not treat a partial receipt as a full review.
        stamp.update(version=3, pending_unknown_items=len(skipped))
    stamp["proof"] = fingerprint([stamp, list(slots), groups[:count], history[:size], covered])
    return stamp
