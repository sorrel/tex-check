"""The layout problems on typeset pages: headings at the foot of a page,
part pages on the left or with a blank page after, a paragraph's last line alone at the top of a page
or its first line alone at the foot, runts, lone "I"s and stacks.

Each page is measured once (`_Page`), then each kind of problem has its
own short pass over its lines.
"""

from collections import Counter
from dataclasses import dataclass
from itertools import pairwise

from ...pdfwords import Line, Word
from .words import body, key, shown

#: Lone "I"s at line edges in one paragraph that are too many. Ones in
#: separate paragraphs are fine, however many (asked for 27 December 2026).
PARAGRAPH_I = 2
#: How far short of the right margin, in points, a line must end to close a paragraph.
SHORT_OF_MARGIN = 15.0
#: "Directly above": the two words start within this many points of each
#: other, so the letters line up exactly (asked for 27 December 2026). Left
#: edges, not centres: a comma after one of them does not matter.
ABOVE_POINTS = 0.5
#: Stacks: the same word on several lines running, each word's centre at
#: most this share of the word's width from the one above (1.0 is "the two
#: overlap"). Askew counts (asked for 24 November 2026): three of a word
#: down a page catch the eye even at an angle, four more so. On the test
#: book three high: 1.0 gave 46, 0.75 gives 26; four high at 1.0: 4.
STACK_SHIFT = 0.75
TALL_STACK_SHIFT = 1.0
#: How many lines running make a stack, and a tall one (its own group).
STACK_LINES = 3
TALL_STACK_LINES = 4
#: How near the margin, in points, a word must be to count as at the edge.
EDGE = 2.0
#: Only a word of at least this many letters counts as repeated from line to
#: line (starting or ending two running, directly above, stacks): short ones
#: are too common to be worth resetting a line for (asked for 27 December 2026).
REPEAT_LETTERS = 4
#: A heading needs at least this many lines of text below it on its page
#: when the text goes on overleaf; fewer, and it sits at the foot, cut off.
#: On the two test books (25 November 2026) none had fewer than 5.
LINES_UNDER_TITLE = 3
#: A page's text runs to the foot if its last line is within this many
#: points of the book's usual foot: two lines or so, as TeX often ends a
#: page early (34-63 pt up on the test books; at 10 pt, 40% of pages were
#: left out). Front matter and pages cut short by a chapter's end or a
#: picture do not reach it, and have no lone lines to speak of.
FOOT = 30.0
#: A line starting this far right of the margin is indented: a new paragraph.
INDENT = 5.0
#: A page whose only text is the last lines of a paragraph, this many or
#: fewer, is reported with the widows: the end of a chapter on a page alone.
STUB_LINES = 3
#: A footnote starts with one of these marks (or a number run into its
#: first word, "1The"), below a gap wider than the text's line spacing; the
#: notes are set tighter than the text, by at least NOTE_TIGHTER points.
#: The books run on past ¶ with single marks (2 December 2026): # ◊ ¦ ¤ •.
_NOTE_MARKS = set("*∗†‡§‖¶#◊¦¤•\ufffd")
NOTE_TIGHTER = 1.5
#: What PDFKit gives for a character the font has no glyph for.
MISSING = "\ufffd"
#: A paragraph's last word ends with one of these; a heading's does not.
_ENDS_PARAGRAPH = set(".!?:;)”’—…'\"")


@dataclass
class Hit:
    kind: str         # missing-glyph, title-foot, part-left, part-blank, widow, orphan, runt, lone-i, starts, ends, tall-stack, stack, above (groups.LAYOUT_GROUPS)
    page: int         # 0-based PDF page
    line: int         # 1-based body line on that page
    word: Word        # where to point
    message: str
    part: int | None = None   # part-left, part-blank: which part, as an index into `parts`


