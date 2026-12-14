"""The marks that order the playing (`ungrave.jumps`): what their texts say, the measure they belong to, which coda sign is
the one to leave from; and the jump score (tests/generated/jumps.py) as several programs engrave it."""
import os

os.environ['UNGRAVE_DATA'] = ''
import pathlib
import re
import sys
import tempfile
import unittest

from ungrave import jumps
from ungrave.jumps import CODA, SEGNO
from ungrave.model import Glyph, Jump, Measure

from test_glyphs import private_rule

HERE = pathlib.Path(__file__).parent
OUT = HERE / "generated" / "out"


def jump(kind, text=None, x0=0, x1=10):
    return Jump(kind, text, x0, x1, 0, None, 'above')


def written(xml):
    """{measure: [(its mark in <sound>, its value, whether it stands before the notes)]} of the first part."""
    out = {}
    for number, m in re.findall(r'<measure number="(\w+)"(.*?)</measure>', xml.split('<part id')[1], re.S):
        for d in re.finditer(r'<sound (segno|coda|tocoda|dalsegno|dacapo|fine)="([^"]*)"', m):
            out.setdefault(int(number), []).append((d[1], d[2], '<note' not in m[:d.start()]))
    return out


class TestTexts(unittest.TestCase):
    def test_kinds(self):
        for text, kind in {
                'D.C.': 'dacapo', 'D. C. al Fine': 'dacapo', 'D.C.al Fine': 'dacapo', 'Da Capo al Coda': 'dacapo',
                'D.S. al Coda': 'dalsegno', f'D.S. {SEGNO} al {CODA}': 'dalsegno', f'Dal {SEGNO} al Fine': 'dalsegno',
                'To Coda': 'tocoda', f'To {CODA}': 'tocoda', f'To Coda ({CODA})': 'tocoda', 'al Coda': 'tocoda',
                CODA: 'coda', f'{CODA} Coda': 'coda', SEGNO: 'segno', 'Fine': 'fine',
                # (a section's title, a lyric, a dynamic, names)
                'Coda': None, 'fine': None, 'dim. al Fine': None, 'D.Scarlatti': None, 'Das': None}.items():
            self.assertEqual(jumps.jump_kind(text), kind, text)

    def test_runs(self):
        # a coda sign right after "D.C." is that of the next measure, unless a word leads to it
        for text, one in {f'D.C. {CODA}': False, f'D.C. al {CODA}': True, f'D.S. al Coda e poi la {CODA}': True,
                          f'D.S. {SEGNO} al Coda': True, 'D.S. Bach': False, 'D.C. Allegro': False}.items():
            self.assertEqual(jumps.goes_on(text), one, text)

    def test_words(self):
        for text, words in {f'To {CODA}': 'To Coda', f'To Coda ({CODA})': 'To Coda', f'D.S. {SEGNO} al {CODA}': 'D.S. al Coda',
                            f'Dal {SEGNO} al Fine': 'Dal Segno al Fine', '(D.C. al Fine)': '(D.C. al Fine)'}.items():
            self.assertEqual(jumps.printed_words(text), words)


class TestPlaces(unittest.TestCase):
    """Three measures of a system ending at x = 100, 200, 300; a staff space is 5."""

    def at(self, *a):
        return jumps.place(jump(*a), [0, 100, 200], [100, 200, 300], 5)

    def test_places(self):
        for a, where in {('segno', None, 110, 116): (1, 'start'), ('segno', None, 92, 98): (1, 'start'),
                         ('segno', None, 10, 16): (0, 'start'),
                         ('fine', 'Fine', 180, 199): (1, 'end'), ('fine', 'Fine', 190, 210): (1, 'end'),
                         # in a narrow measure, from its opening barline to its closing one; past the last barline; started at it
                         ('dacapo', 'D.C. al Fine', 102, 198): (1, 'end'), ('dacapo', 'D.C.', 310, 330): (2, 'end'),
                         ('tocoda', 'To Coda', 200, 240): (1, 'end'), ('tocoda', 'To Coda', 130, 150): (1, 'end')}.items():
            self.assertEqual(self.at(*a), [where], a)
        self.assertEqual(self.at('coda', None, 92, 98), [(1, 'start'), (0, 'end')])


