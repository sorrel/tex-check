"""Putting a suggestion into the source: the browser view's Fix.

Only plain text is ever replaced: a span with any markup in it (a command,
a group, maths, a comment, a tie, a line break) would lose it. The text
being replaced must be where the check found it, or nothing changes. The
file is written whole through a temporary file, so a reader (Texifier
reloads within a second) never sees half of it, and it keeps its encoding
and line endings.

Texifier 1.9.33 (tested 19 December 2026) reloads a changed file silently
when it has no unsaved edits, and asks which version to keep when it has.
"""

import os
from pathlib import Path

#: Characters of source kept either side of a fix, to find it again for undo.
REACH = 40
_MARKUP = set("\\{}$%~\n\r")


class Conflict(RuntimeError):
    """The source is not as the check saw it; nothing was changed."""


def fixable(text: str) -> bool:
    return bool(text) and not _MARKUP & set(text)


def replace_at(text: str, start: int, old: str, new: str) -> str:
    if start < 0 or text[start : start + len(old)] != old:
        raise Conflict("file changed since the check")
    return text[:start] + new + text[start + len(old) :]


def around(text: str, start: int, end: int) -> tuple[str, str]:
    return text[max(0, start - REACH) : start], text[end : end + REACH]


def locate(text: str, before: str, middle: str, after: str) -> int | None:
    """Where `middle` starts, if `before + middle + after` occurs exactly once."""
    whole = before + middle + after
    first = text.find(whole)
    if first < 0 or text.find(whole, first + 1) >= 0:
        return None
    return first + len(before)


def read(path: Path) -> tuple[str, str, str]:
    """The text (newlines as \\n, as the check read it), its encoding and its newline."""
    raw = path.read_bytes()
    try:
        text, encoding = raw.decode("utf-8"), "utf-8"
    except UnicodeDecodeError:
        text, encoding = raw.decode("latin-1"), "latin-1"
    newline = "\r\n" if "\r\n" in text else "\n"
    return text.replace("\r\n", "\n").replace("\r", "\n"), encoding, newline


def write(path: Path, text: str, encoding: str, newline: str) -> None:
    temp = path.with_name(f".{path.name}.tex-check-tmp")
    try:
        mode = path.stat().st_mode & 0o7777
    except FileNotFoundError:
        mode = None
    try:
        with temp.open("w", encoding=encoding, newline=newline) as handle:
            handle.write(text)
        if mode is not None:
            temp.chmod(mode)
        os.replace(temp, path)
    finally:
        temp.unlink(missing_ok=True)
