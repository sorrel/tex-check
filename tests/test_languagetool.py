"""LanguageTool: its matches turned into findings, and its local server."""

import re
import shutil

import pytest

from texcheck import languagetool as lt
from texcheck.checks import Settings
from texcheck.checks import languagetool as stage
from texcheck.latex import extract


def match(offset: int, length: int, rule: str, category: str, message: str = "a message",
          replacements: tuple[str, ...] = ()) -> dict:
    """One match as LanguageTool's /v2/check returns it (the parts we read)."""
    return {"offset": offset, "length": length, "message": message,
            "replacements": [{"value": r} for r in replacements],
            "rule": {"id": rule, "category": {"id": category}}}


def body(text: str) -> str:
    return "\\begin{document}\n" + text + "\n\\end{document}\n"


@pytest.fixture
def answers(monkeypatch):
    """Stand in for the server: `answers.reply(text) -> matches` per request."""
    sent: list[str] = []

    class Fake:
        reply = staticmethod(lambda text: [])

    def check(text: str, **kw) -> list[dict]:
        sent.append(text)
        return Fake.reply(text)

    monkeypatch.setattr(stage, "_check", check)
    monkeypatch.setattr(lt, "server", lambda: None)
    Fake.sent = sent
    return Fake


# ── kinds ──

@pytest.mark.parametrize(("rule", "category", "kind"), [
    ("AUXILIARY_DO_WITH_INCORRECT_VERB_FORM", "GRAMMAR", "grammar"),
    ("IT_IS", "TYPOS", "grammar"),
    ("EVERYDAY_EVERY_DAY", "CONFUSED_WORDS", "grammar"),
    ("LICENCE_LICENSE_NOUN_SINGULAR", "AMERICAN_ENGLISH", "british"),
    ("EN_GB_SIMPLE_REPLACE_ZIPPER", "STYLE", "british"),
    ("MISSING_HYPHEN", "PUNCTUATION", "hyphens"),
    ("YEAR_OLD_HYPHEN", "PUNCTUATION", "hyphens"),
    ("EN_COMPOUNDS_HITCH_HIKED", "MISC", "hyphens"),
    ("FULL_TIME", "COMPOUNDING", "hyphens"),
    ("CAFE_DIACRITIC", "TYPOGRAPHY", "hyphens"),
    ("EN_DIACRITICS_REPLACE_ORTHOGRAPHY_FETES", "TYPOS", "hyphens"),
    ("COMMA_COMPOUND_SENTENCE", "PUNCTUATION", "style"),
    ("DOUBLE_PUNCTUATION", "PUNCTUATION", "grammar"),
    ("ENGLISH_WORD_REPEAT_BEGINNING_RULE", "REPETITIONS_STYLE", "style"),
    ("RETURN_BACK", "REDUNDANCY", "style"),
    ("SOMETHING_NEW", "SOMETHING_ELSE", "grammar"),
])
def test_each_rule_has_a_kind(rule, category, kind):
    assert stage.kind_of(rule, category) == kind


# ── findings ──

def test_matches_become_findings_at_their_place_in_the_prose(answers):
    prose = extract(body("Some words first.\n\nI didn't understood why."))
    at = prose.text.index("understood")
    answers.reply = lambda text: [match(text.index("understood"), 10, "AUXILIARY_DO", "GRAMMAR",
                                        "Use the base form.", ("understand",))]
    [found] = stage.run(prose, Settings())
    assert (found.start, found.end) == (at, at + 10)
    assert found.message == "Use the base form."
    assert found.suggestions == ["understand"]
    assert found.group == "grammar"


def test_long_texts_go_in_several_requests_split_at_paragraphs(answers, monkeypatch):
    monkeypatch.setattr(stage, "CHUNK", 60)
    paragraphs = [f"Paragraph number {n} has a few words in it." for n in range(6)]
    prose = extract(body("\n\n".join(paragraphs)))
    answers.reply = lambda text: [match(text.index("few"), 3, "R", "GRAMMAR")]
    found = stage.run(prose, Settings())
    assert len(answers.sent) > 1
    assert all(not t.startswith("\n") for t in answers.sent)
    assert sorted(f.start for f in found) == [
        m for m in range(len(prose.text)) if prose.text.startswith("few", m)][:len(answers.sent)]
    assert all(prose.text[f.start:f.end] == "few" for f in found)


