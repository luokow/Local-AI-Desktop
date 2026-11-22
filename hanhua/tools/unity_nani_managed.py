"""Structured Naninovel managed-text locale documents.

These TextAssets are key/value UI and name tables, distinct from scenario
documents.  The module is deliberately file-system agnostic: callers own
asset discovery, staging, hashes, and the eventual native ``Text/*.txt`` write.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Callable, Mapping

import unity_l10n_tables as l10n


JP_RE = re.compile(r"[\u3040-\u30ff\u4e00-\u9fff]")
HEADER_RE = re.compile(
    r"^;\s*English\s+<en>\s+to\s+Japanese\s+<ja(?:-[A-Za-z0-9]+)?>\s+localization\s+"
    r"document\s+for\s+'(?P<name>[^']+)'\s+managed\s+text\s+document\s*$",
    re.IGNORECASE,
)
ENTRY_RE = re.compile(r"^(?P<key>[A-Za-z0-9_.-]+):(?P<space>\s?)(?P<value>.*)$")
TAG_RE = re.compile(r"<[^>]+>")
PLACEHOLDER_RE = re.compile(r"\{[^{}]+\}")


@dataclass(frozen=True)
class ManagedTextEntry:
    key: str
    value: str
    line_index: int
    comment: str = ""
    english_comment: str = ""


@dataclass(frozen=True)
class ManagedTextDocument:
    name: str
    lines: tuple[str, ...]
    entries: tuple[ManagedTextEntry, ...]


@dataclass(frozen=True)
class ManagedLocaleRecord:
    """One native ``Text/<document>`` row; callers own all file writes."""

    document: str
    record_id: str
    source: str
    asset_path: str = ""
    path_id: str = ""


# These IDs are stable Naninovel title-menu controls.  A fallback is allowed
# only when the source document's immediately preceding English display comment
# confirms the same intended label; unknown/custom IDs are never guessed.
STANDARD_TITLE_MENU_UI: dict[str, tuple[str, str]] = {
    "TitleMenu.NewGame": ("NEW GAME", "新游戏"),
    "TitleMenu.Continue": ("CONTINUE", "继续"),
    "TitleMenu.Settings": ("SETTINGS", "设置"),
    "TitleMenu.Credits": ("CREDITS", "制作人员"),
    "TitleMenu.Exit": ("EXIT", "退出"),
}


def parse_japanese_managed_document(payload: bytes | str) -> ManagedTextDocument | None:
    """Parse a declared Japanese managed-text document without touching assets."""
    if isinstance(payload, bytes):
        try:
            payload = payload.decode("utf-8-sig")
        except UnicodeDecodeError:
            # TextAsset also carries arbitrary binary resources. Only a valid
            # UTF-8 locale document may reach the strict header parser.
            return None
    if not isinstance(payload, str):
        return None
    lines = tuple(payload.lstrip("\ufeff").splitlines())
    if not lines:
        return None
    header = HEADER_RE.fullmatch(lines[0])
    if not header:
        return None
    entries: list[ManagedTextEntry] = []
    comment = ""
    english_comment = ""
    for index, line in enumerate(lines[1:], 1):
        if line.startswith(";"):
            comment = line[1:].strip()
            if comment.startswith(">"):
                english_comment = comment[1:].strip()
            continue
        matched = ENTRY_RE.fullmatch(line)
        if matched:
            entries.append(ManagedTextEntry(
                matched.group("key"), matched.group("value"), index, comment, english_comment
            ))
            comment = ""
            english_comment = ""
    return ManagedTextDocument(header.group("name"), lines, tuple(entries))


def parse_japanese_managed_textasset(raw: bytes, name: str) -> ManagedTextDocument | None:
    """Extract a formal locale document from a Unity TextAsset's raw bytes."""
    try:
        payload = l10n.textasset_script_bytes(raw, name)
    except (TypeError, ValueError):
        return None
    return parse_japanese_managed_document(payload)


def translation_tokens(value: str) -> tuple[tuple[str, ...], tuple[str, ...]]:
    """Tags and format placeholders that must survive a localized value."""
    return tuple(TAG_RE.findall(value)), tuple(PLACEHOLDER_RE.findall(value))


def translation_is_compatible(source: str, translated: str) -> bool:
    """Reject results that alter renderer tags or formatting placeholders."""
    return bool(translated.strip()) and translation_tokens(source) == translation_tokens(translated)


