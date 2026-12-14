"""How a score is drawn, as far as it can be measured: conventions that hold for the whole document, found on the pages that
show them and used on those that don't (`vector.read_pages`)."""
import collections
from dataclasses import dataclass, field


@dataclass(eq=False, slots=True)
class Conventions:
    """Measured on all the pages before any is read. A page's own evidence comes first where it has some."""
    thin_bars: tuple = (0, 0)  # probable barlines as thin as stems, probable barlines in all (`layout.thin_barlines`)
    figure_styles: collections.Counter = field(default_factory=collections.Counter)  # {(font, size) of figures: digits}
    figure_depths: list = field(default_factory=list)  # depth of their top row below each staff that has some, in sp
    lyric_styles: collections.Counter = field(default_factory=collections.Counter)  # {(font, size): words}, where a page
    #                                                                  shows it dense enough for lyrics (`texts.lyric_words`)
    lyric_heights: collections.Counter = field(default_factory=collections.Counter)  # {height of a lyric row below its
    #                                                                                staff, in sp: staves}
    verse_fonts: set = field(default_factory=set)  # fonts of other verses than the lyrics' (`texts.verse_rows`)
    hyphens: tuple = (0, 0)  # lyric hyphens typed as '-', drawn as lines (`texts.count_hyphens`)
    dynamics: dict = field(default_factory=lambda: {'lyric': collections.Counter(), 'plain': collections.Counter()})
    #                                          {kind of staff: {'below' | 'above': dynamics}} (`links.dynamic_votes`)

    @property
    def figure_style(self):
        return most_common(self.figure_styles)

    @property
    def lyric_style(self):
        return most_common(self.lyric_styles)

    def lyrics_at(self, height, tolerance, share=0.1):
        """Whether the score's lyrics usually have a row at this height below their staff: a tenth of the rows at least (those
        of a score with many crowded staves stand at any height once or twice; `share=0`: whether any does)."""
        near = sum(n for h, n in self.lyric_heights.items() if abs(h - height) < tolerance)
        return near > 0 and near >= share * sum(self.lyric_heights.values())


def dynamics_side(votes, kind):
    """The side ('below'/'above') on which `votes` ({kind: Counter}, a page's or the score's) put the dynamics of a kind of
    staff ('lyric': with lyrics, 'plain'), once they are clear (at least 2, two thirds agreeing), else None."""
    v = votes[kind]
    if sum(v.values()) < 2:
        return None
    side, n = v.most_common(1)[0]
    return side if n >= 2 * sum(v.values()) / 3 else None


def most_common(counter):
    return counter.most_common(1)[0][0] if counter else None


def add(a, b):
    """The sums of two tuples of counts."""
    return tuple(x + y for x, y in zip(a, b))