@dataclass
class _Page:
    """One page's body lines, measured."""

    number: int
    lines: list[Line]
    title: list[bool]   # per line: a section or chapter title
    full: list[bool]    # per line: runs to the right margin (the paragraph goes on)
    left: float
    right: float
    keys: list[list[str]]   # per line, each word's key (worked out once: it is a regex)
    text: int   # how many lines are the page's text: footnotes follow them

    @property
    def text_full(self) -> bool:
        """The last line of text runs full: its paragraph goes on overleaf."""
        return self.full[self.text - 1]


def find(pages: list[list[Word]], titles: set[int] | frozenset = frozenset(),
         parts: list[str] = ()) -> list[Hit]:
    """Every layout problem in the typeset pages, page by page (each page's
    part page or heading at the foot, then runts, lone "I"s, stacks of
    three, then pairs).

    `titles` holds the id() of words that belong to section and chapter
    titles. A line made mostly of them is a title: it is not checked or
    compared with its neighbours, and it ends the paragraph before it.
    `parts` holds each \\part title, as `part_text` writes it, in order:
    a page with nothing else on it is that part's page.
    """
    lined = [(number, lines) for number, words in enumerate(pages) if (lines := body(words))]
    spacing = _usual_spacing([lines for _, lines in lined])
    measured = [_measure(number, lines, titles, spacing) for number, lines in lined]
    part_of = _part_pages(measured, parts)
    foot = _usual_foot(measured)
    hits: list[Hit] = []
    carried_full = False  # the last line of the page before ran full (the paragraph goes on)
    before: _Page | None = None  # the page before, if its paragraph goes on from the foot
    for at, page in enumerate(measured):
        if part_of[at] is not None:
            nxt = measured[at + 1] if at + 1 < len(measured) else None
            hits += _part_side(page, part_of[at]) + _blank_after_part(
                page, part_of[at], nxt, nxt is not None and part_of[at + 1] is not None)
            carried_full, before = False, None
            continue
        hits += _missing(page)
        # A part page is not where the text goes on.
        overleaf = measured[at + 1] if at + 1 < len(measured) and part_of[at + 1] is None else None
        stacks, stacked = _tall_stacks(page)
        pairs = [h for h in _stacks_on(page) if not (h.kind == "above" and id(h.word) in stacked)]
        widow = _widow(page, before, spacing)
        runts = [h for h in _runts(page, carried_full) if not (widow and h.line == 1)]
        hits += (_title_at_foot(page, overleaf) + widow
                 + (_orphan(page, overleaf) if _to_foot(page, foot) else [])
                 + runts + _lone_is(page) + stacks + pairs)
        carried_full = page.text_full
        before = page if carried_full and _to_foot(page, foot) else None
    return hits


def _usual_spacing(pages: list[list[Line]]) -> float:
    """The text's usual distance from one line to the next."""
    gaps = Counter(round(a[0].y - b[0].y) for lines in pages for a, b in pairwise(lines))
    return gaps.most_common(1)[0][0] if gaps else 0.0


def _notes_from(lines: list[Line], spacing: float) -> int:
    """Where the footnotes at the foot start (len(lines) if none): a run of
    lines set tighter than the text, below a gap wider than its spacing.
    The notes start with the run's first line, or, if that has no mark
    (a quotation in smaller type sits just above), its first line that has."""
    def gap(i: int) -> float:   # from line i-1 down to line i
        return lines[i - 1][0].y - lines[i][0].y
    start = len(lines) - 1
    while start > 0 and gap(start) < spacing - NOTE_TIGHTER:
        start -= 1
    if start < 1 or gap(start) <= spacing:
        return len(lines)
    return next((i for i in range(start, len(lines)) if _starts_note(lines[i][0].text)), len(lines))


def _starts_note(text: str) -> bool:
    """A footnote's mark: a symbol, or a number run into a capital ("1The")."""
    if text[0] in _NOTE_MARKS:
        return True
    digits = len(text) - len(text.lstrip("0123456789"))
    return 0 < digits < len(text) and text[digits].isupper()


