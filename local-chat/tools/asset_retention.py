"""Read-only inventory of frozen Local AI evidence and versioned runtime copies.

Never follows junctions, writes to tasks, modifies a runtime or decides which
versions can be retired. Callers must protect active tasks and recovery points.
"""
import argparse
from collections import defaultdict
import hashlib
import json
import os
from pathlib import Path, PureWindowsPath
import re
import time
from urllib.parse import unquote

from release_retention import check


def digest(path, delay):
    h = hashlib.sha256()
    with path.open("rb") as stream:
        while chunk := stream.read(1024 * 1024):
            h.update(chunk)
            if delay:
                time.sleep(delay * len(chunk) / 1048576)
    return h.hexdigest()


def eligible(relative):
    """Only historical UI evidence and known isolated artwork, never user files."""
    parts = tuple(part.lower() for part in relative.parts)
    if relative.suffix.lower() not in {".png", ".jpg", ".jpeg", ".webp", ".bmp"}:
        return False
    if any(re.search(r"backup|restore|rollback|wallpaper|壁纸|chat.history|chat.logs|^\.git$|^userdata$|^user.data$|^runtime$|^output$", p)
           for p in parts):
        return False
    if parts[0] == "checks":
        return True
    if parts[0] in {"title-check", "acceptance", "installed-validation", "screenshots", "validation"}:
        return True
    return any(parts[i:i+4] in {
        ("local-chat", "src", "qwenlocalchat.winui", "assets"),
        ("local-chat", "tests", "qwenlocalchat.uitests", "baselines")
    } for i in range(1, len(parts) - 3)) and parts[0] in {"work", "build", "candidate", "joined-src", "buildsrc", "joined"}


def artwork(root, protected, build_folders=None):
    for task in root.iterdir():
        if not re.fullmatch(r"local-ai-.+-\d{8}", task.name) or task.name.lower() in protected:
            continue
        if task.is_symlink() or getattr(task.lstat(), "st_file_attributes", 0) & 0x40400 or not task.is_dir():
            continue
        stack = [task]
        while stack:
            folder = stack.pop()
            with os.scandir(folder) as items:
                for item in items:
                    if item.is_symlink() or getattr(item.stat(follow_symlinks=False), "st_file_attributes", 0) & 0x40400:
                        continue
                    p = Path(item.path)
                    if item.is_dir(follow_symlinks=False):
                        if folder.name.lower() == "qwenlocalchat.winui" and item.name.lower() in {"bin", "obj", "apppackages"}:
                            if build_folders is not None:
                                build_folders.append(str(p))
                            continue
                        if item.name.lower() not in {".git", "node_modules", "bin", "obj", "artifacts", "output",
                                                     "backup", "rollback", "runtime", "userdata", "user-data", "models"}:
                            stack.append(p)
                    elif item.is_file(follow_symlinks=False) and eligible(p.relative_to(task)):
                        yield "image", p, None


def engines(manifests):
    for path in manifests:
        doc = json.loads(check(path).read_text(encoding="utf-8-sig"))
        directory = check(Path(doc["path"]).parent, True)
        if (doc["verified"] is not True or directory.name != "bin" or
                not re.fullmatch(r"[\w-]+-b\d+-r\d+", directory.parent.name) or
                directory.parent.parent.name != "llama-qwen4" or
                set(doc["hashes"]) != {p.name for p in directory.iterdir()}):
            raise ValueError("Unexpected runtime layout or inventory")
        for name, expected in doc["hashes"].items():
            if name.lower().endswith(".dll"):
                yield "library", directory / name, expected.lower()


def stamp(p):
    s = p.lstat()
    return (s.st_dev, s.st_ino, s.st_size, s.st_mtime_ns, s.st_nlink, getattr(s, "st_file_attributes", 0))


def project_build_directories(project):
    """Report exact intermediate directories, never infer they can be removed."""
    for name in ("bin", "obj", "AppPackages"):
        candidate = project / "src" / "QwenLocalChat.WinUI" / name
        try:
            check(candidate, True)
        except FileNotFoundError:
            continue
        yield str(candidate)


