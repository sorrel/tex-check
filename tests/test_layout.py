"""Layout checks on the typeset lines: lone I at the edges, stacks, runts."""

import importlib
from itertools import pairwise

import pytest

from texcheck.checks import Settings, layout
from texcheck.latex import extract
from texcheck.pdfwords import Word

LEFT, RIGHT, CHAR = 40.0, 340.0, 5.0


def line(y: float, text: str, full: bool = True, indent: float = 0.0) -> list[Word]:
    """Words of one typeset line; a full line is justified to RIGHT."""
    words, x = [], LEFT + indent
    for token in text.split():
        words.append(Word(token, x, x + CHAR * len(token), y))
        x += CHAR * (len(token) + 1)
    if full and len(words) > 1:
        stretch = (RIGHT - words[-1].x1) / (len(words) - 1)
        words = [Word(w.text, w.x0 + i * stretch, w.x1 + i * stretch, w.y) for i, w in enumerate(words)]
    return words


def page(*lines: list[Word]) -> list[Word]:
    return [word for words in lines for word in words]


def hits(*pages) -> list[str]:
    return [h.message for h in layout.find(list(pages))]


def test_one_word_on_the_last_line_of_a_paragraph():
    assert hits(page(
        line(600, "we waited by the gate until the rain stopped and then we"),
        line(588, "went.", full=False),
    )) == ["one word on the last line of a paragraph: “went.”"]


def test_a_short_last_line_of_two_words_is_fine():
    assert hits(page(
        line(600, "we waited by the gate until the rain stopped and then we"),
        line(588, "went home.", full=False),
    )) == []


def test_a_one_line_paragraph_is_not_a_runt():
    assert hits(page(line(600, "Contents", full=False))) == []


def test_lone_is_on_the_same_side_of_one_paragraph():
    assert hits(page(
        line(600, "I was late and so we"),
        line(588, "went back and the road was dark but"),
        line(576, "I saw the house was there, lit up.", full=False),
    )) == ["2 lone “I”s down the left of this paragraph (lines 1, 3)"]


def test_lone_is_on_opposite_sides_are_fine():
    assert hits(page(
        line(600, "it was late and so I"),
        line(588, "I went back and the road was dark but"),
        line(576, "the house was there, lit up.", full=False),
    )) == []


def test_each_side_of_a_paragraph_is_reported_by_itself():
    found = layout.find([page(
        line(600, "I was late and the rain was heavy so I"),
        line(588, "went back along the dark road and"),
        line(576, "I found that the house was there and I"),
        line(564, "went in by the back door.", full=False),
    )])
    assert [h.message for h in found] == [
        "2 lone “I”s down the left of this paragraph (lines 1, 3)",
        "2 lone “I”s down the right of this paragraph (lines 1, 3)"]
    assert found[0].word.x0 == LEFT and found[1].word.x1 == pytest.approx(RIGHT)


def test_one_lone_i_is_fine():
    assert hits(page(
        line(600, "it was late and the road went on so I"),
        line(588, "went back and the house was there, lit up.", full=False),
    )) == []


def test_lone_is_in_separate_paragraphs_are_fine():
    paragraphs = []
    y = 600
    for _ in range(3):
        paragraphs.append(line(y, "and then later in the evening, I"))
        paragraphs.append(line(y - 12, "went home again.", full=False))
        y -= 24
    assert not any("lone" in h for h in hits(page(*paragraphs)))


def test_lone_is_in_a_paragraph_that_goes_on_overleaf():
    assert hits(page(
        line(600, "it was late and the rain was heavy so I"),
        line(588, "went back along the road in the dark and I"),
        line(576, "found the house was there with a lamp lit up"),
    )) == ["2 lone “I”s down the right of this paragraph (lines 1, 2)"]


def test_same_word_starting_two_lines_running():
    assert hits(page(
        line(600, "their gate was shut and the dog was barking at"),
        line(588, "their gate as if it knew we were there.", full=False),
    )) == ["“their” starts two lines running"]  # the two “gate”s overlap by only half


def test_same_word_ending_two_lines_running():
    found = hits(page(
        line(600, "we waited by the gate until it was late, with"),
        line(588, "the dog barking and running round with"),
        line(576, "round.", full=False),
    ))
    assert "“with” ends two lines running" in found


