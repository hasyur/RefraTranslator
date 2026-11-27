import pytest

from game_screen_translator.ocr._grouping_ambiguity import _merge_overlapping_triggers
from game_screen_translator.ocr._grouping_horizontal_edges import (
    _horizontal_geometry_edge,
    _mutual_best_edges,
    _rank_candidates,
)
from game_screen_translator.ocr._grouping_horizontal_pairs import (
    _horizontal_pair_evaluation,
    _horizontal_pair_geometry,
)
from game_screen_translator.ocr._grouping_rows import _TextRow
from game_screen_translator.ocr.grouping import Bounds, TranslationGroupMember


def _row(track_id: str, text: str, bounds: Bounds) -> _TextRow:
    return _TextRow((TranslationGroupMember(track_id, text, 0.99, bounds),))


@pytest.mark.parametrize(
    ("height", "left", "tail", "allowed"),
    [
        (12, 10, "終わり。】", True),
        (11, 10, "終わり。】", False),
        (12, 11, "終わり。】", False),
        (12, 10, "終わり", False),
    ],
)
def test_short_completed_tail_geometry_boundaries(
    height: int,
    left: int,
    tail: str,
    allowed: bool,
) -> None:
    upper = _row("upper", "これは折り返した長い行", (0, 0, 200, 20))
    lower = _row("lower", tail, (left, 23, left + 90, 23 + height))

    assert (_horizontal_pair_geometry(upper, lower, "ja") is not None) is allowed


@pytest.mark.parametrize(("gap", "allowed"), [(17, True), (18, False)])
def test_horizontal_geometry_maximum_gap(gap: int, allowed: bool) -> None:
    upper = _row("upper", "Long prose starts here,", (0, 0, 200, 20))
    lower = _row("lower", "and finishes here!", (0, 20 + gap, 100, 40 + gap))

    assert (_horizontal_pair_geometry(upper, lower, "en") is not None) is allowed


def test_compact_labels_pass_geometry_but_receive_no_rule_score() -> None:
    upper = _row("upper", "Select language", (0, 0, 110, 10))
    lower = _row("lower", "Restore defaults", (0, 15, 110, 25))

    assert _horizontal_geometry_edge((upper, lower), 0, 1, "en")
    assert _horizontal_pair_evaluation(upper, lower, "en") is None


def test_rule_score_for_aligned_continuation_with_completed_tail() -> None:
    upper = _row("upper", "Long prose starts here,", (0, 0, 200, 20))
    lower = _row("lower", "and finishes here!", (0, 20, 100, 40))

    assert _horizontal_pair_evaluation(upper, lower, "en") == pytest.approx(0.985)


def test_candidate_margin_can_allow_an_intervening_row() -> None:
    upper = _row("upper", "Long prose starts here,", (0, 0, 200, 20))
    middle = _row("middle", "Label", (20, 14, 80, 24))
    lower = _row("lower", "and finishes here!", (0, 24, 100, 44))
    rows = (upper, middle, lower)

    assert not _horizontal_geometry_edge(rows, 0, 2, "en")
    assert _horizontal_geometry_edge(rows, 0, 2, "en", allow_intervening=True)


@pytest.mark.parametrize("competing_predecessor", [False, True])
@pytest.mark.parametrize("runner_up_score", [0.69, 0.691])
def test_mutual_edges_require_a_clear_margin_in_both_directions(
    competing_predecessor: bool,
    runner_up_score: float,
) -> None:
    rival = (1, 2) if competing_predecessor else (0, 1)
    outgoing, incoming = _rank_candidates([(0, 2, 0.75), (*rival, runner_up_score)])
    ambiguities: list[tuple[int, ...]] = []

    edges = _mutual_best_edges(outgoing, incoming, ambiguities)

    if runner_up_score == 0.69:
        assert edges == {0: 2}
        assert ambiguities == []
    else:
        assert edges == {}
        assert ambiguities == [(0, 1, 2)]


def test_candidate_ranking_preserves_index_order_for_tied_scores() -> None:
    outgoing, incoming = _rank_candidates([(0, 1, 0.8), (0, 2, 0.8), (1, 2, 0.8)])

    assert outgoing[0] == [(0.8, 2), (0.8, 1)]
    assert incoming[2] == [(0.8, 1), (0.8, 0)]


def test_overlapping_triggers_expand_to_uninterrupted_rule_chains() -> None:
    edges = {0: 1, 1: 2, 3: 4, 4: 5}

    blocks = _merge_overlapping_triggers(
        [
            ({2, 3, 6}, "partial_chain"),
            ({5, 7, 8}, "candidate_margin"),
            ({9, 10, 11}, "menu_sentence_conflict"),
        ],
        edges,
    )

    assert blocks == [
        (set(range(9)), {"partial_chain", "candidate_margin"}),
        ({9, 10, 11}, {"menu_sentence_conflict"}),
    ]
