"""Exercise the difference between reusing an old film and authoring a new continuation."""
import json
import shutil
from pathlib import Path

import run
from footer_actions import wait_until
from video_versions import sha
from video_versions_real import read_session, state
from window_layout import normal_close


PROMPT = "做个30秒的视频，小船驶向对岸。"


def seed_film(home, owner, where):
    # Q is an independent, replaceable copy. Never edit a supplied image or a historical clip.
    q = home / "manual.png"
    assert not q.exists()
    shutil.copyfile(owner["firstFramePath"], q)
    a, b = owner["versions"]
    recipe = dict(editor=dict(text="小船靠岸。"), media=dict(mode=1, firstFramePath=str(q)),
                  mediaHashes={str(q): sha(q)}, profileId="minimax-h3", automaticDuration=True,
                  workflowSha256=a["request"]["origin"]["workflowSha256"])
    shot = dict(action="靠岸", prompt="小船靠岸", seconds=2, clipId=a["id"], sha256=a["outputSha256"])
    film = dict(id="saved-film", original="小船靠岸。", scenes=[shot], fps=24, finish={}, recipe=recipe)
    if where == "reuse":
        tail = home / "tail.png"
        assert not tail.exists()
        shutil.copyfile(home / "乙.png", tail)
        recipe["media"].update(mode=2, lastFramePath=str(tail))
        recipe["mediaHashes"][str(tail)] = sha(tail)
        recipe["editor"]["text"] = film["original"] = PROMPT
    b.pop("request")
    b["edit"] = dict(parentId=a["id"], changes={}, width=640, height=360, hasAudio=False,
                     durationSeconds=2, film=film)


