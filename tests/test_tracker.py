import pytest

from game_screen_translator.domain import TranslationResult
from game_screen_translator.live.tracker import StableTextTracker
from game_screen_translator.ocr.types import OcrText


def _ocr(text: str, bounds=(10, 20, 210, 60), source_track_ids=()) -> OcrText:
    left, top, right, bottom = bounds
    return OcrText(
        text,
        0.99,
        ((left, top), (right, top), (right, bottom), (left, bottom)),
        source_track_ids,
    )


def test_text_is_emitted_only_after_count_and_time_stability() -> None:
    tracker = StableTextTracker(
        "zone",
        stable_observations=2,
        stable_seconds=0.15,
        clear_after_seconds=0.9,
    )

    first = tracker.observe((_ocr("こんにちは"),), now=1.0)
    too_soon = tracker.observe((_ocr("こんにちは"),), now=1.10)
    stable = tracker.observe((_ocr("こんにちは"),), now=1.16)
    repeated = tracker.observe((_ocr("こんにちは"),), now=1.30)

    assert first.stable_sources == ()
    assert too_soon.stable_sources == ()
    assert len(stable.stable_sources) == 1
    assert stable.stable_sources[0].revision == 1
    assert repeated.stable_sources == ()


def test_layout_line_breaks_reach_the_translation_source() -> None:
    tracker = StableTextTracker(
        "zone",
        stable_observations=1,
        stable_seconds=0,
        clear_after_seconds=1,
    )

    update = tracker.observe((_ocr("この世界に\n希望はある"),), now=1.0)

    assert update.stable_sources[0].text == "この世界に\n希望はある"


def test_clear_drops_visible_state_without_reusing_track_ids() -> None:
    tracker = StableTextTracker("zone", stable_observations=1)
    old = tracker.observe((_ocr("古い"),), now=1.0).stable_sources[0]

    assert tracker.clear() == (old.track_id,)
    assert tracker.visible_tracks == ()
    assert not tracker.has_pending_revisions

    new = tracker.observe((_ocr("新しい"),), now=2.0).stable_sources[0]
    assert new.track_id != old.track_id


def test_changed_text_reuses_track_but_increments_revision() -> None:
    tracker = StableTextTracker(
        "zone",
        stable_observations=2,
        stable_seconds=0,
        clear_after_seconds=1,
    )
    tracker.observe((_ocr("古い"),), 1.0)
    old = tracker.observe((_ocr("古い"),), 1.1).stable_sources[0]

    changed = tracker.observe((_ocr("新しい"),), 1.2)
    stable = tracker.observe((_ocr("新しい"),), 1.3)

    assert changed.stable_sources == ()
    assert stable.stable_sources[0].track_id == old.track_id
    assert stable.stable_sources[0].revision == 2
    assert tracker.visible_tracks[0].translated_text is None


def test_single_changed_observation_hides_translation_until_source_recovers() -> None:
    tracker = StableTextTracker(
        "zone",
        stable_observations=1,
        stable_seconds=0,
        clear_after_seconds=1,
    )
    source = tracker.observe((_ocr("古い"),), 1.0).stable_sources[0]
    tracker.apply_translations((TranslationResult(source, "旧译文"),))

    noisy = tracker.observe((_ocr("古し"),), 1.1)
    track = tracker.visible_tracks[0]

    assert noisy.stable_sources == ()
    assert track.text == "古い"
    assert track.revision == 1
    assert track.translated_text == "旧译文"
    assert track.translation_suppressed
    assert track.display_translation is None
    assert tracker.has_pending_revisions

    restored = tracker.observe((_ocr("古い"),), 1.2)
    assert restored.stable_sources == ()
    assert not tracker.has_pending_revisions
    assert not tracker.visible_tracks[0].translation_suppressed
    assert tracker.visible_tracks[0].display_translation == "旧译文"


