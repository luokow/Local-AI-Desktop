"""Synthetic A11 reproduction. Managed mode starts only Python workers and loopback."""
import argparse
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
import os
from pathlib import Path
import shutil
import socket
from threading import Thread
from types import SimpleNamespace

from api_recovery_checks import active, check_no_leaks, read
from api_recovery_hanhua import Game, JOB, SESSION, SCOPE, TOOLS, key, local_env
from api_recovery_probe import new_output, preflight
from api_recovery_receiver import KEYS, MODELS, TRANSLATE, digest, png, put, receiver, require


CHOSEN, OTHER, MANUAL = "この物語の結末です。", "もう一つの結末です。", "另一个结局的手改。"


@contextmanager
def image_peer(out):
    peer = SimpleNamespace(records=[], errors=[], phase="idle")

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_POST(self):
            self.connection.settimeout(5)
            try:
                require(self.path == TRANSLATE and self.headers["Host"] == peer.address, "route")
                require(self.headers["Authorization"] == "Bearer " + KEYS["A"], "wrong-credential")
                size = int(self.headers["Content-Length"])
                require(0 < size < 65536, "request-size")
                body = json.loads(self.rfile.read(size))
                require(body == dict(model=MODELS["hanhua"], messages=[dict(role="user",
                    content=json.dumps([CHOSEN], ensure_ascii=False))],
                    translation_options=dict(source_lang="Japanese", target_lang="Chinese")), "unselected-content")
                require(peer.phase == ("drop" if not peer.records else "raised") and len(peer.records) < 2, "replay")
                before = read(peer.ledger)
                require(before["job_id"] == JOB and before["session_id"] == SESSION and before["scope_id"] == SCOPE
                        and before["limit"] == before["sent"] == len(peer.records) + 1 and before["unknown"] == before["sent"],
                        "reservation")
                peer.records.append(dict(phase=peer.phase, sent=before["sent"], limit=before["limit"],
                    inputHash=key(CHOSEN), entries=1, credential="A", endpoint="loopback"))
                put(out / "received.json", peer.records)
                if peer.phase == "drop":
                    self.connection.shutdown(socket.SHUT_RDWR)
                    return
                payload = json.dumps({"choices": [{"message": {"content": '["这个故事的结局。"]'},
                                                    "finish_reason": "stop"}]}).encode()
                self.send_response(200)
                self.send_header("Content-Length", str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)
            except Exception as exc:
                peer.errors.append(str(exc) if isinstance(exc, AssertionError) else type(exc).__name__)
                self.send_error(403)

    with HTTPServer(("127.0.0.1", 0), Handler) as server:
        peer.address = f"127.0.0.1:{server.server_port}"
        peer.base = "http://" + peer.address
        worker = Thread(target=server.serve_forever, args=(.05,))
        worker.start()
        try:
            yield peer
        finally:
            server.shutdown()
            worker.join(3)
            require(not worker.is_alive(), "receiver-still-running")
            require(not peer.errors, "receiver-" + ",".join(peer.errors))