def verify(client, args, result, offline, enter, action, save_stage):
    from video_clip_edit import repeat_frame_at
    from video_workflows import open_workflows
    where = args.frame_origin
    data = client.dir / "local-chat/data"
    sfile = data / "video-sessions.json"
    observed = client.dir / "video-request-observed.json"
    runtime = data / "video-job-runtime.json"
    q = client.dir / "manual.png"
    assert q.resolve() == q and q.is_file() and not observed.exists()
    details = result["originProof"] = dict(slot=where, old=sha(q))
    prompt = PROMPT

    def current():
        return read_session(sfile)

    def wait(predicate):
        return wait_until(client, predicate, seconds=18)

    def status():
        return state(client, "VideoJobStatus") or ""

    def reopen():
        client.start(configure=offline, preserve_settings=True)
        enter()
        assert state(client, "VideoPromptInput") == prompt
        hold = client.req("hold-video-submission")
        assert hold["armed"] and hold["idle"] and not observed.exists() and not runtime.exists()
        wait(lambda: "2 镜" in (client.req("video-plan").get("preview") or ""))

    if where == "reuse":
        # Legitimate full-film reuse has a parent but no continuation. Only
        # the full recipe knows that the last image changed after reopening.
        tail = client.dir / "tail.png"
        assert tail.resolve() == tail and tail.is_file()
        expected = {str(q): sha(q), str(tail): sha(tail)}
        action("ReuseVideoVersionButton")
        wait(lambda: state(client, "VideoPromptInput") == prompt and
             "2 镜" in (client.req("video-plan").get("preview") or ""))
        normal_close(client)
        saved = save_stage("reused")
        assert saved["draftSourceId"] == "b" and not saved.get("draftContinuation")
        assert (saved["firstFramePath"], saved["lastFramePath"]) == (str(q), str(tail))
        assert saved["previousDraft"]["editor"]["text"] == "手写甲"
        old = tail.read_bytes()
        try:
            shutil.copyfile(run.HERE.parents[1] / "src/QwenLocalChat.WinUI/Assets/BrandCinema.png", tail)
            details["replacement"] = sha(tail)
            assert sha(tail) not in expected.values() and sha(q) == expected[str(q)]
            reopen()
            client.click("StartVideoButton")
            wait(lambda: observed.is_file() or "有镜头缺失" in status() or "内容已变" in status())
            details["replacedRejected"] = status()
            assert not observed.exists() and not runtime.exists()
            normal_close(client)
            assert save_stage("refused")["draftSourceId"] == "b"
        finally:
            if client.process:
                client.stop()
            tail.write_bytes(old)
        reopen()
        client.click("StartVideoButton")
        wait(observed.is_file)
        try:
            job = run.get(observed)
            run.put(args.out / "job.json", job)
            assert job["sessionId"] == "video-history" and job["filmIndex"] == 0
            assert job["origin"]["parentId"] == "b" and not job["origin"].get("continuation")
            assert job["origin"]["mediaHashes"] == {str(q): sha(q)}
            film = job["film"]
            assert len(film["scenes"]) == 2 and film["recipe"]["mediaHashes"] == expected
            assert film["closingFrame"] == str(tail) and film["closingHash"] == sha(tail)
            details["bound"] = dict(first=sha(q), last=sha(tail), scenes=len(film["scenes"]))
        finally:
            client.click("CancelVideoButton")
        return

    # The live player must leave its initial state on playback. A paused take
    # uses its own decoded position, even on a file with a nonzero first sample.
    client.click("VideoPlayPauseButton")

    def player():
        return client.req("video-position", "VideoPreview")

    wait(lambda: (row := player())["state"] == "Playing" and row["seconds"] >= .45)
    client.click("VideoPlayPauseButton")
    wait(lambda: player()["state"] == "Paused")
    details["paused"] = paused = player()
    i, seconds = repeat_frame_at(paused, result["frameTimes"])
    assert i > 2
    action("ContinueVideoClipButton")
    wait(lambda: current().get("draftContinuation") and client.info("StartVideoButton")["enabled"])
    picked = save_stage("extracted")
    details["extracted"] = frame = picked["draftContinuation"]
    p = Path(frame["framePath"])
    assert p.resolve() == p and p.parent == data / "video-clips"
    assert (frame["frameIndex"], frame["frameSeconds"]) == (i, seconds)
    assert picked["draftSourceId"] == "b" and picked["seed"] == 37 and sha(p) == frame["sha256"]
    assert picked["transferredImages"] == {"firstFrame": sha(p)}
    prior = picked["previousDraft"]
    assert prior["editor"]["text"] == "手写甲" and prior["parameters"]["seed"] == 797
    shutil.copyfile(p, args.out / "extracted.png")
    shutil.copyfile(client.dir / "乙.png", q)
    details["manual"] = sha(q)
    assert len({details["old"], sha(q), sha(p)}) == 3

    # Reusing B still needs its own original Q, even though a new draft can pick Q'.
    action("ReuseVideoVersionButton")
    wait(lambda: "内容已变" in status() and q.name in status())
    details["reuseRejected"] = status()
    assert save_stage("reuse-refused")["draftContinuation"] == frame
    client.popup_select("VideoConditioningMode", "FirstLastFrame")
    client.req("video-pick-frame", "PickLastFrameButton", json.dumps(dict(path=str(q))))
    wait(lambda: current().get("lastFramePath") == str(q))
    if where == "ending":
        client.click("SwapVideoFramesButton")
    first, last = (p, q) if where == "opening" else (q, p)
    proof = {"firstFrame" if where == "opening" else "lastFrame": frame["sha256"]}
    wait(lambda: current().get("transferredImages") == proof)
    open_workflows(client)
    if client.req("selected", "WorkflowQualityPicker")["id"] != "auto":
        client.popup_select("WorkflowQualityPicker", "auto")
    client.click("WorkflowClose")
    client.set_value("VideoPromptInput", prompt)
    wait(lambda: "2 镜" in (client.req("video-plan").get("preview") or ""))
    details["plan"] = client.req("video-plan")
    normal_close(client)

    def validate(name):
        saved = save_stage(name)
        assert saved["draftSourceId"] == "b" and saved["draftContinuation"] == frame
        assert saved["draftPrompt"] == prompt and saved["transferredImages"] == proof
        assert (saved["firstFramePath"], saved["lastFramePath"]) == (str(first), str(last))
        assert saved["previousDraft"]["editor"] == prior["editor"]
        assert saved["versions"][1]["edit"]["film"]["recipe"]["mediaHashes"] == {str(q): details["old"]}

    validate("closed")
    # Only this test-owned derived PNG is replaced. The SHA on the automatic
    # slot still has to catch it, even when that slot is the end of the story.
    original = p.read_bytes()
    try:
        shutil.copyfile(q, p)
        reopen()
        validate("changed-file")
        client.click("StartVideoButton")
        wait(lambda: observed.is_file() or "内容已变" in status())
        details["replacedRejected"] = status()
        assert not observed.exists() and p.name in status() and not runtime.exists()
        normal_close(client)
    finally:
        if client.process:
            client.stop()
        p.write_bytes(original)
    assert sha(p) == frame["sha256"] and sha(q) == details["manual"]

    reopen()
    validate("reopened")
    client.click("StartVideoButton")
    wait(lambda: observed.is_file() or "有镜头缺失" in status() or "内容已变" in status())
    if not observed.is_file():
        details["refused"] = status()
        assert not runtime.exists()
        normal_close(client)
        validate("refused")
        raise AssertionError("A manual pick was checked against a previous film")
    try:
        job = run.get(observed)
        run.put(args.out / "job.json", job)
        assert job["sessionId"] == "video-history" and job["filmIndex"] == 0
        film = job["film"]
        assert len(film["scenes"]) == 2 and film["original"] == prompt
        assert job["origin"]["mediaHashes"] == {str(first): sha(first)}
        if where == "ending":
            assert not job["origin"].get("parentId") and not job["origin"].get("continuation")
        else:
            assert job["origin"]["parentId"] == "b" and job["origin"]["continuation"] == frame
        assert film["recipe"]["mediaHashes"] == {str(first): sha(first), str(last): sha(last)}
        assert (film["closingFrame"], film["closingHash"]) == (str(last), sha(last))
        assert job["media"]["firstFramePath"] == str(first) and not job["media"].get("lastFramePath")
        details["bound"] = dict(first=sha(first), last=sha(last), scenes=len(film["scenes"]))
    finally:
        client.click("CancelVideoButton")
