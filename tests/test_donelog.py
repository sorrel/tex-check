"""The action log beside each book: OK marks and word-list adds, undoable."""

import json

from texcheck import donelog, wordlists


def test_record_and_read_back(tmp_path):
    log = tmp_path / donelog.LOG_NAME
    entry = donelog.record(log, action="ok", stage="repeats", text="nine nine",
                           context="bsq{nine nine nine}", line=1140)
    [read] = donelog.entries(log)
    assert read == entry
    assert read.id and read.at


def test_bad_lines_are_skipped(tmp_path):
    """A hand-edited or half-written line must not lose the rest of the log."""
    log = tmp_path / donelog.LOG_NAME
    donelog.record(log, action="ok", stage="repeats", text="a", context="a a", line=1)
    with log.open("a") as handle:
        handle.write("{not json\n\n[1, 2]\n")
    donelog.record(log, action="ok", stage="repeats", text="b", context="b b", line=2)
    assert [e.text for e in donelog.entries(log)] == ["a", "b"]


def test_ok_marks_exclude_undone(tmp_path):
    log = tmp_path / donelog.LOG_NAME
    kept = donelog.record(log, action="ok", stage="repeats", text="hah hah", context="c1", line=1)
    dropped = donelog.record(log, action="ok", stage="spelling", text="vould", context="c2", line=2)
    donelog.record(log, action="book", stage="spelling", word="vos", text="vos", context="c3", line=3)
    donelog.record(log, action="undo", target=dropped.id)
    assert donelog.ok_marks(log) == {donelog.fingerprint("repeats", "hah hah", "c1")}
    assert donelog.undone(donelog.entries(log)) == {dropped.id}
    assert kept.id not in donelog.undone(donelog.entries(log))


def test_missing_log_is_empty(tmp_path):
    assert donelog.entries(tmp_path / "absent.jsonl") == []
    assert donelog.ok_marks(tmp_path / "absent.jsonl") == set()


def test_remove_word(tmp_path):
    words = tmp_path / "w.txt"
    wordlists.append_word(words, "Ziggys")
    wordlists.append_word(words, "Daleks")
    assert wordlists.remove_word(words, "ziggys") is True
    assert wordlists.load([words]) == {"daleks"}
    assert words.read_text().startswith(wordlists.PERSONAL_HEADER)
    assert wordlists.remove_word(words, "ziggys") is False


def test_a_new_log_starts_by_saying_what_it_is(tmp_path):
    log = tmp_path / donelog.LOG_NAME
    donelog.record(log, action="ok", stage="repeats", text="a", context="a a", line=1)
    donelog.record(log, action="ok", stage="repeats", text="b", context="b b", line=2)
    first, *rest = log.read_text().splitlines()
    assert json.loads(first)["about"] == donelog.ABOUT
    assert len(rest) == 2
    assert [e.text for e in donelog.entries(log)] == ["a", "b"]


def test_describe_adds_the_about_line_to_an_old_log_once(tmp_path):
    log = tmp_path / donelog.LOG_NAME
    log.write_text('{"id": "x", "at": "2026-11-22T20:02", "action": "ok", "text": "a"}\n')
    assert donelog.describe(log) is True
    assert donelog.describe(log) is False
    assert log.read_text().count('"about"') == 1
    assert json.loads(log.read_text().splitlines()[0])["created"] == "2026-11-22T20:02"
    assert [e.id for e in donelog.entries(log)] == ["x"]


def test_fix_entry_round_trips(tmp_path):
    log = tmp_path / donelog.LOG_NAME
    donelog.record(log, action="fix", stage="languagetool", text="top up", replacement="top-up",
                   before="my hooded ", after=" and", start=120, line=3)
    log.open("a").write('{"id": "old", "at": "2026-11-01T10:00", "action": "ok"}\n')
    fix, old = donelog.entries(log)
    assert (fix.action, fix.replacement, fix.before, fix.after, fix.start) == (
        "fix", "top-up", "my hooded ", " and", 120)
    assert (old.replacement, old.start) == ("", -1)
    assert "'fix'" in donelog.ABOUT


def test_a_fix_is_not_an_ok_mark(tmp_path):
    log = tmp_path / donelog.LOG_NAME
    donelog.record(log, action="fix", stage="languagetool", text="top up", context="x")
    assert donelog.ok_marks(log) == set()
