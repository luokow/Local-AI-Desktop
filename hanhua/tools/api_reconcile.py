"""Review local request evidence and saved translations without contacting a provider."""
from __future__ import annotations

from collections import defaultdict
import hashlib
import json
from pathlib import Path
import re
import tempfile
import os
from datetime import datetime, timezone
import sys

import rm_embed
from api_review_proof import (manual_at, retained_value, review_locations, received_items,
                              mark_confirmations, origin_proof, save_proof, saved_review)
from workspace_api_ledger import BatchLedger, unsaved_slots, valid_session_id
from workspace_api_positions import Positions, source_version


def _json(path: Path, default=None):
    if not path.exists():
        return default
    return json.loads(path.read_text(encoding="utf-8-sig"))


def manual_group_candidate(row):
    return bool(row.get("can_manual") and row.get("status") == "unknown"
                and row.get("translation") == ""
                and not row.get("received_unsaved") and not row.get("manual_saved")
                and "location_values" not in row and isinstance(row.get("location"), dict)
                and row.get("location") and not row.get("reason"))


def _fingerprint(paths):
    digest = hashlib.sha256()
    for path in sorted(paths, key=lambda p: str(p).casefold()):
        digest.update(str(path).encode("utf-8"))
        digest.update(path.read_bytes() if path.exists() else b"<missing>")
    return digest.hexdigest()


def _overrides(review):
    edits = defaultdict(list)
    for edit in review.get("overrides", {}).values():
        if isinstance(edit, dict) and isinstance(edit.get("source"), str):
            edits[edit["source"]].append(edit)
    return edits


def _legacy_review(work, copy_data):
    """Read the existing editor snapshot for a worker, without opening or saving a review."""
    review = _json(work / "正文复核.json")
    if not review:
        return None
    source = Path((work / "source.txt").read_text(encoding="utf-8-sig").strip()).resolve()
    if (review.get("source") != str(source)
            or rm_embed.find_data_dir(Path(review["dest"])) != copy_data):
        return None
    data_dir = rm_embed.find_data_dir(source)
    table = _json(work / "ManualTransFile.json")
    if data_dir and isinstance(table, dict):
        return data_dir, table, review, _overrides(review)


