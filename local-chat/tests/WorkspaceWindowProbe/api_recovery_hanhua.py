"""Managed RPG game translation fixture shared by the real Python and WinUI probes."""
from __future__ import annotations

from contextlib import contextmanager
import json
import os
from pathlib import Path
import re
import subprocess
import sys

from api_recovery_checks import at_request, check_no_leaks, read, time_of
from api_recovery_receiver import (BATCH, HERE, KEYS, MODELS, SOURCES, TARGETS, TRANSLATE,
                                   digest, now, put, receiver, require, source_batch)

TOOLS = HERE.parents[2] / "hanhua/tools"
OLD, LOCK, KEEP = "前に訳した星です。", "鍵を掛けた風です。", "原文を残します。"
ORIGINAL = {OLD: "此前译过的星星。", LOCK: "锁定的风。"}
HAND = "第122组的人工译文保留。"
JOB, SESSION, SCOPE = "a" * 12, "b" * 12, "c" * 32
RELEASE, PRESERVE = SOURCES[120:122]
INLINE = SOURCES[122:124]
EXTRA, PARTIAL = SOURCES[124], "第125班保留已写入的译文。"
MANUAL = dict(zip(INLINE, ("第123班原地待命。", "第124班等待信号。")))


def key(text):
    return digest(("Japanese\0" + text).encode("utf-8"))


def hashes(folder):
    return {p.name: digest(p.read_bytes()) for p in sorted(folder.glob("*.json"))}


@contextmanager
def local_env(root, peer):
    """Only the probe process inherits these values. The parent shell is never edited."""
    old = dict(os.environ)
    temp = root / "tmp"
    temp.mkdir(parents=True)
    require(peer.base == "http://" + peer.address and re.fullmatch("127[.]0[.]0[.]1:[0-9]+", peer.address),
            "root.loopback")
    try:
        allowed = {"SYSTEMROOT", "WINDIR", "COMSPEC", "SYSTEMDRIVE", "PATH", "PATHEXT", "PROCESSOR_ARCHITECTURE",
                   "NUMBER_OF_PROCESSORS", "PROGRAMFILES", "PROGRAMFILES(X86)", "PROGRAMW6432", "PROGRAMDATA",
                   "COMMONPROGRAMFILES", "COMMONPROGRAMFILES(X86)", "COMMONPROGRAMW6432", "OS",
                   "DOTNET_ROOT", "DOTNET_ROOT_X64", "DOTNET_ROOT(X86)"}
        for name in old:
            if name.upper() not in allowed:
                os.environ.pop(name, None)
        home = root / "test-user"
        # Native pickers resolve the profile's known folders before accepting the requested destination.
        for leaf in ("", "Local", "Roaming", "Desktop", "Documents", "Downloads", "Pictures", "Music", "Videos"):
            (home / leaf).mkdir(exist_ok=True)
        os.environ.update(TEMP=str(temp), TMP=str(temp), TMPDIR=str(temp),
                          HOME=str(home), USERPROFILE=str(home), APPDATA=str(home / "Roaming"),
                          LOCALAPPDATA=str(home / "Local"), LOCAL_AI_USER_ROOT=str(home),
                          LOCAL_AI_HANHUA_WORK_ROOT=str(root / "translation"),
                          PYTHONDONTWRITEBYTECODE="1", PYTHONUTF8="1", PYTHONIOENCODING="utf-8",
                          PYTHONNOUSERSITE="1", HTTP_PROXY=peer.base, HTTPS_PROXY=peer.base,
                          ALL_PROXY=peer.base, NO_PROXY="127.0.0.1,localhost,::1")
        yield
    finally:
        for name in tuple(os.environ):
            if name not in old:
                del os.environ[name]
        os.environ.update(old)


