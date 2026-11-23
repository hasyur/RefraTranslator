from __future__ import annotations

import asyncio
import re
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from game_screen_translator.config import AppConfig, TranslationConfig
from game_screen_translator.domain import (
    ContextPair,
    RevisionRegistry,
    SourceText,
    TranslationBatch,
)
from game_screen_translator.profiles import (
    create_game_profile,
    load_game_profile,
    save_profile_custom_prompt,
)
from game_screen_translator.translation.cache import CacheEnvironment
from game_screen_translator.translation.cached import CachedTranslationService
from game_screen_translator.translation.hy_mt import PROMPT_VERSION, HyMtPromptBuilder
from game_screen_translator.translation.service import TranslationService


class RecordingTransport:
    def __init__(self) -> None:
        self.prompts: list[str] = []

    async def complete(self, prompt: str) -> str:
        self.prompts.append(prompt)
        wire_ids = re.findall(r'<sn id="([^"]+)">', prompt)
        return "<target>" + "".join(
            f'<sn id="{wire_id}">模型译文</sn>' for wire_id in wire_ids
        ) + "</target>"


class ScriptedTransport:
    def __init__(self, *responses: str) -> None:
        self.responses = list(responses)
        self.prompts: list[str] = []

    async def complete(self, prompt: str) -> str:
        self.prompts.append(prompt)
        return self.responses.pop(0)


class ControlledTransport:
    def __init__(self) -> None:
        self.calls: list[tuple[str, asyncio.Future[str]]] = []

    async def complete(self, prompt: str) -> str:
        future = asyncio.get_running_loop().create_future()
        self.calls.append((prompt, future))
        return await future


class ThreadControlledTransport:
    def __init__(self) -> None:
        self.prompts: list[str] = []
        self.started = threading.Event()
        self.release = threading.Event()
        self._lock = threading.Lock()

    async def complete(self, prompt: str) -> str:
        with self._lock:
            self.prompts.append(prompt)
        self.started.set()
        if not self.release.wait(timeout=3):
            raise TimeoutError("test transport was not released")
        wire_ids = re.findall(r'<sn id="([^"]+)">', prompt)
        return "<target>" + "".join(
            f'<sn id="{wire_id}">模型译文</sn>' for wire_id in wire_ids
        ) + "</target>"


async def _wait_for_calls(transport: ControlledTransport, count: int) -> None:
    for _ in range(100):
        if len(transport.calls) >= count:
            return
        await asyncio.sleep(0)
    raise AssertionError(f"只观察到 {len(transport.calls)} 次调用，预期 {count} 次")


def _config() -> AppConfig:
    return AppConfig(
        translation=TranslationConfig(
            base_url="http://server.test/v1",
            model="hy-mt1.5-7b",
        )
    )


def _service(transport, profile, *, revisions: RevisionRegistry | None = None):
    builder = HyMtPromptBuilder(custom_prompt=profile.custom_prompt)
    base = TranslationService(
        transport,
        prompt_builder=builder,
        revisions=revisions,
    )
    return CachedTranslationService(
        base,
        profile=profile,
        source_language="japan",
        target_language="简体中文",
        model="hy-mt1.5-7b",
        prompt_version=builder.prompt_version,
    )


@pytest.mark.asyncio
async def test_profile_glossary_and_cache_avoid_repeated_model_calls(tmp_path: Path) -> None:
    config_path = tmp_path / "config.toml"
    created = create_game_profile(config_path, _config(), "game")
    created.glossary_path.write_text(
        '[[terms]]\nsource="フィクサー"\ntarget="中间人"\n',
        encoding="utf-8",
    )
    profile = load_game_profile(config_path, _config(), "game")
    transport = RecordingTransport()
    service = _service(transport, profile)

    first = await service.translate(
        TranslationBatch((SourceText("z", "first", 1, "フィクサー"),))
    )
    second = await service.translate(
        TranslationBatch((SourceText("z", "second", 1, "フィクサー"),))
    )

    assert first.origins == ("model",)
    assert second.origins == ("automatic",)
    assert len(transport.prompts) == 1
    assert "フィクサー 翻译成 中间人" in transport.prompts[0]


