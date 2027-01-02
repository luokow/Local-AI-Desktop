"""Link verified, shared standalone Python entry points to a trusted Local AI release."""
import argparse
from collections import Counter
import hashlib
from importlib.machinery import PathFinder
import importlib.util
import json
import os
from pathlib import Path, PureWindowsPath
import re
import stat
import sys
import tempfile


STORE = ".local-ai-tools"
SCRIPTS = "Resources/hanhua/tools"
EXE = "QwenLocalChat.WinUI.exe"
REDIRECTED = stat.FILE_ATTRIBUTE_REPARSE_POINT | stat.FILE_ATTRIBUTE_OFFLINE | 0x40000  # recall on open


def sha(data):
    return hashlib.sha256(data).hexdigest()


def document(raw):
    def unique(pairs):
        obj = dict(pairs)
        if len(obj) != len(pairs):
            raise ValueError("Duplicate JSON key")
        return obj
    obj = json.loads(raw, object_pairs_hook=unique)
    if not isinstance(obj, dict):
        raise ValueError("Expected a JSON object")
    return obj


def digest(value):
    if not isinstance(value, str) or not re.fullmatch("[a-fA-F0-9]{64}", value):
        raise ValueError("Invalid SHA-256")
    return value.lower()


def version(value):
    if not isinstance(value, str) or not re.fullmatch(r"[0-9]+(?:\.[0-9]+){2,3}", value):
        raise ValueError("Invalid release version")
    return value


def plain(path, directory=False):
    info = path.lstat()
    kind = stat.S_ISDIR if directory else stat.S_ISREG
    if (not kind(info.st_mode) or getattr(info, "st_file_attributes", 0) & REDIRECTED
            or (not directory and info.st_nlink != 1)):
        raise ValueError(f"Not a plain local {'directory' if directory else 'file'}: {path}")
    return path


def directory(path):
    if not path.is_absolute() or path.drive.startswith("\\\\") or ".." in path.parts:
        raise ValueError(f"Expected an absolute local path without traversal: {path}")
    for part in (*reversed(path.parents), path):
        plain(part, directory=True)
    return path


def relative(name):
    if not isinstance(name, str):
        raise ValueError("Invalid inventory path")
    parts = name.replace("\\", "/").split("/")
    if (any(not p or p.endswith((".", " ")) or PureWindowsPath(p).is_reserved() for p in parts)
            or re.search(r'[:*?"<>|\x00-\x1f]', name)):
        raise ValueError(f"Invalid inventory path: {name}")
    return Path(*parts)


def baseline(pack, comparison, rollback):
    directory(comparison.parent)
    raw = plain(comparison).read_bytes()
    base = document(raw)
    if Path(base["standalone"]) != pack / "tools":
        raise ValueError("Comparison belongs to a different tool root")
    originals, bundled, statuses = {}, {}, Counter()
    if not isinstance(base["entries"], dict) or not isinstance(base["standaloneBat"], dict):
        raise ValueError("Invalid comparison inventory")
    seen = set()
    for name, row in base["entries"].items():
        path = relative(name)
        if path.as_posix().casefold() in seen:
            raise ValueError(f"Duplicate comparison path: {name}")
        seen.add(path.as_posix().casefold())
        old, new = row["independent"], row["bundled"]
        if old is not None:
            old = digest(old)
        if new is not None:
            new = digest(new)
        status = ("bundled_only" if not old else "independent_only" if not new
                  else "same" if old == new else "different")
        if not (old or new) or row["status"] != status:
            raise ValueError(f"Inconsistent comparison: {name}")
        statuses[status] += 1
        if path.suffix == ".py" and path.name == name and new:
            bundled[name] = new
            if old:
                originals[name] = old
    if not originals or ("values" in base and statuses != base["values"]):
        raise ValueError("Incomplete standalone script inventory")
    if not rollback:
        for name, expected in base["standaloneBat"].items():
            if relative(name).name != name or not name.lower().endswith(".bat"):
                raise ValueError(f"Invalid batch name: {name}")
            verified(pack / name, digest(expected))
    return dict(pack=str(pack), originals=originals, bundled=bundled,
                version=version(base["version"]), manifest=digest(base["manifest"]),
                comparison=sha(raw), batches=len(base["standaloneBat"]))


