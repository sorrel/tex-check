"""The browser view's Fix: the suggestion goes into the .tex, logged and undoable.

A stand-in stage flags fixed phrases, so neither aspell nor LanguageTool
is needed.
"""

import re
from typing import ClassVar

import pytest

from texcheck import donelog, fixes, wordlists
from texcheck.checks import grammar, punctuation
from texcheck.findings import Finding
from texcheck.run import Options
from texcheck.web.session import Session, StaleId


class Clock:
    now = 1000.0

    def __call__(self) -> float:
        return self.now


class Phrases:
    """Flags each phrase in `FIXES` with its fix as the one suggestion."""

    NAME, TITLE, BLURB = "phrases", "Phrases", "test only"
    FIXES: ClassVar = {"top up": "top-up", "close ups": "close-ups", "hitch-hiked": "hitchhiked"}

    @classmethod
    def run(cls, prose, settings):
        return [Finding(cls.NAME, m.start(), m.end(), f"{m.group()} → {cls.FIXES[m.group()]}",
                        suggestions=[cls.FIXES[m.group()]])
                for m in re.finditer("|".join(map(re.escape, cls.FIXES)), prose.text)]


def make(tmp_path, monkeypatch, body: str) -> Session:
    monkeypatch.setattr(wordlists, "personal_file", lambda: tmp_path / "personal.txt")
    tex = tmp_path / "doc.tex"
    tex.write_text(f"\\begin{{document}}\n{body}\n\\end{{document}}\n")
    return Session(tex, [Phrases], Options(), gazetteer=None, clock=Clock(),
                   opener=lambda *a, **k: None)


def uses(session):
    return [(item, use) for group in session.findings()["groups"]
            for item in group["items"] for use in item["uses"]]


def use_of(session, hit):
    return next(use for _, use in uses(session) if use["hit"] == hit)


def body(session):
    return session.path.read_text().splitlines()[1]


def test_fix_writes_suggestion_and_logs(tmp_path, monkeypatch):
    session = make(tmp_path, monkeypatch, "I put my hooded top up and left.")
    use = use_of(session, "top up")
    assert use["fixable"] is True
    session.fix(use["id"], 0)
    assert body(session) == "I put my hooded top-up and left."
    assert uses(session) == []
    done = session.done()[0]
    assert (done["action"], done["text"], done["replacement"]) == ("fix", "top up", "top-up")


def test_fix_starts_the_wait(tmp_path, monkeypatch):
    session = make(tmp_path, monkeypatch, "A top up.")
    session.fix(use_of(session, "top up")["id"], 0)
    assert session.status()["state"] == "waiting"


def test_fix_refused_after_outside_save(tmp_path, monkeypatch):
    session = make(tmp_path, monkeypatch, "A top up.")
    use = use_of(session, "top up")
    saved = session.path.read_text().replace("A top", "One top")
    session.path.write_text(saved)
    with pytest.raises(fixes.Conflict):
        session.fix(use["id"], 0)
    assert session.path.read_text() == saved


def test_two_fixes_on_one_line(tmp_path, monkeypatch):
    session = make(tmp_path, monkeypatch, "Close ups and top up and close ups.")
    first, second = use_of(session, "top up"), use_of(session, "close ups")
    session.fix(first["id"], 0)
    session.fix(second["id"], 0)
    assert body(session) == "Close ups and top-up and close-ups."


def test_fixes_before_a_use_move_it(tmp_path, monkeypatch):
    session = make(tmp_path, monkeypatch, "hitch-hiked, top up")
    later, earlier = use_of(session, "top up"), use_of(session, "hitch-hiked")
    session.fix(earlier["id"], 0)
    session.fix(later["id"], 0)
    assert body(session) == "hitchhiked, top-up"


