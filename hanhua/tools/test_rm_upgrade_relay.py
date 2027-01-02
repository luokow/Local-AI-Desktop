"""Synthetic MZ upgrade through the real extraction, review and managed API paths."""
from collections import Counter
import hashlib
from http.server import BaseHTTPRequestHandler, HTTPServer
from importlib.util import find_spec
import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch
import uuid

import api_reconcile
import context_terms
import local_qwen
import rm_embed
import rm_text_review as review
import rm_texture_transfer as textures
import rm_version_prefill
import rm_version_window as versions
from test_story_review import cmd, speech


SHARED = r"\C[3]アオ\C[0]、あと\V[2]分だ。"
LOCKED = r"\C[3]阿苍\C[0]，还剩\V[2]分钟。"
OLD_BASE = r"\C[3]小碧\C[0]，还有\V[2]分钟。"
NEW_BASE = r"\C[3]阿碧\C[0]，还要等\V[2]分钟。"
BOAT, RAIL = "船に乗る", "列車に乗る"
CAPTAIN, CONDUCTOR = "船長", "車掌"
BEFORE, AFTER = "出発の準備だ。", "急いでくれ。"
OLD = {SHARED: OLD_BASE, BEFORE: "准备出发。", AFTER: "快点。", BOAT: "乘船", RAIL: "乘火车",
       CAPTAIN: "船长", CONDUCTOR: "列车长", "潮の駅": "潮汐车站", "アオ": "阿青"}
GUARDED, MANUAL = "鐘が鳴った。", "钟声响了。"
MENU, IMAGE = "航路を確認", "pictures/menu.png"
REMOVED = "旧桟橋は工事中だ。"
GLOSSARY = "\n".join(["灯台=灯塔", "未登場の岬=未出现的海角"] + [
    "#@context " + json.dumps(dict(source="アオ", speaker=speaker, target=target, note="LOCAL_NOTE"),
                              ensure_ascii=False)
    for speaker, target in ((CAPTAIN, "阿苍"), (CONDUCTOR, "阿碧"))])
JOB, SESSION, SCOPE, OTHER = "a" * 12, "b" * 12, "c" * 32, "e" * 32
TOOLS = Path(__file__).resolve().parent
managed_api = unittest.skipUnless(sys.platform == "win32" and find_spec("win32crypt"),
                                  "managed API fixture requires Windows and pywin32")


def read(path):
    return json.loads(path.read_text("utf-8-sig"))


def put(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2), "utf8")


def hashes(root):
    return {str(p.relative_to(root)): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(root.rglob("*")) if p.is_file()}


def additions():
    return {**{f"第{i:03d}便は灯台へ向かう。": f"第{i:03d}班船开往灯塔。" for i in range(1, 200)},
            MENU: "查看航线"}


def route(moved, target=11):
    seq = [cmd(102, [[BOAT, RAIL], -1, 0, 2, 0])]
    for index, (label, speaker, destination) in enumerate(((BOAT, CAPTAIN, target), (RAIL, CONDUCTOR, 12))):
        seq.extend([cmd(402, [index, label]), cmd(201, [0, destination, 4, 6, 2, 0], 1)])
        if moved and not index:
            seq.append(cmd(108, ["v2"], 1))  # A comment changes command offsets, not the branch.
        for text in (BEFORE, SHARED, AFTER, "アオ"):
            seq.extend(speech(speaker, text, 1))
        seq.append(cmd(0, [], 1))
    return [*seq, cmd(404), cmd(0)]


def edition(root, name, commands, table, *, image=None, extra=None):
    source, dest = root / name, root / "pack" / (name + "-cn")
    work = dest.parent / "work" / dest.name
    system = dict(gameTitle="潮の駅")
    if extra:
        system["terms"] = dict(commands=[""] * 11 + [MENU])
        lines = [c for text in extra if text != MENU for c in speech("", text)]
        put(source / "data/Map002.json", dict(events=[None, dict(id=1, pages=[dict(list=lines + [cmd(0)])])]))
    if image is not None:
        target = source / "img" / IMAGE
        target.parent.mkdir(parents=True)
        target.write_bytes(image)
        events = [None, dict(id=1, list=[*speech("", GUARDED), cmd(0)])]
        if REMOVED in table:
            events.append(dict(id=2, list=[*speech("", REMOVED), cmd(0)]))
        put(source / "data/CommonEvents.json", events)
    put(source / "data/System.json", system)
    put(source / "data/Actors.json", [None, dict(id=1, name=CAPTAIN), dict(id=2, name=CONDUCTOR)])
    put(source / "data/Map001.json", dict(events=[None, dict(id=1, pages=[dict(list=commands)])]))
    shutil.copytree(source, dest)
    (dest / "来源.txt").write_text(str(source), "utf8")
    items, locations = rm_embed.extract_game(source / "data")
    put(work / "locations.json", dict(count=len(items), locations=locations))
    put(work / "ManualTransFile.json", {k: table.get(k, "") for k in items})
    (work / "source.txt").write_text(str(source), "utf8")
    return review.load(source, dest, work)


def reopen(state):
    return review.load(state.source, state.dest, state.work)


def keep_image(old, image):
    """Seed a synthetic label report, then use the actual image review writer."""
    import rm_ui_session
    folder = old.work / "ui-review" / ("d" * 32)
    (folder / "images").mkdir(parents=True)
    original = "images/00000-source.png"
    (folder / original).write_bytes(image)
    item = dict(path=IMAGE, sha256=hashlib.sha256(image).hexdigest(), size=[180, 48], original=original,
                rows=[dict(text="戻る", status="pending", box=[59, 9, 121, 39], target="", reasons=[])])
    put(folder / "report.json", dict(items=[item]))
    rm_ui_session.publish(old.source, old.dest, old.work, folder / "report.json")
    rm_ui_session.Session(old.work).keep(0)


class Receiver(BaseHTTPRequestHandler):
    """A single local receiver. A dropped reply still has a real incoming body."""
    def log_message(self, *args):
        pass

    def do_POST(self):
        peer = self.server
        raw = self.rfile.read(int(self.headers["Content-Length"]))
        body = json.loads(raw)
        texts = json.loads(body["messages"][0]["content"])
        number = len(peer.receipts) + 1
        record = dict(number=number, phase=peer.phase, path=self.path, body=body, texts=texts,
                      sha256=hashlib.sha256(raw).hexdigest(),
                      selected=self.headers.get("Authorization") == "Bearer " + peer.secret,
                      reserved=read(peer.ledger))
        peer.receipts.append(record)
        if number == peer.drop:
            record["reply"] = None
            self.close_connection = True
            self.connection.shutdown(socket.SHUT_RDWR)
            return
        if number == 7 and peer.hold_table:
            # Windows readers without delete sharing prevent the atomic table replacement.
            peer.reader = peer.hold_table.open("rb")
        record["reply"] = [peer.answers.get(text, "不应发送") for text in texts]
        response = dict(choices=[dict(finish_reason="stop", message=dict(
            content=json.dumps(record["reply"], ensure_ascii=False)))])
        data = json.dumps(response).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


