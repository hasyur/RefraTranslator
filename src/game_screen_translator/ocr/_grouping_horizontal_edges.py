from __future__ import annotations

from collections.abc import Sequence

from game_screen_translator.ocr._grouping_horizontal_pairs import (
    _horizontal_pair_evaluation,
    _horizontal_pair_geometry,
)
from game_screen_translator.ocr._grouping_primitives import (
    _axis_overlap,
    _center_x,
    _has_continuation_ending,
    _has_sentence_ending,
    _height,
    _vertical_gap,
    _width,
)
from game_screen_translator.ocr._grouping_rows import _TextRow


_HORIZONTAL_MERGE_MIN_SCORE = 0.68
_HORIZONTAL_MERGE_MIN_MARGIN = 0.06
_MENU_SHORT_MAX_VISUAL_SPAN = 12.0
_MENU_REGULAR_MAX_VISUAL_SPAN = 18.0


_ScoredEdge = tuple[int, int, float]
_RankedChoices = dict[int, list[tuple[float, int]]]


def _mutual_horizontal_edges(
    rows: Sequence[_TextRow],
    language: str,
    menu_rows: set[int],
    *,
    margin_ambiguities: list[tuple[int, ...]] | None = None,
) -> dict[int, int]:
    candidates, all_scored = _score_horizontal_candidates(rows, language, menu_rows)
    if margin_ambiguities is not None:
        # A near tie can flag ambiguity even when a row blocks one candidate.
        for ranked in _rank_candidates(all_scored):
            for row, choices in ranked.items():
                above_minimum = choices[0][0] >= _HORIZONTAL_MERGE_MIN_SCORE
                if above_minimum and _has_close_runner_up(choices):
                    margin_ambiguities.append(_competing_rows(row, choices))

    outgoing, incoming = _rank_candidates(candidates)
    return _mutual_best_edges(outgoing, incoming, margin_ambiguities)


def _score_horizontal_candidates(
    rows: Sequence[_TextRow],
    language: str,
    menu_rows: set[int],
) -> tuple[list[_ScoredEdge], list[_ScoredEdge]]:
    candidates: list[_ScoredEdge] = []
    all_scored: list[_ScoredEdge] = []
    for upper_index, upper in enumerate(rows):
        if upper_index in menu_rows:
            continue
        for lower_index in range(upper_index + 1, len(rows)):
            if lower_index in menu_rows:
                continue
            score = _horizontal_pair_evaluation(upper, rows[lower_index], language)
            if score is None:
                continue
            edge = (upper_index, lower_index, score)
            all_scored.append(edge)
            if not _has_intervening_row(upper_index, lower_index, rows):
                candidates.append(edge)
    return candidates, all_scored


def _rank_candidates(
    candidates: Sequence[_ScoredEdge],
) -> tuple[_RankedChoices, _RankedChoices]:
    outgoing: _RankedChoices = {}
    incoming: _RankedChoices = {}
    for upper, lower, score in candidates:
        outgoing.setdefault(upper, []).append((score, lower))
        incoming.setdefault(lower, []).append((score, upper))
    for ranked in (outgoing, incoming):
        for choices in ranked.values():
            choices.sort(reverse=True)
    return outgoing, incoming


def _has_close_runner_up(choices: Sequence[tuple[float, int]]) -> bool:
    return (
        len(choices) > 1
        and choices[0][0] - choices[1][0] < _HORIZONTAL_MERGE_MIN_MARGIN
    )


def _competing_rows(row: int, choices: Sequence[tuple[float, int]]) -> tuple[int, ...]:
    return tuple(sorted({row, choices[0][1], choices[1][1]}))


def _mutual_best_edges(
    outgoing: _RankedChoices,
    incoming: _RankedChoices,
    margin_ambiguities: list[tuple[int, ...]] | None,
) -> dict[int, int]:
    edges: dict[int, int] = {}
    for upper, choices in outgoing.items():
        best_score, lower = choices[0]
        incoming_choices = incoming[lower]
        if incoming_choices[0][1] != upper or best_score < _HORIZONTAL_MERGE_MIN_SCORE:
            continue
        if _has_close_runner_up(choices):
            if margin_ambiguities is not None:
                margin_ambiguities.append(_competing_rows(upper, choices))
            continue
        if _has_close_runner_up(incoming_choices):
            if margin_ambiguities is not None:
                margin_ambiguities.append(_competing_rows(lower, incoming_choices))
            continue
        edges[upper] = lower
    return edges