def _load(source: Path, dest: Path, work: Path, ledger_dir: Path, job: str, session: str, scope: str,
          *, reserving=False, preparing=False):
    if not re.fullmatch(r"[a-f0-9]{12,32}", job) or not valid_session_id(session) or not re.fullmatch(r"[a-f0-9]{32}", scope):
        raise ValueError("任务编号无效。")
    source, dest, work = source.resolve(), dest.resolve(), work.resolve()
    owner = work / "source.txt"
    if not owner.is_file() or Path(owner.read_text(encoding="utf-8-sig").strip()).resolve() != source:
        raise ValueError("工作目录与原游戏不符。")
    data_dir = rm_embed.find_data_dir(source)
    copy_data = rm_embed.find_data_dir(dest)
    if data_dir is None or copy_data is None or source == dest:
        raise ValueError("原游戏或中文副本不可用。")
    table_path, loc_path, review_path = work / "ManualTransFile.json", work / "locations.json", work / "正文复核.json"
    ledger_path = ledger_dir / (job + ".json")
    ledger = _json(ledger_path)
    if not isinstance(ledger, dict) or ledger.get("job_id") != job or ledger.get("session_id") != session or ledger.get("scope_id") != scope:
        raise ValueError("批次记录与当前任务或服务不符。")
    # Use the editor's own recovery before offering a half-written pair as
    # evidence. Send-time verification is strictly read-only.
    from rm_version_bridge import PENDING
    journal = work / PENDING
    if journal.exists():
        if reserving:
            raise ValueError("请先重新打开核对，完成上次中断的保存。")
        from rm_text_review import TextReview
        TextReview(source, dest, work, persist_baseline=False)
    stage = work / "重译检查"
    if stage.resolve().parent != work or stage.is_symlink():
        raise ValueError("重译检查目录不在当前任务下。")

    def revision():
        return _fingerprint([owner, table_path, loc_path, review_path, journal, ledger_path,
                             *work.glob(".api-positions-" + job + "-*.json"),
                             *stage.glob(".api-positions-" + job + "-*.json"),
                             *data_dir.glob("*.json")])
    token = None if reserving else revision()
    table = _json(table_path)
    locations = (_json(loc_path) or {}).get("locations")
    review = _json(review_path, {"overrides": {}, "kept": [], "global_locks": []})
    if not isinstance(table, dict) or any(not isinstance(k, str) or not isinstance(v, str) for k, v in table.items()) or not isinstance(locations, dict) or not isinstance(review, dict):
        raise ValueError("译表或位置记录损坏。")
    if review_path.exists() and (Path(review.get("source", "")).resolve() != source or Path(review.get("dest", "")).resolve() != dest):
        raise ValueError("人工复核记录属于其他作品。")
    version = source_version(table)
    pos = Positions(work, job, scope, "Japanese", document=table_path.name, source_version=version)
    staged = not pos.path.exists()
    lost_entries = set()
    if staged:
        from rm_text_review import _RETRY_RESULTS
        pos = Positions(stage, job, scope, "Japanese", document=_RETRY_RESULTS, source_version=version)
    if not pos.path.exists():
        raise ValueError("缺少可验证的位置记录；旧摘要不能自动核销。")
    elif not preparing:
        # Preflight may run before any worker. A live reservation has one
        # extra group on purpose, so only reconcile a previously stopped run.
        lease = BatchLedger(ledger_dir, job, session, scope, ledger.get("limit"))
        if lease._read() != ledger:
            raise ValueError("批次记录已变化，请重新打开核对。")
        if pos.legacy and ledger["unknown"] == 1:
            pos.preserve_legacy_attempt(False)
        # Older documents can record explicit decisions on individually
        # verifiable entries without closing the batch. Never attribute an
        # extra untagged group to a paid reply by its ordinal alone.
        if ("rm_attempt" in ledger or pos.has_attempt_evidence()
                or len(pos.groups) > ledger["unknown"] + ledger["received"] - ledger["saved"]):
            pos.reconcile_attempt(lease, ledger)
            # Only the verified last reservation ties individual positions to a
            # particular lost reply. A legacy count alone cannot prove that.
            if not reserving and ledger.get("rm_attempt", {}).get("state") == "unknown":
                lost_entries.update(pos.groups[-1]["entries"])
    gap = ledger["received"] - ledger["saved"]
    slots = unsaved_slots(ledger)
    received = {} if staged else received_items(pos, slots)
    current_keys, current_locations = rm_embed.extract_game(data_dir)
    del current_keys
    # A sender needs the journal groups, not an editor token or the unrelated
    # rows of an entire RPG. Still extract live locations on each validation.
    if reserving:
        needed = {key for group in pos.groups if isinstance(group, dict) and isinstance(group.get("entries"), list)
                  for key in group["entries"] if isinstance(key, str)}
        # A legacy group may have been recorded after a partial manual review.
        # Check the earlier decisions, too, without inventing group membership.
        needed.update(d.get("item") for d in pos.decisions if isinstance(d, dict)
                      and d.get("action") in ("keep_manual", "manual"))
    elif (revision() != token or _json(ledger_path) != ledger or journal.exists()
          or Path(owner.read_text(encoding="utf-8-sig").strip()).resolve() != source):
        raise ValueError("原件、译文或任务记录已变化，请重新打开核对。")
    overrides = _overrides(review)
    locks = set(review.get("kept", [])) | set(review.get("global_locks", []))
    from api_reply_recovery import location_matcher, menu_branches
    choices = menu_branches(data_dir, current_locations,
                            (text for text in current_locations if pos.key(text) in pos.items))
    matches_location = location_matcher(pos, copy_data, choices, snapshot=(data_dir, table, review, overrides))
    result, retained = [], []
    for source_text, translation in table.items():
        key = pos.key(source_text)
        known = pos.items.get(key)
        if (staged and not known) or (reserving and key not in needed):
            continue
        old_locs = locations.get(source_text, [])
        live_locs = current_locations.get(source_text, [])
        edits = overrides.get(source_text, [])
        protected = source_text in locks or bool(edits)
        matches = matches_location(key, source_text, old_locs, live_locs)
        if matches and source_text in choices:
            old_locs = choices[source_text]
        stable = matches and len(old_locs) == 1
        existing = bool(translation and translation != source_text) or protected
        status = "retry" if known == "released" else known or ("saved" if existing else "unsent")
        loc = old_locs[0] if len(old_locs) == 1 else {}
        result.append(dict(id=key, source=source_text, translation=translation,
                           status=status, file=loc.get("file", ""), location=loc if len(old_locs) == 1 else old_locs,
                           can_release=status == "unknown" and stable and not existing,
                           can_keep=status == "unknown" and stable and existing,
                           can_manual=not staged and status == "unknown" and stable and not existing,
                           reason="" if stable else "位置不唯一或原游戏位置已变化，不能自动核销。"))
        row = result[-1]
        if reserving and key not in received:
            # A location edit protects that occurrence only. The normal
            # sender may still need a base translation for another speaker.
            row["locked"] = source_text in locks or bool(edits) and all(
                any(manual_at(source_text, loc, e) for e in edits) for loc in live_locs)
        if gap and (not ledger["unknown"] or len(slots) != gap or key in received):
            row["can_release"] = False
        # A lost reply can still have edits in the RPG review file. Show the
        # effective values, but never use a partial edit to settle both speakers.
        repeated = matches and len(old_locs) > 1
        allow_split = (not staged and repeated and key in lost_entries
                       and known == "unknown" and translation in ("", source_text))
        # A separate retry can keep a valid main-table edit, but cannot write it.
        check_manual = not reserving and (
            known == "unknown" and existing or not staged and known == "saved" and protected)
        if key in received or check_manual or allow_split:
            row["locked"] = protected
            if (repeated and not allow_split and key not in received
                    and len(edits) != len(old_locs) and (source_text not in locks or pos.legacy)):
                continue
            # Keeping independently recorded decisions writes no new text. The
            # copy can already contain those edits rather than the original lines.
            check_existing_only = (key not in pos.evidence and len(old_locs) > 1 and old_locs == live_locs
                                   and (len(edits) == len(old_locs)
                                        or key in received and source_text in review.get("kept", [])))
            valid = (review_locations(row, review, edits) if repeated or check_existing_only
                     else retained_value(row, review, edits))
            row["can_keep"] = known == "unknown" and valid
            if key not in received:
                if allow_split:
                    row["can_manual"] = "manual_target" in row
                continue
            fillable = matches and ("manual_target" in row or stable and not existing)
            if known == "saved" and (valid or fillable):
                retained.append((row, fillable))
            row.update(received_unsaved=True, manual_saved=False, can_manual=known == "unknown" and fillable)
    if retained:
        mark_confirmations(ledger, pos, retained, received, review, data_dir)
    return pos, token, result