def release(install, state, pin=None):
    """Check the executable and the complete hanhua payload before choosing a worker."""
    folder = directory(install / SCRIPTS)
    raw = plain(install / "release-manifest.json").read_bytes()
    manifest = document(raw)
    current = version(manifest["Version"])
    same = current == state["version"]
    if (same and sha(raw) != state["manifest"]) or (pin is not None and sha(raw) != digest(pin)):
        raise ValueError("Release differs from verified manifest")
    if manifest["Executable"] != EXE or not isinstance(manifest["Files"], list):
        raise ValueError("Not a Local AI release")
    scripts, hashes, seen = {}, {}, set()
    for row in manifest["Files"]:
        path = relative(row["Path"])
        key = path.as_posix().casefold()
        size, expected = row["Length"], digest(row["Sha256"])
        if key in seen or key == "release-manifest.json" or type(size) is not int or size < 0:
            raise ValueError(f"Invalid release entry: {path}")
        seen.add(key)
        if path == Path(EXE):
            if expected != digest(manifest["ExecutableSha256"]):
                raise ValueError("Inconsistent executable hash")
            data = verified(install / EXE, expected)
        elif path.parent == Path(SCRIPTS) and path.suffix == ".py":
            data = verified(folder / path.name, expected)
            scripts[path.name] = data
            hashes[path.name] = expected
        elif Path(SCRIPTS).parent in path.parents:
            resource = install / path
            directory(resource.parent)
            with plain(resource).open("rb") as stream:
                if resource.stat().st_size != size or hashlib.file_digest(stream, "sha256").hexdigest() != expected:
                    raise ValueError(f"Release resource changed: {path}")
            continue
        else:
            continue
        if len(data) != size:
            raise ValueError(f"Invalid release length: {path}")
    if EXE.casefold() not in seen or not state["originals"].keys() <= scripts.keys():
        raise ValueError("Missing main executable or shared release scripts")
    if same and hashes != state["bundled"]:
        raise ValueError("Bundled inventory differs from comparison")
    if {p.name for p in folder.iterdir() if p.suffix.lower() == ".py"} != scripts.keys():
        raise ValueError("Unlisted Python scripts in release")
    return scripts, dict(version=current, manifest=sha(raw), bundled=len(scripts))


def shim(helper_hash, state_hash):
    # The wrapper is identical for all entry points. Do not import a helper by name
    # from the old scripts folder (the Unity play bridge adds it to sys.path).
    return f'''# Local AI standalone entry
def _local_ai_entry():
    import os, sys
    tools = os.path.dirname(os.path.abspath(__file__))
    pack = os.path.dirname(tools)
    def key(path):
        return os.path.normcase(os.path.realpath(path)) + os.sep
    previous = sys.path[:]
    exclude = (key(pack),)
    caller = getattr(sys.modules["__main__"], "__file__", "") or ""
    if os.path.basename(caller).lower() == "hanhua_unity_play.py":
        exclude += (key(os.path.dirname(caller)),)
    sys.path[:] = [p for p in previous if p and not key(p).startswith(exclude)]
    import hashlib
    file = os.path.join(pack, "{STORE}", "bridge.py")
    with open(file, "rb") as f:
        code = f.read()
    if hashlib.sha256(code).hexdigest() != "{helper_hash}":
        raise RuntimeError("Local AI bridge changed")
    scope = {{"__file__": file, "__name__": "_local_ai_bridge"}}
    exec(compile(code, file, "exec"), scope)
    scope["forward"](globals(), "{state_hash}", previous)
_local_ai_entry()
'''.encode("utf-8")