def test_bold_names_are_left_alone(answers):
    """House style bolds names (\\textbf{The Also People}): not grammar."""
    prose = extract(body(r"Ben's \textbf{The Also People} defined a world."))
    answers.reply = lambda text: [match(text.index("Also"), 11, "A_RB_NN", "GRAMMAR")]
    assert stage.run(prose, Settings()) == []


VERSE = "the rain was like the summertime\\\\\nwe saw it,, then left\\\\\nhe go home\\\\\n"
PROSE = ("the rain was like the summertime, and we saw it,, then left; he go home "
         "and the rest of a long paragraph of prose.")


def verse_answers(text: str) -> list[dict]:
    return [match(text.index("the"), 3, "UPPERCASE_SENTENCE_START", "CASING"),
            match(text.index("summertime"), 10, "SUMMER_TIME", "REDUNDANCY"),
            match(text.index(",,"), 2, "DOUBLE_PUNCTUATION", "PUNCTUATION"),
            match(text.index("saw"), 3, "PRP_COMMA", "PUNCTUATION"),
            match(text.index("go"), 2, "HE_VERB_AGR", "GRAMMAR")]


def test_verse_keeps_its_mistakes_but_not_style_suggestions(answers):
    answers.reply = verse_answers
    found = stage.run(extract(body(VERSE)), Settings())
    assert [f.message for f in found] == ["a message"] * 2
    assert {extract(body(VERSE)).text[f.start:f.end] for f in found} == {",,", "go"}


def test_prose_keeps_style_suggestions(answers):
    answers.reply = verse_answers
    assert len(stage.run(extract(body(PROSE)), Settings())) == 5


def test_what_other_stages_check_is_turned_off():
    disabled = set(stage.DISABLED_RULES)
    assert {"MORFOLOGIK_RULE_EN_GB", "ENGLISH_WORD_REPEAT_RULE", "WHITESPACE_RULE",
            "MISSING_COMMA_AFTER_INTRODUCTORY_PHRASE"} <= disabled
    assert "BRE_STYLE_OXFORD_SPELLING" in stage.DISABLED_CATEGORIES   # the house spells -ise


def test_not_installed_is_a_skip(monkeypatch):
    monkeypatch.setattr(lt.shutil, "which", lambda name: None)
    monkeypatch.setattr(lt, "_server", None)
    with pytest.raises(lt.Unavailable, match="brew install languagetool"):
        lt.server()


# ── the real server (slow: starts Java) ──

@pytest.mark.skipif(not shutil.which("languagetool-server"), reason="LanguageTool not installed")
@pytest.mark.slow
def test_the_local_server_checks_text():
    matches = lt.check("I didn't understood why.", language="en-GB")
    assert any(m["rule"]["id"] == "AUXILIARY_DO_WITH_INCORRECT_VERB_FORM" for m in matches)
    assert lt.server().url.startswith("http://127.0.0.1:")


def test_the_server_stops_if_tex_check_is_killed(tmp_path):
    """The watchdog stops the server when its parent dies without cleaning up."""
    import os
    import signal
    import subprocess
    import sys
    import time

    pid_file = tmp_path / "server.pid"
    fake = tmp_path / "fake-server"   # stands in for languagetool-server
    fake.write_text(f'#!/bin/sh\necho $$ > "{pid_file}"\nexec sleep 60\n')
    fake.chmod(0o755)
    parent = subprocess.Popen([sys.executable, "-c", (
        "import subprocess, time\n"
        "from texcheck.languagetool import _WATCHDOG\n"
        f"subprocess.Popen(['/bin/sh', '-c', _WATCHDOG, {str(fake)!r}], stdin=subprocess.PIPE)\n"
        "time.sleep(60)\n")])
    deadline = time.monotonic() + 10
    while not (pid_file.exists() and pid_file.read_text().strip()) and time.monotonic() < deadline:
        time.sleep(0.05)
    server = int(pid_file.read_text())
    os.kill(parent.pid, signal.SIGKILL)
    parent.wait()
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        try:
            os.kill(server, 0)
        except ProcessLookupError:
            return
        time.sleep(0.05)
    os.kill(server, signal.SIGKILL)
    pytest.fail("the server outlived tex-check")