@pytest.mark.asyncio
async def test_changed_profile_prompt_does_not_reuse_old_automatic_cache(
    tmp_path: Path,
) -> None:
    config_path = tmp_path / "config.toml"
    profile = create_game_profile(config_path, _config(), "game")
    transport = RecordingTransport()

    await _service(transport, profile).translate(
        TranslationBatch((SourceText("z", "first", 1, "待って。"),))
    )
    save_profile_custom_prompt(profile, "这是一款校园游戏。角色对话偏口语。")
    updated = load_game_profile(config_path, _config(), "game")
    outcome = await _service(transport, updated).translate(
        TranslationBatch((SourceText("z", "second", 1, "待って。"),))
    )

    assert outcome.origins == ("model",)
    assert len(transport.prompts) == 2
    assert "这是一款校园游戏" in transport.prompts[1]


@pytest.mark.asyncio
async def test_strict_routing_prompt_version_skips_v4_cache_but_keeps_manual_correction(
    tmp_path: Path,
) -> None:
    config_path = tmp_path / "config.toml"
    profile = create_game_profile(config_path, _config(), "game")
    old_source = "待って。"
    manual_source = "急げ。"
    old_environment = CacheEnvironment(
        profile_id=profile.profile_id,
        source_language="japan",
        target_language="简体中文",
        model="hy-mt1.5-7b",
        prompt_version="hy-mt1.5-batch-v4-progressive-correction",
        glossary_revision=profile.glossary_revision,
    )
    profile.cache.store_automatic(
        old_source,
        "旧版自动缓存",
        old_environment,
        (),
    )
    profile.cache.set_manual_correction(
        manual_source,
        "人工固定译文",
        source_language="japan",
        target_language="简体中文",
    )
    transport = RecordingTransport()
    service = _service(transport, profile)
    batch = TranslationBatch(
        (
            SourceText("z", "old-cache", 1, old_source),
            SourceText("z", "manual", 1, manual_source),
        )
    )

    outcome = await service.translate(batch)

    assert PROMPT_VERSION == "hy-mt1.5-batch-v5-strict-routing"
    assert [item.translated_text for item in outcome.outcome.results] == [
        "模型译文",
        "人工固定译文",
    ]
    assert outcome.origins == ("model", "manual")
    assert len(transport.prompts) == 1
    assert old_source in transport.prompts[0]
    assert manual_source not in transport.prompts[0]


@pytest.mark.asyncio
async def test_manual_correction_bypasses_model_and_context_version(tmp_path: Path) -> None:
    config_path = tmp_path / "config.toml"
    profile = create_game_profile(config_path, _config(), "game")
    profile.cache.set_manual_correction(
        "待て。",
        "待って。",
        source_language="japan",
        target_language="简体中文",
    )
    transport = RecordingTransport()
    service = _service(transport, profile)

    outcome = await service.translate(
        TranslationBatch((SourceText("z", "line", 1, "待て。"),)),
        context=(ContextPair("急げ。", "快点。"),),
    )

    assert [result.translated_text for result in outcome.outcome.results] == ["待って。"]
    assert outcome.origins == ("manual",)
    assert transport.prompts == []


@pytest.mark.asyncio
async def test_changed_context_reuses_stable_source_cache(tmp_path: Path) -> None:
    config_path = tmp_path / "config.toml"
    profile = create_game_profile(config_path, _config(), "game")
    transport = RecordingTransport()
    service = _service(transport, profile)

    await service.translate(
        TranslationBatch((SourceText("z", "first", 1, "そうだ。"),)),
        context=(ContextPair("A", "甲"),),
    )
    outcome = await service.translate(
        TranslationBatch((SourceText("z", "second", 1, "そうだ。"),)),
        context=(ContextPair("B", "乙"),),
    )

    assert outcome.origins == ("automatic",)
    assert len(transport.prompts) == 1


