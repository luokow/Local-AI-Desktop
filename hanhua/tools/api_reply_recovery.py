"""Local, user-protected recovery for a validated RPG reply whose table write failed."""
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import tempfile


class UnresolvedTable(ValueError):
    """Another draft has a locally verifiable unresolved request for this output."""

    def __init__(self):
        if os.environ.get("LOCALAI_REVIEW_LANGUAGE") == "en":
            super().__init__("This game has unsaved or unconfirmed replies. Open Review API entries "
                             "in the original task. Nothing was sent.")
        else:
            super().__init__("同一份游戏还有已收未存或结果未知的译文。请回到原任务核对 API 内容，未另行发送。")


def _outstanding_items(record, ledger):
    """Separate previously saved selections from interrupted attempts in the same job."""
    groups = record.get("groups")
    unsaved = ledger["received"] - ledger["saved"]
    pending = {k for k, state in record["items"].items() if state == "unknown"}
    if groups and len(groups) == ledger["unknown"] + unsaved:
        return pending.union(item for group in groups for item in group["entries"])
    if "groups" not in record and ledger["unknown"] == 1 and not unsaved:
        # An ungrouped single loss still has per-line states and explicit decisions.
        relevant = pending.union(d["item"] for d in record.get("decisions", []))
        if relevant:
            return relevant
    return set(record["items"])


def ensure_retries_preserved(held, items, extracted, eligible):
    """Before the shared table changes, check the actual post-merge selection."""
    from workspace_api_positions import item_key
    retained = {item_key("Japanese", text) for text in extracted
                if text not in eligible or (items.get(text) and items[text] != text)}
    if not held.issubset(retained):
        raise UnresolvedTable()


@contextmanager
def managed_table(work, source, dest, *, selected=None):
    """Protect one RPG table across separately approved jobs, regardless of service."""
    import re
    from workspace_api_ledger import _locked
    config = json.loads(os.environ["HANHUA_API_BATCH"])
    directory = Path(config["directory"])
    current = config["job_id"]
    if (not directory.is_absolute() or directory.name != "hanhua-api-batches"
            or not re.fullmatch(r"[a-f0-9]{12,32}", current)
            or not re.fullmatch(r"[a-f0-9]{32}", config["scope_id"])):
        raise ValueError("汉化 API 批次设置无效，未发送请求。")
    key = hashlib.sha256(os.fsencode(os.path.normcase(str(work.resolve())))).hexdigest()
    from rm_text_review import _RETRY_RESULTS
    from workspace_api_positions import item_key
    stage = work / "重译检查"
    if stage.is_symlink() or stage.resolve().parent != work.resolve():
        raise ValueError("重译检查目录不在当前任务下。")

    def journals():
        for folder, name in ((work, "ManualTransFile.json"), (stage, _RETRY_RESULTS)):
            suffix = hashlib.sha256(name.encode("utf-8")).hexdigest()[:16]
            yield from folder.glob(".api-positions-*-" + suffix + ".json")

    candidates = {item_key("Japanese", text) for text in selected} if selected is not None else None
    held = set()
    # Hold through the last write, including the initial copy. A job lease
    # alone cannot serialize two different drafts sharing the same files.
    with _locked(directory / ("rpg-" + key + ".lock")):
        for path in journals():
            other = path.stem.split("-")[2]
            if not re.fullmatch(r"[a-f0-9]{12,32}", other) or other == current:
                continue
            ledger_path = directory / (other + ".json")
            if not ledger_path.is_file():
                continue  # An unrelated, imported document has no local request.
            ledger = json.loads(ledger_path.read_text(encoding="utf-8-sig"))
            if not ledger["unknown"] and ledger["received"] == ledger["saved"]:
                continue
            record = json.loads(path.read_text(encoding="utf-8-sig"))
            if record["scope"] != ledger["scope_id"] or ledger["job_id"] != other:
                continue
            if selected is not None or path.parent == stage:
                affected = _outstanding_items(record, ledger)
                if candidates is not None and candidates.isdisjoint(affected):
                    continue
            # A decision closes a row in the original job, but a reverted
            # edit or a moved speaker can make that text billable again here.
            from api_reconcile import table_review_current
            try:
                resolved = ("unknown" not in record["items"].values()
                            and table_review_current(source, dest, work, directory, ledger, path))
            except (KeyError, OSError, RuntimeError, TypeError, ValueError):
                resolved = False
            if not resolved:
                if selected is None and path.parent == stage:
                    # A missing key can reappear on extraction. A pre-merge
                    # table cannot tell us which lines the main run will send.
                    held.update(affected)
                else:
                    raise UnresolvedTable()
        yield held


