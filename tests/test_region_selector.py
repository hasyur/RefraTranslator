import pytest

from game_screen_translator.gui.region_selector import scale_selection_region


def test_scale_selection_region_handles_150_percent_dpi() -> None:
    assert scale_selection_region(
        (100, 200, 800, 300),
        (2560, 1440),
        (3840, 2160),
    ) == (150, 300, 1200, 450)


def test_scale_selection_region_clamps_to_monitor_edge() -> None:
    assert scale_selection_region(
        (1800, 900, 300, 300),
        (1920, 1080),
        (1920, 1080),
    ) == (1800, 900, 120, 180)


@pytest.mark.parametrize(
    ("selection", "logical", "capture"),
    [
        ((0, 0, 0, 20), (1920, 1080), (1920, 1080)),
        ((2000, 0, 20, 20), (1920, 1080), (1920, 1080)),
        ((0, 0, 20, 20), (0, 1080), (1920, 1080)),
    ],
)
def test_scale_selection_region_rejects_invalid_geometry(
    selection,
    logical,
    capture,
) -> None:
    with pytest.raises(ValueError):
        scale_selection_region(selection, logical, capture)
