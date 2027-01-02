"""Launch one Unity game and fill its new runtime text while it is running."""
from __future__ import annotations

import argparse
import msvcrt
import os
import secrets
import subprocess
import sys
import tempfile
import threading
import time
from collections.abc import Callable
from contextlib import ExitStack
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import BinaryIO, Protocol
from urllib.parse import parse_qs, urlparse

TOOLS = Path(__file__).resolve().parent
sys.path.insert(0, str(TOOLS))

import one_click_unity  # noqa: E402
import unity_native_prepare as native_assets  # noqa: E402
import unity_xuat  # noqa: E402

RETRY_AFTER_MODEL_UNAVAILABLE_SECONDS = 20.0
XUAT_STARTUP_GRACE_SECONDS = 90.0
XUAT_STARTUP_RETRY_SECONDS = 5.0
LOCK_NAME = ".hanhua-unity-auto-fill.lock"
LOG_NAME = "hanhua-unity-auto-fill.log"
_ROOT_GATES: dict[Path, threading.Lock] = {}


def root_gate(root: Path) -> threading.Lock:
    return _ROOT_GATES.setdefault(root.resolve(), threading.Lock())


class RuntimeEndpoint:
    """XUnity CustomTranslate endpoint, bound only to loopback for one game."""

    def __init__(self, root: Path, translate: Callable[[list[str]], list[str]]):
        self.root = root
        self.translate = translate
        self.token = secrets.token_urlsafe(24)
        self.gate = root_gate(root)
        self.folder = unity_xuat.text_dir(root)
        self.confirmed_table_keys, _ = unity_xuat.japanese_string_table_review(self.folder)
        self.contextual_only = unity_xuat.contextual_only_string_table_keys(self.folder)
        self.english = ini_value(root / "BepInEx/config/AutoTranslatorConfig.ini", "General", "FromLanguage") == "en"
        self.dictionary_stamp: tuple | None = None
        self.dictionary: dict[str, str] = {}
        endpoint = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):  # noqa: N802
                if self.headers.get("Host") != f"127.0.0.1:{endpoint.server.server_port}":
                    self.send_error(403)
                    return
                request = urlparse(self.path)
                if request.path != f"/translate/{endpoint.token}":
                    self.send_error(404)
                    return
                query = parse_qs(request.query)
                text = (query.get("text") or [""])[0]
                if not text:
                    self.send_error(400)
                    return
                try:
                    with endpoint.gate:
                        translated = endpoint.translate_text(text)
                except OSError as exc:
                    session_log(endpoint.root, f"运行时记录写入失败：{type(exc).__name__}")
                    self.send_error(503)
                    return
                data = translated.encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "text/plain; charset=utf-8")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def log_message(self, _format, *_args):
                return

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.server.daemon_threads = True
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)

    def translate_text(self, text: str) -> str:
        # A global display callback cannot choose among multiple shipped values.
        if text in self.contextual_only:
            return text
        if self.english and native_assets.english_prose(text):
            path = self.folder / native_assets.ENGLISH_DICTIONARY
            table = unity_xuat.parse_xuat(path)
            if native_assets.english_translation(text, table.get(text, "")):
                return table[text]
            known = unity_xuat.load_all_maps(self.folder).get(text, "")
            if native_assets.english_translation(text, known):
                return known
            if text not in table:
                table[text] = text
                unity_xuat.write_xuat(path, table)
            try:
                one_click_unity.fill_english_sources(self.root, [text], native_assets.ENGLISH_DICTIONARY)
            except (OSError, RuntimeError, ValueError) as exc:
                session_log(self.root, f"新英文对白已保留，翻译服务暂不可用：{type(exc).__name__}")
                return text
            translated = unity_xuat.parse_xuat(path).get(text, "")
            if not native_assets.english_translation(text, translated):
                return text
            session_log(self.root, "已自动补译 1 条英文对白，译文已保存并返回游戏。")
            return translated
        if not unity_xuat.looks_jp(text):
            return text
        stamp = []
        for path in unity_xuat.dictionary_paths(self.folder):
            try:
                info = path.stat()
            except FileNotFoundError:
                continue
            stamp.append((path.name, info.st_mtime_ns, info.st_size))
        if tuple(stamp) != self.dictionary_stamp:
            self.dictionary = unity_xuat.load_all_maps(self.folder)
            self.dictionary_stamp = tuple(stamp)
        existing = self.dictionary.get(text)
        if existing and existing != text and not unity_xuat.HIRA_RE.search(existing):
            if unity_xuat.safe_body(text,existing):
                return existing
            unity_xuat.record_runtime_unmatched(self.root, text)
            session_log(self.root,"已有译文正文异常或图形标记不符，保留原句，等候剧情审校。")
            return text
        if text not in self.confirmed_table_keys and not unity_xuat.unmatched_has_kana(text):
            return text
        unity_xuat.record_runtime_unmatched(self.root, text)
        positions = None
        if "HANHUA_API_BATCH" in os.environ:
            from workspace_api import ApiFailure, positions_for
            try:
                positions = positions_for(self.folder, os.environ.get("HANHUA_API_SCOPE", ""), "Japanese", shared_unity=True)
            except ApiFailure:
                session_log(self.root, "汉化 API 请求或连接待核，本句未发送。")
                return text
            if not positions.pending([text]):
                session_log(self.root, "此句的 API 结果已记录或待核，不再自动发送。")
                return text
            from unity_api_evidence import capture_many
            evidence = capture_many(self.root, [text])
            if text in evidence:
                import json
                evidence[text]["job"] = json.loads(os.environ["HANHUA_API_BATCH"])["job_id"]
            positions.change([text], "unknown", evidence=evidence)
        try:
            values = self.translate([text])
        except Exception as exc:  # Keep the ledger entry when the service is unavailable.
            if positions:
                positions.failed([text], exc)
            session_log(self.root, f"新句已保留，翻译服务暂不可用：{type(exc).__name__}")
            return text
        result = unity_xuat.record_runtime_translation(self.root, text, values[0] if values else "")
        if "HANHUA_API_BATCH" in os.environ:
            from workspace_api import saved_batch
            try:
                saved_batch(result is not None)
                positions.change([text], "saved")
            except RuntimeError:
                session_log(self.root, "汉化 API 结果或落盘状态待核，已暂停新请求。")
                return text
        if result is None:
            session_log(self.root, "新句已保留，译文尚未通过校验。")
            return text
        session_log(self.root, "已自动补译 1 条，译文已保存并返回游戏。")
        return result

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.server.server_port}/translate/{self.token}"

    def start(self) -> None:
        self.thread.start()

    def close(self) -> None:
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=2)


