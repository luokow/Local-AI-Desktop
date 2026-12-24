"""Identify the UE5.1 IoStore layout using the game's Shipping executable."""
from __future__ import annotations

import mmap
import re
from pathlib import Path


_ASCII = re.compile(rb"\+\+UE[45]\+Release-([45]\.\d+)")
_WIDE = re.compile(rb"\+\x00\+\x00U\x00E\x00[45]\x00\+\x00R\x00e\x00l\x00e\x00a\x00s\x00e\x00-\x00([45]\x00\.\x00(?:[0-9]\x00)+)")


def _branch_stamp(exe: Path) -> str:
    if not exe.stat().st_size:
        return ""
    with exe.open("rb") as stream, mmap.mmap(stream.fileno(), 0, access=mmap.ACCESS_READ) as data:
        versions = {m[1].decode("ascii") for m in _ASCII.finditer(data)}
        versions.update(m[1].decode("utf-16-le") for m in _WIDE.finditer(data))
    return "UE5_1" if versions == {"5.1"} else ""


def matches_ue51(root: Path, report: str) -> bool:
    fields = {key.strip(): value.strip() for line in report.splitlines() if ":" in line
              for key, value in [line.split(":", 1)]}
    if (fields.get("version"), fields.get("container_header_version")) != (
            "PerfectHashWithOverflow", "Some(OptionalSegmentPackages)"):
        return False
    binaries = set(root.glob("*/Binaries/Win64/*-Shipping.exe")) | set(root.glob("Binaries/Win64/*-Shipping.exe"))
    return bool(binaries) and all(_branch_stamp(exe) == "UE5_1" for exe in binaries)
