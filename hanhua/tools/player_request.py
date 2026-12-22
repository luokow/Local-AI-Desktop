"""Parse one conservative, Chinese title-change request for a selected line.

The parser deliberately does not decide which related lines should change.  It
only supplies an explicit old/new pair for a later preview, and refuses wording
that could change a line for the wrong reason.
"""
from __future__ import annotations

import re


_TERM = r"[^\s，,。！？!?；;：:（）()\[\]{}<>“”‘’「」『』《》了]{1,16}"
_LOCAL = re.compile(
    r"(?:只改|仅改)(?:当前)?(?:这里|此处|这句|这一句|这一处)|只限这一次|不要统一"
)
_META = re.compile(
    r"[？?]|引用|例子|怎么(?:翻|改)|如何(?:翻|改)|什么意思|是否|能不能|可以吗|请问|"
    r"(?:如果|假设|假如|要是)(?:把)?|(?:吗|么|呢)[。．]?$"
)
_NEGATED_CHANGE = re.compile(r"(?:不要|别|不)(?:把)?[^，。！？!?]{0,24}(?:改成|改为|换成|换为)")
_MULTI_COMMAND = re.compile(r"[，,](?:再|然后|同时|另外)(?:把|别|不要|叫|改|换)")
_EXPLICIT = re.compile(rf"(?:把)?(?P<old>{_TERM})(?:改成|改为|改叫|换成|换为)(?P<new>{_TERM})")
_STOP_OLD_FIRST = re.compile(
    rf"(?:不要|别)(?:再)?叫(?P<old>{_TERM})(?:了)?[，,]\s*(?:再)?叫(?P<new>{_TERM})"
)
_STOP_NEW_FIRST = re.compile(
    rf"(?:应该)?叫(?P<new>{_TERM})[，,]\s*(?:不要|别)(?:再)?叫(?P<old>{_TERM})"
)
_PRONOUN_NEW_FIRST = re.compile(
    rf"(?:以后)?(?:她|他)叫(?:她|他)?(?P<new>{_TERM})[，,]\s*(?:不要|别)(?:再)?叫(?P<old>{_TERM})"
)


def _pair(match: re.Match[str]) -> tuple[str, str]:
    return match.group("old"), match.group("new")


def parse_request(text: str, translation: str) -> tuple[str, str, bool]:
    """Return ``(old, new, only_here)`` for one explicit change, or fail closed."""
    if not isinstance(text, str) or not isinstance(translation, str):
        raise ValueError("改译请求和当前译文必须是文字。")
    request = re.sub(r"\s+", "", text)
    current = translation.strip()
    if not request or not current:
        raise ValueError("请同时提供改译请求和当前译文。")
    if re.fullmatch(r"[“‘「『].+[”’」』]", request):
        raise ValueError("整句引号里的内容可能是引用，未生成预览。")
    if _META.search(request):
        raise ValueError("这像是在询问或引用命令，请直接说明要怎样改。")
    if _NEGATED_CHANGE.search(request):
        raise ValueError("请求否定了改动，未生成预览。")
    if len(re.findall(r"改成|改为|换成|换为", request)) > 1:
        raise ValueError("一次只能预览一项称呼改译。")
    if _MULTI_COMMAND.search(request):
        raise ValueError("请求包含多项命令，请一次只说明一项改译。")

    request = request.translate({ord(char): None for char in "“”‘’「」『』"})
    match = next((pattern.search(request) for pattern in (
        _EXPLICIT, _STOP_OLD_FIRST, _PRONOUN_NEW_FIRST, _STOP_NEW_FIRST
    ) if pattern.search(request)), None)
    if not match:
        raise ValueError("请明确写出当前称呼和要改成的称呼。")
    old, new = _pair(match)
    if old == new:
        raise ValueError("新旧称呼相同，未生成预览。")
    if current.count(old) != 1:
        raise ValueError("当前译文中的原称呼不唯一，不能自动定位。")
    return old, new, bool(_LOCAL.search(request))
