from __future__ import annotations

import numpy as np


Bounds = tuple[int, int, int, int]


def confidently_blank_after_change(
    previous_frame: np.ndarray,
    current_frame: np.ndarray,
    bounds: Bounds,
) -> bool:
    """Return whether visible RGB text became a bright, locally flat patch.

    This is deliberately a narrow positive-evidence check for large scene
    changes. Any uncertain input, clipped neighborhood, dark output, retained
    color variation, or hard edge rejects the blank interpretation.
    """
    if (
        not isinstance(previous_frame, np.ndarray)
        or not isinstance(current_frame, np.ndarray)
        or previous_frame.dtype != np.uint8
        or current_frame.dtype != np.uint8
        or previous_frame.shape != current_frame.shape
        or previous_frame.ndim != 3
        or previous_frame.shape[2] not in (3, 4)
    ):
        return False

    frame_height, frame_width = previous_frame.shape[:2]
    if frame_width < 1 or frame_height < 1:
        return False
    left, top, right, bottom = bounds
    if not (
        0 <= left < right <= frame_width
        and 0 <= top < bottom <= frame_height
    ):
        return False

    box_width = right - left
    box_height = bottom - top
    margin = max(4, min(24, int(round(box_height * 0.6))))
    patch_left = left - margin
    patch_top = top - margin
    patch_right = right + margin
    patch_bottom = bottom + margin
    if (
        patch_left < 0
        or patch_top < 0
        or patch_right > frame_width
        or patch_bottom > frame_height
    ):
        return False

    previous = previous_frame[
        patch_top:patch_bottom, patch_left:patch_right, :3
    ].astype(np.float32)
    current = current_frame[
        patch_top:patch_bottom, patch_left:patch_right, :3
    ].astype(np.float32)
    inner_left = margin
    inner_top = margin
    inner_right = margin + box_width
    inner_bottom = margin + box_height
    previous_line = previous[inner_top:inner_bottom, inner_left:inner_right]
    current_line = current[inner_top:inner_bottom, inner_left:inner_right]

    previous_ring = np.concatenate(
        (
            previous[:inner_top].reshape(-1, 3),
            previous[inner_bottom:].reshape(-1, 3),
            previous[inner_top:inner_bottom, :inner_left].reshape(-1, 3),
            previous[inner_top:inner_bottom, inner_right:].reshape(-1, 3),
        ),
        axis=0,
    )
    if previous_line.size == 0 or previous_ring.size == 0:
        return False

    local_background = np.median(previous_ring, axis=0)
    contrast = np.max(np.abs(previous_line - local_background), axis=2)
    contrast_pixels = contrast >= 24.0
    minimum_contrast_pixels = max(8, int(np.ceil(contrast.size * 0.02)))
    if (
        int(np.count_nonzero(contrast_pixels)) < minimum_contrast_pixels
        or float(np.percentile(contrast, 98)) < 32.0
    ):
        return False

    current_ring = np.concatenate(
        (
            current[:inner_top].reshape(-1, 3),
            current[inner_bottom:].reshape(-1, 3),
            current[inner_top:inner_bottom, :inner_left].reshape(-1, 3),
            current[inner_top:inner_bottom, inner_right:].reshape(-1, 3),
        ),
        axis=0,
    )
    current_background = np.median(current_ring, axis=0)
    remaining_contrast = np.max(
        np.abs(current_line - current_background),
        axis=2,
    )
    remaining_text_pixels = int(
        np.count_nonzero(contrast_pixels & (remaining_contrast > 4.0))
    )
    if remaining_text_pixels >= max(
        4,
        int(np.ceil(np.count_nonzero(contrast_pixels) * 0.1)),
    ):
        return False

    current_luminance = (
        current[:, :, 0] * 0.299
        + current[:, :, 1] * 0.587
        + current[:, :, 2] * 0.114
    )
    if float(np.percentile(current_luminance, 10)) < 32.0:
        return False

    channel_spreads = np.max(current, axis=(0, 1)) - np.min(
        current,
        axis=(0, 1),
    )
    return bool(
        float(np.max(channel_spreads)) <= 12.0
    )