def _usual_foot(measured: list[_Page]) -> float:
    """The height of most pages' last line: the foot of the text block."""
    feet = Counter(round(page.lines[-1][0].y) for page in measured)
    return feet.most_common(1)[0][0] if feet else 0.0


def _to_foot(page: _Page, foot: float) -> bool:
    return abs(page.lines[-1][0].y - foot) <= FOOT


def _part_pages(measured: list[_Page], parts: list[str]) -> list[int | None]:
    """Per page: which part's own page it is (an index into `parts`), or None."""
    found: list[int | None] = []
    next_part = 0
    for page in measured:
        text = part_text(" ".join(w.text for ln in page.lines for w in ln))
        if text in parts[next_part:]:
            next_part = parts.index(text, next_part) + 1
            found.append(next_part - 1)
        else:
            found.append(None)
    return found


def part_text(text: str) -> str:
    """A part title as compared with a page's text: spaces and case aside."""
    return " ".join(text.split()).casefold()


def _measure(number: int, lines: list[Line], titles: set[int] | frozenset,
             spacing: float = 0.0) -> _Page:
    title = [sum(id(w) in titles for w in ln) * 2 > len(ln) for ln in lines]
    text_lines = [ln for ln, t in zip(lines, title, strict=True) if not t]
    left, right = _margins(text_lines or lines)
    full = [len(ln) > 1 and ln[-1].x1 >= right - SHORT_OF_MARGIN and not t
            for ln, t in zip(lines, title, strict=True)]
    keys = [[key(w) for w in ln] for ln in lines]
    text = _notes_from(lines, spacing) if spacing else len(lines)
    return _Page(number, lines, title, full, left, right, keys, text)


def _margins(lines: list[Line]) -> tuple[float, float]:
    """Where most lines start and end. Not min and max: a stray mark at the
    page edge (some PDFs have one on every page) would move them."""
    def mode(values: list[float]) -> float:
        return Counter(round(v) for v in values).most_common(1)[0][0] if values else 0.0
    long = [ln for ln in lines if len(ln) >= 4] or lines
    return mode([ln[0].x0 for ln in long]) - 0.5, mode([ln[-1].x1 for ln in long]) + 0.5


# ── headings at the foot, part pages on the left ──

def _title_at_foot(page: _Page, overleaf: _Page | None) -> list[Hit]:
    """A heading with fewer than LINES_UNDER_TITLE lines below it on its
    page, when the text goes on overleaf (the next page does not open with
    a heading of its own). A heading of several lines counts once."""
    if overleaf is None or overleaf.title[0]:
        return []
    last = len(page.title)
    while last and not page.title[last - 1]:
        last -= 1
    below = page.text - last
    if not last or below >= LINES_UNDER_TITLE:
        return []
    first = last
    while first and page.title[first - 1]:
        first -= 1
    heading = " ".join(w.text for ln in page.lines[first:last] for w in ln)
    return [Hit("title-foot", page.number, first + 1, page.lines[first][0],
                f"heading “{heading}” at the foot of the page, {below} "
                f"line{'' if below == 1 else 's'} of text below it")]


def _blank_after_part(page: _Page, part: int, nxt: _Page | None,
                      nxt_is_part: bool) -> list[Hit]:
    """A blank page straight after a part's own page: not needed, since the
    text may start on the left-hand page overleaf (asked for 2 December
    2026). Unless another part page follows: the blank keeps it on the right."""
    if nxt is None or nxt_is_part or nxt.number == page.number + 1:
        return []
    title = " ".join(w.text for ln in page.lines for w in ln)
    return [Hit("part-blank", page.number, 1, page.lines[0][0],
                f"blank page after part page “{title}” (page {page.number + 2})",
                part=part)]