def ini_value(path: Path, section: str, key: str) -> str:
    current = ""
    if not path.is_file():
        return current
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        stripped = line.strip()
        if stripped.startswith("[") and stripped.endswith("]"):
            current = stripped[1:-1]
        elif current.lower() == section.lower() and stripped.lower().startswith(key.lower() + "="):
            return stripped.partition("=")[2]
    return ""


@dataclass(frozen=True)
class RuntimeConfig:
    original: bytes | None
    temporary: bytes
    values: tuple[str, str, str]


def configure_runtime_endpoint(root: Path, url: str) -> tuple[Path, RuntimeConfig]:
    config = root / "BepInEx" / "config" / "AutoTranslatorConfig.ini"
    original = config.read_bytes() if config.is_file() else None
    config.parent.mkdir(parents=True, exist_ok=True)
    handle, filename = tempfile.mkstemp(dir=config.parent, suffix=".tmp")
    staged = Path(filename)
    try:
        with os.fdopen(handle, "wb") as output:
            output.write(original or b"")
        previous = (ini_value(staged, "Service", "Endpoint"), ini_value(staged, "Service", "FallbackEndpoint"),
                    ini_value(staged, "Custom", "Url"))
        unity_xuat.set_ini_key(staged, "Service", "Endpoint", "CustomTranslate")
        unity_xuat.set_ini_key(staged, "Service", "FallbackEndpoint", "")
        unity_xuat.set_ini_key(staged, "Custom", "Url", url)
        state = RuntimeConfig(original, staged.read_bytes(), previous)
        staged.replace(config)
        return config, state
    finally:
        staged.unlink(missing_ok=True)


def ensure_runtime_output(root: Path) -> None:
    """XUnity needs an output file at load time for its Mono reload path."""
    path = unity_xuat.dump_path(root)
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("\ufeff\n", encoding="utf-8")