def test_short_words_starting_or_ending_lines_are_fine():
    """Under four letters: "the" at both ends here."""
    assert hits(page(
        line(600, "The gate was shut and a dog was barking at the"),
        line(588, "the man who had come up from a village by the"),
        line(576, "river.", full=False),
    )) == ["one word on the last line of a paragraph: “river.”"]


def test_word_directly_above_the_same_word():
    upper = [Word("over", 40, 60, 600), Word("the", 100, 115, 600), Word("garden", 150, 180, 600),
             Word("wall", 320, 340, 600)]
    lower = [Word("into", 40, 60, 588), Word("a", 100, 105, 588), Word("garden,", 150.4, 183, 588),
             Word("shed", 320, 340, 588)]
    assert hits(upper + lower) == ["“garden” directly above “garden”"]


def test_a_point_out_of_line_is_not_directly_above():
    assert hits(_stacked(150, 151)) == []


@pytest.mark.parametrize("word", ["the", "was", "it’s"])
def test_a_word_under_four_letters_is_not_directly_above(word):
    assert hits(_stacked(150, 150, word=word)) == []


def test_a_four_letter_word_is_directly_above():
    assert hits(_stacked(150, 150, word="road")) == ["“road” directly above “road”"]


def test_not_above_when_only_near():
    upper = [Word("over", 40, 60, 600), Word("garden", 150, 180, 600), Word("wall", 320, 340, 600)]
    lower = [Word("into", 40, 60, 588), Word("garden", 200, 230, 588), Word("shed", 320, 340, 588)]
    assert hits(upper + lower) == []


def test_page_numbers_are_ignored():
    assert hits(page(
        line(600, "we waited by the gate until the rain stopped and then we"),
        line(588, "went home.", full=False),
        line(40, "16", full=False),
    )) == []


def test_findings_are_mapped_back_to_the_source(tmp_path, monkeypatch):
    tex = tmp_path / "doc.tex"
    tex.write_text("\\begin{document}\nWe waited by the gate until the rain\nstopped and then we went.\n\\end{document}\n")
    (tmp_path / "doc.pdf").write_bytes(b"%PDF")
    monkeypatch.setattr(layout.pdfwords, "read", lambda pdf, **kw: [page(
        line(600, "We waited by the gate until the rain stopped and then we"),
        line(588, "went.", full=False),
    )])
    prose = extract(tex.read_text())
    [finding] = layout.run(prose, Settings(pdf=tmp_path / "doc.pdf"))
    assert prose.text[finding.start:finding.end] == "went"
    assert "PDF page 1" in finding.note


def test_hyphenated_words_still_map(tmp_path, monkeypatch):
    """A word split across lines (pota-/toes) must not throw the matching off."""
    src = "\\begin{document}\nThere were potatoes too and the gate was shut and so.\n\\end{document}\n"
    monkeypatch.setattr(layout.pdfwords, "read", lambda pdf, **kw: [page(
        line(600, "There were pota-"),
        line(588, "toes too and the gate was shut and"),
        line(576, "so.", full=False),
    )])
    prose = extract(src)
    found = layout.run(prose, Settings(pdf=tmp_path / "doc.pdf"))
    assert [prose.text[f.start:f.end] for f in found] == ["so"]


def test_no_pdf_skips_the_stage(tmp_path):
    with pytest.raises(layout.Skipped, match="no PDF"):
        layout.run(extract("x"), Settings(pdf=None))


def test_a_stray_mark_at_the_page_edge_does_not_move_the_margin():
    stray = [Word(".", 0, 0.5, 300)]
    assert hits(page(
        line(600, "their gate was shut and the dog was barking at"),
        line(588, "their dog as if it knew we were there and so"),
        line(576, "went home.", full=False),
        stray,
    ))[0] == "“their” starts two lines running"


