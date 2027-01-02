"""Durable managed-API checkpoints; legacy callers retain temporary work."""
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import re
import tempfile

from workspace_api_positions import Positions, source_version


def source_manifest(root: Path, kind: str) -> str:
    if kind != "tyrano_text":
        return ""
    import tyrano_text
    digest = hashlib.sha256()
    for path in tyrano_text._files(root):
        if path.is_symlink() or not path.resolve().is_relative_to(root.resolve()):
            raise ValueError("原件含外部链接。")
        digest.update(str(path.relative_to(root)).encode("utf-8"))
        digest.update(hashlib.sha256(path.read_bytes()).digest())
    return digest.hexdigest()


@contextmanager
def translation_work(root: Path, kind: str, sources):
    raw = os.environ.get("HANHUA_API_BATCH")
    if raw is None:
        with tempfile.TemporaryDirectory(prefix="local-ai-translation-") as folder:
            yield Path(folder)
        return
    try:
        config = json.loads(raw)
        job = config["job_id"]
        scope = config["scope_id"]
        base = Path(config["directory"])
        if (not base.is_absolute() or base.name != "hanhua-api-batches"
                or not re.fullmatch(r"[a-f0-9]{12,32}", job)
                or not re.fullmatch(r"[a-f0-9]{32}", scope)
                or os.environ.get("HANHUA_API_SCOPE") != scope):
            raise ValueError()
        from workspace_api import _configured_batch
        _configured_batch(scope)
        folder = base.parent / "hanhua-api-work" / job
        metadata = dict(version=1, job=job, scope=scope, kind=kind,
                        source_root=hashlib.sha256(str(root.resolve()).casefold().encode("utf-8")).hexdigest(),
                        source_version=source_version(sources), source_manifest=source_manifest(root, kind))
        folder.mkdir(parents=True, exist_ok=True)
        marker = folder / "identity.json"
        if marker.exists():
            if json.loads(marker.read_text(encoding="utf-8")) != metadata:
                raise ValueError()
        else:
            if any(folder.iterdir()):
                raise ValueError()
            with marker.open("x", encoding="utf-8") as out:
                json.dump(metadata, out, ensure_ascii=False)
                out.flush()
                os.fsync(out.fileno())
    except (KeyError, OSError, ValueError, TypeError):
        raise RuntimeError("汉化 API 原件或任务记录不符，请保留已有译文并核对。") from None
    yield folder


def prepare_tyrano_languages(folder: Path, batches):
    """Make later languages visible as unsent if the first POST loses its reply."""
    if len(batches) < 2 or "HANHUA_API_BATCH" not in os.environ:
        return
    from workspace_api import _configured_batch
    ledger, config = _configured_batch(os.environ["HANHUA_API_SCOPE"])
    if ledger.path.exists():
        return  # Never recreate a missing position record after a possible submission.
    for language, sources in batches.items():
        path = folder / ("translated-" + language + ".json")
        saved_mapping(path, sources)
        positions = Positions(folder, config["job_id"], config["scope_id"], language,
                              document=path.name, source_version=source_version(sources))
        if not positions.path.exists():
            positions._write()


def saved_mapping(path: Path, sources):
    allowed = set(sources)
    if not path.exists():
        value = dict.fromkeys(sources, "")
        from rm_text_review import _atomic_json
        _atomic_json(path, value)
        return value
    try:
        value = json.loads(path.read_text(encoding="utf-8-sig"))
        if not isinstance(value, dict) or set(value) != allowed or any(not isinstance(v, str) for v in value.values()):
            raise ValueError()
        return value
    except (OSError, ValueError, TypeError):
        raise RuntimeError("汉化 API 译表与原件不符，请保留文件并核对。") from None
