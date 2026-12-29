"""Stage 4: grammar, by rule.

A small set of patterns for mistakes that are nearly always wrong and that a
spelling checker cannot see, because every word is a real word: "a apple",
"could of", "more then", "its a", "in it's", "your welcome", a lower-case "i", a
sentence that starts in lower case.

These are heuristics: each finding is a prompt to look, not a verdict. A full
grammar checker (LanguageTool) could be added as a further stage later.

Each finding suggests its fix, which replaces only the wrong word: the text
around it may hold a line break or a command.
"""

import re

from ..findings import Finding
from ..prose import paragraphs
from .punctuation import ABBREVIATIONS

NAME = "grammar"
TITLE = "Grammar (rule-based)"
BLURB = "a/an, could of, then/than, its/it's and more"

# Words that start with a vowel letter but a consonant sound: "a unicorn", "a one-off".
VOWEL_LETTER_CONSONANT_SOUND = (
    "uni", "use", "usu", "usa", "uti", "ute", "ure", "uro", "ura", "eu", "ewe",
    "one", "once", "ubiq", "ufo", "uk", "ouija",
)
# Words that start with a consonant letter but a vowel sound: "an hour".
SILENT_H = ("hour", "honest", "honour", "honor", "heir", "herb")


ARTICLES = {"a", "an", "the"}


def like(old: str, new: str) -> str:
    """`new` with the capitals of `old`."""
    if len(old) > 1 and old.isupper():
        return new.upper()
    return new[0].upper() + new[1:] if old[0].isupper() else new


def a_before_vowel(m) -> str | None:
    word = m.group(2)
    if (word.isupper() or word.lower() in ARTICLES
            or word.lower().startswith(VOWEL_LETTER_CONSONANT_SOUND)):
        return None
    return f"“{m.group(1)} {word}”: should it be “an”?"


def an_before_consonant(m) -> str | None:
    word = m.group(2)
    # Acronyms read letter by letter ("an LP", "an MP") take "an".
    if word.isupper() or word.lower() in ARTICLES or word.lower().startswith(SILENT_H):
        return None
    return f"“{m.group(1)} {word}”: should it be “a”?"


def lower_after_full_stop(m) -> str | None:
    # A lone "i" has its own rule.
    if m.group(1).lower() in ABBREVIATIONS or m.group("fix") == "i":
        return None
    return f"“{m.group('fix')}” after a full stop: capital letter?"


def its_after_preposition(m) -> str | None:
    if m.group("fix")[0] == "I":
        return None
    return f"“{m.group()}”: should it be “its”?"


def instead(*words: str):
    """Suggest these words, with the capitals of the one replaced."""
    return lambda m: [like(m.group("fix"), word) for word in words]


def capital(m) -> list[str]:
    word = m.group("fix")
    return [word[0].upper() + word[1:]] if word.islower() else []  # not "iPhone"


def either_article(m) -> list[str]:
    return list(dict.fromkeys(m.group().split()))


RULES = [
    # (pattern, message or None, suggestions). The suggestions replace the
    # group named "fix". An "’" in one is typed as the text types its own.
    (re.compile(r"\b(?P<fix>[Aa])\s+([aeiouAEIOU][\w'’-]*)"), a_before_vowel, instead("an")),
    # "rice an peas": as often a slip for "and".
    (re.compile(r"\b(?P<fix>[Aa]n)\s+([b-df-hj-np-tv-zB-DF-HJ-NP-TV-Z][\w'’-]*)"),
     an_before_consonant, instead("a", "and")),
    (re.compile(r"\b(?:could|should|would|must|might)\s+(?P<fix>of)\b", re.IGNORECASE),
     lambda m: f"“{m.group()}”: should it be “… have”?", instead("have")),
    (re.compile(r"\b(?:more|less|better|worse|rather|bigger|smaller|older|younger|"
                r"greater|fewer|higher|lower|faster|slower|longer|shorter|"
                r"easier|harder|other)\s+(?P<fix>then)\b", re.IGNORECASE),
     lambda m: f"“{m.group()}”: should it be “than”?", instead("than")),
    (re.compile(r"\b(?P<fix>its)\s+(?:a|an|the|not|been|going|gone|got|so|too|very|never|always)\b"),
     lambda m: f"“{m.group()}”: should it be “it's”?", instead("it’s")),
    (re.compile(r"\b(?P<fix>it['’]s)\s+own\b", re.IGNORECASE),
     lambda m: "“it's own”: should it be “its own”?", instead("its")),
    # LanguageTool misses many of these in verse. Left out: "for" (because) and
    # words that often end a clause ("when that's over it's"). Lower case
    # only: a title may follow ("with It's all over now").
    (re.compile(r"(?<!\bnow )(?<!\bthen )(?<!\blater )"
                r"\b(?:in|on|of|with|from|by|through|at|to|into|onto|under|against|"
                r"towards?|beneath|beside|upon|within|without|between)"
                r"\s+(?P<fix>it['’]s)\b(?!\s+own\b)", re.IGNORECASE),
     its_after_preposition, instead("its")),
    (re.compile(r"\b(?P<fix>your)\s+(?:a|an|the|welcome|going|not)\b", re.IGNORECASE),
     lambda m: f"“{m.group()}”: should it be “you're”?", instead("you’re")),
    (re.compile(r"\b(?P<fix>(her|your|their|our)['’]s)\b", re.IGNORECASE),
     lambda m: f"“{m.group()}”: possessives take no apostrophe (“{m.group(2)}s”)",
     lambda m: [re.sub("['’]", "", m.group())]),
    (re.compile(r"\b(?P<fix>(?:a|an|the)\s+(?:a|an|the))\b"),
     lambda m: f"“{m.group()}”: two articles", either_article),
    (re.compile(r"(?<![\w'’.-])(?P<fix>i)(?![\w'’.-])"), lambda m: "lower-case “i”", capital),
    (re.compile(r"\b([A-Za-z][a-z]+)\.\s+(?P<fix>[a-z][\w'’-]*)"), lower_after_full_stop, capital),
]


def apostrophe(text: str) -> str:
    """The apostrophe the text mostly uses inside words: typed ' or ’."""
    curly, straight = (len(re.findall(rf"(?<=[a-z]){mark}(?=[a-z])", text)) for mark in "’'")
    return "’" if curly > straight else "'"


def run(prose, settings) -> list[Finding]:
    found = []
    mark = apostrophe(prose.text)
    for base, para in paragraphs(prose.text):
        for pattern, judge, suggest in RULES:
            for m in pattern.finditer(para):
                message = judge(m)
                if message:
                    fixes = suggest(m)
                    if "’" not in m.group("fix"):  # else it is the text's own
                        fixes = [text.replace("’", mark) for text in fixes]
                    found.append(Finding(NAME, base + m.start(), base + m.end(), message,
                                         suggestions=fixes,
                                         replaces=(base + m.start("fix"), base + m.end("fix"))))
    return found