class Game:
    def __init__(self, root, selected="game"):
        self.root = root
        self.data = root / "local-chat/data"
        self.source, self.pack = root / "game", root / "pack"
        # An original may already be named *-cn and live inside the pack.
        if selected != "game":
            self.source = self.pack / "game-cn"
        self.dest = self.pack / ("game-cn" if selected == "game" else "game-cn-abc123")
        self.selected = {"game": self.source, "copy": self.dest, "parent": self.pack}[selected]
        self.work = self.pack / "work" / self.dest.name
        self.table = self.work / "ManualTransFile.json"
        self.review = self.work / "正文复核.json"
        self.batches = self.data / "hanhua-api-batches"
        self.bin = self.data / "hanhua-api.bin"

    def seed(self):
        self.batches.mkdir(parents=True)
        self.work.mkdir(parents=True)
        for folder in (self.source, self.dest):
            (folder / "data").mkdir(parents=True)
            put(folder / "data/System.json", dict(gameTitle=""))
            commands = []
            for text in (OLD, LOCK, KEEP, *SOURCES):
                output = ORIGINAL.get(text, text) if folder == self.dest else text
                commands.extend([dict(code=101, indent=0, parameters=["", 0, 0, 2, ""]),
                                 dict(code=401, indent=0, parameters=[output])])
            commands.append(dict(code=0, indent=0, parameters=[]))
            put(folder / "data/Map001.json", {"events": [None, dict(id=1, name="", pages=[{"list": commands}])]})
        (self.work / "source.txt").write_text(str(self.source), encoding="utf-8")
        (self.dest / "来源.txt").write_text(str(self.source), encoding="utf-8")
        self.source_bytes, self.copy_bytes = hashes(self.source / "data"), hashes(self.dest / "data")
        put(self.table, ORIGINAL)
        put(self.review, dict(version=1, source=str(self.source), dest=str(self.dest), overrides={},
                              kept=[KEEP], global_locks=[LOCK], global_previous={}, dest_hashes=self.copy_bytes))
        put(self.root.parent / "seed.json", dict(source=self.source_bytes, copy=self.copy_bytes,
                                                old=key(OLD), locked=key(LOCK), kept=key(KEEP),
                                                count=len(SOURCES), chunk=BATCH))

    def managed_fixture(self, peer):
        import win32crypt
        row = dict(Version=2, Services=[dict(Protocol="QwenMt", Endpoint=peer.base + TRANSLATE, ApiKey=KEYS["A"],
                                            Models=[dict(ScopeId=SCOPE, Model=MODELS["hanhua"])])])
        # Synthetic catalog only, protected locally with UI forbidden. Never read a user credential.
        self.bin.write_bytes(win32crypt.CryptProtectData(json.dumps(row).encode(), None, None, None, None, 5))
        os.environ.update(HANHUA_CLOUD_CONFIG=str(self.bin), HANHUA_API_SCOPE=SCOPE,
                          HANHUA_API_BATCH=json.dumps(dict(directory=str(self.batches), job_id=JOB,
                                                         session_id=SESSION, scope_id=SCOPE, limit=10,
                                                         domains="", tm_list=[])))

    def process(self, args, *, request=None):
        code = [sys.executable, "-B", "-X", "utf8", "-u", *map(str, args)]
        with subprocess.Popen(code, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                              text=True, encoding="utf-8", cwd=self.pack, creationflags=subprocess.CREATE_NO_WINDOW) as p:
            try:
                stdout, stderr = p.communicate(json.dumps(request) if request else "", timeout=40)
            except subprocess.TimeoutExpired:
                p.kill()
                p.communicate()
                raise
        require(not any(value in text for text in (stdout, stderr) for value in (*KEYS.values(), "PRIVATE-REJECTION-CANARY")),
                "translation.stdout-disclosed-secret")
        return p.pid, p.returncode, stdout, stderr

    def translate(self, peer, phase):
        peer.set_phase(phase)
        pid, rc, stdout, stderr = self.process([TOOLS / "one_click_rm.py", "--output-root", self.pack,
                                                "--progress-jsonl", self.source])
        peer.set_phase("idle")
        progress = [json.loads(line) for line in stdout.splitlines() if line.startswith("{")]
        record = dict(pid=pid, exit=rc, completedAt=now(), progress=progress, stderr=stderr[-3200:],
                      otherLines=[line for line in stdout.splitlines() if not line.startswith("{")][-10:])
        put(self.root.parent / (phase + "-process.json"), record)
        peer.clean()
        return record

    def decide(self, action="inspect", token=None, text=None, expect=0, **changes):
        request = dict(action=action, token=token, item=key(text) if text else None, pack=str(self.pack),
                       kind="game", source=str(self.source), work=None, ledger_dir=str(self.batches),
                       job=JOB, session=SESSION, scope=SCOPE)
        request.update(changes)
        pid, rc, stdout, stderr = self.process([TOOLS / "api_reconcile.py"], request=request)
        require(rc == expect and not stderr, "translation.inspect-exit")
        data = json.loads(stdout)
        if expect:
            require(data.get("error") and not data.get("done"), "translation.decision-not-blocked")
        elif action != "inspect":
            require(data == {"done": True}, "translation.decision-not-acknowledged")
        return data

    def edit_while_closed(self, tools=TOOLS, translation=HAND):
        # Use the shipped review writer. Do not fabricate a saved position or repair the journal.
        script = ("import sys;from pathlib import Path;sys.path.insert(0,sys.argv[1]);"
                  "import rm_text_review as r;"
                  "r.load(*map(Path,sys.argv[2:5])).set_translation(sys.argv[5],sys.argv[6],lock=True)")
        pid, rc, stdout, stderr = self.process(["-c", script, tools, self.source, self.dest, self.work, PRESERVE, translation])
        require(rc == 0 and not stderr and read(self.table)[PRESERVE] == translation, "translation.manual-edit")
        return pid

    def files(self):
        ledger, = self.batches.glob("*.json")
        position, = self.work.glob(".api-positions-*.json")
        return ledger, position

    def snapshot(self):
        ledger, position = self.files()
        return dict(source=hashes(self.source / "data"), copy=hashes(self.dest / "data"),
                    table=digest(self.table.read_bytes()), review=digest(self.review.read_bytes()),
                    locations=digest((self.work / "locations.json").read_bytes()),
                    ledger=digest(ledger.read_bytes()), positions=read(position))

    def check(self, peer, count, job, session, scope, *, edited=False, decisions=()):
        """Distinguish HTTP attempts from stored translations and review dispositions."""
        peer.clean()
        events = peer.records("translation")
        require(count in (7, 10) and len(events) == count, "translation.count")
        rejected = peer.case.endswith("rejected")
        require(not rejected or count == 7, "translation.replayed-rejection")
        ledger, path = self.files()
        require(ledger.stem == job and path.name.startswith(".api-positions-" + job + "-"), "translation.job-files")
        identity = dict(job_id=job, session_id=session, scope_id=scope, limit=10)
        for i, event in enumerate(events, 1):
            previous = i - 1 - int(i > 7)
            reservation = dict(**identity, sent=i, received=previous, saved=previous, unknown=1 + int(i > 7))
            require(event["owner"] == reservation and event["slot"] == i
                    and event["phase"] == ("initial" if i <= 7 else "resume")
                    and event["itemsSha256"] == digest("\0".join(source_batch(i)).encode()), "translation.reservation")
            expected = ("403" if rejected else "drop-after-read") if i == 7 else "translated"
            require(event["reply"] == expected, "translation.outcome")
        totals = dict(**identity, sent=count, received=count-1, saved=count-1, unknown=int(not rejected))
        record = read(ledger)
        require(all(record[k] == v for k, v in totals.items()), "translation.ledger")
        state = self.snapshot()
        require(state["source"] == self.source_bytes and state["copy"] == self.copy_bytes, "translation.original-or-copy")
        review, table, pos = read(self.review), read(self.table), state["positions"]
        require(pos["scope"] == scope and pos["version"] == 1, "translation.scope")
        manual = {text: MANUAL[text] for text, action in decisions if action == "manual"}
        if (EXTRA, "keep_manual") in decisions:
            manual[EXTRA] = PARTIAL
        expected_locks = ({LOCK, PRESERVE} if edited else {LOCK}) | set(manual)
        require(review["kept"] == [KEEP] and set(review["global_locks"]) == expected_locks
                and not review["overrides"] and review["dest_hashes"] == self.copy_bytes, "translation.locks")
        require(Path(review["source"]) == self.source and Path(review["dest"]) == self.dest
                and (self.work / "source.txt").read_text(encoding="utf-8-sig").strip() == str(self.source),
                "translation.wrong-copy")
        values = {**ORIGINAL, KEEP: ""}
        positions = {}
        for index, (source, target) in enumerate(zip(SOURCES, TARGETS), 1):
            sent, interrupted = index <= count * BATCH, 120 < index <= 140
            if sent and not (interrupted and rejected):
                positions[key(source)] = "unknown" if interrupted else "saved"
            values[source] = target if sent and not interrupted else ""
        if edited:
            values[PRESERVE] = HAND
        values.update(manual)
        require(table == values, "translation.edited-or-missing")
        for text, action in decisions:
            if action == "not_accepted":
                positions[key(text)] = "released"
            else:
                positions[key(text)] = "saved"
        actual_positions = pos["items"].copy()
        if rejected:
            # A refused POST has a real attempt. It must stay distinct from an
            # unsubmitted position or one released later through manual review.
            for text in source_batch(7):
                positions[key(text)] = "rejected"
        require(actual_positions == positions, "translation.position-shift")
        audit = pos.get("decisions", [])
        require([(row["item"], row["action"]) for row in audit] == [(key(t), a) for t, a in decisions],
                "translation.audit")
        for row in audit:
            time_of(row["utc"])
        return dict(**totals, rejected=int(rejected), neverPostedBatches=10-count, neverPostedTexts=(10-count)*BATCH,
                    savedTranslations=(count-1)*BATCH, pendingPositions=list(positions.values()).count("unknown"),
                    manualEdit=edited, decisions=audit, ledgerSha256=state["ledger"], tableSha256=state["table"],
                    positionsSha256=digest(path.read_bytes()), locksSha256=state["review"])

    def persisted_step(self, peer, report, stage, count, **kwargs):
        checked = self.check(peer, count, JOB, SESSION, SCOPE, **kwargs)
        report[stage] = checked
        put(self.root.parent / (stage + "-checkpoint.json"), checked)
        return checked

    def observe_inspect(self):
        before = self.snapshot()
        result = self.decide()
        require(self.snapshot() == before and result["job"] == JOB and len(result["rows"]) == len(SOURCES) + 3,
                "translation.inspect-mutated")
        rows = {r["source"]: r for r in result["rows"]}
        require(len(rows) == len(result["rows"]) and all(r["id"] == key(t) and r["file"] == "Map001.json"
                                                       for t, r in rows.items()), "translation.inspect-source")
        return result["token"], rows


