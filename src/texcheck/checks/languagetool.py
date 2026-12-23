"""Stage 6: LanguageTool, a full grammar and style checker, run on this Mac.

It catches what patterns cannot: "I didn't understood", "would have
succeed", "these kind of", "told them all it's name", a noun "license".
See languagetool.py for how the local server is started; nothing leaves
the machine.

Its findings are shown in four groups (`KINDS`), likely mistakes first.
Rules that duplicate another stage are turned off: spelling (aspell),
"the the" (repeats), doubled spaces (punctuation), and Oxford -ize
spelling, which the house -ise dictionary contradicts. Matches wholly in
bold are dropped: house style bolds names and titles.

Tuned on a 106,000-word book (25 November 2026): 893 matches, about 60
grammar and typos, 30 British usage, 70 hyphens and accents, the rest
commas and style (281 of them "comma before and").

In verse (lines under prose.VERSE_LINE words) a poet's choices are left
alone: style suggestions (VERSE_FREE categories: "summertime" → "summer"),
comma suggestions, lower-case line starts, and brackets or quotes "unpaired"
because they close lines later (the punctuation stage pairs those). Mistakes
stay: grammar, typos, doubled marks (",,"), spacing.

No comma before "and" or "but" is house style (6 December 2026): that
suggestion is kept only for a run-on, where both clauses run to
`RUN_ON_WORDS` words or more without a mark.

Also dropped (`misread`, 6 December 2026): a place's own name for its
English one (Nürnberg → Nuremberg), capitals for a phrase whose first word
is already capitalised ("Brighton beach") or only "the" or a compass word
("northern Europe"), and anything just before a bold title starting with an
article ("whose \\textbf{The Demon Haunted World}"). And a suggestion only to
take a word's accents off (cliché → cliche, because both are in the text):
the plain form is the one to report.

Sentences beginning with "I" (23 December 2026): a memoir is full of them, so
a run is reported once, at its fourth sentence, without suggestions
("Furthermore, I"). LanguageTool reports the third and every one after it.
"""

import re
from bisect import bisect_right
from concurrent.futures import ThreadPoolExecutor

from .. import languagetool
from ..findings import Finding, Skipped
from ..places import is_place
from ..prose import BREAK, verse_spans
from .spelling import plain

NAME = "languagetool"
TITLE = "LanguageTool"
BLURB = "grammar, usage and style, checked on this Mac"

#: The groups, in the order they are shown: (kind, title, blurb).
KINDS = [
    ("grammar", "Grammar and typos", "wrong verb forms, confused words, missing words"),
    ("british", "British usage", "American spellings and words"),
    ("hyphens", "Hyphens, compounds and accents", "twenty-year-old, hitchhiked, café"),
    ("style", "Commas and style", "suggestions more than mistakes"),
]

DISABLED_RULES = (
    "MORFOLOGIK_RULE_EN_GB",       # spelling: aspell's job
    "ENGLISH_WORD_REPEAT_RULE",    # "the the": the repeats stage
    "WHITESPACE_RULE",             # doubled spaces: punctuation, and TeX collapses them
    "MISSING_COMMA_AFTER_INTRODUCTORY_PHRASE",  # "In 1988 I ...": no comma by choice
)
DISABLED_CATEGORIES = (
    "BRE_STYLE_OXFORD_SPELLING",   # -ize; the house dictionary is en_GB-ise
    "MULTITOKEN_SPELLING",         # names ("Franz Klammer" → "Franz Krommer"): spelling's job
)

#: Characters per request, cut at a paragraph break. One request per 20,000
#: characters keeps each answer quick; a few run at once.
CHUNK = 20_000
AT_ONCE = 4

#: "Comma before and/but" is shown only when the clauses either side are
#: at least this many words long, counted to the nearest mark or paragraph break.
RUN_ON_WORDS = 15
_CLAUSE_END = re.compile(r"[.!?;:,()\u2014\u2013\u201c\u201d]|--+|\n\n")
_WORDS = re.compile(r"\w+(?:['\u2019]\w+)*")