def restore_runtime_endpoint(config: Path, url: str, previous: RuntimeConfig) -> None:
    if not config.is_file():
        return
    # Adding an empty [Custom] section would invalidate the recorded install
    # hash. Restore the exact file only if nothing else changed during play.
    if config.read_bytes() == previous.temporary:
        if previous.original is None:
            config.unlink()
        else:
            config.write_bytes(previous.original)
        return
    if ini_value(config, "Service", "Endpoint") != "CustomTranslate" or ini_value(config, "Custom", "Url") != url:
        return
    unity_xuat.set_ini_key(config, "Service", "Endpoint", previous.values[0])
    if not ini_value(config, "Service", "FallbackEndpoint"):
        unity_xuat.set_ini_key(config, "Service", "FallbackEndpoint", previous.values[1])
    unity_xuat.set_ini_key(config, "Custom", "Url", previous.values[2])


class RunningGame(Protocol):
    def poll(self) -> int | None: ...


def capture_stamp(root: Path) -> tuple[tuple[str, int, int], ...]:
    """Watch IL2CPP's ledger and XUnity's built-in dump for Mono games."""
    paths = (unity_xuat.runtime_unmatched_ledger_path(root), unity_xuat.dump_path(root),
             unity_xuat.text_dir(root) / native_assets.ENGLISH_DICTIONARY)
    values = []
    for path in paths:
        try:
            stat = path.stat()
        except OSError:
            continue
        values.append((path.name, stat.st_mtime_ns, stat.st_size))
    return tuple(values)


def pending_source_signature(root: Path) -> frozenset[str]:
    """Stable identities of catch-up work, excluding files this watcher writes."""
    folder = unity_xuat.text_dir(root)
    mapping = unity_xuat.load_all_maps(folder, skip_names={unity_xuat.VARIANT_NAME})
    table_keys, accepted_same_form = unity_xuat.japanese_string_table_review(folder)
    contextual_only = unity_xuat.contextual_only_string_table_keys(folder)
    pending = {
        "jp:" + source
        for source in unity_xuat.pending_for_catch_up(
            mapping,
            japanese_string_table_keys=table_keys,
            accepted_same_form_keys=accepted_same_form,
            contextual_only_keys=contextual_only,
        )
    }
    english = unity_xuat.parse_xuat(folder / native_assets.ENGLISH_DICTIONARY)
    pending.update(
        "en:" + source
        for source, translated in english.items()
        if not native_assets.english_translation(source, translated)
    )
    return frozenset(pending)


def session_log(root: Path, message: str) -> None:
    line = time.strftime("%Y-%m-%d %H:%M:%S") + " " + message
    unity_xuat.log(line)
    path = root / "BepInEx" / "config" / LOG_NAME
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as stream:
        stream.write(line + "\n")


def xuat_is_still_starting(root: Path, started_at: float, now: float) -> bool:
    """A Chainloader-only log is an IL2CPP startup state, not a hook verdict."""
    if now - started_at > XUAT_STARTUP_GRACE_SECONDS:
        return False
    report = unity_xuat.diagnose_hooks(root)
    if report.code != "xuat_missing" or not report.exists:
        return False
    try:
        log = unity_xuat.bepinex_log_path(root).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return False
    return "Chainloader initialized" in log and "Loading XUnity" not in log


def acquire_lock(root: Path) -> BinaryIO | None:
    """Use a Windows-held per-game byte lock which releases on process death."""
    # Lock acquisition must not manufacture BepInEx before the install
    # preflight has decided that its existing files are ours to touch.
    path = root / LOCK_NAME
    path.parent.mkdir(parents=True, exist_ok=True)
    handle = path.open("a+b")
    try:
        handle.seek(0)
        if path.stat().st_size == 0:
            handle.write(b"0")
            handle.flush()
        handle.seek(0)
        msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        return handle
    except OSError:
        handle.close()
        return None


def release_lock(root: Path, handle: BinaryIO | None) -> None:
    if handle is None:
        return
    try:
        handle.seek(0)
        msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
    finally:
        handle.close()


