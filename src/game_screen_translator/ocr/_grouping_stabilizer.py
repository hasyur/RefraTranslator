from __future__ import annotations

from collections.abc import Sequence

from game_screen_translator.ocr._grouping_models import TranslationGroup


class TranslationGroupStabilizer:
    """Confirm topology changes while refreshing text inside stable memberships."""

    def __init__(self, confirmations: int = 2) -> None:
        if confirmations < 1:
            raise ValueError("分组确认次数必须至少为 1")
        self.confirmations = confirmations
        self._confirmed: tuple[TranslationGroup, ...] | None = None
        self._candidate_key: tuple | None = None
        self._candidate_count = 0

    @property
    def has_pending(self) -> bool:
        return self._candidate_key is not None

    @property
    def confirmed(self) -> tuple[TranslationGroup, ...]:
        return () if self._confirmed is None else self._confirmed

    def reset(self) -> None:
        self._confirmed = None
        self._candidate_key = None
        self._candidate_count = 0

    def accept(
        self, groups: Sequence[TranslationGroup]
    ) -> tuple[TranslationGroup, ...]:
        """Accept an externally arbitrated topology without another scan delay."""

        current = tuple(groups)
        self._confirmed = current
        self._candidate_key = None
        self._candidate_count = 0
        return current

    def update(
        self,
        groups: Sequence[TranslationGroup],
    ) -> tuple[TranslationGroup, ...]:
        current = tuple(groups)
        current_key = _topology_key(current)
        if self._confirmed is None:
            self._confirmed = current
            return current

        confirmed_key = _topology_key(self._confirmed)
        if current_key == confirmed_key:
            self._confirmed = current
            self._candidate_key = None
            self._candidate_count = 0
            return current

        if self.confirmations == 1:
            self._confirmed = current
            self._candidate_key = None
            self._candidate_count = 0
            return current

        if self._candidate_key == current_key:
            self._candidate_count += 1
        else:
            self._candidate_key = current_key
            self._candidate_count = 1

        if self._candidate_count >= self.confirmations:
            self._confirmed = current
            self._candidate_key = None
            self._candidate_count = 0
            return current

        # Keep the confirmed topology for one more observation, but never
        # resurrect members that are absent from the current atomic-line
        # snapshot.  A continuously scrolling page changes membership every
        # scan; mutating ``_confirmed`` here used to keep those departed lines
        # alive indefinitely and prevented the ordinary disappearance path
        # from ever running.
        return _refresh_confirmed_groups(self._confirmed, current)


def _refresh_confirmed_groups(
    confirmed: Sequence[TranslationGroup],
    current: Sequence[TranslationGroup],
) -> tuple[TranslationGroup, ...]:
    current_members = {
        member.track_id: member for group in current for member in group.members
    }
    refreshed: list[TranslationGroup] = []
    for group in confirmed:
        if any(member.track_id not in current_members for member in group.members):
            continue
        members = tuple(current_members[member.track_id] for member in group.members)
        refreshed.append(
            TranslationGroup(
                members,
                group.orientation,
                group.row_breaks,
                min(member.confidence for member in members),
            )
        )
    return tuple(
        sorted(refreshed, key=lambda group: (group.bounds[1], group.bounds[0]))
    )


def _topology_key(groups: Sequence[TranslationGroup]) -> tuple:
    return tuple(
        sorted(
            (
                group.orientation,
                group.member_ids,
                group.row_breaks,
            )
            for group in groups
        )
    )