@pytest.mark.parametrize(
    ("original", "uncertain"),
    [
        ("Sold out. This season's clientele was not entirely blind to beauty.",
         "Sold out. This season's clientele was not entirely blind to beauty"),
        ("四・脚・奴。店の扉を閉める時間だ。", "四一脚一奴。店の扉を閉める時間だ。"),
        ("When I take a quick stroll during the off seasons,",
         "WhenItake a quick stroll during the off seasons,"),
        ("Hey, F.L.L., we're closing.", "Hey, F.L.L.,we're closing."),
    ],
)
def test_subtitle_tolerance_keeps_canonical_source_across_repeated_ocr_jitter(
    original, uncertain,
) -> None:
    tracker = StableTextTracker("zone", subtitle_recheck_percent=12)

    def subtitle(text):
        return _ocr(text, source_track_ids=("ocr-line",))

    source = tracker.observe((subtitle(original),), 1.0, continuous_matching=True).stable_sources[0]
    tracker.apply_translations((TranslationResult(source, "已有译文"),))

    for now in (2.0, 2.125, 2.875, 3.75):
        match = tracker.observe((subtitle(uncertain),), now, continuous_matching=True)
        (track,) = match.visible_tracks
        assert track.display_translation == "已有译文"
        assert track.source("zone") == source
        assert track.missing_since is None
        assert track.last_seen == now
        assert not track.translation_suppressed
        assert not tracker.has_pending_revisions
        assert match.stable_sources == ()

    restored = tracker.observe((subtitle(original),), 4.0, continuous_matching=True)
    assert not tracker.has_pending_revisions
    assert restored.stable_sources == ()
    assert restored.visible_tracks[0].display_translation == "已有译文"


def test_subtitle_tolerance_does_not_drift_from_accepted_text() -> None:
    tracker = StableTextTracker("zone", clear_after_seconds=0.25, subtitle_recheck_percent=12)

    def subtitle(text):
        return _ocr(text, source_track_ids=("ocr-line",))

    original = "abcdefghij"
    source = tracker.observe((subtitle(original),), 1.0, continuous_matching=True).stable_sources[0]
    tracker.apply_translations((TranslationResult(source, "已有译文"),))
    tracker.observe((subtitle("abcdeXghij"),), 2.0, continuous_matching=True)
    near_only_to_previous = tracker.observe((subtitle("abcdeXYhij"),), 2.75, continuous_matching=True)
    (track,) = near_only_to_previous.visible_tracks
    assert track.source("zone") == source
    assert track.missing_since == 2.75
    assert track.last_seen == 2.0
    assert track.display_translation == "已有译文"

    tracker.observe((subtitle("abcdeXZhij"),), 2.875, continuous_matching=True)
    assert tracker.visible_tracks[0].missing_since == 2.75
    assert tracker.has_pending_revisions
    assert tracker.expire_missing(3.0).removed_track_ids == (source.track_id,)


@pytest.mark.parametrize("missing_grace", [0.125, 1.0])
def test_tolerant_subtitle_still_expires_only_at_the_existing_missing_deadline(missing_grace) -> None:
    tracker = StableTextTracker("zone", clear_after_seconds=missing_grace, subtitle_recheck_percent=12)
    line_ids = ("ocr-line",)
    source = tracker.observe((_ocr("Please wait here.", source_track_ids=line_ids),), 1.0).stable_sources[0]
    tracker.apply_translations((TranslationResult(source, "已有译文"),))
    tracker.observe((_ocr("Please wait here", source_track_ids=line_ids),), 2.0, continuous_matching=True)
    missing = tracker.observe((), 2.125, continuous_matching=True).visible_tracks[0]
    assert missing.display_translation == "已有译文"

    deadline = 2.125 + missing_grace
    assert tracker.expire_missing(deadline - 0.01).visible_tracks[0].display_translation == "已有译文"
    assert tracker.expire_missing(deadline).removed_track_ids == (source.track_id,)