def menu_branches(data_dir, locations, texts):
    """Bind a menu to its own action. Keep the shared raw extraction unchanged."""
    from rm_choice_review import inspect_choices
    choices = {}
    for text in texts:
        rows = locations.get(text, [])
        if any(row.get("kind") == "choice" for row in rows):
            choices[text] = [dict(row) for row in rows]
    inspect_choices(data_dir, choices)
    return choices


def location_matcher(pos, copy_data, choices=None, *, snapshot=None):
    """Compare the same evidence at review and before replacing locations.json."""
    from functools import cache
    from translation_memory import file_revision, fingerprint
    copied = None
    game_version = None

    @cache
    def review_inputs():
        if snapshot is not None:
            return snapshot
        from api_reconcile import _legacy_review
        return _legacy_review(pos.path.parent, copy_data)

    @cache
    def prior_copy():
        # Later writebacks can already contain the re-extracted map. Use
        # the reviewer's first preserved copy, never the newest by default.
        import re
        work = pos.path.parent
        if work.name == "重译检查":
            work = work.parent
        backups = work / "正文复核备份"
        if not backups.is_dir() or backups.resolve() != backups:
            return None
        first = min((p for p in backups.iterdir() if re.fullmatch(r"[0-9]{8}-[0-9]{6}-[0-9]{6}", p.name)),
                    default=None)
        if first and first.resolve() == first and first.is_dir():
            return first
        return None

    @cache
    def before_write(file):
        import rm_embed
        root = prior_copy()
        if not root or not file or Path(file).name != file:
            return {}
        path = root / file
        if not path.is_file() or path.resolve() != path:
            return {}
        locations = {}
        try:
            if file == "CommonEvents.json":
                rm_embed.extract_common(path, {}, locations)
            elif file.startswith("Map") and file.endswith(".json"):
                rm_embed.extract_map(path, {}, locations)
        except (OSError, ValueError, KeyError, IndexError, TypeError, AttributeError):
            return {}
        return locations

    @cache
    def prior_messages(file, owner):
        from rm_choice_review import _owner_commands
        from review_quality import _block
        commands = _owner_commands(review_inputs()[0], file, owner) or []
        return [(i, "\n".join(_block(commands, i)[1])) for i, command in enumerate(commands[:-1])
                if command.get("code") == 101 and commands[i + 1].get("code") == 401]

    def written_match(text, live):
        nonlocal game_version
        loc = live[0]
        if snapshot is None and loc["kind"] not in ("message", "speaker"):
            return False
        inputs = review_inputs()
        if not inputs:
            return False
        data_dir, table, review, overrides = inputs
        edits = overrides.get(text, [])
        if not edits and text not in review.get("global_locks", []) and text not in review.get("kept", []):
            return False
        edit = edits[0] if len(edits) == 1 else None
        origin = edit.get("example_origin") if edit else review.get("global_origins", {}).get(text)
        applied = edit.get("translation") if edit else table.get(text)
        # One of two translations can look unique after a speaker was removed.
        if not isinstance(origin, dict) or origin.get("text") != fingerprint([text, applied]):
            return False
        if game_version is None:
            game_version = fingerprint({p.name: file_revision(p) for p in data_dir.glob("*.json")})
        if origin.get("version") != game_version or not isinstance(applied, str):
            return False
        # A newer manual edit and a matching current copy can both follow
        # a moved line. They cannot establish its old occurrence by themselves.
        if loc["kind"] in ("message", "speaker") and before_write(loc["file"]).get(text) != live:
            return False
        written = copied.get(applied, [])
        # Preserve the old review path when the location already matches
        # exactly. Resuming, or accepting a translated context, needs the copy.
        if snapshot is not None and written == live:
            return True
        from api_review_proof import manual_at
        from rm_text_review import writable
        if (len(written) != 1 or not writable(text, applied) or text in review.get("kept", [])
                or edits and (not edit or not manual_at(text, loc, edit))):
            return False
        # Only the editor's own unchanged output can corroborate a translated
        # name or neighbor. Keep every other field of the original location.
        expected = (review.get("dest_hashes") or {}).get(loc["file"])
        if not expected or file_revision(copy_data / loc["file"]) != expected:
            return False
        if written == live:
            return True
        if loc["kind"] != "message":
            return False

        def rendered(value, kind, index, choice=None):
            if value in review.get("kept", []):
                return value
            for other in overrides.get(value, []):
                at = other.get("evidence") or {}
                if (at.get("file") == loc["file"] and at.get("owner") == loc["owner"]
                        and at.get("kind") == kind and at.get("index") == index and at.get("choice") == choice):
                    return value if other.get("keep") else other.get("translation")
            return table.get(value) or value

        expected_loc = dict(loc, speaker=rendered(loc["speaker"], "speaker", loc["index"]))
        if loc["before"] or "legacy_history" in loc:
            # The legacy digest also includes prior lines by other speakers.
            import rm_embed
            prior = [(i, s) for i, s in prior_messages(loc["file"], loc["owner"]) if i < loc["index"]][-2:]
            originals = [s for _, s in prior]
            if loc["before"] and originals[-len(loc["before"]):] != loc["before"]:
                return False
            if "legacy_history" in loc and rm_embed._history_id(loc["speaker"], originals) != loc["legacy_history"]:
                return False
            values = [rendered(s, "message", i) for i, s in prior]
            if loc["before"]:
                expected_loc["before"] = values[-len(loc["before"]):]
            if "legacy_history" in loc:
                expected_loc["legacy_history"] = rm_embed._history_id(expected_loc["speaker"], values)
        next_index = loc["index"] + 1 + loc["count"]
        expected_loc["following"] = [rendered(s, "message", next_index) for s in loc["following"]]
        expected_loc["after"] = [rendered(s, "choice", next_index, i) for i, s in enumerate(loc["after"])]
        return written == [expected_loc]

    def matches(key, text, saved, live):
        nonlocal copied
        if not isinstance(saved, list) or not saved or saved != live:
            return False
        state = pos.items.get(key)
        if state == "released" and len(live) != 1:
            return False  # Only a single occurrence can ever be released.
        evidence = choices.get(text, live) if choices else live
        if key in pos.evidence:
            return pos.evidence[key] == fingerprint(evidence)
        if state in ("unknown", "released"):
            # A local extraction may already have replaced the old list. A
            # request ID alone cannot establish who said each occurrence.
            if copied is None:
                import rm_embed
                copied = rm_embed.extract_game(copy_data)[1] if copy_data else {}
                if choices and copy_data:
                    copied.update(menu_branches(copy_data, copied, choices))
            if state == "unknown" and text not in copied and len(live) == 1 and copy_data:
                return written_match(text, live)
            return copied.get(text) == evidence
        return True

    return matches


