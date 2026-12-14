"""Exercise cancellation, failure, bad outputs and inactive-session completion without loading weights."""
import argparse, json, subprocess, sys, tempfile, time, traceback, uuid, wave
from pathlib import Path
import win32con, win32service

import run
from video_versions import prepare, selected, sha, MEDIA_FIXTURE
from footer_actions import wait_until
from window_layout import normal_close

# The real Comfy runtime supplies aiohttp. Only the isolated test client is pointed at this loopback stub.
SERVER = r"""
import asyncio, sys, json
from aiohttp import web
from pathlib import Path
root = Path(sys.argv[1])
jobs = {}
cancelled = asyncio.Event()

async def dispatch(r):
    path = r.path
    if path.startswith("/object_info/"):
        return web.json_response({path.split("/")[-1]:{}})
    if path == "/queue": return web.json_response(dict(queue_running=[],queue_pending=[]))
    if path == "/system_stats": return web.json_response(dict(system={}))
    if path == "/prompt":
        kind = (root / "scenario").read_text()
        if kind == "reject": return web.Response(status=422, text="controlled failure")
        graph = (await r.json())["prompt"]
        jobs[kind] = graph
        (root / (kind + ".json")).write_text(json.dumps(graph))
        return web.json_response(dict(prompt_id=kind))
    if path == "/ws":
        kind = list(jobs)[-1]
        ws = web.WebSocketResponse()
        await ws.prepare(r)
        if kind == "hold":
            await asyncio.wait_for(cancelled.wait(), 55)
        elif kind == "later":
            for i in range(450):
                if (root/"release").exists(): break
                await asyncio.sleep(.1)
        if not ws.closed:
            await ws.send_json(dict(type="execution_interrupted" if kind=="hold" else "execution_success", data=dict(prompt_id=kind)))
        await ws.close()
        return ws
    if path == "/api/jobs/hold/cancel":
        (root / "targeted").touch()
        cancelled.set()
        return web.json_response({})
    if path.startswith("/history/"):
        kind = path.split("/")[-1]
        return web.json_response({kind:dict(status="completed",
            outputs={"13":{"images":[dict(filename=kind+".mp4",subfolder="",type="output")]}})})
    return web.json_response({})

async def main():
    app = web.Application()
    app.router.add_route("*", "/{all:.*}", dispatch)
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, "127.0.0.1", 0)
    await site.start()
    (root/"port").write_text(str(runner.addresses[0][1]))
    for i in range(1600):
        if (root/"done").exists(): break
        await asyncio.sleep(.1)
    await runner.cleanup()
asyncio.run(main())
"""


