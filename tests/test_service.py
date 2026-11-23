import asyncio

import pytest

from game_screen_translator.domain import GlossaryEntry, SourceText, TranslationBatch
from game_screen_translator.translation.hy_mt import HyMtPromptBuilder
from game_screen_translator.translation.service import (
    TranslationService,
    is_suspected_untranslated,
    needs_translation_correction,
)


class ControlledTransport:
    def __init__(self) -> None:
        self.calls: list[tuple[str, asyncio.Future[str]]] = []

    async def complete(self, prompt: str) -> str:
        future = asyncio.get_running_loop().create_future()
        self.calls.append((prompt, future))
        return await future


class ScriptedTransport:
    def __init__(self, *responses: str) -> None:
        self.responses = list(responses)
        self.prompts: list[str] = []

    async def complete(self, prompt: str) -> str:
        self.prompts.append(prompt)
        return self.responses.pop(0)


async def _wait_for_calls(transport: ControlledTransport, count: int) -> None:
    for _ in range(100):
        if len(transport.calls) >= count:
            return
        await asyncio.sleep(0)
    raise AssertionError(f"只观察到 {len(transport.calls)} 次调用，预期 {count} 次")


@pytest.mark.asyncio
async def test_late_old_revision_is_discarded() -> None:
    transport = ControlledTransport()
    service = TranslationService(transport, prompt_builder=HyMtPromptBuilder())
    old = SourceText("dialogue", "track-1", 1, "古い")
    new = SourceText("dialogue", "track-1", 2, "新しい")

    old_task = asyncio.create_task(service.translate(TranslationBatch((old,))))
    await _wait_for_calls(transport, 1)
    new_task = asyncio.create_task(service.translate(TranslationBatch((new,))))
    await _wait_for_calls(transport, 2)

    transport.calls[1][1].set_result(
        '<target><sn id="1">新的</sn></target>'
    )
    new_outcome = await new_task
    transport.calls[0][1].set_result(
        '<target><sn id="1">旧的</sn></target>'
    )
    old_outcome = await old_task

    assert [result.translated_text for result in new_outcome.results] == ["新的"]
    assert old_outcome.results == ()
    assert old_outcome.discarded_stale == (old,)


@pytest.mark.parametrize(
    ("source", "translated", "suspected"),
    [
        ("Please wait.", "Please wait.", True),
        ("ここで待って。", "ここで待って。", True),
        ("解消すること。", "消除すること。", True),
        ("12時にはき", "12时にはき", True),
        ("かな", "かな", True),
        ("カナ", "カナ", True),
        ("ｶﾅ", "ｶﾅ", True),
        ("\U0001B001", "\U0001B001", True),
        ("中文", "中文かな", True),
        ("中文", "中文カナ", True),
        ("初音ミクの消失", "初音ミク的消失", True),
        ("日本語では「入る」", "在日语中称为「入る」。", True),
        ("用语", "用语「かな」", True),
        ("水柿ツカサ", "水柿", True),
        ("石原つぼみ", "石原", True),
        ("山崎淳 + げそいくお", "山崎淳", True),
        ("山崎淳げそいくお", "山崎淳葛索久夫", False),
        ("水柿ツカサ", "水柿司", False),
        ("正常です。", "正常。", False),
        ("Please wait.", "请稍等。", False),
        ("这是中文。", "这是中文。", False),
        ("FPS", "FPS", False),
        ("E2M3", "E2M3", False),
        ("RefraTranslator", "RefraTranslator", False),
        ("https://example.com", "https://example.com", False),
    ],
)
def test_suspected_untranslated_detection_uses_kana_and_latin_exemptions(
    source: str,
    translated: str,
    suspected: bool,
) -> None:
    assert is_suspected_untranslated(source, translated) is suspected