def recorded_locations(work, *, submitting=()):
    previous = json.loads((work / "locations.json").read_text(encoding="utf-8-sig"))
    old = previous.get("locations") if isinstance(previous, dict) else None
    if not isinstance(old, dict):
        raise ValueError("缺少原位置。")
    if submitting and (work / "source.txt").is_file():
        import rm_embed
        source = Path((work / "source.txt").read_text(encoding="utf-8-sig").strip())
        data = rm_embed.find_data_dir(source)
        if data:
            old.update(menu_branches(data, old, submitting))
    return old


def verified_game_locations(work, data_dir, items, locations, copy_data):
    """Preserve the positions of lost requests, including those cleared for retry."""
    from workspace_api_positions import Positions, source_version
    config = json.loads(os.environ["HANHUA_API_BATCH"])
    pos = Positions(work, config["job_id"], config["scope_id"], "Japanese",
                    document="ManualTransFile.json", source_version=source_version(items))
    pending = {key for key, state in pos.items.items() if state in ("unknown", "released")}
    choices = menu_branches(data_dir, locations, items)
    submitted = locations | choices if choices else locations
    if not pending:
        return submitted
    old = recorded_locations(work)
    matches = location_matcher(pos, copy_data, choices)
    for text in items:
        key = pos.key(text)
        if key in pending and matches(key, text, old.get(text), locations.get(text)):
            pending.remove(key)
    if pending:
        raise ValueError("待核对的原文位置已变化。")
    return submitted


