"""Source windows for the model, built from the frames of a Python traceback.

A traceback shows the failing line but not the code around it or its real
indentation, so a diff written from it rarely applies. This module finds the repo
file behind each frame and cuts a numbered window around the failing line.

It is pure logic: no network and no database. The caller passes in how to list
repo paths, how to read a file and whether a path may be read.
"""

import logging
import re
from collections.abc import Callable, Collection, Sequence
from dataclasses import dataclass

from src.integrations.patch_utils import PatchRejected, normalize_repo_path

logger = logging.getLogger(__name__)

# One frame of a Python traceback: File "/app/src/core/envparse.py", line 51, in env_int
_FRAME = re.compile(r'File "([^"]+)", line (\d+)')

# Frames from libraries and the interpreter are not the project's own code.
_NOT_PROJECT = ("site-packages/", "dist-packages/", "node_modules/", "/lib/python")


@dataclass(frozen=True)
class Frame:
    path: str
    line: int


@dataclass(frozen=True)
class CodeContextLimits:
    window_lines: int = 30
    max_frames: int = 3
    max_bytes: int = 16384


@dataclass(frozen=True)
class WindowInfo:
    """What was cut from one file, for the audit log (never the code itself)."""

    path: str
    first_line: int
    last_line: int
    size_bytes: int


@dataclass(frozen=True)
class CodeContext:
    text: str
    windows: tuple[WindowInfo, ...]
    dropped_frames: int


def parse_frames(stacktrace: str) -> list[Frame]:
    """Return the project frames of a Python traceback, innermost first."""
    frames: list[Frame] = []
    for match in _FRAME.finditer(stacktrace or ""):
        path = match.group(1)
        if path.startswith("<") or any(marker in path for marker in _NOT_PROJECT):
            continue
        frame = Frame(path=path, line=int(match.group(2)))
        if frame not in frames:
            frames.append(frame)
    frames.reverse()
    return frames


def _clean(path: str) -> str | None:
    try:
        return normalize_repo_path(path)
    except PatchRejected:
        return None


def map_path(
    raw: str,
    prefixes: Sequence[str],
    list_paths: Callable[[], Collection[str] | None] | None = None,
) -> str | None:
    """Turn a path from a traceback into a repo-relative path, or None.

    A configured prefix is tried first. Without one, the tail of the traceback
    path is matched against the repo file list, and only a single match counts.
    """
    for prefix in prefixes:
        if not prefix.strip():
            continue
        base = prefix if prefix.endswith("/") else prefix + "/"
        if raw.startswith(base):
            return _clean(raw[len(base) :])
    if list_paths is None:
        return None
    paths = list_paths()
    if not paths:
        return None
    parts = [part for part in raw.split("/") if part]
    for size in range(len(parts), 0, -1):
        tail = "/".join(parts[-size:])
        matches = [p for p in paths if p == tail or p.endswith("/" + tail)]
        if matches:
            return matches[0] if len(matches) == 1 else None
    return None


def build_window(text: str, line: int, radius: int) -> tuple[str, int, int] | None:
    """Cut numbered lines around one line, exactly as they are in the file.

    Each row is a marker (">" for the failing line), the line number, "| " and
    the file line unchanged, so the indentation is the real one.
    """
    lines = text.replace("\r\n", "\n").split("\n")
    if lines and lines[-1] == "" and text.endswith("\n"):
        lines.pop()
    if line < 1 or line > len(lines):
        return None
    first = max(1, line - radius)
    last = min(len(lines), line + radius)
    width = len(str(last))
    rows = [
        f"{'>' if n == line else ' '}{n:>{width}}| {lines[n - 1]}" for n in range(first, last + 1)
    ]
    return "\n".join(rows), first, last


def build_code_context(
    stacktrace: str,
    *,
    prefixes: Sequence[str],
    is_readable: Callable[[str], bool],
    read_file: Callable[[str], str | None],
    list_paths: Callable[[], Collection[str] | None] | None = None,
    limits: CodeContextLimits | None = None,
) -> CodeContext | None:
    """Build windows for the innermost project frames, or None when nothing is usable.

    A frame is skipped when its path cannot be mapped, the policy does not allow
    reading it, the file cannot be read or the line is outside the file. Frames
    are taken innermost first. A window is never cut to fit: when the next one
    does not fit in max_bytes, it and every outer frame are dropped.
    """
    limits = limits or CodeContextLimits()
    cache: dict[str, str | None] = {}
    blocks: list[str] = []
    windows: list[WindowInfo] = []
    used = 0
    dropped = 0
    for frame in parse_frames(stacktrace)[: limits.max_frames * 2]:
        if len(windows) >= limits.max_frames:
            break
        path = map_path(frame.path, prefixes, list_paths)
        if path is None or not is_readable(path):
            continue
        if path not in cache:
            cache[path] = read_file(path)
        source = cache[path]
        if source is None:
            continue
        built = build_window(source, frame.line, limits.window_lines)
        if built is None:
            continue
        body, first, last = built
        block = f"# {path}, lines {first} to {last}\n{body}"
        size = len(block.encode("utf-8"))
        if used + size > limits.max_bytes:
            dropped += 1
            break
        used += size
        blocks.append(block)
        windows.append(WindowInfo(path=path, first_line=first, last_line=last, size_bytes=size))
    if dropped:
        logger.info("Code context: %d frame(s) dropped, size cap reached", dropped)
    if not windows:
        return None
    return CodeContext(text="\n\n".join(blocks), windows=tuple(windows), dropped_frames=dropped)


def parse_csv(raw: str) -> tuple[str, ...]:
    """Split a comma separated env value into trimmed, non empty items."""
    return tuple(item.strip() for item in (raw or "").split(",") if item.strip())


def parse_source_pairs(raw: str) -> frozenset[tuple[str, str]]:
    """Read "account_id/source_name" items. A malformed item is ignored (fail closed)."""
    pairs: set[tuple[str, str]] = set()
    for item in parse_csv(raw):
        account_id, sep, name = item.partition("/")
        account_id, name = account_id.strip(), name.strip()
        if sep and account_id and name:
            pairs.add((account_id, name))
    return frozenset(pairs)
