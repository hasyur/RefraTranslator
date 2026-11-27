from __future__ import annotations

import hashlib
import threading
from collections.abc import Callable
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest

from game_screen_translator import artifact_download as downloads
from game_screen_translator import runtime_resources as resources
from game_screen_translator.translation import local_backend


class TransferError(RuntimeError):
    pass


class TransferCancelled(TransferError):
    pass


def _download(
    partial: Path,
    size: int,
    handler: Callable[[httpx.Request], httpx.Response],
    *,
    check_cancelled: Callable[[], None] = lambda: None,
    progress: downloads.ProgressCallback = lambda *_event: None,
) -> None:
    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        downloads.download_partial(
            client,
            "https://downloads.test/artifact",
            partial,
            size,
            offset=downloads.resume_offset(partial, size),
            label="fixture",
            progress=progress,
            check_cancelled=check_cancelled,
            error=TransferError,
            invalid_range="invalid range",
            invalid_response="invalid response",
            oversized="oversized response",
            report_initial=True,
        )


@pytest.mark.parametrize("respects_range", [True, False])
def test_download_resumes_or_restarts_when_server_ignores_range(
    tmp_path: Path, respects_range: bool,
) -> None:
    partial = tmp_path / "artifact.part"
    partial.write_bytes(b"abcd")
    events: list[tuple[str, str, int, int]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.headers["Range"] == "bytes=4-"
        if respects_range:
            return httpx.Response(206, headers={"Content-Range": "bytes 4-7/8"}, content=b"efgh")
        return httpx.Response(200, content=b"abcdefgh")

    _download(partial, 8, handler, progress=lambda *event: events.append(event))

    assert partial.read_bytes() == b"abcdefgh"
    assert events == [("download", "fixture", 4 if respects_range else 0, 8),
                      ("download", "fixture", 8, 8)]


def test_invalid_range_keeps_existing_partial(tmp_path: Path) -> None:
    partial = tmp_path / "artifact.part"
    partial.write_bytes(b"abcd")

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.headers["Range"] == "bytes=4-"
        return httpx.Response(206, headers={"Content-Range": "bytes 3-7/8"}, content=b"defgh")

    with pytest.raises(TransferError, match="invalid range"):
        _download(partial, 8, handler)
    assert partial.read_bytes() == b"abcd"


def test_cancelled_restart_keeps_existing_partial(tmp_path: Path) -> None:
    partial = tmp_path / "artifact.part"
    partial.write_bytes(b"abcd")
    cancel = threading.Event()

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.headers["Range"] == "bytes=4-"
        cancel.set()
        return httpx.Response(200, content=b"abcdefgh")

    def check_cancelled() -> None:
        if cancel.is_set():
            raise TransferCancelled("cancelled")

    with pytest.raises(TransferCancelled, match="^cancelled$"):
        _download(partial, 8, handler, check_cancelled=check_cancelled)
    assert partial.read_bytes() == b"abcd"


def test_oversized_response_chunk_is_not_written(tmp_path: Path) -> None:
    partial = tmp_path / "artifact.part"
    partial.write_bytes(b"abcd")

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.headers["Range"] == "bytes=4-"
        return httpx.Response(206, headers={"Content-Range": "bytes 4-7/8"}, content=b"efghi")

    with pytest.raises(TransferError, match="^oversized response$"):
        _download(partial, 8, handler)
    assert partial.read_bytes() == b"abcd"


def test_short_response_reports_incomplete_download(tmp_path: Path) -> None:
    destination = tmp_path / "artifact"

    with httpx.Client(transport=httpx.MockTransport(
        lambda _request: httpx.Response(200, content=b"abcd"),
    )) as client, pytest.raises(
        resources.OcrPreparationError, match="^fixture 下载不完整：收到 4，预期 8 字节$",
    ):
        resources._download_file(
            "https://downloads.test/artifact",
            destination,
            8,
            expected_sha256=None,
            client=client,
            progress=lambda *_event: None,
            cancel=threading.Event(),
            label="fixture",
        )

    assert not destination.exists()
    assert destination.with_suffix(".part").read_bytes() == b"abcd"


def test_partial_response_without_range_request_is_rejected(tmp_path: Path) -> None:
    partial = tmp_path / "artifact.part"

    def handler(request: httpx.Request) -> httpx.Response:
        assert "Range" not in request.headers
        return httpx.Response(206, headers={"Content-Range": "bytes 0-3/8"}, content=b"abcd")

    with pytest.raises(TransferError, match="^invalid response$"):
        _download(partial, 8, handler)
    assert not partial.exists()


def test_oversized_partial_is_removed_before_new_request(tmp_path: Path) -> None:
    partial = tmp_path / "artifact.part"
    partial.write_bytes(b"too large")

    def handler(request: httpx.Request) -> httpx.Response:
        assert "Range" not in request.headers
        assert not partial.exists()
        return httpx.Response(200, content=b"abcd")

    _download(partial, 4, handler)
    assert partial.read_bytes() == b"abcd"


@pytest.mark.parametrize("backend", ["ocr", "local_backend"])
def test_checksum_cleanup_error_has_no_checksum_exception_chain(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, backend: str,
) -> None:
    destination = tmp_path / "artifact"
    partial = destination.with_suffix(".part")
    artifact = local_backend.DownloadArtifact(
        label="fixture",
        filename=destination.name,
        url="https://downloads.test/artifact",
        size_bytes=4,
        sha256=hashlib.sha256(b"efgh").hexdigest(),
    )
    unlink_error = PermissionError("cannot remove partial")
    original_unlink = Path.unlink

    def unlink(path: Path, missing_ok: bool = False) -> None:
        if path == partial:
            raise unlink_error
        original_unlink(path, missing_ok=missing_ok)

    monkeypatch.setattr(Path, "unlink", unlink)
    with httpx.Client(transport=httpx.MockTransport(
        lambda _request: httpx.Response(200, content=b"abcd"),
    )) as client, pytest.raises(PermissionError, match="^cannot remove partial$") as caught:
        if backend == "ocr":
            resources._download_file(
                artifact.url,
                destination,
                artifact.size_bytes,
                expected_sha256=artifact.sha256,
                client=client,
                progress=lambda *_event: None,
                cancel=threading.Event(),
                label=artifact.label,
            )
        else:
            local_backend._download_artifact(
                tmp_path, artifact, client, lambda *_event: None, threading.Event(),
            )

    assert caught.value is unlink_error
    pending: list[BaseException | None] = [caught.value]
    seen: set[int] = set()
    while pending:
        error = pending.pop()
        if error is None or id(error) in seen:
            continue
        seen.add(id(error))
        assert not isinstance(error, downloads.ChecksumMismatch)
        pending.extend((error.__context__, error.__cause__))
    assert not destination.exists()
    assert partial.read_bytes() == b"abcd"


def test_cancelled_download_keeps_written_chunks_for_retry(tmp_path: Path) -> None:
    partial = tmp_path / "artifact.part"
    prefix = b"a" * (1024 * 1024)
    body = prefix + b"b"
    cancel = threading.Event()

    def check_cancelled() -> None:
        if cancel.is_set():
            raise TransferCancelled("cancelled")

    def progress(_phase: str, _label: str, completed: int, _total: int) -> None:
        if completed == len(prefix):
            cancel.set()

    with pytest.raises(TransferCancelled, match="cancelled"):
        _download(
            partial, len(body), lambda _request: httpx.Response(200, content=body),
            check_cancelled=check_cancelled, progress=progress,
        )
    assert partial.read_bytes() == prefix

    def retry(request: httpx.Request) -> httpx.Response:
        assert request.headers["Range"] == f"bytes={len(prefix)}-"
        return httpx.Response(
            206, headers={"Content-Range": f"bytes {len(prefix)}-{len(prefix)}/{len(body)}"},
            content=b"b",
        )

    _download(partial, len(body), retry)
    assert partial.read_bytes() == body


def test_hash_verification_rejects_mismatched_digest(tmp_path: Path) -> None:
    path = tmp_path / "artifact"
    path.write_bytes(b"actual")

    downloads.verify_sha256(path, hashlib.sha256(b"actual").hexdigest())
    with pytest.raises(downloads.ChecksumMismatch, match="SHA-256"):
        downloads.verify_sha256(path, hashlib.sha256(b"expected").hexdigest())


def test_streaming_hash_checks_cancellation_before_reporting_next_chunk(tmp_path: Path) -> None:
    path = tmp_path / "artifact"
    path.write_bytes(b"abcdefgh")
    completed: list[int] = []

    def check_cancelled() -> None:
        if completed:
            raise TransferCancelled("cancelled")

    with pytest.raises(TransferCancelled, match="cancelled"):
        downloads.sha256_file(
            path, chunk_size=4, check_cancelled=check_cancelled, progress=completed.append,
        )
    assert completed == [4]


@pytest.mark.parametrize("name", ["../escape", "sub/../../escape", "/absolute", "C:/file", "..\\escape"])
def test_archive_relative_path_rejects_unsafe_names(name: str) -> None:
    with pytest.raises(downloads.UnsafeArchivePath):
        downloads.archive_relative_path(name)


def test_check_free_space_rejects_insufficient_bytes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    def disk_usage(path: Path) -> SimpleNamespace:
        assert path == tmp_path
        return SimpleNamespace(free=10)

    def insufficient(free: int) -> TransferError:
        return TransferError(f"only {free} bytes available")

    monkeypatch.setattr(downloads.shutil, "disk_usage", disk_usage)

    downloads.check_free_space(tmp_path, 10, insufficient=insufficient)
    with pytest.raises(TransferError, match="only 10 bytes available"):
        downloads.check_free_space(tmp_path, 11, insufficient=insufficient)
