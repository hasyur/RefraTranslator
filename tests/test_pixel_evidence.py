import numpy as np
import pytest

from game_screen_translator.ocr.pixel_evidence import confidently_blank_after_change


def _frames_with_previous_text() -> tuple[np.ndarray, np.ndarray]:
    previous = np.full((120, 160, 3), 120, dtype=np.uint8)
    current = previous.copy()
    for x in (50, 58, 66, 74):
        previous[35:45, x : x + 2] = 20
    return previous, current


def test_confidently_blank_requires_previous_contrast_and_bright_flat_output() -> None:
    previous, current = _frames_with_previous_text()

    assert confidently_blank_after_change(previous, current, (50, 35, 76, 45))


def test_confidently_blank_rejects_retained_thin_equal_luminance_color_strokes() -> None:
    previous, current = _frames_with_previous_text()
    # This green is close to the gray background in luminance, but remains a
    # strong RGB contrast and only occupies a few percent of the padded patch.
    for x in (50, 58, 66, 74):
        current[35:45, x : x + 2] = (0, 170, 0)

    assert not confidently_blank_after_change(previous, current, (50, 35, 76, 45))


@pytest.mark.parametrize("background", [89, 90])
def test_confidently_blank_rejects_old_strokes_with_small_residual_contrast(
    background: int,
) -> None:
    previous = np.full((120, 160, 3), 47, dtype=np.uint8)
    current = np.full_like(previous, background)
    for x in (50, 58, 66, 74):
        previous[35:45, x : x + 2] = 100
        current[35:45, x : x + 2] = 100

    assert not confidently_blank_after_change(previous, current, (50, 35, 76, 45))


@pytest.mark.parametrize(
    "current",
    [
        np.full((119, 160, 3), 120, dtype=np.uint8),
        np.full((120, 160, 3), 20, dtype=np.uint8),
        np.full((120, 160, 3), 120, dtype=np.float32),
    ],
)
def test_confidently_blank_rejects_unreliable_or_dark_capture(
    current: np.ndarray,
) -> None:
    previous, _ = _frames_with_previous_text()

    assert not confidently_blank_after_change(previous, current, (50, 35, 76, 45))


def test_confidently_blank_rejects_a_hard_edge_in_the_neighborhood() -> None:
    previous, current = _frames_with_previous_text()
    current[:, 76:] = 180

    assert not confidently_blank_after_change(previous, current, (50, 35, 76, 45))