def test_crlf_file_stays_crlf(tmp_path, monkeypatch):
    session = make(tmp_path, monkeypatch, "A top up.")
    session.path.write_bytes(session.path.read_bytes().replace(b"\n", b"\r\n"))
    session.recheck()
    session.fix(use_of(session, "top up")["id"], 0)
    assert session.path.read_bytes() == b"\\begin{document}\r\nA top-up.\r\n\\end{document}\r\n"


def test_markup_is_not_offered_and_refused(tmp_path, monkeypatch):
    session = make(tmp_path, monkeypatch, "A \\emph{top} up.")
    [(_, use)] = uses(session)
    assert use["fixable"] is False
    with pytest.raises(ValueError):
        session.fix(use["id"], 0)
    assert "\\emph{top} up" in session.path.read_text()


def test_no_such_suggestion_is_refused(tmp_path, monkeypatch):
    session = make(tmp_path, monkeypatch, "A top up.")
    with pytest.raises(ValueError):
        session.fix(use_of(session, "top up")["id"], 3)


def test_undo_fix_restores_text(tmp_path, monkeypatch):
    session = make(tmp_path, monkeypatch, "I put my hooded top up and left.")
    session.fix(use_of(session, "top up")["id"], 0)
    session.undo(session.done()[0]["id"])
    assert body(session) == "I put my hooded top up and left."
    assert [use["hit"] for _, use in uses(session)] == ["top up"]
    assert session.done()[0]["undone"] is True


def test_undo_fix_after_edits_elsewhere(tmp_path, monkeypatch):
    session = make(tmp_path, monkeypatch, "I put my hooded top up and left.")
    session.fix(use_of(session, "top up")["id"], 0)
    session.path.write_text("% a new first line\n" + session.path.read_text())
    session.undo(session.done()[0]["id"])
    assert "hooded top up and" in session.path.read_text()


def test_undo_fix_refuses_when_ambiguous(tmp_path, monkeypatch):
    line = "Long words here, put on a top up now and more words follow it."
    session = make(tmp_path, monkeypatch, line)
    session.fix(use_of(session, "top up")["id"], 0)
    fixed = line.replace("top up", "top-up")
    doubled = session.path.read_text().replace(fixed, f"{fixed}\n{fixed}")
    session.path.write_text(doubled)
    with pytest.raises(ValueError):
        session.undo(session.done()[0]["id"])
    assert session.path.read_text() == doubled
    assert session.done()[0]["undone"] is False


def test_lost_fix_is_reported(tmp_path, monkeypatch):
    session = make(tmp_path, monkeypatch, "A top up.")
    session.fix(use_of(session, "top up")["id"], 0)
    session.path.write_text(session.path.read_text().replace("top-up", "top up"))  # Version in editor
    session.recheck()
    assert session.status()["lost"] == [2]
    session.recheck()
    assert session.status()["lost"] == []


def test_a_fix_that_stuck_is_not_lost(tmp_path, monkeypatch):
    session = make(tmp_path, monkeypatch, "A top up.")
    session.fix(use_of(session, "top up")["id"], 0)
    session.recheck()
    assert session.status()["lost"] == []
    assert donelog.entries(donelog.log_file(session.path))[-1].action == "fix"


# ── from the branch review ──────────────────────────────────────────────────

def test_undo_after_a_later_fix_nearby(tmp_path, monkeypatch):
    session = make(tmp_path, monkeypatch, "hitch-hiked, top up")
    first, second = use_of(session, "hitch-hiked"), use_of(session, "top up")
    session.fix(first["id"], 0)
    session.fix(second["id"], 0)
    undo_first = next(d for d in session.done() if d["replacement"] == "hitchhiked")
    session.undo(undo_first["id"])
    assert body(session) == "hitch-hiked, top-up"


def test_a_fix_lost_at_a_later_save_is_reported(tmp_path, monkeypatch):
    session = make(tmp_path, monkeypatch, "A top up.")
    session.fix(use_of(session, "top up")["id"], 0)
    session.recheck()  # the 30-second re-check: the fix is still on disk
    session.path.write_text(session.path.read_text().replace("top-up", "top up"))  # saved later
    session.recheck()
    assert session.status()["lost"] == [2]


