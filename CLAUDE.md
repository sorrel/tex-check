# tex-check

Proofreads the prose in LaTeX files, in stages: **repeats** ("the the"),
**near-repeats** (the same longer word again within a few words),
**punctuation** (double spaces, stray/doubled marks, words run together,
brackets), **spelling** (aspell, `en_GB-ise`), **grammar** (rule-based
heuristics), **languagetool**, **tense**, **layout** (the PDF), **fonts** (the PDF's fonts). Python 3.14+, stdlib
only; external tools: aspell (`brew install aspell`) and, optionally,
LanguageTool (`brew install languagetool`, brings its own Java 17). 3.14 reads annotations lazily, so a class can name
itself in a hint without quotes or `Self`.

## How it fits together

- `prose.py`: `Prose`, plain text in which every character keeps its
  source offset, so checks are simple regexes over clean English and still
  report the true line:column; `Source` maps offsets to lines.
- `latex.py`: the one-pass reader that writes `Prose` (`extract`). Plain
  text is copied in runs, not a character at a time. `commands.py` holds
  its tables (`DROP_ARGS`, `HEADINGS`, `NOTES`, `BOLD`, `QUOTES`, ...):
  teach it a new macro by adding it to a table, not by writing code.
  Unlisted commands vanish and their `{groups}` are read as text.
- `src/texcheck/checks/`: one module per stage (`NAME`, `TITLE`, `BLURB`,
  `run(prose, settings)`); order and registry in `checks/__init__.py`.
  New stage = new module + add it to `STAGES`.
- `run.py`: `check_file`, the one run shared by the terminal, `--json` and
  the browser, so all three agree. Word lists are read afresh on each run.
- `groups.py`: sorts findings into groups. Spelling is split into wrong
  LaTeX (a command missing its backslash: `bsq{word}`; its suggestion is
  the command, and it cannot be added to a word list), likely typos, other,
  in quotations, foreign/bold, names, variants (shown in that order); the
  rules are evaluated in a different order (see `classify`).
- `progress.py`: the one-line status on stderr (terminal only) for a step
  over a second. `check_file(progress=)` names each stage; stages name slow
  sub-steps through `settings.progress`; `pdfwords.read(say=)` only when
  the PDF is not cached.
- `report.py`: terminal layout (shared `scripts/` conventions) and `--json`;
  `terminal.py` has the styles, headings and paths it uses.
- `wordlists.py`: the book's `tex-check-words.txt` and the personal
  `words.txt` at this repo's root (found via the editable install; falls
  back to `~/.local/share/tex-check/words.txt`).
- `donelog.py`: `tex-check-done.jsonl` beside the book, append-only: every
  OK, add and undo. OK marks are derived from it and match on stage + text
  + `before[[hit]]after` context (never the line), so they survive edits
  elsewhere. Undo is an entry; undoing an add removes the word only if that
  add wrote it (`added`).
- `groups.reason`: plain-words reason per word, from aspell's suggestions
  (missing apostrophe, capitals, one/two words, accent, American, British
  form aspell lacks, plural only, macro slip).
- `dictionaries.py`: second opinions on words aspell rejects: SCOWL 70 GB
  -ise (`--update-dictionary` → `~/.local/share/tex-check/british.txt`) and
  macOS's NSSpellChecker en_GB via one bounded `osascript` call. A word
  either knows goes to the "elsewhere" group unless its reason is in
  `groups.STRONG_REASONS`. macOS also accepts words "learned" on this Mac,
  so its yes is weak. `tests/conftest.py` turns both off for other tests.
