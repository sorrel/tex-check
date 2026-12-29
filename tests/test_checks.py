import shutil

import pytest

from texcheck.checks import Settings, grammar, punctuation, repeats, resolve, spelling
from texcheck.cli import main
from texcheck.latex import extract
from texcheck.prose import Source


def body(text: str) -> str:
    return "\\documentclass{article}\n\\usepackage{x}\n\\begin{document}\n" + text + "\n\\end{document}\n"


def messages(stage, tex, **settings):
    prose = extract(body(tex))
    return [f.message for f in stage.run(prose, Settings(**settings))]


# ── extraction ──────────────────────────────────────────────────────────────

def test_preamble_and_commands_are_not_prose():
    prose = extract(body(r"\noindent Hello \textbf{world}.\label{x} % hidden"))
    assert prose.text.strip() == "Hello world."


def test_offsets_point_back_into_the_source():
    src = body(r"Word \textbf{the} end")
    prose = extract(src)
    k = prose.text.index("the")
    start, end = prose.source_span(k, k + 3)
    assert src[start:end] == "the"
    assert Source(src).line_col(start) == (4, 14)


def test_footnotes_are_lifted_out():
    prose = extract(body(r"It was seen\footnote{A note here.}. Then more."))
    assert "It was seen. Then more." in prose.text
    assert "A note here." in prose.text


def test_line_breaks_and_quotes():
    prose = extract(body(r"\begin{words}{\say{Oranges}\\say the bells}\end{words} \bsq{p}"))
    assert "“Oranges”" in prose.text and "say the bells" in prose.text
    assert "‘p’" in prose.text
    assert "”\n\nsay" in prose.text


def test_maths_and_verbatim_are_skipped():
    prose = extract(body("Cost $x^2$ pounds.\n\\begin{verbatim}teh teh\\end{verbatim}"))
    assert "teh" not in prose.text
    assert "Cost 0 pounds." in prose.text


def test_dropped_arguments():
    prose = extract(body(r"A\vspace{3pt} B\setcounter{page}{2} C \href{http://x}{link}"))
    assert prose.text.split() == ["A", "B", "C", "link"]


def test_horizontal_space_separates_words():
    prose = extract(body(r"fingers slip\hspace{39pt}between\hspace*{10pt}desire\quad end"))
    assert prose.text.split() == ["fingers", "slip", "between", "desire", "end"]


def test_space_before_horizontal_space_is_not_a_double_space():
    tex = r"the edge of sight \hspace{17pt}and layered sweat \quad on, but  here"
    assert messages(punctuation, tex) == ["double space"]


def test_contents_lines_are_not_prose():
    prose = extract(body(
        r"\addcontentsline{toc}{chapter}{\protect\numberline{}Poems for Children}"
        r"\addtocontents{toc}{\protect\vspace{4pt}}Text."))
    assert prose.text.strip() == "Text."


# ── stages ─────────────────────────────────────────────────────────────────

def test_repeats_across_markup_and_lines():
    assert messages(repeats, "in the \\textbf{the} end") == ["“the the”"]
    assert messages(repeats, "in the\nthe end") == ["“the the”"]


def test_repeats_not_across_punctuation_or_lyric_lines():
    assert messages(repeats, "no, no") == []
    assert messages(repeats, "baby\\\\baby") == []


def test_punctuation():
    found = messages(punctuation, "One  two , three,, four.. five,six (seven )")
    assert "double space" in found
    assert "space before punctuation" in found
    assert "doubled punctuation" in found
    assert "two full stops (one, or an ellipsis?)" in found
    assert "no space after punctuation" in found
    assert "space before closing bracket" in found


def test_words_run_together_after_markup():
    found = messages(punctuation, r"written by\textbf{The Author}")
    assert found == ["words run together (missing space?)"]


def test_punctuation_leaves_good_text_alone():
    assert messages(punctuation, "Well... fine, etc., and (yes) 1,000 St. Bedes.") == []


def test_double_space_from_removed_command_is_ignored():
    assert messages(punctuation, "one \\label{x} two") == []


def test_unbalanced_brackets():
    assert messages(punctuation, "a (b c") == ["unclosed “(”"]


def test_grammar():
    found = " | ".join(messages(grammar, "A apple could of been more then its a i think. then her's"))
    for bit in ("should it be “an”", "“could of”", "“than”", "“it's”", "lower-case “i”", "capital", "“hers”"):
        assert bit in found


def test_grammar_exceptions():
    assert messages(grammar, "A unicorn, an hour, an LP, a one-off, etc. and so on.") == []


@pytest.mark.parametrize("text", [
    "The ladder leant against it's wall.", "The cat slept in it’s", "From it's window you see the sea.",
    "It was on it's last legs.",
])
def test_its_after_a_preposition(text):
    assert len(found := messages(grammar, text)) == 1
    assert "should it be “its”" in found[0]