def _part_side(page: _Page, part: int) -> list[Hit]:
    """A part's own page should be a right-hand one: odd, counting the
    PDF's first page as 1 (a right-hand page in a printed book)."""
    if page.number % 2 == 0:
        return []
    title = " ".join(w.text for ln in page.lines for w in ln)
    return [Hit("part-left", page.number, 1, page.lines[0][0],
                f"part page “{title}” is on a left-hand page (page {page.number + 1})",
                part=part)]


# ── a paragraph's last line alone at the top, first line alone at the foot ──

def _widow(page: _Page, before: _Page | None, spacing: float) -> list[Hit]:
    """The page opens with a paragraph's last line: `before` (the page
    before) ran full to its foot, and this first line, not indented, has a
    paragraph's closing mark (a line cut short by a picture has none) and
    ends short, or is as wide as the text with a gap or an indent below.
    Or the page's only text is a paragraph's last few lines (up to
    STUB_LINES): the end of a chapter carried over onto a page of its own.
    Short is measured against the page before's text width: a page with
    only this line on it has no margins of its own."""
    if before is None or page.text == 0 or page.title[0]:
        return []
    width = before.right - before.left - SHORT_OF_MARGIN
    def ends(index: int) -> bool:   # line `index` ends a paragraph, short of the margin
        ln = page.lines[index]
        return ln[-1].text[-1] in _ENDS_PARAGRAPH and ln[-1].x1 - ln[0].x0 < width
    def ends_full() -> bool:   # the first line ends its paragraph at the margin
        if page.text < 2 or first[-1].text[-1] not in _ENDS_PARAGRAPH:
            return False
        below = page.lines[1][0]
        return first[0].y - below.y > spacing + NOTE_TIGHTER or below.x0 - page.left > INDENT
    first = page.lines[0]
    if first[0].x0 - page.left > INDENT:
        return []   # a paragraph of one line
    if ends(0) or ends_full():
        text = " ".join(w.text for w in first)
        if len(first) == 1:
            message = f"one word alone at the top of the page, the last of its paragraph: “{text}”"
        else:
            message = f"last line of a paragraph alone at the top of the page: “{text}”"
        return [Hit("widow", page.number, 1, first[0], message)]
    lines = page.text
    if lines <= STUB_LINES and not any(page.title[:lines]) and ends(lines - 1):
        last = " ".join(w.text for w in page.lines[lines - 1])
        return [Hit("widow", page.number, 1, first[0],
                    f"only the last {lines} lines of a paragraph on the page, ending “{last}”")]
    return []


def _orphan(page: _Page, overleaf: _Page | None) -> list[Hit]:
    """The page closes with a paragraph's first line: the line above ended
    its paragraph short, this one runs full, and the text goes on overleaf.
    After a heading it is left to the heading check."""
    end = page.text   # footnotes below the text are not where the paragraph goes on
    if overleaf is None or overleaf.title[0] or end < 2:
        return []
    last, above = page.lines[end - 1], page.lines[end - 2]
    if (not page.full[end - 1] or page.full[end - 2] or page.title[end - 2]
            or above[-1].text[-1] not in _ENDS_PARAGRAPH):
        return []
    opening = " ".join(w.text for w in last[:5]).rstrip(",;:")
    if opening[-1] not in ".!?…":
        opening += "…"
    return [Hit("orphan", page.number, end, last[0],
                f"first line of a paragraph alone at the foot of the page: “{opening}”")]


# ── characters the font lacks ──

def _missing(page: _Page) -> list[Hit]:
    """Every word with a character the font has no glyph for: it prints as
    a box (a footnote mark the font lacks, say)."""
    return [Hit("missing-glyph", page.number, index + 1, word,
                f"a character the font lacks, printed as a box: “{word.text}”")
            for index, ln in enumerate(page.lines) for word in ln if MISSING in word.text]


# ── runts ──

