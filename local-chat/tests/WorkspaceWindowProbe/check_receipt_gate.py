"""Replay a known-good full frame receipt through the normal release gate.

Run on Windows after verify-workspace-frame.ps1. Only disposable copies change.
"""
import argparse
import copy
import json
from pathlib import Path
import subprocess
import sys
import tempfile

GATE = Path(__file__).resolve().parents[1] / "verify-workspace-receipt.ps1"


def broken_receipts(receipt):
    def sample():
        r = copy.deepcopy(receipt)
        pages = next(s["pages"] for s in r["states"] if s["label"] == "ordinary")
        return r, pages["hanhua"], r["heightSync"]["phases"]

    r, _, phases = sample()
    phases["chat-grown"]["geometry"]["video"]["card"]["y"] += 12
    yield "card top drift", r
    r, _, phases = sample()
    for mode in ("chat", "video", "hanhua"):
        phases["restart-manual"]["heights"][mode] += 26
        phases["restart-manual"]["geometry"][mode]["card"]["h"] += 26
    yield "all pages agree on the wrong height after restart", r
    r, _, phases = sample()
    del phases["restart-manual"]
    yield "missing restart", r
    r, page, _ = sample()
    del page["directoryPicker"]["nativePicker"]
    yield "missing native picker interaction", r
    r, page, _ = sample()
    page["directoryPicker"]["source"] = {"control": "TextBox"}
    yield "misleading editable path", r
    r, page, _ = sample()
    page["inner"]["outerScroller"] = True
    yield "outer scrollbar", r
    r, page, _ = sample()
    page["inner"]["action"]["x"] -= 12
    yield "misaligned action", r
    r, _, phases = sample()
    phases["restart-manual"]["geometry"]["hanhua"]["card"]["y"] = None
    yield "missing coordinate", r


def check(path):
    return subprocess.run(
        ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(GATE),
         "-Receipt", str(path), "-Python", sys.executable],
        capture_output=True,
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--receipt", type=Path, required=True)
    path = parser.parse_args().receipt.resolve()
    positive = check(path)
    if positive.returncode:
        sys.stderr.buffer.write(positive.stdout + positive.stderr)
        return 1
    receipt = json.loads(path.read_text(encoding="utf-8-sig"))
    with tempfile.TemporaryDirectory(prefix="local-ai-receipt-") as tmp:
        mutated = Path(tmp) / "receipt.json"
        for name, r in broken_receipts(receipt):
            mutated.write_text(json.dumps(r), encoding="utf-8")
            result = check(mutated)
            if not result.returncode or b"Traceback" in result.stdout + result.stderr:
                print(f"FAIL {name}: gate accepted the sample or crashed")
                return 1
            print(f"Rejected: {name}")
    print("PASS workspace receipt gate checks")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
