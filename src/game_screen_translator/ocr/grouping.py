from __future__ import annotations

from typing import Iterable

from game_screen_translator.ocr._grouping_ambiguity import (
    _horizontal_merge_ambiguities,
    apply_horizontal_arbitration,
)
from game_screen_translator.ocr._grouping_horizontal_edges import (
    _menu_like_rows,
    _mutual_horizontal_edges,
)
from game_screen_translator.ocr._grouping_models import (
    HorizontalAmbiguityKind,
    HorizontalMergeAmbiguity,
    HorizontalPartition,
    OcrLineLike,
    Orientation,
    TranslationGroup,
    TranslationGroupMember,
    validate_horizontal_partition,
)
from game_screen_translator.ocr._grouping_primitives import Bounds, _JAPANESE_LANGUAGES
from game_screen_translator.ocr._grouping_rows import (
    _horizontal_group,
    _horizontal_rows,
    _row_chains,
    _single_group,
    _vertical_groups,
)
from game_screen_translator.ocr._grouping_stabilizer import TranslationGroupStabilizer
from game_screen_translator.ocr.types import OcrText


__all__ = [
    "Bounds",
    "HorizontalAmbiguityKind",
    "HorizontalMergeAmbiguity",
    "HorizontalPartition",
    "OcrLineLike",
    "OcrText",
    "Orientation",
    "TranslationGroup",
    "TranslationGroupMember",
    "TranslationGroupStabilizer",
    "apply_horizontal_arbitration",
    "build_translation_groups",
    "validate_horizontal_partition",
]


def build_translation_groups(
    lines: Iterable[OcrLineLike],
    *,
    source_language: str,
    merge_enabled: bool = True,
    ambiguities: list[HorizontalMergeAmbiguity] | None = None,
) -> tuple[TranslationGroup, ...]:
    """Build conservative translation groups without destroying OCR-line identity.

    Horizontal fragments are first consolidated into visual rows. Cross-row
    wrapping then uses one-to-one, mutual-best adjacency rather than an
    unrestricted connected component, so one ambiguous row cannot bridge two
    independent paragraphs. Japanese vertical grouping is enabled only for a
    Japanese OCR language and requires at least one clearly tall fragment.
    """

    members = tuple(
        sorted(
            (TranslationGroupMember.from_line(line) for line in lines),
            key=lambda member: (member.bounds[1], member.bounds[0], member.track_id),
        )
    )
    if not members:
        return ()
    if len({member.track_id for member in members}) != len(members):
        raise ValueError("OCR 行中存在重复 track_id")
    if not merge_enabled:
        return tuple(_single_group(member) for member in members)

    remaining = set(range(len(members)))
    groups: list[TranslationGroup] = []
    language = source_language.strip().lower()

    if language in _JAPANESE_LANGUAGES:
        for indices, group in _vertical_groups(members):
            groups.append(group)
            remaining.difference_update(indices)

    rows = _horizontal_rows(tuple(sorted(remaining)), members)
    margin_ambiguities: list[tuple[int, ...]] | None = (
        [] if ambiguities is not None else None
    )
    edges = _mutual_horizontal_edges(
        rows,
        language,
        _menu_like_rows(rows),
        margin_ambiguities=margin_ambiguities,
    )
    if ambiguities is not None:
        ambiguities.extend(
            _horizontal_merge_ambiguities(
                rows,
                language,
                edges,
                tuple(margin_ambiguities or ()),
            )
        )
    groups.extend(
        _horizontal_group(tuple(rows[index] for index in chain))
        for chain in _row_chains(range(len(rows)), edges)
    )
    return tuple(sorted(groups, key=lambda group: (group.bounds[1], group.bounds[0])))