@pytest.mark.asyncio
async def test_concurrent_identical_cache_keys_share_one_model_call(
    tmp_path: Path,
) -> None:
    config_path = tmp_path / "config.toml"
    profile = create_game_profile(config_path, _config(), "game")
    transport = ControlledTransport()
    first_service = _service(transport, profile)
    second_service = _service(transport, profile)
    first_source = SourceText("z", "first", 1, "待って。")
    second_source = SourceText("z", "second", 1, "待って。")

    first_task = asyncio.create_task(
        first_service.translate(
            TranslationBatch((first_source,)),
            context=(ContextPair("A", "甲"),),
        )
    )
    await _wait_for_calls(transport, 1)
    second_task = asyncio.create_task(
        second_service.translate(
            TranslationBatch((second_source,)),
            context=(ContextPair("B", "乙"),),
        )
    )
    await asyncio.sleep(0)

    assert len(transport.calls) == 1
    transport.calls[0][1].set_result(
        '<target><sn id="1">等一下。</sn></target>'
    )
    first, second = await asyncio.gather(first_task, second_task)

    assert [item.translated_text for item in first.outcome.results] == ["等一下。"]
    assert [item.translated_text for item in second.outcome.results] == ["等一下。"]
    assert first.origins == ("model",)
    assert second.origins == ("inflight",)
    assert profile.cache.inflight_count == 0
    stats = profile.cache.stats()
    assert stats.automatic_entries == 1
    assert stats.automatic_hits == 1


def test_identical_cache_keys_share_one_model_call_across_worker_threads(
    tmp_path: Path,
    monkeypatch,
) -> None:
    config_path = tmp_path / "config.toml"
    profile = create_game_profile(config_path, _config(), "game")
    transport = ThreadControlledTransport()
    waiter_joined = threading.Event()
    original_claim = profile.cache.claim_inflight

    def claim_inflight(*args, **kwargs):
        claim = original_claim(*args, **kwargs)
        if not claim.is_owner:
            waiter_joined.set()
        return claim

    monkeypatch.setattr(profile.cache, "claim_inflight", claim_inflight)
    first_source = SourceText("z", "first", 1, "待って。")
    second_source = SourceText("z", "second", 1, "待って。")
    with ThreadPoolExecutor(max_workers=2) as executor:
        first_future = executor.submit(
            asyncio.run,
            _service(transport, profile).translate(
                TranslationBatch((first_source,))
            ),
        )
        assert transport.started.wait(timeout=2)
        second_future = executor.submit(
            asyncio.run,
            _service(transport, profile).translate(
                TranslationBatch((second_source,))
            ),
        )
        assert waiter_joined.wait(timeout=2)
        assert len(transport.prompts) == 1
        transport.release.set()
        first = first_future.result(timeout=2)
        second = second_future.result(timeout=2)

    assert first.origins == ("model",)
    assert second.origins == ("inflight",)
    assert profile.cache.inflight_count == 0


@pytest.mark.asyncio
async def test_inflight_owner_failure_releases_key_for_retry(tmp_path: Path) -> None:
    config_path = tmp_path / "config.toml"
    profile = create_game_profile(config_path, _config(), "game")
    transport = ControlledTransport()
    first_source = SourceText("z", "first", 1, "待って。")
    second_source = SourceText("z", "second", 1, "待って。")
    first_task = asyncio.create_task(
        _service(transport, profile).translate(TranslationBatch((first_source,)))
    )
    await _wait_for_calls(transport, 1)
    second_task = asyncio.create_task(
        _service(transport, profile).translate(TranslationBatch((second_source,)))
    )
    await asyncio.sleep(0)

    transport.calls[0][1].set_exception(RuntimeError("backend failed"))
    failed = await asyncio.gather(first_task, second_task, return_exceptions=True)

    assert all(isinstance(item, RuntimeError) for item in failed)
    assert profile.cache.inflight_count == 0

    retry_transport = RecordingTransport()
    retry = await _service(retry_transport, profile).translate(
        TranslationBatch((SourceText("z", "retry", 1, "待って。"),))
    )
    assert retry.origins == ("model",)
    assert len(retry_transport.prompts) == 1