def auto_fill_while_playing(
    root: Path,
    game: RunningGame,
    *,
    fill: Callable[..., int] = one_click_unity.run_fill,
    sleep: Callable[[float], None] = time.sleep,
    poll_seconds: float = 1.0,
) -> None:
    """Fill changed ledgers once, retrying only while the selected model is absent."""
    # Start from no acknowledged ledger.  This also imports a record written at
    # the very end of a previous session before automatic filling existed.
    previous: tuple[tuple[str, int, int], ...] | None = None
    retry_at: float | None = None
    started_at = time.monotonic()
    while game.poll() is None:
        current = capture_stamp(root)
        now = time.monotonic()
        changed = bool(current) and current != previous
        retry_due = retry_at is not None and now >= retry_at
        if changed or retry_due:
            if changed:
                # The plugin appends one TSV record. Do not read a partial row.
                sleep(min(poll_seconds, 0.25))
                current = capture_stamp(root)
            before = pending_source_signature(root)
            old_auto = os.environ.get("HANHUA_UNITY_AUTO_FILL")
            os.environ["HANHUA_UNITY_AUTO_FILL"] = "1"
            try:
                with root_gate(root):
                    rc = fill(root, catch_up=True, assets_prepared=True)
                    remaining = pending_source_signature(root) if rc == 0 else frozenset(("retry",))
            finally:
                if old_auto is None:
                    os.environ.pop("HANHUA_UNITY_AUTO_FILL", None)
                else:
                    os.environ["HANHUA_UNITY_AUTO_FILL"] = old_auto
            # A fill rewrites dictionaries/variants. Acknowledge that output so it
            # cannot masquerade as a fresh plugin source on the next poll.
            previous = capture_stamp(root)
            if one_click_unity.cloud_translation() and (rc in {2,3} or rc == 0 and remaining):
                session_log(root, "API 补译未完成，已暂停自动补译。请先核对服务记录。")
                return
            if rc == 0 and not remaining:
                retry_at = None
            elif rc in {2, 3}:
                session_log(root, "仍有待译运行时文本，20 秒后重试。")
                retry_at = now + RETRY_AFTER_MODEL_UNAVAILABLE_SECONDS
            elif rc == 0 and remaining == before:
                session_log(root, "待译原文无新增且本轮无进展，暂停重复补译，等待新游玩文本。")
                retry_at = None
            elif rc == 0 and remaining:
                session_log(root, "仍有待译运行时文本，20 秒后继续补译。")
                retry_at = now + RETRY_AFTER_MODEL_UNAVAILABLE_SECONDS
            elif xuat_is_still_starting(root, started_at, now):
                session_log(root, "检测到 BepInEx 正在启动，等待 XUnity 加载后再补译。")
                retry_at = now + XUAT_STARTUP_RETRY_SECONDS
            else:
                unity_xuat.log("自动补译停止：翻译钩子不可用或词库写入失败。")
                return
        sleep(poll_seconds)


def game_env() -> dict[str, str]:
    # The Python watcher owns service settings. Neither game launch path needs them.
    return {key: value for key, value in os.environ.items()
            if not key.startswith("HANHUA_") and not key.endswith("_API_KEY")
            and key not in {"API_KEY", "LOCAL_AI_HANHUA_WORK_ROOT"}}


def community_game_env(root: Path) -> dict[str, str]:
    env = game_env()
    plugins = root / "BepInEx" / "plugins"
    if not plugins.is_dir():
        return env
    # Doorstop has a per-process opt-out. Preserve an existing mod installation.
    stock_dirs = {"xunity.autotranslator", "xunity.resourceredirector"}
    for dll in plugins.rglob("*.dll"):
        parts = dll.relative_to(plugins).parts
        if parts[0].lower() not in stock_dirs and not (
            len(parts) == 1 and parts[0].lower() == "autotranslator.il2cpp.bruteforcefix.dll"
        ):
            return env
    patchers = root / "BepInEx" / "patchers"
    if patchers.is_dir() and any(patchers.rglob("*.dll")):
        return env
    env["DOORSTOP_DISABLE"] = "TRUE"
    return env