def _has_intervening_row(
    upper_index: int,
    lower_index: int,
    rows: Sequence[_TextRow],
) -> bool:
    if lower_index == upper_index + 1:
        return False
    upper = rows[upper_index].bounds
    lower = rows[lower_index].bounds
    corridor_left = min(upper[0], lower[0])
    corridor_right = max(upper[2], lower[2])
    for row in rows[upper_index + 1 : lower_index]:
        bounds = row.bounds
        overlap = _axis_overlap(corridor_left, corridor_right, bounds[0], bounds[2])
        if (
            overlap / max(1, min(corridor_right - corridor_left, _width(bounds)))
            >= 0.25
        ):
            return True
    return False


def _regular_label_geometry_runs(
    rows: Sequence[_TextRow],
) -> tuple[tuple[int, ...], ...]:
    """Return regular 3+ row stacks without interpreting their punctuation."""

    runs: list[tuple[int, ...]] = []
    for start in range(len(rows)):
        run = [start]
        for index in range(start + 1, len(rows)):
            previous = rows[run[-1]].bounds
            current = rows[index].bounds
            line_height = max(_height(previous), _height(current))
            if _vertical_gap(previous, current) > line_height * 1.1:
                break
            height_ratio = min(_height(previous), _height(current)) / max(
                _height(previous), _height(current)
            )
            left_aligned = abs(previous[0] - current[0]) <= line_height * 1.25
            center_aligned = (
                abs(_center_x(previous) - _center_x(current)) <= line_height * 1.25
            )
            if height_ratio < 0.72 or not (left_aligned or center_aligned):
                break
            run.append(index)
        if len(run) < 3:
            continue
        widths = tuple(_width(rows[index].bounds) for index in run)
        visual_spans = tuple(
            _width(rows[index].bounds) / max(1, _height(rows[index].bounds))
            for index in run
        )
        short_labels = all(span <= _MENU_SHORT_MAX_VISUAL_SPAN for span in visual_spans)
        regular_widths = max(widths) / max(1, min(widths)) <= 1.55
        compact_regular_labels = regular_widths and all(
            span <= _MENU_REGULAR_MAX_VISUAL_SPAN for span in visual_spans
        )
        if short_labels or compact_regular_labels:
            candidate = tuple(run)
            if candidate not in runs:
                runs.append(candidate)
    return tuple(runs)


def _menu_like_rows(rows: Sequence[_TextRow]) -> set[int]:
    """Conservatively isolate regular stacks of short UI labels."""

    menu_rows: set[int] = set()
    for run in _regular_label_geometry_runs(rows):
        texts = tuple(rows[index].text.strip() for index in run)
        if any(
            _has_sentence_ending(text) or _has_continuation_ending(text)
            for text in texts
        ):
            continue
        menu_rows.update(run)
    return menu_rows


def _horizontal_geometry_edge(
    rows: Sequence[_TextRow],
    upper_index: int,
    lower_index: int,
    language: str,
    *,
    allow_intervening: bool = False,
) -> bool:
    """Return whether an arbiter may join two rows across rule-only evidence gates."""

    geometry = _horizontal_pair_geometry(rows[upper_index], rows[lower_index], language)
    return geometry is not None and (
        allow_intervening or not _has_intervening_row(upper_index, lower_index, rows)
    )


def _coherent_horizontal_runs(
    rows: Sequence[_TextRow],
    language: str,
) -> tuple[tuple[int, ...], ...]:
    runs: list[tuple[int, ...]] = []
    start = 0
    for upper_index in range(max(0, len(rows) - 1)):
        if _horizontal_geometry_edge(rows, upper_index, upper_index + 1, language):
            continue
        if upper_index + 1 - start >= 2:
            runs.append(tuple(range(start, upper_index + 1)))
        start = upper_index + 1
    if len(rows) - start >= 2:
        runs.append(tuple(range(start, len(rows))))
    return tuple(runs)
