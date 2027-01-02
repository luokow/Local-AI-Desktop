"""Exercise the same receiver and acceptance checks as the desktop path, without WinUI."""
from base64 import b64decode, b64encode
from copy import deepcopy
import http.client
from io import BytesIO
import json
from pathlib import Path

from PIL import Image

from api_recovery_receiver import (
    BATCH, IMAGE, IMAGE_PROMPT, KEYS, MODELS, TARGETS, TRANSLATE, VIDEO, VIDEO_PROMPT,
    digest, put, receiver, require, source_batch,
)


def send(peer, path, body=None, key="A"):
    connection = http.client.HTTPConnection("127.0.0.1", int(peer.address.split(":")[1]), timeout=5)
    headers = {"Content-Type": "application/json"}
    if key:
        headers["Authorization"] = "Bearer " + KEYS[key]
    if path == VIDEO:
        headers["X-DashScope-Async"] = "enable"
    try:
        connection.request("GET" if body is None else "POST", path,
                           None if body is None else json.dumps(body).encode("utf-8"), headers)
        try:
            response = connection.getresponse()
        except http.client.RemoteDisconnected:
            return "EOF", None
        content = response.read()
        return response.status, (content if response.getheader("Content-Type") == "video/mp4" else json.loads(content))
    finally:
        connection.close()


def video_body(peer, index=3, quality=96):
    result = BytesIO()
    with Image.open(BytesIO(peer.images[index - 1])) as frame:
        frame.save(result, "JPEG", quality=quality)
    picture = {"type": "first_frame", "url": "data:image/jpeg;base64," + b64encode(result.getvalue()).decode()}
    return dict(model=MODELS["video"], input=dict(prompt=VIDEO_PROMPT, media=[picture]),
                parameters=dict(resolution="480P", ratio="16:9", duration=5, audio=True, seed=-1, prompt_extend=False))


def translation_body(slot):
    return {"model": MODELS["hanhua"], "translation_options": {"source_lang": "Japanese", "target_lang": "Chinese"},
            "messages": [{"role": "user", "content": json.dumps(source_batch(slot), ensure_ascii=False)}]}


