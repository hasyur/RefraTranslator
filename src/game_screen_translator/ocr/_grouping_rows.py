from __future__ import annotations

from collections.abc import Iterator, Sequence
from dataclasses import dataclass

from game_screen_translator.ocr._grouping_models import (
    Orientation,
    TranslationGroup,
    TranslationGroupMember,
)
from game_screen_translator.ocr._grouping_primitives import (
    Bounds,
    _axis_overlap,
    _center_x,
    _components,
    _has_letter,
    _height,
    _horizontal_gap,
    _join_inline,
    _union_bounds,
    _vertical_gap,
    _width,
)


@dataclass(frozen=True, slots=True)
class _TextRow:
    members: tuple[TranslationGroupMember, ...]

    @property
    def bounds(self) -> Bounds:
        return _union_bounds(tuple(member.bounds for member in self.members))

    @property
    def text(self) -> str:
        return _join_inline(member.text for member in self.members)

    @property
    def confidence(self) -> float:
        return min(member.confidence for member in self.members)


def _single_group(member: TranslationGroupMember) -> TranslationGroup:
    return TranslationGroup((member,), "single", (), member.confidence)


def _vertical_groups(
    members: Sequence[TranslationGroupMember],
) -> Iterator[tuple[tuple[int, ...], TranslationGroup]]:
    for columns in _vertical_blocks(members):
        indices = tuple(index for column in columns for index in column)
        if len(indices) < 2:
            continue
        ordered_members = tuple(members[index] for index in indices)
        breaks: list[int] = []
        offset = 0
        for column in columns[:-1]:
            offset += len(column)
            breaks.append(offset)
        yield (
            indices,
            TranslationGroup(
                ordered_members,
                "vertical",
                tuple(breaks),
                min(member.confidence for member in ordered_members),
            ),
        )


def _vertical_blocks(
    members: Sequence[TranslationGroupMember],
) -> tuple[tuple[tuple[int, ...], ...], ...]:
    candidates = tuple(
        index
        for index, member in enumerate(members)
        if _width(member.bounds) <= _height(member.bounds) * 1.25
    )
    components = _components(
        candidates,
        lambda first, second: _same_vertical_column(
            members[first].bounds,
            members[second].bounds,
        ),
    )
    columns: list[tuple[int, ...]] = []
    for component in components:
        if len(component) < 2:
            continue
        # Three stacked square menu labels are not evidence of vertical text.
        if not any(
            _height(members[index].bounds) >= _width(members[index].bounds) * 1.6
            for index in component
        ):
            continue
        columns.append(
            tuple(
                sorted(
                    component,
                    key=lambda index: (
                        members[index].bounds[1],
                        members[index].bounds[0],
                    ),
                )
            )
        )

    if not columns:
        return ()
    column_bounds = tuple(
        _union_bounds(tuple(members[index].bounds for index in column))
        for column in columns
    )
    blocks = _components(
        tuple(range(len(columns))),
        lambda first, second: _neighboring_vertical_columns(
            column_bounds[first],
            column_bounds[second],
        ),
    )
    return tuple(
        tuple(
            columns[index]
            for index in sorted(
                component,
                key=lambda index: (
                    -_center_x(column_bounds[index]),
                    column_bounds[index][1],
                ),
            )
        )
        for component in blocks
    )


def _same_vertical_column(first: Bounds, second: Bounds) -> bool:
    overlap = _axis_overlap(first[0], first[2], second[0], second[2])
    overlap_ratio = overlap / max(1, min(_width(first), _width(second)))
    center_distance = abs(_center_x(first) - _center_x(second))
    aligned = (
        overlap_ratio >= 0.45
        or center_distance <= max(_width(first), _width(second)) * 0.40
    )
    glyph_size = max(
        min(_width(first), _height(first)),
        min(_width(second), _height(second)),
    )
    return aligned and _vertical_gap(first, second) <= glyph_size * 1.15


def _neighboring_vertical_columns(first: Bounds, second: Bounds) -> bool:
    height_ratio = min(_height(first), _height(second)) / max(
        1, max(_height(first), _height(second))
    )
    if height_ratio < 0.45:
        return False
    vertical_overlap = _axis_overlap(first[1], first[3], second[1], second[3])
    overlap_ratio = vertical_overlap / max(1, min(_height(first), _height(second)))
    top_alignment = abs(first[1] - second[1])
    vertically_related = (
        overlap_ratio >= 0.40
        or top_alignment <= max(_width(first), _width(second)) * 1.5
    )
    horizontal_gap = _horizontal_gap(first, second)
    return (
        vertically_related
        and horizontal_gap <= max(_width(first), _width(second)) * 1.5
    )


def _horizontal_rows(
    indices: Sequence[int],
    members: Sequence[TranslationGroupMember],
) -> tuple[_TextRow, ...]:
    components = _components(
        indices,
        lambda first, second: _same_visual_row(
            members[first],
            members[second],
        ),
    )
    rows = tuple(
        _TextRow(
            tuple(
                members[index]
                for index in sorted(
                    component,
                    key=lambda index: members[index].bounds[0],
                )
            )
        )
        for component in components
    )
    return tuple(sorted(rows, key=lambda row: (row.bounds[1], row.bounds[0])))


def _same_visual_row(
    first_member: TranslationGroupMember,
    second_member: TranslationGroupMember,
) -> bool:
    if not _has_letter(first_member.text) or not _has_letter(second_member.text):
        return False
    first = first_member.bounds
    second = second_member.bounds
    first_height = _height(first)
    second_height = _height(second)
    height_ratio = min(first_height, second_height) / max(first_height, second_height)
    if height_ratio < 0.55:
        return False
    overlap = _axis_overlap(first[1], first[3], second[1], second[3])
    overlap_ratio = overlap / max(1, min(first_height, second_height))
    return (
        overlap_ratio >= 0.65
        and _horizontal_gap(first, second) <= max(first_height, second_height) * 0.75
    )


def _horizontal_group(rows: Sequence[_TextRow]) -> TranslationGroup:
    members: list[TranslationGroupMember] = []
    row_breaks: list[int] = []
    for row in rows:
        if members:
            row_breaks.append(len(members))
        members.extend(row.members)
    orientation: Orientation = "single" if len(members) == 1 else "horizontal"
    return TranslationGroup(
        tuple(members),
        orientation,
        tuple(row_breaks),
        min(member.confidence for member in members),
    )


def _row_chains(
    indices: Sequence[int],
    edges: dict[int, int],
) -> Iterator[tuple[int, ...]]:
    included = set(indices)
    incoming = {
        lower
        for upper, lower in edges.items()
        if upper in included and lower in included
    }
    consumed: set[int] = set()
    for start in indices:
        if start in incoming or start in consumed:
            continue
        chain = [start]
        while chain[-1] in edges and edges[chain[-1]] in included:
            lower = edges[chain[-1]]
            if lower in chain:
                break
            chain.append(lower)
        consumed.update(chain)
        yield tuple(chain)
    for index in indices:
        if index not in consumed:
            yield (index,)
