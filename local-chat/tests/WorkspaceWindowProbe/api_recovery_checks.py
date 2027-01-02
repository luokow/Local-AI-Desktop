"""Join the private receiver journal with session IDs, usage entries and actual files."""
from __future__ import annotations

from collections import Counter
from datetime import datetime, timedelta
import json
import os
from pathlib import Path
import re

from api_recovery_receiver import IMAGE_PROMPT, KEYS, MODELS, VIDEO_PROMPT, digest, require


def read(path):
    """Short, delete-sharing read. Do not manufacture a failure in atomic replacement."""
    if os.name != "nt":
        return json.loads(path.read_bytes())
    import win32file
    import win32con
    import pywintypes
    try:
        handle = win32file.CreateFile(str(path), win32con.GENERIC_READ,
                                      win32con.FILE_SHARE_READ | win32con.FILE_SHARE_WRITE | win32con.FILE_SHARE_DELETE,
                                      None, win32con.OPEN_EXISTING, 0, None)
        try:
            size = win32file.GetFileSize(handle)
            require(0 < size <= 16 * 1024 * 1024, "history.size")
            raw = win32file.ReadFile(handle, size)[1]
        finally:
            handle.Close()
    except pywintypes.error as exc:
        raise OSError(exc.winerror, "private history not readable") from exc
    return json.loads(raw)


def active(data, kind):
    doc = read(data / f"{kind}-sessions.json")
    prop, name = ("active_id", "Id") if kind == "hanhua" else ("activeId", "id")
    matches = [s for s in doc["sessions"] if s.get(name) == doc[prop]]
    require(len(matches) == 1, kind + ".active")
    return matches[0]


def guid(value):
    return isinstance(value, str) and re.fullmatch("[0-9a-f]{32}", value) is not None


def time_of(value):
    require(isinstance(value, str), "time.missing")
    moment = datetime.fromisoformat(value)
    require(moment.tzinfo is not None, "time.zone")
    return moment


def at_request(data, op, phase):
    """Read only what was already durable when the peer received this exact request."""
    if op == "translation":
        files = list((data / "hanhua-api-batches").glob("*.json"))
        require(len(files) == 1, "translation.reserve.count")
        row = read(files[0])
        return {key: row[key] for key in ("job_id", "session_id", "scope_id", "limit", "sent", "received", "saved", "unknown")}
    kind = "image" if op == "image" else "video"
    row = active(data, kind)
    owner = dict(id=row["id"], scope=row["apiScopeId"])
    if kind == "image":
        require(row["state"] == "Running" and row.get("apiSubmissionStartedAt")
                and not row.get("apiResponseReceivedAt"), "image.dispatch-marker")
        owner.update(batch=row.get("batchId"), index=row["batchIndex"], size=row["batchSize"],
                     parent=row.get("parentId"), start=row["apiSubmissionStartedAt"])
    else:
        pending = row["apiPending"]
        require(pending["request"]["sessionId"] == owner["id"], "video.dispatch-owner")
        owner.update(task=pending.get("taskId"), submitted=pending["submittedAt"],
                     checked=pending.get("lastCheckedAt"))
    return owner


def check_usage(data, peer):
    """One row per transport attempt. A successful response is not proof of a saved file."""
    expected, observed = Counter(), Counter()
    for event in peer.records():
        op = event["op"]
        if op not in ("image", "video", "query"):
            continue
        marker = event["owner"]
        response = event["reply"]
        expected[(3 if op == "image" else 1, marker["scope"], marker["id"], op == "query",
                  int(response not in ("403", "drop-after-read")), int(response == "drop-after-read"),
                  int(response == "403"), 403 if response == "403" else None)] += 1
    for path in (data / "api-usage").glob("*.json"):
        r = read(path)
        require(r["Attempted"] == 1 and not r["Trial"] and guid(r["ServiceId"]), "usage.identity")
        require(all(r.get(field) is None for field in ("ProviderCost", "PromptTokens", "CompletionTokens")),
                "usage.missing-is-not-zero")
        observed[(r["Workspace"], r["ScopeId"], r["SessionId"], r["Query"], r["Received"], r["Unknown"],
                  r["Rejected"], r["HttpStatus"])] += 1
    require(observed == expected, "usage.attempts-or-outcome")
    return dict(attempted=observed.total(), received=sum(k[4] * n for k, n in observed.items()),
                unknown=sum(k[5] * n for k, n in observed.items()),
                rejected=sum(k[6] * n for k, n in observed.items()),
                queries=sum(n for k, n in observed.items() if k[3]))