def check_released_batch(pos, work, batch, submitted):
    """Recheck immediately before a new reservation can overwrite its evidence."""
    released = [(text, pos.key(text)) for text in batch]
    released = [(text, key) for text, key in released if pos.items.get(key) == "released"]
    if not released:
        return
    import rm_embed
    source = Path((work / "source.txt").read_text(encoding="utf-8-sig").strip())
    data = rm_embed.find_data_dir(source)
    if not data:
        raise ValueError("原游戏不可用。")
    old = recorded_locations(work)
    live = rm_embed.extract_game(data)[1]
    copy_data = None
    if any(key not in pos.evidence for _, key in released):
        from api_reconcile import discover
        owner, dest = discover(work.resolve().parent.parent, source, pos.batch_job)
        if owner == work.resolve() and dest != source.resolve():
            copy_data = rm_embed.find_data_dir(dest)
    choices = menu_branches(data, live, (text for text, _ in released))
    matches = location_matcher(pos, copy_data, choices)
    for text, key in released:
        if (not matches(key, text, old.get(text), live.get(text))
                or submitted is not None and submitted.get(text) != choices.get(text, live.get(text))):
            raise ValueError("允许重试的原文位置已变化。")


def _binding(ledger, work):
    from translation_memory import file_revision, fingerprint
    return bytes.fromhex(fingerprint([
        "rpg-reply-v1", ledger["job_id"], ledger["session_id"], ledger["scope_id"],
        ledger["sent"], ledger["received"], ledger["saved"], ledger["unknown"],
        str(work.resolve()), file_revision(work / "source.txt"), file_revision(work / "locations.json")
    ]))


def preserve(lease, positions, dest, batch, data, quality):
    # The ordinary success path writes only the translation table. Never persist
    # provider envelopes, raw prompts, credentials or neighboring local text here.
    if (lease is None or not positions or not lease._group_open or dest.name != "ManualTransFile.json"
            or not (dest.parent / "source.txt").is_file() or not (dest.parent / "locations.json").is_file()
            or positions.path.parent.resolve() != dest.parent.resolve()):
        return False
    try:
        import win32crypt
        from rm_text_review import writable
        ledger = lease._read()
        if ledger["received"] <= ledger["saved"] or len(batch) != len(quality):
            return False
        rows = {positions.key(s): data[s] for s, result in zip(batch, quality)
                if result["source"] == s and result["state"] == "valid" and data[s] != s
                and writable(s, data[s])}
        if not rows:
            return False
        encrypted = win32crypt.CryptProtectData(json.dumps(rows, ensure_ascii=False).encode("utf8"),
            None, _binding(ledger, dest.parent), None, None, 1)
        path = lease.path.with_suffix(".pending")
        tmp = None
        try:
            with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as out:
                tmp = Path(out.name)
                out.write(encrypted)
                out.flush()
                os.fsync(out.fileno())
            os.replace(tmp, path)
        finally:
            if tmp is not None:
                tmp.unlink(missing_ok=True)
        return True
    except Exception:
        # Do not replace the original write failure with a diagnostic that
        # might contain a path or provider content.
        return False


def preview(ledger_path, work, rows):
    path = ledger_path.with_suffix(".pending")
    if not path.is_file() or path.is_symlink() or path.resolve().parent != ledger_path.parent.resolve():
        return None
    blob = path.read_bytes()
    result = dict(revision=hashlib.sha256(blob).hexdigest(), entries=[])
    try:
        import win32crypt
        from rm_text_review import writable
        ledger = json.loads(ledger_path.read_text("utf-8-sig"))
        _, decoded = win32crypt.CryptUnprotectData(blob, _binding(ledger, work), None, None, 1)
        recovered = json.loads(decoded)
        for row in rows:
            text = recovered.get(row["id"])
            if (row.get("received_unsaved") and row.get("can_manual") and not row["locked"]
                    and row["status"] == "unknown" and isinstance(row.get("location"), dict)
                    and isinstance(text, str) and text != row["source"] and writable(row["source"], text)):
                result["entries"].append(dict(id=row["id"], text=text))
    except Exception:
        # A corrupt copy can be discarded explicitly but never overwritten into the game.
        result["entries"] = []
    return result


def discard(ledger_path, revision):
    path = ledger_path.with_suffix(".pending")
    if (not path.is_file() or path.is_symlink()
            or hashlib.sha256(path.read_bytes()).hexdigest() != revision):
        raise ValueError("暂存译文已变化，请重新核对。")
    path.unlink()