class UpgradeRelay(unittest.TestCase):
    def setUp(self):
        self.temp = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.root = self.temp
        if folder := os.environ.get("RM_UPGRADE_RELAY_EVIDENCE"):
            self.root = Path(folder).resolve() / self._testMethodName
            self.root.mkdir(parents=True, exist_ok=False)
        self.enterContext(patch.dict(os.environ, HANHUA_GLOSSARY=""))

    def start_receiver(self, answers, *, drop=None, glossary="", hold_table=None):
        import win32crypt
        peer = self.enterContext(HTTPServer(("127.0.0.1", 0), Receiver))
        self.peer = peer
        peer.secret, peer.receipts, peer.answers, peer.drop = uuid.uuid4().hex, [], answers, drop
        peer.hold_table, peer.reader = hold_table, None
        self.batches = self.root / "hanhua-api-batches"
        self.batches.mkdir()
        peer.ledger = self.batches / (JOB + ".json")
        url = f"http://127.0.0.1:{peer.server_port}/v1/chat/completions"
        peer.other_secret = uuid.uuid4().hex
        config = dict(Version=2, Services=[
            dict(Protocol="QwenMt", Endpoint=url, ApiKey=peer.secret,
                 Models=[dict(ScopeId=SCOPE, Model="synthetic-mt")]),
            dict(Protocol="QwenMt", Endpoint=url.replace("/v1/", "/other/"), ApiKey=peer.other_secret,
                 Models=[dict(ScopeId=OTHER, Model="synthetic-mt")])])
        catalog = self.temp / "hanhua-api.bin"
        catalog.write_bytes(win32crypt.CryptProtectData(json.dumps(config).encode(), None, None, None, None, 5))
        batch = dict(directory=str(self.batches), job_id=JOB, session_id=SESSION, scope_id=SCOPE,
                     limit=10, domains="", tm_list=[])
        home = str(self.temp)
        self.env = {k: v for k, v in os.environ.items()
                    if k.upper() in {"SYSTEMROOT", "WINDIR", "COMSPEC", "SYSTEMDRIVE", "PATH", "PATHEXT", "OS"}}
        self.env.update(TEMP=home, TMP=home, TMPDIR=home, USERPROFILE=home, HOME=home, APPDATA=home,
                        LOCALAPPDATA=home, LOCAL_AI_USER_ROOT=home, PYTHONNOUSERSITE="1",
                        NO_PROXY="127.0.0.1", HTTPS_PROXY="http://127.0.0.1:1", HTTP_PROXY="http://127.0.0.1:1",
                        HANHUA_CLOUD_CONFIG=str(catalog), HANHUA_API_BATCH=json.dumps(batch),
                        HANHUA_API_SCOPE=SCOPE, HANHUA_GLOSSARY=glossary, HANHUA_JOB_ID=JOB,
                        HANHUA_COVERAGE_RUN_ID=SESSION, OMP_NUM_THREADS="1", OPENBLAS_NUM_THREADS="1")
        thread = threading.Thread(target=peer.serve_forever, args=(0.05,), daemon=True)
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(peer.shutdown)

    def run_tool(self, script, *args, request=None):
        process = subprocess.run([sys.executable, "-B", "-X", "utf8", "-u", TOOLS / script, *args],
                                 env=self.env, cwd=self.root / "pack", capture_output=True, timeout=40,
                                 text=True, encoding="utf8", input=json.dumps(request) if request else "",
                                 creationflags=subprocess.CREATE_NO_WINDOW)
        self.assertFalse(any(secret in process.stdout + process.stderr
                             for secret in (self.peer.secret, self.peer.other_secret)))
        return process

    def translate(self, state, phase, expected):
        self.peer.phase = phase
        process = self.run_tool("one_click_rm.py", "--output-root", state.dest.parent,
                                "--progress-jsonl", state.source)
        put(self.root / "receipts.json", self.peer.receipts)
        put(self.root / (phase + ".json"), dict(exit=process.returncode, stdout=process.stdout.splitlines(),
                                                stderr=process.stderr.splitlines()))
        self.assertEqual(expected, process.returncode, process.stdout[-1000:] + process.stderr[-1000:])
        self.assertTrue(all(r["selected"] and r["path"] == "/v1/chat/completions" for r in self.peer.receipts))
        return [json.loads(line) for line in process.stdout.splitlines() if line.startswith("{")]

    def preview_upgrade(self, extra):
        from test_rm_ui_session import picture
        self.enterContext(patch.dict(os.environ, HANHUA_GLOSSARY=GLOSSARY))
        image = picture("戻る")
        old = edition(self.root, "v1", route(False), {**OLD, GUARDED: "钟响。", REMOVED: "旧码头正在施工。"}, image=image)
        current = edition(self.root, "v2", route(True), {SHARED: NEW_BASE}, image=image, extra=extra)
        self.originals = [hashes(old.source), hashes(current.source)]
        old.set_translation(SHARED, LOCKED, scope="location", location=0, note="旧版船长的单处手改")
        old.set_translation(GUARDED, MANUAL, scope="location")
        old.apply()
        keep_image(old, image)
        previous = [r for r in reopen(old).rows() if r["source"] in (GUARDED, SHARED)]
        self.assertEqual([(CAPTAIN, LOCKED, True), (CONDUCTOR, OLD_BASE, False)],
                         [(r["speaker"], r["translation"], r["locked"]) for r in previous if r["source"] == SHARED])
        self.old_files = [hashes(old.dest), hashes(old.work)]
        self.assertEqual([old.work], rm_version_prefill.discover(current.source, current.work.parent))
        self.assertEqual(old.work, versions.source_work(old.dest))
        current.set_translation("潮の駅", "新版潮汐车站", lock=True)
        # These are the local preparation functions. No model or UI is required.
        count = rm_version_prefill.prefill(current, old.work, local_qwen.local_terms(GLOSSARY))
        prefill = {s: t for s, t in current.translations.items() if t and s not in ("潮の駅", SHARED)}
        self.assertEqual(count, len(prefill))
        self.assertEqual({BOAT, RAIL, AFTER, "アオ"}, set(prefill))
        review._atomic_json(current.translation_path, current.translations)
        current = reopen(current)
        decisions, conflicts = context_terms.decisions(GLOSSARY, current.locations, set(prefill), current.translations)
        self.assertEqual((2, 0), (len(decisions), conflicts))
        current.state.setdefault("initial_context", {}).update(decisions)
        current.save()
        # The three moved names/lines have no unambiguous first-line match.
        # Explicitly review these in this edition instead of migrating by ordinal.
        for text in (BEFORE, CAPTAIN, CONDUCTOR):
            current.set_translation(text, OLD[text], lock=False)
        untouched = [hashes(current.dest), hashes(current.work)]
        records, stamp = versions.preview(current, old.work)
        groups = {s: group for group, s, _ in records}
        plan = textures.assess(old.work, current.work, current.dest)
        self.assertEqual(untouched, [hashes(current.dest), hashes(current.work)])
        self.assertEqual(("moved", "safe", "protected"), tuple(groups[s] for s in (SHARED, GUARDED, "潮の駅")))
        self.assertEqual(set(extra), {s for s, g in groups.items() if g == "new"})
        self.assertEqual([REMOVED], [s for g, s, _ in records if g == "removed"])
        self.assertEqual([IMAGE], plan["groups"]["reuse"])
        put(self.root / "preview.json", dict(originals=self.originals, old=self.old_files, before_write=untouched[0],
            v1=old.translations, previous=previous, v2_initial={SHARED: NEW_BASE}, prefill=prefill, glossary=GLOSSARY,
            scoped_terms=decisions, current_review=[BEFORE, CAPTAIN, CONDUCTOR, "潮の駅"],
            preview=records, image_plan=plan))
        return old, current, stamp, plan

    def test_preview_reopens(self):
        old, current, stamp, plan = self.preview_upgrade(additions())
        before = [hashes(current.work), hashes(current.dest)]
        current.accept_inheritance(old.work, [], expected=stamp)
        current = reopen(current)
        self.assertEqual(stamp, versions.preview(current, old.work)[1])
        self.assertEqual(plan, textures.assess(old.work, current.work, current.dest))
        self.assertEqual(before, [hashes(current.work), hashes(current.dest)])
        self.assertFalse(current.state["overrides"])

    def prepare_upgrade(self, extra):
        old, current, stamp, plan = self.preview_upgrade(extra)
        original_copy = hashes(current.dest)
        with self.assertRaises(ValueError):
            current.accept_inheritance(old.work, ["潮の駅"], expected=stamp)
        current.accept_inheritance(old.work, [SHARED, GUARDED], expected=stamp)
        receipt = textures.transfer(old.work, current.work, current.dest, expected=plan["tokens"])
        self.assertEqual([IMAGE], receipt["kept"])
        self.assertEqual(original_copy, hashes(current.dest))
        current = reopen(current)
        self.assertEqual(set(extra) | {GUARDED}, {s for s, t in current.translations.items() if not t})
        self.assertTrue(current.manually_covered(GUARDED))
        self.assertFalse(current.manually_covered(SHARED))
        put(self.root / "upgrade.json", dict(accepted=[SHARED, GUARDED], image_receipt=receipt,
            confirmed=[r for r in current.rows() if r["source"] not in extra], origins=current.memory_records()))
        return old, current

    def inspect_batch(self, state, phase, extra, counts):
        request = dict(action="inspect", pack=str(state.dest.parent), kind="game", source=str(state.source),
                       ledger_dir=str(self.batches), job=JOB, session=SESSION, scope=SCOPE)
        process = self.run_tool("api_reconcile.py", request=request)
        self.assertEqual(0, process.returncode, process.stdout[-300:] + process.stderr[-300:])
        data = json.loads(process.stdout)
        rows = [r for r in data["rows"] if r["source"] in extra]
        ledger = read(self.peer.ledger)
        status = Counter(r["status"] for r in rows)
        put(self.root / (phase + "-counts.json"), dict(ledger=ledger, counts=status, rows=rows,
            posts=len(self.peer.receipts), copy=hashes(state.dest), table=read(state.translation_path)))
        self.assertEqual(set(extra), {r["source"] for r in rows})
        self.assertEqual(counts, status)
        self.assertEqual((len(self.peer.receipts), len(self.peer.receipts)-1, len(self.peer.receipts)-1, 1),
                         tuple(ledger[k] for k in ("sent", "received", "saved", "unknown")))
        self.assertEqual(list(extra)[120:140], [s for r in self.peer.receipts if r["reply"] is None for s in r["texts"]])
        self.assertEqual(list(extra)[:20*len(self.peer.receipts)], [s for r in self.peer.receipts for s in r["texts"]])
        self.assertTrue(all(len(r["texts"]) == 20 and r["reserved"]["sent"] == r["number"]
                            for r in self.peer.receipts))
        for receipt in self.peer.receipts:
            body = receipt["body"]
            self.assertNotIn("LOCAL_NOTE", str(body))
            self.assertNotIn("アオ", str(body))
            self.assertIn({"source": "灯台", "target": "灯塔"}, body["translation_options"]["terms"])
            self.assertNotIn("tm_list", body["translation_options"])
            self.assertNotIn("domains", body["translation_options"])
        saved = {s: t for r in self.peer.receipts if r["reply"] for s, t in zip(r["texts"], r["reply"])}
        if phase == "completed":
            saved.update(read(self.root / "manual.json"))
        self.assertEqual({s: saved.get(s, "") for s in extra}, {r["source"]: r["translation"] for r in rows})
        if phase == "interrupted":
            other = self.run_tool("api_reconcile.py", request=dict(request, scope=OTHER))
            self.assertEqual(1, other.returncode)
            self.assertIn("error", json.loads(other.stdout))
            put(self.root / "other-scope.json", json.loads(other.stdout))
        return rows

    def complete_manually(self, state, rows):
        unknown = [r for r in rows if r["status"] == "unknown"]
        # A lost reply does not prove rejection. Keep local corrections without releasing for retry.
        args = (state.source, state.dest, state.work, self.batches, JOB, SESSION, SCOPE)
        stale, _ = api_reconcile.inspect(*args)
        manual = {}
        for row in unknown:
            text = row["source"]
            manual[text] = f"开往灯塔的是第{text[1:4]}班船。"
            state.set_translation(text, manual[text], lock=True)
        with self.assertRaises(ValueError):
            api_reconcile.decide(*args, stale, unknown[0]["id"], "keep_manual")
        for i, row in enumerate(unknown):
            token, live = api_reconcile.inspect(*args)
            match, = [r for r in live if r["id"] == row["id"]]
            self.assertTrue(match["can_keep"])
            self.assertFalse(match["can_release"])
            api_reconcile.decide(*args, token, match["id"], "keep_manual")
            self.assertEqual(i == len(unknown)-1, self.peer.ledger.with_suffix(".review").is_file())
        put(self.root / "manual.json", manual)
        return manual

    def dialogue_case(self, *names):
        from types import SimpleNamespace
        source = self.root / "ferry"
        dest = self.root / "pack/ferry-cn"
        dest.parent.mkdir()
        work = dest.parent / "work" / dest.name
        game = SimpleNamespace(source=source, dest=dest, work=work)
        dialogue = source / "data/Map001.json"
        put(source / "data/System.json", dict(gameTitle=""))
        def scene(*names, moved=False, text=SHARED):
            lines = [cmd(108, ["offset"])] if moved else []
            lines.extend(command for name in names for command in speech(name, text))
            put(dialogue, dict(events=[None, dict(id=1, pages=[dict(list=lines + [cmd(0)])])]))
        scene(*names)
        self.start_receiver({SHARED: NEW_BASE}, drop=1)
        return game, scene, (source, dest, work, self.batches, JOB, SESSION, SCOPE)

    @managed_api
    def test_resume_preserves_original_speakers_of_a_lost_request(self):
        game, scene, args = self.dialogue_case("A", "B")
        source, dest, work = game.source, game.dest, game.work
        incomplete = json.loads(self.env["HANHUA_API_BATCH"])
        del incomplete["scope_id"]
        with patch.dict(self.env, HANHUA_API_BATCH=json.dumps(incomplete)):
            report = self.translate(game, "missing-scope", 1)
            self.assertTrue(any(step.get("type") == "error" for step in report), report)
            self.assertFalse(self.peer.receipts)
            self.assertFalse(dest.exists())
        self.translate(game, "lost", 1)
        self.assertEqual([[SHARED]], [r["texts"] for r in self.peer.receipts])
        before = hashes(work), hashes(dest), self.peer.ledger.read_bytes()
        for actors in (("A",), ("B", "A")):
            scene(*actors)
            self.translate(game, "changed", 1)
            _, rows = api_reconcile.inspect(*args)
            row, = [r for r in rows if r["source"] == SHARED]
            self.assertFalse(row["can_release"] or row["can_keep"] or row["can_manual"])
            self.assertEqual(before, (hashes(work), hashes(dest), self.peer.ledger.read_bytes()))
            # An unrelated local extraction can also regenerate locations.json.
            path = work / "locations.json"
            origin = path.read_bytes()
            _, edited = rm_embed.extract_game(source / "data")
            put(path, dict(locations=edited))
            _, rows = api_reconcile.inspect(*args)
            row, = [r for r in rows if r["source"] == SHARED]
            self.assertFalse(row["can_release"] or row["can_keep"] or row["can_manual"])
            path.write_bytes(origin)
        scene("A", "B")
        _, rows = api_reconcile.inspect(*args)
        row, = [r for r in rows if r["source"] == SHARED]
        self.assertTrue(row["can_manual"])
        self.assertEqual(1, len(self.peer.receipts))

    @managed_api
    def test_release_is_only_for_the_original_occurrence(self):
        game, scene, args = self.dialogue_case("A")
        self.translate(game, "lost", 1)
        token, (row,) = api_reconcile.inspect(*args)
        self.assertTrue(row["can_release"])
        api_reconcile.decide(*args, token, row["id"], "not_accepted")
        self.assertEqual(1, len(self.peer.receipts))
        self.assertTrue(self.peer.ledger.with_suffix(".review").is_file())
        original = hashes(game.work), hashes(game.dest), hashes(self.batches)
        for name, options in (("B", {}), ("A", {"moved": True}),
                              ("A", {"text": SHARED.replace(r"\V[2]", r"\V[3]")})):
            scene(name, **options)
            _, (changed,) = api_reconcile.inspect(*args)
            self.assertTrue(changed["reason"])
            self.translate(game, "changed", 1)
            self.assertEqual([[SHARED]], [r["texts"] for r in self.peer.receipts])
            self.assertEqual(original, (hashes(game.work), hashes(game.dest), hashes(self.batches)))
        scene("A")
        self.translate(game, "approved", 0)
        self.assertEqual([[SHARED], [SHARED]], [r["texts"] for r in self.peer.receipts])
        self.assertEqual(NEW_BASE, read(game.work / "ManualTransFile.json")[SHARED])
        book = read(self.peer.ledger)
        self.assertEqual((2, 1, 1, 1), tuple(book[k] for k in ("sent", "received", "saved", "unknown")))

    def legacy_loss(self, *actors):
        game, scene, args = self.dialogue_case(*actors)
        self.translate(game, "lost", 1)
        # Reproduce the older single unknown without group or location tags.
        path, = game.work.glob(".api-positions-*.json")
        doc, book = read(path), read(self.peer.ledger)
        del doc["evidence"], doc["groups"], book["rm_attempt"]
        put(path, doc)
        put(self.peer.ledger, book)
        return game, scene, args

    def extract_again(self, game):
        result = self.run_tool("rm_embed.py", "extract", "--game", game.source, "--out", game.work)
        self.assertEqual(0, result.returncode, result.stderr)

    @managed_api
    def test_regenerated_single_occurrence_cannot_settle_a_legacy_pair(self):
        game, scene, args = self.legacy_loss("A", "B")
        scene("A")
        self.extract_again(game)
        table = game.work / "ManualTransFile.json"
        for value in ("", LOCKED):
            put(table, {SHARED: value})
            before = hashes(game.work), hashes(game.dest), hashes(self.batches)
            token, (row,) = api_reconcile.inspect(*args)
            self.assertEqual("A", row["location"]["speaker"])
            self.assertFalse(row["can_release"] or row["can_manual"] or row["can_keep"], row)
            for action in ("not_accepted", "manual", "keep_manual"):
                with self.assertRaises(ValueError):
                    api_reconcile.decide(*args, token, row["id"], action, translation=NEW_BASE)
            self.translate(game, "unverified", 1)
            self.assertEqual(before, (hashes(game.work), hashes(game.dest), hashes(self.batches)))
            self.assertEqual([[SHARED]], [r["texts"] for r in self.peer.receipts])

    @managed_api
    def test_legacy_release_needs_the_same_speaker_even_after_extraction(self):
        game, scene, args = self.legacy_loss("A")
        token, (row,) = api_reconcile.inspect(*args)
        self.assertTrue(row["can_manual"] and row["can_release"])
        api_reconcile.decide(*args, token, row["id"], "not_accepted")
        scene("B")
        self.extract_again(game)
        before = hashes(game.work), hashes(game.dest), hashes(self.batches)
        _, (changed,) = api_reconcile.inspect(*args)
        self.assertTrue(changed["reason"])
        self.translate(game, "changed", 1)
        self.assertEqual(before, (hashes(game.work), hashes(game.dest), hashes(self.batches)))
        self.assertEqual(1, len(self.peer.receipts))
        scene("A")
        self.extract_again(game)
        self.translate(game, "same", 0)
        self.assertEqual([[SHARED], [SHARED]], [r["texts"] for r in self.peer.receipts])
        path, = game.work.glob(".api-positions-*.json")
        self.assertEqual(["not_accepted"], [d["action"] for d in read(path)["decisions"]])
        self.assertEqual(NEW_BASE, read(game.work / "ManualTransFile.json")[SHARED])

    @managed_api
    def test_recreating_the_copy_cannot_supply_missing_legacy_evidence(self):
        game, scene, args = self.legacy_loss("A")
        token, (row,) = api_reconcile.inspect(*args)
        api_reconcile.decide(*args, token, row["id"], "not_accepted")
        scene("B")
        self.extract_again(game)
        old_copy = self.root / "moved-copy"
        self.assertEqual(self.root / "pack/ferry-cn", game.dest.resolve())
        self.assertEqual(self.root, old_copy.resolve().parent)
        game.dest.rename(old_copy)
        before = hashes(game.work), hashes(old_copy), hashes(self.batches)
        self.translate(game, "missing", 1)
        self.assertEqual(1, len(self.peer.receipts))
        self.assertFalse(game.dest.exists())
        self.assertEqual(before, (hashes(game.work), hashes(old_copy), hashes(self.batches)))

    @managed_api
    def test_confirm_an_applied_legacy_edit_only_at_its_recorded_position(self):
        game, scene, args = self.legacy_loss("A")
        state = review.load(game.source, game.dest, game.work)
        state.set_translation(SHARED, LOCKED, scope="location")
        state.apply()
        before = hashes(game.dest), self.peer.ledger.read_bytes()
        for speaker in ("B", "A"):
            scene(speaker)
            _, locations = rm_embed.extract_game(game.source / "data")
            put(game.work / "locations.json", dict(locations=locations))
            token, (row,) = api_reconcile.inspect(*args)
            self.assertFalse(row["can_release"] or row["can_manual"])
            self.assertEqual(speaker == "A", row["can_keep"], row)
        self.assertEqual(LOCKED, row["translation"])
        api_reconcile.decide(*args, token, row["id"], "keep_manual")
        self.assertEqual(1, len(self.peer.receipts))
        self.assertEqual(before, (hashes(game.dest), self.peer.ledger.read_bytes()))

    @managed_api
    def test_one_remaining_edit_cannot_confirm_a_legacy_pair_already_written(self):
        game, scene, args = self.legacy_loss("A", "B")
        state = review.load(game.source, game.dest, game.work)
        state.set_translation(SHARED, NEW_BASE)
        state.set_translation(SHARED, LOCKED, scope="location")
        state.apply()
        scene("A")
        _, locations = rm_embed.extract_game(game.source / "data")
        put(game.work / "locations.json", dict(locations=locations))
        before = hashes(game.work), hashes(game.dest), hashes(self.batches)
        token, (row,) = api_reconcile.inspect(*args)
        self.assertFalse(row["can_keep"] or row["can_release"] or row["can_manual"], row)
        with self.assertRaises(ValueError):
            api_reconcile.decide(*args, token, row["id"], "keep_manual")
        self.assertEqual(before, (hashes(game.work), hashes(game.dest), hashes(self.batches)))

    @managed_api
    def test_lost_group_alone_cannot_move_the_second_manual_target(self):
        game, scene, args = self.dialogue_case("A", "B")
        self.translate(game, "lost", 1)
        path, = game.work.glob(".api-positions-*.json")
        doc = read(path)
        del doc["evidence"]  # The request is identified, its occurrences are not.
        put(path, doc)
        token, (first,) = api_reconcile.inspect(*args)
        self.assertEqual(0, first["manual_target"])
        api_reconcile.decide(*args, token, first["id"], "manual", translation=LOCKED)
        scene("A", "C")
        self.extract_again(game)
        before = hashes(game.work), hashes(game.dest), hashes(self.batches)
        token, (changed,) = api_reconcile.inspect(*args)
        self.assertFalse(changed["can_manual"] or changed["can_keep"] or changed["can_release"], changed)
        with self.assertRaises(ValueError):
            api_reconcile.decide(*args, token, changed["id"], "manual", translation=NEW_BASE)
        self.assertEqual(before, (hashes(game.work), hashes(game.dest), hashes(self.batches)))
        scene("A", "B")
        self.extract_again(game)
        token, (second,) = api_reconcile.inspect(*args)
        self.assertEqual([LOCKED, ""], second["location_values"])
        self.assertEqual(1, second["manual_target"])
        with self.assertRaises(ValueError):
            api_reconcile.decide(*args, token, second["id"], "manual", translation="缺少控制码。")
        api_reconcile.decide(*args, token, second["id"], "manual", translation=NEW_BASE)
        _, (done,) = api_reconcile.inspect(*args)
        self.assertEqual([LOCKED, NEW_BASE], done["location_values"])
        self.assertEqual(1, len(self.peer.receipts))
        self.assertEqual(1, read(self.peer.ledger)["unknown"])

    @managed_api
    def test_direct_submit_cannot_spend_a_release_on_a_new_position(self):
        game, scene, args = self.legacy_loss("A")
        token, (row,) = api_reconcile.inspect(*args)
        api_reconcile.decide(*args, token, row["id"], "not_accepted")
        table = game.work / "ManualTransFile.json"
        scene("B")
        for regenerated in (False, True):
            if regenerated:
                self.extract_again(game)
            before = hashes(game.work), hashes(game.dest), hashes(self.batches)
            result = self.run_tool("translate_direct.py", table)
            self.assertEqual([[SHARED]], [r["texts"] for r in self.peer.receipts])
            self.assertNotEqual(0, result.returncode)
            self.assertEqual(before, (hashes(game.work), hashes(game.dest), hashes(self.batches)))
        scene("A")
        self.extract_again(game)
        result = self.run_tool("translate_direct.py", table)
        self.assertEqual(0, result.returncode, result.stderr)
        self.assertEqual([[SHARED], [SHARED]], [r["texts"] for r in self.peer.receipts])
        self.assertEqual(NEW_BASE, read(table)[SHARED])

    @managed_api
    def test_other_draft_waits_for_the_same_unresolved_retry_only(self):
        self.other_draft_after_retry(legacy=False)

    @managed_api
    def test_ungrouped_retry_preserves_previous_success_and_blocks_missing_key(self):
        self.other_draft_after_retry(legacy=True)

    @managed_api
    def test_ungrouped_retry_without_original_menu_requires_corroboration(self):
        self.other_draft_after_retry(legacy=True, translated=True)

    def other_draft_after_retry(self, *, legacy, translated=False):
        game = edition(self.root, "boat", route(False), {**OLD, BOAT: ""})
        if not legacy or translated:
            game.apply()
        self.start_receiver({BOAT: "上船", RAIL: "坐火车"}, drop=2)
        args = game.source, game.dest, game.work, self.batches, JOB, SESSION, SCOPE

        def retry(text):
            self.peer.phase = "retry"
            return self.run_tool("rm_text_review.py", "--review", game.dest, "--work", game.work,
                                 "--retry", text, "--engine", "mt")

        def select(job):
            config = json.loads(self.env["HANHUA_API_BATCH"])
            self.env.update(HANHUA_JOB_ID=job, HANHUA_API_BATCH=json.dumps(
                dict(config, job_id=job, session_id="2" * 12)))
            self.peer.ledger = self.batches / (job + ".json")

        self.assertEqual(0, retry(RAIL).returncode)
        self.assertNotEqual(0, retry(BOAT).returncode)
        first = self.peer.ledger
        if legacy:
            path, = (game.work / "重译检查").glob(".api-positions-*.json")
            doc, book = read(path), read(first)
            del doc["evidence"], doc["groups"]
            book.pop("rm_attempt", None)
            doc.pop("rm_closed", None)
            put(path, doc)
            put(first, book)
        unknown = first.read_bytes()
        select("1" * 12)
        self.assertNotEqual(0, retry(BOAT).returncode)
        self.assertEqual([[RAIL], [BOAT]], [r["texts"] for r in self.peer.receipts])
        self.assertEqual(0, retry(RAIL).returncode)
        self.assertEqual([[RAIL], [BOAT], [RAIL]], [r["texts"] for r in self.peer.receipts])
        select("3" * 12)
        table = read(game.translation_path)
        if legacy:
            # Re-extraction would restore this missing key and submit it.
            put(game.translation_path, {k: v for k, v in table.items() if k != BOAT})
        before = hashes(game.dest), hashes(game.work), hashes(self.batches)
        self.translate(game, "other", 1)
        self.assertEqual(before, (hashes(game.dest), hashes(game.work), hashes(self.batches)))
        if legacy:
            put(game.translation_path, table)
        self.assertEqual([[RAIL], [BOAT], [RAIL]], [r["texts"] for r in self.peer.receipts])
        self.assertEqual("", read(game.translation_path)[BOAT])
        token, rows = api_reconcile.inspect(*args)
        row, = [r for r in rows if r["source"] == BOAT]
        if legacy and translated:
            self.assertFalse(row["can_release"], row)
            with self.assertRaises(ValueError):
                api_reconcile.decide(*args, token, row["id"], "not_accepted")
            self.assertEqual(unknown, first.read_bytes())
            self.assertEqual([[RAIL], [BOAT], [RAIL]], [r["texts"] for r in self.peer.receipts])
            return
        self.assertTrue(row["can_release"], row)
        api_reconcile.decide(*args, token, row["id"], "not_accepted")
        self.translate(game, "confirmed", 0)
        self.assertEqual([[RAIL], [BOAT], [RAIL], [BOAT]], [r["texts"] for r in self.peer.receipts])
        self.assertEqual(unknown, first.read_bytes())
        self.assertEqual("上船", read(game.translation_path)[BOAT])

    @managed_api
    def test_main_menu_release_does_not_follow_a_different_destination(self):
        game = edition(self.root, "boat", route(False), {**OLD, BOAT: ""})
        game.set_translation(RAIL, "搭乘列车", scope="location", location=0, lock=True)
        game.apply()
        self.start_receiver({BOAT: "上船"}, drop=1)
        self.translate(game, "lost", 1)
        args = game.source, game.dest, game.work, self.batches, JOB, SESSION, SCOPE
        token, rows = api_reconcile.inspect(*args)
        row, = [r for r in rows if r["source"] == BOAT]
        self.assertTrue(row["can_release"], row)
        api_reconcile.decide(*args, token, row["id"], "not_accepted")
        scene = game.source / "data/Map001.json"
        original = scene.read_bytes()
        path = game.dest / "data/Map001.json"
        before = path.read_bytes(), hashes(self.batches), game.translation_path.read_bytes()
        data = read(scene)
        data["events"][1]["pages"][0]["list"] = route(False, target=19)
        put(scene, data)
        self.translate(game, "different", 1)
        self.assertEqual([[BOAT]], [r["texts"] for r in self.peer.receipts])
        self.assertEqual(before, (path.read_bytes(), hashes(self.batches), game.translation_path.read_bytes()))
        scene.write_bytes(original)
        self.translate(game, "restored", 0)
        self.assertEqual([[BOAT], [BOAT]], [r["texts"] for r in self.peer.receipts])
        commands = read(path)["events"][1]["pages"][0]["list"]
        self.assertEqual(["上船", "搭乘列车"], commands[0]["parameters"][0])
        self.assertEqual(11, commands[2]["parameters"][1])
        self.assertEqual(original, scene.read_bytes())

    @managed_api
    def test_first_copy_with_stale_exit_is_not_delivered_by_a_new_job(self):
        source = self.root / "boat"
        dest = self.root / "pack/boat-cn"
        work = dest.parent / "work" / dest.name
        dest.parent.mkdir()
        scene = source / "data/Map001.json"
        commands = [cmd(102, [[BOAT], -1, 0, 2, 0]), cmd(402, [0, BOAT]), cmd(201, [0, 11, 4, 6, 2, 0], 1),
                    cmd(0, [], 1), cmd(404), cmd(0)]
        put(scene, dict(events=[None, dict(id=1, pages=[dict(list=commands)])]))
        put(source / "data/System.json", dict(gameTitle="sample"))
        original = scene.read_bytes()
        self.start_receiver({BOAT: "上船"}, drop=1)

        def start(phase):
            self.peer.phase = phase
            return self.run_tool("one_click_rm.py", "--output-root", dest.parent, "--progress-jsonl", source)

        self.assertEqual(1, start("lost").returncode)
        self.assertFalse((work / "正文复核.json").exists())
        args = source, dest, work, self.batches, JOB, SESSION, SCOPE
        token, (row,) = api_reconcile.inspect(*args)
        api_reconcile.decide(*args, token, row["id"], "not_accepted")
        batch = json.loads(self.env["HANHUA_API_BATCH"])
        self.env.update(HANHUA_JOB_ID="1" * 12, HANHUA_API_BATCH=json.dumps(
            dict(batch, job_id="1" * 12, session_id="2" * 12)))
        self.peer.ledger = self.batches / ("1" * 12 + ".json")
        data = read(scene)
        data["events"][1]["pages"][0]["list"][2]["parameters"][1] = 19
        put(scene, data)
        before = hashes(dest), hashes(work), hashes(source)
        self.assertEqual(1, start("different").returncode)
        self.assertEqual(before, (hashes(dest), hashes(work), hashes(source)))
        self.assertEqual([[BOAT]], [r["texts"] for r in self.peer.receipts])
        scene.write_bytes(original)
        result = start("restored")
        self.assertEqual(0, result.returncode, result.stdout[-300:] + result.stderr[-300:])
        self.assertEqual([[BOAT], [BOAT]], [r["texts"] for r in self.peer.receipts])
        applied = read(dest / "data/Map001.json")["events"][1]["pages"][0]["list"]
        self.assertEqual(["上船"], applied[0]["parameters"][0])
        self.assertEqual(11, applied[2]["parameters"][1])
        self.assertEqual(original, scene.read_bytes())

        newer = self.root / "v2" / source.name
        shutil.copytree(source, newer)
        put(newer / "data/Map001.json", data)
        protected = hashes(dest), hashes(work), hashes(newer)
        self.env.update(HANHUA_JOB_ID="3" * 12, HANHUA_API_BATCH=json.dumps(
            dict(batch, job_id="3" * 12, session_id="4" * 12)))
        self.peer.ledger = self.batches / ("3" * 12 + ".json")
        self.peer.phase = "new_version"
        result = self.run_tool("one_click_rm.py", "--output-root", dest.parent, "--progress-jsonl", newer)
        self.assertEqual(0, result.returncode, result.stdout[-300:] + result.stderr[-300:])
        self.assertEqual([[BOAT]] * 3, [r["texts"] for r in self.peer.receipts])
        separate, = dest.parent.glob("boat-cn-*")
        applied = read(separate / "data/Map001.json")["events"][1]["pages"][0]["list"]
        self.assertEqual(["上船"], applied[0]["parameters"][0])
        self.assertEqual(19, applied[2]["parameters"][1])
        self.assertEqual(protected, (hashes(dest), hashes(work), hashes(newer)))

    @managed_api
    def test_menu_retry_checks_the_selected_branch_again_before_sending(self):
        game = edition(self.root, "boat", route(False), {**OLD, BOAT: ""})
        self.start_receiver({BOAT: "上船"}, drop=1)
        args = game.source, game.dest, game.work, self.batches, JOB, SESSION, SCOPE
        scene = game.source / "data/Map001.json"
        previous = scene.read_bytes()

        def retry(phase):
            self.peer.phase = phase
            return self.run_tool("rm_text_review.py", "--review", game.dest, "--work", game.work,
                                 "--retry", BOAT, "--engine", "mt")

        self.assertNotEqual(0, retry("lost").returncode)
        self.assertEqual([[BOAT]], [r["texts"] for r in self.peer.receipts])
        token, (row,) = api_reconcile.inspect(*args)
        self.assertTrue(row["can_release"], row)
        api_reconcile.decide(*args, token, row["id"], "not_accepted")
        journal, = (game.work / "重译检查").glob(".api-positions-*.json")
        prior = journal.read_bytes(), hashes(self.batches)
        data = read(scene)
        data["events"][1]["pages"][0]["list"] = route(False, target=19)
        put(scene, data)
        self.assertNotEqual(0, retry("moved").returncode)
        self.assertEqual(prior, (journal.read_bytes(), hashes(self.batches)))
        self.assertEqual([[BOAT]], [r["texts"] for r in self.peer.receipts])
        scene.write_bytes(previous)
        result = retry("restored")
        self.assertEqual(0, result.returncode, result.stdout[-300:] + result.stderr[-300:])
        self.assertEqual([[BOAT], [BOAT]], [r["texts"] for r in self.peer.receipts])
        self.assertEqual("", read(game.translation_path)[BOAT])
        self.assertEqual(previous, scene.read_bytes())

    @managed_api
    def test_selected_retry_checks_its_release_after_another_line_is_added(self):
        game, scene, args = self.dialogue_case("A")
        shutil.copytree(game.source, game.dest)
        (game.dest / "来源.txt").write_text(str(game.source), encoding="utf8")
        self.extract_again(game)
        (game.work / "source.txt").write_text(str(game.source), encoding="utf8")

        def retry(phase):
            self.peer.phase = phase
            return self.run_tool("rm_text_review.py", "--review", game.dest, "--work", game.work,
                                 "--retry", SHARED, "--engine", "mt")

        lost = retry("lost")
        self.assertNotEqual(0, lost.returncode)
        self.assertEqual(1, len(self.peer.receipts), lost.stdout + lost.stderr)
        token, (row,) = api_reconcile.inspect(*args)
        api_reconcile.decide(*args, token, row["id"], "not_accepted")
        record, = (game.work / "重译检查").glob(".api-positions-*.json")
        before = record.read_bytes(), hashes(self.batches)
        for title in ("", "雨が降る。"):
            put(game.source / "data/System.json", dict(gameTitle=title))
            scene("B")
            self.extract_again(game)
            result = retry("changed")
            self.assertEqual([[SHARED]], [r["texts"] for r in self.peer.receipts])
            self.assertNotEqual(0, result.returncode)
            self.assertEqual(before, (record.read_bytes(), hashes(self.batches)))
        scene("A")
        self.extract_again(game)
        original = (game.work / "ManualTransFile.json").read_bytes()
        self.assertEqual(0, retry("same").returncode)
        self.assertEqual([[SHARED], [SHARED]], [r["texts"] for r in self.peer.receipts])
        self.assertEqual({SHARED: NEW_BASE}, read(game.work / review._RETRY_RESULTS))
        self.assertEqual(original, (game.work / "ManualTransFile.json").read_bytes())

    @managed_api
    def test_version_relay(self):
        import one_click_rm
        extra = additions()
        old, current = self.prepare_upgrade(extra)
        initial_copy = hashes(current.dest)
        self.start_receiver(extra, drop=7, glossary=GLOSSARY)
        first = self.translate(current, "interrupted", 1)
        self.assertEqual("error", first[-1]["type"])
        self.assertEqual(7, len(self.peer.receipts))
        self.inspect_batch(current, "interrupted", extra, dict(saved=120, unknown=20, unsent=60))
        self.assertEqual(initial_copy, hashes(current.dest))
        # A valid second service with the same display model cannot consume the first job.
        before, ledger_before = hashes(current.work), hashes(self.batches)
        table_before = current.translation_path.read_text("utf8")
        with patch.dict(self.env, HANHUA_API_SCOPE=OTHER):
            refusal = self.translate(current, "stale-binding", 1)
        self.assertEqual("error", refusal[-1]["type"])
        self.assertEqual(7, len(self.peer.receipts))
        # The Windows extract writer and the atomic checkpoint differ in CRLF/LF only.
        after = hashes(current.work)
        put(self.root / "stale-binding-check.json", dict(before=before, after=after,
            same_text=current.translation_path.read_text("utf8") == table_before,
            ledger_before=ledger_before, ledger_after=hashes(self.batches), posts=len(self.peer.receipts)))
        self.assertEqual(ledger_before, hashes(self.batches))
        self.assertEqual(table_before, current.translation_path.read_text("utf8"))
        before.pop(current.translation_path.name)
        after.pop(current.translation_path.name)
        self.assertEqual(before, after)
        second = self.translate(current, "reopened", 1)
        self.assertIn("20 条结果待核", second[-1]["message"])
        self.assertEqual(10, len(self.peer.receipts))
        unresolved = self.inspect_batch(current, "reopened", extra, dict(saved=180, unknown=20))
        self.assertEqual(initial_copy, hashes(current.dest))
        manual = self.complete_manually(reopen(current), unresolved)
        self.assertEqual(initial_copy, hashes(current.dest))
        last = self.translate(current, "completed", 0)
        self.assertEqual("writeback_complete", last[-1]["outcome"])
        self.assertEqual(10, len(self.peer.receipts))
        self.inspect_batch(current, "completed", extra, dict(saved=200))
        current = reopen(current)
        self.assertEqual([hashes(old.source), hashes(current.source)], self.originals)
        self.assertEqual([hashes(old.dest), hashes(old.work)], self.old_files)
        self.assertEqual([IMAGE], textures.assess(old.work, current.work, current.dest)["groups"]["inherited"])
        self.assertEqual((old.source / "img" / IMAGE).read_bytes(), (current.dest / "img" / IMAGE).read_bytes())
        self.assertEqual({**extra, **manual}, {s: current.translations[s] for s in extra})
        self.assertEqual(set(manual) | {"潮の駅"}, set(current.state["global_locks"]))
        self.assertEqual("", current.translations[GUARDED])
        self.assertEqual(NEW_BASE, current.translations[SHARED])
        output = current.dest / "data"
        commands = read(output / "Map001.json")["events"][1]["pages"][0]["list"]
        self.assertEqual([OLD[BOAT], OLD[RAIL]], commands[0]["parameters"][0])
        self.assertEqual([c for c in route(True) if c["code"] in (201, 402, 404)],
                         [c for c in commands if c["code"] in (201, 402, 404)])
        self.assertEqual([OLD[BEFORE], LOCKED, OLD[AFTER], "阿苍", OLD[BEFORE], NEW_BASE, OLD[AFTER], "阿碧"],
                         [c["parameters"][0] for c in commands if c["code"] == 401])
        self.assertEqual([OLD[CAPTAIN]]*4 + [OLD[CONDUCTOR]]*4,
                         [c["parameters"][4] for c in commands if c["code"] == 101])
        self.assertEqual(MANUAL, read(output / "CommonEvents.json")[1]["list"][1]["parameters"][0])
        self.assertEqual(extra[MENU], read(output / "System.json")["terms"]["commands"][11])
        self.assertEqual("新版潮汐车站", read(output / "System.json")["gameTitle"])
        lines = read(output / "Map002.json")["events"][1]["pages"][0]["list"]
        self.assertEqual([manual.get(s, t) for s, t in extra.items() if s != MENU],
                         [c["parameters"][0] for c in lines if c["code"] == 401])
        origin, = [r["origin"] for r in current.memory_records() if r["source"] == SHARED]
        self.assertTrue(origin["inherited"] and origin["moved"] and not origin["verified"])
        self.assertEqual((5, 6), (origin["position"]["index"], origin["current"]["index"]))
        cli = self.run_tool("rm_text_review.py", "--review", current.dest, "--work", current.work)
        self.assertEqual(0, cli.returncode, cli.stderr)
        entries = json.loads(cli.stdout)
        self.assertEqual([(CAPTAIN, LOCKED, True), (CONDUCTOR, NEW_BASE, False)],
                         [(r["speaker"], r["translation"], r["locked"]) for r in entries if r["source"] == SHARED])
        message, checked = one_click_rm.check_game_copy(current.source, current.dest, current.work)
        self.assertTrue(checked, message)
        quality = read(current.work / "正文自动质检.json")
        self.assertEqual(len(entries), quality["verified"])
        self.assertEqual(0, quality["unsafe_positions"])
        coverage = read(current.work / "coverage-summary.json")
        self.assertIsNone(coverage["display_checked"])
        put(self.root / "final.json", dict(originals=[hashes(old.source), hashes(current.source)],
            old=[hashes(old.dest), hashes(old.work)], result=hashes(current.dest), origin=origin, coverage=coverage,
            audit=message, rows=[r for r in entries if r["source"] not in extra], menu=extra[MENU],
            image=textures.assess(old.work, current.work, current.dest)["groups"]))

    @managed_api
    def test_received_seventh_reply_with_unwritable_table(self):
        extra = additions()
        current = edition(self.root, "new", route(False), OLD, extra=extra)
        initial = hashes(current.dest)
        self.start_receiver(extra, hold_table=current.translation_path)
        try:
            result = self.translate(current, "write-fail", 1)
        finally:
            if self.peer.reader:
                self.peer.reader.close()
        self.assertEqual(7, len(self.peer.receipts))
        self.assertEqual((7, 7, 6, 0), tuple(read(self.peer.ledger)[k]
                                             for k in ("sent", "received", "saved", "unknown")))
        self.assertEqual(list(extra)[:120], [s for s, t in reopen(current).translations.items() if s in extra and t])
        self.assertEqual(initial, hashes(current.dest))
        self.assertEqual(("error", "translate"), (result[-1]["type"], result[-1]["phase"]))
        self.assertIn("API", result[-1]["message"])
        self.assertNotIn(str(current.work), result[-1]["message"])

    @managed_api
    def test_only_uncovered_positions_need_a_translation(self):
        keep, partial = "このままにする。", "もうすぐだ。"
        lines = [*speech(CAPTAIN, GUARDED), *speech(CAPTAIN, keep), *speech(CAPTAIN, partial),
                 *speech(CONDUCTOR, partial), cmd(0)]
        old = edition(self.root, "old", lines, {**OLD, GUARDED: "钟响。"})
        old.set_translation(GUARDED, MANUAL, scope="location")
        old.keep_here(keep)
        old.set_translation(partial, "快靠岸了。", scope="location", location=0)
        current = edition(self.root, "new", lines, OLD)
        rows, token = versions.preview(current, old.work)
        wanted = [GUARDED, keep, partial]
        self.assertCountEqual(wanted, [s for g, s, _ in rows if g == "safe" and s in wanted])
        current.accept_inheritance(old.work, wanted, expected=token)
        self.start_receiver({partial: "快到站了。"})
        self.translate(current, "resume", 0)
        self.assertEqual([[partial]], [record["texts"] for record in self.peer.receipts])
        current = reopen(current)
        self.assertEqual(["", "", "快到站了。"], [current.translations[s] for s in wanted])
        commands = read(current.dest / "data/Map001.json")["events"][1]["pages"][0]["list"]
        self.assertEqual([MANUAL, keep, "快靠岸了。", "快到站了。"],
                         [c["parameters"][0] for c in commands if c["code"] == 401])

    @managed_api
    def test_explicitly_locked_original_is_not_a_model_echo(self):
        approved, echoed = "アオ", "次の駅だ。"
        commands = [*speech(CAPTAIN, approved), *speech(CAPTAIN, echoed), cmd(0)]
        current = edition(self.root, "new", commands, {**OLD, echoed: echoed})
        current.set_translation(approved, approved, lock=True)
        current.apply()
        self.start_receiver({echoed: "下一站。"})
        self.translate(current, "retry", 0)
        self.assertEqual([[echoed]], [r["texts"] for r in self.peer.receipts])
        self.assertEqual(approved, reopen(current).translations[approved])
        stored = read(current.dest / "data/Map001.json")["events"][1]["pages"][0]["list"]
        self.assertEqual([approved, "下一站。"], [c["parameters"][0] for c in stored if c["code"] == 401])

    @managed_api
    def test_new_occurrence_does_not_inherit_the_old_coverage(self):
        current = edition(self.root, "game", [*speech(CAPTAIN, GUARDED), cmd(0)], OLD)
        current.set_translation(GUARDED, MANUAL, scope="location")
        self.assertTrue(current.manually_covered(GUARDED))
        # The second event is absent in the last extraction, but present at resume.
        source = current.source / "data/Map001.json"
        data = read(source)
        data["events"].append(dict(id=2, pages=[dict(list=[*speech(CONDUCTOR, GUARDED), cmd(0)])]))
        put(source, data)
        self.start_receiver({GUARDED: "铃响了。"})
        self.translate(current, "added", 0)
        self.assertEqual([[GUARDED]], [r["texts"] for r in self.peer.receipts])
        events = read(current.dest / "data/Map001.json")["events"]
        self.assertEqual([MANUAL, "铃响了。"], [e["pages"][0]["list"][1]["parameters"][0] for e in events[1:]])

    def test_local_choice_terms_follow_the_reviewed_action_and_survive_reopen(self):
        import one_click_rm
        old = edition(self.root, "old", route(False), OLD)
        source = self.root / "next"
        shutil.copytree(old.source, source)
        original = hashes(source)
        rules = "\n".join("#@context " + json.dumps(dict(scene="event:1:page:0", **term), ensure_ascii=False)
                          for term in (dict(source=BOAT, target="登上客船"), dict(source=RAIL, keep=True)))
        with (patch.dict(os.environ, HANHUA_PREVIOUS_WORK=str(old.work), HANHUA_GLOSSARY=rules),
              patch.object(one_click_rm, "PACK", old.dest.parent),
              patch.object(one_click_rm.translate_direct, "translate_mapping",
                           side_effect=AssertionError("prefilled menu must not be sent again"))):
            self.assertEqual(0, one_click_rm.translate_one(source, dry_run=False, engine="local"))
            dest = one_click_rm.dest_folder(source)
            work = one_click_rm.work_folder(dest, source)
        def options():
            events = read(dest / "data/Map001.json")["events"]
            commands = events[1]["pages"][0]["list"]
            return (commands[0]["parameters"][0],
                    [c["parameters"][1] for c in commands if c["code"] == 402],
                    [c["parameters"][1] for c in commands if c["code"] == 201])
        for _ in range(2):
            state = review.load(source, dest, work)
            self.assertEqual((["登上客船", RAIL], [BOAT, RAIL], [11, 12]), options())
            self.assertEqual(OLD, state.translations)
            for choice in (BOAT, RAIL):
                loc, = state.locations[choice]
                self.assertTrue(loc["branch"])
                self.assertEqual("context_term", state._initial(choice, loc)["origin"])
            state.apply()
        state.set_translation(BOAT, "改乘这条船", scope="location")
        state.apply()
        self.assertEqual(["改乘这条船", RAIL], options()[0])
        self.assertEqual(original, hashes(source))

    def test_local_prefill_honours_the_new_speaker_terms_without_a_model(self):
        import one_click_rm
        old = edition(self.root, "old", route(False), OLD)
        source = self.root / "next"
        shutil.copytree(old.source, source)
        original = hashes(source)
        with (patch.dict(os.environ, HANHUA_PREVIOUS_WORK=str(old.work), HANHUA_GLOSSARY=GLOSSARY),
              patch.object(one_click_rm, "PACK", old.dest.parent),
              patch.object(one_click_rm.translate_direct, "translate_mapping",
                           side_effect=AssertionError("this edition needs no new model translation"))):
            self.assertEqual(0, one_click_rm.translate_one(source, dry_run=False, engine="local"))
            dest = one_click_rm.dest_folder(source)
            current = review.load(source, dest, one_click_rm.work_folder(dest, source))
        self.assertEqual(original, hashes(source))
        self.assertEqual(OLD, current.translations)
        commands = read(dest / "data/Map001.json")["events"][1]["pages"][0]["list"]
        self.assertEqual(["阿苍", "阿碧"], [commands[i+1]["parameters"][0] for i in (9, 20)])
        self.assertEqual([OLD_BASE, OLD_BASE], [commands[i+1]["parameters"][0] for i in (5, 16)])
        # The saved per-speaker terms must survive reopening without an editor environment.
        records, stamp = versions.preview(current, old.work)
        self.assertEqual(["review"], [g for g, s, _ in records if s == "アオ"])
        with self.assertRaises(ValueError):
            current.accept_inheritance(old.work, ["アオ"], expected=stamp)

    def test_scope_blocks_only_the_affected_old_edit(self):
        old = edition(self.root, "old", route(False), OLD)
        old.set_translation("アオ", "小苍", scope="location", location=0)
        current = edition(self.root, "new", route(False), OLD)
        for speaker, scene, target, category in ((CAPTAIN, "Map001.json", "阿苍", "review"),
                                                  (CAPTAIN, "Map002.json", "阿苍", "safe"),
                                                  (CONDUCTOR, "Map001.json", "阿碧", "safe"),
                                                  (CAPTAIN, "Map001.json", "小苍", "safe")):
            rule = "#@context " + json.dumps(dict(source="アオ", speaker=speaker, scene=scene, target=target))
            with self.subTest(speaker=speaker, scene=scene, target=target), patch.dict(os.environ, HANHUA_GLOSSARY=rule):
                rows, stamp = versions.preview(current, old.work)
                self.assertEqual([category], [g for g, s, _ in rows if s == "アオ"])
                if category == "review":
                    with self.assertRaises(ValueError):
                        current.accept_inheritance(old.work, ["アオ"], expected=stamp)
                else:
                    current.accept_inheritance(old.work, ["アオ"], expected=stamp)
                    self.assertEqual(["小苍", "阿青"], [r["translation"] for r in current.rows() if r["source"] == "アオ"])
                    current.undo_inheritance()

    def test_moved_dialogue_requires_the_same_branch_destination(self):
        old = edition(self.root, "old", route(False), OLD)
        old.set_translation(SHARED, LOCKED, scope="location", location=0)
        old.apply()
        for name, moved, target, category in (("offset", True, 11, "moved"),
                                              ("same", False, 11, "safe"),
                                              ("other-branch", True, 11, "moved"),
                                              ("rerouted", True, 33, "review"),
                                              ("same-index-rerouted", False, 33, "review")):
            with self.subTest(name=name):
                commands = route(moved, target)
                if name == "other-branch":
                    [c for c in commands if c["code"] == 201][1]["parameters"][1] = 44
                current = edition(self.root, name, commands, {SHARED: NEW_BASE})
                rows, token = versions.preview(current, old.work)
                self.assertEqual([category], [g for g, s, _ in rows if s == SHARED])
                if target != 11:
                    with self.assertRaises(ValueError):
                        current.accept_inheritance(old.work, [SHARED], expected=token)
                    self.assertFalse(reopen(current).state["overrides"])
                else:
                    current.accept_inheritance(old.work, [SHARED], expected=token)
                    self.assertEqual([(CAPTAIN, LOCKED, True), (CONDUCTOR, NEW_BASE, False)],
                                     [(r["speaker"], r["translation"], r["locked"])
                                      for r in reopen(current).rows() if r["source"] == SHARED])

    def test_prefill_does_not_copy_a_line_into_a_different_destination(self):
        old = edition(self.root, "old", route(False), OLD)
        for name, target, expected in (("offset", 11, OLD_BASE), ("rerouted", 33, "")):
            with self.subTest(name=name):
                current = edition(self.root, name, route(True, target), {})
                rm_version_prefill.prefill(current, old.work, [])
                self.assertEqual(expected, current.translations[SHARED])


if __name__ == "__main__":
    unittest.main()
