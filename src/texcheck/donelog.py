"""The action log beside each book: every OK mark, word-list add and fix.

`tex-check-done.jsonl` holds one JSON object per line, appended and never
rewritten. It is the single record of what was decided, so the OK marks
are read from it and can never disagree with the history; and a wrong
button press can always be found again and undone. Undo is an entry too
(`{"action": "undo", "target": id}`), so the history stays whole.

Its first line says what the file is (`{"about": ...}`, written when the
log is created): JSON has no comments, and `entries` skips any line that is
not an entry.

An OK mark covers one place: it matches a finding by stage, flagged text
and the source-line context around it, never by line number, so it
survives edits elsewhere and lapses if that sentence is rewritten. Two
identical sentences share a mark, which is the price of not using lines.
"""

import json
import secrets
from dataclasses import asdict, dataclass, field, fields
from datetime import datetime
from pathlib import Path

LOG_NAME = "tex-check-done.jsonl"

#: The first line of every log: what it is, for anyone who opens it.
ABOUT = (
    "tex-check's record of decisions about the .tex file beside it, written by "
    "tex-check --web: 'ok' marks a finding as fine (matched on stage, text and "
    "the context around it, so it survives edits elsewhere); 'book' and "
    "'personal' add a word to a word list; 'fix' changed 'text' to "
    "'replacement' in the .tex, between 'before' and 'after'; 'fix-all' did so at "
    "every one of its 'places'; 'undo' cancels the entry named in "
    "'target'. Append-only: one JSON object per line, oldest first. Deleting "
    "this file brings every OK-marked finding back; words stay in the lists."
)

#: What an OK mark is matched on.
Fingerprint = tuple[str, str, str]


@dataclass(frozen=True)
class Entry:
    id: str
    at: str
    action: str  # "ok", "book", "personal", "fix", "fix-all" or "undo"
    stage: str = ""
    word: str | None = None
    message: str = ""
    text: str = ""
    context: str = ""
    line: int = 0
    target: str = ""  # for "undo": the entry undone
    added: bool = True  # for adds: whether the word was new to the list
    # For "fix": what `text` became, the source either side, and where.
    replacement: str = ""
    before: str = ""
    after: str = ""
    start: int = -1
    # For "fix-all": each place's text, before, after, start and line.
    places: list[dict] = field(default_factory=list)


_FIELDS = {f.name for f in fields(Entry)}


def log_file(tex: Path) -> Path:
    return tex.parent / LOG_NAME


def fingerprint(stage: str, text: str, context: str) -> Fingerprint:
    return (stage, text, context)


def about_line(created: str = "") -> str:
    created = created or datetime.now().isoformat(timespec="minutes")
    return json.dumps({"about": ABOUT, "created": created}, ensure_ascii=False) + "\n"


def describe(path: Path) -> bool:
    """Put the about line first in an existing log that lacks one. True if changed."""
    if not path.is_file():
        return False
    text = path.read_text(encoding="utf-8")
    if text.startswith('{"about"'):
        return False
    first = entries(path)
    path.write_text(about_line(first[0].at if first else "") + text, encoding="utf-8")
    return True


def record(path: Path, **values) -> Entry:
    """Append an entry and return it; a new log starts with its about line."""
    entry = Entry(
        id=secrets.token_urlsafe(9),
        at=datetime.now().isoformat(timespec="minutes"),
        **values,
    )
    data = asdict(entry)
    if not entry.places:
        del data["places"]
    with path.open("a", encoding="utf-8") as handle:
        if handle.tell() == 0:
            handle.write(about_line())
        handle.write(json.dumps(data, ensure_ascii=False) + "\n")
    return entry


def entries(path: Path) -> list[Entry]:
    """Every readable entry, oldest first. Lines that are not an entry are skipped."""
    if not path.is_file():
        return []
    out = []
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        try:
            data = json.loads(line)
        except json.JSONDecodeError:
            continue
        if not isinstance(data, dict) or "id" not in data or "action" not in data:
            continue
        try:
            out.append(Entry(**{k: v for k, v in data.items() if k in _FIELDS}))
        except TypeError:
            continue
    return out


def undone(all_entries: list[Entry]) -> set[str]:
    return {e.target for e in all_entries if e.action == "undo"}


def ok_marks(path: Path) -> set[Fingerprint]:
    """The places marked OK and not since undone."""
    all_entries = entries(path)
    gone = undone(all_entries)
    return {
        fingerprint(e.stage, e.text, e.context)
        for e in all_entries
        if e.action == "ok" and e.id not in gone
    }
