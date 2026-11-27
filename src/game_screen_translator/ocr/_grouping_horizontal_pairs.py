from __future__ import annotations

from dataclasses import dataclass

from game_screen_translator.ocr._grouping_primitives import (
    Bounds,
    _axis_overlap,
    _center_x,
    _has_continuation_ending,
    _has_hard_sentence_ending,
    _has_letter,
    _has_sentence_ending,
    _height,
    _scripts_compatible,
    _vertical_gap,
    _width,
)
from game_screen_translator.ocr._grouping_rows import _TextRow


_COMPACT_LABEL_MAX_VISUAL_SPAN = 12.0
_DENSE_PROSE_MIN_VISUAL_SPAN = 10.0
_SHORT_COMPLETED_TAIL_MIN_HEIGHT_RATIO = 0.60


@dataclass(frozen=True, slots=True)
class _HorizontalPairGeometry:
    upper_width: int
    lower_width: int
    line_height: int
    height_ratio: float
    gap: int
    alignment_quality: float
    overlap_ratio: float

    @property
    def upper_visual_span(self) -> float:
        return self.upper_width / max(1.0, self.line_height)

    @property
    def lower_visual_span(self) -> float:
        return self.lower_width / max(1.0, self.line_height)


def _can_continue_between(upper_text: str, lower_text: str, language: str) -> bool:
    return (
        _has_letter(upper_text)
        and _has_letter(lower_text)
        and not _has_hard_sentence_ending(upper_text)
        and _scripts_compatible(upper_text, lower_text, language)
    )


def _horizontal_pair_geometry(
    upper: _TextRow,
    lower: _TextRow,
    language: str,
) -> _HorizontalPairGeometry | None:
    """Apply the shared gates for scoring and for allowed arbitration edges."""

    upper_text, lower_text = upper.text, lower.text
    if not _can_continue_between(upper_text, lower_text, language):
        return None

    upper_bounds, lower_bounds = upper.bounds, lower.bounds
    if lower_bounds[1] <= upper_bounds[1]:
        return None
    upper_height = _height(upper_bounds)
    lower_height = _height(lower_bounds)
    line_height = max(upper_height, lower_height)
    height_ratio = min(upper_height, lower_height) / line_height
    if height_ratio < _SHORT_COMPLETED_TAIL_MIN_HEIGHT_RATIO:
        return None
    gap = _vertical_gap(upper_bounds, lower_bounds)
    if gap > line_height * 0.85:
        return None

    upper_width = _width(upper_bounds)
    lower_width = _width(lower_bounds)
    if upper_width / max(1.0, line_height) < 3.5:
        return None
    if height_ratio < 0.72 and not _is_short_completed_tail(
        upper_text,
        lower_text,
        upper_bounds,
        lower_bounds,
        line_height=line_height,
    ):
        return None

    left_quality, alignment_quality = _horizontal_alignment(
        upper_bounds,
        lower_bounds,
        line_height,
    )
    if alignment_quality <= 0:
        return None

    overlap = _axis_overlap(
        upper_bounds[0],
        upper_bounds[2],
        lower_bounds[0],
        lower_bounds[2],
    )
    overlap_ratio = overlap / max(1, min(upper_width, lower_width))
    if overlap_ratio < 0.35 and left_quality < 0.35:
        return None
    return _HorizontalPairGeometry(
        upper_width,
        lower_width,
        line_height,
        height_ratio,
        gap,
        alignment_quality,
        overlap_ratio,
    )


def _horizontal_alignment(
    upper: Bounds,
    lower: Bounds,
    line_height: int,
) -> tuple[float, float]:
    left_distance = abs(upper[0] - lower[0])
    center_distance = abs(_center_x(upper) - _center_x(lower))
    scale = max(1.0, line_height * 1.25)
    left_quality = max(0.0, 1.0 - left_distance / scale)
    center_quality = max(0.0, 1.0 - center_distance / scale)
    return left_quality, max(left_quality, center_quality)


def _horizontal_pair_evaluation(
    upper: _TextRow,
    lower: _TextRow,
    language: str,
) -> float | None:
    geometry = _horizontal_pair_geometry(upper, lower, language)
    if geometry is None:
        return None

    upper_continues = _has_continuation_ending(upper.text)
    lower_completes = _has_sentence_ending(lower.text)
    dense_prose = (
        geometry.upper_visual_span >= _DENSE_PROSE_MIN_VISUAL_SPAN
        and geometry.lower_visual_span >= _DENSE_PROSE_MIN_VISUAL_SPAN
    )
    if _looks_like_compact_label_pair(upper.text, lower.text, geometry):
        return None
    if not (upper_continues or lower_completes or dense_prose):
        return None
    if geometry.lower_width > geometry.upper_width * 1.25 and not upper_continues:
        return None
    if (
        geometry.upper_visual_span + geometry.lower_visual_span < 5.0
        and not lower_completes
    ):
        return None

    return _horizontal_merge_score(
        geometry,
        upper_continues=upper_continues,
        lower_completes=lower_completes,
        dense_prose=dense_prose,
    )


def _horizontal_merge_score(
    geometry: _HorizontalPairGeometry,
    *,
    upper_continues: bool,
    lower_completes: bool,
    dense_prose: bool,
) -> float:
    gap_quality = max(0.0, 1.0 - geometry.gap / max(1.0, geometry.line_height * 0.85))
    overlap_quality = min(1.0, geometry.overlap_ratio)
    if geometry.upper_width >= geometry.lower_width * 1.10:
        width_quality = min(
            1.0,
            (geometry.upper_width / max(1, geometry.lower_width) - 1.0) / 0.35,
        )
    else:
        width_quality = 0.35 if upper_continues or dense_prose else 0.15
    if upper_continues:
        ending_quality = 1.0
    elif lower_completes:
        ending_quality = 0.85
    else:
        ending_quality = 0.55
    length_quality = min(
        1.0, (geometry.upper_visual_span + geometry.lower_visual_span) / 20
    )
    return (
        gap_quality * 0.23
        + geometry.height_ratio * 0.20
        + geometry.alignment_quality * 0.20
        + overlap_quality * 0.14
        + width_quality * 0.10
        + ending_quality * 0.07
        + length_quality * 0.06
    )


def _looks_like_compact_label_pair(
    upper_text: str,
    lower_text: str,
    geometry: _HorizontalPairGeometry,
) -> bool:
    if (
        _has_sentence_ending(upper_text)
        or _has_sentence_ending(lower_text)
        or _has_continuation_ending(upper_text)
        or _has_continuation_ending(lower_text)
    ):
        return False
    return (
        max(geometry.upper_visual_span, geometry.lower_visual_span)
        <= _COMPACT_LABEL_MAX_VISUAL_SPAN
        and geometry.height_ratio >= 0.80
        and geometry.gap <= geometry.line_height * 0.55
        and geometry.alignment_quality >= 0.65
    )


def _is_short_completed_tail(
    upper_text: str,
    lower_text: str,
    upper_bounds: Bounds,
    lower_bounds: Bounds,
    *,
    line_height: int,
) -> bool:
    """Allow a short, complete final prose row with slightly taller OCR bounds."""

    return (
        _has_sentence_ending(lower_text)
        and _width(upper_bounds) / max(1, line_height) >= _DENSE_PROSE_MIN_VISUAL_SPAN
        and _width(lower_bounds) <= _width(upper_bounds) * 0.45
        and abs(upper_bounds[0] - lower_bounds[0]) <= line_height * 0.5
        and not _has_hard_sentence_ending(upper_text)
    )
