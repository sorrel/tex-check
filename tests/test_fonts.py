"""The fonts stage and the PDF font reader under it."""

import zlib

import pytest

from texcheck import pdffonts
from texcheck.checks import fonts
from texcheck.groups import group_findings
from texcheck.pdffonts import Font
from texcheck.report import Style, print_report
from texcheck.run import Options, check_file


def _cmap(*pairs: tuple[int, str]) -> bytes:
    lines = "\n".join(f"<{code:04X}> <{text.encode('utf-16-be').hex().upper()}>" for code, text in pairs)
    return f"begincmap\n{len(pairs)} beginbfchar\n{lines}\nendbfchar\nendcmap".encode()


def _pdf(*objects: bytes) -> bytes:
    """A PDF good enough for the reader: numbered objects, no xref."""
    body = b"".join(b"%d 0 obj\n%s\nendobj\n" % (n, o) for n, o in enumerate(objects, 1))
    return b"%PDF-1.5\n" + body + b"%%EOF\n"


def _stream(head: bytes, data: bytes) -> bytes:
    packed = zlib.compress(data)
    return head[:-2] + b" /Filter /FlateDecode /Length %d >>\nstream\n%s\nendstream" % (len(packed), packed)


def _object_stream(objects: dict[int, bytes]) -> bytes:
    """Objects packed as a PDF 1.5 object stream: "n offset …" then the objects."""
    offsets, at = [], 0
    for number, body in objects.items():
        offsets.append(b"%d %d" % (number, at))
        at += len(body) + 1
    header = b" ".join(offsets) + b" "
    data = header + b" ".join(objects.values())
    return _stream(b"<< /Type /ObjStm /N %d /First %d >>" % (len(objects), len(header)), data)


# ── the reader ──

def test_cmap_chars_reads_single_characters_and_ranges():
    cmap = """2 beginbfchar
<0003> <0041>
<0004> <D83DDE00>
endbfchar
2 beginbfrange
<0010> <0012> <0061>
<0020> <0021> [<00A7> <2016>]
endbfrange"""
    assert pdffonts.cmap_chars(cmap) == {"A", "😀", "a", "b", "c", "§", "‖"}


def test_read_finds_each_fonts_format_and_characters(tmp_path):
    pdf = tmp_path / "book.pdf"
    pdf.write_bytes(_pdf(
        # 1: a TrueType font as LuaTeX writes it: Type0, its CIDFont, a descriptor
        b"<< /Type /Font /Subtype /Type0 /BaseFont /ABCDEF+Charter-Italic"
        b" /DescendantFonts [2 0 R] /ToUnicode 4 0 R >>",
        b"<< /Type /Font /Subtype /CIDFontType2 /FontDescriptor 3 0 R >>",
        b"<< /Type /FontDescriptor /FontFile2 5 0 R >>",
        _stream(b"<< >>", _cmap((1, "e"), (2, "x"))),
        b"<< /Length 0 >>\nstream\n\nendstream",
        # 6: a CFF font, its parts packed in an object stream (7)
        b"<< /Type /Font /Subtype /Type0 /BaseFont /GHIJKL+XCharter-Roman-Identity-H"
        b" /DescendantFonts [8 0 R] /ToUnicode 11 0 R >>",
        _object_stream({8: b"<< /Type /Font /Subtype /CIDFontType0 /FontDescriptor 9 0 R >>",
                        9: b"<< /FontFile3 10 0 R >>",
                        10: b"<< /Subtype /CIDFontType0C >>"}),
        b"",  # 8-10 live in the object stream
        b"",
        b"",
        _stream(b"<< >>", _cmap((1, "\u2016"))),
        # 12: a font the PDF only names
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ))
    found = {f.name: (f.format, f.embedded, f.chars) for f in pdffonts.read(pdf)}
    assert found == {
        "Charter-Italic": (pdffonts.TRUETYPE, True, {"e", "x"}),
        "XCharter-Roman-Identity-H": (pdffonts.CFF, True, {"\u2016"}),
        "Helvetica": ("", False, set()),
    }


def test_a_file_that_is_not_a_pdf(tmp_path):
    (tmp_path / "book.pdf").write_bytes(b"not a pdf")
    with pytest.raises(pdffonts.Unreadable):
        pdffonts.read(tmp_path / "book.pdf")


def test_family_drops_the_style_and_encoding():
    assert Font("XCharter-Roman-Identity-H", "", True).family == "XCharter"
    assert Font("Charter-BoldItalic", "", True).family == "Charter"