@pytest.mark.parametrize(
    ("source", "translated", "needs_retry"),
    [
        ("夜行獣への効果 +12%", "对夜行兽的效果 +1%", True),
        ("耐性 -2.5%", "耐性 +2.5%", True),
        ("耐性 -2.5%", "耐性降低", True),
        ("速度 +12%", "速度增加 12%", False),
        ("耐性 -2.5%", "耐性降低了2.50%", False),
        ("速度 +12%", "速度增加 1%", True),
        ("速度 +12%", "速度减少 12%", True),
        ("速度 +12%", "速度提高到12%", True),
        ("速度 +12%", "速度没有增加12%", True),
        ("速度 +12%", "速度增加12%，也许只增加了1%", True),
        ("威力 +5%、速度 +5%", "威力和速度均 +5%", True),
        ("威力 +5%", "威力 +5%、速度 +10%", True),
        ("速度 ＋１２．０ ％", "速度 +12%", False),
        ("加速 ＋１，０００％", "加速 +1000%", False),
        ("誤差 ±2.5%", "误差 +/-2.50%", False),
        ("速度 +12%、攻撃 −5%", "攻击 -5%、速度 +12.0%", False),
        ("速度 +12%\n−5%", "速度 +12%\n-1%", True),
        ("確率は 10 - 12% です。", "概率约为一成。", False),
        ("半分、つまり 50% です。", "占一半。", False),
        ("距離は 1 km です。", "距离为 1000 米。", False),
    ],
)
def test_signed_stat_percentages_require_matching_signs_and_values(
    source: str,
    translated: str,
    needs_retry: bool,
) -> None:
    assert needs_translation_correction(source, translated) is needs_retry


@pytest.mark.asyncio
async def test_only_failed_items_receive_semantic_correction_retry() -> None:
    english = SourceText("dialogue", "english", 1, "Please wait.")
    japanese = SourceText("dialogue", "japanese", 1, "急げ。")
    transport = ScriptedTransport(
        '<target><sn id="1">Please wait.</sn><sn id="2">快点。</sn></target>',
        '<target><sn id="1">请稍等。</sn></target>',
    )
    service = TranslationService(transport, prompt_builder=HyMtPromptBuilder())

    outcome = await service.translate(TranslationBatch((english, japanese)))

    assert [item.translated_text for item in outcome.results] == ["请稍等。", "快点。"]
    assert outcome.suspected_untranslated == ()
    assert len(transport.prompts) == 2
    assert "第1次纠正" not in transport.prompts[0]
    assert "第1次纠正" in transport.prompts[1]
    assert "第2次纠正" not in transport.prompts[1]
    assert "Please wait." in transport.prompts[1]
    assert "急げ。" not in transport.prompts[1]


@pytest.mark.asyncio
async def test_incorrect_stat_is_retried_with_percentage_guidance() -> None:
    stat = SourceText("equipment", "bonus", 1, "夜行獣への効果 +12%")
    other = SourceText("equipment", "description", 1, "装備を選んでください")
    transport = ScriptedTransport(
        '<target><sn id="1">对夜行兽的效果 +1%</sn><sn id="2">请选择装备</sn></target>',
        '<target><sn id="1">对夜行兽的效果 +12%</sn></target>',
    )
    service = TranslationService(transport, prompt_builder=HyMtPromptBuilder())

    outcome = await service.translate(TranslationBatch((stat, other)))

    assert [result.translated_text for result in outcome.results] == [
        "对夜行兽的效果 +12%",
        "请选择装备",
    ]
    assert outcome.suspected_untranslated == ()
    assert len(transport.prompts) == 2
    assert "保留原文中带符号的百分比数值和符号" in transport.prompts[1]
    assert stat.text in transport.prompts[1]
    assert other.text not in transport.prompts[1]


@pytest.mark.asyncio
async def test_explicit_quality_stage_returns_without_running_later_stages() -> None:
    source = SourceText("credits", "name", 1, "石原つぼみ")
    transport = ScriptedTransport(
        '<target><sn id="1">石原</sn></target>',
        '<target><sn id="1">石原次博美</sn></target>',
    )
    service = TranslationService(transport, prompt_builder=HyMtPromptBuilder())

    initial = await service.translate(
        TranslationBatch((source,)),
        retry_count=0,
    )

    assert [item.translated_text for item in initial.results] == ["石原"]
    assert initial.suspected_untranslated == (source,)
    assert len(transport.prompts) == 1
    assert "第1次纠正" not in transport.prompts[0]

    corrected = await service.translate(
        TranslationBatch((source,)),
        retry_count=1,
    )

    assert [item.translated_text for item in corrected.results] == ["石原次博美"]
    assert corrected.suspected_untranslated == ()
    assert len(transport.prompts) == 2
    assert "第1次纠正" in transport.prompts[1]


@pytest.mark.asyncio
async def test_partial_japanese_copy_receives_semantic_then_phonetic_retry() -> None:
    source = SourceText("dialogue", "partial", 1, "解消すること。")
    transport = ScriptedTransport(
        '<target><sn id="1">消除すること。</sn></target>',
        '<target><sn id="1">消除すること。</sn></target>',
        '<target><sn id="1">消除事项。</sn></target>',
    )
    service = TranslationService(transport, prompt_builder=HyMtPromptBuilder())

    outcome = await service.translate(TranslationBatch((source,)))

    assert [item.translated_text for item in outcome.results] == ["消除事项。"]
    assert outcome.suspected_untranslated == ()
    assert len(transport.prompts) == 3
    assert "第1次纠正" in transport.prompts[1]
    assert "第2次纠正" in transport.prompts[2]


