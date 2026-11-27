from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
from collections import Counter
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import (
    QCoreApplication,
    QEvent,
    QUrl,
)
from PySide6.QtQml import QQmlApplicationEngine

from game_screen_translator.gui import qml_workbench as host_module
from game_screen_translator.gui.theme import (
    SKIN_DOHNA,
    SKIN_PRISM,
)


from ._support import (
    _application,
)


_SHARED_QML_TYPES = {
    "": {"FocusScrollGuard", "PrismScrollBar", "SettingHint", "SettingLabel"},
    "components": {"PairEditor", "PrismDialog", "PrismSlider", "SectionHeader", "UnavailableState"},
    "pages": {"CapturePage", "OcrPage", "OverlayPage", "TranslationPage"},
}


@pytest.mark.skipif(os.name != "nt", reason="requires Windows file URL casing")
@pytest.mark.parametrize("skin", [SKIN_PRISM, SKIN_DOHNA])
def test_shared_qml_loads_from_windows_alias_with_different_case(tmp_path: Path, skin: str) -> None:
    app = _application()
    qml_root = Path(tmp_path.drive.upper() + tmp_path.as_posix()[2:]) / "WorkbenchQml"
    source = qml_root / "shared" / "components" / "SharedItem.qml"
    source.parent.mkdir(parents=True)
    source.write_text('import QtQml\nQtObject { objectName: "sharedSource" }\n', encoding="utf-8")

    alias = qml_root / "skins" / skin / "components" / source.name
    original_url = QUrl.fromLocalFile(alias.as_posix())
    request_url = QUrl.fromLocalFile(alias.as_posix().lower())
    assert request_url != original_url
    assert request_url.toLocalFile()[:2] == qml_root.drive.lower()

    interceptor = host_module._SkinQmlSources(qml_root)
    engine = QQmlApplicationEngine()
    engine.addUrlInterceptor(interceptor)
    try:
        target = interceptor.intercept(request_url, interceptor.DataType.QmlFile)
        assert Path(target.toLocalFile()) == source
        assert target.query() == f"skin={skin}"

        engine.load(request_url)
        app.processEvents()
        assert [root.objectName() for root in engine.rootObjects()] == ["sharedSource"]
    finally:
        engine.removeUrlInterceptor(interceptor)
        engine.deleteLater()
        QCoreApplication.sendPostedEvents(engine, QEvent.Type.DeferredDelete)


def _qml_module_entries(module: Path) -> list[list[str]]:
    return [line.split() for line in module.read_text(encoding="utf-8").splitlines() if line.strip()]


def test_shared_qml_sources_are_declared_once() -> None:
    qml_root = host_module._DEFAULT_QML_PATH.parent
    for directory, types in _SHARED_QML_TYPES.items():
        for type_name in types:
            filename = f"{type_name}.qml"
            assert set(qml_root.rglob(filename)) == {qml_root / "shared" / directory / filename}
        if directory:
            for skin in (SKIN_PRISM, SKIN_DOHNA):
                module = qml_root / "skins" / skin / directory / "qmldir"
                entries = _qml_module_entries(module)
                declared_types = Counter(entry[0] for entry in entries)
                duplicates = sorted(name for name, count in declared_types.items() if count > 1)
                assert not duplicates, f"{module}: duplicate QML types {duplicates}"
                assert sorted(entries) == [[name, f"{name}.qml"] for name in sorted(types)], module


def test_skin_qml_and_png_contents_are_not_duplicated_across_skins() -> None:
    skins = host_module._DEFAULT_QML_PATH.parent / "skins"
    hashes_by_skin: dict[str, dict[str, list[str]]] = {}
    for skin in (SKIN_PRISM, SKIN_DOHNA):
        hashes: dict[str, list[str]] = {}
        for path in sorted((skins / skin).rglob("*")):
            if path.suffix.lower() in {".qml", ".png"} and path.is_file():
                digest = hashlib.sha256(path.read_bytes()).hexdigest()
                hashes.setdefault(digest, []).append(path.relative_to(skins).as_posix())
        hashes_by_skin[skin] = hashes

    prism, dohna = hashes_by_skin[SKIN_PRISM], hashes_by_skin[SKIN_DOHNA]
    duplicates = [(prism[digest], dohna[digest]) for digest in sorted(prism.keys() & dohna.keys())]
    assert not duplicates, f"Identical QML or PNG files across skins: {duplicates}"