def inspect(source, dest, work, ledger_dir, job, session, scope):
    return _load(Path(source), Path(dest), Path(work), Path(ledger_dir), job, session, scope)[1:]


def _load_image(source: Path, work: Path, ledger_dir: Path, job: str, session: str, scope: str):
    import image_text_review
    import translation_memory as tm
    source, work = source.resolve(), work.resolve()
    review = image_text_review.ImageReview(work, readonly=True)
    table = review.translations
    pos = Positions(work, job, scope, "Japanese", document="translations.json", source_version=source_version(table.keys()))
    if not pos.path.exists():
        raise ValueError("缺少可验证的位置记录；旧摘要不能自动核销。")
    ledger_path = ledger_dir / (job + ".json")
    ledger = _json(ledger_path)
    if not isinstance(ledger, dict) or ledger.get("job_id") != job or ledger.get("session_id") != session or ledger.get("scope_id") != scope:
        raise ValueError("批次记录与当前任务或服务不符。")
    all_rows = review.rows()
    paths = [work / "translations.json", review.review_path, pos.path, ledger_path]
    result = []
    for source_text, translation in table.items():
        known = pos.items.get(pos.key(source_text))
        matches = [row for row in all_rows if row["source"] == source_text]
        row = matches[0] if len(matches) == 1 else None
        stable = bool(row and not row["ambiguous"] and not row.get("ocr_record"))
        if stable:
            page = review.pages[row["file"]]
            original = source if source.is_file() else source / Path(row["file"]).name
            stable = original.is_file() and tm.file_revision(original) == page["hash"]
            if stable:
                review.check_visual_input(row["file"])
                paths.extend([original, page["path"]])
        protected = bool(row and (row.get("locked") or row.get("pinned") or row.get("status") == "kept"))
        existing = bool(translation and translation != source_text) or protected
        status = "retry" if known == "released" else known or ("saved" if existing else "unsent")
        result.append(dict(id=pos.key(source_text), source=source_text, translation=row.get("translation", translation) if row else translation,
                           status=status, file=row["file"] if row else "", location=row["location"] if row else {},
                           can_release=status == "unknown" and stable and not existing,
                           can_keep=status == "unknown" and stable and existing,
                           reason="" if stable else "原图或文字位置不唯一、已变化或无法核实。"))
    paths.extend(p for p in work.rglob("*.txt") if p.is_file())
    return pos, _fingerprint(paths), result


def inspect_image(source, work, ledger_dir, job, session, scope):
    return _load_image(Path(source), Path(work), Path(ledger_dir), job, session, scope)[1:]


def _load_tyrano(source: Path, work: Path, ledger_dir: Path, job: str, session: str, scope: str,
                 *, refresh=False):
    import tyrano_text
    from api_translation_work import source_manifest
    source, work = source.resolve(), work.resolve()
    meta_path = work / "identity.json"
    meta = _json(meta_path)
    sources = tyrano_text.visible_sources(source)
    if (not isinstance(meta, dict) or meta.get("job") != job or meta.get("scope") != scope
            or meta.get("kind") != "tyrano_text" or meta.get("source_root") != hashlib.sha256(str(source).casefold().encode()).hexdigest()
            or meta.get("source_version") != source_version(sources) or not meta.get("source_manifest")
            or meta["source_manifest"] != source_manifest(source, "tyrano_text")):
        raise ValueError("原游戏版本或任务记录不符，不能核销旧摘要。")
    ledger_path = ledger_dir / (job + ".json")
    ledger = _json(ledger_path)
    if not isinstance(ledger, dict) or ledger.get("job_id") != job or ledger.get("session_id") != session or ledger.get("scope_id") != scope:
        raise ValueError("批次记录与当前任务或服务不符。")
    locations = {}
    scripts = list(tyrano_text._files(source))
    for script in scripts:
        text = script.read_bytes().decode("utf-8-sig")
        for span in tyrano_text._spans(text):
            loc = dict(file=str(script.relative_to(source)), line=text.count("\n", 0, span.start) + 1)
            locations.setdefault(span.source, []).append((loc, span))
    paths = [meta_path, ledger_path, *scripts]
    records, positions = [], {}
    for table_path in sorted(work.glob("translated-*.json")):
        language = table_path.stem.removeprefix("translated-")
        table = _json(table_path)
        if language not in ("Japanese", "English", "Korean", "auto") or not isinstance(table, dict):
            raise ValueError("译表或语种记录无效。")
        pos = Positions(work, job, scope, language, document=table_path.name, source_version=source_version(table.keys()))
        if not pos.path.exists():
            raise ValueError("缺少可验证的位置记录。")
        positions[table_path.name] = pos
        paths.extend((table_path, pos.path))
        # Old manual decisions could be durable even when the scenario writer rejected their text.
        reviewed = {d.get("item") for d in pos.decisions if isinstance(d, dict)
                    and d.get("action") in ("manual", "keep_manual")} if refresh else set()
        for text, translation in table.items():
            matches = locations.get(text, [])
            locs = [loc for loc, _ in matches]
            item = pos.key(text)
            known = pos.items.get(item)
            existing = bool(translation and translation != text)
            status = "retry" if known == "released" else known or ("saved" if existing else "unsent")
            stable = len(locs) == 1
            reason = "" if stable else "同文多处或来源缺失，请先分别复核。"
            if stable and known == "saved" and item in reviewed:
                tyrano_text.validate_target(matches[0][1], translation)
            can_keep = status == "unknown" and stable and existing
            if can_keep:
                try:
                    tyrano_text.validate_target(matches[0][1], translation)
                except ValueError as exc:
                    can_keep = False
                    reason = str(exc)
            records.append(dict(id=item, source=text, translation=translation, status=status,
                document=table_path.name, file=locs[0]["file"] if stable else "", location=locs,
                can_release=status == "unknown" and stable and not existing,
                can_keep=can_keep,
                can_manual=status == "unknown" and stable and not existing,
                reason=reason))
    if not positions:
        raise ValueError("没有可核对的译表。")
    return positions, _fingerprint(paths), records