def test_glued_lines_are_split_into_the_books_words():
    """PDFKit sometimes runs a whole line together with no gaps to split on."""
    glued = [Word("Leeds,inKentorDevonshire:Hatfield", 40, 230, 600)]
    vocab = {"leeds", "in", "kent", "or", "devonshire", "hatfield"}
    [words] = layout.unglue([glued], vocab)
    assert [w.text for w in words] == ["Leeds,", "in", "Kent", "or", "Devonshire:", "Hatfield"]
    assert words[0].x0 == 40 and words[-1].x1 == 230
    assert all(a.x1 <= b.x0 for a, b in pairwise(words))


def test_a_long_word_of_the_book_is_left_whole():
    word = [Word("unselfconsciously", 40, 120, 600)]
    assert layout.unglue([word], {"unselfconsciously", "un", "self"}) == [word]


def test_a_glued_line_starting_with_a_hyphenation_tail_still_splits():
    glued = [Word("ingintothenight,underthestars.", 40, 200, 600)]
    vocab = {"into", "the", "night", "under", "stars"}
    [words] = layout.unglue([glued], vocab)
    assert [w.text for w in words] == ["ing", "into", "the", "night,", "under", "the", "stars."]


def test_a_heading_is_not_a_runt():
    assert hits(page(
        line(600, "we waited by the gate until the rain stopped and then we"),
        line(588, "Preface", full=False),
    )) == []


def test_one_line_with_i_at_both_ends_is_fine():
    assert hits(page(
        line(600, "I knew the road was long and so I"),
        line(588, "went.", full=False),
    )) == ["one word on the last line of a paragraph: “went.”"]


def test_messages_keep_the_word_as_written():
    assert hits(page(
        line(600, "I knew the road was long and the dog"),
        line(588, "I thought, would be fine at home.", full=False),
    )) == ["2 lone “I”s down the left of this paragraph (lines 1, 2)"]


def test_titles_are_not_compared():
    """A section or chapter title is not part of the running text."""
    heading = line(588, "Their Road", full=False)
    pages = [page(
        line(600, "their last words of the chapter before this one were", ),
        line(594, "their end.", full=False),
        heading,
        line(576, "Their road ran on and the dog ran with it, and we ran"),
        line(564, "home.", full=False),
    )]
    titles = {id(w) for w in pages[0] if w in heading}
    assert "“Their” starts two lines running" not in [h.message for h in layout.find(pages, titles)]
    assert sorted(h.message for h in layout.find(pages, titles)) == [
        "one word on the last line of a paragraph: “home.”",
        "“their” starts two lines running",
    ]


def test_prose_records_where_titles_are():
    prose = extract("\\begin{document}\n\\section{The Road}\nThe road ran on.\n\\end{document}\n")
    [(start, end)] = prose.titles
    assert prose.text[start:end] == "The Road"


def test_title_lines_are_found_through_the_source(tmp_path, monkeypatch):
    src = ("\\begin{document}\n\\section{The Walk}\n"
           "The walk was long and the dog was tired and so were we all by then.\n\\end{document}\n")
    monkeypatch.setattr(layout.pdfwords, "read", lambda pdf, **kw: [page(
        line(600, "The Walk", full=False),
        line(588, "The walk was long and the dog was tired and so were we"),
        line(576, "all by then.", full=False),
    )])
    assert layout.run(extract(src), Settings(pdf=tmp_path / "doc.pdf")) == []


def test_a_word_partly_above_at_an_angle_is_fine():
    """Only a word squarely on top of itself looks wrong; askew is fine."""
    upper = [Word("over", 40, 60, 600), Word("garden", 150, 180, 600), Word("wall", 320, 340, 600)]
    lower = [Word("into", 40, 60, 588), Word("garden", 156, 186, 588), Word("shed", 320, 340, 588)]
    assert hits(upper + lower) == []  # shifted by a fifth of its width


def _stacked(*xs: float, word: str = "garden") -> list[Word]:
    """Three-word lines with `word` in the middle at each x, from the top down."""
    firsts, lasts = ["over", "into", "past", "from"], ["wall", "shed", "gate", "lane"]
    words = []
    for n, x in enumerate(xs):
        y = 600 - 12 * n
        words += [Word(firsts[n], 40, 60, y), Word(word, x, x + 30, y), Word(lasts[n], 320, 340, y)]
    return words


def test_three_of_a_word_one_above_another_at_an_angle():
    # Each a third of its width along from the one above: too askew for a pair.
    assert hits(_stacked(150, 160, 170)) == [
        "“garden” on 3 lines running, one above another"]