def managed(out):
    root = out / "root"
    game = Game(root)
    work = root / "album"
    for part in ("typeset_in", "ocr_sidecars", "out"):
        (work / part).mkdir(parents=True)
    source = root / "page.png"
    source.write_bytes(png(1))
    original = digest(source.read_bytes())
    (work / "typeset_in/page.png").write_bytes(source.read_bytes())
    put(work / "ocr_sidecars/page_ocr.json", [dict(id=1, text=CHOSEN), dict(id=2, text=OTHER)])
    (work / "ocr_sidecars/page_translations.txt").write_text(
        f"[page.png]\n-- 1 --\ntext: {CHOSEN}\ntrans: \ncoords: [10,10, 70,10, 70,60, 10,60]\n"
        f"-- 2 --\ntext: {OTHER}\ntrans: {MANUAL}\ncoords: [10,80, 70,80, 70,110, 10,110]\n", encoding="utf8")
    table = work / "translations.json"
    put(table, {CHOSEN: "", OTHER: MANUAL})
    game.batches.mkdir(parents=True)
    game.pack.mkdir()
    steps = []
    with image_peer(out) as peer, local_env(root, peer):
        game.managed_fixture(peer)
        config = json.loads(os.environ["HANHUA_API_BATCH"])
        config["limit"] = 1
        peer.ledger = game.batches / (JOB + ".json")

        def fill(phase, calls, expected):
            peer.phase = phase
            os.environ["HANHUA_API_BATCH"] = json.dumps(config)
            pid, code, stdout, stderr = game.process([TOOLS / "fill_ocr_local.py", "--mt", "--leftover",
                                                      "--progress-jsonl", work])
            require(code == (0 if phase == "raised" else 1) and expected in stdout + stderr, phase + ".worker")
            require(not peer.errors and len(peer.records) == calls, phase + ".traffic")
            require(digest(source.read_bytes()) == original and read(table)[OTHER] == MANUAL, phase + ".changed")
            row = read(peer.ledger)
            steps.append(dict(phase=phase, pid=pid, exit=code, actualReceived=calls,
                counters={k: row[k] for k in ("sent", "limit", "received", "saved", "unknown")}))
            put(out / "steps.json", steps)
            peer.phase = "idle"

        def inspect(action, **more):
            request = dict(action=action, pack=str(game.pack), source=str(source), kind="image", work=str(work),
                ledger_dir=str(game.batches), job=JOB, session=SESSION, scope=SCOPE, **more)
            pid, code, stdout, _ = game.process([TOOLS / "api_reconcile.py"], request=request)
            require(code == 0 and len(peer.records) == 1, action + ".review")
            steps.append(dict(phase=action, pid=pid, exit=code, actualReceived=1))
            return json.loads(stdout)

        fill("drop", 1, "回执异常")
        old = peer.ledger.read_bytes()
        os.environ["HANHUA_API_SCOPE"] = "d" * 32
        fill("switched-scope", 1, "批次设置无效")
        del os.environ["HANHUA_API_SCOPE"]
        fill("no-scope", 1, "批次设置无效")
        os.environ["HANHUA_API_SCOPE"] = SCOPE
        fill("reopen", 1, "待核")
        # Preserve the exact pre-review state for the controller's private
        # queue test, without copying a catalog, connection or process locks.
        pending = out / "pending"
        shutil.copytree(work, pending / "album")
        shutil.copyfile(source, pending / source.name)
        (pending / game.batches.name).mkdir()
        snapshot = pending / game.batches.name / peer.ledger.name
        shutil.copyfile(peer.ledger, snapshot)
        require(snapshot.read_bytes() == old and read(pending / "album" / table.name) == {CHOSEN: "", OTHER: MANUAL},
                "pending-snapshot")
        result = inspect("inspect")
        row, = [r for r in result["rows"] if r["id"] == key(CHOSEN)]
        require(row["status"] == "unknown" and row["can_release"], "review.unknown")
        require(inspect("not_accepted", item=row["id"], token=result["token"])["done"], "review.commit")
        receipt = peer.ledger.with_suffix(".review")
        require(read(receipt)["unknown"] == 1 and old == peer.ledger.read_bytes(), "history-reset")
        require(inspect("refresh_review")["reviewed"] and old == peer.ledger.read_bytes(), "review.reload")
        fill("same-limit", 1, "上限")
        require(old == peer.ledger.read_bytes() and read(table)[CHOSEN] == "", "over-budget")
        config["limit"] = 2
        fill("raised", 2, "done")
        require(read(table)[CHOSEN] == "这个故事的结局。" and steps[-1]["counters"] ==
                dict(sent=2, limit=2, received=1, saved=1, unknown=1), "completion")
        for record in (peer.ledger, receipt):
            require(not any(value in str(read(record)) for value in (CHOSEN, OTHER, MANUAL, *KEYS.values())),
                    "unselected-content-in-counters")
        put(out / "result.json", dict(status="PASS", steps=steps, received=len(peer.records),
            unchangedOriginal=original, retainedManual=key(MANUAL), ledgerBefore=digest(old),
            ledgerAfter=digest(peer.ledger.read_bytes()), rawSourceInLedger=CHOSEN in peer.ledger.read_text(encoding="utf8")))