def test_receiver(out):
    summary = {"type": "loopback HTTP only", "cases": {}, "refused": []}
    image = dict(model=MODELS["image"], prompt=IMAGE_PROMPT, size="1024x1024", n=1)

    def refused(peer, code, *args):
        before = len(peer.records("unexpected"))
        status, _ = send(peer, *args)
        bad = peer.records("unexpected")
        require(status == 400 and len(bad) == before + 1 and bad[-1]["reason"] == code, "selftest." + code)
        summary["refused"].append(code)

    for case in ("image", "image-rejected", "video", "hanhua", "hanhua-rejected"):
        folder = out / case
        folder.mkdir()
        results = []
        with receiver(case, folder) as peer:
            peer.set_phase("initial")
            if case.startswith("hanhua"):
                for n in range(1, 8 if case.endswith("rejected") else 11):
                    if n == 8:
                        peer.set_phase("resume")
                    status, body = send(peer, TRANSLATE, translation_body(n))
                    results.append(status)
                    if n != 7:
                        values = json.loads(body["choices"][0]["message"]["content"])
                        require(values == list(TARGETS[(n - 1) * BATCH:n * BATCH]), "selftest.translation.reply")
                require(results[6] == (403 if case.endswith("rejected") else "EOF"), "selftest.translation.interrupt")
            else:
                for n in range(1, 4 if case.endswith("rejected") else 5):
                    if n == 4 and case == "image":
                        peer.set_phase("resume")
                    status, body = send(peer, IMAGE, image)
                    results.append(status)
                    if n != 3 or case == "video":
                        require(status == 200 and b64decode(body["data"][0]["b64_json"]) == peer.images[n - 1],
                                "selftest.image.reply")
                if case != "video":
                    require(results[2] == (403 if case.endswith("rejected") else "EOF"), "selftest.image.interrupt")
                else:
                    peer.set_phase("submit")
                    # Keep the initial compression-edge false positive as an independent control.
                    status, receipt = send(peer, VIDEO, video_body(peer, quality=90), "B")
                    require(status == 200 and receipt["output"]["task_id"] == peer.task_id, "selftest.video.id")
                    require(send(peer, peer.query_path, None, "B")[1]["output"]["task_status"] == "RUNNING",
                            "selftest.video.running")
                    peer.set_phase("resume")
                    job = send(peer, peer.query_path, None, "B")[1]["output"]
                    require(job["task_id"] == peer.task_id and job["task_status"] == "SUCCEEDED"
                            and job["video_url"] == peer.base + peer.download_path, "selftest.video.completed")
                    status, clip = send(peer, peer.download_path, None, None)
                    require(status == 200 and digest(clip) == digest(peer.clip), "selftest.video.bytes")
                    require(peer.counts() == {"image": 4, "video": 1, "query": 2, "download": 1}, "selftest.video.counts")
        peer.clean()
        summary["cases"][case] = dict(counts=peer.counts(), batchHttp=results)
        raw = (folder / "receiver.jsonl").read_text(encoding="utf-8")
        require([json.loads(line) for line in raw.splitlines()] == peer.records(), "selftest.journal")
        require(not any(value in raw for value in (*KEYS.values(), IMAGE_PROMPT, VIDEO_PROMPT, peer.ticket,
                                                   peer.base, source_batch(1)[0], "PRIVATE-REJECTION-CANARY")),
                "selftest.unredacted")

    with receiver("video") as peer:
        refused(peer, "image.unapproved-request", IMAGE, image)
        peer.set_phase("initial")
        refused(peer, "http.wrong-key", IMAGE, image, "B")
        refused(peer, "image.body", IMAGE, {**image, "n": 4})
        for _ in range(4):
            require(send(peer, IMAGE, image)[0] == 200, "selftest.video.seed")
        peer.set_phase("submit")
        wrong = video_body(peer, 2)
        refused(peer, "video.media.not-third", VIDEO, wrong, "B")
        bad_role = video_body(peer)
        bad_role["input"]["media"][0]["type"] = "reference_image"
        refused(peer, "video.media.role", VIDEO, bad_role, "B")
        doubled = video_body(peer)
        doubled["input"]["media"] += wrong["input"]["media"]
        refused(peer, "video.media.count", VIDEO, doubled, "B")
        smuggled = video_body(peer)
        smuggled["input"]["prompt"] += " " + wrong["input"]["media"][0]["url"]
        refused(peer, "video.input", VIDEO, smuggled, "B")
        extra = video_body(peer)
        img = extra["input"]["media"][0]
        prefix, data = img["url"].split(",", 1)
        tail = b64decode(wrong["input"]["media"][0]["url"].split(",", 1)[1])
        img["url"] = prefix + "," + b64encode(b64decode(data) + tail).decode()
        refused(peer, "video.media.trailing", VIDEO, extra, "B")
        require(send(peer, VIDEO, video_body(peer), "B")[0] == 200, "selftest.video.submit")
        refused(peer, "video.duplicate-or-unapproved", VIDEO, video_body(peer), "B")
        refused(peer, "video.wrong-task", peer.query_path + "-foreign", None, "B")
        peer.set_phase("idle")
        refused(peer, "video.unapproved-query", peer.query_path, None, "B")
        peer.set_phase("resume")
        require(send(peer, peer.query_path, None, "B")[0] == 200, "selftest.video.query")
        refused(peer, "video.download.auth", peer.download_path, None, "B")
        require(send(peer, peer.download_path, None, None)[1] == peer.clip, "selftest.video.public")
        refused(peer, "video.unexpected-download", peer.download_path, None, None)
    with receiver("hanhua") as peer:
        peer.set_phase("initial")
        for n in range(1, 8):
            require(send(peer, TRANSLATE, translation_body(n))[0] == (200 if n < 7 else "EOF"), "selftest.mt.initial")
        refused(peer, "translation.unapproved-request", TRANSLATE, translation_body(8))
        peer.set_phase("resume")
        refused(peer, "translation.wrong-items", TRANSLATE, translation_body(7))
        changed = translation_body(8)
        changed["messages"][0]["content"] = json.dumps(source_batch(8)[::-1])
        refused(peer, "translation.wrong-items", TRANSLATE, changed)
        require(send(peer, TRANSLATE, translation_body(8))[0] == 200, "selftest.mt.resume")
    put(out / "loopback.json", summary)
    return summary