RELEASED = ((RELEASE, "not_accepted"),)
DECIDED = (*RELEASED, (PRESERVE, "keep_manual"))


def check_delta(before, after, text, action):
    """Confirm exactly one position and one appended decision. Refuse all other side effects."""
    from copy import deepcopy
    expected = deepcopy(before)
    data = expected["positions"]
    require(data["items"][key(text)] == "unknown", "translation.decision-was-not-unknown")
    if action == "not_accepted":
        data["items"][key(text)] = "released"
    else:
        require(action == "keep_manual", "translation.wrong-action")
        data["items"][key(text)] = "saved"
    logged = after["positions"]["decisions"][-1]
    require(set(logged) == {"item", "action", "utc"} and logged["action"] == action
            and logged["item"] == key(text), "translation.decision-identity")
    time_of(logged["utc"])
    data.setdefault("decisions", []).append(logged)
    require(expected == after, "translation.decision-side-effect")


def check_process(record, phase, rejected):
    require(record["exit"] == 1 and record["progress"], "translation.expected-review-stop")
    last = record["progress"][-1]
    cause = "访问权限" if rejected else "回执异常" if phase == "initial" else "20 条结果待核"
    require(last["type"] == "error" and last["phase"] == "translate" and cause in last["message"]
            and "Traceback" not in record["stderr"], "translation.wrong-stop")
    values = [int(v) for v in re.findall(r"已预留 (\d+)/10", record["stderr"])]
    require(values == list(range(1, 8) if phase == "initial" else range(8, 11)), "translation.worker-progress")
    return dict(pid=record["pid"], exit=record["exit"], reservations=values, reason=last["message"])