class ScriptSet:
    """Pin sibling imports to one verified snapshot, including deferred imports.

    Neither stale bytecode nor a mid-session upgrade can switch a sibling.
    Original modules keep their old __file__ even when backed by saved bytes.
    """

    def __init__(self, folder, scripts):
        self.folder = folder
        self.scripts = scripts

    def find_spec(self, fullname, path=None, target=None):
        name = fullname + ".py"
        if name in self.scripts:
            return importlib.util.spec_from_file_location(fullname, self.folder / name, loader=self)

    def create_module(self, spec):
        return None

    def exec_module(self, module):
        self.execute(module.__name__ + ".py", vars(module))

    def execute(self, name, namespace):
        file = str(self.folder / name)
        namespace["__file__"] = file
        namespace["__loader__"] = self
        if namespace["__name__"] != "__main__":
            spec = importlib.util.spec_from_file_location(namespace["__name__"], file, loader=self)
            namespace.update(__spec__=spec, __cached__=spec.cached)
        exec(compile(self.scripts[name], file, "exec"), namespace)


def select_scripts(store, state, state_hash, independent):
    tools = directory(store.parent / "tools")
    # A child launched through the same old entry must keep its parent's
    # source. The inherited value can only narrow the verified selection.
    key = "LOCAL_AI_HANHUA_SOURCE_" + state_hash
    pin = os.environ.get(key)
    if not independent and pin != "originals":
        try:
            # A killed link/rollback can leave an original main beside wrappers.
            expected = sha(shim(state["bridge"], state_hash))
            for name in state["originals"]:
                verified(tools / name, expected)
            install = Path(state["install"])
            scripts, info = release(install, state, pin=pin)
            os.environ[key] = info["manifest"]
            return ScriptSet(install / SCRIPTS, scripts)
        except (OSError, ValueError, KeyError, TypeError) as exc:
            if pin is not None:
                raise RuntimeError("汉化工具已变更或缺件，请检查已保存的进度，重新打开后继续。") from exc
            # Never retry after business code starts; it can already have written files.
            print(f"Local AI fallback: {exc}. Loading verified standalone scripts.", file=sys.stderr)
    if not independent:
        os.environ[key] = "originals"
    backup = directory(store / "originals")
    return ScriptSet(tools, {n: verified(backup / n, expected)
                             for n, expected in state["originals"].items()})


def workspace_mit(pack):
    """Only an explicitly matching Local AI workspace can override the sibling environment."""
    default = pack.parent / "tools/manga-image-translator"
    try:
        workspace = os.environ.get("QWEN_LOCAL_CHAT_ROOT", "").strip()
        home = Path(os.environ.get("LOCALAPPDATA", ""))
        if not workspace and home.is_absolute():
            workspace = (home / "Local AI/workspace.txt").read_text("utf-8-sig").strip()
        if Path(workspace).is_absolute():
            settings = document((Path(workspace) / "data/settings.json").read_bytes())
            selected = Path(settings["hanhua_pack_root"])
            mit = Path(settings["hanhua_mit_root"])
            if selected.is_absolute() and selected.resolve() == pack and mit.is_absolute():
                return mit
    except (ValueError, TypeError, OSError, KeyError, RuntimeError):
        pass
    return default


def forward(namespace, state_hash, previous_path):
    store = directory(Path(__file__).parent)
    state = document(verified(store / "link.json", state_hash))
    pack = store.parent
    name = Path(namespace["__file__"]).name
    if pack != Path(state["pack"]) or name not in state["originals"]:
        raise ValueError("Unregistered entry point")
    # Standalone-only clients (e.g. MTool and LinguaGacha configuration)
    # import shared helpers too. Keep their original dependency set and settings.
    main = Path(getattr(sys.modules["__main__"], "__file__", "") or "")
    independent = main.parent == pack / "tools" and main.name not in state["originals"]
    loader = select_scripts(store, state, state_hash, independent)
    for script in loader.scripts:
        module = script[:-3]
        if module in sys.modules and module != namespace["__name__"]:
            raise ImportError(f"Refusing mixed tool modules: {module} already loaded")
    sys.meta_path.insert(0, loader)
    if independent:
        sys.path[:] = previous_path
    elif loader.folder != pack / "tools":
        # Keep generated launchers on the entry point used to create them.
        # Only the verified bridge supplies this mapping, never a work folder.
        loader.local_ai_launchers = {n: pack / "tools" / n for n in state["originals"]}
        sys.dont_write_bytecode = True
        sys.path.insert(0, str(loader.folder))
        os.environ["HANHUA_PACK_ROOT"] = str(pack)
        if not os.environ.get("LOCAL_AI_HANHUA_WORK_ROOT", "").strip():
            os.environ["LOCAL_AI_HANHUA_WORK_ROOT"] = str(pack / "work")
        if not os.environ.get("HANHUA_MIT_ROOT", "").strip():
            os.environ["HANHUA_MIT_ROOT"] = str(workspace_mit(pack))
        if namespace["__name__"] == "__main__":
            sys.argv[0] = str(loader.folder / name)
            if name == "one_click_rm.py" and "--output-root" not in sys.argv[1:]:
                sys.argv.extend(("--output-root", str(pack)))
    del namespace["_local_ai_entry"]
    loader.execute(name, namespace)