# ── the checks ──

CHARTER = [Font("Charter-Roman", pdffonts.TRUETYPE, True, set("The rodwasmn")),
           Font("Charter-Bold", pdffonts.TRUETYPE, True, set("Big"))]


def _kinds(found):
    return [(f.group, f.message) for f in found]


def test_a_character_set_in_another_font_is_found_where_it_is_used():
    text = "The road 大 was mended 大."
    found, outside = fonts.check([*CHARTER, Font("STSong", pdffonts.TRUETYPE, True, {"大", "a"})], text)
    other = [f for f in found if f.group == "other-font"]
    assert [(f.start, f.message) for f in other] == [
        (9, "“大” in STSong"), (22, "“大” in STSong")]
    assert outside == {}


def test_characters_only_outside_the_text_are_named_not_reported():
    found, outside = fonts.check([*CHARTER, Font("XCharter-Roman", pdffonts.CFF, True, {"‖"})], "The road.")
    assert [f for f in found if f.group == "other-font"] == []
    assert outside == {"XCharter-Roman": {"chars": "‖", "emoji": False}}


def test_colour_emoji():
    found, _ = fonts.check([*CHARTER, Font("AppleColorEmoji", pdffonts.TRUETYPE, True, {"❤", "\ufe0f"})],
                           "The road ❤\ufe0f.")
    assert [(f.start, f.group) for f in found if f.group == "emoji"] == [(9, "emoji")]


def test_truetype_fonts_are_one_finding_the_books_own_first():
    found, _ = fonts.check([Font("STSong", pdffonts.TRUETYPE, True, {"大"}), *CHARTER], "The road.")
    assert _kinds(found)[-1] == (
        "truetype", "Charter-Bold, Charter-Roman, STSong")


def test_a_font_in_several_subsets_is_named_once():
    """macOS's Quartz rewrites a PDF with each font split into subsets."""
    book = [Font("CMSS10", pdffonts.TRUETYPE, True, set("The road")), Font("CMSS10", pdffonts.TRUETYPE, True, set())]
    assert _kinds(fonts.check(book, "The road.")[0]) == [("truetype", "CMSS10")]


def test_a_cff_book_has_nothing_to_report():
    book = [Font("XCharter-Roman", pdffonts.CFF, True, set("The road")),
            Font("XCharter-Italic", pdffonts.CFF, True, set("was"))]
    assert fonts.check(book, "The road was mended.") == ([], {})


def test_fonts_not_embedded_or_bitmap():
    found, _ = fonts.check([Font("XCharter-Roman", pdffonts.CFF, True, set("The road was mended.")),
                            Font("Helvetica", "", False, set("w")),
                            Font("T3", pdffonts.TYPE3, True, set())], "The road was mended.")
    assert [(f.group, f.start) for f in found] == [("unembedded", 9), ("bitmap", 0)]


# ── through the run and the report ──

@pytest.fixture
def run(tmp_path, monkeypatch):
    tex = tmp_path / "doc.tex"
    tex.write_text("\\begin{document}\nThe road \\chinese{大陆} was mended.\n\\end{document}\n")
    (tmp_path / "doc.pdf").write_bytes(b"%PDF")
    monkeypatch.setattr(pdffonts, "read", lambda pdf: [
        *CHARTER, Font("STSong", pdffonts.TRUETYPE, True, {"大", "陆"}),
        Font("XCharter-Roman", pdffonts.CFF, True, {"‖"})])
    return check_file(tex, [fonts], Options(), gazetteer=None)


def test_the_report_groups_fonts_worst_first(run, tmp_path, capsys):
    groups = [g for g in group_findings(run) if g.section == "Fonts"]
    assert [(g.key, len(g.items)) for g in groups] == [("fonts-other-font", 2), ("fonts-truetype", 1)]
    print_report(run, group_findings(run), Style(colour=False), cwd=tmp_path)
    out = capsys.readouterr().out
    assert "font Charter" in out
    assert "XCharter-Roman outside the text: ‖" in out
    assert "doc.tex:2:19  “大” in STSong" in out


def test_no_pdf_skips_the_stage(tmp_path):
    tex = tmp_path / "doc.tex"
    tex.write_text("\\begin{document}\nThe road.\n\\end{document}\n")
    run = check_file(tex, [fonts], Options(), gazetteer=None)
    assert run.results[0][1] == "no PDF beside the .tex (typeset it first)"
