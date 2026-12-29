"""Stage 2: spacing and punctuation.

Double spaces, a space before a comma or full stop, doubled or clashing marks
(",," ".," ".."), a missing space after a mark, and unbalanced or badly
spaced brackets.

Double spaces are only reported where they really sit side by side in the
source, not where removing a command happened to leave two spaces. TeX
collapses them in the PDF anyway, so they are tidiness, not errors in print.

Brackets are matched within a paragraph, and `\\\\` ends a paragraph, so in
verse a bracket opened on one line and closed lines later would be two
findings. An unclosed bracket and a later unmatched one of its kind are
paired if every line from one to the other is a line of verse (fewer than
prose.VERSE_LINE words); prose between them keeps both findings.

Every finding suggests its fix where the text allows one. An unclosed bracket
may be closed before the next mark or the end of its sentence, or deleted;
where an unmatched one should have opened cannot be told, so it is only deleted.
"""

import re

from ..findings import Finding
from ..prose import is_verse, paragraphs

NAME = "punctuation"
TITLE = "Spacing and punctuation"
BLURB = "double spaces, stray or doubled marks, brackets"

# Words that end in a full stop without ending a sentence.
ABBREVIATIONS = {
    "etc", "eg", "ie", "vs", "cf", "al", "approx", "st", "mr", "mrs", "ms",
    "dr", "prof", "no", "nos", "vol", "pp", "ch", "fig", "jr", "sr", "rd",
    "ave", "co", "ltd", "inc", "rev", "sgt", "capt", "col", "gen", "lt",
    "mt", "ft", "oz", "lb", "am", "pm",
}

def _delete(text: str) -> list[str]:
    return [""]


def _first(text: str) -> list[str]:
    return [text[0]]


def _either(text: str) -> list[str]:
    return list(text)


def _space_after(text: str) -> list[str]:
    return [text + " "]


def _split(text: str) -> list[str]:
    return [re.sub(r"(?=[A-Z])", " ", text, count=1)]


RULES = [
    # (pattern, message, suggestions for the text found)
    # The finding covers group 1 if present, else the whole match.
    (re.compile(r"(?<=[^\W_])([ \t]+)(?=[,;:]|[!?](?![^\W\d_])|\.(?![.\d]))"), "space before punctuation", _delete),
    (re.compile(r",{2,}|;{2,}|:{2,}"), "doubled punctuation", _first),
    (re.compile(r"(?<!\.)\.\.(?!\.)"), "two full stops (one, or an ellipsis?)",
     lambda text: [".", "..."]),
    (re.compile(r"\.{4,}"), "more than three dots", lambda text: ["..."]),
    (re.compile(r",[;:.!?]|;[,:.!?]|:[,;.!?]"), "clashing punctuation", _either),
    (re.compile(r"[!?]\.(?!\.)"), "full stop after ! or ?", _first),
    (re.compile(r"(?<=[a-z])([,;])(?=[A-Za-z])"), "no space after punctuation", _space_after),
    (re.compile(r"(?<=[a-z]{2})([.!?])(?=[A-Z][a-z])"), "no space after sentence end", _space_after),
    # "to\textbf{The}" prints as "toThe": a lower-case word running into a capitalised one.
    (re.compile(r"(?<![\w'’])[a-z]+[A-Z][a-z]+"), "words run together (missing space?)", _split),
    (re.compile(r"\(([ \t]+)"), "space after opening bracket", _delete),
    (re.compile(r"(?<=\S)([ \t]+)\)"), "space before closing bracket", _delete),
]

#: The message for a double space: the one finding "Fix all" is offered for.
DOUBLE = "double space"
DOUBLE_SPACE = re.compile(r"(?<=\S)[ \t]{2,}(?=\S)")
FULL_STOP_COMMA = re.compile(r"([^\W\d_]+)\.[,;]")