def test_lost_is_set_with_the_new_version(tmp_path, monkeypatch):
    session = make(tmp_path, monkeypatch, "A top up.")
    session.fix(use_of(session, "top up")["id"], 0)
    session.path.write_text(session.path.read_text().replace("top-up", "top up"))
    seen = []
    publish = session._publish

    def watch(*args, **kwargs):
        publish(*args, **kwargs)
        seen.append((session.version, list(session.lost)))

    monkeypatch.setattr(session, "_publish", watch)
    session.recheck()
    assert seen == [(session.version, [2])]


def test_a_symlinked_tex_stays_a_link(tmp_path, monkeypatch):
    real = tmp_path / "real"
    real.mkdir()
    session = make(real, monkeypatch, "A top up.")
    link = tmp_path / "doc.tex"
    link.symlink_to(session.path)
    linked = Session(link, [Phrases], Options(), gazetteer=None, clock=Clock(),
                     opener=lambda *a, **k: None)
    linked.fix(use_of(linked, "top up")["id"], 0)
    assert link.is_symlink()
    assert "A top-up." in session.path.read_text()


def test_a_failed_log_write_takes_the_fix_back(tmp_path, monkeypatch):
    session = make(tmp_path, monkeypatch, "A top up.")
    use = use_of(session, "top up")

    def broken(*args, **kwargs):
        raise OSError("disk full")

    monkeypatch.setattr(donelog, "record", broken)
    with pytest.raises(OSError):
        session.fix(use["id"], 0)
    assert body(session) == "A top up."
    assert use_of(session, "top up")["id"] == use["id"]


# ── fix all double spaces ───────────────────────────────────────────────────

SPACED = "One  two   three, top up.  Four  five."


def make_spaced(tmp_path, monkeypatch, text: str = SPACED) -> Session:
    monkeypatch.setattr(wordlists, "personal_file", lambda: tmp_path / "personal.txt")
    tex = tmp_path / "doc.tex"
    tex.write_text(f"\\begin{{document}}\n{text}\n\\end{{document}}\n")
    return Session(tex, [Phrases, punctuation], Options(), gazetteer=None, clock=Clock(),
                   opener=lambda *a, **k: None)


def test_one_double_space_can_be_fixed(tmp_path, monkeypatch):
    session = make_spaced(tmp_path, monkeypatch, "One  two.")
    [(item, use)] = uses(session)
    assert (item["bulk"], use["fixable"]) == (True, True)
    session.fix(use["id"], 0)
    assert body(session) == "One two."


def test_fix_all_and_one_undo(tmp_path, monkeypatch):
    session = make_spaced(tmp_path, monkeypatch)
    fixed = session.fix_all(session.version)
    assert len(fixed) == 4
    assert body(session) == "One two three, top up. Four five."
    assert [use["hit"] for _, use in uses(session)] == ["top up"]
    [done] = session.done()
    assert (done["action"], done["places"], done["lines"]) == ("fix-all", 4, [2])
    session.undo(done["id"])
    assert body(session) == SPACED
    assert session.done()[0]["undone"] is True
    assert len(uses(session)) == 5


def test_fix_all_mixes_with_single_fixes(tmp_path, monkeypatch):
    session = make_spaced(tmp_path, monkeypatch)
    phrase = use_of(session, "top up")
    session.fix(next(use for item, use in uses(session) if item["bulk"])["id"], 0)
    session.fix_all(session.version)
    session.fix(phrase["id"], 0)
    assert body(session) == "One two three, top-up. Four five."


def test_fix_all_leaves_ok_marks(tmp_path, monkeypatch):
    session = make_spaced(tmp_path, monkeypatch)
    session.ok(next(use for item, use in uses(session) if item["bulk"])["id"])
    session.fix_all(session.version)
    assert body(session) == "One  two three, top up. Four five."