def test_a_stack_squarely_on_top_is_reported_once():
    assert hits(_stacked(150, 150, 150)) == [
        "“garden” on 3 lines running, one above another"]


def test_four_running_is_one_stack_of_its_own_kind():
    assert kinds(_stacked(150, 160, 170, 180)) == [("tall-stack", "“garden” on 4 lines running, one above another")]


def test_four_running_may_lean_further_than_three():
    # Each over three-quarters of its width along: too far for three, not for four.
    assert hits(_stacked(150, 174, 198)) == []
    assert kinds(_stacked(150, 174, 198, 222)) == [("tall-stack", "“garden” on 4 lines running, one above another")]


def kinds(*pages) -> list[tuple[str, str]]:
    return [(h.kind, h.message) for h in layout.find(list(pages))]


@pytest.mark.parametrize("lines", [3, 4])
def test_a_word_under_four_letters_is_not_a_stack(lines):
    assert hits(_stacked(*[150] * lines, word="the")) == []


@pytest.mark.parametrize("lines", [3, 4])
def test_a_four_letter_word_is_a_stack(lines):
    assert hits(_stacked(*[150] * lines, word="road")) == [
        f"“road” on {lines} lines running, one above another"]


def test_two_askew_is_not_a_stack():
    assert hits(_stacked(150, 160)) == []


def test_words_that_do_not_overlap_are_not_a_stack():
    assert hits(_stacked(150, 185, 220)) == []


def test_a_stack_of_first_words_is_left_to_starts():
    found = hits(page(
        line(600, "then we waited by the gate until the rain stopped"),
        line(588, "then we walked down to the river and back"),
        line(576, "then the day went on until it was dark"),
    ))
    assert not any("lines running, one above another" in h for h in found)
    assert "“then” starts two lines running" in found


# ── headings at the foot of a page, part pages on the left ──

def _with_heading(after: int, then: list[Word] | None = None):
    """A page of text, a heading, `after` lines below it; then a next page."""
    heading = line(588 - 12 * 5, "The Road", full=False)
    first = page(*[line(600 - 12 * n, "the last words of the chapter before ran on and on")
                   for n in range(5)], heading,
                 *[line(564 - 12 * n, "the road ran on and the dog ran with it and on")
                   for n in range(after)])
    second = then if then is not None else page(line(600, "and we ran all the way home.", full=False))
    return [first, second], {id(w) for w in heading}


@pytest.mark.parametrize("after", [0, 1, 2])
def test_a_heading_with_too_few_lines_below_it_before_the_page_turns(after):
    pages, titles = _with_heading(after)
    assert [(h.kind, h.page, h.message) for h in layout.find(pages, titles)
            if h.kind == "title-foot"] == [
        ("title-foot", 0, f"heading “The Road” at the foot of the page, {after} "
                          f"line{'' if after == 1 else 's'} of text below it")]


def test_a_heading_with_enough_lines_below_it_is_fine():
    pages, titles = _with_heading(3)
    assert [h for h in layout.find(pages, titles) if h.kind == "title-foot"] == []


def test_a_heading_on_the_last_page_or_before_another_heading_is_fine():
    """Nothing follows it overleaf, so the text below it is all there is."""
    pages, titles = _with_heading(1, then=[])
    assert [h for h in layout.find(pages, titles) if h.kind == "title-foot"] == []
    nxt = line(600, "Next Chapter", full=False)
    pages, titles = _with_heading(1, then=page(nxt))
    assert [h for h in layout.find(pages, titles | {id(w) for w in nxt})
            if h.kind == "title-foot"] == []


def _part_book(part_at: int) -> list[list[Word]]:
    text = page(line(600, "the road ran on and the dog ran with it and on"),
                line(588, "home.", full=False))
    pages = [text for _ in range(4)]
    pages[part_at] = page(line(498, "The 1980s", full=False))
    return pages


def test_a_part_page_on_the_left_is_reported():
    hits_ = [h for h in layout.find(_part_book(1), parts=["the 1980s"]) if h.kind == "part-left"]
    assert [(h.page, h.part, h.message) for h in hits_] == [
        (1, 0, "part page “The 1980s” is on a left-hand page (page 2)")]