@pytest.mark.asyncio
async def test_omitted_kana_segment_reaches_general_phonetic_retry() -> None:
    water = SourceText("credits", "water", 1, "水柿ツカサ")
    stone = SourceText("credits", "stone", 1, "石原つぼみ")
    omitted = SourceText("credits", "omitted", 1, "山崎淳げそいくお")
    complete = SourceText("credits", "complete", 1, "内匠靖明")
    transport = ScriptedTransport(
        "<target>"
        '<sn id="1">水柿</sn>'
        '<sn id="2">石原</sn>'
        '<sn id="3">山崎淳</sn>'
        '<sn id="4">内匠靖明</sn>'
        "</target>",
        "<target>"
        '<sn id="1">水柿司</sn>'
        '<sn id="2">石原</sn>'
        '<sn id="3">山崎淳</sn>'
        "</target>",
        "<target>"
        '<sn id="1">石原次博美</sn>'
        '<sn id="2">山崎淳葛索久夫</sn>'
        "</target>",
    )
    service = TranslationService(transport, prompt_builder=HyMtPromptBuilder())

    outcome = await service.translate(
        TranslationBatch((water, stone, omitted, complete))
    )

    assert [item.translated_text for item in outcome.results] == [
        "水柿司",
        "石原次博美",
        "山崎淳葛索久夫",
        "内匠靖明",
    ]
    assert outcome.suspected_untranslated == ()
    assert len(transport.prompts) == 3
    assert "山崎淳げそいくお" in transport.prompts[1]
    assert "山崎淳げそいくお" in transport.prompts[2]
    assert "水柿ツカサ" in transport.prompts[1]
    assert "水柿ツカサ" not in transport.prompts[2]
    assert "石原つぼみ" in transport.prompts[1]
    assert "石原つぼみ" in transport.prompts[2]
    assert "内匠靖明" not in transport.prompts[1]
    assert "内匠靖明" not in transport.prompts[2]


@pytest.mark.asyncio
async def test_final_source_equal_result_is_returned_but_marked_uncacheable() -> None:
    source = SourceText("dialogue", "line", 1, "ここで待って。")
    response = '<target><sn id="1">ここで待って。</sn></target>'
    transport = ScriptedTransport(response, response, response)
    service = TranslationService(transport, prompt_builder=HyMtPromptBuilder())

    outcome = await service.translate(TranslationBatch((source,)))

    assert [item.translated_text for item in outcome.results] == ["ここで待って。"]
    assert outcome.suspected_untranslated == (source,)
    assert len(transport.prompts) == 3
    assert "第2次纠正" in transport.prompts[2]


@pytest.mark.asyncio
async def test_existing_latin_brand_is_not_suspected() -> None:
    source = SourceText("credits", "brand", 1, "RefraTranslator")
    response = '<target><sn id="1">RefraTranslator</sn></target>'
    transport = ScriptedTransport(response)
    service = TranslationService(transport, prompt_builder=HyMtPromptBuilder())

    outcome = await service.translate(TranslationBatch((source,)))

    assert [item.translated_text for item in outcome.results] == ["RefraTranslator"]
    assert outcome.suspected_untranslated == ()
    assert len(transport.prompts) == 1


@pytest.mark.asyncio
async def test_glossary_does_not_exempt_a_kana_automatic_result() -> None:
    source = SourceText("credits", "name", 1, "初音ミク")
    response = '<target><sn id="1">初音ミク</sn></target>'
    transport = ScriptedTransport(response, response, response)
    service = TranslationService(transport, prompt_builder=HyMtPromptBuilder())

    outcome = await service.translate(
        TranslationBatch((source,)),
        glossary=(GlossaryEntry("初音ミク", "初音ミク"),),
    )

    assert [item.translated_text for item in outcome.results] == ["初音ミク"]
    assert outcome.suspected_untranslated == (source,)
    assert len(transport.prompts) == 3
    assert "初音ミク 翻译成 初音ミク" in transport.prompts[0]
    assert "初音ミク 翻译成 初音ミク" not in transport.prompts[1]
    assert "初音ミク 翻译成 初音ミク" not in transport.prompts[2]
