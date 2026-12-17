"""Isolated loopback model sessions for the stand-alone game assistant only.

The WinUI review uses its existing GPU handshake instead. Never adopt or shut
down an existing service; the program and model paths come from Local AI.
"""
from contextlib import contextmanager
from http.client import HTTPConnection, HTTPException
import json
import os
from pathlib import Path
import socket
import subprocess
import time

SAKURA = "sakura-galtransl-7b-v3-7"


def _workspace():
    path = Path(os.environ["LOCALAPPDATA"]) / "Local AI/workspace.txt"
    root = Path(path.read_text("utf-8-sig").strip())
    if not root.is_absolute() or not root.is_dir():
        raise ValueError("未找到 Local AI 工作区。")
    return root.resolve()


def _profile(vision):
    workspace = _workspace()
    base = workspace.parent
    settings = json.loads((workspace/"data/settings.json").read_text("utf-8-sig"))
    if vision:
        if settings.get("chat_attachments", {}).get("allow_image") is not True:
            raise ValueError("请先在 Local AI 中允许看图。")
        config = json.loads((base/"runtime/model-service.json").read_text("utf-8-sig"))
        if "--mmproj" not in config.get("runtime_flags", []):
            raise ValueError("请先在 Local AI 中选择本机看图模型。")
    else:
        profiles = json.loads((base/"runtime/model-profiles.json").read_text("utf-8-sig"))
        config = next((p["service"] for p in profiles["profiles"] if p["id"] == SAKURA), None)
        if not config or config["model_alias"] != SAKURA:
            raise ValueError("本机尚未配置 Sakura，请从 Local AI 汉化页选择可用模型。")
    exe = (base/config["server_executable"]).resolve()
    model = (base/config["model_path"]).resolve()
    if (config["bind_host"] != "127.0.0.1" or not exe.is_relative_to(base) or exe.name != "llama-server.exe"
            or not model.is_relative_to(base) or not exe.is_file() or not model.is_file()):
        raise ValueError("本机服务路径或地址不符合要求，请从 Local AI 重新选择。")
    return base, exe, model, config


def _bound(port):
    with socket.socket() as sock:
        sock.settimeout(.3)
        return sock.connect_ex(("127.0.0.1", port)) == 0


def _ready(port, alias):
    http = HTTPConnection("127.0.0.1",port,timeout=2)
    try:
        http.request("GET","/v1/models")
        r = http.getresponse()
        return r.status == 200 and any(m.get("id") == alias for m in json.loads(r.read(1048576))["data"])
    except (HTTPException, ValueError, KeyError, OSError):
        return False
    finally:
        http.close()


@contextmanager
def _service(vision, report, stop=None, *, story_profile=None):
    base, exe, model, config = story_profile or _profile(vision)
    profiles = json.loads((base/"runtime/model-profiles.json").read_text("utf-8-sig"))
    ports = {p["service"]["port"] for p in profiles["profiles"] if p.get("service",{}).get("port")}
    if story_profile is not None:
        active = json.loads((base/"runtime/model-service.json").read_text("utf-8-sig"))
        ports.add(active["port"])
    else:
        ports.add(config["port"])
    if any(_bound(p) for p in ports):
        raise ValueError("Local AI 已有模型在运行。请从汉化页操作，或待模型释放后再试。")
    with socket.socket() as sock:
        sock.bind(("127.0.0.1",0))
        port = sock.getsockname()[1]
    alias = config["model_alias"]
    flags = list(config.get("runtime_flags") or ["--no-warmup","-b","256","-ub","128"])
    if any(v.split("=")[0] in {"--host","--port","--api-key","--alias","--model","-m","--path","--config"} for v in flags):
        raise ValueError("当前服务包含独立监听参数，无法隔离运行。")
    cmd = [str(exe),"-m",str(model),"--host","127.0.0.1","--port",str(port),
           "--alias",alias,"-ngl",str(config["gpu_layers"]),"-c",str(config["context_size"]),
           "-np","1","--jinja",*flags]
    report("正在启动本机剧情审校模型…" if story_profile is not None else
           "正在启动本机看图模型…" if vision else "正在启动本机 Sakura…")
    proc = subprocess.Popen(cmd,cwd=base,stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,
                            stderr=subprocess.DEVNULL,creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
    try:
        deadline = time.monotonic() + config.get("startup_timeout_seconds",180)
        while proc.poll() is None and time.monotonic() < deadline:
            if stop and stop.is_set():
                raise ValueError("已停止本机复核。")
            if _ready(port,alias):
                yield port,alias
                return
            time.sleep(.25)
        raise ValueError("本机模型未能就绪，原文件保持不变。")
    finally:
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(10)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()


@contextmanager
def sakura(report=print):
    with _service(False,report) as (port,alias):
        env = dict(os.environ, HANHUA_LOCAL_PORT=str(port), HANHUA_LOCAL_MODEL=alias,
                   HANHUA_ENGINE="local", HANHUA_REVIEW_PREPARE="0",
                   NO_PROXY="localhost,127.0.0.1", no_proxy="localhost,127.0.0.1",
                   PYTHONDONTWRITEBYTECODE="1", PYTHONUTF8="1")
        yield env


@contextmanager
def visual(report=print, stop=None):
    from vision_service import Session,Endpoint
    with _service(True,report,stop) as (port,alias):
        yield Session(Endpoint(port,alias,"isolated"),report=report)

