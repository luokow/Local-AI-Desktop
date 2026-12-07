"""Real-model, one-image translation acceptance through the installed desktop UI.

This is deliberately parameterized so it can be rerun with a local model and a
caller-owned image.  It configures only the temporary app profile, never the
user's Local AI settings or translation history.
"""
import argparse
import json
import os
import shutil
import tempfile
import time
import traceback
from pathlib import Path

import run
from image_single_file_export import _dialog, hash_file
from operations import wait_for_workspace


def put(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")


def configure(root, pack, python, mit, server, model):
    settings_path = root / "local-chat/data/settings.json"
    settings = run.get(settings_path)
    settings.update({
        "hanhua_pack_root": str(pack),
        "hanhua_python_exe": str(python),
        "hanhua_mit_root": str(mit),
        "hanhua_fill_profile_id": "sakura-galtransl-7b-v3-7",
        "hanhua_engine": "local",
        "startup_model": "none",
    })
    put(settings_path, settings)
    profiles_path = root / "runtime/model-profiles.json"
    profiles = run.get(profiles_path)
    fill = next(item for item in profiles["profiles"] if item["id"] == "sakura-galtransl-7b-v3-7")
    fill["service"].update({
        "server_executable": str(server),
        "model_path": str(model),
        "model_alias": "sakura-galtransl-7b-v3-7",
        "port": 18136,
        "context_size": 8192,
        "gpu_layers": 99,
        "parallel_slots": 1,
        "reasoning_enabled": False,
        "use_jinja": True,
        "auto_start_on_demand": True,
    })
    put(profiles_path, profiles)


def wait_for_job(path, seconds):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if path.is_file():
            jobs = run.get(path).get("jobs", [])
            if jobs and jobs[-1].get("status") in {"succeeded", "failed", "cancelled"}:
                return jobs[-1]
        time.sleep(.5)
    raise TimeoutError("image job did not finish")


def wait_for_path(path, seconds=15):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if path.is_file():
            return
        time.sleep(.1)
    raise AssertionError(f"expected file was not saved: {path}")


def verify_empty_glossary(client):
    client.click("HanhuaMoreButton")
    client.click("HanhuaMoreGlossaryItem")
    value = client.req("value", "HanhuaGlossaryText").get("value", "")
    assert not value.strip(), "real image test must run with an empty glossary"
    return value


def main(executable, source, saved, out, pack, python, mit, server, model, timeout):
    out.mkdir(parents=True, exist_ok=True)
    receipt = {"status": "RUNNING", "executable": str(executable), "source": str(source)}
    put(out / "receipt.json", receipt)
    previous_work_root = os.environ.get("LOCAL_AI_HANHUA_WORK_ROOT")
    os.environ["LOCAL_AI_HANHUA_WORK_ROOT"] = str(out / "work")
    try:
        with tempfile.TemporaryDirectory(prefix="localai-image-real-e2e-", ignore_cleanup_errors=True) as temporary:
            root = Path(temporary)
            client = run.Client(executable, root, False)
            try:
                client.start(configure=lambda test_root: configure(test_root, pack, python, mit, server, model))
                client.resize(1080, 800)
                wait_for_workspace(client)
                client.click("HanhuaModeItem")
                client.select("HanhuaKind", "image")
                receipt["emptyGlossary"] = verify_empty_glossary(client)
                client.click("HanhuaPickFolderSurface")
                receipt["filePicker"] = _dialog(client, source)
                run.wait_value(client, "HanhuaSourcePath", str(source), seconds=15)
                receipt["selectedPath"] = client.req("value", "HanhuaSourcePath")["value"]
                client.shot(out / "selected-single-image.png")
                client.click("HanhuaComposerStartButton")
                job = wait_for_job(root / "local-chat/data/hanhua-jobs.json", timeout)
                receipt["job"] = job
                receipt["statusText"] = client.req("value", "HanhuaJobStatus")["value"]
                client.shot(out / "completed.png")
                if job.get("status") != "succeeded":
                    raise RuntimeError(job.get("error") or job.get("message") or "image translation failed")
                output_directory = Path(job["output_path"])
                rendered_candidates = [
                    item for item in output_directory.iterdir()
                    if item.is_file() and item.stem == source.stem
                ]
                assert len(rendered_candidates) == 1, (
                    f"expected exactly one rendered result for {source.stem!r}, got {rendered_candidates}")
                rendered = rendered_candidates[0]
                assert sorted(item.name for item in output_directory.iterdir() if item.is_file()) == [rendered.name], (
                    "single-image result directory contains an unexpected file")
                selected_input = Path(job["work_path"]) / "selected_image"
                selected_files = sorted(item.name for item in selected_input.iterdir() if item.is_file())
                assert selected_files == [source.name], (
                    f"single-image work input was not isolated: {selected_files}")
                exported = out / "pipeline-output"
                shutil.copytree(output_directory, exported)
                rendered_copy = exported / rendered.name
                receipt.update({
                    "output": str(exported),
                    "outputFiles": sorted(item.name for item in exported.iterdir()),
                    "rendered": str(rendered_copy),
                    "renderedSha256": hash_file(rendered_copy),
                    "work": job.get("work_path"),
                    "selectedInputFiles": selected_files,
                })
                assert client.info("HanhuaSaveImageButton")["enabled"], "completed single image has no export action"
                client.click("HanhuaSaveImageButton")
                receipt["savePicker"] = _dialog(client, saved)
                wait_for_path(saved)
                assert hash_file(saved) == hash_file(rendered), "saved image differs from actual rendered output"
                receipt["saved"] = str(saved)
                receipt["savedSha256"] = hash_file(saved)
            finally:
                client.stop()
        receipt["status"] = "PASS"
    except Exception:
        receipt["status"] = "FAIL"
        receipt["exception"] = traceback.format_exc()
    finally:
        if previous_work_root is None:
            os.environ.pop("LOCAL_AI_HANHUA_WORK_ROOT", None)
        else:
            os.environ["LOCAL_AI_HANHUA_WORK_ROOT"] = previous_work_root
        put(out / "receipt.json", receipt)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--exe", type=Path, required=True)
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--saved", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--pack", type=Path, required=True)
    parser.add_argument("--python", type=Path, required=True)
    parser.add_argument("--mit", type=Path, required=True)
    parser.add_argument("--server", type=Path, required=True)
    parser.add_argument("--model", type=Path, required=True)
    parser.add_argument("--timeout", type=int, default=900)
    args = parser.parse_args()
    main(
        executable=args.exe,
        source=args.source,
        saved=args.saved,
        out=args.out,
        pack=args.pack,
        python=args.python,
        mit=args.mit,
        server=args.server,
        model=args.model,
        timeout=args.timeout,
    )