def _load_unity(source: Path, ledger_dir: Path, job: str, session: str, scope: str):
    import unity_xuat
    from unity_api_evidence import capture_many
    root = unity_xuat.find_unity_root(source)
    if root is None:
        raise ValueError("找不到 Unity 游戏目录。")
    folder = unity_xuat.text_dir(root)
    ledger_path = ledger_dir / (job + ".json")
    ledger = _json(ledger_path)
    if not isinstance(ledger, dict) or ledger.get("job_id") != job or ledger.get("session_id") != session or ledger.get("scope_id") != scope:
        raise ValueError("批次记录与当前任务或服务不符。")
    dictionaries = list(unity_xuat.dictionary_paths(folder))
    mappings = {path: unity_xuat.parse_xuat(path) for path in dictionaries}
    combined = {}
    for path, mapping in mappings.items():
        for source_text, value in mapping.items():
            combined.setdefault(source_text, []).append((path, value))
    paths = [ledger_path, *dictionaries]
    exe = unity_xuat.find_game_exe(root)
    if exe is not None:
        paths.append(exe)
    records, seen = [], set()
    positions = Positions(folder, "unity-" + scope, scope, "Japanese")
    if not positions.path.exists():
        raise ValueError("缺少 Unity 位置记录。")
    paths.append(positions.path)
    candidates = []
    for language in ("Japanese", "English"):
        positions.language = language
        for text, occurrences in combined.items():
            key = positions.key(text)
            if key not in positions.items or key in seen:
                continue
            seen.add(key)
            candidates.append((key, text, occurrences))
    fresh_evidence = capture_many(root, [text for _, text, _ in candidates])
    for key, text, occurrences in candidates:
        state = positions.items[key]
        evidence = positions.evidence.get(key)
        fresh = fresh_evidence.get(text) if evidence else None
        stable = bool(evidence and evidence.get("job") == job
                      and fresh == {k: v for k, v in evidence.items() if k != "job"} and len(occurrences) == 1)
        value = occurrences[0][1] if len(occurrences) == 1 else ""
        existing = bool(value and value != text)
        records.append(dict(id=key, source=text, translation=value, status="retry" if state == "released" else state,
            file=occurrences[0][0].name if len(occurrences) == 1 else "",
            location=evidence.get("location", {}) if evidence else {},
            can_release=state == "unknown" and stable and not existing,
            can_keep=state == "unknown" and stable and existing,
            reason="" if stable else "旧记录缺少版本/位置证据、原件变化或同文多处，请手工核对。"))
    positions.language = "Japanese"
    return positions, _fingerprint(paths), records


def saved_review_matches(lease, ledger, *, preparing=True, pack=None, source=None):
    """Recheck the active position journal in the worker's approved output pack."""
    stamp = _json(lease.path.with_suffix(".review"))
    if not isinstance(stamp, dict) or type(stamp.get("version")) is not int or stamp["version"] not in (2, 3):
        return False
    if stamp["version"] == 3 and (type(stamp.get("pending_unknown_items")) is not int or stamp["pending_unknown_items"] < 1):
        return False
    if any(stamp.get(k) != ledger[k] for k in ("job_id", "session_id", "scope_id")):
        return False
    # Subsequent successful saves advance both counters equally. A second
    # interrupted write increases the gap and cannot borrow the old receipt.
    for key in ("sent", "received", "saved", "unknown", "resolved_unsaved", "manual_items"):
        if type(stamp.get(key)) is not int or stamp[key] < 0:
            return False
    for key in ("sent", "received", "saved", "unknown"):
        if stamp[key] > ledger[key]:
            return False
    rejected = stamp["sent"] - stamp["received"] - stamp["unknown"]
    if (stamp["received"] - stamp["saved"] != ledger["received"] - ledger["saved"]
            or not 0 <= rejected <= ledger["sent"] - ledger["received"] - ledger["unknown"]):
        return False
    job = ledger["job_id"]
    work, dest = discover(pack or Path.cwd(), source, job)
    source = Path((work / "source.txt").read_text(encoding="utf-8-sig").strip())
    pos, _, rows = _load(source, dest, work, lease.path.parent, job, ledger["session_id"], ledger["scope_id"],
                         reserving=True, preparing=preparing)
    return pos.path.parent == work and stamp == saved_review(ledger, pos, rows, through=stamp, preparing=preparing)


