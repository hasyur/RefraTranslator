from __future__ import annotations

import re
import unicodedata
from collections import Counter
from dataclasses import dataclass
from decimal import Decimal
from typing import Protocol, Sequence

from game_screen_translator.domain import (
    ContextPair,
    GlossaryEntry,
    RevisionRegistry,
    SourceText,
    TranslationBatch,
    TranslationResult,
)
from game_screen_translator.translation.hy_mt import HyMtPromptBuilder, HyMtResponseParser


class CompletionTransport(Protocol):
    async def complete(self, prompt: str) -> str: ...


@dataclass(frozen=True, slots=True)
class TranslationOutcome:
    """Parsed translations and sources flagged for quality correction."""

    results: tuple[TranslationResult, ...]
    discarded_stale: tuple[SourceText, ...]
    suspected_untranslated: tuple[SourceText, ...] = ()


_PERCENTAGE_VALUE = r"(?P<value>[0-9]+(?:,[0-9]{3})*(?:\.[0-9]+)?)[ \t]*%"
_SIGNED_PERCENTAGE_RE = re.compile(rf"(?P<sign>\+/-|[-+−±])[ \t]*{_PERCENTAGE_VALUE}")
_STATED_PERCENTAGE_CHANGE_RE = re.compile(
    rf"(?:(?P<increase>增加|提高|提升)|减少|降低|下降)(?:了)?[ \t]*{_PERCENTAGE_VALUE}"
)
_LATIN_RE = re.compile(r"[A-Za-z]")
_SHORT_ACRONYM_RE = re.compile(r"[A-Z]{1,3}")
_DOTTED_ACRONYM_RE = re.compile(r"(?:[A-Z]\.){2,}[A-Z]?\.?")
_CODE_RE = re.compile(r"(?=.*\d)[A-Za-z0-9_.:/\\-]+")
_CAMEL_CASE_BRAND_RE = re.compile(r"[A-Z][a-z]+(?:[A-Z][A-Za-z0-9]*)+")
_URL_OR_EMAIL_RE = re.compile(r"(?:https?://\S+|www\.\S+|\S+@\S+)", re.IGNORECASE)


def _normalized_text(value: str) -> str:
    return " ".join(unicodedata.normalize("NFKC", value).split())


def _is_hiragana(character: str) -> bool:
    codepoint = ord(character)
    return 0x3040 <= codepoint <= 0x309F


def _is_katakana(character: str) -> bool:
    codepoint = ord(character)
    return (
        0x30A0 <= codepoint <= 0x30FF
        or 0x31F0 <= codepoint <= 0x31FF
        or 0xFF65 <= codepoint <= 0xFF9F
    )


def _contains_kana(value: str) -> bool:
    return any(
        _is_hiragana(character)
        or _is_katakana(character)
        or 0x1B000 <= ord(character) <= 0x1B16F
        for character in value
    )


def _content_key_without_kana(value: str) -> str:
    normalized = unicodedata.normalize("NFKC", value)
    return "".join(
        character
        for character in normalized
        if character.isalnum()
        and not _is_hiragana(character)
        and not _is_katakana(character)
        and not 0x1B000 <= ord(character) <= 0x1B16F
    )


def _kana_count(value: str) -> int:
    normalized = unicodedata.normalize("NFKC", value)
    return sum(
        1
        for character in normalized
        if _is_hiragana(character)
        or _is_katakana(character)
        or 0x1B000 <= ord(character) <= 0x1B16F
    )


def _content_key(value: str) -> str:
    normalized = unicodedata.normalize("NFKC", value)
    return "".join(character for character in normalized if character.isalnum())


def _is_obvious_latin_exemption(value: str) -> bool:
    compact = value.strip()
    return bool(
        _SHORT_ACRONYM_RE.fullmatch(compact)
        or _DOTTED_ACRONYM_RE.fullmatch(compact)
        or _CODE_RE.fullmatch(compact)
        or _CAMEL_CASE_BRAND_RE.fullmatch(compact)
        or _URL_OR_EMAIL_RE.fullmatch(compact)
    )


def is_suspected_untranslated(
    source_text: str,
    translated_text: str,
) -> bool:
    """Return whether the result appears to copy or omit translatable text."""

    source = _normalized_text(source_text)
    translated = _normalized_text(translated_text)
    if not source or not translated:
        return False
    if _contains_kana(translated):
        return True
    if _contains_kana(source):
        source_without_kana = _content_key_without_kana(source)
        if (
            source_without_kana
            and _kana_count(source) > len(source_without_kana)
            and source_without_kana == _content_key(translated)
        ):
            return True
    if source == translated:
        return bool(_LATIN_RE.search(source)) and not _is_obvious_latin_exemption(source)
    return False


