"""Keep each reviewed built-in theme's artwork and brand mark together."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import re


HERE = Path(__file__).resolve().parent
PAIRS = HERE / "theme_pairs.json"


def load_pairs() -> dict[str, dict[str, dict[str, str]]]:
    return json.loads(PAIRS.read_text(encoding="utf-8"))


def errors(receipt: dict, screenshot_directory: Path) -> list[str]:
    approved = load_pairs()
    hashes = receipt.get("sha256", {})
    theme_steps = {
        step.removeprefix("theme-") for step in receipt.get("steps", [])
        if isinstance(step, str) and step.startswith("theme-")
    }
    failures = []
    if theme_steps != set(approved):
        failures.append(
            "probe theme steps and reviewed built-in themes differ: "
            f"steps={sorted(theme_steps)}, reviewed={sorted(approved)}"
        )
    for theme, pair in approved.items():
        screenshot = screenshot_directory / f"theme-{theme}.png"
        if not screenshot.is_file():
            failures.append(f"{theme}: missing paired review screenshot {screenshot.name}")
            continue
        changed = []
        for part in ("artwork", "brand"):
            reference = pair.get(part, {})
            path = reference.get("path")
            expected_hash = reference.get("sha256")
            actual_hash = hashes.get(path)
            if not isinstance(path, str) or not isinstance(expected_hash, str) or not re.fullmatch(r"[0-9a-f]{64}", expected_hash):
                failures.append(f"{theme}: reviewed {part} reference is invalid")
                continue
            if not isinstance(actual_hash, str) or not re.fullmatch(r"[0-9a-f]{64}", actual_hash):
                failures.append(f"{theme}: receipt lacks a valid {part} hash for {path}")
                continue
            if actual_hash != expected_hash:
                changed.append(path)
        if changed:
            failures.append(
                f"{theme}: changed {', '.join(changed)}. Review the artwork and mark together "
                f"in {screenshot.name}. If the pair fits, update the changed file hashes "
                "for this theme in theme_pairs.json."
            )
    return failures


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--receipt", type=Path, required=True)
    args = parser.parse_args()
    receipt = json.loads(args.receipt.read_text(encoding="utf-8"))
    failures = errors(receipt, args.receipt.parent)
    if failures:
        print("FAIL theme pairs\n" + "\n".join(failures))
        return 1
    print(f"PASS theme pairs {args.receipt}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
