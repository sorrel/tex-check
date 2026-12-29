"""One check of one file: the run the terminal report, --json and the browser share.

Keeping it in one place is what makes the three views agree. In particular
the word lists are read afresh on every run, so a word added in the browser
counts at the next re-check, and the terminal sees it too.
"""

import re
from bisect import bisect_left
from collections.abc import Callable
from dataclasses import dataclass, field
from functools import cached_property
from pathlib import Path

from . import wordlists
from .checks import Settings
from .findings import Finding, Skipped
from .latex import extract
from .prose import Prose, Source


@dataclass(frozen=True)
class Options:
    """What the command line chose; the same for every run of a session."""

    dictionary: str = "en_GB-ise"
    extra_wordlists: tuple[Path, ...] = ()
    spell_bold: bool = False
    spell_capitals: bool = False
    personal_words: bool = True
    british: bool = True
    macos: bool = True


class Located:
    """A finding with its source position worked out."""

    def __init__(self, finding: Finding, prose: Prose, source: Source):
        self.finding = finding
        self.start, self.end = prose.source_span(finding.start, finding.end)
        self.line, self.col = source.line_col(self.start)
        self.end_line, self.end_col = source.line_col(self.end)
        self.text = source.text[self.start : self.end]
        #: Source offsets of the suggestions that go in elsewhere.
        self.inserts = [prose.offsets[at] for at, _ in finding.inserts]
        #: The source span the other suggestions replace, and its text.
        self.fix_start, self.fix_end = (prose.source_span(*finding.replaces) if finding.replaces
                                        else (self.start, self.end))
        self.fix_text = source.text[self.fix_start : self.fix_end]

    def where(self, path: str) -> str:
        return f"{path}:{self.line}:{self.col}"


#: Characters of context shown either side of a finding, cut back to a
#: whole word.
CONTEXT = 70
#: What an OK mark is matched on: 38 characters either side, cut to fit
#: 110 columns. Fixed, so marks already in a book's done log still match.
MATCH_CONTEXT = 38
CONTEXT_WIDTH = 110


class Printed:
    """The source as it prints: accents joined (cr\\^{e}pe → crêpe), commands
    gone, -- and ``quotes'' as dashes and curly quotes, maths left as typed,
    line breaks as " / ", a footnote as ⟨note: ...⟩ where its mark is. For
    reading extracts, never for matching."""

    _BREAKS = re.compile(r"[ \t]*\n[\s]*")
    _MARKS = (("---", "—"), ("--", "–"), ("``", "“"), ("''", "”"), ("`", "‘"))
    _CUT = "\x00"  # where the finding starts and ends, while rendering

    def __init__(self, prose: Prose, source: Source):
        self._note = [0] * len(prose.chars)
        self._spans = [(0, 0), *prose.notes]
        for number, (start, end) in enumerate(prose.notes, 1):
            self._note[start:end] = [number] * (end - start)
        self._order = sorted(range(len(prose.offsets)), key=prose.offsets.__getitem__)
        self._offsets = [prose.offsets[i] for i in self._order]
        self._chars = prose.chars
        self._src = source.text

    def parts(self, lo: int, left: int, right: int, hi: int) -> tuple[str, str, str]:
        """What source[lo:left], [left:right] and [right:hi] print as."""
        runs: list[list] = []  # [footnote or 0, first index, last index, characters]
        cuts = [left, right]
        for k in range(bisect_left(self._offsets, lo), bisect_left(self._offsets, hi)):
            i, at = self._order[k], self._offsets[k]
            char = self._chars[i]
            while cuts and at >= cuts[0]:
                cuts.pop(0)
                char = self._CUT + char
            if char[-1:] == "0" and self._src.startswith(("$", "\\("), at):  # maths, as typed
                close = "$" if self._src[at] == "$" else "\\)"
                end = self._src.find(close, at + len(close))
                char = char[:-1] + (self._src[at: end + len(close)] if end >= 0 else self._src[at:hi])
            if not runs or runs[-1][0] != self._note[i]:
                runs.append([self._note[i], i, i, []])
            runs[-1][2] = i
            runs[-1][3].append(char)
        text = "".join(self._shown(*run) for run in runs) + self._CUT * len(cuts)
        for typed, mark in self._MARKS:
            text = text.replace(typed, mark)
        text = re.sub(r"(?<=\S)  +(?=\S)", " ", text)
        before, hit, after = text.split(self._CUT, 2)
        return before.removeprefix(" / "), hit, after.removesuffix(" / ")

    def _shown(self, note: int, first: int, last: int, chars: list[str]) -> str:
        text = self._BREAKS.sub(" / ", "".join(chars))
        if not note:
            return text
        start, end = self._spans[note]
        opened = " ⟨note: " if first <= start + 1 else " ⟨note: …"
        closed = "⟩ " if last >= end - 1 else "…⟩ "
        # The finding's edges go outside the note's brackets, the breaks round it go.
        lead, text, tail = re.fullmatch(r"(\x00*)[ /]*(.*?)[ /]*(\x00*)", text, re.DOTALL).groups()
        return lead + opened + text + closed + tail