#: LanguageTool's "three successive sentences begin with the same word".
_SAME_START = "ENGLISH_WORD_REPEAT_BEGINNING_RULE"
FOUR_WITH_I = "Four sentences in a row begin with “I”"
_I_SENTENCE = re.compile(r"[.!?…\n]\W*I\b")

_ARTICLES = {"The", "A", "An"}
_LOWER_BY_CHOICE = {"the", "northern", "southern", "eastern", "western", "central",
                    "north", "south", "east", "west"}

_STYLE_CATEGORIES = {"PUNCTUATION", "REPETITIONS_STYLE", "STYLE", "REDUNDANCY",
                     "PLAIN_ENGLISH", "WIKIPEDIA", "CREATIVE_WRITING", "TEXT_ANALYSIS"}


#: Suggestions, not mistakes: dropped in verse.
VERSE_FREE = {"STYLE", "REDUNDANCY", "PLAIN_ENGLISH", "WIKIPEDIA", "CREATIVE_WRITING",
              "TEXT_ANALYSIS", "REPETITIONS_STYLE"}


def free_in_verse(rule: str, category: str) -> bool:
    """Whether a rule's match is a poet's choice when it falls in verse."""
    return (category in VERSE_FREE
            or rule == "UPPERCASE_SENTENCE_START"
            or "UNPAIRED" in rule
            or (category == "PUNCTUATION" and "COMMA" in rule))


#: Rules in a style category that find slips, not choices: shown with grammar.
_MISTAKES = {"DOUBLE_PUNCTUATION"}


def kind_of(rule: str, category: str) -> str:
    """Which group a rule's matches go in. Unknown rules count as grammar:
    better seen first than lost among the commas."""
    if category == "AMERICAN_ENGLISH" or rule.startswith("EN_GB_"):
        return "british"
    if (category in ("COMPOUNDING", "TYPOGRAPHY")
            or any(part in rule for part in ("HYPHEN", "COMPOUNDS", "DIACRITIC"))):
        return "hyphens"
    if category in _STYLE_CATEGORIES and rule not in _MISTAKES:
        return "style"
    return "grammar"


def run(prose, settings) -> list[Finding]:
    text = prose.text
    chunks = list(_chunks(text))
    settings.progress("LanguageTool: starting its server on this Mac")
    try:
        languagetool.server()
        settings.progress(f"LanguageTool: checking {len(text):,} characters")
        with ThreadPoolExecutor(AT_ONCE) as pool:
            answers = list(pool.map(lambda chunk: _check(text[chunk[0]:chunk[1]]), chunks))
    except languagetool.Unavailable as err:
        raise Skipped(str(err)) from err
    found = []
    verse = verse_spans(text)
    for (base, chunk_end), matches in zip(chunks, answers, strict=True):
        for m in fourth_with_i(text[base:chunk_end], matches):
            start = base + m["offset"]
            end = start + m["length"]
            if end <= start or all(prose.bold[start:end]):
                continue
            rule = m["rule"]
            if free_in_verse(rule["id"], rule["category"]["id"]) and _within(verse, start):
                continue
            if rule["id"].startswith("COMMA_COMPOUND_SENTENCE") and not run_on(text, start, end):
                continue
            if misread(prose, start, end, rule["id"], m["replacements"], settings.places):
                continue
            found.append(Finding(
                NAME, start, end, m["message"],
                suggestions=[r["value"] for r in m["replacements"][:3]],
                group=kind_of(rule["id"], rule["category"]["id"]),
            ))
    return found


