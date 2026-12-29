"""The browser view's state, held in memory for the life of the process.

Findings are addressed by opaque ids, made afresh at every check (the
mail-triage pattern). A page left open across a re-check therefore cannot
name a finding by an old position and open Texifier at the wrong line: its
ids are simply unknown, and the page is told to reload.

What is persisted lives beside the book: words added to a list, fixes in
the .tex itself, and every action (OK, add, fix, undo) in the done log (see donelog), which is also where
OK marks are read from.
"""

import secrets
import threading
import time
from collections.abc import Callable
from datetime import datetime
from pathlib import Path

from .. import donelog, fixes, wordlists
from ..checks import punctuation
from ..differences import describe, marked
from ..groups import Group, Item, group_findings
from ..opener import open_at
from ..run import (
    Located,
    Options,
    Run,
    check_file,
    context_of,
    snippet_parts,
)
from .watcher import Debouncer, Watcher

SCOPES = ("book", "personal")
WRAPS = 1_000   # a width no extract reaches


class StaleId(LookupError):
    """An id from an earlier check, or one never issued."""


class Session:
    def __init__(self, path: Path, stages: list, options: Options, gazetteer: set[str] | None,
                 opener: Callable[..., str | None] = open_at,
                 clock: Callable[[], float] = time.monotonic,
                 progress: Callable[[str], None] | None = None):
        self.path = path
        self.stages = stages
        self.options = options
        self.gazetteer = gazetteer
        self.opener = opener
        self.clock = clock
        self.version = 0
        self.error: str | None = None
        self.checking = False
        #: The step a re-check is on, and when it started, for the page.
        self._step: tuple[str, float] | None = None
        #: Every word added this session, in order. A check notes how many
        #: there were when it started, and drops any added while it ran:
        #: it read the lists before they were written.
        self._added: list[str] = []
        #: The .tex as it should be on disk: as checked, plus this session's
        #: fixes since. None after a check that read it mid-fix.
        self._expected: str | None = None
        #: Each fix since the check: (end of the text it replaced, in the
        #: checked text's offsets; change in length), to move later uses.
        self._shifts: list[tuple[int, int]] = []
        #: Fixes this session, until undone or found lost: entry id ->
        #: [(fingerprint, line), ...]. Watched at every check, since Texifier may
        #: save its own version long after the fix.
        self._pending: dict[str, list[tuple[donelog.Fingerprint, int]]] = {}
        #: Fixes and undone fixes written, to tell a check that one ran meanwhile.
        self._fixes = 0
        #: Lines of fixes the last check found undone (Texifier kept its own).
        self.lost: list[int] = []
        self._lock = threading.Lock()  # guards the findings below
        self._check_lock = threading.Lock()  # one check at a time
        # An unreadable file at start-up is the caller's to report. `progress`
        # shows this first check on the terminal; later ones show on the page.
        self._check(progress)
        self.watcher = Watcher(self._watched, Debouncer(clock=clock), self.recheck)

    def _watched(self) -> list[Path]:
        # The PDF too: typesetting again changes the layout findings.
        return [self.path, self.path.with_suffix(".pdf"), wordlists.book_file(self.path),
                wordlists.personal_file()]

    # ── checking ────────────────────────────────────────────────────────────

    @property
    def log(self) -> Path:
        return donelog.log_file(self.path)

    def _check(self, progress: Callable[[str], None] | None = None) -> None:
        added_before = len(self._added)
        with self._lock:
            pending = dict(self._pending)
            fixes_before = self._fixes
        run = check_file(self.path, self.stages, self.options, self.gazetteer, progress)
        self._publish(run, late=None, fixes_before=fixes_before, pending=pending,
                      added_before=added_before)

    def _publish(self, run: Run, late: set[str] | None = frozenset(),
                 fixes_before: int | None = None, pending: dict | None = None,
                 added_before: int = 0) -> None:
        """Group a run's findings, leave out OK marks, and issue fresh ids.

        OK marks are read here, after the check, so one made while it ran
        still counts. After a check (`fixes_before` given) the fix
        bookkeeping is reset in the same locked step as the new version, so
        the page and a Fix never see the one without the other.
        """
        groups = group_findings(run, ok=donelog.ok_marks(self.log))
        if late is None:
            with self._lock:
                late = set(self._added[added_before:])
        if late:
            for group in groups:
                group.items = [i for i in group.items if not (i.word and _same(i.word) in late)]
        items = {secrets.token_urlsafe(9): item for group in groups for item in group.items}
        uses: dict[str, Located] = {}
        use_item: dict[str, Item] = {}
        for item in items.values():
            for use in item.uses:
                key = secrets.token_urlsafe(9)
                uses[key] = use
                use_item[key] = item
        found = set()
        if fixes_before is not None:
            found = {(item.stage, use.text, context_of(run.source, use))
                     for group in groups for item in group.items for use in item.uses}
        with self._lock:
            if fixes_before is not None:
                lost = [(key, line) for key, places in (pending or {}).items()
                        for fp, line in places if fp in found and key in self._pending]
                self.lost = sorted({line for _, line in lost})
                for key in {key for key, _ in lost}:  # reported once
                    del self._pending[key]
                # A fix made while this check ran is not in what it read.
                current = fixes_before == self._fixes
                self._expected = run.source.text if current else None
                self._shifts = []
            self._use_item: dict[str, Item] = use_item
            self._run: Run = run
            self._groups: list[Group] = groups
            self._items: dict[str, Item] = items
            self._item_ids = {id(item): key for key, item in items.items()}
            self._uses: dict[str, Located] = uses
            self._use_ids = {id(use): key for key, use in uses.items()}
            self.version += 1
            self.checked_at = datetime.now().strftime("%H:%M")

    def recheck(self) -> None:
        """Check the file again. On failure, keep the findings and say why."""
        self.watcher.debouncer.cancel()
        with self._check_lock:
            self.checking = True
            try:
                self._check(self._note_step)
                self.error = None
            except Exception as err:  # shown on the page, never fatal
                self.error = f"could not check {self.path.name}: {err}"
            finally:
                self.checking = False
                self._step = None

    def _note_step(self, text: str) -> None:
        self._step = (text, self.clock())

    # ── what the page is told ───────────────────────────────────────────────

    def status(self) -> dict:
        left = self.watcher.debouncer.seconds_left()
        state = "checking" if self.checking else "waiting" if left is not None else "idle"
        step = self._step if self.checking else None
        return {
            "version": self.version,
            "state": state,
            "seconds_left": None if left is None else round(left),
            "error": self.error,
            # What a re-check is doing, and for how long (a first read of a
            # PDF takes a minute or two).
            "step": step and step[0],
            "step_seconds": step and round(self.clock() - step[1]),
            "lost": self.lost,
        }

    def findings(self) -> dict:
        with self._lock:
            return {
                "version": self.version,
                "file": self.path.name,
                "checked_at": self.checked_at,
                "groups": [self._group_payload(group) for group in self._groups],
            }

    def _group_payload(self, group: Group) -> dict:
        return {
            "key": group.key, "title": group.title, "blurb": group.blurb,
            "skipped": group.skipped, "count": len(group.items), "section": group.section,
            "items": [self._item_payload(item) for item in group.items],
        }

    def _item_payload(self, item: Item) -> dict:
        return {
            "id": self._item_ids[id(item)], "word": item.word, "message": item.message,
            "note": item.note, "reason": item.reason, "addable": item.addable,
            "bulk": _in_bulk(item),
            "suggestions": [_suggestion(item.word, s) for s in item.suggestions]
            if item.word else item.suggestions,
            "uses": [self._use_payload(use) for use in item.uses],
        }

    def _use_payload(self, use: Located) -> dict:
        # The browser wraps, so the reach alone limits it, not a width.
        labels = [label for _, label in use.finding.inserts]
        count = len(self._use_item[self._use_ids[id(use)]].suggestions)
        cut_left, before, hit, after, cut_right = snippet_parts(self._run.source, use, WRAPS,
                                                                printed=self._run.printed)
        return {
            "id": self._use_ids[id(use)], "line": use.line, "col": use.col,
            "fixable": bool(self._use_item[self._use_ids[id(use)]].suggestions)
            and fixes.fixable(use.fix_text),
            "before": before, "hit": hit, "after": after,
            # What to call each suggestion that goes in elsewhere ("left)").
            "labels": labels + [None] * (count - len(labels)),
            "cut_left": cut_left, "cut_right": cut_right,
        }

    # ── acting ──────────────────────────────────────────────────────────────

    def open(self, use_id: str) -> str | None:
        """Open Texifier at a use. Returns None, or why it could not.

        The phrase to find is taken from the text that was checked, so an
        edit since then cannot send Texifier to the wrong place.
        """
        with self._lock:
            use = self._uses.get(use_id)
        if use is None:
            raise StaleId(use_id)
        return self.opener(self.path, use.line, use.col, text=self._run.source.text)

    def add_word(self, item_id: str, scope: str) -> list[str]:
        """Add an item's word to the book's or the personal list.

        Every item with that word leaves the page at once, without waiting
        for a re-check. Returns their ids.
        """
        if scope not in SCOPES:
            raise ValueError(f"unknown word list {scope!r}")
        with self._lock:
            item = self._items.get(item_id)
            if item is None:
                raise StaleId(item_id)
            if not item.word:
                raise ValueError("only misspelt words can go in a word list")
            if not item.addable:
                raise ValueError(f"“{item.word}” is a command missing its backslash, not a word")
            target = wordlists.book_file(self.path) if scope == "book" else wordlists.personal_file()
            added = wordlists.append_word(target, item.word)
            self._record(scope, item, item.uses[0], added=added)
            same = _same(item.word)
            self._added.append(same)
            removed = []
            for group in self._groups:
                keep = []
                for other in group.items:
                    if other.word and _same(other.word) == same:
                        removed.append(self._item_ids[id(other)])
                    else:
                        keep.append(other)
                group.items = keep
            self.watcher.rebaseline(target)
        return removed


    def _record(self, action: str, item: Item, use: Located, added: bool = True) -> donelog.Entry:
        return donelog.record(
            self.log, action=action, stage=item.stage, word=item.word,
            message=item.message, text=use.text, context=context_of(self._run.source, use),
            line=use.line, added=added,
        )

    def ok(self, use_id: str) -> None:
        """Mark one use OK: it leaves the page at once and is logged."""
        with self._lock:
            use = self._uses.get(use_id)
            item = self._use_item.get(use_id)
            if use is None or item is None:
                raise StaleId(use_id)
            self._record("ok", item, use)
            self._drop(item, use)

    def _drop(self, item: Item, use: Located) -> None:
        """Take one use off the page (the lock held)."""
        item.uses = [u for u in item.uses if u is not use]
        for group in self._groups:
            if item in group.items:
                group.hidden += 1
                if not item.uses:
                    group.items = [i for i in group.items if i is not item]

    def fix(self, use_id: str, choice: int) -> None:
        """Put suggestion `choice` into the .tex in place of one use.

        Only if the file is as this session left it (as checked, plus its
        own fixes): otherwise fixes.Conflict, and nothing changes. The use
        leaves the page; a re-check follows after the usual wait.
        """
        with self._lock:
            use = self._uses.get(use_id)
            item = self._use_item.get(use_id)
            if use is None or item is None:
                raise StaleId(use_id)
            if not 0 <= choice < len(item.suggestions):
                raise ValueError("no such suggestion")
            if not fixes.fixable(use.fix_text):
                raise ValueError("not plain text here: fix it in Texifier")
            at = use.inserts[choice] if choice < len(use.inserts) else None
            self._write([(item, use, item.suggestions[choice])], insert_at=at)

    def fix_all(self, version: int) -> list[str]:
        """Put one space for every double space listed, in one save and one
        log entry. Returns the ids of the uses fixed.

        `version` is the check the page was drawn from. Refused as `fix` is.
        """
        with self._lock:
            if version != self.version:
                raise StaleId(str(version))
            changes = [(item, use, item.suggestions[0])
                       for group in self._groups for item in group.items if _in_bulk(item)
                       for use in item.uses if fixes.fixable(use.fix_text)]
            if not changes:
                raise ValueError("no double spaces to fix")
            self._write(changes, bulk=True)
            return [self._use_ids[id(use)] for _, use, _ in changes]

    def _write(self, changes: list[tuple[Item, Located, str]], bulk: bool = False,
               insert_at: int | None = None) -> None:
        """Make each (item, use, new text) change in the .tex and log it: all
        of them or none (the lock held). `bulk` logs them as one entry. With
        `insert_at`, the one change goes in there and replaces nothing."""
        text, encoding, newline = fixes.read(self.path)
        if self._expected is None or text != self._expected:
            raise fixes.Conflict("file changed since the check; re-check first")
        changes = sorted(changes, key=lambda change: change[1].fix_start)
        # (start, end, text) of what each change replaces, as checked.
        spans = ([(use.fix_start, use.fix_end, use.fix_text) for _, use, _ in changes]
                 if insert_at is None else [(insert_at, insert_at, "")])
        starts = [at + sum(delta for end, delta in self._shifts if end <= at) for at, _, _ in spans]
        fixed = text
        for (_, _, new), (_, _, old), start in reversed(list(zip(changes, spans, starts, strict=True))):
            fixed = fixes.replace_at(fixed, start, old, new)
        places, moved = [], 0  # where each change is in the fixed text
        for (_, use, new), (_, _, old), start in zip(changes, spans, starts, strict=True):
            at = start + moved
            before, after = fixes.around(fixed, at, at + len(new))
            places.append({"text": old, "before": before, "after": after,
                           "start": at, "line": use.line})
            moved += len(new) - len(old)
        contexts = [context_of(self._run.source, use) for _, use, _ in changes]
        item, _, new = changes[0]
        details = ({"action": "fix-all", "line": places[0]["line"], "places": places} if bulk
                   else {"action": "fix", "context": contexts[0], **places[0]})
        fixes.write(self.path, fixed, encoding, newline)
        try:
            entry = donelog.record(self.log, stage=item.stage, word=item.word,
                                   message=item.message, replacement=new, **details)
        except Exception:  # unlogged means not undoable: take it back
            fixes.write(self.path, text, encoding, newline)
            self.watcher.rebaseline(self.path)
            raise
        self._expected = fixed
        self._shifts += [(end, len(new) - len(old))
                         for (_, _, new), (_, end, old) in zip(changes, spans, strict=True)]
        self._fixes += 1
        self._pending[entry.id] = [((item.stage, use.text, context), use.line)
                                   for (item, use, _), context in zip(changes, contexts, strict=True)]
        for item, use, _ in changes:
            self._drop(item, use)
        self.watcher.rebaseline(self.path)
        self.watcher.debouncer.touch()

    def done(self) -> list[dict]:
        """Every action, newest first, with whether it has been undone."""
        entries = donelog.entries(self.log)
        gone = donelog.undone(entries)
        return [
            {"id": e.id, "at": e.at, "action": e.action, "word": e.word,
             "message": e.message, "text": e.text, "replacement": e.replacement,
             "line": e.line, "lines": sorted({p["line"] for p in e.places}),
             "places": len(e.places), "undone": e.id in gone}
            for e in reversed(entries) if e.action != "undo"
        ]

    def undo(self, entry_id: str) -> None:
        """Undo one action. Raises KeyError for an unknown entry; twice is harmless.

        An OK comes back at once. A fix is found again by the text either
        side of it and put back (ValueError, and nothing changes, if it is
        not there exactly once), then re-checked. An add takes the word out of its list (only
        if this add put it there) and re-checks, since the word is unknown again.
        """
        entries = donelog.entries(self.log)
        entry = next((e for e in entries if e.id == entry_id and e.action != "undo"), None)
        if entry is None:
            raise KeyError(entry_id)
        if entry.id in donelog.undone(entries):
            return
        if entry.action in ("fix", "fix-all"):
            self._undo_fix(entry)
            return
        donelog.record(self.log, action="undo", target=entry.id)
        if entry.action == "ok":
            with self._check_lock:
                self._publish(self._run)
            return
        if entry.added and entry.word:
            target = wordlists.book_file(self.path) if entry.action == "book" else wordlists.personal_file()
            wordlists.remove_word(target, entry.word)
            self.watcher.rebaseline(target)
        self.recheck()


    def _undo_fix(self, entry: donelog.Entry) -> None:
        with self._lock:
            text, encoding, newline = fixes.read(self.path)
            places = entry.places or [{"text": entry.text, "before": entry.before,
                                       "after": entry.after, "start": entry.start}]
            found = {at: place["text"] for place in places
                     if (at := _place_now(text, place, entry.replacement)) is not None}
            if missing := len(places) - len(found):
                what = (f"{missing} of the {len(places)} places" if entry.places
                        else f"“{entry.replacement}”" if entry.replacement.strip() else "the place")
                raise ValueError(f"cannot find {what} as fixed; changed nothing")
            for at in sorted(found, reverse=True):
                text = fixes.replace_at(text, at, entry.replacement, found[at])
            fixes.write(self.path, text, encoding, newline)
            self._fixes += 1
            self._pending.pop(entry.id, None)
            donelog.record(self.log, action="undo", target=entry.id)
            self.watcher.rebaseline(self.path)
        self.recheck()


def _in_bulk(item: Item) -> bool:
    """Whether "Fix all" covers this: double spaces only, as the fix never
    needs judgement and prints the same."""
    return item.stage == punctuation.NAME and item.message == punctuation.DOUBLE


def _place_now(text: str, place: dict, replacement: str) -> int | None:
    """Where a fix is now: where it was made, or else found by its context."""
    start, before = place["start"], place["before"]
    whole = before + replacement + place["after"]
    if start >= 0 and text[max(0, start - len(before)):].startswith(whole):
        return start
    return fixes.locate_fix(text, before, replacement, place["after"])


def _suggestion(word: str, suggestion: str) -> dict:
    """A suggestion with its changed letters marked and its difference in words."""
    return {
        "text": suggestion,
        "parts": [[text, changed] for text, changed in marked(word, suggestion)],
        "difference": describe(word, suggestion),
    }


def _same(word: str) -> str:
    """A word as the word lists compare it."""
    return wordlists.normalise(word).lower()