def _runts(page: _Page, carried_full: bool) -> list[Hit]:
    """A paragraph's last line holding one word, after a full line."""
    hits = []
    for index, ln in enumerate(page.lines):
        before_full = page.full[index - 1] if index else carried_full
        if page.title[index] or len(ln) != 1 or not before_full:
            continue
        if ln[0].text[-1] in _ENDS_PARAGRAPH:
            hits.append(Hit("runt", page.number, index + 1, ln[0],
                            f"one word on the last line of a paragraph: “{ln[0].text}”"))
    return hits


# ── lone "I"s at the edges ──

def _lone_is(page: _Page) -> list[Hit]:
    """Lone "I"s at line edges, PARAGRAPH_I or more in one paragraph. A
    paragraph that goes on overleaf counts as far as the page's text runs."""
    hits = []
    in_paragraph: list[int] = []   # line numbers, once per lone I
    for index, ln in enumerate(page.lines):
        if page.title[index]:
            in_paragraph = []  # a title ends the paragraph before it
            continue
        in_paragraph += [index + 1] * _edge_is(ln, page.left, page.right)
        if page.full[index] and index + 1 not in (page.text, len(page.lines)):
            continue
        if len(in_paragraph) >= PARAGRAPH_I:  # the paragraph, or the page's text, ends here
            hits.append(_lone_i_hit(page, in_paragraph))
        in_paragraph = []
    return hits


def _edge_is(line: Line, left: float, right: float) -> int:
    """How many edges of this line hold a lone I (0, 1 or 2)."""
    starts = key(line[0]) == "i" and line[0].x0 <= left + EDGE
    ends = len(line) > 1 and key(line[-1]) == "i" and line[-1].x1 >= right - EDGE
    return starts + ends


def _lone_i_hit(page: _Page, numbers: list[int]) -> Hit:
    first = page.lines[numbers[0] - 1]
    word = first[0] if key(first[0]) == "i" else first[-1]
    distinct = sorted(set(numbers))
    lines = ("line " if len(distinct) == 1 else "lines ") + ", ".join(map(str, distinct))
    return Hit("lone-i", page.number, numbers[0], word,
               f"{len(numbers)} lone “I”s at line edges in this paragraph ({lines})")


# ── stacks ──

def _stacks_on(page: _Page) -> list[Hit]:
    """Each line against the one above it, titles left out."""
    hits = []
    for index in range(1, len(page.lines)):
        if not (page.title[index] or page.title[index - 1]):
            hits += _stacks(page, index)
    return hits


def _stacks(page: _Page, index: int) -> list[Hit]:
    """Line `index` against the line above: the same word starting or ending
    both, or exactly above itself, if it has REPEAT_LETTERS letters."""
    upper, lower, at = page.lines[index - 1], page.lines[index], index + 1
    up_keys, low_keys = page.keys[index - 1], page.keys[index]
    hits = []
    starts = (len(upper) > 1 and len(lower) > 1
              and upper[0].x0 <= page.left + EDGE and lower[0].x0 <= page.left + EDGE)
    if starts and up_keys[0] == low_keys[0] and _long_enough(low_keys[0]):
        hits.append(Hit("starts", page.number, at, lower[0],
                        f"“{shown(lower[0])}” starts two lines running"))
    ends = page.full[index - 1] and page.full[index]
    if ends and up_keys[-1] == low_keys[-1] and _long_enough(low_keys[-1]):
        hits.append(Hit("ends", page.number, at, lower[-1],
                        f"“{shown(lower[-1])}” ends two lines running"))
    hits += [Hit("above", page.number, at, word, f"“{shown(word)}” directly above “{shown(up)}”")
             for word, up in _above(page, index, skip_first=starts, skip_last=ends)]
    return hits


def _long_enough(word_key: str) -> bool:
    return sum(ch.isalpha() for ch in word_key) >= REPEAT_LETTERS