@pytest.mark.asyncio
async def test_inflight_result_survives_a_stale_owner_for_current_waiter(
    tmp_path: Path,
) -> None:
    config_path = tmp_path / "config.toml"
    profile = create_game_profile(config_path, _config(), "game")
    transport = ControlledTransport()
    revisions = RevisionRegistry()
    old = SourceText("z", "line", 1, "待って。")
    current = SourceText("z", "line", 2, "待って。")

    old_task = asyncio.create_task(
        _service(transport, profile, revisions=revisions).translate(
            TranslationBatch((old,))
        )
    )
    await _wait_for_calls(transport, 1)
    current_task = asyncio.create_task(
        _service(transport, profile, revisions=revisions).translate(
            TranslationBatch((current,))
        )
    )
    await asyncio.sleep(0)

    assert len(transport.calls) == 1
    transport.calls[0][1].set_result(
        '<target><sn id="1">等一下。</sn></target>'
    )
    old_outcome, current_outcome = await asyncio.gather(old_task, current_task)

    assert old_outcome.outcome.results == ()
    assert old_outcome.outcome.discarded_stale == (old,)
    assert [item.translated_text for item in current_outcome.outcome.results] == [
        "等一下。"
    ]
    assert current_outcome.origins == ("inflight",)
    assert profile.cache.inflight_count == 0


@pytest.mark.asyncio
async def test_source_equal_retry_result_is_not_written_to_automatic_cache(
    tmp_path: Path,
) -> None:
    config_path = tmp_path / "config.toml"
    profile = create_game_profile(config_path, _config(), "game")
    response = '<target><sn id="1">Please wait.</sn></target>'
    transport = ScriptedTransport(
        response,
        response,
        response,
        response,
        response,
        response,
    )
    service = _service(transport, profile)

    first = await service.translate(
        TranslationBatch((SourceText("z", "first", 1, "Please wait."),))
    )
    second = await service.translate(
        TranslationBatch((SourceText("z", "second", 1, "Please wait."),))
    )

    assert [item.translated_text for item in first.outcome.results] == ["Please wait."]
    assert [item.translated_text for item in second.outcome.results] == ["Please wait."]
    assert first.origins == ("model",)
    assert second.origins == ("model",)
    assert len(transport.prompts) == 6
    assert profile.cache.stats().automatic_entries == 0


@pytest.mark.asyncio
async def test_partial_japanese_retry_result_is_not_written_to_automatic_cache(
    tmp_path: Path,
) -> None:
    config_path = tmp_path / "config.toml"
    profile = create_game_profile(config_path, _config(), "game")
    response = '<target><sn id="1">消除すること。</sn></target>'
    transport = ScriptedTransport(
        response,
        response,
        response,
        response,
        response,
        response,
    )
    service = _service(transport, profile)

    first = await service.translate(
        TranslationBatch((SourceText("z", "first", 1, "解消すること。"),))
    )
    second = await service.translate(
        TranslationBatch((SourceText("z", "second", 1, "解消すること。"),))
    )

    assert [item.translated_text for item in first.outcome.results] == [
        "消除すること。"
    ]
    assert [item.translated_text for item in second.outcome.results] == [
        "消除すること。"
    ]
    assert first.outcome.suspected_untranslated == (
        SourceText("z", "first", 1, "解消すること。"),
    )
    assert second.outcome.suspected_untranslated == (
        SourceText("z", "second", 1, "解消すること。"),
    )
    assert first.origins == ("model",)
    assert second.origins == ("model",)
    assert len(transport.prompts) == 6
    assert profile.cache.stats().automatic_entries == 0


@pytest.mark.asyncio
async def test_mixed_manual_automatic_and_model_results_keep_order_and_quality_marks(
    tmp_path: Path,
) -> None:
    config_path = tmp_path / "config.toml"
    profile = create_game_profile(config_path, _config(), "game")
    profile.cache.set_manual_correction(
        "固定。",
        "かな",
        source_language="japan",
        target_language="简体中文",
    )
    builder = HyMtPromptBuilder(custom_prompt=profile.custom_prompt)
    environment = CacheEnvironment(
        profile_id=profile.profile_id,
        source_language="japan",
        target_language="简体中文",
        model="hy-mt1.5-7b",
        prompt_version=builder.prompt_version,
        glossary_revision=profile.glossary_revision,
    )
    profile.cache.store_automatic("缓存。", "自动。", environment, ())

    manual = SourceText("z", "manual", 1, "固定。")
    automatic = SourceText("z", "automatic", 1, "缓存。")
    model = SourceText("z", "model", 1, "正常です。")
    suspected = SourceText("z", "suspected", 1, "解消すること。")
    transport = ScriptedTransport(
        "<target>"
        '<sn id="1">正常。</sn>'
        '<sn id="2">消除すること。</sn>'
        "</target>",
        '<target><sn id="1">消除すること。</sn></target>',
        '<target><sn id="1">消除すること。</sn></target>',
    )
    service = _service(transport, profile)

    outcome = await service.translate(
        TranslationBatch((manual, automatic, model, suspected))
    )

    assert [item.source for item in outcome.outcome.results] == [
        manual,
        automatic,
        model,
        suspected,
    ]
    assert [item.translated_text for item in outcome.outcome.results] == [
        "かな",
        "自动。",
        "正常。",
        "消除すること。",
    ]
    assert outcome.origins == ("manual", "automatic", "model", "model")
    assert outcome.outcome.suspected_untranslated == (suspected,)
    assert len(transport.prompts) == 3