def test_tolerant_return_cancels_missing_grace_and_pending_revision() -> None:
    tracker = StableTextTracker("zone", clear_after_seconds=0.25, subtitle_recheck_percent=12)
    line_ids = ("ocr-line",)
    original = _ocr("The store closes at 15 hours today.", source_track_ids=line_ids)
    source = tracker.observe((original,), 1.0, continuous_matching=True).stable_sources[0]
    tracker.apply_translations((TranslationResult(source, "已有译文"),))

    changed = _ocr("The store closes at 16 hours today.", source_track_ids=line_ids)
    missing = tracker.observe((changed,), 2.0, continuous_matching=True)
    assert missing.visible_tracks[0].missing_since == 2.0
    assert tracker.has_pending_revisions

    recovered = _ocr("The store closes at 15 hours today", source_track_ids=line_ids)
    result = tracker.observe((recovered,), 2.125, continuous_matching=True)
    (track,) = tracker.expire_missing(2.25).visible_tracks
    assert result.stable_sources == ()
    assert track.missing_since is None
    assert track.source("zone") == source
    assert track.display_translation == "已有译文"
    assert not tracker.has_pending_revisions


def test_zero_missing_grace_removes_outside_tolerance_text_on_first_conflict() -> None:
    tracker = StableTextTracker("zone", clear_after_seconds=0, subtitle_recheck_percent=12)
    line_ids = ("ocr-line",)
    original = _ocr("The store closes at 15 hours today.", source_track_ids=line_ids)
    source = tracker.observe((original,), 1.0, continuous_matching=True).stable_sources[0]
    tracker.apply_translations((TranslationResult(source, "已有译文"),))

    changed = _ocr("The store closes at 16 hours today.", source_track_ids=line_ids)
    missing = tracker.observe((changed,), 2.0, continuous_matching=True)
    assert missing.removed_track_ids == (source.track_id,)
    assert missing.visible_tracks == ()
    assert not tracker.has_pending_revisions
    assert tracker.apply_translations((TranslationResult(source, "迟到译文"),)) == ()

    (replacement,) = tracker.observe((changed,), 2.125, continuous_matching=True).stable_sources
    assert replacement.track_id != source.track_id
    assert replacement.text == changed.text


@pytest.mark.parametrize(
    ("percent", "original", "observed", "matches"),
    [
        (0, "Long stable text.", "Long stable text", False),
        (10, "abcdefghij", "abcdeXghij", True),
        (9, "abcdefghij", "abcdeXghij", False),
        (12, "abcdefghijklmnopqrstuvwxy", "abcdefghijklmnopqrstuvXYZ", True),
        (50, "abcdefghij", "abcdeVWXYZ", True),
        (50, "The reserve remaining is 15 units.", "The reserve remaining is 1.5 units.", False),
        (50, "The reserve remaining is +15 units.", "The reserve remaining is -15 units.", False),
        (50, "The reserve remaining is １５ units.", "The reserve remaining is １６ units.", False),
        (50, "The reserve remaining is 1,000 units.", "The reserve remaining is 1000 units.", False),
        (50, "The temperature tolerance is ±5 degrees.", "The temperature tolerance is 5 degrees.", False),
        (50, "The temperature tolerance is ±5 degrees.", "The temperature tolerance is ∓5 degrees.", False),
        (50, "درجة الحرارة ١٫٢٥ اليوم.", "درجة الحرارة ١٬٢٥ اليوم.", False),
        (50, "Attack", "Defend", False),
    ],
)
def test_subtitle_tolerance_respects_inclusive_threshold_and_numbers(percent, original, observed, matches) -> None:
    tracker = StableTextTracker("zone", subtitle_recheck_percent=percent)
    line_ids = ("ocr-line",)
    source = tracker.observe((_ocr(original, source_track_ids=line_ids),), 1.0).stable_sources[0]
    tracker.apply_translations((TranslationResult(source, "已有译文"),))

    pending = tracker.observe((_ocr(observed, source_track_ids=line_ids),), 2.0, continuous_matching=True)
    (track,) = pending.visible_tracks
    assert track.display_translation == "已有译文"
    assert track.missing_since == (None if matches else 2.0)
    assert track.last_seen == (2.0 if matches else 1.0)
    assert tracker.has_pending_revisions is not matches
    tracker.apply_translations((TranslationResult(source, "迟到译文"),))
    assert tracker.visible_tracks[0].display_translation == ("迟到译文" if matches else "已有译文")

    confirmed = tracker.observe((_ocr(observed, source_track_ids=line_ids),), 2.1, continuous_matching=True)
    if matches:
        assert confirmed.stable_sources == ()
        assert confirmed.visible_tracks[0].source("zone") == source
        return
    assert confirmed.visible_tracks[0].display_translation is None
    (new,) = confirmed.stable_sources
    assert confirmed.replaced_track_ids == (source.track_id,)
    assert new.revision == source.revision + 1
    assert new.text == observed


