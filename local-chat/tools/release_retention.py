"""Inventory local builds, save sealed staging payloads and restore into a new directory.

No deletion or installation. Supply trusted local manifests. Keep the release manifest
in place, retain independent setup/source/receipt files, and protect live baselines.
"""
import argparse
import gzip
import hashlib
import json
import os
from pathlib import Path, PureWindowsPath
import re
import stat
import time


def check(path, directory=False):
    path = Path(os.path.abspath(path))
    for part in (*reversed(path.parents), path):
        s = part.lstat()
        if stat.S_ISLNK(s.st_mode) or getattr(s, "st_file_attributes", 0) & 0x40400:
            raise ValueError(f"Redirected or offline: {part}")
        if part == path and not (stat.S_ISDIR if directory else stat.S_ISREG)(s.st_mode):
            raise ValueError(f"Unexpected file type: {path}")
    return path


def manifest(path):
    raw = check(path).read_bytes()
    obj = json.loads(raw.decode("utf-8-sig"))
    if not re.fullmatch(r"\d+(?:\.\d+){2,3}", obj["Version"]) or not obj["Files"]:
        raise ValueError("Not a versioned release")
    files = {}
    for f in obj["Files"]:
        name = f["Path"].replace("\\", "/")
        key = name.casefold()
        if (PureWindowsPath(name).anchor or ":" in name or key in files or key == "release-manifest.json"
                or any(not p or p.endswith((" ", ".")) or (os.path.isreserved(p) if hasattr(os.path, "isreserved") else PureWindowsPath(p).is_reserved())
                       for p in name.split("/"))
                or not re.fullmatch(r"[a-fA-F0-9]{64}", f["Sha256"]) or f["Length"] < 0):
            raise ValueError(f"Invalid release entry: {name}")
        files[key] = (name, f["Sha256"].lower(), f["Length"])
    exe = files.get("qwenlocalchat.winui.exe")
    if not exe or exe[1] != obj["ExecutableSha256"].lower():
        raise ValueError("Main executable not covered")
    return raw, obj["Version"], files


def listing(root):
    for f in root.iterdir():
        s = f.lstat()
        if stat.S_ISLNK(s.st_mode) or getattr(s, "st_file_attributes", 0) & 0x40400:
            raise ValueError(f"Redirected or offline: {f}")
        if stat.S_ISDIR(s.st_mode):
            yield from listing(f)
        elif stat.S_ISREG(s.st_mode):
            yield f
        else:
            raise ValueError(f"Unexpected item: {f}")


def read_object(store, sha, size):
    obj = check(store / (sha + ".gz"))
    with gzip.open(obj, "rb") as stream:
        content = stream.read(size + 1)
    if len(content) != size or hashlib.sha256(content).hexdigest() != sha:
        raise ValueError(f"Damaged archive object: {sha}")
    return content


