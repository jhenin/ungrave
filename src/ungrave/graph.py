"""Which drawn thing belongs to which: the links the reading rules made in a system, each noted as it is decided, and what
can be checked on them without a reference."""
import collections
from dataclasses import dataclass
from typing import Any


@dataclass(eq=False, slots=True)
class Link:
    kind: str  # what `a` is to `b`: see `LinkGraph`
    a: Any
    b: Any
    distance: float | None = None  # between them, in staff spaces (None: not what decided)
    rule: str = ''  # the case of the rule that chose it, where it has several


def key(obj):
    """What tells an object apart: itself for a line (a tuple, compared by value), its identity otherwise."""
    return obj if isinstance(obj, tuple) else id(obj)


class LinkGraph:
    """The links of one system, found by kind and from either end. Kinds (`a` -> `b`):

    stem: `Note` -> `VLine`; chord: `Note` -> the chord (list); beam, flag: `Beam`, `Glyph` -> `VLine`; tremolo: `Beam` or
    `Glyph` -> `Note`; dot: `Glyph` -> `Note` or `Rest`; accidental: `Glyph` -> `Note`; articulation: `Glyph` -> `Note`,
    `Rest` or `Staff` (a fermata over a barline); grace: `Note` -> `Note` (a grace chord, the chord after it); ossia:
    `Note` -> `Note` (an ossia's chord, the one it may replace); tie, slur:
    `Arc` -> `Note` (`rule`: 'start' or 'stop'); open: `Arc` -> `Note`, an arc running over the system's end or start.

    A chord stands for itself by its first note, except in `chord`. The objects hold the data: the graph only refers to
    them."""

    def __init__(self):
        self.links = []
        self.by_end = collections.defaultdict(list)  # key of an object -> its links, from either end

    def __reduce__(self):
        # (saved and loaded, or copied: the objects are others, found by an index of their own)
        return rebuilt, (self.links,)

    def add(self, kind, a, b, distance=None, rule=''):
        link = Link(kind, a, b, distance, rule)
        self.links.append(link)
        self.by_end[key(a)].append(link)
        self.by_end[key(b)].append(link)

    def remove(self, kind, a, b=None):
        """Takes back the links of `kind` from `a` (to `b` only, if given)."""
        for link in self.of(a, kind):
            if link.a is a and (b is None or key(link.b) == key(b)):
                self.links.remove(link)
                self.by_end[key(a)].remove(link)
                self.by_end[key(link.b)].remove(link)

    def of(self, obj, kind=None):
        """The links of an object (of one kind)."""
        return [k for k in self.by_end.get(key(obj), ()) if kind is None or k.kind == kind]

    def ends(self, obj, kind):
        """What an object is linked to by `kind`: the stem of a note, the notes of a stem..."""
        me = key(obj)
        return [k.b if key(k.a) == me else k.a for k in self.of(obj, kind)]

    def kind(self, kind):
        return [k for k in self.links if k.kind == kind]


def rebuilt(links):
    """A `LinkGraph` of these links."""
    graph = LinkGraph()
    for k in links:
        graph.add(k.kind, k.a, k.b, k.distance, k.rule)
    return graph


def check(system, fnt):
    """What is wrong with the links of a `SystemRead`, whatever the music: [(what, staff (from 1), x)]."""
    graph, out = system.links, []
    for i, sd in enumerate(system, 1):
        for g in sd.glyphs:
            links = graph.of(g)
            if g.c == fnt.DOT and len([k for k in links if k.kind == 'dot']) > 1:
                out.append(('dot of two', i, g.x))
            if not links and g.c == fnt.DOT:
                out.append(('dot of nothing', i, g.x))
            elif not links and g.c in fnt.FLAGS:
                out.append(('flag without a stem', i, g.x))
            elif not links and g.c in fnt.ARTIC and g.c not in fnt.NOTEHEADS:
                out.append(('articulation of nothing', i, g.x))
        for ch in sd.chords:
            for h in ch:
                if h.kind in ('half', 'black') and not graph.of(h, 'stem'):
                    out.append(('note without its stem', i, h.x))
                if len(graph.of(h, 'accidental')) > 1:
                    out.append(('two accidentals on a note', i, h.x))
            for stem in graph.ends(ch[0], 'stem'):
                if graph.of(stem, 'flag') and graph.of(stem, 'beam'):
                    out.append(('flag and beam on a stem', i, ch[0].x))
    return out
