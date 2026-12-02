"""Stage 9: fonts in the typeset PDF that a printer may get wrong.

Asked for 2 December 2026, after a printer dropped every italic "e" from a
book: a PDF looks right on screen and still prints wrong, because the
printer draws each letter from the font copied into the PDF, in that
font's own format. Reads `document.pdf` beside `document.tex` (pdffonts.py).

* **Not embedded:** the printer substitutes a font of its own.
* **Bitmap (Type 3) fonts:** print blurred or jagged.
* **Colour emoji:** most printers print them badly or not at all.
* **Other fonts:** characters set in a font other than the book's own,
  where each is used: a stand-in for one the book's font lacks (STSong for
  Chinese characters), or deliberate (code, a borrowed mark). Characters
  that appear only outside the text (footnote marks, bullets) are named in
  a note instead.
* **TrueType fonts:** the format the dropped "e" was in; check every style
  on a printed proof. PostScript (CFF) fonts such as XCharter are safer.

The book's own font is the family that sets the most characters.
"""

from collections import defaultdict

from .. import pdffonts
from ..findings import Finding, Skipped

NAME = "fonts"
TITLE = "Fonts"
BLURB = "printer risks in the PDF"

#: Never searched for: they carry no glyph worth checking (U+FE0F asks
#: for the emoji form of the character before it).
_INVISIBLE = set(" \t\n ️‍")


def run(prose, settings) -> list[Finding]:
    if settings.pdf is None:
        raise Skipped("no PDF beside the .tex (typeset it first)")
    try:
        fonts = pdffonts.read(settings.pdf)
    except (OSError, pdffonts.Unreadable) as err:
        raise Skipped(f"cannot read the PDF's fonts: {err}") from err
    findings, outside = check(fonts, prose.text)
    settings.stats[NAME] = {"stale": settings.pdf_stale, "outside": outside, "main": main_family(fonts)}
    return findings


def main_family(fonts: list[pdffonts.Font]) -> str:
    """The family that sets the most characters: the book's own font."""
    sizes: dict[str, set[str]] = defaultdict(set)
    for font in fonts:
        if not _emoji(font):
            sizes[font.family] |= font.chars
    return max(sizes, key=lambda family: len(sizes[family]), default="")


def check(fonts: list[pdffonts.Font], text: str) -> tuple[list[Finding], dict[str, dict]]:
    """The findings, and the fonts used only outside the text, with what
    they set there: {"XCharter-Roman": {"chars": "‖", "emoji": False}}."""
    if not text.strip():
        return [], {}
    main = main_family(fonts)
    own = set().union(*(f.chars for f in fonts if f.family == main))
    start = _first_letter(text)
    findings: list[Finding] = []
    outside: dict[str, dict] = {}

    for font in fonts:
        if not font.embedded:
            findings.append(_at(text, font.chars, start, "unembedded",
                                f"{font.name} not embedded"))
        elif font.format == pdffonts.TYPE3:
            findings.append(_at(text, font.chars, start, "bitmap",
                                f"{font.name} is a bitmap font"))

    for font in fonts:
        if font.family == main:
            continue
        chars = font.chars - own - _INVISIBLE
        kind = "emoji" if _emoji(font) else "other-font"
        found = False
        for at, ch in enumerate(text):
            if ch in chars:
                found = True
                message = (f"“{ch}” colour emoji" if kind == "emoji" else f"“{ch}” in {font.name}")
                findings.append(Finding(NAME, at, at + 1, message, group=kind))
        if chars and not found:
            outside[font.name] = {"chars": "".join(sorted(chars)), "emoji": kind == "emoji"}

    # A font may come in several subsets (macOS's Quartz splits them): name each once.
    truetype = sorted({(f.family != main, f.name) for f in fonts if f.format == pdffonts.TRUETYPE and f.embedded})
    truetype = [name for _, name in truetype]
    if truetype:
        findings.append(Finding(NAME, start, start + 1,
                                ", ".join(truetype), group="truetype"))
    return findings, outside


def _emoji(font: pdffonts.Font) -> bool:
    return "emoji" in font.name.lower()


def _first_letter(text: str) -> int:
    """Where a finding about the whole book points: its first letter."""
    return next((k for k, ch in enumerate(text) if ch.isalnum()), 0)


def _at(text: str, chars: set[str], fallback: int, kind: str, message: str) -> Finding:
    """A finding about a whole font, at the first character it sets."""
    at = next((k for k, ch in enumerate(text) if ch in chars and ch not in _INVISIBLE), fallback)
    return Finding(NAME, at, at + 1, message, group=kind)