def save(folder, store, *, rate=0, verified=None, existing_only=False):
    folder, store = check(folder, True), check(store, True)
    if store.is_relative_to(folder) or folder.is_relative_to(store):
        raise ValueError("Separate archive and working tree required")
    mf = folder / "release-manifest.json"
    raw, version, files = manifest(mf)
    if folder.name != f"LocalAI-{version}-win-x64":
        raise ValueError("Directory version mismatch")
    actual = {p.relative_to(folder).as_posix().casefold(): p for p in listing(folder) if p != mf}
    if actual.keys() != files.keys():
        raise ValueError("Missing or extra files in staging directory")
    result = []
    verified = {} if verified is None else verified
    for key, (name, sha, size) in files.items():
        path = actual[key]
        before = path.stat()
        if before.st_nlink != 1 or getattr(before, "st_file_attributes", 0) & 7 or before.st_size != size:
            raise ValueError(f"Linked, protected or changed file: {path}")
        content = path.read_bytes()
        if hashlib.sha256(content).hexdigest() != sha:
            raise ValueError(f"Wrong payload: {path}")
        obj = store / (sha + ".gz")
        if not existing_only and not obj.exists():
            with gzip.open(obj, "xb", compresslevel=1) as out:
                out.write(content)
        osig = obj.lstat()
        marker = (osig.st_ino, osig.st_size, osig.st_mtime_ns)
        if verified.get(sha) != marker:
            if read_object(store, sha, size) != content:
                raise ValueError("Object verification failed")
            verified[sha] = marker
        del content
        after = path.stat()
        if (before.st_ino, before.st_size, before.st_mtime_ns) != (after.st_ino, after.st_size, after.st_mtime_ns):
            raise ValueError(f"Changed while reading: {path}")
        result.append(dict(path=str(path), sha=sha, size=size, ticks=after.st_mtime_ns // 100 + 116444736000000000))
        if rate and size >= 65536:
            time.sleep(size / rate)
    mid = hashlib.sha256(raw).hexdigest()
    kept = store / (mid + ".json")
    if not existing_only and not kept.exists():
        with kept.open("xb") as out:
            out.write(raw)
    if check(kept).read_bytes() != raw or check(mf).read_bytes() != raw:
        raise ValueError("Manifest changed")
    return dict(version=version, root=str(folder), manifest=mid, store=str(store), entries=result)


def restore(mf, store, target):
    raw, version, files = manifest(mf)
    store = check(store, True)
    check(target.parent, True)
    target.mkdir(exist_ok=False)
    for name, sha, size in files.values():
        path = target / name
        path.parent.mkdir(exist_ok=True, parents=True)
        check(path.parent, True)
        with path.open("xb") as out:
            out.write(read_object(store, sha, size))
        if hashlib.sha256(path.read_bytes()).hexdigest() != sha:
            raise ValueError(f"Restored file mismatch: {path}")
    with (target / "release-manifest.json").open("xb") as out:
        out.write(raw)
    return dict(version=version, verified=len(files), target=str(target))


def ready(folder, store, plan):
    """Repeat the comparison without repairing a missing object or accepting a partial list."""
    raw = check(plan).read_bytes()
    recorded = json.loads(raw)
    actual = save(folder, store, rate=100 * 1024**2, existing_only=True)
    if actual != recorded:
        raise ValueError("Archive plan and staging contents differ")
    return hashlib.sha256(raw).hexdigest()


def verify(folder, store, verified=None):
    """Verify a closed staging directory against its preserved manifest and actual store."""
    folder, store = check(folder, True), check(store, True)
    mf = folder / "release-manifest.json"
    raw, version, files = manifest(mf)
    mid = hashlib.sha256(raw).hexdigest()
    if (folder.name != f"LocalAI-{version}-win-x64"
            or check(store / (mid + ".json")).read_bytes() != raw):
        raise ValueError("Wrong archived manifest or version")
    if any(p != mf for p in listing(folder)):
        raise ValueError("Unexpected files remain in staging directory")
    verified = set() if verified is None else verified
    for _, sha, size in files.values():
        if (sha, size) not in verified:
            read_object(store, sha, size)
            verified.add((sha, size))
    return dict(version=version, archived=len(files), manifest=mid)


VERSION = re.compile(r"\d+(?:\.\d+){2,3}")
SHA256 = re.compile(r"[a-fA-F0-9]{64}")


def digest(path):
    path = check(path)
    before = path.stat()
    sha = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            sha.update(block)
    after = check(path).stat()
    if (after.st_ino, after.st_size, after.st_mtime_ns) != (before.st_ino, before.st_size, before.st_mtime_ns):
        raise ValueError(f"Changed release artifact: {path}")
    return dict(path=str(path), bytes=before.st_size, sha256=sha.hexdigest())


def artifact_ok(version, name, expected):
    """Check a policy artifact locally; a bad policy is a preserve signal, not permission."""
    if not isinstance(expected, dict) or set(expected) != {"path", "bytes", "sha256"}:
        return False
    try:
        path = Path(expected["path"])
        if not path.is_absolute() or ".." in path.parts:
            return False
        actual = digest(path)
        if (type(expected["bytes"]) is not int or expected["bytes"] <= 0
                or not isinstance(expected["sha256"], str) or not SHA256.fullmatch(expected["sha256"])
                or actual["bytes"] != expected["bytes"]
                or actual["sha256"] != expected["sha256"].lower()):
            return False
        if name == "installer" and path.name != f"LocalAI-Setup-{version}.exe":
            return False
        if name == "source" and path.name != f"{version}-source.zip":
            return False
        if name == "manifest":
            if path.name != "release-manifest.json":
                return False
            return json.loads(path.read_text(encoding="utf-8-sig")).get("Version") == version
        return True
    except (OSError, ValueError, TypeError, AttributeError):
        return False


def github_release_ok(version, release, installer):
    """Validate retained download evidence only.  This function intentionally never contacts GitHub."""
    if not isinstance(release, dict) or set(release) != {"tag", "asset_name", "bytes", "sha256", "download_receipt"}:
        return False
    receipt = release["download_receipt"]
    if (release["tag"] != "v" + version or release["asset_name"] != f"LocalAI-Setup-{version}.exe"
            or release["bytes"] != installer["bytes"] or release["sha256"] != installer["sha256"]
            or not isinstance(receipt, dict) or set(receipt) != {"path", "sha256"}):
        return False
    try:
        receipt_path = Path(receipt["path"])
        if not receipt_path.is_absolute() or ".." in receipt_path.parts:
            return False
        evidence = digest(receipt_path)
        if evidence["sha256"] != receipt["sha256"] or not SHA256.fullmatch(receipt["sha256"]):
            return False
        recorded = json.loads(receipt_path.read_text(encoding="utf-8-sig"))
        return (recorded.get("repository") == "luokow/Local-AI-Desktop"
                and recorded.get("downloaded") is True
                and type(recorded.get("run")) is int and recorded["run"] > 0
                and re.fullmatch(r"[0-9a-f]{40}", recorded.get("commit", "")) is not None
                and recorded.get("tag") == release["tag"]
                and recorded.get("asset_name") == release["asset_name"]
                and recorded.get("bytes") == release["bytes"]
                and recorded.get("sha256") == release["sha256"])
    except (OSError, ValueError, TypeError, AttributeError):
        return False


def rotation(policy, packages):
    """Classify declared releases.  Results are advisory and never name deletion targets."""
    if not isinstance(policy, dict) or set(policy) != {"schema", "current_version", "rollback_versions", "releases"}:
        raise ValueError("Invalid rotation policy schema")
    if (policy["schema"] != 1 or not isinstance(policy["current_version"], str)
            or not VERSION.fullmatch(policy["current_version"])):
        raise ValueError("Invalid rotation policy version")
    rollback = policy["rollback_versions"]
    releases = policy["releases"]
    if (not isinstance(rollback, list) or len(rollback) != 2
            or not all(isinstance(v, str) and VERSION.fullmatch(v) for v in rollback)
            or len(set(rollback)) != 2
            or policy["current_version"] in rollback or not isinstance(releases, dict)
            or any(not isinstance(v, str) or not VERSION.fullmatch(v) for v in releases)
            or any(version not in releases for version in [policy["current_version"], *rollback])):
        raise ValueError("Invalid rotation policy rollback set")
    by_version = {}
    for package in packages:
        match = re.fullmatch(r"LocalAI-Setup-([\d.]+)\.exe", Path(package["path"]).name, re.I)
        if match:
            by_version.setdefault(match.group(1), set()).add(package["sha256"])
    results = []
    flags = ("stable", "rollback_verified", "replaced", "independent_delivery", "in_use", "awaiting_acceptance")
    for version, record in sorted(releases.items(), key=lambda item: tuple(map(int, item[0].split("."))), reverse=True):
        decision, reason = "preserve", "unknown_state"
        if not isinstance(record, dict) or not VERSION.fullmatch(version):
            reason = "invalid_policy_record"
        elif any(not isinstance(record.get(flag), bool) for flag in flags) or record.get("change") not in {"minor", "major"}:
            reason = "invalid_policy_record"
        elif not isinstance(record.get("artifacts"), dict) or set(record["artifacts"]) != {"installer", "source", "manifest"}:
            reason = "artifact_mismatch"
        else:
            verified = {name: artifact_ok(version, name, expected)
                        for name, expected in record["artifacts"].items()}
            installer = record["artifacts"]["installer"]
            if not all(verified.values()):
                reason = "artifact_mismatch"
            elif by_version.get(version, set()) - {installer["sha256"].lower()}:
                reason = "same_version_conflict"
            elif version in (policy["current_version"], *rollback) and (
                    not record["stable"] or not record["rollback_verified"] or record["awaiting_acceptance"]):
                reason = "unverified_required_release"
            elif version == policy["current_version"]:
                reason = "required_current"
            elif version in rollback:
                reason = "required_rollback"
            elif record["in_use"]:
                reason = "in_use"
            elif record["awaiting_acceptance"]:
                reason = "awaiting_acceptance"
            elif record["independent_delivery"]:
                reason = "independent_delivery"
            elif not record["stable"] or not record["rollback_verified"]:
                reason = "not_verified_stable"
            elif not record["replaced"]:
                reason = "not_replaced"
            elif record["change"] == "major":
                if github_release_ok(version, record.get("github_release"), installer):
                    decision, reason = "published_major_review_candidate", "published_major_replaced"
                else:
                    reason = "major_not_publicly_verified"
            elif record["change"] == "minor":
                decision, reason = "ordinary_cleanup_candidate", "replaced_minor_no_independent_use"
        results.append(dict(version=version, decision=decision, reason=reason))
    # A bad required package must not displace the preceding good fallback.
    if sum(item["reason"] in {"required_current", "required_rollback"} for item in results) != 3:
        for item in results:
            if item["decision"] != "preserve":
                item.update(decision="preserve", reason="incomplete_rollback_chain")
    return results


def audit(root, policy=None):
    """Find staging trees independently of prior plans, without entering links."""
    root = check(root, True)
    found, packages = [], []
    def fail(exc):
        raise exc
    for base, dirs, names in os.walk(root, onerror=fail):
        here = Path(base)
        if here == root and root.name == "artifacts" and root.parent.name == "codex":
            dirs[:] = [d for d in dirs if d.startswith("local-ai-") and d != "local-ai-release-store"]
        dirs[:] = [d for d in dirs if not (getattr((here / d).lstat(), "st_file_attributes", 0) & 1024
                                          or (here / d).is_symlink())]
        for name in names:
            if re.fullmatch(r"LocalAI-Setup-[\d.]+\.exe", name, re.I):
                p = check(here / name)
                packages.append(digest(p))
        if re.fullmatch(r"LocalAI-[\d.]+-win-x64", here.name, re.I):
            dirs.clear()
            items = [p for p in listing(here) if p != here / "release-manifest.json"]
            if items:
                found.append(dict(root=str(here), count=len(items), bytes=sum(p.stat().st_size for p in items)))
    report = dict(expanded=found, installers=packages)
    if policy is not None:
        report["rotation"] = rotation(policy, packages)
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument("--audit", type=Path)
    action.add_argument("--save", type=Path)
    action.add_argument("--ready", type=Path)
    action.add_argument("--verify", type=Path)
    action.add_argument("--restore", type=Path)
    parser.add_argument("--policy", type=Path, help="read-only JSON release rotation policy; valid with --audit")
    parser.add_argument("--store", type=Path)
    parser.add_argument("--plan", type=Path)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    if args.audit:
        if args.policy:
            try:
                policy = json.loads(check(args.policy).read_text(encoding="utf-8-sig"))
            except (OSError, ValueError, json.JSONDecodeError) as exc:
                parser.error(f"Cannot read rotation policy: {exc}")
        else:
            policy = None
        report = audit(args.audit, policy)
    elif args.policy:
        parser.error("--policy requires --audit")
    elif args.ready:
        if not args.store or not args.plan:
            parser.error("Specify --store and --plan")
        report = dict(plan=ready(args.ready, args.store, args.plan))
    elif args.verify:
        if not args.store:
            parser.error("Specify --store")
        report = verify(args.verify, args.store)
    else:
        if not args.store or not args.output:
            parser.error("Specify --store and an unused --output")
        if args.save:
            if args.output.resolve().is_relative_to(args.save.resolve()):
                parser.error("Keep the record outside staging")
            plan = save(args.save, args.store, rate=100 * 1024**2)
            with args.output.open("x", encoding="utf-8") as out:
                json.dump(plan, out, ensure_ascii=False)
            report = dict(version=plan["version"], files=len(plan["entries"]), manifest=plan["manifest"])
        else:
            report = restore(args.restore, args.store, args.output)
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