def test_a_part_page_on_the_right_is_fine():
    assert [h for h in layout.find(_part_book(2), parts=["the 1980s"]) if h.kind == "part-left"] == []


def _blanks(pages) -> list[tuple[int, int | None, str]]:
    return [(h.page, h.part, h.message) for h in layout.find(pages, parts=["the 1980s", "the 1990s"])
            if h.kind == "part-blank"]


def test_a_blank_page_after_a_part_page_is_reported():
    """The text may start on the left-hand page straight after a part's page."""
    pages = [*_part_book(2), _part_book(0)[0]]
    pages[3] = []                      # blank: no words at all
    assert _blanks(pages) == [(2, 0, "blank page after part page “The 1980s” (page 4)")]


def test_text_straight_after_a_part_page_is_fine():
    assert _blanks(_part_book(2)) == []


def test_a_blank_page_between_two_part_pages_is_needed():
    """It keeps the second part on a right-hand page too."""
    pages = [*_part_book(0)[:3], [], page(line(498, "The 1990s", full=False)), _part_book(0)[0]]
    pages[2] = page(line(498, "The 1980s", full=False))
    assert _blanks(pages) == []


def test_prose_records_which_titles_are_parts():
    prose = extract("\\begin{document}\n\\part{The 1980s}\n\\chapter{One}\nText.\n\\end{document}\n")
    [(start, end)] = prose.parts
    assert prose.text[start:end] == "The 1980s"
    assert len(prose.titles) == 2


def test_a_part_page_finding_points_at_the_part(tmp_path, monkeypatch):
    src = ("\\begin{document}\nIntro text here.\n\\part{The 1980s}\n"
           "\\chapter{One}\nThe road ran on.\n\\end{document}\n")
    monkeypatch.setattr(layout.pdfwords, "read", lambda pdf, **kw: [
        page(line(600, "Intro text here.", full=False)),
        page(line(498, "The 1980s", full=False)),
        page(line(600, "One", full=False), line(588, "The road ran on.", full=False))])
    prose = extract(src)
    [found] = layout.run(prose, Settings(pdf=tmp_path / "doc.pdf"))
    assert found.group == "part-left"
    assert prose.text[found.start:found.end] == "The 1980s"


# ── a paragraph's last line alone at the top, first line alone at the foot ──

FULL = "the gate was shut and the dog was barking at the gate as if"


def _kinds(pages, kind: str, titles=frozenset(), parts=()) -> list[tuple[int, int, str]]:
    return [(h.page, h.line, h.message) for h in layout.find(list(pages), titles, parts) if h.kind == kind]


def test_a_paragraphs_last_line_alone_at_the_top_of_a_page():
    pages = [page(line(600, FULL), line(588, FULL)),
             page(line(600, "all the way back to the house.", full=False),
                  line(588, FULL, indent=15), line(576, FULL), line(564, "and on.", full=False))]
    assert _kinds(pages, "widow") == [
        (1, 1, "last line of a paragraph alone at the top of the page: “all the way back to the house.”")]


ENDED = "the gate was shut and the dog was barking at the old gate."


@pytest.mark.parametrize(("next_y", "indent"), [(576, 0), (588, 15)])
def test_a_last_line_as_wide_as_the_text_alone_at_the_top(next_y, indent):
    """It fills the line: the gap or the indent below says the paragraph ended."""
    pages = [_full_page(), page(line(600, ENDED), line(next_y, FULL, indent=indent),
                                *[line(next_y - 12 * n, FULL) for n in range(1, 9)])]
    assert _kinds(pages, "widow") == [
        (1, 1, f"last line of a paragraph alone at the top of the page: “{ENDED}”")]


def test_a_full_first_line_ending_a_sentence_is_fine_if_the_paragraph_goes_on():
    pages = [_full_page(), page(line(600, ENDED), *[line(588 - 12 * n, FULL) for n in range(9)])]
    assert _kinds(pages, "widow") == []