def test_its_own_is_reported_once():
    assert messages(grammar, "It stood on it's own.") == ["“it's own”: should it be “its own”?"]


@pytest.mark.parametrize("text", [
    "We stay in, for it's better to wait.", "When that's over it's time to go.",
    "From now on it's easy.", "From then on it’s easy.", "Later on it's cold.",
    "He began with It's all over now.", "It was in its place.", "She came in; it's late.",
])
def test_its_that_is_right(text):
    assert messages(grammar, text) == []


@pytest.mark.skipif(not shutil.which("aspell"), reason="aspell not installed")
def test_spelling(tmp_path):
    words = tmp_path / "w.txt"
    words.write_text("Tobermory\n")
    tex = r"I recieve \textbf{Zorblax} at Tobermory and Qwzx."
    found = spelling.run(extract(body(tex)), Settings(wordlists=[words]))
    assert {f.group for f in found} == {"recieve", "Qwzx"}
    assert "receive" in next(f for f in found if f.group == "recieve").suggestions


needs_aspell = pytest.mark.skipif(not shutil.which("aspell"), reason="aspell not installed")


@needs_aspell
def test_urls_are_not_spell_checked():
    tex = r"Printed by them (https://youloveprint.co.uk) and see elmandash.co.uk today."
    assert messages(spelling, tex) == []


@needs_aspell
def test_words_beside_urls_still_are():
    assert messages(spelling, r"A lyrca at https://example.com/x.") == ["lyrca"]


def test_resolve_aliases_and_order():
    assert [s.NAME for s in resolve(["spell", "repeat"])] == ["repeats", "spelling"]
    with pytest.raises(ValueError):
        resolve(["nonsense"])


def test_cli_exit_codes(tmp_path, capsys):
    good, bad = tmp_path / "good.tex", tmp_path / "bad.tex"
    good.write_text(body("All is well."))
    bad.write_text(body("All is is well."))
    assert main([str(good), "--only", "repeats"]) == 0
    assert main([str(bad), "--only", "repeats", "--json"]) == 1
    assert '"line": 4' in capsys.readouterr().out


def test_bold_names_are_not_repeats():
    assert messages(repeats, r"by \textbf{Duran Duran} and \textbf{The The}") == []


# ── place names ────────────────────────────────────────────────────────────

GEONAMES_ROWS = (
    "1\tGrasmere\tGrasmere\t\t54.4\t-3.0\tP\tPPL\n"
    "2\tTurku\tTurku\tAbo,Åbo,Турку\t60.4\t22.2\tP\tPPLA\n"
    "3\tHer\tHer\t\t0\t0\tP\tPPL\n"
)


def test_gazetteer_tokens_keep_latin_alternates_only():
    from texcheck.places import tokens_from
    words = tokens_from(GEONAMES_ROWS, with_alternates=True)
    assert {"Grasmere", "Turku", "Abo", "Åbo", "Her"} <= words
    assert "Турку" not in words


def test_is_place_needs_a_capital_and_a_long_enough_possessive():
    from texcheck.places import is_place
    places = {"Grasmere", "Her"}
    assert is_place("Grasmere", places)
    assert is_place("Grasmere's", places)
    assert not is_place("grasmere", places)
    assert not is_place("Her's", places)


@pytest.mark.skipif(not shutil.which("aspell"), reason="aspell not installed")
def test_spelling_accepts_places_and_counts_them():
    settings = Settings(places={"Llanberis"})
    found = spelling.run(extract(body("From Llanberis I recieve post. llanberis")), settings)
    assert {f.group for f in found} == {"recieve", "llanberis"}
    assert settings.stats["spelling"]["places"] == 1


# ── hyphenated words ───────────────────────────────────────────────────────


def test_compounds_are_found_whole():
    text = "an absent-mindedly resigned, well-to-do man; mindedly"
    whole = [spelling.compound(text, text.index(part), text.index(part) + len(part))
             for part in ("mindedly", "to", "man")]
    assert whole == ["absent-mindedly", "well-to-do", None]


@needs_aspell
def test_a_fragment_passes_when_the_whole_word_is_known(monkeypatch):
    from texcheck import dictionaries
    monkeypatch.setattr(dictionaries, "load", lambda path=None: {"absentmindedly"})
    tex = r"\textbf{absent-mindedly resigned}, she said absent-mindedly; but mindedly alone."
    found = spelling.run(extract(body(tex)), Settings())
    assert [f.message for f in found] == ["mindedly"]
    assert found[0].start > extract(body(tex)).text.index("but")