def inventory(candidates, delay=0.01):
    # A new release can match yesterday's already shared evidence. Such evidence
    # may be a reference only when every name belongs to the scanned set.
    buckets = defaultdict(dict)
    physical = defaultdict(dict)
    for kind, raw, expected in candidates:
        p = check(raw)
        state = stamp(p)
        device, ident, size, _, links, flags = state
        if flags & 0x407 or not size or (kind == "image" and size < 65536):
            continue
        key = (kind, device, size, p.name.lower() if kind == "library" else p.suffix.lower())
        physical[device, ident][p] = (key, state, expected)
    linked = 0
    for names in physical.values():
        key, state, expected = next(iter(names.values()))
        if state[4] > 1:
            linked += 1
        if state[4] != len(names) or len(set(names.values())) != 1:
            continue
        buckets[key][min(names)] = (state, expected)
    groups = []
    redundant = 0
    for (kind, _, size, _), entries in buckets.items():
        if len(entries) < 2 and kind != "library":
            continue
        matches = defaultdict(list)
        shared = {}
        for p, (state, expected) in sorted(entries.items()):
            actual = digest(p, delay)
            if stamp(check(p)) != state or (expected is not None and actual != expected):
                raise ValueError(f"Changed file or incorrect manifest: {p}")
            rec = dict(path=str(p), ident=str(state[1]), stamp=state[3] // 100 + 116444736000000000)
            if state[4] > 1:
                shared[actual] = rec
            else:
                matches[actual].append(rec)
        for sha, copies in matches.items():
            extra = len(copies) if sha in shared else len(copies) - 1
            if extra > 0:
                groups.append(dict(kind=kind, sha=sha, size=size, copies=copies, shared_reference=shared.get(sha)))
                redundant += extra * size
    return dict(groups=groups, already_shared=linked, redundant_bytes=redundant)


def screen_path(task, name, record=False, keep=False):
    """A review lists explicit task-relative files, never folders or patterns."""
    rel = PureWindowsPath(name)
    if (rel.anchor or ":" in name or not rel.parts or
            any(part in ("", ".", "..") or part.endswith((" ", ".")) or
                re.search(r'[?*<>|"]', part) for part in re.split(r"[\\/]", name))):
        raise ValueError("Unsafe evidence path")
    if record:
        if rel.suffix.lower() not in {".md", ".html", ".json", ".log"}:
            raise ValueError("Missing validation record")
    elif (len(rel.parts) < 2 or rel.suffix.lower() != ".png" or any(
            re.search(r"^(?:\.git|src|work|build|output|publish|data|private|assets|resources|runtime|"
                      r"models|saves?|original|fixtures?|test-inputs?|inputs?|baselines?|installer|user[-_]?data)$"
                      r"|backup|restore-point|rollback|wallpaper|壁纸|chat[-_ ]?(?:history|logs?)", part, re.I)
            for part in rel.parts)):
        raise ValueError("Not a reviewable capture")
    elif not keep and re.search(r"(?:^|[-_./\\])(?:fail(?:ed|ure)?|errors?|red\d*)(?:$|[-_./\\])", name, re.I):
        raise ValueError("Not a reviewable capture")
    return check(task.joinpath(*rel.parts))


def screens(root, protected, groups):
    """Check completed scene selections. Never infer disposability from age or names."""
    if not groups:
        raise ValueError("No completed scenes")
    root = check(root, True)
    taken, files, reports = set(), defaultdict(list), defaultdict(dict)
    for group in groups:
        name = group["task"]
        if (not re.fullmatch(r"local-ai-[\w-]+-\d{8}", name) or name.lower() in protected
                or not group["keep"] or not group["reason"].strip()):
            raise ValueError("Protected task or incomplete scene")
        task = check(root / name, True)
        record = screen_path(task, group["record"], record=True)
        if record not in reports[task]:
            text = unquote(record.read_text(encoding="utf-8-sig")).replace("\\", "/").casefold()
            if not text.strip():
                raise ValueError("Empty validation record")
            reports[task][record] = text
    citations = {task: "\n".join(records.values()) for task, records in reports.items()}
    cited = set()
    for i, group in enumerate(groups):
        task = root / group["task"]
        text = citations[task]
        for role in ("keep", "extra"):
            for item in group[role]:
                path = screen_path(task, item, keep=role == "keep")
                # A bare filename is ambiguous. An explicit directory can
                # distinguish the selected run from a previous run of it.
                basename = path.name.casefold()
                if role == "extra" and basename in text:
                    for match in re.finditer(re.escape(basename), text):
                        prefix = text[:match.start()].rstrip()
                        if not prefix.endswith("/") or prefix.endswith(("./", path.parent.name.casefold() + "/")):
                            cited.add(path)
                            break
                key = str(path).casefold()
                if key in taken:
                    raise ValueError("Conflicting or repeated selection")
                taken.add(key)
                state = stamp(path)
                if not state[2] or state[5] & 0x407:
                    raise ValueError(f"Protected or empty capture: {path}")
                files[state[:2]].append((path, state, role, i))
    review, blocked, total = [], [], 0
    for names in files.values():
        path, state, _, _ = names[0]
        extras = [(p, i) for p, _, role, i in names if role == "extra"]
        if not extras:
            continue
        if (len(extras) != state[4] or any(s != state for _, s, _, _ in names)
                or any(p in cited for p, _ in extras)):
            blocked.extend(str(p) for p, _ in extras)
            continue
        sha = digest(path, 0)
        for p, i in extras:
            if stamp(check(p)) != state:
                raise ValueError(f"Changed capture: {p}")
            review.append(dict(path=str(p), group=i, ident=str(state[1]), size=state[2],
                               stamp=state[3] // 100 + 116444736000000000, links=state[4], sha=sha))
        total += state[2]
    return dict(review=review, blocked=blocked, candidate_bytes=total)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--artifacts", type=Path, required=True)
    parser.add_argument("--protect", action="append", required=True, help="Task directory name, once per protected task")
    parser.add_argument("--engine-manifest", type=Path, action="append", default=[])
    parser.add_argument("--screens", type=Path, help="Review an explicit list of completed screenshot groups only")
    parser.add_argument("--report", type=Path, required=True)
    args = parser.parse_args()
    root = check(args.artifacts, True)
    protected = {v.lower() for v in args.protect}
    for name in args.protect:
        if Path(name).name != name or not name.startswith("local-ai-"):
            parser.error("Supply an existing task name, without separators")
        check(root / name, True)
    build_folders = list(project_build_directories(Path(__file__).resolve().parents[1]))

    def candidates():
        yield from engines(args.engine_manifest)
        yield from artwork(root, protected, build_folders)

    if args.screens:
        if args.engine_manifest:
            parser.error("Review engine manifests separately")
        plan = check(args.screens).read_bytes()
        data = screens(root, protected, json.loads(plan.decode("utf-8-sig")))
        data["plan_sha256"] = hashlib.sha256(plan).hexdigest()
    else:
        data = inventory(candidates())
        data["build_directories_for_review"] = sorted(build_folders)
    data["protected"] = sorted(protected)
    check(args.report.parent, True)
    with args.report.open("x", encoding="utf-8") as out:
        json.dump(data, out, ensure_ascii=False, indent=1)
    print(json.dumps({k: len(v) if k in {"groups", "review", "blocked"} else v for k, v in data.items()}))


if __name__ == "__main__":
    main()