# ── comma before "and"/"but": only for run-ons ──

@pytest.mark.parametrize(("sentence", "word"), [
    ("The kettle had boiled twice and nobody came to make the tea; we gave up.", " and nobody"),
    ("The red bus was late again but the green one came on time for once.", " but"),
    ("In those years the trains were slower and we read whole books on the way.", " and we"),
    ("A gust of wind as we turned the corner and then the umbrella went.", " and then"),
])
def test_comma_before_and_is_dropped_between_short_clauses(answers, sentence, word):
    answers.reply = lambda text: [match(text.index(word), 4, "COMMA_COMPOUND_SENTENCE",
                                        "PUNCTUATION")]
    assert stage.run(extract(body(sentence)), Settings()) == []


def test_comma_before_and_is_kept_in_a_run_on(answers):
    sentence = ("The tall gardener who had looked after the walled garden for as long as anyone "
                "could say planted the last of the beans and the cook who had come from the "
                "village on the hill many summers ago picked them before the frost.")
    prose = extract(body(sentence))
    answers.reply = lambda text: [match(text.index(" and the"), 4,
                                        "COMMA_COMPOUND_SENTENCE", "PUNCTUATION")]
    [found] = stage.run(prose, Settings())
    assert found.group == "style"


def test_run_on_counts_words_to_the_nearest_mark():
    text = "One two three, " + " ".join(["w"] * 15) + " and " + " ".join(["v"] * 15) + "."
    at = text.index(" and ")
    assert stage.run_on(text, at, at + 4)
    assert not stage.run_on(text.replace("w w w", "w; w w", 1), at, at + 4)


# ── misreadings: choices the writer made ──

@pytest.mark.parametrize(("source", "hit", "rule", "category", "suggestion"), [
    ("We sat on Brighton beach all day.", "Brighton beach", "EN_SPECIFIC_CASE", "CASING",
     "Brighton Beach"),
    ("We walked up the Royal Mile.", "the Royal Mile", "EN_SPECIFIC_CASE", "CASING",
     "The Royal Mile"),
    ("Snow fell across northern Europe.", "northern Europe", "EN_SPECIFIC_CASE", "CASING",
     "Northern Europe"),
    ("We got a lift to Nürnberg.", "Nürnberg", "EN_SIMPLE_REPLACE_NÜRNBERG", "MISC", "Nuremberg"),
    ("Then on to Wien by train.", "Wien", "WIEN", "GRAMMAR", "Vienna"),
    ("I liked Ann Smith, whose \\textbf{The Long Road} was good.", "whose", "WHOSE_DT", "TYPOS",
     "who's"),
    ("Cakes in genteel tea rooms.", "tea rooms", "ROOM_COMPOUNDS", "COMPOUNDING", "tearooms"),
    ("A job in the mid-'80s and it paid well enough for all of us at the time.",
     "'", "EN_UNPAIRED_QUOTES", "PUNCTUATION", "'"),
    ("At drama in '87-89 and it paid well enough for all of us at the time.",
     "'", "EN_UNPAIRED_QUOTES", "PUNCTUATION", "'"),
    ("You can't \\bsq{win} an argument about it, as we all found at the time.", "‘",
     "EN_UNPAIRED_QUOTES", "PUNCTUATION", "’"),
    ("The last of the \\bsq{O} Levels and it paid well enough for all of us at the time.",
     "‘", "EN_UNPAIRED_QUOTES", "PUNCTUATION", "’"),
    ("One cliche, then another clich\\'e.", "cliché", "EN_WORD_COHERENCY", "MISC", "cliche"),
])
def test_choices_are_not_reported(answers, source, hit, rule, category, suggestion):
    answers.reply = lambda text: [match(text.index(hit), len(hit), rule, category,
                                        replacements=(suggestion,))]
    assert stage.run(extract(body(source)), Settings(places={"Wien", "Nürnberg"})) == []


