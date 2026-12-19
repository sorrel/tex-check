"""The browser view's Fix: the suggestion goes into the .tex, logged and undoable.

A stand-in stage flags fixed phrases, so neither aspell nor LanguageTool
is needed.
"""

import re
from typing import ClassVar

import pytest

from texcheck import donelog, fixes, wordlists
from texcheck.findings import Finding
from texcheck.run import Options
from texcheck.web.session import Session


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
    session = make(tmp_path, monkeypatch, "Put on a top up.")
    session.fix(use_of(session, "top up")["id"], 0)
    doubled = session.path.read_text().replace("Put on a top-up.", "Put on a top-up.\nPut on a top-up.")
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
