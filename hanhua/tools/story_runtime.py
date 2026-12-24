"""One opt-in local text model for a whole story review, without changing chat.

The profile is installed next to Local AI's model-service.json. A game, a work
folder, a request or a model reply cannot supply an executable or arguments.
"""
from __future__ import annotations

from contextlib import contextmanager, nullcontext
import json
import os
from pathlib import Path
import re
import sys

import game_local_session as local
import vision_service as vs


def _hosted():
    return os.getenv("HANHUA_REVIEW_PREPARE")=="1"


def _flags(flags):
    # Keep this independent of vision, model paths, ports and networking.
    choices={"--load-mode":{"none","mmap","dio","auto"},"--flash-attn":{"on","off","auto"}}
    numeric={"--cache-ram","--ctx-checkpoints","-b","-ub","-t","-tb"}
    if not isinstance(flags,list) or not flags or not all(isinstance(v,str) for v in flags):
        raise ValueError()
    seen=set()
    it=iter(flags)
    for arg in it:
        if arg in seen:
            raise ValueError()
        seen.add(arg)
        if arg in {"--no-warmup","--no-cache-idle-slots"}:
            continue
        val=next(it,"")
        if arg in choices and val in choices[arg]:
            continue
        if arg in numeric and val.isascii() and val.isdecimal():
            continue
        raise ValueError()
    return flags


def profile():
    """Validate the install receipt and file revision, without paging all weights into RAM."""
    try:
        base=local._workspace().parent
        path=base/"runtime/story-review.json"
        if path.resolve()!=path or not path.is_file() or path.stat().st_nlink!=1:
            raise ValueError()
        data=json.loads(path.read_text("utf-8-sig"))
        model=(base/data["model_path"])
        exe=(base/data["server_executable"])
        if (data["version"]!=1 or model.resolve()!=model or not model.is_relative_to(base/"models")
                or model.suffix.lower()!=".gguf" or not model.is_file()
                or exe.resolve()!=exe or exe.name.lower()!="llama-server.exe"
                or not exe.is_relative_to(base) or not exe.is_file()
                or not re.fullmatch("[a-f0-9]{64}",data["sha256"])
                or not re.fullmatch("[A-Za-z0-9._-]+",data["model_alias"])
                or not isinstance(data["label"],str) or not data["label"].strip()
                or not all(type(data[k])==int and data[k]>=1 for k in ("size","mtime_ns","context_size"))
                or type(data["gpu_layers"])!=int or data["gpu_layers"]<0):
            raise ValueError()
        stat=model.stat()
        if (stat.st_size,stat.st_mtime_ns)!=(data["size"],data["mtime_ns"]):
            raise ValueError()
        with model.open("rb") as f:
            if f.read(4)!=b"GGUF":
                raise ValueError()
        cfg={key:data[key] for key in ("model_alias","context_size","gpu_layers","label","sha256")}
        cfg.update(runtime_flags=_flags(data["runtime_flags"]),bind_host="127.0.0.1")
        if "startup_timeout_seconds" in data:
            if type(data["startup_timeout_seconds"])!=int or data["startup_timeout_seconds"]<1:
                raise ValueError()
            cfg["startup_timeout_seconds"]=data["startup_timeout_seconds"]
        return base,exe,model,cfg
    except (KeyError,TypeError,ValueError,AttributeError,OSError,RuntimeError) as exc:
        raise ValueError("本机轻量审校档案缺失或已改变。请先核对该模型，或选原模型。") from exc


def available():
    if _hosted() and os.getenv("HANHUA_REVIEW_STORY")!="1":
        return ""
    try:
        return profile()[3]["label"]
    except ValueError:
        return ""


def prefer_original(text):
    """Follow a request for the original model, never infer it from a game path."""
    return bool(text and re.search(r"原模型|原来的模型|深度审校|精审|35\s*[bB]",text)
                and not re.search(r"轻量|快速|(?:不|别|无需|跳过).{0,6}(?:原模型|深度|精审|35\s*[bB])",text))


class _Start:
    """Wait for exclusive use before launching a model owned by this window."""
    def __init__(self,stop):
        self.stop=stop

    def checkpoint(self):
        if self.stop and self.stop.is_set():
            raise vs.Cancelled()


@contextmanager
def open_review(report,stop,*,fast,reader=None,writer=None):
    if not fast:
        if _hosted():
            yield vs.for_review({},report,reader=reader,writer=writer)
        else:
            with local.visual(report,stop) as session:
                yield session
        return
    if _hosted() and os.getenv("HANHUA_REVIEW_STORY")!="1":
        raise ValueError("当前客户端尚不支持轻量审校。请重新打开复核。")
    chosen=profile()
    start=_Start(stop)
    start.checkpoint()
    host=vs._Host(reader or sys.stdin,writer or sys.stdout) if _hosted() else None
    try:
        with host.acquire(start,story=True) if host else nullcontext():
            start.checkpoint()
            with local._service(False,report,stop,story_profile=chosen) as (port,alias):
                start.checkpoint()
                endpoint=vs.Endpoint(port,alias,chosen[3]["sha256"])
                session=vs.Session(endpoint,report=report,text_only=True)
                session.brief_review=True
                yield session
    except ValueError:
        start.checkpoint()
        raise