def verify(exe, out, runtime):
    name = "ClipRuns-" + uuid.uuid4().hex
    desk = win32service.CreateDesktop(name, 0, win32con.MAXIMUM_ALLOWED, None)
    with tempfile.TemporaryDirectory(prefix="video-record-", ignore_cleanup_errors=True) as tmp:
        root = Path(tmp)
        client = run.Client(exe, root, False, history=True, desktop=(name, desk))
        server = subprocess.Popen([str(runtime), "-I", "-B", "-c", SERVER, str(root)])
        try:
            deadline = time.monotonic() + 12
            while not (root / "port").exists():
                assert server.poll() is None and time.monotonic() < deadline, "local fixture not listening"
                time.sleep(.1)
            port = int((root / "port").read_text())
            folder = root / "stub" / "output"
            folder.mkdir(parents=True)
            (folder / "bad.mp4").write_bytes(b"not a valid mp4")
            (folder / "empty.mp4").touch()
            with wave.open(str(folder / "sound.mp4"), "wb") as wav:
                wav.setparams((1, 2, 8000, 0, "NONE", "NONE"))
                wav.writeframes(bytes(16000))
            for name in ("later", "queued"):
                (folder / (name + ".mp4")).write_bytes(MEDIA_FIXTURE.read_bytes())
            def configure(home):
                profile = home / "runtime/video-model-profiles.json"
                doc = run.get(profile)
                doc["profiles"][0]["Service"].update(port=port, comfyUiRoot=str(folder.parent), outputDirectory=str(folder),
                                                      BaseUri=f"http://127.0.0.1:{port}/")
                run.put(profile, doc)
                prepare(home)
            client.start(configure=configure)
            client.resize(1110, 830)
            client.click("VideoModeItem")
            client.select("VideoSessionPicker", "video-history")
            wait_until(client, lambda: "VideoVersionPicker" in client.req("rects")["bounds"])
            original = selected(client)["versions"]
            runtime_file = root / "local-chat/data/video-job-runtime.json"
            def submit(kind, note):
                (root / "scenario").write_text(kind)
                client.set_value("VideoPromptInput", note)
                client.click("StartVideoButton")
            receipt = {}
            for kind in ("reject", "empty", "bad", "sound", "hold"):
                submit(kind, "尝试 " + kind)
                if kind == "hold":
                    wait_until(client, lambda: (root/"hold.json").exists())
                    client.click("CancelVideoButton")
                    wait_until(client, lambda: (root/"targeted").exists())
                wait_until(client, lambda: not runtime_file.exists() and
                           selected(client).get("lastPrompt", "").find(kind) >= 0, seconds=12)
                current = selected(client)
                assert current["versions"] == original and current["selectedVersionId"] == "b", current
                assert Path(current["lastOutputPath"]).parent.name == "b"
                if kind == "hold":
                    assert "cancel" in current["lastStatus"], current["lastStatus"]
                elif kind == "reject":
                    assert "controlled failure" in current.get("lastError", ""), current.get("lastError")
                else:
                    assert "无法读取视频" in current.get("lastError", ""), current.get("lastError")
                receipt[kind] = dict(preserved=True, status=current["lastStatus"])
                run.put(out / "observed.json", receipt)

            normal_close(client)
            client.history = False
            client.start(preserve_settings=True, configure=lambda home: restore_profile(home, port, folder))
            client.click("VideoModeItem")
            client.select("VideoSessionPicker", "video-history")
            wait_until(client, lambda: "VideoVersionPicker" in client.req("rects")["bounds"])
            client.select("VideoVersionPicker", "a")
            client.click("ReuseVideoVersionButton")
            wait_until(client, lambda: selected(client).get("draftSourceId") == "a")
            submit("later", "成片请求中的云")
            wait_until(client, lambda: (root / "later.json").exists())
            client.set_value("VideoPromptInput", "提交后写的新稿")
            client.select("VideoSessionPicker", "video-same-title")
            submit("queued", "排队的风筝")
            wait_until(client, lambda: len(run.get(runtime_file).get("queue", [])) == 1)
            client.set_value("VideoPromptInput", "又换了一个想法")
            client.select("VideoSessionPicker", "video-history")
            (root / "release").touch()
            wait_until(client, lambda: not runtime_file.exists(), seconds=24)
            a, b = selected(client), selected(client, "video-same-title")
            run.put(out / "handover.json", dict(submitted=(root / "queued.json").exists(),
                queuedStatus=b.get("lastStatus"), queuedError=b.get("lastError"),
                versions=[len(a.get("versions", [])), len(b.get("versions", []))]))
            assert len(a["versions"]) == 3 and a["versions"][:2] == original
            assert a["versions"][-1]["request"]["origin"]["editor"]["text"] == "成片请求中的云"
            assert a["versions"][-1]["request"]["origin"]["parentId"] == "a"
            assert a["draftPrompt"] == "提交后写的新稿"
            assert b["draftPrompt"] == "又换了一个想法" and len(b["versions"]) == 1
            assert b["versions"][0]["request"]["origin"]["editor"]["text"] == "排队的风筝"
            assert Path(b["lastOutputPath"]).name == "queued.mp4" and Path(a["lastOutputPath"]).name == "later.mp4"
            assert client.req("value", "VideoPromptInput")["value"] == "提交后写的新稿"
            client.shot(out / "separate.png")
            normal_close(client)
            return {**receipt, "queueIsolated": True, "draftAndSubmissionSeparate": True, "reopened": True}
        except Exception:
            if client.process:
                try: client.shot(out / "failure.png")
                except Exception: pass
            raise
        finally:
            (root / "done").touch()
            client.stop()
            desk.CloseDesktop()
            try: server.wait(timeout=4)
            except subprocess.TimeoutExpired:
                server.terminate()
                server.wait(timeout=5)


def restore_profile(home, port, folder):
    profile = home / "runtime/video-model-profiles.json"
    doc = run.get(profile)
    doc["profiles"][0]["Service"].update(port=port, comfyUiRoot=str(folder.parent), outputDirectory=str(folder),
                                         BaseUri=f"http://127.0.0.1:{port}/")
    run.put(profile, doc)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    for name in ("exe", "out", "runtime"):
        parser.add_argument("--" + name, type=Path, required=True)
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    try:
        result = verify(args.exe, args.out, args.runtime)
        run.put(args.out / "receipt.json", dict(status="PASS", ui=sha(args.exe.with_suffix(".dll")),
                service="loopback fixture, no model", **result))
    except Exception as err:
        run.put(args.out / "receipt.json", dict(status="FAIL", error=str(err), trace=traceback.format_exc()))
        raise