def test_fix_all_leaves_markup_and_indentation(tmp_path, monkeypatch):
    text = "One  two.  % a  comment\n    Indented  line, a~ tie."
    session = make_spaced(tmp_path, monkeypatch, text)
    session.fix_all(session.version)
    assert "% a  comment\n    Indented line, a~ tie." in session.path.read_text()


def test_fix_all_refused_when_stale_or_changed(tmp_path, monkeypatch):
    session = make_spaced(tmp_path, monkeypatch)
    with pytest.raises(StaleId):
        session.fix_all(session.version - 1)
    saved = session.path.read_text().replace("Four", "Fore")
    session.path.write_text(saved)
    with pytest.raises(fixes.Conflict):
        session.fix_all(session.version)
    assert session.path.read_text() == saved


def test_undo_fix_all_is_all_or_none(tmp_path, monkeypatch):
    session = make_spaced(tmp_path, monkeypatch)
    session.fix_all(session.version)
    edited = session.path.read_text().replace("Four five", "Nothing left")
    session.path.write_text(edited)
    with pytest.raises(ValueError, match="of the 4 places"):
        session.undo(session.done()[0]["id"])
    assert session.path.read_text() == edited


def test_undo_fix_all_after_edits_elsewhere(tmp_path, monkeypatch):
    session = make_spaced(tmp_path, monkeypatch)
    session.fix_all(session.version)
    session.path.write_text("% a new first line\n" + session.path.read_text())
    session.undo(session.done()[0]["id"])
    assert SPACED in session.path.read_text()


def test_lost_fix_all_is_reported(tmp_path, monkeypatch):
    session = make_spaced(tmp_path, monkeypatch)
    before = session.path.read_text()
    session.fix_all(session.version)
    session.path.write_text(before)  # Version in editor
    session.recheck()
    assert session.status()["lost"] == [2]


def test_fix_all_with_nothing_to_fix(tmp_path, monkeypatch):
    session = make_spaced(tmp_path, monkeypatch, "One two.")
    with pytest.raises(ValueError):
        session.fix_all(session.version)


# ── fixes for the other punctuation findings ────────────────────────────────

def fixes_for(session):
    """What each suggestion would make of the body, in order."""
    source = session.path.read_text()
    made = []
    for item, use in uses(session):
        for choice in range(len(item["suggestions"])):
            session.fix(use["id"], choice)
            made.append(body(session))
            session.undo(session.done()[0]["id"])
            assert session.path.read_text() == source
            use = next(u for i, u in uses(session) if i["message"] == item["message"])
    return made


@pytest.mark.parametrize(("text", "fixed"), [
    ("We walked home.Then it rained.", ["We walked home. Then it rained."]),
    ("One,two of them.", ["One, two of them."]),
    ("It helps the most .", ["It helps the most."]),
    ("One,, two.", ["One, two."]),
    ("I left.. Then", ["I left. Then", "I left... Then"]),
    ("I left..... Then", ["I left... Then"]),
    ("What?. Then", ["What? Then"]),
    ("One,; two.", ["One, two.", "One; two."]),
    ("I left., then", ["I left. then", "I left, then"]),
    ("Back toThe house.", ["Back to The house."]),
    ("One ( two) three.", ["One (two) three."]),
    ("One (two ) three.", ["One (two) three."]),
    ("One two) three.", ["One two three."]),
])
def test_punctuation_fixes(tmp_path, monkeypatch, text, fixed):
    assert fixes_for(make_spaced(tmp_path, monkeypatch, text)) == fixed


def test_unclosed_bracket_can_be_closed_or_deleted(tmp_path, monkeypatch):
    session = make_spaced(tmp_path, monkeypatch, "Past streets (with it on my left, I made it there. Then on.")
    [(_, use)] = uses(session)
    assert use["labels"] == ["left)", "there)", None]
    assert fixes_for(session) == [
        "Past streets (with it on my left), I made it there. Then on.",
        "Past streets (with it on my left, I made it there). Then on.",
        "Past streets with it on my left, I made it there. Then on.",
    ]