@needs_aspell
def test_the_right_accent_is_suggested_first(monkeypatch, tmp_path):
    from texcheck import dictionaries
    monkeypatch.setattr(dictionaries, "load", lambda path=None: {"cliches", "clichés"})
    words = tmp_path / "w.txt"
    words.write_text("Zébràs\n")
    found = spelling.run(extract(body(r"the clich\`es, Zèbras and ZEBRAS")), Settings(wordlists=[words]))
    assert [(f.message, f.suggestions[0]) for f in found] == [("clichès", "clichés"), ("Zèbras", "Zébràs")]


@needs_aspell
def test_a_rightly_accented_word_is_not_reported(monkeypatch):
    from texcheck import dictionaries
    monkeypatch.setattr(dictionaries, "load", lambda path=None: {"éclairs", "eclairs", "synthesisers"})
    monkeypatch.setattr(dictionaries, "ask_macos", lambda words, **kw: {"crêpe"} & set(words))
    tex = r"\'Eclairs, \'eclairs, a cr\^epe, a cr\`epe and synthesisers"
    assert messages(spelling, tex) == ["crèpe", "synthesisers"]


@needs_aspell
def test_macos_and_word_lists_vouch_for_compounds(monkeypatch, tmp_path):
    from texcheck import dictionaries
    monkeypatch.setattr(dictionaries, "ask_macos",
                        lambda words, **kw: {w for w in words if w == "sixty-seater"})
    words = tmp_path / "w.txt"
    words.write_text("zorb-blaxing\n")
    tex = "a sixty-seater coach, zorb-blaxing all the way"
    assert messages(spelling, tex, wordlists=[words]) == []


# ── brackets across lines of verse ─────────────────────────────────────────


def test_a_bracket_may_close_lines_later_in_verse():
    verse = ("\\hspace{1em}(when I was very small\\\\\nI was often scared\\\\\n"
             "and the night was long\\\\\n\\hspace{1em}so the dark was bigger)\\\\\n")
    assert messages(punctuation, verse) == []


def test_but_not_across_prose():
    prose = ("(This opens in a short line.\n\n" + "This paragraph of prose is long enough, "
             "at well over twelve words, to count as prose and not verse.\n\nIt closes) here.")
    assert messages(punctuation, prose) == ["unclosed “(”", "unmatched “)”"]


def test_unpaired_brackets_in_verse_are_still_found():
    assert messages(punctuation, "a line (opens\\\\\nand never\\\\\ncloses\\\\\n") == ["unclosed “(”"]


def test_nor_from_a_line_of_prose():
    tex = ("(This long opening paragraph of prose runs on to well over twelve words in all.\n\n"
           "a short line)\\\\\n")
    assert messages(punctuation, tex) == ["unclosed “(”", "unmatched “)”"]


# ── \noindent and a lower-case start: the paragraph before goes on ──────────


def test_noindent_lower_case_continues_the_paragraph():
    tex = "We played the pubs,\n\n\\noindent \\hspace{5pt}especially at the Castle.\n\n\\noindent Then"
    text = extract(body(tex)).text
    assert [" ".join(p.split()) for p in text.split("\n\n") if p.strip()] == [
        "We played the pubs, especially at the Castle.", "Then"]


def test_noindent_never_joins_a_heading_to_its_text():
    text = extract(body("\\section{Early days}\n\\noindent the band began")).text
    assert [p.strip() for p in text.split("\n\n") if p.strip()] == ["Early days", "the band began"]


@pytest.mark.parametrize(("tex", "text"), [
    (r"caf\'e", "café"),
    (r"caf\'{e}", "café"),
    (r"caf\' e", "café"),
    (r"na\"{\i}ve", "naïve"),
    (r"na\"\i ve", "naïve"),
    (r"fa\c{c}ade", "façade"),
    (r"fa\c cade", "façade"),
    (r"\v{S}koda", "Škoda"),
    (r"\`a la", "à la"),
    (r"Erd\H{o}s", "Erdős"),
    (r"\r{A}ngstr\"om", "Ångström"),
])
def test_accents_join_their_letter(tex, text):
    assert extract(body(tex)).text.strip() == text


def test_an_accented_letter_points_at_its_letter():
    src = body(r"the caf\'e here")
    prose = extract(src)
    k = prose.text.index("é")
    assert src[prose.offsets[k]] == "e"
    assert src[prose.offsets[k + 1]] == " "


def test_an_accent_on_nothing_drops_away():
    assert extract(body(r"a\'{} b")).text.strip() == "a b"


# ── punctuation: suggestions ────────────────────────────────────────────────


def test_two_spaces_before_a_mark_are_one_finding():
    assert messages(punctuation, "One  , two") == ["space before punctuation"]


def test_no_space_is_suggested_before_a_footnote():
    prose = extract(body(r"We walked home.\footnote{Slowly.}Then it rained."))
    [found] = [f for f in punctuation.run(prose, Settings()) if f.message == "no space after sentence end"]
    assert found.suggestions == []
