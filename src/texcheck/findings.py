"""The one record type every check produces."""

from dataclasses import dataclass, field


@dataclass
class Finding:
    """A problem at a span of the extracted prose.

    `start`/`end` index the Prose text; the report maps them back to the
    source. `group` lets a stage collapse many findings into one row (the
    spelling stage groups by word).
    """

    stage: str
    start: int
    end: int
    message: str
    note: str = ""
    suggestions: list[str] = field(default_factory=list)
    group: str = ""
    #: (prose offset, label) for each of the first suggestions that goes in
    #: elsewhere, replacing nothing: a missing bracket. The rest replace the span.
    inserts: list[tuple[int, str]] = field(default_factory=list)
    #: The prose span the suggestions replace, if not the whole finding: the
    #: one wrong word of "It rained. then".
    replaces: tuple[int, int] | None = None

    @property
    def shown_suggestions(self) -> list[str]:
        """The suggestions as read: an insert's label ("left)") says where it goes."""
        labels = [label for _, label in self.inserts]
        return labels + self.suggestions[len(labels):]


class Skipped(RuntimeError):
    """A stage could not run here (no aspell, no PDF); the message says why."""