def verified(path, expected):
    data = plain(path).read_bytes()
    if sha(data) != expected:
        raise ValueError(f"File changed: {path}")
    return data


def check_imports(tools, originals):
    # The first import in a generated launcher runs before our loader exists.
    # Never remove a third-party package or cache to force our module to win.
    for name in originals:
        spec = PathFinder.find_spec(name[:-3], [str(tools)])
        if not spec or not spec.origin or Path(spec.origin) != tools / name:
            raise ValueError(f"Import missing or shadowed: {tools / name}")
    cache = tools / "__pycache__"
    if os.path.lexists(cache):
        for path in directory(cache).glob("*.pyc"):
            stem, tag, *_ = path.name.split(".")
            if tag == sys.implementation.cache_tag and stem + ".py" in originals:
                with plain(path).open("rb") as stream:
                    header = stream.read(8)
                if header[4:] == b"\x01\x00\x00\x00":  # PEP 552 unchecked hash
                    raise ValueError(f"Unchecked bytecode bypasses the entry point: {path}")


def replace(path, before, after):
    pending = None
    try:
        with tempfile.NamedTemporaryFile(dir=directory(path.parent), delete=False) as stream:
            pending = Path(stream.name)
            stream.write(after)
            stream.flush()
            os.fsync(stream.fileno())
        if plain(path).read_bytes() != before:
            raise ValueError(f"File changed during operation: {path}")
        os.replace(pending, path)
    finally:
        if pending is not None:
            pending.unlink(missing_ok=True)


def prepare(store, state, helper, receipt, sources):
    # Commit the complete recovery set before replacing even the first script.
    with tempfile.TemporaryDirectory(dir=store.parent) as folder:
        staged = Path(folder) / STORE
        (staged / "originals").mkdir(parents=True)
        for name, data in sources.items():
            p = staged / "originals" / name
            p.write_bytes(data)
            verified(p, state["originals"][name])
        (staged / "bridge.py").write_bytes(helper)
        (staged / "link.json").write_bytes(receipt)
        verified(staged / "bridge.py", state["bridge"])
        verified(staged / "link.json", sha(receipt))
        staged.rename(store)


def switch(edits):
    changed = []
    try:
        for path, (before, after) in edits.items():
            replace(path, before, after)
            changed.append(path)
        for path in changed:
            verified(path, sha(edits[path][1]))
    except (OSError, ValueError, KeyboardInterrupt):
        for path in reversed(changed):
            before, after = edits[path]
            replace(path, after, before)
        raise


def encode(state):
    return json.dumps(state, ensure_ascii=False, indent=2).encode()