def status_counts(status, rejected=False):
    """Fail on a contradictory 403 notice even if the accounting ledger is correct."""
    require(all(re.search(pattern, status, re.I) for pattern in (
        r"3\s*/\s*4", r"(已完成记录|Completed records)\s*2\b",
        r"(本张已收响应但未确认保存|response received but not confirmed saved)\s*0\b",
        r"(未发送|not sent)\s*1\b")), "ImageStatus.breakdown")
    if rejected:
        require(("拒绝" in status or "denied" in status.lower() or "rejected" in status.lower())
                and not re.search(r"(?:结果未知|outcome unknown)\s*[1-9]", status, re.I),
                "ImageStatus.rejection-labelled-unknown")
    else:
        require(re.search(r"(结果未知|outcome unknown)\s*1\b", status, re.I), "ImageStatus.breakdown")


def check_images(data, peer, step, *, continuation=None):
    """'full' is the independent success batch used for video; 'done' is a 3+1 recovery."""
    peer.clean()
    doc = read(data / "image-sessions.json")
    rows = {s["id"]: s for s in doc["sessions"]}
    require(len(rows) == len(doc["sessions"]), "image.duplicate-id")
    events = peer.records("image")
    count = 4 if step in ("full", "done") else 3
    require(len(events) == count and [r["slot"] for r in events] == list(range(1, count + 1)), "image.count")
    ids = [r["owner"]["id"] for r in events]
    require(len(set(ids)) == count and all(guid(key) and key in rows for key in ids), "image.request-owner")
    batch, scope = ids[0], events[0]["owner"]["scope"]
    require(guid(scope), "image.scope")
    actual = {key for key, row in rows.items() if row.get("batchId") == batch}
    require(actual == set(ids[:4 if step == "full" else 3]), "image.original-batch")
    require({key for key, row in rows.items() if row["state"] != "Draft"} == set(ids), "image.other-tasks")
    linked = rows[ids[2]].get("unsentContinuationId") if step == "prepared" else None
    require(not any(r["state"] == "Draft" and r["id"] != linked
                    and (r.get("apiScopeId") == scope or r.get("parentId") in ids) for r in rows.values()),
            "image.extra-continuation")
    files = {}
    for slot, event in enumerate(events, 1):
        marker = event["owner"]
        row = rows[ids[slot - 1]]
        resumed = slot == 4 and step == "done"
        group = (None, 1, 1) if resumed else (batch, slot, 4)
        require((row.get("batchId"), row["batchIndex"], row["batchSize"]) == group
                and (marker["batch"], marker["index"], marker["size"]) == group, "image.wrong-slot")
        require(marker["scope"] == row["apiScopeId"] == scope and row["prompt"] == IMAGE_PROMPT
                and MODELS["image"] in row["apiReceipt"], "image.submission")
        require(row["apiSubmissionStartedAt"] == marker["start"]
                and time_of(marker["start"]) <= time_of(event["utc"]) + timedelta(seconds=1), "image.dispatch-time")
        path = data / "generated-images" / (row["id"] + ".png")
        if slot == 3 and step != "full":
            require(event["reply"] == ("403" if peer.case == "image-rejected" else "drop-after-read"),
                    "image.wrong-interruption")
            require(row["state"] in ("Failed", "Interrupted", "Cancelled") and not row.get("result")
                    and not path.exists() and not row.get("apiResponseReceivedAt"), "image.unknown-rewritten")
            continue
        require(row["state"] == "Completed" and time_of(row["apiResponseReceivedAt"]) >= time_of(marker["start"]),
                "image.not-completed")
        require(path.is_file() and path.resolve().parent == (data / "generated-images").resolve(), "image.file")
        actual_hash = digest(path.read_bytes())
        require(actual_hash == row["result"]["sha256"].lower() == event["sha256"] == digest(peer.images[slot - 1]),
                "image.wrong-pixels")
        files[row["id"]] = actual_hash
    require({file.stem for file in (data / "generated-images").glob("*.png")} == set(files), "image.extra-file")
    if step != "full":
        third = rows[ids[2]]
        key = third.get("unsentContinuationId")
        if step in ("done", "prepared"):
            require(key in rows and key not in ids[:3] and (not continuation or key == continuation),
                    "image.continuation-link")
            next_row = rows[key]
            require(next_row.get("parentId") == ids[2] and next_row.get("apiScopeId") == scope
                    and next_row.get("draftApiQuality") == third.get("apiQuality")
                    and next_row["draftSettings"] == third["settings"], "image.continuation-origin")
            if step == "prepared":
                require(doc["activeId"] == key and next_row["state"] == "Draft" and next_row["draftCount"] == 1
                        and next_row["draft"] == IMAGE_PROMPT and not next_row.get("apiSubmissionStartedAt"),
                        "image.continuation-review")
            else:
                require(key == ids[3] and events[-1]["phase"] == "resume" and events[-1]["owner"]["parent"] == ids[2],
                        "image.wrong-fourth")
        else:
            require(not key and doc["activeId"] == ids[2], "image.automatic-continuation")
    else:
        key = None
    preserved = [{field:rows[i].get(field) for field in ("id", "state", "apiReceipt", "apiSubmissionStartedAt",
                  "apiResponseReceivedAt", "error", "result", "prompt", "settings", "batchId",
                  "batchIndex", "batchSize")} for i in ids[:3]]
    return dict(ids=ids, active=doc["activeId"], scope=scope, batch=batch, files=files,
                originalSha256=digest(json.dumps(preserved, sort_keys=True).encode()),
                continuation=key, usage=check_usage(data, peer))