- `differences.py`: says how each suggestion differs ("missing a c", "extra
  l", "r and c swapped") and marks the changed letters, since a doubled or
  missing letter is easy to miss by eye.
- `web/`: `tex-check FILE --web`, mail-triage's pattern on a small scale.
  stdlib `http.server` on 127.0.0.1:8766, per-run token (URL once, then
  header; cookie for assets), Host/Origin checks (`security.py`, adapted
  from mail-triage). `routes.py` is a pure `Router.handle(Request)`;
  `session.py` issues opaque ids per check (an old id gets 409, never a
  wrong line); `watcher.py` polls mtimes and re-checks 30 s after the last
  save (each save restarts the wait). Static files are hand-written, no
  build step, no external requests.
- Fix (19 December 2026, asked for a one-press fix with undo): `fixes.py`
  writes a suggestion into the .tex, only over plain text (no `\ { } $ %
  ~`, no line break), only if the file is as the session left it (as
  checked plus its own fixes; `Session._expected`, `_shifts` move later
  uses), else 412 and nothing changes. Temp file + rename, encoding and
  CRLF kept. A `fix` entry in the done log keeps 40 source characters
  either side; undo finds the fix by them (exactly once, else refuses)
  and re-checks. A fix whose finding comes back at the next check is
  reported as lost (`status.lost`). "Fix all" (29 December 2026) is for
  double spaces only (`session._in_bulk`), as they never need judgement:
  one save, one `fix-all` entry whose `places` one Undo puts back, all or
  none. The other punctuation findings have fixes too (29 December 2026), none of
  them in "Fix all". One that goes in away from the mark (closing a
  bracket) is a `Finding.inserts` place. Grammar findings have fixes too
  (same day): `Finding.replaces` is the one wrong word, so a line break or
  command elsewhere in the finding does not block it. "an" before a
  consonant offers "a" and "and", as it is as often a slip for "and". Texifier 1.9.33 (tested): reloads a
  changed file silently within 1 s if it has no unsaved edits, else asks
  "Version in editor / Version on disc"; its dirty state cannot be read.

## Decisions worth knowing

- `\\`, headings, environments and `\item` become paragraph breaks, so lyric
  lines (`\begin{words}{a\\b}`) are never joined or treated as one sentence.
- Verse (28 November 2026): recognised by line length (under 12 words), not
  by a mode. A bracket opened on one line of verse may close lines later;
  prose between the two keeps both findings (`punctuation.across_verse`).
  `prose.is_verse` is the one test. In verse LanguageTool drops style
  suggestions, comma suggestions, lower-case line starts and unpaired
  brackets/quotes (`free_in_verse`); grammar, typos and ",," stay.
- `\noindent` before a lower-case word joins its paragraph to the one
  before (text resumed after a picture or quotation), never to a heading.
- Accents (8 December 2026): `\'e`, `\"{\i}`, `\c c` and the rest
  (`commands.ACCENTS`) join their letter into one character (é, ï, ç) at
  the letter's offset. Before, the accent was dropped, so LanguageTool
  flagged "cafe" for a correctly typed `caf\'e`.
  aspell's en_GB has no accented words at all, so for "clichès" it can
  only suggest "cliches" (18 December 2026). The word's accented forms in
  the word lists and the larger British list now come first
  (`spelling.with_accents`), described as "é for è".
  An accented word that list or macOS knows is not reported at all, and
  LanguageTool's suggestions only to take accents off are dropped
  (22 December 2026): one stage asked for "éclairs", another for "eclairs".
- Footnotes are moved to the end of the prose and checked as their own
  paragraphs, so the sentence they interrupt reads whole.
- House style bolds names (`\textbf{The The}`): bold capitalised words are
  skipped by spelling (`--spell-bold` to include) and never count as repeats.
- Double spaces are reported only if adjacent in the source, not ones left
  behind by a removed command. TeX collapses them in print anyway.
- aspell's en_GB dictionaries lack some good words (among, learned, dreamt,
  ...): see `ALWAYS_ACCEPT` in `checks/spelling.py`.
- Hyphenated words (28 November 2026): aspell checks each part alone, so
  "mindedly" in "absent-mindedly" was flagged. A rejected part of a
  hyphenated word now passes there if the whole is in a word list, the
  larger British list (written solid: SCOWL has no hyphens) or macOS's
  dictionary; the same part elsewhere is still checked.
- Place names: `tex-check --update-places [--countries GB,IE,FI]` builds
  `~/.local/share/tex-check/places.txt` (about 770,000 words, 8 MB) from
  GeoNames (CC BY 4.0): every named place in the given countries plus world
  towns of 1,000+ with their Latin-script alternate names (Trondhjem,
  Viipuri). Spelling accepts a word only if aspell rejects it, it is
  capitalised, and it is in the list. `'s` is stripped only from bases of 4+
  letters ("Her's" must not pass as the town of Her). `--no-places` turns
  it off. Add countries a text needs (e.g. FI for Finnish places).
