"""Resolve scene translation keys from CSV tables loaded by a Godot source project."""
from __future__ import annotations

import csv
import re
from pathlib import Path

KEY = re.compile(r"^[A-Z][A-Z0-9]*_[A-Z0-9_]+$")
ZH = {"zh", "zh-cn", "zh-hans", "zh-hans-cn", "zh-sg"}


def scene_catalog(root: Path) -> dict[str, str]:
    config = (root / "project.godot").read_text(encoding="utf-8-sig")
    section = re.search(r"(?ms)^\[internationalization\]\s*(.*?)(?=^\[|\Z)", config)
    setting = re.search(r"(?m)^locale/translations\s*=\s*(.+)$", section[1]) if section else None
    if not setting:
        return {}
    active = set(re.findall(r'"(res://[^"]+\.translation)"', setting[1]))
    resolved: dict[str, set[str | None]] = {}
    for table in root.rglob("*.csv"):
        prefix = "res://" + table.relative_to(root).with_suffix("").as_posix() + "."
        slots = {uri[len(prefix):-len(".translation")].replace("_", "-").lower()
                 for uri in active if uri.startswith(prefix)}
        if not slots:
            continue
        meta = table.with_suffix(".csv.import")
        if not meta.is_file():
            continue
        importer = meta.read_text(encoding="utf-8-sig")
        if not re.search(r'(?m)^importer\s*=\s*"csv_translation"\s*$', importer):
            continue
        delim = re.search(r"(?m)^delimiter\s*=\s*(\d+)\s*$", importer)
        separator = {"0": ",", "1": ";", "2": "\t"}.get(delim[1] if delim else "0")
        if not separator:
            continue
        with table.open(encoding="utf-8-sig", newline="") as file:
            rows = csv.reader(file, delimiter=separator)
            header = next(rows, [])
            columns = {lang.strip().replace("_", "-").lower(): i for i, lang in enumerate(header) if i > 0}
            source_columns = [columns[lang] for lang in ("ja", "ja-jp", "en", "en-us", "en-gb")
                              if lang in columns and lang in slots]
            chinese_columns = [columns[lang] for lang in columns.keys() & slots & ZH]
            for row in rows:
                if not row or not KEY.fullmatch(row[0]) or len(row) != len(header):
                    continue
                source = next((row[i] for i in source_columns if row[i].strip()), None)
                if source and any(row[i] != source and re.search(r"[\u4e00-\u9fff]", row[i])
                                  and not re.search(r"[ぁ-ヿ]", row[i]) for i in chinese_columns):
                    source = None
                resolved.setdefault(row[0], set()).add(source)
    return {key: next(iter(values)) for key, values in resolved.items() if len(values) == 1 and None not in values}
