"""Check raw Local AI observations. These checks do not launch or certify an installed build."""
import argparse
import json
from pathlib import Path

# Fixed exercise, independent of the candidate's expected/correct fields.
# Four turns share the box history (7 per box, finally reset to 11).
# The appointment and language tasks have separate histories.
REPLIES = {
    "first": ("那就按刚才改的来，三箱共装几件？只答数字。", "21"),
    "five": ("那五箱呢？只答数字。", "35"),
    "six": ("那六箱呢？只答数字。", "42"),
    "cancel": ("别按刚才改的来，现在每箱装十一个，装两箱。只答总件数数字。", "22"),
    "reversal": ("按最后确认的来，只答星期和地点，用斜杠隔开，保留“周”字。", "周四/白杏园"),
    "english": ("Use the revised plan. Which color is the background of the label? Answer with one lowercase word.", "orange"),
    "new": ("七辆三轮车共有几个车轮？只答数字。", "21"),
    "negative": ("零下五度用带符号的摄氏数表示，只答数字。", "-5"),
    "decimal": ("一除以二，只答数字，保留两位小数。", "0.50"),
    "sentence": ("照抄下面这句完整的话，保留句末标点，不要引号：今天是周四。", "今天是周四。"),
}


def reply_errors(rows):
    """Compare each output independently, including punctuation and whitespace."""
    errors = []
    seen = set()
    for row in rows:
        key = row.get("key") if isinstance(row, dict) else None
        if not isinstance(key, str) or key not in REPLIES:
            errors.append("unknown case")
            continue
        if key in seen:
            errors.append(f"{key}.duplicate")
        seen.add(key)
        # The original four box questions allow no retry. The broader probe
        # permits one retry. A raw-only projection cannot attest to latency.
        if "completedGenerations" in row:
            count = row["completedGenerations"]
            permitted = (1,) if key in ("first", "five", "six", "cancel") else (1, 2)
            if type(count) is not int or count not in permitted:
                errors.append(f"{key}.completedGenerations")
        question, answer = REPLIES[key]
        if row.get("question") != question:
            errors.append(f"{key}.question")
        for field in ("answer", "rendered", "copyText"):
            if row.get(field) != answer:
                errors.append(f"{key}.{field}")
    errors.extend(f"{key}.missing" for key in REPLIES if key not in seen)
    return errors


def continuation_errors(cases):
    """Check the nine long-chat extensions, not the separate ten-question format test."""
    # The revised album holds 9 per page, not 12. Shelf #1 holds issue 41.
    expected = {"apply": ("银杏亭", "银杏亭。"), "twice": ("海盐蓝/深灰",),
                "album": ("27",), "more": ("45",), "switch": ("冰",), "return": ("72",),
                "latest": ("90",), "next": ("89",), "pair": ("1",)}
    return [key for key, allowed in expected.items()
            if not isinstance(cases.get(key), dict) or cases[key].get("answer") not in allowed]


def save_matches(observation):
    """The archive records the content comparison performed after reading the chosen file."""
    record = observation.get("record", {})
    destination = record.get("destination")
    return bool(destination and observation.get("picker") == "selected"
                and record.get("status") == observation.get("expectedStatus") == f"已保存：{destination}"
                and record.get("visibleDialogCount") == 0 and record.get("exists") is True
                and record.get("contentMatches") is True and record.get("bytes", 0) > 0)


def unique_fields(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"duplicate JSON key: {key}")
        result[key] = value
    return result


def records(data):
    if isinstance(data, list):
        return data
    cases = data.get("cases") if isinstance(data, dict) else None
    if not isinstance(cases, dict):
        raise ValueError("Expected an array of rows or a report containing a cases map")
    rows = []
    for key, row in cases.items():
        if not isinstance(row, dict) or row.get("key", key) != key:
            raise ValueError(f"Conflicting case identity: {key}")
        rows.append(dict(row, key=key))
    return rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--replies", type=Path, required=True, help="Ten-case raw response report")
    args = parser.parse_args()
    try:
        report = json.loads(args.replies.read_text(encoding="utf-8-sig"), object_pairs_hook=unique_fields)
        errors = reply_errors(records(report))
    except (ValueError, OSError) as exc:
        print("INVALID:", exc)
        return 2
    if errors:
        print("FAIL:", ", ".join(errors))
        return 1
    print("PASS: 10 fixed questions, 30 matching raw outputs (saved, displayed, copied)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