def _assert_qml_sources_have_no_dead_branches(qml_root: Path) -> None:
    dead_branch = re.compile(
        r"\b(?:true|false)\s*(?:\?|&&|\|\|)|(?:&&|\|\||!)\s*\b(?:true|false)\b|"
        r"\b(?:if|while)\s*\(\s*(?:true|false)\s*\)|"
        r"\b(?P<guard>root\.\w+)\s*\?[^?:]+:\s*(?P=guard)\s*\?|"
        # Prism's refraDark and refraLight are complementary on the same receiver.
        r"(?<![\w.])(?P<scope>(?:\w+\.)*)refra(?:Dark|Light)\s*\?"
        r"(?:[^?:\"'{};]|\"(?:[^\"\\]|\\.)*\"|'(?:[^'\\]|\\.)*')+"
        r":\s*(?:\(\s*)?(?P=scope)refra(?:Dark|Light)\s*\?"
    )
    matches = []
    for path in qml_root.rglob("*.qml"):
        source = path.read_text(encoding="utf-8")
        for match in dead_branch.finditer(source):
            line = source.count("\n", 0, match.start()) + 1
            matches.append(f"{path.relative_to(qml_root).as_posix()}:{line}")
    assert not matches, f"Dead QML branches: {', '.join(matches)}"


def test_qml_sources_have_no_dead_branches() -> None:
    _assert_qml_sources_have_no_dead_branches(host_module._DEFAULT_QML_PATH.parent)


@pytest.mark.parametrize("expression", [
    'refraDark ? "#03143b" : refraLight ? "#F7F9FC" : (dark ? "#14191d" : "#f2f3ed")',
    'root.theme.refraLight ? "Light: on"\n        : (root.theme.refraDark ? "Dark" : "Fallback")',
])
def test_qml_dead_branch_contract_rejects_reintroduced_skin_fallback(
    tmp_path: Path, expression: str,
) -> None:
    source = tmp_path / "PrismTheme.qml"
    source.write_text(f"QtObject {{\n    property string sample: {expression}\n}}\n", encoding="utf-8")
    with pytest.raises(AssertionError, match=r"Dead QML branches: PrismTheme\.qml:2"):
        _assert_qml_sources_have_no_dead_branches(tmp_path)


def test_qmllint_resolves_shared_qml_in_both_skin_scopes(tmp_path: Path) -> None:
    import PySide6

    tool = Path(PySide6.__file__).with_name("qmllint.exe" if os.name == "nt" else "qmllint")
    executable = str(tool) if tool.is_file() else shutil.which("qmllint")
    if executable is None:
        pytest.skip("qmllint is not installed")

    qml_root = tmp_path / "qml"
    shutil.copytree(host_module._DEFAULT_QML_PATH.parent, qml_root)
    # qmllint runs outside the Python host. Give it the same logical paths that
    # the host's URL interceptor resolves at runtime.
    for index in qml_root.glob("skins/*/*/qmldir"):
        for _, filename in _qml_module_entries(index):
            source = qml_root / "shared" / index.parent.name / filename
            shutil.copyfile(source, index.parent / filename)

    skin_scoped_sources = {qml_root / "shared" / name for name in ("components", "pages")}
    files = sorted(
        str(path.relative_to(qml_root))
        for path in qml_root.rglob("*.qml")
        if path.parent not in skin_scoped_sources
    )
    result = subprocess.run(
        [executable, "--json", "-", *files],
        cwd=qml_root,
        capture_output=True,
        encoding="utf-8",
        timeout=30,
    )
    assert result.returncode == 0, result.stderr or result.stdout
    diagnostics = json.loads(result.stdout)["files"]
    assert len(diagnostics) == len(files)
    unresolved = [
        (entry["filename"], warning["message"])
        for entry in diagnostics
        for warning in entry["warnings"]
        if warning["type"] == "error"
        or warning.get("id") == "import"
        or "Did you add all imports and dependencies?" in warning["message"]
    ]
    assert unresolved == []


def test_skin_qml_sources_keep_visuals_and_imports_separate() -> None:
    qml_root = host_module._DEFAULT_QML_PATH.parent
    skin_roots = {
        "prism": qml_root / "skins" / "prism",
        "dohna": qml_root / "skins" / "dohna",
    }
    visual_branch = re.compile(
        r"(?:root\.)?theme\.(?:dohna|refraStyle)\b|"
        r"prism\.(?:dohna|refraStyle)\b"
    )

    for skin, skin_root in skin_roots.items():
        other_skin = "dohna" if skin == "prism" else "prism"
        for path in skin_root.rglob("*.qml"):
            source = path.read_text(encoding="utf-8")
            assert re.search(
                rf'import\s+"[^\"]*(?:skins/)?{other_skin}(?:/|\")',
                source,
            ) is None, path.relative_to(skin_root)
            if not path.name.endswith("Theme.qml"):
                assert visual_branch.search(source) is None, path.relative_to(skin_root)