def test_a_one_line_paragraph_at_the_top_is_not_a_last_line():
    """Indented itself, so it starts a paragraph."""
    pages = [_full_page(), page(line(600, ENDED, indent=15), line(588, FULL, indent=15),
                                *[line(576 - 12 * n, FULL) for n in range(8)])]
    assert _kinds(pages, "widow") == []


def test_a_last_line_alone_above_a_heading():
    heading = line(570, "The Road", full=False)
    pages = [_full_page(), page(line(600, "and so it ended.", full=False), heading,
                                *[line(546 - 12 * n, FULL) for n in range(6)])]
    assert [p for p, _, _ in _kinds(pages, "widow", titles={id(w) for w in heading})] == [1]


def test_a_page_ending_a_line_or_two_above_the_usual_foot_still_runs_on():
    higher = page(*[line(600 - 12 * n, FULL) for n in range(8)])   # 24 pt up
    pages = [_full_page(), _full_page(), higher,
             page(line(600, "and so it ended.", full=False), *[line(588 - 12 * n, FULL) for n in range(9)])]
    assert [p for p, _, _ in _kinds(pages, "widow")] == [3]


def test_a_paragraph_that_goes_on_down_the_page_is_fine():
    pages = [page(line(600, FULL)),
             page(line(600, FULL), line(588, "and so it ended.", full=False),
                  *[line(576 - 12 * n, FULL) for n in range(6)])]
    assert _kinds(pages, "widow") == []


def test_a_new_paragraph_at_the_top_of_a_page_is_fine():
    """The page before ended its paragraph, so this short line is all of one."""
    pages = [page(line(600, FULL), line(588, "and so it ended.", full=False)),
             page(line(600, "Yes.", full=False), line(588, FULL))]
    assert _kinds(pages, "widow") == []


def test_a_short_line_at_the_top_that_does_not_end_a_paragraph_is_fine():
    """A line cut short by a picture, say: no full stop, so not a paragraph's end."""
    pages = [page(line(600, FULL)), page(line(600, "the wood was", full=False))]
    assert _kinds(pages, "widow") == []


def test_a_paragraphs_first_line_alone_at_the_foot_of_a_page():
    pages = [page(line(600, FULL), line(588, "and so it ended.", full=False),
                  line(576, "The next day, walking down to the road in the rain, we", indent=15)),
             page(line(600, FULL), line(588, "and on.", full=False))]
    assert _kinds(pages, "orphan") == [
        (0, 3, "first line of a paragraph alone at the foot of the page: “The next day, walking down…”")]


def test_two_lines_of_a_paragraph_at_the_foot_are_fine():
    pages = [page(line(600, "and so it ended.", full=False), line(588, FULL), line(576, FULL)),
             page(line(600, "and on.", full=False))]
    assert _kinds(pages, "orphan") == []


def test_a_first_line_at_the_foot_is_fine_on_the_last_page_or_before_a_heading():
    last = [line(600, FULL), line(588, "and so it ended.", full=False), line(576, FULL)]
    assert _kinds([page(*last)], "orphan") == []
    heading = line(600, "The Road", full=False)
    pages = [page(*last), page(heading, line(588, FULL))]
    assert _kinds(pages, "orphan", titles={id(w) for w in heading}) == []


def test_a_first_line_at_the_foot_after_a_heading_is_left_to_the_heading_check():
    heading = line(588, "The Road", full=False)
    pages = [page(line(600, FULL), heading, line(576, FULL)), page(line(600, "and on.", full=False))]
    titles = {id(w) for w in heading}
    assert _kinds(pages, "orphan", titles) == []
    assert [k for _, _, k in _kinds(pages, "title-foot", titles)]


def test_no_widow_or_orphan_across_a_part_page():
    pages = [page(line(600, "and so it ended.", full=False), line(588, FULL)),
             page(line(498, "The 1980s", full=False)),
             page(line(600, "It began.", full=False), line(588, FULL))]
    found = layout.find(pages, parts=["the 1980s"])
    assert [h.kind for h in found if h.kind in ("widow", "orphan")] == []


