from __future__ import annotations

from dataclasses import dataclass
from typing import Literal, Protocol, Sequence

from game_screen_translator.ocr._grouping_primitives import (
    Bounds,
    _join_inline,
    _union_bounds,
)
from game_screen_translator.ocr.types import OcrText


Orientation = Literal["single", "horizontal", "vertical"]
HorizontalAmbiguityKind = Literal[
    "partial_chain",
    "candidate_margin",
    "menu_sentence_conflict",
]
HorizontalPartition = tuple[tuple[int, ...], ...]


class OcrLineLike(Protocol):
    track_id: str
    text: str
    confidence: float
    bounds: Bounds


@dataclass(frozen=True, slots=True)
class TranslationGroupMember:
    track_id: str
    text: str
    confidence: float
    bounds: Bounds

    @classmethod
    def from_line(cls, line: OcrLineLike) -> TranslationGroupMember:
        return cls(line.track_id, line.text, line.confidence, line.bounds)


@dataclass(frozen=True, slots=True)
class TranslationGroup:
    """A translation unit whose atomic OCR-line identities remain intact."""

    members: tuple[TranslationGroupMember, ...]
    orientation: Orientation
    row_breaks: tuple[int, ...] = ()
    confidence: float = 1.0

    def __post_init__(self) -> None:
        if not self.members:
            raise ValueError("翻译分组至少需要一个 OCR 行")
        member_ids = tuple(member.track_id for member in self.members)
        if len(set(member_ids)) != len(member_ids):
            raise ValueError("翻译分组中存在重复 OCR 行")
        if any(index <= 0 or index >= len(self.members) for index in self.row_breaks):
            raise ValueError("翻译分组换行位置越界")
        if tuple(sorted(set(self.row_breaks))) != self.row_breaks:
            raise ValueError("翻译分组换行位置必须递增且唯一")
        if not 0 <= self.confidence <= 1:
            raise ValueError("翻译分组置信度必须在 0 到 1 之间")

    @property
    def member_ids(self) -> tuple[str, ...]:
        return tuple(member.track_id for member in self.members)

    @property
    def bounds(self) -> Bounds:
        return _union_bounds(tuple(member.bounds for member in self.members))

    @property
    def text(self) -> str:
        rows: list[str] = []
        start = 0
        for end in self.row_breaks + (len(self.members),):
            rows.append(_join_inline(member.text for member in self.members[start:end]))
            start = end
        return "\n".join(row for row in rows if row)

    @property
    def observation(self) -> OcrText:
        left, top, right, bottom = self.bounds
        return OcrText(
            self.text,
            self.confidence,
            ((left, top), (right, top), (right, bottom), (left, bottom)),
            self.member_ids,
        )


@dataclass(frozen=True, slots=True)
class HorizontalMergeAmbiguity:
    """A bounded horizontal row block whose rule topology needs arbitration."""

    row_member_ids: tuple[tuple[str, ...], ...]
    row_texts: tuple[str, ...]
    row_bounds: tuple[Bounds, ...]
    kinds: tuple[HorizontalAmbiguityKind, ...]
    rule_partition: HorizontalPartition
    allowed_edges: tuple[tuple[int, int], ...]

    def __post_init__(self) -> None:
        row_count = len(self.row_member_ids)
        if row_count < 2:
            raise ValueError("歧义文字块至少需要两行")
        if len(self.row_texts) != row_count or len(self.row_bounds) != row_count:
            raise ValueError("歧义文字块的行信息数量不一致")
        member_ids = tuple(
            member_id
            for row_member_ids in self.row_member_ids
            for member_id in row_member_ids
        )
        if not member_ids or len(set(member_ids)) != len(member_ids):
            raise ValueError("歧义文字块成员为空或重复")
        if not self.kinds or len(set(self.kinds)) != len(self.kinds):
            raise ValueError("歧义文字块必须包含唯一的触发类型")
        validate_horizontal_partition(
            self.rule_partition,
            row_count=row_count,
            allowed_edges=self.allowed_edges,
        )

    @property
    def member_ids(self) -> tuple[str, ...]:
        return tuple(
            member_id
            for row_member_ids in self.row_member_ids
            for member_id in row_member_ids
        )


def validate_horizontal_partition(
    partition: Sequence[Sequence[int]],
    *,
    row_count: int,
    allowed_edges: Sequence[tuple[int, int]],
) -> HorizontalPartition:
    """Validate an exact, ordered partition over a bounded ambiguity block."""

    if row_count < 1 or not partition:
        raise ValueError("分段结果不能为空")
    normalized = tuple(tuple(group) for group in partition)
    if any(not group for group in normalized):
        raise ValueError("分段结果中存在空组")
    flattened = tuple(index for group in normalized for index in group)
    if any(
        type(index) is not int or index < 0 or index >= row_count for index in flattened
    ):
        raise ValueError("分段结果包含越界行号")
    if len(flattened) != row_count or set(flattened) != set(range(row_count)):
        raise ValueError("分段结果必须不重不漏地覆盖全部行")
    if any(tuple(sorted(group)) != group for group in normalized):
        raise ValueError("每个分组内的行号必须按画面顺序递增")
    if tuple(sorted(normalized, key=lambda group: group[0])) != normalized:
        raise ValueError("分组必须按画面顺序排列")
    allowed = set(allowed_edges)
    for group in normalized:
        for upper, lower in zip(group, group[1:]):
            if (upper, lower) not in allowed:
                raise ValueError("分段结果跨越了不允许合并的明确边界")
    return normalized
