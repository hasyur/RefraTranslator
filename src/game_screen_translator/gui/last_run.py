from __future__ import annotations

from datetime import datetime

from game_screen_translator.live.snapshot import LastRunSnapshot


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
    return [
        {
            "trackId": entry.track_id,
            "revision": entry.revision,
            "sourceText": entry.source_text,
            "translatedText": entry.translated_text,
            "confidence": entry.confidence,
            "left": entry.bounds[0],
            "top": entry.bounds[1],
            "right": entry.bounds[2],
            "bottom": entry.bounds[3],
        }
        for entry in snapshot.entries
    ]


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