def managed(case, out):
    require(case in ("hanhua", "hanhua-rejected"), "managed.case")
    game = Game(out / "root")
    info = dict(case=case, mode="managed Python without WinUI", attempts=[], blocked=[])
    rejected = case.endswith("-rejected")
    with receiver(case, out, lambda op, phase: at_request(game.data, op, phase)) as peer, local_env(game.root, peer):
        game.seed()
        game.managed_fixture(peer)
        for phase, count in (("initial", 7), ("resume", 10)):
            record = game.translate(peer, phase)
            info["attempts"].append(check_process(record, phase, rejected))
            game.persisted_step(peer, info, phase, count)
            _, rows = game.observe_inspect()
            selected = [dict(item=i+1, id=rows[text]["id"], status=rows[text]["status"],
                             can_release=rows[text]["can_release"], can_keep=rows[text]["can_keep"],
                             file=rows[text]["file"], index=rows[text]["location"]["index"])
                        for i, text in enumerate(SOURCES) if 119 <= i <= 140]
            put(out / (phase + "-review.json"), dict(rows=selected,
                ledger=read(game.files()[0]), positions=read(game.files()[1])["items"]))
            status = {r["status"] for t, r in rows.items() if t in source_batch(7)}
            info[phase]["seventhReviewStatus"] = sorted(status)
            if rejected:
                require(not any(r["can_release"] or r["can_keep"] for r in rows.values()),
                        "translation.rejected-has-unknown-action")
                info["rejection"] = dict(http=403, dispatched=20, unknown=0,
                                         reviewStatus=sorted(status), actuallyNeverDispatched=60,
                                         labelledUnsent=sum(r["status"] == "unsent" for r in rows.values()))
                break
            require(status == {"unknown"} and all(rows[t]["can_release"] for t in source_batch(7))
                    and all(rows[t]["status"] == ("unsent" if count == 7 else "saved") for t in SOURCES[140:]),
                    "translation.review-status")
        if not rejected:
            info["manualFixturePid"] = game.edit_while_closed()
            game.persisted_step(peer, info, "manual", 10, edited=True)
            token, rows = game.observe_inspect()
            require(rows[PRESERVE]["can_keep"] and not rows[PRESERVE]["can_release"]
                    and rows[RELEASE]["can_release"] and not rows[RELEASE]["can_keep"], "translation.review-action")

            def blocked(label, token, text, action, expected, **changes):
                prior = game.snapshot()
                why = game.decide(action, token, text, expect=1, **changes)["error"]
                require(expected in why and game.snapshot() == prior, "translation.blocked-decision-changed")
                info["blocked"].append(dict(test=label, reason=why))
            for title, text in (("locked", LOCK), ("old", OLD), ("kept", KEEP), ("hand-edited", PRESERVE)):
                blocked(title, token, text, "not_accepted", "锁定")
            blocked("blank-is-not-manual", token, RELEASE, "keep_manual", "锁定")
            blocked("wrong-owner", token, RELEASE, "not_accepted", "批次记录", session="d"*12)
            for n, (text, action) in enumerate(DECIDED, 1):
                if n == 2:
                    blocked("stale-review", token, text, action, "已变化")
                    token, _ = game.observe_inspect()
                before = game.snapshot()
                game.decide(action, token, text)
                check_delta(before, game.snapshot(), text, action)
                game.persisted_step(peer, info, action, 10, edited=True, decisions=DECIDED[:n])
            _, rows = game.observe_inspect()
            require(rows[RELEASE]["status"] == "retry" and rows[PRESERVE]["status"] == "saved"
                    and sum(r["status"] == "unknown" for r in rows.values()) == 18, "translation.post-review")
        info["counts"] = peer.counts()
        check_no_leaks(game.root, peer)
    peer.clean()
    put(out / "managed.json", info)
    if rejected:
        # This is intentionally a real failing assertion on snapshots that show a dispatched 403 as 未发.
        require(status and status <= {"rejected", "refused", "denied"},
                "HanhuaApiReviewList.rejected-shown-as-" + "-".join(sorted(status)))
    return info