- Locations print as `file:line:col` so iTerm can Cmd-click them.
- Extracts (26 November 2026, asked for longer): up to `run.CONTEXT` (70)
  characters either side, cut back to whole words; the terminal wraps them
  onto two lines, the browser shows them whole. OK marks still match on the
  old window (`MATCH_CONTEXT`, 38, no word cut): changing that would orphan
  every mark already in a book's done log.
- Extracts show the printed text (19 December 2026, `cr\^{e}pe` beside
  "crêpe" was unreadable): `run.Printed` renders a source span from the
  prose (accents, commands gone, – — “ ”, maths as typed, breaks as " / ",
  a footnote as ⟨note: …⟩ at its mark). Display only: OK marks still match
  on the source (`context_of`).
- `tex-check-open FILE:LINE:COL` (`opener.py`) opens Texifier at a finding.
  Texifier 1.9.33 cannot be told a line: URL schemes only open files,
  AppleScript is the standard suite, File › Jump to (⇧⌘O) is Tag Search,
  setting AXSelectedTextRange is silently ignored, and ⌘G ignores the system
  find pasteboard. What works (tested 22 November 2026): put the shortest
  phrase from line:col that is unique in the file on the find pasteboard,
  focus the editor ("Text View" in "Editor"), ⌘F, Return, Escape. Focus
  matters: with the sidebar focused, ⌘F opens the sidebar search instead.
  Needs Accessibility for iTerm (granted). iTerm (3.7.9) Semantic History
  › Run command: `~/.local/bin/tex-check-open
  "\(semanticHistory.path)" "\(semanticHistory.lineNumber)"
  "\(semanticHistory.columnNumber)"`; non-.tex files fall back to `open`.
- Word lists: per book (`tex-check-words.txt` beside the .tex) for names,
  dialect and invented words; personal (`words.txt` here, gitignored since the repository went
  public: adds are often names) for good
  words everywhere. Bootstrap a book's with `--list-unknown`, then prune.
- Saved files say what they are (asked for 1 December 2026): each word
  list starts with a header naming which list it is, what it is for and
  what writes it (`wordlists.BOOK_HEADER` / `PERSONAL_HEADER`; the old
  one-line header is replaced on the next add); the done log's first line
  is `{"about": ..., "created": ...}`, which `entries` skips.
- Grouping heuristics were tuned on a real 3,400-line book (22 November
  2026: 209 words → typos 49, other 7, quotes 21, bold 20, names 55,
  variants 57). Variants must be tested after quotes and bold: aspell splits almost
  anything ("secours" → "sec ours"). Likely typos are still mostly good
  words aspell lacks, and hyphenated fragments (*pre*-, *-seater*); the
  personal list absorbs the first.
- `--web`'s Open in Texifier inherits iTerm's Accessibility permission,
  because the server is started from iTerm (confirmed 26 November 2026).

- Near-repeats (`checks/near_repeats.py`) were tuned on a 106,000-word
  book: 40 words for every word gave 1,398 findings, nearly all subject
  words (people, school). Now: within 25 words if the word is used 6 times
  or fewer in the text, within 4 otherwise; about 230. Paragraphs under 12
  words (lyric lines, headings) break the window. "X and X" (round and
  round) is never flagged (28 November 2026). The same repeat or near
  repeat in several places (a refrain) is one item with every place under
  it: repeats group by word, near repeats by the stretch between the uses.

