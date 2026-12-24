"""Locate player text in Dialogic 2 timelines while preserving their command syntax."""
import re

COMMAND = re.compile(r"^(?:join|leave|update|if|elif|else|set|label|jump|return|do)(?:\s|:|$)")
SPEAKER = re.compile(r'^(?:"[^"\\]+"|[\w.-]+)(?:\s*\([^()\r\n]*\))?:\s*')
ID = re.compile(r"\s+#id:[\w.-]+\s*$")
TOKEN = re.compile(r"\[[^\]\r\n]*\]|\{[^{}\r\n]*\}|<[^<>\r\n]*>|\\.")
PUNCTUATION = re.compile(TOKEN.pattern + "|:")
SOURCE = re.compile(r"[A-Za-z가-힣ぁ-ヿ]")
CHOICE_LOGIC = re.compile(r"\s*\|\s*(?=\[)|\s+(?=\[if\s)")


def _spans(text):
    offset = 0
    for line in text.splitlines(keepends=True):
        body = line.rstrip("\r\n")
        start = len(body) - len(body.lstrip(" \t"))
        end = len(body.rstrip(" \t"))
        pos = offset
        offset += len(line)
        event = body[start:end]
        if not event or event.startswith(("#", "[")) or COMMAND.match(event):
            continue
        marker = ID.search(event)
        if marker:
            end = start + marker.start()
        if event.startswith("- "):
            suffix = CHOICE_LOGIC.search(body, start + 2, end)
            if suffix:
                end = suffix.start()
            start += 2
        else:
            speaker = SPEAKER.match(body[start:end])
            if speaker:
                start += speaker.end()
        if body[:end].endswith("\\"):
            end -= 1
        while start < end and body[start].isspace():
            start += 1
        while start < end and body[end - 1].isspace():
            end -= 1
        if start < end:
            # Dialogic escapes literal colons in its file format to distinguish
            # prose from a character prefix. Translators receive what players see.
            visible = TOKEN.sub(lambda m: ":" if m[0] == r"\:" else m[0], body[start:end])
            yield pos + start, pos + end, visible


def sources(raw):
    return [value for _, _, value in _spans(raw.decode("utf-8-sig"))
            if SOURCE.search(TOKEN.sub("", value))]


def translate(raw, mapping):
    text = raw.decode("utf-8-sig")
    pieces, used, expected = [], set(), []
    previous = 0
    for start, end, source in _spans(text):
        target = mapping.get(source, source)
        expected.append(target)
        if source not in mapping:
            continue
        if (not isinstance(target, str) or not target.strip() or target == source
                or "\n" in target or "\r" in target or "\0" in target or "#id:" in target
                or TOKEN.findall(target) != TOKEN.findall(source)):
            raise ValueError("Dialogic 译文为空、未变化，或改变了事件格式与占位符。")
        encoded = PUNCTUATION.sub(lambda m: r"\:" if m[0] == ":" else m[0], target)
        pieces.extend((text[previous:start], encoded))
        previous = end
        used.add(source)
    if not used:
        return raw, used
    result = "".join([*pieces, text[previous:]])
    if [value for _, _, value in _spans(result)] != expected:
        raise ValueError("译文会改变 Dialogic 事件或角色标记，未发布该副本。")
    bom = b"\xef\xbb\xbf" if raw.startswith(b"\xef\xbb\xbf") else b""
    return bom + result.encode("utf-8"), used