@pytest.mark.asyncio
async def test_staged_quality_retry_caches_only_the_accepted_result(
    tmp_path: Path,
) -> None:
    config_path = tmp_path / "config.toml"
    profile = create_game_profile(config_path, _config(), "game")
    transport = ScriptedTransport(
        '<target><sn id="1">石原</sn></target>',
        '<target><sn id="1">石原次博美</sn></target>',
    )
    service = _service(transport, profile)
    initial_source = SourceText("credits", "initial", 1, "石原つぼみ")

    initial = await service.translate(
        TranslationBatch((initial_source,)),
        retry_count=0,
    )

    assert initial.outcome.suspected_untranslated == (initial_source,)
    assert profile.cache.stats().automatic_entries == 0
    assert len(transport.prompts) == 1

    corrected_source = SourceText("credits", "corrected", 1, "石原つぼみ")
    corrected = await service.translate(
        TranslationBatch((corrected_source,)),
        retry_count=1,
    )
    cached_source = SourceText("credits", "cached", 1, "石原つぼみ")
    cached = await service.translate(
        TranslationBatch((cached_source,)),
        retry_count=2,
    )

    assert [item.translated_text for item in corrected.outcome.results] == [
        "石原次博美"
    ]
    assert corrected.origins == ("model",)
    assert corrected.outcome.suspected_untranslated == ()
    assert [item.translated_text for item in cached.outcome.results] == [
        "石原次博美"
    ]
    assert cached.origins == ("automatic",)
    assert profile.cache.stats().automatic_entries == 1
    assert len(transport.prompts) == 2


@pytest.mark.parametrize(
    ("source", "stale_translation", "corrected_translation"),
    [
        ("Please wait.", "Please wait.", "请稍等。"),
        ("夜行獣への効果 +12%", "对夜行兽的效果 +1%", "对夜行兽的效果 +12%"),
    ],
)
@pytest.mark.asyncio
async def test_existing_invalid_cache_is_removed_without_invalidating_good_cache(
    tmp_path: Path,
    source: str,
    stale_translation: str,
    corrected_translation: str,
) -> None:
    config_path = tmp_path / "config.toml"
    profile = create_game_profile(config_path, _config(), "game")
    builder = HyMtPromptBuilder(custom_prompt=profile.custom_prompt)
    environment = CacheEnvironment(
        profile_id=profile.profile_id,
        source_language="japan",
        target_language="简体中文",
        model="hy-mt1.5-7b",
        prompt_version=builder.prompt_version,
        glossary_revision=profile.glossary_revision,
    )
    profile.cache.store_automatic(
        source,
        stale_translation,
        environment,
        (),
    )
    profile.cache.store_automatic(
        "Restart",
        "重新开始",
        environment,
        (),
    )
    transport = ScriptedTransport(
        f'<target><sn id="1">{corrected_translation}</sn></target>',
    )
    service = _service(transport, profile)

    repaired = await service.translate(
        TranslationBatch((SourceText("z", "first", 1, source),))
    )
    preserved = await service.translate(
        TranslationBatch((SourceText("z", "second", 1, "Restart"),))
    )

    assert [item.translated_text for item in repaired.outcome.results] == [corrected_translation]
    assert [item.translated_text for item in preserved.outcome.results] == ["重新开始"]
    assert repaired.origins == ("model",)
    assert preserved.origins == ("automatic",)
    assert len(transport.prompts) == 1
    assert profile.cache.stats().automatic_entries == 2


