"""Run one real MiniMax H3 first-frame-to-video job through installed Local AI.

This is deliberately not a fixture test: it supplies a real native-file-picker
selection, lets Local AI start the configured ComfyUI, and retains the fresh
clip plus a compact receipt at ``--out``.
"""

import argparse
import hashlib
import json
import shutil
import socket
import subprocess
import tempfile
import time
import traceback
import urllib.request
from pathlib import Path

import run
from video_relocation import drive_native_file_picker


PROMPT = "一只橙色纸船在浅色桌面上轻轻向前漂动，镜头缓慢推进，柔和日光，安静自然的环境声。"


def digest(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def read_session(path: Path) -> dict:
    document = run.get(path)
    active = document.get("activeId")
    return next(item for item in document["sessions"] if item["id"] == active)


def read_running_prompt_id(path: Path) -> str | None:
    """Read the prompt id Local AI persisted after the real submission."""
    if not path.is_file():
        return None
    try:
        running = run.get(path).get("running") or {}
        prompt_id = running.get("prompt_id")
        return prompt_id if isinstance(prompt_id, str) and prompt_id else None
    except (OSError, ValueError, json.JSONDecodeError):
        return None


def read_history_seed(base_uri: str, prompt_id: str) -> int:
    """Read the submitted sampler seed from ComfyUI's published job history."""
    with urllib.request.urlopen(base_uri.rstrip("/") + "/history/" + prompt_id, timeout=10) as response:
        payload = json.load(response)
    item = payload.get(prompt_id) or (payload.get("History") or {}).get(prompt_id)
    if not isinstance(item, dict):
        raise AssertionError(f"ComfyUI history does not contain prompt {prompt_id}")
    prompt = item.get("prompt")
    graph = prompt[2] if isinstance(prompt, list) and len(prompt) > 2 else None
    if not isinstance(graph, dict):
        raise AssertionError(f"ComfyUI history has no workflow graph for {prompt_id}")
    samplers = [node for node in graph.values()
                if isinstance(node, dict) and node.get("class_type") == "LocalAiH3CheckpointSampler"]
    if len(samplers) != 1:
        raise AssertionError(f"Expected one H3 sampler in ComfyUI history, found {len(samplers)}")
    seed = (samplers[0].get("inputs") or {}).get("seed")
    if not isinstance(seed, int):
        raise AssertionError(f"ComfyUI history sampler seed is invalid: {seed!r}")
    return seed


def read_mp4_prompt_metadata(comfy: Path, video: Path) -> dict:
    """Read Comfy's embedded graph without starting its HTTP service.

    The test runner's Python does not carry PyAV, while the already-installed
    Comfy runtime does.  Opening the completed container is offline and never
    initializes a model or reserves GPU memory.
    """
    code = (
        "import av,json,sys; "
        "container=av.open(sys.argv[1]); "
        "prompt=container.metadata.get('prompt'); container.close(); "
        "assert prompt, 'MP4 has no Comfy prompt metadata'; print(prompt)"
    )
    result = subprocess.run(
        [str(comfy / ".venv" / "Scripts" / "python.exe"), "-I", "-B", "-X", "utf8", "-c", code, str(video)],
        check=False, capture_output=True, text=True, encoding="utf-8")
    if result.returncode:
        raise AssertionError(f"Could not read MP4 Comfy metadata: {result.stderr.strip()}")
    try:
        graph = json.loads(result.stdout)
    except json.JSONDecodeError as error:
        raise AssertionError("MP4 prompt metadata is not a workflow JSON object") from error
    if not isinstance(graph, dict):
        raise AssertionError("MP4 prompt metadata is not a workflow graph")
    return graph


def verify_first_frame_metadata(comfy: Path, video: Path, asset: Path) -> dict:
    """Prove the output's embedded graph uses the selected image as first frame."""
    graph = read_mp4_prompt_metadata(comfy, video)
    conditioning = graph.get("5") or {}
    inputs = conditioning.get("inputs") or {}
    link = inputs.get("first_frame")
    if conditioning.get("class_type") != "MiniMaxH3ImageToVideo":
        raise AssertionError(f"MP4 graph node 5 is not first-frame conditioning: {conditioning.get('class_type')!r}")
    resolved_prompt = inputs.get("prompt")
    if not isinstance(resolved_prompt, str) or not resolved_prompt.strip():
        raise AssertionError("MP4 graph first-frame conditioning has no resolved prompt")
    if not (isinstance(link, list) and len(link) == 2 and link[1] == 0 and isinstance(link[0], str)):
        raise AssertionError(f"MP4 graph has no valid first_frame link: {link!r}")
    loader_id = link[0]
    loader = graph.get(loader_id) or {}
    uploaded_name = (loader.get("inputs") or {}).get("image")
    if loader.get("class_type") != "LoadImage" or not isinstance(uploaded_name, str):
        raise AssertionError(f"MP4 graph first-frame link does not resolve to LoadImage: {loader!r}")
    upload_root = (comfy / "input").resolve()
    uploaded_path = (upload_root / uploaded_name).resolve()
    if not uploaded_path.is_relative_to(upload_root) or not uploaded_path.is_file():
        raise AssertionError(f"MP4 graph refers to missing/outside Comfy input: {uploaded_name!r}")
    source_hash = digest(asset)
    uploaded_hash = digest(uploaded_path)
    if source_hash != uploaded_hash:
        raise AssertionError(
            f"MP4 graph input differs from the selected source: {uploaded_path} ({uploaded_hash}) != {asset} ({source_hash})")
    return {
        "metadataNode": "5",
        "conditioningClass": conditioning["class_type"],
        "firstFrameLink": link,
        "loaderNode": loader_id,
        "uploadedImage": uploaded_name,
        "selectedSource": str(asset),
        "selectedSourceSha256": source_hash,
        "uploadedSourceSha256": uploaded_hash,
        "resolvedPromptFirstLine": resolved_prompt.splitlines()[0],
        "resolvedPrompt": resolved_prompt,
        "visualComparison": {
            "method": "Compare the extracted opening frame against the source resized with MiniMaxH3ImageToVideo._resize(..., crop='disabled') / Comfy Lanczos geometry.",
            "threshold": None,
            "note": "No pixel-difference threshold is asserted: VAE encoding/decoding and generation can alter pixels. The metadata and source hash are the first-frame routing proof."
        }
    }


def configure_real_profile(root: Path, comfy: Path) -> None:
    profile_path = root / "runtime" / "video-model-profiles.json"
    document = run.get(profile_path)
    profile = document["profiles"][0]
    profile["Service"].update({
        "bindHost": "127.0.0.1",
        "port": 8188,
        "comfyUiRoot": str(comfy),
        "outputDirectory": str(comfy / "output"),
        "BaseUri": "http://127.0.0.1:8188/",
    })
    run.put(profile_path, document)


def mp4s(root: Path) -> set[Path]:
    return {path.resolve() for path in root.rglob("*.mp4") if path.is_file()}


def wait_for_selection(client, path: Path) -> None:
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline:
        if any(path.name in item for item in client.req("video-plan")["choices"]):
            return
        time.sleep(.1)
    raise AssertionError(f"The video panel did not accept {path.name}")


def verify(exe: Path, comfy: Path, asset: Path, out: Path, timeout: int, prompt: str = PROMPT,
           last: Path | None = None, check_plan: bool = False, close_owned: bool = False,
           insert_template: bool = False) -> dict:
    if close_owned:
        with socket.socket() as probe:
            if probe.connect_ex(("127.0.0.1", 8188)) == 0:
                raise RuntimeError("--close-owned requires an unused video service port.")
    if not (comfy / "main.py").is_file() or not (comfy / ".venv" / "Scripts" / "python.exe").is_file():
        raise FileNotFoundError(f"ComfyUI runtime is incomplete: {comfy}")
    if not asset.is_file():
        raise FileNotFoundError(f"First frame does not exist: {asset}")
    if last is not None and (not last.is_file() or digest(last) == digest(asset)):
        raise ValueError("Use two different files for the two-keyframe check")
    out.mkdir(parents=True, exist_ok=True)
    before = mp4s(comfy / "output")
    started = time.time()
    run_id = time.strftime("%Y%m%d-%H%M%S", time.localtime(started)) + f"-{int(started * 1000) % 1000:03d}"
    receipt = {
        "kind": "real-local-ai-minimax-h3-first-last-e2e" if last else "real-local-ai-minimax-h3-first-frame-e2e",
        "executable": str(exe), "coreSha256": digest(exe.parent / "QwenLocalChat.Core.dll"),
        "uiSha256": digest(exe.parent / "QwenLocalChat.WinUI.dll"),
        "runId": run_id,
        "startedAtEpoch": started,
        "asset": str(asset),
        "assetSha256": digest(asset),
        "prompt": prompt,
        "parameters": {"width": 256, "height": 256, "durationSeconds": 5, "steps": 10, "seed": 20261207},
        "preexistingMp4Count": len(before),
    }
    input_copy = out / asset.name
    shutil.copy2(asset, input_copy)
    receipt["artifactInput"] = str(input_copy)
    with tempfile.TemporaryDirectory(prefix="localai-video-real-") as temporary:
        root = Path(temporary)
        client = run.Client(exe, root, False)
        try:
            client.start(configure=lambda actual_root: configure_real_profile(actual_root, comfy))
            client.resize(1100, 820)
            client.click("VideoModeItem")
            initial_mode = client.req("selected", "VideoConditioningMode")
            initial_prompt = client.req("value", "VideoPromptInput").get("value")
            # A fresh session is intentionally not persisted until there is user
            # work to save.  Its actual UI state is the authoritative empty-state
            # evidence here, rather than assuming a sessions file already exists.
            if initial_prompt:
                raise AssertionError(f"Video acceptance did not start from an empty prompt: {initial_prompt!r}")
            if initial_mode.get("id") != "Text":
                raise AssertionError(f"Video mode did not initially show text-to-video: {initial_mode}")
            # Use the real popup selection route rather than assigning SelectedItem.
            mode = "FirstLastFrame" if last else "FirstFrame"
            mode_switch = client.popup_select("VideoConditioningMode", mode)
            selected_mode = client.req("selected", "VideoConditioningMode")
            if selected_mode.get("id") != mode:
                raise AssertionError(f"First-frame mode was not selected through the UI: {selected_mode}")
            receipt["modeSelection"] = {"initial": initial_mode, "popup": mode_switch, "selected": selected_mode}
            client.click("PickFirstFrameButton")
            receipt["nativePicker"] = drive_native_file_picker(client, asset)
            if receipt["nativePicker"] != "selected":
                raise RuntimeError("The native first-frame picker did not select the input")
            if check_plan or last:
                wait_for_selection(client, asset)
            if last:
                client.click("PickLastFrameButton")
                receipt["lastPicker"] = drive_native_file_picker(client, last)
                if receipt["lastPicker"] != "selected":
                    raise RuntimeError("The native last-frame picker did not select the input")
                wait_for_selection(client, last)
            client.set_value("VideoPromptInput", prompt)
            if insert_template:
                client.click("InsertVideoPromptTemplateButton")
                client.click("ConfirmVideoTemplateButton")
                assert "ExtraActionBox" in client.req("rects")["bounds"], "Template was not applied"
                receipt["insertedTemplate"] = True
            client.click("VideoJobParametersExpander")
            client.set_value("VideoJobWidthSetting", "256")
            client.set_value("VideoJobHeightSetting", "256")
            client.set_value("VideoJobDurationSetting", "5")
            client.set_value("VideoJobStepsSetting", "10")
            random_seed_before = client.toggle_state("VideoJobRandomSeedSetting")
            if random_seed_before.get("isOn"):
                client.toggle("VideoJobRandomSeedSetting")
            random_seed_after = client.toggle_state("VideoJobRandomSeedSetting")
            if random_seed_after.get("isOn"):
                raise AssertionError(f"Random seed control remained on: {random_seed_after}")
            client.set_value("VideoJobSeedSetting", "20261207")
            seed_control = client.req("value", "VideoJobSeedSetting").get("value")
            if seed_control != "20261207":
                raise AssertionError(f"Seed control did not retain the requested seed: {seed_control!r}")
            receipt["seedControl"] = {"randomBefore": random_seed_before, "randomAfter": random_seed_after, "value": seed_control}
            if check_plan:
                client.click("VideoJobParametersExpander")
                time.sleep(.3)
                plan = client.req("video-plan")
                receipt["preview"] = plan
                if not plan["preview"] or "5" not in plan["preview"]:
                    raise AssertionError(f"Missing current plan: {plan}")
                client.click("VideoShotPreviewButton")
                client.click("ExpandedShotDetailButton")
                full = client.req("video-plan")
                receipt["expandedPreview"] = full
                if full["actual"] != plan["assembled"] or full["warning"]:
                    raise AssertionError(f"Invalid review: {full}")
                if last and not ("Picture 1 (from Shot 1) aligns with the 0.00-second mark" in full["actual"]
                                 and "Picture 2 (from Shot 1) aligns with the 5.00-second mark" in full["actual"]):
                    raise AssertionError("Invalid alignment before generating")
                if "不要推进" in prompt and "The camera pushes in" in full["actual"]:
                    raise AssertionError("The submission would contradict the requested lock")
                if "只有轻微水声" in prompt and "overall_soundscape: 只有轻微水声" not in full["actual"]:
                    raise AssertionError("The submission would ignore the sound restriction")
                if "水彩" in prompt and "live-action" in full["actual"].lower():
                    raise AssertionError("The watercolor request was overridden by the default style")
                client.shot(out / f"{run_id}-review.png")
                client.click("ExpandedEditorCloseButton")
            client.shot(out / f"{run_id}-before-start.png")
            receipt["clickedAtEpoch"] = time.time()
            client.click("StartVideoButton")
            queued_at = time.time()
            session_path = root / "local-chat" / "data" / "video-sessions.json"
            session = read_session(session_path)
            receipt.update({"queuedAtEpoch": queued_at, "sessionId": session["id"], "queuedStatus": session.get("lastStatus")})
            if check_plan:
                receipt["visibleAtQueue"] = client.req("value", "VideoJobStatus").get("value")
                receipt["responsiveAfterClickSeconds"] = round(time.time() - receipt["clickedAtEpoch"], 3)
            print("QUEUED " + json.dumps({key: receipt[key] for key in ("sessionId", "queuedStatus", "parameters")}, ensure_ascii=False), flush=True)
            deadline = time.monotonic() + timeout
            last_status = None
            prompt_id = None
            runtime_path = root / "local-chat" / "data" / "video-job-runtime.json"
            while time.monotonic() < deadline:
                client.ensure_running()
                if prompt_id is None:
                    prompt_id = read_running_prompt_id(runtime_path)
                    if prompt_id is not None:
                        receipt["backendAcceptedAtEpoch"] = time.time()
                        if check_plan:
                            receipt["visibleDuringJob"] = client.req("value", "VideoJobStatus").get("value")
                session = read_session(session_path)
                status = session.get("lastStatus")
                if status != last_status:
                    print("STATUS " + json.dumps({"status": status, "elapsedSeconds": round(time.time() - queued_at, 1)}, ensure_ascii=False), flush=True)
                    last_status = status
                candidate = session.get("lastOutputPath")
                if candidate and Path(candidate).is_file() and (
                    "完成" in (status or "") or status == "__local_ai_video_completed__"):
                    output = Path(candidate)
                    break
                if session.get("lastError"):
                    raise RuntimeError(session["lastError"])
                time.sleep(3)
            else:
                raise TimeoutError(f"No completed output after {timeout}s; last status={last_status!r}")
            if output.resolve() in before or output.stat().st_mtime < started:
                raise AssertionError(f"Refusing to accept a pre-existing output as this run: {output}")
            if prompt_id is None:
                raise AssertionError("Local AI completed without persisting a ComfyUI prompt id")
            history_seed = read_history_seed("http://127.0.0.1:8188/", prompt_id)
            if history_seed != 20261207:
                raise AssertionError(f"ComfyUI history seed {history_seed} differs from the UI seed 20261207")
            receipt["runtime"] = {"promptId": prompt_id, "historySamplerSeed": history_seed}
            receipt["outputDetectedAtEpoch"] = time.time()
            client.shot(out / f"{run_id}-result.png")
            playback = {}
            limit = time.monotonic() + 10
            while time.monotonic() < limit:
                playback = client.req("playback", "VideoPreview")
                if playback.get("naturalVideoWidth") and playback.get("naturalVideoHeight"):
                    break
                time.sleep(.15)
            if not playback.get("naturalVideoWidth"):
                raise AssertionError(f"The built-in video player did not load output metadata: {playback}")
            time.sleep(.75)
            advanced = client.req("playback", "VideoPreview")
            playback_advance = advanced.get("positionAfterMilliseconds", 0) - advanced.get("positionBeforeMilliseconds", 0)
            if not advanced.get("advanced") or playback_advance < 100:
                raise AssertionError(f"The built-in player did not advance: {advanced}")
            kind = "fl2v" if last else "i2v"
            saved = out / f"local-ai-real-{kind}-{session['id']}.mp4"
            shutil.copy2(output, saved)
            first_frame_metadata = verify_first_frame_metadata(comfy, saved, asset)
            if check_plan and first_frame_metadata["resolvedPrompt"].strip() != receipt["expandedPreview"]["actual"].strip():
                raise AssertionError("The MP4 workflow differs from the inspected submission")
            if last:
                graph = read_mp4_prompt_metadata(comfy, saved)
                link = graph["5"]["inputs"]["last_frame"]
                last_node = graph[link[0]]
                if link[1] != 0 or last_node["class_type"] != "LoadImage" or link == first_frame_metadata["firstFrameLink"]:
                    raise AssertionError("Bad closing image link")
                uploaded = (comfy / "input" / last_node["inputs"]["image"]).resolve()
                if not uploaded.is_relative_to((comfy / "input").resolve()) or digest(uploaded) != digest(last):
                    raise AssertionError("The selected last image was not used")
                receipt["lastFrameMetadata"] = dict(source=str(last), link=link, sha256=digest(last), uploaded=uploaded.name)
            receipt.update({
                "finishedAtEpoch": time.time(), "backendOutput": str(output), "artifact": str(saved),
                "artifactBytes": saved.stat().st_size, "artifactSha256": digest(saved),
                "elapsedSeconds": round(time.time() - queued_at, 2), "completionStatus": session.get("lastStatus"),
                "firstFrameMetadata": first_frame_metadata,
                "playback": {"loaded": playback, "advanced": advanced, "actualAdvanceMilliseconds": playback_advance},
            })
            if close_owned:
                with urllib.request.urlopen("http://127.0.0.1:8188/queue", timeout=10) as response:
                    queue = json.load(response)
                if queue.get("queue_running") == [] and queue.get("queue_pending") == []:
                    from first_question import close_test_server
                    closing = time.monotonic()
                    close_test_server(client)
                    receipt["closeSeconds"] = round(time.monotonic() - closing, 2)
                    if run.proc.GetExitCodeProcess(client.process) != 0:
                        raise AssertionError("The private client did not exit normally")
                    receipt["closedAfterEmptyQueue"] = True
            if check_plan:
                receipt["completedTestSession"] = read_session(session_path)
        except Exception as error:
            receipt["failure"] = {"type": type(error).__name__, "message": str(error), "traceback": traceback.format_exc()}
            try:
                client.shot(out / f"{run_id}-failure.png")
            except Exception:
                pass
            raise
        finally:
            # Every run gets its own receipt.  A failed rerun must never overwrite
            # an earlier successful result and make the delivery look regressed.
            suffix = "failure" if "failure" in receipt else "success"
            (out / f"{run_id}-{suffix}-receipt.json").write_text(
                json.dumps(receipt, ensure_ascii=False, indent=2), encoding="utf-8")
            client.stop()
    return receipt


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--exe", type=Path, required=True)
    parser.add_argument("--comfy-root", type=Path, required=True)
    parser.add_argument("--asset", type=Path, required=True)
    parser.add_argument("--last", type=Path, help="Also choose and verify this distinct ending image.")
    parser.add_argument("--check-plan", action="store_true", help="Compare live preview, final submission and MP4 graph.")
    parser.add_argument("--insert-template", action="store_true", help="Use the keyframe template before generation.")
    parser.add_argument("--close-owned", action="store_true", help="Close a fresh private client and its idle service normally.")
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--timeout", type=int, default=2700)
    parser.add_argument("--prompt", default=PROMPT,
                        help="Video prompt for this run; defaults to the established paper-boat case.")
    args = parser.parse_args()
    receipt = verify(args.exe, args.comfy_root, args.asset, args.out, args.timeout, args.prompt, args.last,
                     args.check_plan, args.close_owned, args.insert_template)
    print("PASS " + json.dumps({"artifact": receipt["artifact"], "elapsedSeconds": receipt["elapsedSeconds"], "sessionId": receipt["sessionId"]}, ensure_ascii=False), flush=True)


if __name__ == "__main__":
    main()
