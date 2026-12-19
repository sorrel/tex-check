"""Applying a suggestion to the source: plain text only, checked, written safely."""

import pytest

from texcheck import fixes


@pytest.mark.parametrize("text", ["top up", "hitch-hiked", "twenty year-old", "café"])
def test_fixable_plain_words(text):
    assert fixes.fixable(text)


@pytest.mark.parametrize("text", ["\\emph{x}", "a\nb", "50%", "a~b", "$x$", "{x}", ""])
def test_markup_is_not_fixable(text):
    assert not fixes.fixable(text)


def test_replace_at_checks_old_text():
    assert fixes.replace_at("a top up b", 2, "top up", "top-up") == "a top-up b"
    with pytest.raises(fixes.Conflict):
        fixes.replace_at("a top up b", 3, "top up", "top-up")


def test_around_takes_reach_either_side():
    text = "x" * 50 + "HIT" + "y" * 50
    before, after = fixes.around(text, 50, 53)
    assert before == "x" * fixes.REACH and after == "y" * fixes.REACH
    assert fixes.around("aHITb", 1, 4) == ("a", "b")


def test_locate_unique_only():
    assert fixes.locate("a top-up b", "a ", "top-up", " b") == 2
    assert fixes.locate("a top-up b a top-up b", "a ", "top-up", " b") is None
    assert fixes.locate("a top up b", "a ", "top-up", " b") is None


def test_write_keeps_crlf_and_latin1(tmp_path):
    path = tmp_path / "doc.tex"
    fixes.write(path, "café\nx\n", "latin-1", "\r\n")
    assert path.read_bytes() == b"caf\xe9\r\nx\r\n"
    assert fixes.read(path) == ("café\nx\n", "latin-1", "\r\n")


def test_read_utf8_lf(tmp_path):
    path = tmp_path / "doc.tex"
    path.write_bytes("café\n".encode())
    assert fixes.read(path) == ("café\n", "utf-8", "\n")


def test_write_leaves_no_temp_file_and_keeps_mode(tmp_path):
    path = tmp_path / "doc.tex"
    path.write_text("old\n")
    path.chmod(0o640)
    fixes.write(path, "new\n", "utf-8", "\n")
    assert [p.name for p in tmp_path.iterdir()] == ["doc.tex"]
    assert path.read_text() == "new\n"
    assert path.stat().st_mode & 0o777 == 0o640


def test_locate_fix_narrows_the_context_while_unique():
    # the 40 characters after the fix changed (a later fix), the near ones did not
    assert fixes.locate_fix("I hitchhiked, top-up", "I ", "hitchhiked", ", top up") == 2
    # never a guess: two places fit even the narrowest context
    assert fixes.locate_fix("x hitchhiked y x hitchhiked y", "a ", "hitchhiked", " b") is None


def test_write_refuses_a_hard_linked_file(tmp_path):
    path = tmp_path / "doc.tex"
    path.write_text("old\n")
    (tmp_path / "other.tex").hardlink_to(path)
    with pytest.raises(fixes.Conflict):
        fixes.write(path, "new\n", "utf-8", "\n")
    assert path.read_text() == "old\n"