def fourth_with_i(text: str, matches: list[dict]) -> list[dict]:
    """`matches` with only the fourth of each run of sentences that begin
    with "I", reworded; everything else as it was."""
    kept = []
    last = None   # the run's match before this one, and how many it has had
    count = 0
    for m in sorted(matches, key=lambda m: m["offset"]):
        at = m["offset"]
        if m["rule"]["id"] != _SAME_START or text[at:at + m["length"]] != "I":
            kept.append(m)
            continue
        # A new run has two unreported "I" sentences before its first match.
        same_run = last is not None and len(_I_SENTENCE.findall(text, last, at)) < 2
        count = count + 1 if same_run else 1
        last = at
        if count == 2:   # LanguageTool's first match is the third sentence
            kept.append(m | {"message": FOUR_WITH_I, "replacements": []})
    return kept


def run_on(text: str, start: int, end: int) -> bool:
    """Whether the clauses either side of text[start:end] (" and") are both
    long enough that a missing comma is worth a mention."""
    before = _CLAUSE_END.split(text[max(0, start - 600):start])[-1]
    after = _CLAUSE_END.split(text[end:end + 600])[0]
    return min(len(_WORDS.findall(before)), len(_WORDS.findall(after))) >= RUN_ON_WORDS


def misread(prose, start: int, end: int, rule: str, replacements: list[dict],
            places: set[str] | None) -> bool:
    """Whether a match is LanguageTool misreading a choice the writer made."""
    hit = prose.text[start:end]
    first = replacements[0]["value"] if replacements else ""
    if first and first.lower() == plain(hit) != hit.lower():
        return True  # only takes the accents off
    if rule == "ROOM_COMPOUNDS":
        return hit.split()[0].lower() in OPEN_ROOMS
    if rule == "EN_UNPAIRED_QUOTES":
        return bool(_ELIDED.match(prose.text, start))
    if rule == "EN_SPECIFIC_CASE":
        word = hit.split()[0] if hit.split() else ""
        return word[:1].isupper() or word in _LOWER_BY_CHOICE
    swap = rule.startswith("EN_SIMPLE_REPLACE_") or rule == hit.upper()
    if (swap and " " not in hit and hit[:1].isupper() and first[:1].isupper()
            and (is_place(hit, places) if places else not hit.isascii())):
        return True  # a place's own name: Nürnberg, Köln, Wien
    after = _NEXT_WORD.match(prose.text, end)
    return bool(after and after.group(1) in _ARTICLES and prose.bold[after.start(1)])


_NEXT_WORD = re.compile(r"\s+(\w+)")

#: Quotes LanguageTool takes for unpaired: an apostrophe for missing digits
#: ('80s, '87-89), and a one-word quotation whose ’ it reads as an
#: apostrophe (‘O’ Levels as O’Brien, ‘win’ as goin’).
_ELIDED = re.compile(r"['’]\d|‘\w+’")

#: "tea rooms": ROOM_COMPOUNDS wants these solid, but British usage writes
#: them open as often as not. "bed room", "class room" are still reported.
OPEN_ROOMS = {"tea", "club", "pool", "lunch", "sales", "coat", "bar", "gun", "tool",
              "court", "news", "leg"}


def _within(spans: list[tuple[int, int]], at: int) -> bool:
    k = bisect_right(spans, (at, float("inf"))) - 1
    return k >= 0 and spans[k][0] <= at < spans[k][1]


def _check(text: str) -> list[dict]:
    return languagetool.check(text, "en-GB", DISABLED_RULES, DISABLED_CATEGORIES)


def _chunks(text: str):
    """(start, end) pieces of at most about CHUNK characters, each ending at
    a paragraph break so no sentence is cut, and none starting with one."""
    start = 0
    while start < len(text):
        while text.startswith(BREAK, start) or text.startswith("\n", start):
            start += 1
        if start >= len(text):
            return
        end = len(text) if len(text) - start <= CHUNK else text.rfind(BREAK, start + 1, start + CHUNK)
        if end <= start:   # one paragraph longer than CHUNK: send it whole
            end = text.find(BREAK, start + CHUNK)
            end = len(text) if end == -1 else end
        yield start, end
        start = end