def test_no_lone_lines_where_the_text_stops_short_of_the_foot():
    """Front matter, or a page cut short: the text did not run to the foot."""
    body_page = page(*[line(600 - 12 * n, FULL) for n in range(10)])   # foot at 492
    short = page(line(600, FULL), line(588, "Set in type by:", full=False),
                 line(576, "Copyright 2023, all rights reserved and so on and on"))
    found = layout.find([short, body_page, body_page, page(line(600, "the end.", full=False))])
    assert [h.kind for h in found if h.kind in ("widow", "orphan")] == ["widow"]   # only the last page


# ── footnotes at the foot of a page; characters the font lacks ──

def _with_notes(*notes: str) -> list[Word]:
    """Ten full lines of text, 12 pt apart, then footnotes set tighter (9 pt)
    below a wider gap (18 pt), the last at the usual foot of the text."""
    foot = 600 - 12 * 9
    notes_y = [foot + 9 * (len(notes) - 1 - n) for n in range(len(notes))]
    last_text = notes_y[0] + 18
    text = [line(last_text + 12 * (9 - n), FULL) for n in range(10)]
    return page(*text, *[line(y, note, full=False) for y, note in zip(notes_y, notes, strict=True)])


def _full_page() -> list[Word]:
    return page(*[line(600 - 12 * n, FULL) for n in range(10)])


def test_a_last_line_alone_after_a_page_with_footnotes():
    pages = [_full_page(), _with_notes("‡The gate was mended in May.", "§The dog was called Rex."),
             page(line(600, "home.", full=False), line(588, FULL, indent=15), *[
                 line(576 - 12 * n, FULL) for n in range(8)])]
    found = [(h.kind, h.page, h.message) for h in layout.find(pages)]
    assert ("widow", 2, "one word alone at the top of the page, the last of its paragraph: “home.”") in found
    assert not [k for k, _, _ in found if k == "runt"]   # said once, as the worse of the two


def test_a_one_line_footnote_is_not_the_pages_last_line_of_text():
    pages = [_full_page(), _with_notes("*It rained."),
             page(line(600, "and so it ended.", full=False), *[line(588 - 12 * n, FULL) for n in range(9)])]
    assert [h.page for h in layout.find(pages) if h.kind == "widow"] == [2]


def test_a_character_the_font_lacks():
    pages = [page(line(600, "the gate was shut�. The dog went on barking and"),
                  line(588, "�It was mended later.", full=False))]
    assert [(h.kind, h.line, h.message) for h in layout.find(pages) if h.kind == "missing-glyph"] == [
        ("missing-glyph", 1, "a character the font lacks, printed as a box: “shut�.”"),
        ("missing-glyph", 2, "a character the font lacks, printed as a box: “�It”")]


def test_footnotes_below_a_quotation_in_smaller_type():
    """The quotation is set as tight as the notes: the notes start at the mark."""
    text = [line(600 - 12 * n, FULL) for n in range(7)]
    quote = [line(510, FULL, indent=3), line(501, "by the side of the road.", full=False, indent=3)]
    notes = [line(492, "‡The road was mended in May.", full=False)]
    find = importlib.import_module("texcheck.checks.layout.find")
    assert find._notes_from(find.body(page(*text, *quote, *notes)), 12) == 9


def test_a_number_starts_a_footnote_only_before_a_capital():
    find = importlib.import_module("texcheck.checks.layout.find")
    assert find._starts_note("1The") and find._starts_note("‡I")
    assert not find._starts_note("2020s,") and not find._starts_note("1996")


def test_a_page_holding_only_a_paragraphs_last_lines():
    pages = [_full_page(), page(line(600, "the dog ran on ahead of us down the road and the gate was"),
                                line(588, "home.", full=False))]
    assert [(h.kind, h.line, h.message) for h in layout.find(pages) if h.kind == "widow"] == [
        ("widow", 1, "only the last 2 lines of a paragraph on the page, ending “home.”")]


def test_a_page_of_a_few_lines_that_goes_on_is_not_a_stub():
    pages = [_full_page(), page(line(600, FULL), line(588, FULL))]
    assert [h for h in layout.find(pages) if h.kind == "widow"] == []


def test_the_marks_after_paragraph_start_a_footnote_too():
    """The books run on past ¶ with single marks (2 December 2026)."""
    find = importlib.import_module("texcheck.checks.layout.find")
    assert all(find._starts_note(mark + "The") for mark in "#◊¦¤•")
