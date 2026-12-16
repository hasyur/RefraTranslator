"""Keep the GitHub showcase usable in a checkout and source release."""

from __future__ import annotations

import re
from pathlib import Path
from urllib.parse import unquote, urlsplit

import pytest
from PIL import Image


ROOT = Path(__file__).resolve().parents[1]
README = (ROOT / "README.md").read_text(encoding="utf-8")
LINKS = re.findall(r"!?\[[^\]]*\]\(([^)]+)\)", README)
IMAGES = re.findall(r"!\[[^\]]+\]\(([^)]+)\)", README)


def test_readme_links_to_project_demo_video() -> None:
    assert "https://www.bilibili.com/video/BV1TcHm6eEjj/" in LINKS


@pytest.mark.parametrize("target", LINKS)
def test_readme_local_links_resolve(target: str) -> None:
    url = urlsplit(target)
    if url.scheme or url.netloc:
        return
    if url.path:
        path = (ROOT / unquote(url.path)).resolve()
        assert path.is_relative_to(ROOT), target
        assert path.is_file(), target
    elif url.fragment:
        headings = re.findall(r"^#{1,6} (.+)$", README, re.MULTILINE)
        anchors = {
            re.sub(r"[^\w\- ]", "", heading.lower()).replace(" ", "-")
            for heading in headings
        }
        assert unquote(url.fragment) in anchors, target


def test_readme_screenshots_are_bundled_public_assets() -> None:
    assert {
        "docs/images/prism-dark-home.png",
        "docs/images/prism-light-home.png",
        "docs/images/dohna-home.png",
    } <= set(IMAGES)
    manifest = (ROOT / "MANIFEST.in").read_text(encoding="utf-8")
    assert "recursive-include docs/images *.png" in manifest


@pytest.mark.parametrize("target", IMAGES)
def test_readme_screenshot_includes_a_readable_scene_background(target: str) -> None:
    assert target.startswith("docs/images/"), target
    with Image.open(ROOT / target) as screenshot:
        assert screenshot.format == "PNG"
        assert screenshot.width >= 980 and screenshot.height >= 700
        screenshot.load()
        # A transparent overlay alone omits the scene needed to show the effect.
        assert screenshot.convert("RGBA").getextrema()[3] == (255, 255)


def test_readme_comparisons_use_matching_distinct_original_and_translated_frames() -> None:
    comparisons = re.findall(
        r"^\| !\[[^\]]+\]\(([^)]+)\) \| !\[[^\]]+\]\(([^)]+)\) \|$",
        README,
        re.MULTILINE,
    )
    assert comparisons, "Show the original and translated scenes side by side"
    for original_path, translated_path in comparisons:
        with Image.open(ROOT / original_path) as original, Image.open(
            ROOT / translated_path
        ) as translated:
            assert original.size == translated.size
            assert original.convert("RGB").tobytes() != translated.convert("RGB").tobytes()
