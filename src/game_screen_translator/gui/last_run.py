from __future__ import annotations

from datetime import datetime

from game_screen_translator.capture_region import RegionRatio, region_to_pixels
from game_screen_translator.live.snapshot import (
    LastRunSnapshot,
    SnapshotCaptureGeometry,
    SnapshotEntry,
)


def snapshot_status(snapshot: LastRunSnapshot | None, *, has_profile: bool) -> str:
    if not has_profile:
        return "请先选择一个 Profile"
    if snapshot is None:
        return "尚无上次正常且有效运行结果"
    created_at = snapshot.created_at
    try:
        local_time = datetime.fromisoformat(created_at).astimezone()
        display_time = local_time.strftime("%Y-%m-%d %H:%M:%S")
    except (OverflowError, OSError, ValueError):
        display_time = created_at
    return f"上次运行：{display_time}"


def snapshot_entries(snapshot: LastRunSnapshot | None) -> list[dict[str, object]]:
    if snapshot is None:
        return []
    return [_result(entry, *entry.bounds) for entry in snapshot.entries]


def _result(
    entry: SnapshotEntry, left: float, top: float, right: float, bottom: float,
) -> dict[str, object]:
    return {
        "trackId": entry.track_id,
        "revision": entry.revision,
        "sourceText": entry.source_text,
        "translatedText": entry.translated_text,
        "confidence": entry.confidence,
        "left": left,
        "top": top,
        "right": right,
        "bottom": bottom,
    }


def estimate_legacy_overlay_geometry(
    frame_size: tuple[int, int] | None,
    saved_screen_size: tuple[int, int],
    saved_region_ratio: RegionRatio,
) -> tuple[SnapshotCaptureGeometry | None, str]:
    if frame_size is None:
        return None, "旧记录缺少画布尺寸，无法确定覆盖位置。"
    if min(saved_screen_size) > 0:
        if frame_size == saved_screen_size:
            width, height = saved_screen_size
            return (
                SnapshotCaptureGeometry(saved_screen_size, (0, 0, width, height)),
                "旧记录按当前显示器尺寸推算。",
            )
        region = region_to_pixels(saved_region_ratio, saved_screen_size)
        geometry = SnapshotCaptureGeometry(saved_screen_size, region)
        if frame_size == geometry.canvas_size:
            return geometry, "旧记录的位置按当前已保存的捕获范围推算。"
    return None, "旧记录缺少捕获位置信息，无法确定在屏幕上的位置。"


def snapshot_screen_entries(
    snapshot: LastRunSnapshot | None,
    geometry: SnapshotCaptureGeometry | None,
) -> list[dict[str, object]]:
    if snapshot is None or geometry is None:
        return []
    origin_x, origin_y, capture_right, capture_bottom = geometry.region
    screen_width, screen_height = geometry.screen_size
    results = []
    for entry in snapshot.entries:
        left, top, right, bottom = entry.bounds
        right = min(origin_x + right, capture_right)
        bottom = min(origin_y + bottom, capture_bottom)
        left += origin_x
        top += origin_y
        if left < right and top < bottom:
            results.append(_result(
                entry,
                left / screen_width, top / screen_height,
                right / screen_width, bottom / screen_height,
            ))
    return results


def snapshot_cache_hits(snapshot: LastRunSnapshot | None) -> list[dict[str, object]]:
    if snapshot is None:
        return []
    return [
        {"sourceText": item.source_text, "hits": item.hits}
        for item in snapshot.cache_hits
    ]


def peak_text(seconds: float | None) -> str:
    if seconds is None:
        return "未产生"
    if seconds < 1:
        return f"{round(seconds * 1000)} ms"
    return f"{seconds:.2f} s"


def canvas_size(snapshot: LastRunSnapshot | None) -> tuple[int, int]:
    return (snapshot.canvas_size or (0, 0)) if snapshot else (0, 0)