def desktop(args, out):
    """Controller only. Reuse the existing private candidate preflight and UI driver."""
    args.case = "hanhua"
    exe, hook = preflight(args, out)
    from api_recovery_desktop import Probe, contains, dialog, popup, pressed, stable, until, value, wait_dialog

    class Legacy(Probe):
        def prepare(self, root, packaged):
            super().prepare(root, packaged)
            path = self.data / "hanhua-sessions.json"
            doc = read(path)
            doc["shelved"] = [dict(Session=dict(Id=letter * 12, Title="同名译稿", Kind="game", Engine="localQwen",
                                                 SourcePath="", Glossary="港 = " + letter),
                                  Deleted=deleted, MovedAt="2026-12-01T00:00:00Z")
                              for letter, deleted in (("c", False), ("d", True))]
            put(path, doc)
            self.legacy = root / "legacy.json"
            put(self.legacy, dict(baseUrl=self.peer.base + "/legacy/v1", apiKey="loopback-dummy", model="legacy-mt"))
            self.old = self.legacy.read_bytes()
            path = self.data / "settings.json"
            put(path, dict(read(path), hanhua_cloud_config=str(self.legacy)))

        def check_shelf(self, step):
            entries = read(self.data / "hanhua-sessions.json").get("shelved", [])
            actual = [(entry["Session"]["Id"], entry["Deleted"], entry["Session"]["Glossary"]) for entry in entries]
            self.mark("shelf-" + step, kept=len(actual))
            require(actual == [("c" * 12, False, "港 = c"), ("d" * 12, True, "港 = d")],
                    "legacy.shelf-lost-" + step)

    with receiver("hanhua", out) as peer, local_env(out / "root", peer):
        probe = Legacy(exe, hook, out, peer)
        with probe.window("hanhua") as c:
            probe.check_shelf("before")
            probe.connect(c, "hanhua")
            probe.check_shelf("after-select")
            selected = probe.scope("hanhua")
            c.select("HanhuaEngine", "local")
            until(lambda: not active(probe.data, "hanhua").get("ApiScopeId"))
            c.select("HanhuaEngine", "aliyun")
            pressed(c, "HanhuaComposerStartButton")
            until(lambda: "HanhuaJobStatus" in c.req("rects")["bounds"]
                  and "本稿的 API 菜单" in value(c, "HanhuaJobStatus"))
            require(contains(c, "旧云端配置已保留"), "legacy.selection-warning")
            stable(c, peer, [])
            require(not list(probe.game.batches.glob("*.json")), "legacy.started")
            c.shot(out / "legacy-blocked.png")
            popup(c, "WorkspaceModelMenu", "QuickWorkspaceApi_0")
            until(lambda: active(probe.data, "hanhua").get("ApiScopeId") == selected)
            pressed(c, "HanhuaComposerStartButton")
            wait_dialog(c, "HanhuaApiSend", MODELS["hanhua"], peer.base + TRANSLATE, "游戏文件留在本机")
            c.set_value("HanhuaApiRequestLimit", "1")
            dialog(c, "cancel")
            stable(c, peer, [])
            require(probe.old == probe.legacy.read_bytes() and not list(probe.game.batches.glob("*.json")), "legacy.changed")
            probe.check_shelf("after-cancel")
            probe.mark("selected-again-and-cancelled")
        with probe.window("hanhua") as c:
            stable(c, peer, [])
            require(probe.scope("hanhua") == selected and probe.old == probe.legacy.read_bytes(), "legacy.restart")
            probe.check_shelf("after-reopen")
            probe.mark("restart-clean")
    peer.clean()
    check_no_leaks(out, peer)
    put(out / "result.json", dict(status="PASS", received=0, windows=probe.receipt["windows"]))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("mode", choices=("managed", "desktop"))
    parser.add_argument("--out")
    parser.add_argument("--exe", type=Path)
    parser.add_argument("--hook", type=Path)
    args = parser.parse_args()
    out = new_output(args.out, "guard-" + args.mode)
    if args.mode == "managed":
        managed(out)
    else:
        require(args.exe and args.hook, "desktop.requires-candidate-and-hook")
        desktop(args, out)
    print("PASS", out)
