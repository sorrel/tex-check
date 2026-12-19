# Fix button in the browser view

## Intent

A one-press Fix beside Open in Texifier and OK, for findings with a
suggestion ("top up" → "top-up", "hitch-hiked" → "hitchhiked"), so
mechanical corrections need no trip to the editor. Undo must always be
possible.

## Approaches

- **A. Write the .tex directly (chosen).** Instant, works with Texifier
  closed, never touches the keyboard or focus.
- B. Type the change in Texifier (find phrase, overtype). Texifier's ⌘Z
  would work, but it is slow, steals focus, and fails when the find fails.

## Texifier 1.9.33 and on-disk changes (tested 19 December 2026)

- No unsaved edits: reloads silently within 1 s, foreground or
  background, after an in-place write or an atomic replace.
- Unsaved edits: asks "File changed outside of Texifier" (Version in
  editor / Version on disc). Never silently loses either side.
- Its buffer state cannot be read (no AXModified), so tex-check cannot
  tell beforehand.

## Design

- **Which uses get Fix:** the finding has suggestions and the flagged
  source is plain text (no `\`, `{`, `}`, `$`, `%`, `~` and no line
  break), so a fix never drops markup. One suggestion: a Fix button.
  Several (spelling): each suggestion is its own fix button.
- **The write:** re-read the file; the checked text must still be at the
  checked offset, else refuse ("file changed since the check; re-check").
  Replace just that span, write via a temporary file and `os.replace`,
  same encoding as read. The use leaves the page at once; the watcher is
  rebaselined and a re-check follows.
- **Done log:** a `fix` entry with `text` (old), `replacement` (new),
  `context` and `line`. The about line mentions it.
- **Undo:** finds the replacement where the fix put it (offset first, then
  the fixed context, unique only), restores the old text, logs `undo`.
  If it cannot be found unambiguously, says so and changes nothing.
- **Lost fix:** if the re-check after a fix still has that finding (say
  Version in editor was chosen), the page says the fix did not stick.
- **Safety:** ids only from the session, as now; the server only ever
  writes the one .tex it was started on.

## Left to the builder

Button wording and styling; exact plain-text rule; test layout.