- Layout (`checks/layout/`: `find.py` the checks and thresholds,
  `repair.py` run-together words, `match.py` back to the prose; and
  `pdfwords.py`): reads `document.pdf` beside
  `document.tex` through PDFKit (`osascript -l JavaScript`), macOS only.
  Lessons (23 November 2026): xpdf's pdftotext/pdftohtml give no word
  positions; PDFKit's page text and `characterBoundsAtIndex` disagree (line
  breaks, boxes too wide on some lines), so each letter is read as a
  one-letter selection and words are built from the gaps: about 80 s for a
  290-page book, cached by PDF size+mtime in `~/.local/share/tex-check/
  layout-cache`. Some lines still come back with touching boxes and no
  spaces; `layout.unglue` splits them with the book's own vocabulary.
  Findings map back to the prose by anchors (4-token runs unique in both,
  longest increasing chain) and difflib between them: the contents pages
  defeat a simple cursor. Margins are the mode of line edges, not min/max
  (a stray mark at x=0 on every page). No SyncTeX file is written here.

- Lone lines (asked for 1 December 2026): a paragraph's last line alone
  at the top of a page (`widow`), or its first line alone at the foot
  (`orphan`). Only between pages whose text runs to the book's usual foot
  (the most common last-line height, within `FOOT`, 30 pt: pages end
  34-63 pt up on the test books), which leaves out front matter and pages
  cut short. It was 10 pt until 27 December 2026, which skipped 40% of
  pages. A last line as wide as the text counts too, known by the gap or
  indent below it. A one-line page has no margins of its own, so a widow's
  width is measured against the page before's. Orphans after a heading
  are left to "headings at the foot". Test book: 6 of each.
  Footnotes (1 December 2026, a one-word widow after a page of notes was
  missed): the notes' last line ended short, so the paragraph seemed to
  end there. `_notes_from` finds the notes: a run of lines tighter than
  the book's usual spacing (11 pt against 14), below a wider gap, starting
  at the first line with a mark (symbol, or a number before a capital).
  `_Page.text` counts the lines above them. A page whose only text is a
  paragraph's last `STUB_LINES` (3) lines is reported with the widows.