def _percentage_value(match: re.Match[str]) -> Decimal:
    return Decimal(match["value"].replace(",", ""))


def _changed_percentages(
    text: str, *, allow_direction_words: bool = False
) -> Counter[tuple[str, Decimal]]:
    normalized = unicodedata.normalize("NFKC", text)
    percentages: Counter[tuple[str, Decimal]] = Counter()
    for match in _SIGNED_PERCENTAGE_RE.finditer(normalized):
        sign = match["sign"].replace("−", "-").replace("+/-", "±")
        if sign == "-":
            preceding = normalized[:match.start()].rstrip(" \t")[-1:]
            # A dash between numbers such as "10 - 12%" marks a range.
            if preceding.isdecimal() or preceding == "%":
                continue
        percentages[sign, _percentage_value(match)] += 1

    # A single direct phrase like "增加12%" can express the same stat as "+12%".
    if allow_direction_words and not percentages and normalized.count("%") == 1:
        change = _STATED_PERCENTAGE_CHANGE_RE.search(normalized)
        if change is not None:
            preceding = normalized[:change.start()].rstrip(" \t")
            if not preceding.endswith(("不", "未", "没有", "不会", "不能")):
                sign = "+" if change["increase"] else "-"
                percentages[sign, _percentage_value(change)] += 1
    return percentages


def needs_translation_correction(source_text: str, translated_text: str) -> bool:
    if is_suspected_untranslated(source_text, translated_text):
        return True
    source_percentages = _changed_percentages(source_text)
    return bool(source_percentages) and source_percentages != _changed_percentages(
        translated_text, allow_direction_words=True
    )


class TranslationService:
    def __init__(
        self,
        transport: CompletionTransport,
        *,
        prompt_builder: HyMtPromptBuilder,
        response_parser: HyMtResponseParser | None = None,
        revisions: RevisionRegistry | None = None,
    ) -> None:
        self._transport = transport
        self._prompt_builder = prompt_builder
        self._response_parser = response_parser or HyMtResponseParser()
        self.revisions = revisions or RevisionRegistry()

    async def translate(
        self,
        batch: TranslationBatch,
        *,
        glossary: Sequence[GlossaryEntry] = (),
        context: Sequence[ContextPair] = (),
        discard_stale: bool = True,
        retry_count: int | None = None,
    ) -> TranslationOutcome:
        if retry_count not in (None, 0, 1, 2):
            raise ValueError("翻译纠正阶段必须是 0、1 或 2")

        self.revisions.observe_batch(batch)
        prompt = self._prompt_builder.build(
            batch,
            glossary=glossary,
            context=context,
            retry_count=retry_count or 0,
        )
        raw_response = await self._transport.complete(prompt)
        translated_by_id = self._response_parser.parse(
            raw_response,
            (item.wire_id for item in batch.items),
        )

        if retry_count is None:
            retry_sources: tuple[SourceText, ...] = ()
            for correction_retry_count in (1, 2):
                retry_sources = tuple(
                    source
                    for source in batch.items
                    if needs_translation_correction(
                        source.text,
                        translated_by_id[source.wire_id],
                    )
                )
                if not retry_sources:
                    break
                retry_batch = TranslationBatch(retry_sources)
                retry_prompt = self._prompt_builder.build(
                    retry_batch,
                    retry_count=correction_retry_count,
                )
                retry_response = await self._transport.complete(retry_prompt)
                translated_by_id.update(
                    self._response_parser.parse(
                        retry_response,
                        (item.wire_id for item in retry_sources),
                    )
                )

        suspected_ids = {
            source.wire_id
            for source in batch.items
            if needs_translation_correction(
                source.text,
                translated_by_id[source.wire_id],
            )
        }

        results: list[TranslationResult] = []
        discarded: list[SourceText] = []
        suspected: list[SourceText] = []
        for source in batch.items:
            if discard_stale and not self.revisions.is_current(source):
                discarded.append(source)
                continue
            results.append(
                TranslationResult(
                    source=source,
                    translated_text=translated_by_id[source.wire_id],
                )
            )
            if source.wire_id in suspected_ids:
                suspected.append(source)
        return TranslationOutcome(tuple(results), tuple(discarded), tuple(suspected))
