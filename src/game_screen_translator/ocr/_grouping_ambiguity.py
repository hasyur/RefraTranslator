from __future__ import annotations

from collections.abc import Sequence

from game_screen_translator.ocr._grouping_horizontal_edges import (
    _coherent_horizontal_runs,
    _horizontal_geometry_edge,
    _regular_label_geometry_runs,
)
from game_screen_translator.ocr._grouping_models import (
    HorizontalAmbiguityKind,
    HorizontalMergeAmbiguity,
    HorizontalPartition,
    TranslationGroup,
    validate_horizontal_partition,
)
from game_screen_translator.ocr._grouping_primitives import (
    _has_continuation_ending,
    _has_hard_sentence_ending,
    _has_sentence_ending,
)
from game_screen_translator.ocr._grouping_rows import (
    _TextRow,
    _horizontal_group,
    _row_chains,
)


_AMBIGUITY_KIND_ORDER: tuple[HorizontalAmbiguityKind, ...] = (
    "partial_chain",
    "candidate_margin",
    "menu_sentence_conflict",
)


def _horizontal_merge_ambiguities(
    rows: Sequence[_TextRow],
    language: str,
    edges: dict[int, int],
    margin_ambiguities: Sequence[tuple[int, ...]],
) -> tuple[HorizontalMergeAmbiguity, ...]:
    triggers = _ambiguity_triggers(rows, language, edges, margin_ambiguities)
    blocks = _merge_overlapping_triggers(triggers, edges)
    result = [
        _build_ambiguity(rows, language, edges, tuple(sorted(indices)), kinds)
        for indices, kinds in blocks
        if len(indices) >= 2
    ]
    return tuple(
        sorted(result, key=lambda item: (item.row_bounds[0][1], item.row_bounds[0][0]))
    )


def _ambiguity_triggers(
    rows: Sequence[_TextRow],
    language: str,
    edges: dict[int, int],
    margin_ambiguities: Sequence[tuple[int, ...]],
) -> list[tuple[set[int], HorizontalAmbiguityKind]]:
    triggers: list[tuple[set[int], HorizontalAmbiguityKind]] = []
    for run in _coherent_horizontal_runs(rows, language):
        if len(run) < 3:
            continue
        linked = tuple(edges.get(upper) == lower for upper, lower in zip(run, run[1:]))
        if any(linked) and not all(linked):
            triggers.append((set(run), "partial_chain"))

    for competing_rows in margin_ambiguities:
        if len(competing_rows) >= 3:
            triggers.append((set(competing_rows), "candidate_margin"))

    for run in _regular_label_geometry_runs(rows):
        sentence_conflict = any(
            _has_menu_sentence_conflict(rows, upper, lower, language)
            for upper, lower in zip(run, run[1:])
        )
        fully_linked = all(
            edges.get(upper) == lower for upper, lower in zip(run, run[1:])
        )
        if sentence_conflict and not fully_linked:
            triggers.append((set(run), "menu_sentence_conflict"))
    return triggers


def _has_menu_sentence_conflict(
    rows: Sequence[_TextRow],
    upper: int,
    lower: int,
    language: str,
) -> bool:
    upper_text = rows[upper].text
    return (
        not _has_hard_sentence_ending(upper_text)
        and (
            _has_continuation_ending(upper_text)
            or _has_sentence_ending(rows[lower].text)
        )
        and _horizontal_geometry_edge(rows, upper, lower, language)
    )


def _expand_to_rule_chains(indices: set[int], edges: dict[int, int]) -> set[int]:
    # A current rule chain must never be split between two independent requests.
    expanded = set(indices)
    changed = True
    while changed:
        changed = False
        for upper, lower in edges.items():
            if (upper in expanded or lower in expanded) and not {
                upper,
                lower,
            } <= expanded:
                expanded.update((upper, lower))
                changed = True
    return expanded


def _merge_overlapping_triggers(
    triggers: Sequence[tuple[set[int], HorizontalAmbiguityKind]],
    edges: dict[int, int],
) -> list[tuple[set[int], set[HorizontalAmbiguityKind]]]:
    merged: list[tuple[set[int], set[HorizontalAmbiguityKind]]] = []
    for trigger_indices, kind in triggers:
        indices = _expand_to_rule_chains(trigger_indices, edges)
        kinds = {kind}
        overlap_indices = [
            index for index, (existing, _) in enumerate(merged) if existing & indices
        ]
        for index in reversed(overlap_indices):
            existing, existing_kinds = merged.pop(index)
            indices.update(existing)
            kinds.update(existing_kinds)
        merged.append((indices, kinds))
    return merged


def _build_ambiguity(
    rows: Sequence[_TextRow],
    language: str,
    edges: dict[int, int],
    ordered_indices: tuple[int, ...],
    kinds: set[HorizontalAmbiguityKind],
) -> HorizontalMergeAmbiguity:
    local_index = {
        global_index: index for index, global_index in enumerate(ordered_indices)
    }
    allowed_edges = tuple(
        sorted(
            (local_index[upper], local_index[lower])
            for upper in ordered_indices
            for lower in ordered_indices
            if upper < lower
            and _horizontal_geometry_edge(
                rows,
                upper,
                lower,
                language,
                allow_intervening="candidate_margin" in kinds,
            )
        )
    )
    return HorizontalMergeAmbiguity(
        tuple(
            tuple(member.track_id for member in rows[index].members)
            for index in ordered_indices
        ),
        tuple(rows[index].text for index in ordered_indices),
        tuple(rows[index].bounds for index in ordered_indices),
        tuple(kind for kind in _AMBIGUITY_KIND_ORDER if kind in kinds),
        _partition_from_edges(ordered_indices, edges, local_index),
        allowed_edges,
    )


def _partition_from_edges(
    ordered_indices: Sequence[int],
    edges: dict[int, int],
    local_index: dict[int, int],
) -> HorizontalPartition:
    groups = (
        tuple(local_index[index] for index in chain)
        for chain in _row_chains(ordered_indices, edges)
    )
    return tuple(sorted(groups, key=lambda group: group[0]))


def apply_horizontal_arbitration(
    groups: Sequence[TranslationGroup],
    ambiguity: HorizontalMergeAmbiguity,
    partition: Sequence[Sequence[int]],
) -> tuple[TranslationGroup, ...]:
    """Replace only one ambiguity block while preserving all atomic OCR identities."""

    normalized = validate_horizontal_partition(
        partition,
        row_count=len(ambiguity.row_member_ids),
        allowed_edges=ambiguity.allowed_edges,
    )
    affected = set(ambiguity.member_ids)
    members_by_id = {
        member.track_id: member for group in groups for member in group.members
    }
    if not affected <= members_by_id.keys():
        raise ValueError("仲裁文字块已经不属于当前分组快照")
    remaining: list[TranslationGroup] = []
    for group in groups:
        group_ids = set(group.member_ids)
        overlap = group_ids & affected
        if overlap and not group_ids <= affected:
            raise ValueError("仲裁文字块切断了现有规则分组")
        if not overlap:
            remaining.append(group)
    rows = tuple(
        _TextRow(tuple(members_by_id[member_id] for member_id in member_ids))
        for member_ids in ambiguity.row_member_ids
    )
    resolved = [
        _horizontal_group(tuple(rows[index] for index in row_group))
        for row_group in normalized
    ]
    return tuple(
        sorted(
            (*remaining, *resolved),
            key=lambda group: (group.bounds[1], group.bounds[0]),
        )
    )