@pytest.mark.parametrize("text", [
    "Past (the pub (it was shut), and on",    # another bracket comes first
    r"Past (the \textbf{pub}, and on",        # markup beside the mark
    "Past (the pub etc. and on",              # an abbreviation's stop
    "Past (the pub at 3.30 and on",           # a mark inside a number
])
def test_unclosed_bracket_with_no_clear_end_is_only_deleted(tmp_path, monkeypatch, text):
    session = make_spaced(tmp_path, monkeypatch, text)
    use = next(u for i, u in uses(session) if i["message"] == "unclosed “(”")
    assert use["labels"] == [None]


def test_fixes_between_a_bracket_and_its_close_stay_in_place(tmp_path, monkeypatch):
    session = make_spaced(tmp_path, monkeypatch, "Past (the top up we saw, on.Then  home.")
    by_message = {item["message"]: use for item, use in uses(session)}
    session.fix(by_message["unclosed “(”"]["id"], 0)
    session.fix(use_of(session, "top up")["id"], 0)
    session.fix(by_message["no space after sentence end"]["id"], 0)
    session.fix(by_message["double space"]["id"], 0)
    assert body(session) == "Past (the top-up we saw), on. Then home."
    for entry in session.done():
        session.undo(entry["id"])
    assert body(session) == "Past (the top up we saw, on.Then  home."


# ── fixes for the grammar findings ──────────────────────────────────────────

def make_grammar(tmp_path, monkeypatch, text):
    session = make(tmp_path, monkeypatch, text)
    return Session(session.path, [grammar], Options(), gazetteer=None, clock=Clock(),
                   opener=lambda *a, **k: None)


@pytest.mark.parametrize(("text", "fixed"), [
    ("The cat sat. then it slept", ["The cat sat. Then it slept"]),
    ("The cat sat. i slept", ["The cat sat. I slept"]),
    ("It rained. don’t go, can't you", ["It rained. Don’t go, can't you"]),
    ("And so i left", ["And so I left"]),
    ("Rice an peas", ["Rice a peas", "Rice and peas"]),
    ("A apple", ["An apple"]),
    ("I could of gone", ["I could have gone"]),
    ("It was more then that", ["It was more than that"]),
    ("Now its a car", ["Now it's a car"]),
    ("I don’t know, its a car", ["I don’t know, it’s a car"]),
    ("It stood on it's own", ["It stood on its own"]),
    ("The car in it's place", ["The car in its place"]),
    ("Your welcome", ["You're welcome"]),
    ("It was her's", ["It was hers"]),
    ("In a the house", ["In a house", "In the house"]),
    (r"It sat.\footnote{So.} then it slept", [r"It sat.\footnote{So.} Then it slept"]),
])
def test_grammar_fixes(tmp_path, monkeypatch, text, fixed):
    assert fixes_for(make_grammar(tmp_path, monkeypatch, text)) == fixed


def test_a_capital_over_a_line_break_shows_both_lines(tmp_path, monkeypatch):
    session = make_grammar(tmp_path, monkeypatch, "The cat sat. the dog ran.\nthe bird flew.")
    _, use = uses(session)[1]
    assert (use["hit"], use["after"]) == ("ran. / the", " bird flew.")
    for _, use in uses(session):
        session.fix(use["id"], 0)
    assert "The cat sat. The dog ran.\nThe bird flew." in session.path.read_text()


@pytest.mark.parametrize("text", ["It rang. iPhone users", r"We left. th\textit{en} home"])
def test_a_capital_that_cannot_be_put_in_is_not_offered(tmp_path, monkeypatch, text):
    [(_, use)] = uses(make_grammar(tmp_path, monkeypatch, text))
    assert use["fixable"] is False