def is_managed_value_translatable(value: str) -> bool:
    """Only Japanese values are sent to a translator; ASCII labels remain intact."""
    return bool(JP_RE.search(value))


def standard_title_menu_translation(entry: ManagedTextEntry) -> str | None:
    """Return a verified Chinese fallback for an empty standard title-menu row."""
    expected = STANDARD_TITLE_MENU_UI.get(entry.key)
    if expected is None:
        return None
    english, chinese = expected
    # Addressables export may surface an empty Japanese value while the bundled
    # Japanese TextAsset retains the declared English fallback.  Both forms are
    # official representations of the same title-menu row.
    if entry.value not in {"", english}:
        return None
    return chinese if entry.comment.casefold() == english.casefold() else None


def standard_title_menu_translations(document: ManagedTextDocument) -> dict[str, str]:
    """Return ID-keyed verified fallbacks for callers staging native tables."""
    return {
        entry.key: translated
        for entry in document.entries
        if (translated := standard_title_menu_translation(entry)) is not None
    }


def ascii_ui_english_fallback(entry: ManagedTextEntry) -> str | None:
    """Use the build-authored English UI annotation only when it is render-safe.

    A community font file is not necessarily a registered TMP font asset for
    every managed UI.  The `; > English` annotation is emitted by Naninovel's
    own localization document generator, so it is a safer last resort than
    guessing labels when a real TMP missing-glyph diagnostic is present.
    """
    # Generated documents are found in both paired ``; > English`` / Japanese
    # form and an English-source form where the immediately preceding comment
    # itself is the annotation. Never infer an English label from an ID.
    candidate = (entry.english_comment or entry.comment).strip()
    if not candidate or not candidate.isascii() or not candidate.isprintable():
        return None
    return candidate


def managed_locale_records(
    document: ManagedTextDocument, *, asset_path: str = "", path_id: str = ""
) -> tuple[ManagedLocaleRecord, ...]:
    """Expose safe native-table rows, excluding empty and non-Japanese values."""
    safe_name = re.sub(r"[^A-Za-z0-9_.-]", "_", document.name).strip("._")
    if not safe_name:
        raise ValueError("managed locale document has no safe name")
    return tuple(
        ManagedLocaleRecord(
            f"{safe_name}.txt", entry.key,
            entry.value if entry.value else entry.comment,
            asset_path, path_id,
        )
        for entry in document.entries
        if is_managed_value_translatable(entry.value) or standard_title_menu_translation(entry)
    )


def existing_and_pending(
    document: ManagedTextDocument, existing: Mapping[str, str]
) -> tuple[dict[str, str], tuple[str, ...]]:
    """Resolve exact Japanese values from a visible-text dictionary.

    Unresolved Japanese values are returned once for prefill/automatic catch-up.
    English abbreviations (``AUTO``, ``Q.SAVE``) and empty values stay untouched.
    """
    resolved: dict[str, str] = {}
    pending: list[str] = []
    seen: set[str] = set()
    for entry in document.entries:
        value = entry.value
        candidate = existing.get(value, "")
        if candidate and translation_is_compatible(value, candidate):
            resolved[value] = candidate
        elif is_managed_value_translatable(value) and value not in seen:
            pending.append(value)
            seen.add(value)
    return resolved, tuple(pending)


def fill_missing(
    document: ManagedTextDocument,
    existing: Mapping[str, str],
    translate: Callable[[list[str]], list[str]],
) -> tuple[dict[str, str], tuple[str, ...]]:
    """Fill unresolved Japanese values while retaining only compatible answers."""
    resolved, pending = existing_and_pending(document, existing)
    if not pending:
        return resolved, pending
    answers = translate(list(pending))
    if len(answers) != len(pending):
        raise ValueError("managed locale translator returned a mismatched result count")
    for source, translated in zip(pending, answers):
        if translation_is_compatible(source, translated):
            resolved[source] = translated
    return resolved, pending


def render_managed_document(document: ManagedTextDocument, translations: Mapping[str, str]) -> str:
    """Render the original comments/keys/blank lines, replacing values only."""
    lines = list(document.lines)
    for entry in document.entries:
        translated = translations.get(entry.key, translations.get(entry.value))
        if translated is None or not translation_is_compatible(entry.value, translated):
            continue
        matched = ENTRY_RE.fullmatch(lines[entry.line_index])
        if matched:
            lines[entry.line_index] = f"{entry.key}:{matched.group('space')}{translated}"
    return "\n".join(lines) + "\n"