def snippet_parts(source: Source, loc: Located, width: int, reach: int = CONTEXT,
                  whole_words: bool = True,
                  printed: Printed | None = None) -> tuple[bool, str, str, str, bool]:
    """The source line around a finding, as plain text: up to `reach`
    characters either side, fewer if `width` is short.

    Returns (cut on the left, before, hit, after, cut on the right). The
    browser view uses the parts as they are; `snippet` styles them. With
    `printed`, each part is shown as it prints (`Printed`), except a
    finding that prints as nothing, or as spaces, which is shown as typed;
    and a finding that runs onto the next line is shown with that line.
    """
    line = source.line_text(loc.line)
    if printed is not None and loc.end_line == loc.line + 1:
        line += "\n" + source.line_text(loc.end_line)
    left = loc.col - 1
    right = min(len(line), left + max(1, loc.end - loc.start))
    room = max(20, (width - (right - left)) // 2)
    lo, hi = max(0, left - min(reach, room)), min(len(line), right + min(reach, room))
    if whole_words:   # no half-words at the cut edges
        if lo > 0 and not line[lo - 1].isspace() and (space := line.find(" ", lo, left)) >= 0:
            lo = space + 1
        if hi < len(line) and not line[hi].isspace() and (space := line.rfind(" ", right, hi)) >= 0:
            hi = space
    before, hit, after = line[lo:left], line[left:right], line[right:hi]
    if printed is not None:
        base = loc.start - left  # the line's offset in the source
        before, shown, after = printed.parts(base + lo, base + left, base + right, base + hi)
        if shown.strip():
            hit = shown
    if not hit.strip():  # make whitespace visible
        hit = hit.replace(" ", "␣").replace("\t", "⇥")
    before, hit, after = (part.replace("\t", " ") for part in (before, hit, after))
    return lo > 0, before, hit, after, hi < len(line)


def context_of(source: Source, loc: Located) -> str:
    """The context around a finding, with the finding bracketed: what an
    OK mark is matched on. The brackets tell apart two uses of a word on
    one short line, whose windows would otherwise be the same text."""
    _, before, hit, after, _ = snippet_parts(source, loc, CONTEXT_WIDTH, MATCH_CONTEXT,
                                             whole_words=False)
    return f"{before}[[{hit}]]{after}"


@dataclass
class Run:
    """A file, as read, and what each stage made of it.

    `results` pairs each stage module with its findings, or with a string
    saying why it was skipped (aspell missing, say).
    """

    path: Path
    source: Source
    prose: Prose
    results: list[tuple[object, list[Finding] | str]]
    stats: dict = field(default_factory=dict)

    @cached_property
    def printed(self) -> Printed:
        return Printed(self.prose, self.source)


def read(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8")
    except UnicodeDecodeError:
        return path.read_text(encoding="latin-1")


def settings_for(path: Path, options: Options, gazetteer: set[str] | None) -> Settings:
    pdf = path.with_suffix(".pdf")  # the typeset book, for the layout checks
    lists = [wordlists.book_file(path)]
    if options.personal_words:
        lists.append(wordlists.personal_file())
    return Settings(
        dictionary=options.dictionary,
        wordlists=[f for f in lists if f.is_file()] + list(options.extra_wordlists),
        spell_bold_names=options.spell_bold,
        spell_capitals=options.spell_capitals,
        places=gazetteer,
        british=options.british,
        macos=options.macos,
        pdf=pdf if pdf.is_file() else None,
        pdf_stale=pdf.is_file() and pdf.stat().st_mtime < path.stat().st_mtime,
    )


def check_file(path: Path, stages: list, options: Options, gazetteer: set[str] | None,
               progress: Callable[[str], None] | None = None) -> Run:
    """Read `path` and run `stages` over it. Raises OSError if it cannot be read.

    `progress` is told each step as it starts (see progress.py).
    """
    say = progress or (lambda _: None)
    say(f"Reading {path.name}")
    source = Source(read(path), str(path))
    prose = extract(source.text)
    settings = settings_for(path, options, gazetteer)
    settings.progress = say
    results: list[tuple[object, list[Finding] | str]] = []
    for stage in stages:
        say(stage.TITLE)
        try:
            results.append((stage, stage.run(prose, settings)))
        except Skipped as err:
            results.append((stage, str(err)))
    return Run(path, source, prose, results, settings.stats)