class TestResolve(unittest.TestCase):
    def marks(self, *placed, n=12, words=()):
        ms = [Measure() for _ in range(n)]
        for mn, side, j in placed:
            ms[mn - 1].jumps.append((j, side))
        for mn, w in words:
            ms[mn - 1].words.append((0, w))
        return [(mn, side, kind, name) for mn, side, _, kind, name in jumps.resolve([ms])], ms

    def test_two_coda_signs(self):
        # without "To Coda": leave at the first, land at the second, on the other side of the D.S.
        a, b = jump('coda'), jump('coda')
        got, _ = self.marks((2, 'start', jump('segno')), (5, 'start', a), (4, 'end', a), (8, 'end', jump('dalsegno', 'D.S.')),
                            (9, 'start', b), (8, 'end', b))
        self.assertEqual(got, [(2, 'start', 'segno', 'segno'), (4, 'end', 'tocoda', 'coda'), (8, 'end', 'dalsegno', 'segno'),
                               (9, 'start', 'coda', 'coda')])

    def test_two_songs(self):
        # each its own segno and coda
        one = [(1, 'start', jump('segno')), (2, 'end', jump('tocoda', 'To Coda')), (3, 'end', jump('dalsegno', 'D.S.')),
               (4, 'start', jump('coda'))]
        two = [(mn + 4, side, jump(j.kind, j.text)) for mn, side, j in one]
        got, _ = self.marks(*one, *two)
        self.assertEqual([g[2:] for g in got], [('segno', 'segno'), ('tocoda', 'coda'), ('dalsegno', 'segno'), ('coda', 'coda'),
                                                ('segno', 'segno2'), ('tocoda', 'coda2'), ('dalsegno', 'segno2'),
                                                ('coda', 'coda2')])

    def test_coda_word(self):
        # "Coda" without a sign: where the coda starts if something leads to it, else a title
        got, ms = self.marks((6, 'end', jump('dacapo', 'D.C. al Coda')), words=[(7, 'Coda')])
        self.assertEqual(got[-1], (7, 'start', 'coda', 'coda'))
        self.assertEqual(ms[6].words, [])
        got, ms = self.marks((6, 'end', jump('dacapo', 'D.C. al Fine')), words=[(7, 'Coda')])
        self.assertEqual(len(got), 1)
        self.assertEqual(ms[6].words, [(0, 'Coda')])

    def test_over_several_staves(self):
        got, _ = self.marks((6, 'end', jump('fine', 'Fine')), (6, 'end', jump('fine', 'Fine')))
        self.assertEqual(len(got), 1)


def jump_scores():
    return sorted(OUT.glob("jumps-*.pdf"))


@unittest.skipUnless(jump_scores(), "made by tests/generated/generate.py")
class TestEngraved(unittest.TestCase):
    def test_marks(self):
        from ungrave import convert
        sys.path.insert(0, str(HERE / "generated"))
        from jumps import ENDINGS, MARKS, REPEATS
        want = {mn: [(kind, re.search('"(.*)"', sound)[1], side == 'start') for side, kind, _, sound in marks]
                for mn, marks in MARKS.items()}
        for pdf in jump_scores():
            with self.subTest(pdf.name), tempfile.TemporaryDirectory() as d:
                warnings = convert(str(pdf), f"{d}/r.musicxml")
                xml = pathlib.Path(f"{d}/r.musicxml").read_text(encoding="utf-8")
                self.assertEqual([w for w in warnings if not w.startswith(("header:", "source:"))], [])
                self.assertEqual(written(xml), want)
                for part in xml.split('<part id')[1:]:
                    ms = dict(re.findall(r'<measure number="(\w+)"(.*?)</measure>', part, re.S))
                    self.assertEqual({int(k): r[1] for k, m in ms.items() if (r := re.search('<repeat direction="(.*?)"', m))},
                                     REPEATS)
                    self.assertEqual({int(k): r[1] for k, m in ms.items() if (r := re.search('<ending number="(.*?)"', m))},
                                     {k: n for k, (n, _) in ENDINGS.items()})


@unittest.skipUnless(private_rule("repeats"), "private score not present")
class TestRepeats(unittest.TestCase):
    def test_repeats(self):
        # MuseScore 2: the dots of its repeat barlines (their origin under the ink); "D.C." beside the sign of the coda
        from ungrave import convert
        with tempfile.TemporaryDirectory() as d:
            convert(str(private_rule("repeats")), f"{d}/r.musicxml")
            xml = pathlib.Path(f"{d}/r.musicxml").read_text(encoding="utf-8")
        top = xml.split('<part id')[1]
        self.assertEqual([len(re.findall(f'<repeat direction="{w}"', top)) for w in ('forward', 'backward')], [2, 3])
        self.assertEqual({k: [m[0] for m in v] for k, v in written(xml).items()}, {3: ['tocoda'], 11: ['dacapo'], 12: ['coda']})


if __name__ == "__main__":
    unittest.main()