def _record_review(lease, documents, *, unity=False, game_rows=None, retry_rows=None):
    """Publish a non-content receipt only after all relevant decisions are durable."""
    ledger = lease._read()
    if ledger["received"] != ledger["saved"]:
        stamp = saved_review(ledger, documents[0], game_rows) if game_rows is not None else None
        if stamp is None:
            return False
        from rm_text_review import _atomic_json
        _atomic_json(lease.path.with_suffix(".review"), stamp)
        # Individual review can also settle all the entries. Once the durable
        # receipt exists there is no need to keep a second copy of the reply.
        lease.path.with_suffix(".pending").unlink(missing_ok=True)
        return True
    if not _lost_review_complete(ledger, documents, unity=unity, game_rows=game_rows, retry_rows=retry_rows):
        return False
    from rm_text_review import _atomic_json
    _atomic_json(lease.path.with_suffix(".review"),
                 {key: ledger[key] for key in ("version", "job_id", "session_id", "scope_id", "sent", "unknown")})
    return True


def table_review_current(source, dest, work, ledger_dir, ledger, journal):
    """Before a different job touches this RPG table, check the old decisions without renewing them."""
    job, session, scope = (ledger[key] for key in ("job_id", "session_id", "scope_id"))
    if ledger["received"] != ledger["saved"]:
        lease = BatchLedger(ledger_dir, job, session, scope, ledger["limit"])
        return saved_review_matches(lease, ledger, preparing=False, pack=dest.parent, source=source)
    pos, _, rows = _load(source, dest, work, ledger_dir, job, session, scope, reserving=True)
    if pos.path != journal.resolve():
        return False
    if pos.path.parent == work.resolve():
        return _lost_review_complete(ledger, [pos], game_rows=rows)
    return _lost_review_complete(ledger, [pos], retry_rows=rows)


def _lost_review_complete(ledger, documents, *, unity=False, game_rows=None, retry_rows=None):
    if not ledger["unknown"]:
        return False
    job = ledger["job_id"]
    groups = 0
    legacy = False
    if not unity:
        expected = {doc.path for doc in documents}
        if set(documents[0].path.parent.glob(".api-positions-" + job + "-*.json")) != expected:
            return False
    for document in documents:
        data = _json(document.path)
        if (not data or data.get("scope") != ledger["scope_id"] or data.get("version") != 1
                or data.get("source_version", "") != document.source_version):
            return False
        evidence = data.get("evidence", {})
        if any(state == "unknown" and (not unity or evidence.get(key, {}).get("job") in (None, job))
               for key, state in data["items"].items()):
            return False
        history = data.get("decisions", [])
        if any(not isinstance(entry, dict) or entry.get("action") not in ("not_accepted", "keep_manual", "manual")
               or not re.fullmatch("[a-f0-9]{64}", entry.get("item", "")) or not entry.get("utc") for entry in history):
            return False
        if game_rows is not None or retry_rows is not None:
            from api_review_proof import lost_manuals_match
            rows = game_rows if game_rows is not None else retry_rows
            work = document.path.parent if game_rows is not None else document.path.parent.parent
            manual = {entry["item"] for entry in history if entry["action"] in ("manual", "keep_manual")}
            if not lost_manuals_match(work, data, {row["id"]: row for row in rows}, manual):
                return False
        if "groups" not in data and any(not unity or evidence.get(entry["item"], {}).get("job") == job
                                        for entry in history):
            legacy = True
        for group in data.get("groups", []):
            if group["job"] != job:
                continue
            start = group["start"]
            if type(start) is not int or start < 0 or not group["entries"]:
                return False
            covered = {entry["item"] for entry in history[start:]}
            if not set(group["entries"]).issubset(covered):
                return False
            groups += 1
    # A legacy single unknown without group metadata is unambiguous. Never
    # infer a number of covered requests from the number of sentences alone.
    if groups != ledger["unknown"] and not (groups == 0 and ledger["unknown"] == 1 and legacy):
        return False
    return True