def registration(pack, install, receipt, wrapper, *, create):
    """Bind only the explicitly linked pair, outside the user-selected pack."""
    home = directory(Path(os.environ["LOCALAPPDATA"]))
    folder = home / "LocalAI" / "hanhua-links"
    if folder.is_relative_to(pack) or folder.is_relative_to(install):
        raise ValueError("Registration must be separate from the pack and installation")
    path = folder / (sha(receipt) + ".json")
    record = encode(dict(pack=str(pack), install=str(install), wrapper=sha(wrapper)))
    if create:
        for item in (folder.parent, folder):
            item.mkdir(exist_ok=True)
            directory(item)
        if not os.path.lexists(path):
            with tempfile.TemporaryDirectory(dir=folder) as work:
                staged = Path(work) / path.name
                staged.write_bytes(record)
                staged.rename(path)
    if os.path.lexists(path):
        directory(folder)
        verified(path, sha(record))
    return path


def deploy(action, pack, install, comparison, pin=None):
    if action not in ("check", "link", "rollback"):
        raise ValueError("Unknown operation")
    tools = directory(pack / "tools")
    rollback = action == "rollback"
    base = baseline(pack, comparison, rollback)
    originals = base["originals"]
    store = pack / STORE
    backup = store / "originals"
    saved = os.path.lexists(store)
    retarget = {}
    details = {}
    if not rollback:
        check_imports(tools, originals)
        directory(install)
        if install.resolve().is_relative_to(pack.resolve()) or pack.resolve().is_relative_to(install.resolve()):
            raise ValueError("Installation and pack must be separate directories")
        _, details = release(install, base, pin)
    if saved:
        directory(backup)
        receipt = plain(store / "link.json").read_bytes()
        state = document(receipt)
        if state != dict(base, bridge=state["bridge"], install=state["install"]):
            raise ValueError("Backup does not match the supplied comparison")
        if not rollback:
            if state["bridge"] != sha(Path(__file__).read_bytes()):
                raise ValueError("Saved bridge does not match the trusted deployment tool")
            verified(store / "bridge.py", state["bridge"])
            if Path(state["install"]) != install:
                if receipt != encode(state):
                    raise ValueError("Modified link receipt")
                state["install"] = str(install)
                updated = encode(state)
                retarget[store / "link.json"] = receipt, updated
                receipt = updated
    else:
        if rollback:
            raise ValueError("Missing recovery set")
        helper = Path(__file__).read_bytes()
        state = dict(base, install=str(install), bridge=sha(helper))
        receipt = encode(state)
    wrapper = shim(state["bridge"], sha(receipt))
    sources, edits = {}, {}
    for name, expected in originals.items():
        path = tools / name
        source = verified(backup / name if saved else path, expected)
        data = plain(path).read_bytes() if saved else source
        if retarget and data != source:
            raise ValueError(f"Restore originals before changing installation: {path}")
        if data != source and not (saved and data == wrapper):
            raise ValueError(f"Unregistered edit: {path}")
        sources[name] = source
        target = source if rollback else wrapper
        if data != target:
            edits[path] = data, target
    if not rollback:
        binding = registration(pack, install, receipt, wrapper, create=action == "link")
        details.update(registration=str(binding), registered=binding.is_file())
    if action != "check":
        if not saved:
            prepare(store, state, helper, receipt, sources)
        switch(retarget | edits)
    return dict(action=action, managed=sorted(originals), changed=0 if action == "check" else len(edits),
                planned=len(edits), backup=str(backup), install=state["install"],
                comparison=base["comparison"], batches=base["batches"], **details)


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("action", choices=("check", "link", "rollback"),
                        help="Read-only preview, back up and link, or restore the original scripts")
    parser.add_argument("--pack-root", required=True, type=Path, help="Absolute original pack root containing tools/")
    parser.add_argument("--install-root", type=Path, help="Trusted directory containing release-manifest.json")
    parser.add_argument("--comparison", required=True, type=Path, help="Trusted pre-link comparison.json (absolute)")
    parser.add_argument("--manifest-sha256", help="Expected release-manifest.json for this operation")
    args = parser.parse_args()
    if args.action != "rollback" and not args.install_root:
        parser.error("--install-root is required for check and link")
    try:
        report = deploy(args.action, args.pack_root, args.install_root, args.comparison, args.manifest_sha256)
        # Native PowerShell pipes can use an OEM code page even with Python -X utf8.
        print(json.dumps(report))
    except (OSError, ValueError, KeyError, TypeError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
