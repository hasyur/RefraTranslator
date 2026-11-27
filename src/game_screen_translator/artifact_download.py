"""Shared checks and streaming I/O for downloadable artifacts."""

from __future__ import annotations

import hashlib
import re
import shutil
import time
from collections.abc import Callable
from pathlib import Path, PurePosixPath

import httpx


STRICT_CONTENT_RANGE = re.compile(r"^bytes (\d+)-(\d+)/(\d+)$")
_CHUNK_SIZE = 1024 * 1024

ProgressCallback = Callable[[str, str, int, int], None]


class ChecksumMismatch(ValueError):
    """The file's SHA-256 digest differs from the expected digest."""


class UnsafeArchivePath(ValueError):
    """An archive member has an unsafe relative path."""


def sha256_file(
    path: Path,
    *,
    chunk_size: int = _CHUNK_SIZE,
    check_cancelled: Callable[[], None] | None = None,
    progress: Callable[[int], None] | None = None,
) -> str:
    digest = hashlib.sha256()
    completed = 0
    with path.open("rb") as handle:
        while chunk := handle.read(chunk_size):
            if check_cancelled is not None:
                check_cancelled()
            digest.update(chunk)
            if progress is not None:
                completed += len(chunk)
                progress(completed)
    return digest.hexdigest()


def verify_sha256(
    path: Path,
    expected: str,
    *,
    hash_file: Callable[[Path], str] = sha256_file,
) -> None:
    actual = hash_file(path)
    if actual != expected:
        raise ChecksumMismatch(f"{path}: expected SHA-256 {expected}, got {actual}")


def parse_content_range(
    value: str,
    *,
    strict_pattern: re.Pattern[str] | None = None,
) -> tuple[int, int, int] | None:
    if strict_pattern is not None:
        match = strict_pattern.fullmatch(value)
        if match is None:
            return None
        start, end, total = match.groups()
        return int(start), int(end), int(total)

    if not value.startswith("bytes "):
        return None
    try:
        interval, total = value[6:].split("/", 1)
        start, end = interval.split("-", 1)
        return int(start), int(end), int(total)
    except ValueError:
        return None


def resume_offset(partial: Path, expected_size: int) -> int:
    try:
        offset = partial.stat().st_size
    except OSError:
        offset = 0
    if 0 <= offset <= expected_size:
        return offset
    partial.unlink(missing_ok=True)
    return 0


def download_partial(
    client: httpx.Client,
    url: str,
    partial: Path,
    expected_size: int,
    *,
    offset: int,
    label: str,
    progress: ProgressCallback,
    check_cancelled: Callable[[], None],
    error: type[RuntimeError],
    invalid_range: str,
    invalid_response: str,
    oversized: str,
    parse_range: Callable[[str], tuple[int, int, int] | None] = parse_content_range,
    report_initial: bool = False,
) -> None:
    """Stream one request to a partial file, retaining it on interruption."""
    headers = {"Range": f"bytes={offset}-"} if offset else {}
    try:
        with client.stream("GET", url, headers=headers) as response:
            if offset and response.status_code == 206:
                content_range = parse_range(response.headers.get("Content-Range", ""))
                if content_range != (offset, expected_size - 1, expected_size):
                    raise error(invalid_range)
                mode = "ab"
            elif response.status_code == 200:
                offset = 0
                mode = "wb"
                check_cancelled()
            else:
                response.raise_for_status()
                raise error(invalid_response)

            with partial.open(mode) as handle:
                completed = offset
                if report_initial:
                    progress("download", label, completed, expected_size)
                last_reported = 0.0
                for chunk in response.iter_bytes(chunk_size=_CHUNK_SIZE):
                    check_cancelled()
                    completed += len(chunk)
                    if completed > expected_size:
                        raise error(oversized)
                    handle.write(chunk)
                    now = time.monotonic()
                    if now - last_reported >= 0.1 or completed == expected_size:
                        progress("download", label, completed, expected_size)
                        last_reported = now
    except error:
        raise
    except (httpx.HTTPError, OSError) as exc:
        raise error(f"下载 {label} 失败：{exc}") from exc


def check_free_space(
    path: Path,
    required_bytes: int,
    *,
    insufficient: Callable[[int], RuntimeError],
) -> None:
    free = shutil.disk_usage(path).free
    if free < required_bytes:
        raise insufficient(free)


def archive_relative_path(name: str, *, reject_backslash: bool = True) -> Path:
    relative = PurePosixPath(name)
    if (
        relative.is_absolute()
        or ".." in relative.parts
        or any(":" in part for part in relative.parts)
        or (reject_backslash and "\\" in name)
    ):
        raise UnsafeArchivePath(name)
    return Path(*relative.parts)