def _use_pending_reply(lease, source, dest, work, pos, rows, token, revision, action):
    from api_reply_recovery import preview, discard
    from rm_text_review import TextReview, _atomic_json
    offer = preview(lease.path, work, rows)
    if not offer or revision != offer["revision"]:
        raise ValueError("暂存译文已变化，请重新核对。")
    if action == "discard_reply":
        discard(lease.path, revision)
        return
    if not offer["entries"]:
        raise ValueError("没有可以安全填入的暂存译文。")
    ledger = lease._read()
    args = (source, dest, work, lease.path.parent, ledger["job_id"], ledger["session_id"], ledger["scope_id"])
    state = TextReview(source, dest, work, persist_baseline=False)
    state.check_review_inputs()
    # The preview is recomputed under the same job lease. Never accept content
    # from the UI, and do not label a machine suggestion as a locked human edit.
    by_id = {r["id"]: r for r in rows}
    record = _json(pos.path)
    original_revision = _fingerprint([pos.path])
    table = dict(state.translations)
    for entry in offer["entries"]:
        row = by_id[entry["id"]]
        if (record["items"].get(row["id"]) != "unknown" or not row.get("can_manual")
                or table.get(row["source"]) not in ("", row["source"])):
            raise ValueError("位置或译文已变化，请重新核对。")
        table[row["source"]] = entry["text"]
    from story_changes import _put
    from translation_memory import file_revision
    from game_texture_files import texture_access
    with texture_access(state.dest, inspect_only=True):
        expected = file_revision(state.translation_path)
        state.check_review_inputs()
        if _json(state.translation_path) != state.translations or inspect(*args)[0] != token:
            raise ValueError("原件、译文或任务记录已变化，请重新打开核对。")
        _put(state.translation_path, json.dumps(table, ensure_ascii=False, indent=2).encode("utf-8"), expected)
    # A crash between these two writes leaves an existing translation to review,
    # never a completed position with no corresponding text.
    _, saved = inspect(*args)
    written = {r["id"]: r for r in saved}
    for entry in offer["entries"]:
        key = entry["id"]
        row = written[key]
        if (not row["can_keep"] or row["translation"] != entry["text"]
                or row["location"] != by_id[key]["location"]):
            raise ValueError("部分译文待核对，未清除暂存。")
        record["items"][key] = "saved"
        record.setdefault("decisions", []).append(dict(item=key, action="restore_reply",
                                                       origin_proof=origin_proof(ledger, pos, row),
            utc=datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"), save_proof=save_proof(ledger, pos, row)))
    if _fingerprint([pos.path]) != original_revision:
        raise ValueError("位置记录已变化，请重新打开核对。")
    _atomic_json(pos.path, record)
    _record_review(lease, [pos], game_rows=saved)
    if lease.path.with_suffix(".pending").is_file():
        discard(lease.path, revision)


def decide(source, dest, work, ledger_dir, job, session, scope, token, item_id, action, *, image=False, tyrano=False, unity=False, translation=""):
    if action not in ("not_accepted", "keep_manual", "manual", "refresh_review", "restore_reply", "discard_reply") or action == "manual" and (image or unity):
        raise ValueError("请选择核对方式。")
    ledger_file = Path(ledger_dir) / (job + ".json")
    ledger = _json(ledger_file)
    if not isinstance(ledger, dict) or type(ledger.get("limit")) is not int:
        raise ValueError("批次记录不可用。")
    lease = BatchLedger(Path(ledger_dir), job, session, scope, ledger["limit"])
    lease.acquire_run()
    unity_lock = None
    unity_root = None
    try:
        if unity:
            import unity_auto_play
            import unity_xuat
            unity_root = unity_xuat.find_unity_root(Path(source))
            if unity_root is None:
                raise ValueError("Unity 游戏目录不可用。")
            unity_lock = unity_auto_play.acquire_lock(unity_root)
            if unity_lock is None:
                raise ValueError("游戏或补译正在运行，请先结束后再核对。")
        pos, now, rows = (_load_image(Path(source), Path(work), Path(ledger_dir), job, session, scope) if image else
                          _load_tyrano(Path(source), Path(work), Path(ledger_dir), job, session, scope,
                                       refresh=action == "refresh_review") if tyrano else
                          _load_unity(Path(source), Path(ledger_dir), job, session, scope) if unity else
                          _load(Path(source), Path(dest), Path(work), Path(ledger_dir), job, session, scope))
        documents = list(pos.values()) if tyrano else [pos]
        rpg = not (image or tyrano or unity)
        game_rows = rows if rpg and pos.path.parent == Path(work).resolve() else None
        retry_rows = rows if rpg and game_rows is None else None
        if action == "refresh_review":
            # Recovery after a crash between the position commit and the
            # non-content receipt. No source, translation or decision is edited.
            return _record_review(lease, documents, unity=unity, game_rows=game_rows, retry_rows=retry_rows)
        if now != token:
            raise ValueError("原件、译文或任务记录已变化，请重新打开核对。")
        if game_rows is not None and pos.repaired and action != "discard_reply":
            # A verified user decision owns the lease. Apply the same
            # correction the worker would make, never a stale preview.
            fresh = Positions(pos.path.parent, job, scope, "Japanese", document="ManualTransFile.json",
                              source_version=pos.source_version)
            if fresh.input_revision != pos.input_revision:
                raise ValueError("位置记录已变化，请重新打开核对。")
            fresh.bind_worker(lease, lease._read())
            pos, token, current_rows = _load(Path(source), Path(dest), Path(work), Path(ledger_dir),
                                             job, session, scope)
            if current_rows != rows or pos.repaired:
                raise ValueError("原件、译文或任务记录已变化，请重新打开核对。")
            documents = [pos]
        if action in ("restore_reply", "discard_reply"):
            if game_rows is None:
                raise ValueError("这份暂存不属于当前正文。")
            return _use_pending_reply(lease, Path(source), Path(dest), Path(work), pos, rows, token, item_id, action)
        matches = [row for row in rows if row["id"] == item_id]
        if len(matches) != 1:
            raise ValueError("无法唯一定位该句。")
        row = matches[0]
        if tyrano:
            pos = pos[row["document"]]
        permission = {"not_accepted": "can_release", "manual": "can_manual", "keep_manual": "can_keep"}
        if not row.get(permission[action]):
            raise ValueError("该位置有锁定、手改或来源变化，请先在正文复核中处理。")
        ledger = lease._read()
        current = _json(pos.path)
        recheck = (game_rows is not None and row["status"] == "saved"
                   and row.get("received_unsaved") and action in ("keep_manual", "manual"))
        if current["items"].get(item_id) != ("saved" if recheck else "unknown"):
            raise ValueError("该项状态已变化，请重新核对。")
        if action == "manual":
            from rm_text_review import validate_translation, _atomic_json
            validate_translation(row["source"], translation)
            if tyrano:
                import tyrano_text
                # Check the actual dialogue or attribute before marking the lost request saved.
                raw = (Path(source) / row["file"]).read_bytes()
                _, written = tyrano_text.translated_scenario(raw, {row["source"]: translation})
                if not written:
                    raise ValueError("原文位置已变化，请重新打开核对。")
                table_path = Path(work) / row["document"]
                table = _json(table_path)
                if table.get(row["source"]) not in ("", row["source"]):
                    raise ValueError("译文已有变化，未覆盖。")
                table[row["source"]] = translation
                _atomic_json(table_path, table)
            elif game_rows is not None:
                # Use the same recoverable, locked pair as the full RPG editor. Never
                # publish an incomplete copy. Loading can recover a pending pair, so
                # recheck the displayed revision before accepting the new edit.
                from rm_text_review import TextReview
                state = TextReview(Path(source), Path(dest), Path(work), persist_baseline=False)
                if inspect(source, dest, work, ledger_dir, job, session, scope)[0] != token:
                    raise ValueError("原件、译文或任务记录已变化，请重新打开核对。")
                # The paired writer needs an initial document to roll back to.
                if not state.review_path.exists():
                    state.check_review_inputs()
                    state.save()
                target = row.get("manual_target")
                if target is None:
                    state.set_translation(row["source"], translation, lock=True)
                else:
                    state.set_translation(row["source"], translation, scope="location", location=target, lock=True)
                _, game_rows = inspect(source, dest, work, ledger_dir, job, session, scope)
                saved, = [r for r in game_rows if r["id"] == item_id]
                if saved["location"] != row["location"] or _json(pos.path) != current:
                    raise ValueError("译文或位置已变化，请重新打开核对。")
                if target is not None:
                    expected = list(row["location_values"])
                    expected[target] = translation
                    if saved.get("location_values") != expected:
                        raise ValueError("逐处译文已变化，请重新打开核对。")
                    if "" in expected:
                        return  # Still one request. Confirm only when every occurrence is accounted for.
                elif saved["translation"] != translation:
                    raise ValueError("译文已变化，请重新打开核对。")
                if not saved["can_keep"] and not (recheck and saved.get("manual_saved")):
                    raise ValueError("请重新核对此处的译文。")
                row = saved
            else:
                raise ValueError("请选择可人工补译的唯一正文位置。")
        if action == "not_accepted":
            current["items"][item_id] = "released"
        else:
            current["items"][item_id] = "saved"
        decision = dict(item=item_id, action=action, utc=datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"))
        if row.get("received_unsaved") or recheck:
            decision["origin_proof"] = origin_proof(ledger, pos, row)
            decision["save_proof"] = save_proof(ledger, pos, row)
        if recheck:
            # Keep the original batch ordering and count. One confirmation
            # can never be mistaken for a decision about a later attempt.
            prior = next(d for d in reversed(current["decisions"]) if d.get("item") == item_id)
            if prior.get("origin_proof") != decision["origin_proof"] or current["decisions"] != pos.decisions:
                raise ValueError("位置记录已变化，请重新打开核对。")
            prior.update(save_proof=decision["save_proof"], rechecked_utc=decision["utc"])
        else:
            current.setdefault("decisions", []).append(decision)
        temporary = None
        try:
            with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=pos.path.parent, delete=False) as out:
                temporary = out.name
                json.dump(current, out, ensure_ascii=False, separators=(",", ":"))
                out.flush()
                os.fsync(out.fileno())
            os.replace(temporary, pos.path)
            _record_review(lease, documents, unity=unity, game_rows=game_rows, retry_rows=retry_rows)
        finally:
            if temporary and os.path.exists(temporary):
                os.unlink(temporary)
    finally:
        if unity_lock is not None:
            unity_auto_play.release_lock(unity_root, unity_lock)
        lease.close()


def discover(pack: Path, source: Path | None, job: str):
    if not re.fullmatch(r"[a-f0-9]{12,32}", job):
        raise ValueError("任务编号无效。")
    root = pack.resolve() / "work"
    candidates = []
    if root.is_dir():
        for work in root.iterdir():
            if not work.is_dir() or work.is_symlink():
                continue
            pattern = ".api-positions-" + job + "-*.json"
            staged = work / "重译检查"
            if not any(work.glob(pattern)) and not (staged.is_dir() and staged.resolve().parent == work
                                                     and any(staged.glob(pattern))):
                continue
            owner = work / "source.txt"
            if owner.is_file() and (source is None or Path(owner.read_text(encoding="utf-8-sig").strip()).resolve() == source.resolve()):
                dest = pack.resolve() / work.name
                if dest.is_dir():
                    candidates.append((work, dest))
    if len(candidates) != 1:
        raise ValueError("无法唯一找到本任务的 RPG 工作记录和中文副本。")
    return candidates[0]


def confirmed_for_resume(source, dest, work, ledger_dir, job, session, scope):
    """Repair the derived receipt only from already committed review decisions."""
    ledger = _json(ledger_dir / (job + ".json"))
    lease = BatchLedger(ledger_dir, job, session, scope, ledger["limit"])
    if saved_review_matches(lease, lease._read(), preparing=False, pack=dest.parent, source=source):
        return True
    # A reader may have held the previous receipt during the final replace.
    # Re-read under the lease. No new decision, table write or request here.
    return decide(source, dest, work, ledger_dir, job, session, scope, None, None, "refresh_review")


def main():
    try:
        request = json.load(sys.stdin)
        pack, source = Path(request["pack"]), Path(request["source"])
        job, session, scope = request["job"], request["session"], request["scope"]
        image = request.get("kind") == "image"
        from one_click_game_text import format_at
        import unity_xuat
        unity = not image and unity_xuat.find_unity_root(source) is not None
        tyrano = not image and not unity and format_at(source) == "tyrano_text"
        if unity and request.get("action") == "inspect":
            unity_root = unity_xuat.find_unity_root(source)
            shared_path = unity_xuat.text_dir(unity_root) / (".api-positions-unity-" + scope + ".json")
            shared = _json(shared_path, {})
            wanted = {entry.get("job") for key, entry in (shared.get("evidence") or {}).items()
                      if isinstance(entry, dict) and (shared.get("items") or {}).get(key) == "unknown" and entry.get("job")}
            unresolved = []
            for ledger_path in Path(request["ledger_dir"]).glob("*.json"):
                ledger = _json(ledger_path)
                if (isinstance(ledger, dict) and ledger.get("session_id") == session and ledger.get("scope_id") == scope
                        and ledger.get("sent", 0) > 0 and (not wanted or ledger_path.stem in wanted)):
                    unresolved.append(ledger_path.stem)
            if len(unresolved) != 1:
                raise ValueError("没有唯一的 Unity 待核批次，请先确认任务和服务。")
            job = unresolved[0]
        if image:
            work = Path(request["work"]).resolve()
            if not work.is_dir() or not work.name or not work.name.isalnum():
                raise ValueError("图片任务工作目录不可用。")
            dest = work
        elif tyrano:
            work = Path(request["ledger_dir"]).parent / "hanhua-api-work" / job
            dest = work
        elif unity:
            work = unity_xuat.text_dir(unity_xuat.find_unity_root(source))
            dest = work
        else:
            # Resolve a parent using the launcher's output root, not this
            # process's install directory. A selected copy must be the exact
            # one recorded for this job, even if two copies share an owner.
            from one_click_rm import find_game_root, source_owner
            selected = find_game_root(source, pack=pack)
            if selected is None:
                raise ValueError("无法唯一定位原游戏，请选择原目录后再核对。")
            is_copy = selected.parent == pack.resolve() and (selected / "来源.txt").is_file()
            source = source_owner(selected, selected).resolve() if is_copy else selected
            work, dest = discover(pack, source, job)
            if is_copy and selected != dest.resolve():
                raise ValueError("所选副本与本任务不符，请选择原目录后再核对。")
        args = (source, dest, work, Path(request["ledger_dir"]), job, session, scope)
        if request.get("action") == "inspect":
            token, rows = (inspect_image(source, work, args[3], job, session, scope) if image else
                           _load_tyrano(source, work, args[3], job, session, scope)[1:] if tyrano else
                           _load_unity(source, args[3], job, session, scope)[1:] if unity else inspect(*args))
            if not (image or unity or tyrano):
                for row in rows:
                    row["manual_group_candidate"] = manual_group_candidate(row)
            result = dict(token=token, rows=rows, job=job,
                          note="Unity 运行时会继续发现新文字，未发送总数未知。" if unity else "")
            if not (image or unity or tyrano):
                from api_reply_recovery import preview
                offer = preview(args[3] / (job + ".json"), work, rows)
                if offer:
                    result["recovery"] = offer
        elif request.get("action") == "confirm_resume" and not (image or unity or tyrano):
            result = dict(reviewed=confirmed_for_resume(*args))
        elif request.get("action") == "verify_review" and not (image or unity or tyrano):
            ledger = _json(args[3] / (job + ".json"))
            lease = BatchLedger(args[3], job, session, scope, ledger["limit"])
            result = dict(reviewed=saved_review_matches(lease, lease._read(), preparing=False, pack=pack, source=source))
        elif request.get("action") == "refresh_review":
            result = dict(reviewed=decide(*args, None, None, "refresh_review", image=image, tyrano=tyrano, unity=unity))
        elif request.get("action") in ("not_accepted", "keep_manual", "manual", "restore_reply", "discard_reply"):
            decide(*args, request["token"], request["item"], request["action"], image=image, tyrano=tyrano, unity=unity,
                   translation=request.get("translation", ""))
            result = dict(done=True)
        else:
            raise ValueError("无效的核对操作。")
        print(json.dumps(result, ensure_ascii=False))
    except OSError:
        print(json.dumps(dict(error="无法读写核对文件。请检查文件占用和访问权限后重新核对。", error_code="review_io"),
                         ensure_ascii=False))
        return 1
    except (ValueError, KeyError, TypeError, RuntimeError) as exc:
        print(json.dumps(dict(error=str(exc)), ensure_ascii=False))
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