@pytest.mark.parametrize(
    ("members", "bounds"),
    [((), (10, 20, 210, 60)), (("ocr-other",), (10, 20, 210, 60)),
     (("ocr-line",), (600, 220, 800, 260))],
)
def test_subtitle_tolerance_requires_same_source_group_and_bounds(members, bounds) -> None:
    tracker = StableTextTracker("zone", subtitle_recheck_percent=50)
    initial_members = ("ocr-line",) if members else ()
    source = tracker.observe(
        (_ocr("Please wait here.", source_track_ids=initial_members),), 1.0
    ).stable_sources[0]
    tracker.apply_translations((TranslationResult(source, "已有译文"),))

    update = tracker.observe((_ocr("Please wait here", bounds, members),), 2.0, continuous_matching=True)
    assert update.visible_tracks[0].missing_since == 2.0


def test_subtitle_recheck_can_be_disabled_for_single_frame_processing() -> None:
    tracker = StableTextTracker("zone", subtitle_recheck_percent=12)
    line_ids = ("ocr-line",)
    source = tracker.observe((_ocr("Please wait here.", source_track_ids=line_ids),), 1.0).stable_sources[0]
    tracker.apply_translations((TranslationResult(source, "已有译文"),))

    pending = tracker.observe((_ocr("Please wait here", source_track_ids=line_ids),), 2.0, continuous_matching=False)
    assert pending.visible_tracks[0].display_translation is None


def test_confirmed_change_does_not_paint_old_translation_while_waiting() -> None:
    tracker = StableTextTracker(
        "zone",
        stable_observations=1,
        stable_seconds=0,
        clear_after_seconds=1,
    )
    old = tracker.observe((_ocr("古い"),), 1.0).stable_sources[0]
    tracker.apply_translations((TranslationResult(old, "旧译文"),))

    first = tracker.observe((_ocr("新しい"),), 1.1)
    confirmed = tracker.observe((_ocr("新しい"),), 1.2)
    new = confirmed.stable_sources[0]
    waiting = tracker.visible_tracks[0]

    assert first.stable_sources == ()
    assert new.track_id == old.track_id
    assert new.revision == 2
    assert waiting.text == "新しい"
    assert waiting.translated_text is None
    assert waiting.retained_translation is None
    assert waiting.display_translation is None

    tracker.apply_translations((TranslationResult(old, "过期译文"),))
    assert tracker.visible_tracks[0].display_translation is None

    tracker.apply_translations((TranslationResult(new, "新译文"),))
    replaced = tracker.visible_tracks[0]
    assert replaced.translated_text == "新译文"
    assert replaced.retained_translation is None
    assert replaced.display_translation == "新译文"


def test_same_text_coordinate_move_preserves_translation_without_revision() -> None:
    tracker = StableTextTracker(
        "zone",
        stable_observations=1,
        stable_seconds=0,
    )
    source = tracker.observe(
        (_ocr("背景が動いても字幕は同じ。", (10, 20, 310, 60)),),
        1.0,
    ).stable_sources[0]
    tracker.apply_translations((TranslationResult(source, "背景在动，但字幕相同。"),))

    update = tracker.observe(
        (_ocr("背景が動いても字幕は同じ。", (16, 24, 316, 64)),),
        1.1,
    )
    moved = update.visible_tracks[0]

    assert update.stable_sources == ()
    assert moved.track_id == source.track_id
    assert moved.revision == source.revision
    assert moved.bounds == (16, 24, 316, 64)
    assert not moved.translation_suppressed
    assert moved.display_translation == "背景在动，但字幕相同。"