def test_checkpoints(out):
    """Deliver real loopback bytes into synthetic histories and try falsified neighbors."""
    from datetime import datetime, timedelta, timezone
    from api_recovery_checks import (at_request, check_clip, check_deadline, check_images, check_no_leaks,
                                     check_pending, read, status_counts)
    from api_recovery_receiver import now
    from api_recovery_hanhua import check_delta, key, RELEASE, PRESERVE
    summary = {"type": "constructed private histories, live HTTP, no WinUI", "passed": [], "blocked": []}

    def block(code, check):
        try:
            check()
        except AssertionError as exc:
            require(str(exc) == code, "selftest.wrong-guard " + code + " " + str(exc))
            summary["blocked"].append(code)
            return
        raise AssertionError("selftest.false-pass " + code)

    def alter(file, change, code, check):
        original = file.read_bytes()
        altered = read(file)
        change(altered)
        put(file, altered)
        try:
            block(code, check)
        finally:
            file.write_bytes(original)

    for case in ("image", "image-rejected", "video"):
        folder = out / ("state-" + case)
        data = folder / "data"
        usage, files, videos = data / "api-usage", data / "generated-images", data / "video-clips"
        for path in (usage, files, videos):
            path.mkdir(parents=True)
        book = data / "image-sessions.json"
        images = dict(activeId=None, sessions=[])
        rows = images["sessions"]
        ids = [str(i)*32 for i in range(1, 5)]
        scope, video_scope = "a"*32, "b"*32

        def record(event):
            who = event["owner"]
            denied, lost = event["reply"] == "403", event["reply"] == "drop-after-read"
            put(usage / (str(event["seq"]) + ".json"),
                dict(Workspace=3 if event["op"] == "image" else 1, ScopeId=who["scope"], ServiceId="c"*32,
                     SessionId=who["id"], Attempted=1, Received=int(not denied and not lost), Trial=False,
                     Unknown=int(lost), Rejected=int(denied), Query=event["op"] == "query",
                     HttpStatus=403 if denied else None))

        with receiver(case, folder, lambda op, phase: at_request(data, op, phase)) as peer:
            peer.set_phase("initial")
            full = case == "video"
            for n in range(1, 4 if case.endswith("rejected") else 5):
                resumed = n == 4 and not full
                current = dict(id=ids[n-1], state="Draft", draft=IMAGE_PROMPT, apiScopeId=scope, draftCount=1,
                               draftSettings=dict(width=1024, height=1024), parentId=ids[2] if resumed else None)
                images["activeId"] = current["id"]
                rows.append(current)
                if resumed:
                    rows[2].update(unsentContinuationId=ids[3])
                    put(book, images)
                    check_images(data, peer, "prepared")
                    alter(book, lambda d: d["sessions"].append({**d["sessions"][3], "id":"e"*32}),
                          "image.extra-continuation", lambda: check_images(data, peer, "prepared"))
                    alter(book, lambda d: d["sessions"][3].update(draftCount=2), "image.continuation-review",
                          lambda: check_images(data, peer, "prepared"))
                    peer.set_phase("resume")
                current.update(state="Running", batchIndex=1 if resumed else n, batchSize=1 if resumed else 4,
                               batchId=None if resumed else ids[0], prompt=IMAGE_PROMPT, apiSubmissionStartedAt=now(),
                               apiReceipt=MODELS["image"], settings=dict(width=1024, height=1024))
                put(book, images)
                status, body = send(peer, IMAGE, dict(model=MODELS["image"], prompt=IMAGE_PROMPT, size="1024x1024", n=1))
                peer.clean()
                record(peer.records()[-1])
                if status == 200:
                    binary = b64decode(body["data"][0]["b64_json"])
                    (files / (current["id"] + ".png")).write_bytes(binary)
                    current.update(state="Completed", apiResponseReceivedAt=now(), result=dict(sha256=digest(binary)))
                else:
                    current.update(state="Failed")
                put(book, images)
                if n == 3 and not full:
                    check_images(data, peer, "broken")
                    alter(book, lambda d: d["sessions"][2].update(apiResponseReceivedAt=now()),
                          "image.unknown-rewritten", lambda: check_images(data, peer, "broken"))
                    if case == "image-rejected":
                        alter(usage / "3.json", lambda d: d.update(Unknown=1, Rejected=0),
                              "usage.attempts-or-outcome", lambda: check_images(data, peer, "broken"))
                        summary["passed"].append("403 classified separately")
                if resumed:
                    verify_image = lambda: check_images(data, peer, "done", continuation=ids[3])
                    verify_image()
                    alter(book, lambda d: d["sessions"][3].update(parentId=ids[1]), "image.continuation-origin", verify_image)
                    alter(book, lambda d: d["sessions"][3].update(batchId=ids[0]), "image.original-batch", verify_image)
                    alter(usage / "4.json", lambda d: d.update(ProviderCost=0), "usage.missing-is-not-zero", verify_image)
                    path = files / (ids[0] + ".png")
                    path.write_bytes(peer.images[1])
                    block("image.wrong-pixels", verify_image)
                    path.write_bytes(peer.images[0])
                    verify_image()
                    summary["passed"].append("three plus linked fourth with preserved files")
            if not full:
                continue
            check_images(data, peer, "full")
            second, third = [files / (i + ".png") for i in ids[1:3]]
            sha = digest(third.read_bytes())
            video = data / "video-sessions.json"
            owner = "d"*32
            peer.set_phase("submit")
            request = dict(sessionId=owner, apiReceipt=MODELS["video"], prompt=VIDEO_PROMPT,
                           apiOrigin=dict(editor=dict(text=VIDEO_PROMPT), mediaHashes={str(third): sha}, scopeId=video_scope),
                           media=dict(mode=1, firstFramePath=str(third)))
            body = video_body(peer)
            plan = {k:v for k,v in body["parameters"].items() if k != "prompt_extend"}
            submitted = (datetime.now(timezone.utc) - timedelta(minutes=7)).isoformat()
            task = dict(request=request, plan=plan, submittedAt=submitted, target=dict(
                model=MODELS["video"], scopeId=video_scope, endpoint=peer.base + VIDEO))
            row = dict(id=owner, apiPending=task, apiScopeId=video_scope)
            sessions = dict(activeId=owner, sessions=[row, dict(id="separate", draftPrompt="untouched")])
            put(video, sessions)
            status, result = send(peer, VIDEO, body, "B")
            require(status == 200, "selftest.video-submit")
            record(peer.records()[-1])
            task.update(taskId=result["output"]["task_id"], lastCheckedAt=now())
            put(video, sessions)
            require(send(peer, peer.query_path, None, "B")[0] == 200, "selftest.pre-query")
            record(peer.records()[-1])
            verify_pending = lambda: check_pending(data, peer, owner, video_scope, third, sha)
            pending = verify_pending()
            def pending_of(doc):
                return doc["sessions"][0]["apiPending"]
            alter(video, lambda d: pending_of(d).update(taskId="other"), "video.pending-target", verify_pending)
            alter(video, lambda d: pending_of(d)["request"]["media"].update(referenceImagePaths=[str(second)]),
                  "video.inactive-reference", verify_pending)
            alter(video, lambda d: pending_of(d)["plan"].update(duration=6), "video.pending-plan", verify_pending)
            alter(video, lambda d: pending_of(d).update(lastCheckedAt=submitted), "video.changed-clock", verify_pending)
            def local(name):
                return datetime.fromisoformat(pending[name]).astimezone().strftime("%Y/%m/%d %H:%M")
            text = f"原任务 {peer.task_id} 查询只取回结果，不重新提交。{local('submitted')}，{local('checked')}，{local('expires')}。"
            text += "结果链接自成功后另计 24 小时，具体到期时间未知。尚未保存成片。"
            check_deadline(text, pending)
            block("VideoJobStatus.expires", lambda: check_deadline(text.replace(local("expires"), local("checked")), pending))
            block("VideoJobStatus.link-expiry", lambda: check_deadline(text.replace("具体到期时间未知", "已知"), pending))
            block("VideoJobStatus.identity", lambda: check_deadline(text.replace(peer.task_id, "other"), pending))
            peer.set_phase("resume")
            task.update(lastCheckedAt=now())
            put(video, sessions)
            status, result = send(peer, peer.query_path, None, "B")
            require(result["output"]["task_status"] == "SUCCEEDED", "selftest.clip-query")
            record(peer.records()[-1])
            status, clip = send(peer, peer.download_path, None, None)
            require(status == 200, "selftest.clip-download")
            output = videos / ("api-" + "e"*32 + ".mp4")
            output.write_bytes(clip)
            row.pop("apiPending")
            version = dict(id="f"*32, outputPath=str(output), outputSha256=digest(clip),
                           promptId=f"api-{video_scope}-{peer.task_id}", request=request)
            row.update(versions=[version], selectedVersionId=version["id"], lastOutputPath=str(output))
            put(video, sessions)
            verify_clip = lambda: check_clip(data, peer, pending, third, sha)
            verify_clip()
            alter(video, lambda d: d["sessions"][0]["versions"][0].update(promptId="foreign-id"),
                  "video.completed-id", verify_clip)
            alter(video, lambda d: d["sessions"][1].update(lastOutputPath=str(output)), "video.neighbor", verify_clip)
            alter(video, lambda d: d["sessions"][0]["versions"][0]["request"].update(prompt="other " + VIDEO_PROMPT),
                  "video.wire-prompt", verify_clip)
            alter(video, lambda d: d["sessions"][0]["versions"][0]["request"].update(resumeRequested=True),
                  "video.changed-request", verify_clip)
            alter(video, lambda d: d["sessions"][0].update(download=peer.download_path), "persistence.secret-or-untrusted-error",
                  lambda: check_no_leaks(folder, peer))
            output.write_bytes(clip[:-7])
            block("video.output-bytes", verify_clip)
            output.write_bytes(clip)
            verify_clip()
            check_no_leaks(folder, peer)
            summary["passed"].append("pending ID, clock, query, version identity and unique clip bytes")
        peer.clean()
    notice = "第 3/4 张 已完成记录 2，本张已收响应但未确认保存 0，结果未知 1，未发送 1。"
    status_counts(notice)
    status_counts(notice.replace("结果未知 1", "拒绝 1，结果未知 0"), True)
    block("ImageStatus.breakdown", lambda: status_counts(notice.replace("未发送 1", "未发送 2")))
    block("ImageStatus.rejection-labelled-unknown", lambda: status_counts("拒绝 " + notice, True))
    before = dict(positions=dict(items={key(RELEASE):"unknown", key(PRESERVE):"unknown"}), ledger="original")
    after = deepcopy(before)
    after["positions"]["items"][key(RELEASE)] = "released"
    after["positions"]["decisions"] = [dict(item=key(RELEASE), action="not_accepted", utc=now())]
    check_delta(before, after, RELEASE, "not_accepted")
    removed = deepcopy(after)
    del removed["positions"]["items"][key(RELEASE)]
    block("translation.decision-side-effect", lambda: check_delta(before, removed, RELEASE, "not_accepted"))
    false_save = deepcopy(after)
    false_save["positions"]["items"][key(RELEASE)] = "saved"
    block("translation.decision-side-effect", lambda: check_delta(before, false_save, RELEASE, "not_accepted"))
    block("translation.decision-side-effect", lambda: check_delta(before, {**after,"ledger":"reset"}, RELEASE, "not_accepted"))
    del after["positions"]["items"][key(PRESERVE)]
    block("translation.decision-side-effect", lambda: check_delta(before, after, RELEASE, "not_accepted"))
    summary["passed"].append("only one reviewed item changed with one audit row")
    put(out / "checkpoints.json", summary)
    return summary