def _above(page: _Page, index: int, skip_first: bool, skip_last: bool) -> list[tuple[Word, Word]]:
    """(word, the same word exactly above it) for each word of line `index`.
    Words already reported as starting or ending both lines are left out,
    and so are first-on-first and last-on-last (those are starts and ends)."""
    upper, lower = page.lines[index - 1], page.lines[index]
    where: dict[str, list[int]] = {}   # key → its places in the upper line
    for j, k in enumerate(page.keys[index - 1]):
        where.setdefault(k, []).append(j)
    pairs = []
    last, up_last = len(lower) - 1, len(upper) - 1
    for i, (word, k) in enumerate(zip(lower, page.keys[index], strict=True)):
        if not _long_enough(k) or (i == 0 and skip_first) or (i == last and skip_last):
            continue
        for j in where.get(k, ()):
            if (i == j == 0) or (i == last and j == up_last):
                continue
            if abs(upper[j].x0 - word.x0) <= ABOVE_POINTS:
                pairs.append((word, upper[j]))
                break
    return pairs


# ── stacks of three or more ──

def _tall_stacks(page: _Page) -> tuple[list[Hit], set[int]]:
    """The same word on STACK_LINES or more lines running, each within
    STACK_SHIFT of the one above, or on TALL_STACK_LINES or more within
    TALL_STACK_SHIFT; and the id() of every word in them, so a pair inside
    one is not reported again as "directly above".

    A stack made only of first words, or only of last words, is left to
    "starts" and "ends". Titles break a stack.
    """
    # id() of a word → its stack so far, ending with it, and how far each
    # word in it sits from the one above. The nearest match above is taken,
    # so if it is too far for STACK_SHIFT, every other one is too.
    below: dict[int, tuple[list[Word], list[float]]] = {}
    for index in range(1, len(page.lines)):
        if page.title[index] or page.title[index - 1]:
            continue
        upper = list(zip(page.lines[index - 1], page.keys[index - 1], strict=True))
        for word, k in zip(page.lines[index], page.keys[index], strict=True):
            if not _long_enough(k):
                continue
            near = [(_shift(up, word), up) for up, uk in upper if uk == k]
            near = [(shift, up) for shift, up in near if shift < TALL_STACK_SHIFT]
            if near:
                shift, up = min(near, key=lambda pair: pair[0])
                stack, shifts = below.get(id(up), ([up], []))
                below[id(word)] = ([*stack, word], [*shifts, shift])
    tops = {id(stack[-2]) for stack, _ in below.values()}   # extended by a word below
    hits, stacked = [], set()
    for stack, shifts in below.values():
        if id(stack[-1]) in tops or _edges_only(page, stack):
            continue
        if len(stack) >= TALL_STACK_LINES:
            kind = "tall-stack"
        elif len(stack) >= STACK_LINES and max(shifts) < STACK_SHIFT:
            kind = "stack"
        else:
            continue
        stacked |= {id(word) for word in stack}
        first = _line_of(page, stack[0])
        hits.append(Hit(kind, page.number, first + 1, stack[0],
                        f"“{shown(stack[0])}” on {len(stack)} lines running, one above another"))
    return hits, stacked


def _line_of(page: _Page, word: Word) -> int:
    return next(i for i, ln in enumerate(page.lines) if any(w is word for w in ln))


def _edges_only(page: _Page, stack: list[Word]) -> bool:
    """True if every word of the stack starts its line, or every one ends it."""
    lines = [page.lines[_line_of(page, word)] for word in stack]
    return (all(ln[0] is w for ln, w in zip(lines, stack, strict=True))
            or all(ln[-1] is w for ln, w in zip(lines, stack, strict=True)))


def _shift(a: Word, b: Word) -> float:
    """How far apart the two words' centres are, as a share of the wider one."""
    width = max(a.x1 - a.x0, b.x1 - b.x0) or 1.0
    return abs((a.x0 + a.x1) - (b.x0 + b.x1)) / 2 / width