def test_missing_ocr_keeps_translation_during_clear_grace_period() -> None:
    tracker = StableTextTracker(
        "zone",
        stable_observations=1,
        stable_seconds=0,
        clear_after_seconds=0.9,
    )
    source = tracker.observe((_ocr("残る"),), 1.0).stable_sources[0]
    tracker.apply_translations((TranslationResult(source, "保留译文"),))

    tracker.observe((), 1.2)
    assert tracker.visible_tracks[0].display_translation == "保留译文"
    assert tracker.expire_missing(2.0).removed_track_ids == ()
    assert tracker.visible_tracks[0].display_translation == "保留译文"

    removed = tracker.expire_missing(2.11)
    assert len(removed.removed_track_ids) == 1
    assert tracker.visible_tracks == ()


def test_first_empty_scan_starts_full_grace_and_repeated_empty_does_not_reset() -> None:
    tracker = StableTextTracker(
        "zone",
        stable_observations=1,
        stable_seconds=0,
        clear_after_seconds=0.9,
    )
    source = tracker.observe((_ocr("久未刷新的字幕"),), 1.0).stable_sources[0]
    tracker.apply_translations((TranslationResult(source, "仍应保留"),))

    first_missing = tracker.observe((), 10.0)
    assert first_missing.visible_tracks[0].missing_since == 10.0
    assert first_missing.visible_tracks[0].display_translation == "仍应保留"

    repeated_missing = tracker.observe((), 10.5)
    assert repeated_missing.visible_tracks[0].missing_since == 10.0
    assert tracker.expire_missing(10.89).removed_track_ids == ()

    expired = tracker.expire_missing(10.9)
    assert expired.removed_track_ids == (source.track_id,)
    assert tracker.visible_tracks == ()

def test_missing_track_rejects_late_translation_result() -> None:
    tracker = StableTextTracker(
        "zone",
        stable_observations=1,
        stable_seconds=0,
        clear_after_seconds=1.0,
    )
    source = tracker.observe((_ocr("もう画面にない。"),), 1.0).stable_sources[0]

    tracker.observe((), 1.1)
    tracker.apply_translations((TranslationResult(source, "已经离开画面。"),))

    assert tracker.visible_tracks[0].missing_since == 1.1
    assert tracker.visible_tracks[0].display_translation is None


def test_old_translation_cannot_overwrite_new_revision() -> None:
    tracker = StableTextTracker(
        "zone",
        stable_observations=1,
        stable_seconds=0,
        clear_after_seconds=1,
    )
    old = tracker.observe((_ocr("古い"),), 1.0).stable_sources[0]
    new = tracker.observe((_ocr("新しい"),), 1.1).stable_sources[0]

    tracker.apply_translations((TranslationResult(old, "旧的"),))
    assert tracker.visible_tracks[0].translated_text is None

    tracker.apply_translations((TranslationResult(new, "新的"),))
    assert tracker.visible_tracks[0].translated_text == "新的"


def test_track_clears_only_after_an_empty_ocr_observation() -> None:
    tracker = StableTextTracker(
        "zone",
        stable_observations=1,
        stable_seconds=0,
        clear_after_seconds=0.9,
    )
    tracker.observe((_ocr("残る"),), 1.0)

    assert len(tracker.visible_tracks) == 1
    update = tracker.expire(2.0)
    assert update.removed_track_ids == ()
    assert tracker.visible_tracks[0].missing_since == 2.0
    assert tracker.expire_missing(2.89).removed_track_ids == ()

    expired = tracker.expire_missing(2.91)
    assert len(expired.removed_track_ids) == 1
    assert tracker.visible_tracks == ()


def test_timer_expires_only_tracks_already_missing_from_an_ocr_scan() -> None:
    tracker = StableTextTracker(
        "zone",
        stable_observations=1,
        stable_seconds=0,
        clear_after_seconds=0.9,
    )
    tracker.observe((_ocr("残る"),), 1.0)

    still_visible = tracker.expire_missing(10.0)
    tracker.observe((_ocr("残る"),), 10.0)
    tracker.observe((), 10.1)
    waiting = tracker.expire_missing(10.5)
    removed = tracker.expire_missing(11.01)

    assert still_visible.removed_track_ids == ()
    assert waiting.removed_track_ids == ()
    assert len(removed.removed_track_ids) == 1
    assert tracker.visible_tracks == ()