def check_video_request(request, owner, scope, path, sha, event):
    require(request["sessionId"] == owner and MODELS["video"] in request["apiReceipt"]
            and VIDEO_PROMPT in request["prompt"] and not request.get("origin"), "video.request-owner")
    origin = request["apiOrigin"]
    require(origin["scopeId"] == scope and origin["editor"]["text"] == VIDEO_PROMPT
            and {Path(k): v.lower() for k, v in origin["mediaHashes"].items()} == {path: sha},
            "video.request-source")
    media = request["media"]
    require(media["mode"] in (1, "FirstFrame", "firstFrame") and Path(media["firstFramePath"]) == path
            and not any(media.get(key) for key in ("lastFramePath", "referenceImagePath", "referenceImagePaths",
                                                   "referenceAudioPaths", "referenceVideoPaths")), "video.inactive-reference")
    require(event["sourceSha256"] == sha and event["mediaCount"] == 1 and event["role"] == "first_frame",
            "video.wire-source")
    require(event["promptSha256"] == digest(request["prompt"].encode()), "video.wire-prompt")


def check_pending(data, peer, owner, scope, frame, sha):
    peer.clean()
    row = active(data, "video")
    require(row["id"] == owner and row["apiScopeId"] == scope
            and not row.get("lastOutputPath") and not row.get("versions"), "video.pending-owner")
    require(not list((data / "video-clips").glob("*.mp4")), "video.premature-file")
    pending = row["apiPending"]
    posts, queries = peer.records("video"), peer.records("query")
    require(len(posts) == 1 and queries and not peer.records("download"), "video.pre-close-counts")
    post, last = posts[0], queries[-1]
    require(post["phase"] == "submit" and post["owner"]["task"] is None and post["owner"]["id"] == owner
            and post["owner"]["scope"] == scope and post["taskId"] == peer.task_id, "video.pre-post")
    require(pending["taskId"] == peer.task_id and pending["target"]["scopeId"] == scope
            and pending["target"]["model"] == MODELS["video"] and pending["target"]["endpoint"] == peer.base + "/api/v1/services/aigc/video-generation/video-synthesis",
            "video.pending-target")
    check_video_request(pending["request"], owner, scope, frame, sha, post)
    plan = pending["plan"]
    require({**plan, "prompt_extend": False} == post["parameters"], "video.pending-plan")
    submitted = pending["submittedAt"]
    require(submitted == post["owner"]["submitted"] and pending["lastCheckedAt"] == last["owner"]["checked"],
            "video.changed-clock")
    for query in queries:
        require(query["phase"] == "submit" and query["reply"] == "RUNNING"
                and query["taskId"] == query["owner"]["task"] == peer.task_id
                and query["owner"]["id"] == owner and query["owner"]["scope"] == scope
                and query["owner"]["submitted"] == submitted, "video.query-identity")
        require(time_of(submitted) <= time_of(query["owner"]["checked"]) <= time_of(query["utc"]) + timedelta(seconds=1),
                "video.query-time")
    return dict(id=owner, task=peer.task_id, scope=scope, submitted=submitted, checked=pending["lastCheckedAt"],
                expires=(time_of(submitted) + timedelta(hours=24)).isoformat(), linkExpiry=None,
                requestSha256=digest(json.dumps(pending["request"], sort_keys=True).encode()),
                usage=check_usage(data, peer))