def test_fixture(out):
    """Run the existing file-only fixture writer. No Client constructor, window, process or desktop."""
    import os
    from types import SimpleNamespace
    from unittest.mock import patch
    import win32process
    import win32service
    from api_recovery_checks import read
    from api_recovery_hanhua import local_env

    baseline = dict(os.environ)
    forbidden = AssertionError("selftest.forbidden-ui")
    with patch.object(win32service, "CreateDesktop", side_effect=forbidden) as desktop, \
         patch.object(win32process, "CreateProcess", side_effect=forbidden) as process:
        from api_recovery_desktop import Probe, run
        from api_recovery_review import hanhua
        folder = out / "startup"
        folder.mkdir()
        with receiver("hanhua", folder) as peer:
            initial = run.HOOK
            probe = Probe(None, initial, folder, peer)
            root = probe.root
            with local_env(root, peer):
                shell = SimpleNamespace(dir=root, history=True, dense=False, preserve_reading=True, extra_env={})
                env = run.Client.prepare_fixture(shell, configure=lambda path: probe.prepare(path, True))
                def isolated(env):
                    require(Path(env["LOCAL_AI_FRAME_TEST"]) == root and Path(env["QWEN_LOCAL_CHAT_ROOT"]) == root / "local-chat"
                            and Path(env["LOCAL_AI_USER_ROOT"]) == root / "test-user"
                            and env["NO_PROXY"].startswith("127.0.0.1") and env["HTTPS_PROXY"] == peer.base
                            and not any(k.startswith("HANHUA_") for k in env), "selftest.private-root")
                isolated(env)
                config = read(probe.data / "settings.json")
                require(config["startup_model"] == "none" and not config["use_memos"] and not config["save_chat_logs"]
                        and Path(config["hanhua_pack_root"]) == root / "pack", "selftest.no-model")
                require((root / "llama-server.exe").stat().st_size == 0 and len(probe.neighbors) == 2
                        and callable(hanhua) and not (probe.data / "chat-api.bin").exists(), "selftest.inert-fixture")
                state = (probe.data / "hanhua-sessions.json").read_bytes()
                shell.history = False
                isolated(run.Client.prepare_fixture(shell, preserve_settings=True))
                require(read(probe.data / "settings.json") == config
                        and state == (probe.data / "hanhua-sessions.json").read_bytes(), "selftest.restart-overwrite")
        require(not desktop.called and not process.called and not peer.records(), "selftest.ui-created")
    require(baseline == dict(os.environ), "selftest.environment-not-restored")
    return dict(launch="file preparation only", desktopCalls=0, createdProcesses=0, startupModel="none",
                preservedSettings=True, preservedHistory=True, environmentRestored=True)