@pytest.mark.asyncio
async def test_manually_corrected_stat_keeps_precedence_over_automatic_checks(
    tmp_path: Path,
) -> None:
    profile = create_game_profile(tmp_path / "config.toml", _config(), "game")
    source = SourceText("equipment", "bonus", 1, "夜行獣への効果 +12%")
    profile.cache.set_manual_correction(
        source.text,
        "对夜行兽的效果增加百分之十二",
        source_language="japan",
        target_language="简体中文",
    )
    transport = ScriptedTransport()
    outcome = await _service(transport, profile).translate(TranslationBatch((source,)))

    assert [result.translated_text for result in outcome.outcome.results] == [
        "对夜行兽的效果增加百分之十二",
    ]
    assert outcome.origins == ("manual",)
    assert outcome.outcome.suspected_untranslated == ()
    assert not transport.prompts


@pytest.mark.asyncio
async def test_existing_partial_copy_cache_is_lazily_removed(
    tmp_path: Path,
) -> None:
    config_path = tmp_path / "config.toml"
    profile = create_game_profile(config_path, _config(), "game")
    builder = HyMtPromptBuilder(custom_prompt=profile.custom_prompt)
    environment = CacheEnvironment(
        profile_id=profile.profile_id,
        source_language="japan",
        target_language="简体中文",
        model="hy-mt1.5-7b",
        prompt_version=builder.prompt_version,
        glossary_revision=profile.glossary_revision,
    )
    profile.cache.store_automatic(
        "解消すること。",
        "消除すること。",
        environment,
        (),
    )
    profile.cache.store_automatic(
        "Restart",
        "重新开始",
        environment,
        (),
    )
    transport = ScriptedTransport(
        '<target><sn id="1">消除。</sn></target>',
    )
    service = _service(transport, profile)

    repaired = await service.translate(
        TranslationBatch((SourceText("z", "first", 1, "解消すること。"),))
    )
    preserved = await service.translate(
        TranslationBatch((SourceText("z", "second", 1, "Restart"),))
    )

    assert [item.translated_text for item in repaired.outcome.results] == ["消除。"]
    assert repaired.origins == ("model",)
    assert preserved.origins == ("automatic",)
    assert len(transport.prompts) == 1
    assert profile.cache.stats().automatic_entries == 2


@pytest.mark.asyncio
async def test_uncacheable_inflight_result_is_shared_without_persisting(
    tmp_path: Path,
) -> None:
    config_path = tmp_path / "config.toml"
    profile = create_game_profile(config_path, _config(), "game")
    transport = ControlledTransport()
    first_source = SourceText("z", "first", 1, "待って。")
    second_source = SourceText("z", "second", 1, "待って。")
    first_task = asyncio.create_task(
        _service(transport, profile).translate(TranslationBatch((first_source,)))
    )
    await _wait_for_calls(transport, 1)
    second_task = asyncio.create_task(
        _service(transport, profile).translate(TranslationBatch((second_source,)))
    )
    await asyncio.sleep(0)

    assert len(transport.calls) == 1
    transport.calls[0][1].set_result(
        '<target><sn id="1">待って。</sn></target>'
    )
    await _wait_for_calls(transport, 2)
    transport.calls[1][1].set_result(
        '<target><sn id="1">待って。</sn></target>'
    )
    await _wait_for_calls(transport, 3)
    transport.calls[2][1].set_result(
        '<target><sn id="1">待って。</sn></target>'
    )
    first, second = await asyncio.gather(first_task, second_task)

    assert [item.translated_text for item in first.outcome.results] == ["待って。"]
    assert [item.translated_text for item in second.outcome.results] == ["待って。"]
    assert first.origins == ("model",)
    assert second.origins == ("inflight",)
    assert first.outcome.suspected_untranslated == (first_source,)
    assert second.outcome.suspected_untranslated == (second_source,)
    assert profile.cache.inflight_count == 0
    assert profile.cache.stats().automatic_entries == 0