def check_deadline(text, pending):
    """The UI formats local times to the minute. Do not conflate ID expiry with URL expiry."""
    require(pending["task"] in text and ("不重新提交" in text or "does not submit again" in text),
            "VideoJobStatus.identity")
    require(("结果链接自成功后另计 24 小时" in text and "具体到期时间未知" in text and "尚未保存成片" in text)
            or ("separate 24-hour lifetime" in text and "expiry is unknown" in text and "not saved yet" in text),
            "VideoJobStatus.link-expiry")
    # .NET's short date varies with Windows culture even when the app language is forced.
    moments = re.findall(r"(\d{1,4})[./年-](\d{1,2})[./月-](\d{1,4})日?\s*(上午|下午)?\s*(\d{1,2}):(\d\d)(?:\s*([AP]M))?", text, re.I)
    require(len(moments) == 3, "VideoJobStatus.three-local-times")
    for (a, b, c, prefix, hour, minute, part), name in zip(moments, ("submitted", "checked", "expires")):
        dt = time_of(pending[name]).astimezone()
        y, m, d = dt.year, dt.month, dt.day
        hh = int(hour) % 12 + (12 if part.upper() == "PM" or prefix == "下午" else 0) if part or prefix else int(hour)
        require((int(a), int(b), int(c)) in ((y, m, d), (m, d, y), (d, m, y))
                and (hh, int(minute)) == (dt.hour, dt.minute), "VideoJobStatus." + name)


def check_clip(data, peer, pending, frame, sha):
    peer.clean()
    owner, scope, task = pending["id"], pending["scope"], pending["task"]
    posts, queries, downloads = peer.records("video"), peer.records("query"), peer.records("download")
    require(len(posts) == len(downloads) == 1 and len(queries) == pending["usage"]["queries"] + 1,
            "video.duplicate-or-missing")
    query = queries[-1]
    require(task == peer.task_id == downloads[0]["taskId"] == posts[0]["taskId"]
            and all(q["taskId"] == q["owner"]["task"] == task and q["owner"]["id"] == owner
                    and q["owner"]["scope"] == scope for q in queries), "video.wrong-query")
    require(query["phase"] == downloads[0]["phase"] == "resume" and query["reply"] == "SUCCEEDED"
            and not downloads[0]["authenticated"] and query["seq"] < downloads[0]["seq"]
            and query["owner"]["submitted"] == pending["submitted"]
            and time_of(query["owner"]["checked"]) > time_of(pending["checked"]), "video.resume-order")
    doc = read(data / "video-sessions.json")
    row = active(data, "video")
    require(row["id"] == owner and row["apiScopeId"] == scope and not row.get("apiPending")
            and len(row.get("versions", [])) == 1, "video.completed-owner")
    clip = row["versions"][0]
    require(clip["id"] == row["selectedVersionId"] and clip["promptId"] == f"api-{scope}-{task}",
            "video.completed-id")
    request = clip["request"]
    check_video_request(request, owner, scope, frame, sha, posts[0])
    require(digest(json.dumps(request, sort_keys=True).encode()) == pending["requestSha256"], "video.changed-request")
    path = Path(clip["outputPath"])
    require(path == Path(row["lastOutputPath"]) and path.is_absolute() and path.parent == data / "video-clips"
            and path.resolve().is_relative_to(data.resolve()) and re.fullmatch(r"api-[0-9a-f]{32}\.mp4", path.name),
            "video.output-path")
    require(list((data / "video-clips").glob("*.mp4")) == [path] and path.is_file()
            and digest(path.read_bytes()) == digest(peer.clip) == downloads[0]["sha256"] == clip["outputSha256"].lower(),
            "video.output-bytes")
    for other in doc["sessions"]:
        if other["id"] != owner:
            require(not other.get("apiPending") and not other.get("lastOutputPath") and not other.get("versions"),
                    "video.neighbor")
    require(digest(frame.read_bytes()) == sha, "video.source-changed")
    return dict(owner=owner, task=task, version=clip["id"], filename=path.name, sha256=digest(peer.clip),
                lastLookup=query["owner"]["checked"], usage=check_usage(data, peer))


def check_no_leaks(root, peer):
    forbidden = [*KEYS.values(), peer.ticket, "PRIVATE-REJECTION-CANARY"]
    for path in root.rglob("*"):
        if path.is_file() and path.suffix.lower() in (".json", ".jsonl", ".txt", ".bin", ".log"):
            raw = path.read_bytes()
            require(not any(text.encode(encoding) in raw for text in forbidden for encoding in ("utf-8", "utf-16le")),
                    "persistence.secret-or-untrusted-error")