- Missing characters: PDFKit gives U+FFFD for a glyph the font lacks
  (Charter has no `\textbardbl`, the books' fourth footnote mark).

## Fonts (added 2 December 2026)

- After a printer dropped italic "e". `pdffonts.py` reads the PDF's fonts
  (stdlib only); `checks/fonts.py` reports unembedded, bitmap, emoji,
  other-font characters (where used) and TrueType fonts.
- macOS-resaved PDFs (Quartz) turn every font into TrueType subsets.

## LanguageTool (added 25 November 2026)

- `languagetool.py` starts Homebrew's `languagetool-server` on a free
  127.0.0.1 port at the first check of a process and reuses it (so `--web`
  re-checks without Java start-up); `atexit` stops it. It runs under a
  `/bin/sh` watchdog reading a pipe from tex-check, so a killed tex-check
  still stops Java (tested with a stand-in server). Requests bypass any
  proxy. The public API is never used: never send the text off the machine.
- `checks/languagetool.py`: 20,000-character requests cut at paragraph
  breaks, four at a time; a 106,000-word book takes about 8 s in all.
  Rules that duplicate other stages are off (spelling, "the the", double
  spaces, names), and so is Oxford -ize, which contradicts the house -ise.
  Matches wholly in bold (names, titles) are dropped.
- Comma before "and"/"but" (`COMMA_COMPOUND_SENTENCE*`, 6 December 2026):
  the user leaves it out by choice, so it is shown only for a run-on, with
  both clauses `RUN_ON_WORDS` (15) words or more to the nearest mark
  (`run_on`). On the two test books, 674 of these went down to 0. At 12, the
  2 that got through were not real run-ons.
- Comma after an opening phrase ("In 1988 I ...", "At school we ...",
  `MISSING_COMMA_AFTER_INTRODUCTORY_PHRASE`, 20 December 2026) is off:
  the user never uses that comma, so it was wrong nearly every time.
- Sentences beginning with "I" (`fourth_with_i`, 23 December 2026): the books
  are memoirs, so a run is reported once, at its fourth sentence, with no
  suggestions. LanguageTool reports the third and each one after. Other
  words ("He", "The") are still reported at three.
- Misreadings dropped (`misread`, 6 December 2026): a place's own name
  for its English one (`EN_SIMPLE_REPLACE_*` or a rule named after the
  word, checked against the places list; accented names without it);
  `EN_UNPAIRED_QUOTES` at an apostrophe before digits ('80s, '87-89) or
  a one-word quotation, whose ’ LanguageTool reads as an apostrophe
  (‘O’ as O’Brien, ‘win’ as goin’; 20 December 2026);
  `EN_SPECIFIC_CASE` when the first word is already capitalised ("Brighton
  beach") or is "the" or a compass word ("northern Europe"); any match
  just before a bold title starting with an article ("whose
  \textbf{The ...}").
- Four groups by `kind_of(rule, category)`, all shown (the user's choice):
  grammar and typos 69, British usage 27, hyphens/compounds/accents 68,
  commas and style 626 on the test book. Unknown rules count as grammar.
  `groups._KINDS` splits a stage into groups by `Finding.group`, for this
  and layout alike.
- `tests/conftest.py` makes `languagetool.server` unavailable outside
  `test_languagetool.py`, which has one test against the real server.
- Tense (`checks/tense.py`, 25 November 2026) uses `languagetool.tag`:
  `languagetool -l en-GB -t` on stdin, a separate Java run (~10 s; the
  server has no tagging request). Tagger lines are placed back in the prose
  by searching forward from a cursor. Reported: a present sentence with a
  past one either side in its paragraph; dialogue (“…”) and bold ignored.
  Lessons from tuning on two books (50 → 17 and 11): count only a verb
  phrase's first word (else "would turn … set … start" reads as present),
  plus be/have/do anywhere (the chunker leaves "Was she…" outside a verb
  phrase); would/could/might/'d count as past; skip words after "to",
  capitalised words mid-sentence ("Rolls"), and words that can be IN/RP/UH
  ("out", "down"). Remaining noise: tagger errors ("rain drops arrived").

## "it's" for "its" (28 December 2026)

- LanguageTool finds most, but fewer in verse and fragments. `grammar` also
  reports a lower-case "it's" after a preposition. Not after "for" (because),
  "over" and others that end a clause, or "now/then/later on". On eight
  books: 3 found, all wrong, no false alarms.
- Still missed: "the car, it's horn blaring" (no preposition). Guessing at
  nouns would flag "it's love", "it's Christmas", and some correct lyrics.

## Publishing

The repository is public. Nothing personal goes in it: no home paths,
book titles, document excerpts or addresses. `tests/test_no_personal_data.py`
enforces this; its denylist of identifying terms lives in the gitignored
`local/identifying-terms.txt`, because listing a term in order to assert
its absence would publish it.

## Not done yet

- Layout thresholds (`checks/layout/find.py` constants) are the user's to set;
  tightened 27 December 2026, as there were too many to go through:
  - "directly above" means left edges within half a point (`ABOVE_POINTS`);
    it was centres within 10% of the word's width.
  - Lone "I"s: two or more on the same side of one paragraph (29 December
    2026: one on each side is fine); no count per page.
  - Words of four letters or more only (`REPEAT_LETTERS`), for all of them:
    starting or ending two lines running, "directly above" and stacks.
  - Stacks (asked for 24 November 2026): three lines of the same word with
    centres within 75% of a width (`STACK_SHIFT`); four or more at any
    overlap (`TALL_STACK_SHIFT`, own group).
- Headings at the foot and part pages (asked for 25 November 2026): a
  title with fewer than `LINES_UNDER_TITLE` (3) lines below it when the
  text goes on overleaf; a `\part`'s page (grey in house style; the books
  are `openany`) on an even PDF page. Part pages are found by their text
  alone on a page, not by colour, and point at the `\part` itself.
  A blank page after a part page is reported too (`part-blank`, asked for
  2 December 2026): the text may start on the left-hand page overleaf. Not
  when another part page follows, as the blank keeps that on the right. Both
  test books: none of either (nearest heading 5 lines up; all parts odd).

## Running

    uv tool install --editable .     # once; gives `tex-check` on PATH
    tex-check document.tex --only repeats
    tex-check document.tex --web     # browser view
    uv run pytest                    # tests: the full suite, before a PR
    uv run pytest -m "not slow"      # quick core while developing (slow tests are @pytest.mark.slow)
    uvx ruff check                   # lint, config in pyproject.toml
