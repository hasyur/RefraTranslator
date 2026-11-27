from __future__ import annotations

import unicodedata
from collections import deque
from collections.abc import Callable, Iterable, Sequence


Bounds = tuple[int, int, int, int]

_JAPANESE_LANGUAGES = {"ja", "japan", "japanese"}
_ENGLISH_LANGUAGES = {"en", "english"}
_KOREAN_LANGUAGES = {"ko", "korean"}
_CHINESE_LANGUAGES = {"ch", "chinese", "zh", "zh-cn", "zh-tw"}
_HARD_SENTENCE_ENDINGS = ("。", "！", "？", "!", "?", "」", "』")
_SENTENCE_ENDINGS = _HARD_SENTENCE_ENDINGS + ("…",)
_CLOSING_BRACKETS = (")", "]", "）", "】")
_CONTINUATION_ENDINGS = (
    "、",
    ",",
    "，",
    "・",
    "-",
    "‐",
    "‑",
    "—",
    "（",
    "(",
    "「",
    "『",
)


def _scripts_compatible(first: str, second: str, language: str) -> bool:
    first_scripts = _scripts(first)
    second_scripts = _scripts(second)
    if language in _JAPANESE_LANGUAGES:
        first_japanese = bool(first_scripts & {"kana", "han"})
        second_japanese = bool(second_scripts & {"kana", "han"})
        return (first_japanese and second_japanese) or (
            "latin" in first_scripts and "latin" in second_scripts
        )
    if language in _ENGLISH_LANGUAGES:
        return "latin" in first_scripts and "latin" in second_scripts
    if language in _KOREAN_LANGUAGES:
        return "hangul" in first_scripts and "hangul" in second_scripts
    if language in _CHINESE_LANGUAGES:
        return "han" in first_scripts and "han" in second_scripts
    return bool(first_scripts & second_scripts)


def _scripts(text: str) -> set[str]:
    result: set[str] = set()
    for character in text:
        codepoint = ord(character)
        if (
            0x3040 <= codepoint <= 0x30FF
            or 0x31F0 <= codepoint <= 0x31FF
            or 0xFF65 <= codepoint <= 0xFF9F
            or 0x1B000 <= codepoint <= 0x1B16F
        ):
            result.add("kana")
        elif (
            0x3400 <= codepoint <= 0x4DBF
            or 0x4E00 <= codepoint <= 0x9FFF
            or 0xF900 <= codepoint <= 0xFAFF
            or 0x20000 <= codepoint <= 0x323AF
        ):
            result.add("han")
        elif (
            0x1100 <= codepoint <= 0x11FF
            or 0x3130 <= codepoint <= 0x318F
            or 0xAC00 <= codepoint <= 0xD7AF
        ):
            result.add("hangul")
        elif "LATIN" in unicodedata.name(character, ""):
            result.add("latin")
    return result


def _join_inline(parts: Iterable[str]) -> str:
    result = ""
    for raw_part in parts:
        part = raw_part.strip()
        if not part:
            continue
        if result and _needs_space(result[-1], part[0]):
            result += " "
        result += part
    return result


def _needs_space(left: str, right: str) -> bool:
    return left.isascii() and right.isascii() and left.isalnum() and right.isalnum()


def _has_letter(text: str) -> bool:
    return any(unicodedata.category(character).startswith("L") for character in text)


def _has_hard_sentence_ending(text: str) -> bool:
    return _without_closing_brackets(text).endswith(_HARD_SENTENCE_ENDINGS)


def _has_sentence_ending(text: str) -> bool:
    return _without_closing_brackets(text).endswith(_SENTENCE_ENDINGS)


def _has_continuation_ending(text: str) -> bool:
    return text.rstrip().endswith(_CONTINUATION_ENDINGS)


def _without_closing_brackets(text: str) -> str:
    stripped = text.rstrip()
    while stripped.endswith(_CLOSING_BRACKETS):
        stripped = stripped[:-1].rstrip()
    return stripped


def _union_bounds(bounds: Sequence[Bounds]) -> Bounds:
    return (
        min(item[0] for item in bounds),
        min(item[1] for item in bounds),
        max(item[2] for item in bounds),
        max(item[3] for item in bounds),
    )


def _width(bounds: Bounds) -> int:
    return max(1, bounds[2] - bounds[0])


def _height(bounds: Bounds) -> int:
    return max(1, bounds[3] - bounds[1])


def _center_x(bounds: Bounds) -> float:
    return (bounds[0] + bounds[2]) / 2


def _axis_overlap(
    first_start: int,
    first_end: int,
    second_start: int,
    second_end: int,
) -> int:
    return max(0, min(first_end, second_end) - max(first_start, second_start))


def _horizontal_gap(first: Bounds, second: Bounds) -> int:
    if first[2] < second[0]:
        return second[0] - first[2]
    if second[2] < first[0]:
        return first[0] - second[2]
    return 0


def _vertical_gap(first: Bounds, second: Bounds) -> int:
    if first[3] < second[1]:
        return second[1] - first[3]
    if second[3] < first[1]:
        return first[1] - second[3]
    return 0


def _components(
    values: Sequence[int],
    related: Callable[[int, int], bool],
) -> tuple[tuple[int, ...], ...]:
    pending = set(values)
    components: list[tuple[int, ...]] = []
    while pending:
        root = min(pending)
        pending.remove(root)
        queue = deque((root,))
        component = [root]
        while queue:
            current = queue.popleft()
            neighbors = tuple(
                candidate for candidate in pending if related(current, candidate)
            )
            for candidate in neighbors:
                pending.remove(candidate)
                queue.append(candidate)
                component.append(candidate)
        components.append(tuple(component))
    return tuple(components)