def play_community(root: Path, exe: Path, args: list[str], community) -> int:
    game = subprocess.Popen([str(exe), *args], cwd=root, env=community_game_env(root))
    session_log(root, f"游戏已启动 PID={game.pid}，使用 Naninovel 原生本地化。")
    last_assets = None
    acknowledged = False
    while game.poll() is None:
        signature = community.asset_signature(root)
        changed = last_assets is not None and signature != last_assets
        last_assets = signature
        if acknowledged and not changed:
            try:
                return game.wait(timeout=RETRY_AFTER_MODEL_UNAVAILABLE_SECONDS)
            except subprocess.TimeoutExpired:
                continue
        pending = community.community_pending(root)
        if not pending and not changed:
            acknowledged = True
            continue
        session_log(root, f"游戏运行中自动补译 {len(pending)} 条剧本原文。")
        old_auto = os.environ.get("HANHUA_UNITY_AUTO_FILL")
        os.environ["HANHUA_UNITY_AUTO_FILL"] = "1"
        try:
            with root_gate(root):
                rc = one_click_unity.run_fill(root, catch_up=True, assets_prepared=True)
        except (OSError, RuntimeError, ValueError) as exc:
            session_log(root, f"剧本补译暂未完成：{exc}")
            rc = 3
        finally:
            if old_auto is None:
                os.environ.pop("HANHUA_UNITY_AUTO_FILL", None)
            else:
                os.environ["HANHUA_UNITY_AUTO_FILL"] = old_auto
        remaining = community.community_pending(root)
        if not remaining:
            session_log(root, "待补剧本已写入原生语言文件，游戏下次读取剧本时生效。")
            acknowledged = True
            continue
        if one_click_unity.cloud_translation():
            session_log(root, "API 补译未完成，已保留待译原文。请先核对服务记录。")
            return game.wait()
        if rc not in {0, 2, 3} or (rc == 0 and set(remaining) == set(pending)):
            session_log(root, f"仍有 {len(remaining)} 条原文未通过校验，已保留。")
            acknowledged = True
            continue
        acknowledged = False
        try:
            game.wait(timeout=RETRY_AFTER_MODEL_UNAVAILABLE_SECONDS)
        except subprocess.TimeoutExpired:
            continue
    return game.wait()


def launch_and_watch(root: Path, exe_name: str, *, game_args: list[str] | None = None) -> int:
    root = root.resolve()
    exe = (root / exe_name).resolve()
    if exe.parent != root or not exe.is_file():
        raise RuntimeError("启动器找不到同目录的 Unity 游戏 exe。")
    lock = acquire_lock(root)
    try:
        if lock is None:
            session_log(root, "已有同一游戏的自动补译进程，本次启动被拒绝。")
            return 2
        with one_click_unity.live_translation(root):
            return _start_game(root, exe, game_args)
    finally:
        release_lock(root, lock)


def _start_game(root: Path, exe: Path, game_args: list[str] | None) -> int:
    import unity_nani_community as community

    if community.prepared_community(root).get("ready"):
        return play_community(root, exe, game_args or [], community)
    endpoint = RuntimeEndpoint(root, one_click_unity.make_translate(root, automatic=True))
    with ExitStack() as cleanup:
        endpoint.start()
        cleanup.callback(endpoint.close)
        ensure_runtime_output(root)
        config, previous = configure_runtime_endpoint(root, endpoint.url)
        cleanup.callback(restore_runtime_endpoint, config, endpoint.url, previous)
        game = subprocess.Popen([str(exe), *(game_args or [])], cwd=root, env=game_env())
        auto_fill_while_playing(root, game)
        result = game.wait()
        manifest = native_assets.read_manifest(root)
        if manifest.get("records"):
            with root_gate(root):
                message = native_assets.publish(root, manifest, playing=False)
            if message:
                session_log(root, message)
        return result


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Unity 游玩时自动补译")
    parser.add_argument("--launch", action="store_true")
    parser.add_argument("root", type=Path)
    parser.add_argument("exe_name")
    args = parser.parse_args(argv)
    if not args.launch:
        parser.error("需要 --launch")
    # Only the desktop app's --play path opts into a cloud engine. Older
    # standalone launchers call --launch directly, without a generated bridge.
    private = {k: v for k, v in os.environ.items()
               if k.startswith("HANHUA_API_") or k.endswith("_API_KEY")
               or k in {"API_KEY", "HANHUA_CLOUD_CONFIG", "HANHUA_UNITY_ENGINE"}}
    try:
        for name in private:
            os.environ.pop(name)
        return launch_and_watch(args.root, args.exe_name)
    finally:
        os.environ.update(private)


if __name__ == "__main__":
    raise SystemExit(main())