def run(prose, settings) -> list[Finding]:
    found = []
    brackets = []
    prose_spans = []  # each paragraph of prose (not verse)
    for base, para in paragraphs(prose.text):
        if not is_verse(para):
            prose_spans.append((base, base + len(para)))
        ruled = []
        for pattern, message, suggest in RULES:
            g = 1 if pattern.groups else 0  # the rule's own span, if it marks one
            for m in pattern.finditer(para):
                start, end = base + m.start(g), base + m.end(g)
                # A space goes in only between neighbours in the source, not
                # before a footnote or other command that sits between them.
                fits = suggest is not _space_after or prose.is_contiguous(start, end + 1)
                ruled.append(Finding(NAME, start, end, message,
                                     suggestions=suggest(m.group(g)) if fits else []))
        # Two spaces before a comma are one slip, not two: the rule has it.
        taken = {(f.start, f.end) for f in ruled}
        found += [Finding(NAME, base + m.start(), base + m.end(), DOUBLE, suggestions=[" "])
                  for m in DOUBLE_SPACE.finditer(para)
                  if prose.is_contiguous(base + m.start(), base + m.end())
                  and (base + m.start(), base + m.end()) not in taken]
        found += ruled

        # ".," is fine after an abbreviation ("etc.,", "e.g.,"), otherwise a slip.
        for m in FULL_STOP_COMMA.finditer(para):
            word = m.group(1)
            dotted = m.start() > 0 and para[m.start() - 1] == "."
            if word.lower() not in ABBREVIATIONS and len(word) > 1 and not dotted:
                found.append(Finding(NAME, base + m.end(1), base + m.end(), "full stop and comma",
                                     suggestions=_either(para[m.end(1):m.end()])))

        for bracket in unbalanced_brackets(para, base):
            if bracket.message.startswith("unclosed"):
                bracket.inserts = closings(prose, para, base, bracket.start - base)
            closer = ")" if para[bracket.start - base] == "(" else "]"
            bracket.suggestions = [closer] * len(bracket.inserts) + [""]
            brackets.append(bracket)
    return found + across_verse(brackets, prose.text, prose_spans)


def across_verse(brackets: list[Finding], text: str,
                 prose_spans: list[tuple[int, int]]) -> list[Finding]:
    """The bracket findings left once those closed in later lines of verse are paired."""
    pairs = {")": "(", "]": "["}
    paired: set[int] = set()
    stack: list[Finding] = []   # unclosed brackets, waiting
    for finding in brackets:
        ch = text[finding.start]
        if ch in pairs.values():
            stack.append(finding)
            continue
        if stack and text[stack[-1].start] == pairs[ch] and not any(
            start <= finding.start and stack[-1].start < end for start, end in prose_spans
        ):
            paired |= {id(stack.pop()), id(finding)}
        else:
            stack.clear()   # an unmatched closer: nothing before it can pair past it
    return [f for f in brackets if id(f) not in paired]


#: A word and the mark after it, where a bracket may have been meant to close.
_CLOSING = re.compile(r"([\w'’-]+)([,;:.!?])(?=[\s”’]|$)")


def closings(prose, para: str, base: int, opened: int) -> list[tuple[int, str]]:
    """Where the bracket at `opened` could close: before the next mark, and
    before the end of the sentence. Not past another bracket."""
    closer = ")" if para[opened] == "(" else "]"
    other = re.compile(r"[()\[\]]").search(para, opened + 1)
    places = []
    for m in _CLOSING.finditer(para, opened + 1, other.start() if other else len(para)):
        word, mark = m.groups()
        stop = mark in ".!?"
        if mark == "." and (word.lower() in ABBREVIATIONS or len(word) == 1):
            continue
        at = base + m.start(2)
        if (stop or not places) and prose.is_contiguous(at - 1, at + 1):
            places.append((at, word + closer))
        if stop:
            break
    return places


def unbalanced_brackets(para: str, base: int) -> list[Finding]:
    pairs = {")": "(", "]": "["}
    stack: list[tuple[str, int]] = []
    found = []
    for k, ch in enumerate(para):
        if ch in "([":
            stack.append((ch, k))
        elif ch in ")]":
            if stack and stack[-1][0] == pairs[ch]:
                stack.pop()
            else:
                found.append(Finding(NAME, base + k, base + k + 1, f"unmatched “{ch}”"))
    for ch, k in stack:
        found.append(Finding(NAME, base + k, base + k + 1, f"unclosed “{ch}”"))
    return found