def test_far_boxes_do_not_share_a_track() -> None:
    tracker = StableTextTracker(
        "zone",
        stable_observations=1,
        stable_seconds=0,
        clear_after_seconds=2,
    )
    tracker.observe((_ocr("同じ", (0, 0, 100, 40)),), 1.0)
    tracker.observe((_ocr("同じ", (800, 500, 900, 540)),), 1.1)

    assert len(tracker.visible_tracks) == 2


def test_partial_observation_replaces_only_scanned_tracks() -> None:
    tracker = StableTextTracker("zone", clear_after_seconds=1.0)
    tracker.observe(
        (
            _ocr("待って。", (10, 10, 180, 40)),
            _ocr("先へ進め。", (10, 80, 220, 110)),
        ),
        1.0,
    )
    before = {track.text: track for track in tracker.visible_tracks}

    update = tracker.observe_partial(
        (_ocr("止まれ。", (10, 10, 180, 40)),),
        2.0,
        replace_track_ids=(before["待って。"].track_id,),
    )

    after = {track.text: track for track in update.visible_tracks}
    assert set(after) == {"止まれ。", "先へ進め。"}
    assert after["止まれ。"].track_id == before["待って。"].track_id
    assert after["止まれ。"].revision == 2
    assert after["先へ進め。"].last_seen == before["先へ進め。"].last_seen


def test_partial_empty_observation_marks_only_scanned_track_missing() -> None:
    tracker = StableTextTracker("zone", clear_after_seconds=1.0)
    tracker.observe(
        (
            _ocr("消える。", (10, 10, 180, 40)),
            _ocr("残る。", (10, 80, 180, 110)),
        ),
        1.0,
    )
    before = {track.text: track for track in tracker.visible_tracks}

    update = tracker.observe_partial(
        (),
        1.2,
        replace_track_ids=(before["消える。"].track_id,),
    )

    after = {track.text: track for track in update.visible_tracks}
    assert after["消える。"].missing_since == 1.2
    assert after["残る。"].missing_since is None


def test_confirmed_layout_split_does_not_reuse_full_group_translation() -> None:
    tracker = StableTextTracker(
        "zone",
        stable_observations=1,
        stable_seconds=0,
        clear_after_seconds=0.9,
    )
    merged = OcrText(
        "長い一行\n短い二行目。",
        0.99,
        ((10, 20), (310, 20), (310, 100), (10, 100)),
        ("ocr-a", "ocr-b"),
    )
    source = tracker.observe((merged,), 1.0).stable_sources[0]
    tracker.apply_translations((TranslationResult(source, "旧合并译文"),))

    split = tracker.observe(
        (
            OcrText(
                "长い一行",
                0.99,
                ((10, 20), (310, 20), (310, 55), (10, 55)),
                ("ocr-a",),
            ),
            OcrText(
                "短い二行目。",
                0.99,
                ((10, 65), (220, 65), (220, 100), (10, 100)),
                ("ocr-b",),
            ),
        ),
        1.1,
    )

    assert source.track_id in split.removed_track_ids
    assert len(split.visible_tracks) == 2
    assert all(track.display_translation is None for track in split.visible_tracks)


def test_same_layout_membership_reuses_track_across_coordinate_jitter() -> None:
    tracker = StableTextTracker("zone", stable_observations=1, stable_seconds=0)
    first = OcrText(
        "同じ字幕。",
        0.99,
        ((10, 20), (210, 20), (210, 60), (10, 60)),
        ("ocr-a",),
    )
    source = tracker.observe((first,), 1.0).stable_sources[0]
    jittered = OcrText(
        "同じ字幕。",
        0.99,
        ((14, 23), (214, 23), (214, 63), (14, 63)),
        ("ocr-a",),
    )

    tracker.observe((jittered,), 1.1)

    assert tracker.visible_tracks[0].track_id == source.track_id
    assert tracker.visible_tracks[0].bounds == (14, 23, 214, 63)