@pytest.mark.parametrize(("source", "hit", "rule", "category", "suggestion"), [
    ("We looked up at the milky way.", "milky way", "EN_SPECIFIC_CASE", "CASING", "Milky Way"),
    ("He was a big fan of Nicholas Cage.", "Nicholas Cage", "EN_SIMPLE_REPLACE_CAGE", "MISC",
     "Nicolas Cage"),
    ("I liked Ann Smith, whose the book was good.", "whose", "WHOSE_DT", "TYPOS", "who's"),
    ("Up to the bed room.", "bed room", "ROOM_COMPOUNDS", "COMPOUNDING", "bedroom"),
    ("He said 'no to them and it paid well enough for all of us at the time.",
     "'", "EN_UNPAIRED_QUOTES", "PUNCTUATION", "'"),
    ("He said \\bsq{OK to them and it paid well enough for all of us at the time.",
     "‘", "EN_UNPAIRED_QUOTES", "PUNCTUATION", "’"),
    ("Chocolate limes or eclairs.", "eclairs", "EN_DIACRITICS_REPLACE_ORTHOGRAPHY_ECLAIRS",
     "TYPOS", "éclairs"),
])
def test_real_slips_are_still_reported(answers, source, hit, rule, category, suggestion):
    answers.reply = lambda text: [match(text.index(hit), len(hit), rule, category,
                                        replacements=(suggestion,))]
    assert len(stage.run(extract(body(source)), Settings(places={"Wien", "Cage"}))) == 1


def test_without_the_gazetteer_only_accented_names_count_as_places(answers):
    answers.reply = lambda text: [match(text.index("Köln"), 4, "EN_SIMPLE_REPLACE_KÖLN", "MISC",
                                        replacements=("Cologne",))]
    assert stage.run(extract(body("On to Köln.")), Settings()) == []


# ── sentences beginning with "I": only four in a row, once ──

def third_and_later(text: str) -> list[dict]:
    """LanguageTool's answer: each sentence that is at least the third in a
    row to begin with the same word."""
    found, last, run, at = [], "", 0, 0
    for sentence in re.split(r"(?<=[.!?])\s+", text.strip()):
        at = text.index(sentence, at)
        word = re.match(r"\w+", sentence).group()
        run = run + 1 if word == last else 1
        last = word
        if run >= 3:
            found.append(match(at, len(word), "ENGLISH_WORD_REPEAT_BEGINNING_RULE",
                               "REPETITIONS_STYLE", replacements=(f"Furthermore, {word}",)))
        at += len(sentence)
    return found


THREE = "I woke up very early. I ate some toast by the window. I ran for the bus."


@pytest.mark.parametrize(("text", "hits"), [
    (THREE, []),
    (THREE + " I missed it.", ["I missed"]),
    (THREE + " I missed it. I'd run for nothing. I walked.", ["I missed"]),
    (THREE + " It had gone. " + THREE, []),
    (THREE + " I missed it. It had gone. " + THREE + " I caught it.", ["I missed", "I caught"]),
])
def test_only_four_sentences_in_a_row_with_i_are_reported(answers, text, hits):
    answers.reply = third_and_later
    prose = extract(body(text))
    found = stage.run(prose, Settings())
    assert [f.start for f in found] == [prose.text.index(hit) for hit in hits]
    assert all(f.suggestions == [] and "four" in f.message.lower() for f in found)


def test_three_sentences_in_a_row_with_another_word_are_still_reported(answers):
    answers.reply = third_and_later
    [found] = stage.run(extract(body(THREE.replace("I ", "He "))), Settings())
    assert found.suggestions == ["Furthermore, He"]
