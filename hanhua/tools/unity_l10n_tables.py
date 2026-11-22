"""Read known, row-keyed localization tables from Unity TextAsset objects."""

import json
import re
import struct
from dataclasses import dataclass


TABLE_NAME = re.compile(
    r"L10n(Dialog|Ui)(Japanese|ChineseSimplified|ChineseTraditional|English|Korean|Spanish)Table"
)
ROW_ID = re.compile(r"[A-Za-z0-9_.-]+")


@dataclass
class LocalizationTable:
    kind: str
    locale: str
    path_id: str
    rows: dict[str, str]


@dataclass
class JsonLocalizationTable:
    """One JSON table which declares Japanese and simplified-Chinese columns."""

    name: str
    path_id: str
    rows: dict[str, dict[str, str | None]]


def _column_locale(name: object) -> str | None:
    if not isinstance(name, str):
        return None
    normalized = re.sub(r"[ _-]", "", name).casefold()
    if normalized in {"ja", "jajp", "japanese", "日本語"}:
        return "ja"
    if normalized in {
        "zh", "zhcn", "zhhans", "zhhanscn", "chinese", "chinesesimplified",
        "simplifiedchinese", "简体中文", "简中",
    }:
        return "zh-Hans"
    return None


def _row_id_column(name: object) -> bool:
    if not isinstance(name, str):
        return False
    return re.sub(r"[ _-]", "", name).casefold() in {
        "id", "key", "rowid", "stringid", "uid", "guid",
    }


def textasset_script_bytes(raw: bytes, expected_name: str | None = None) -> bytes:
    """Read a Unity TextAsset's original UTF-8 script bytes.

    UnityPy's generic typetree string reader can replace non-ASCII characters
    in a few older bundles.  TextAsset is a simple length-prefixed name and
    byte payload, so retaining the raw script prevents a declared Japanese
    column from becoming mojibake before JSON parsing.
    """
    if not isinstance(raw, bytes) or len(raw) < 8:
        raise ValueError("Incomplete TextAsset")
    name_size = struct.unpack_from("<i", raw)[0]
    if name_size < 0 or name_size > len(raw) - 4:
        raise ValueError("Invalid TextAsset name length")
    start = 4
    end = start + name_size
    try:
        name = raw[start:end].decode("utf-8")
    except UnicodeDecodeError as exc:
        raise ValueError("Invalid TextAsset name") from exc
    if expected_name is not None and name != expected_name:
        raise ValueError("Unexpected TextAsset name")
    start = (end + 3) & ~3
    if start + 4 > len(raw):
        raise ValueError("Incomplete TextAsset script length")
    script_size = struct.unpack_from("<i", raw, start)[0]
    start += 4
    end = start + script_size
    if script_size < 0 or end > len(raw):
        raise ValueError("Invalid TextAsset script length")
    if any(raw[end:]):
        raise ValueError("Unexpected TextAsset trailer")
    return raw[start:end]


def read_json_localization_rows(payload: bytes | str) -> dict[str, dict[str, str | None]]:
    """Read a complete JSON row table with explicit locale columns.

    The IDs and locale columns are declared by the data itself; this avoids
    treating arbitrary JSON prose (or a game-specific table name) as a
    localization table.  A row may omit its Chinese translation, but all rows
    must have one stable ID and the table must expose both locale columns.
    """
    if isinstance(payload, bytes):
        payload = payload.decode("utf-8-sig")
    if not isinstance(payload, str):
        raise ValueError("JSON payload is not text")
    document = json.loads(payload)
    if isinstance(document, dict):
        candidates = [value for value in document.values() if isinstance(value, list)]
        if len(candidates) != 1:
            raise ValueError("JSON table has no unambiguous row list")
        document = candidates[0]
    if not isinstance(document, list) or not document:
        raise ValueError("JSON table has no rows")
    if not all(isinstance(row, dict) for row in document):
        raise ValueError("JSON table rows are not objects")

    columns = {key for row in document for key in row}
    ja_columns = [key for key in columns if _column_locale(key) == "ja"]
    zh_columns = [key for key in columns if _column_locale(key) == "zh-Hans"]
    id_columns = [key for key in columns if _row_id_column(key)]
    if len(ja_columns) != 1 or len(zh_columns) != 1 or len(id_columns) != 1:
        raise ValueError("JSON table lacks one explicit ID/Japanese/Chinese column")
    ja_column, zh_column, id_column = ja_columns[0], zh_columns[0], id_columns[0]
    rows: dict[str, dict[str, str | None]] = {}
    for row in document:
        row_id = row.get(id_column)
        if isinstance(row_id, (int, float)) and not isinstance(row_id, bool):
            row_id = str(row_id)
        if not isinstance(row_id, str) or not row_id or row_id in rows:
            raise ValueError("JSON table has invalid or duplicate row ID")
        ja, zh = row.get(ja_column), row.get(zh_column)
        if ja is not None and not isinstance(ja, str):
            raise ValueError("JSON Japanese value is not text")
        if zh is not None and not isinstance(zh, str):
            raise ValueError("JSON Chinese value is not text")
        rows[row_id] = {"ja": ja, "zh-Hans": zh}
    return rows


def json_bilingual_table(table: JsonLocalizationTable, path: str) -> dict:
    return {
        "path": path,
        "table": table.name,
        "ja_path_id": table.path_id,
        "zh_path_id": table.path_id,
        "rows": table.rows,
    }


def bilingual_tables(tables: list[LocalizationTable], path: str):
    """Only pair two unambiguous, co-located editions of the same table."""
    for ja in (table for table in tables if table.locale == "Japanese"):
        siblings = [table for table in tables if table.kind == ja.kind]
        zh = [table for table in siblings if table.locale == "ChineseSimplified"]
        matched = zh[0] if len(zh) == 1 and sum(t.locale == "Japanese" for t in siblings) == 1 else None
        yield {
            "path": path, "table": ja.kind, "ja_path_id": ja.path_id,
            "zh_path_id": matched.path_id if matched else None,
            "rows": {
                key: {"ja": value, "zh-Hans": matched.rows.get(key) if matched else None}
                for key, value in ja.rows.items()
            },
        }


def read_rows(payload: bytes | str) -> dict[str, str]:
    if isinstance(payload, str):
        payload = payload.encode("utf-8", "surrogateescape")
    if not isinstance(payload, bytes) or len(payload) < 8:
        raise ValueError("Incomplete table header")
    version, count = struct.unpack_from("<II", payload)
    if version != 1 or count > (len(payload) - 8) // 3:
        raise ValueError("Invalid table header")
    offset = 8

    def read_string() -> str:
        nonlocal offset
        size = 0
        for shift in range(0, 35, 7):
            if offset >= len(payload):
                raise ValueError("Incomplete string length")
            octet = payload[offset]
            offset += 1
            size |= (octet & 127) << shift
            if octet < 128:
                break
        else:
            raise ValueError("Invalid string length")
        end = offset + size
        if end > len(payload):
            raise ValueError("Incomplete string")
        value = payload[offset:end].decode("utf-8")
        offset = end
        return value

    rows = {}
    for _ in range(count):
        row_id, value = read_string(), read_string()
        if not ROW_ID.fullmatch(row_id) or row_id in rows:
            raise ValueError("Invalid or duplicate row ID")
        rows[row_id] = value
    if offset != len(payload):
        raise ValueError("Unexpected table trailer")
    return rows
