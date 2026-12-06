"""The gap score: a short MusicXML file with the symbols the test scores lack (tests/private/GAPS.md), for the
notation programs `generate.py` runs to engrave.

    python tests/generated/gaps.py OUT.musicxml

Two parts: a voice (treble) and a bass part (bass clef, then bass 8 and treble 8va), 4/4 then 6/8. What it holds,
measure by measure, is listed in BARS below. Pedal, segno/coda and grace notes are in it although ungrave doesn't read
them yet (their glyphs are expected as unknown-glyph warnings).
"""
import sys

from music21 import (articulations, bar, clef, duration, dynamics, expressions, key, meter, note, repeat, stream,
                     tempo)


def n(p, ql=1.0, **kw):
    x = note.Note(p, quarterLength=ql)
    for k, v in kw.items():
        setattr(x, k, v)
    return x


def r(ql=1.0):
    return note.Rest(quarterLength=ql)


def with_(x, *marks):
    for m in marks:
        if isinstance(m, articulations.Articulation):
            x.articulations.append(m)
        else:
            x.expressions.append(m)
    return x


def triplet(*pitches, ql=1/3):
    out = []
    for p in pitches:
        x = note.Note(p)
        x.duration = duration.Duration(ql * 3 / 2)
        x.duration.appendTuplet(duration.Tuplet(3, 2))
        out.append(x)
    return out


def head(x, shape):
    x.notehead = shape
    return x


BARS = [
    'm1: tempo, dynamics fff then ppp, accent/staccatissimo/marcato/tenuto, mordent, turn',
    'm2: triplets of eighths, sfz, fp, a trill',
    'm3: double sharp, double flat, cautionary natural, x and diamond heads',
    'm4: 16th, 32nd and 64th notes and rests, a dotted eighth',
    'm5: a grace note, a breath mark, segno',
    'm6: 6/8, fermata, coda; the bass part: pedal down/up',
]


def voice():
    p = stream.Part(id='V')
    p.partName = 'Voice'
    m = stream.Measure(number=1)
    m.append([clef.TrebleClef(), key.KeySignature(0), meter.TimeSignature('4/4'),
              tempo.MetronomeMark(number=80, referent=note.Note(type='quarter'))])
    a = with_(n('C5'), articulations.Accent())
    m.insert(0, dynamics.Dynamic('fff'))
    m.append([a, with_(n('D5'), articulations.Staccatissimo(), expressions.Mordent()),
              with_(n('E5'), articulations.StrongAccent(), expressions.Turn())])
    m.insert(3, dynamics.Dynamic('ppp'))
    m.append(with_(n('F5'), articulations.Tenuto()))
    p.append(m)
    m = stream.Measure(number=2)
    m.insert(0, dynamics.Dynamic('sfz'))
    m.append(triplet('G4', 'A4', 'B4') + triplet('C5', 'B4', 'A4'))
    m.insert(2, dynamics.Dynamic('fp'))
    m.append([with_(n('G4'), expressions.Trill()), r()])
    p.append(m)
    m = stream.Measure(number=3)
    m.append([n('F##4'), n('B--4'), head(n('C5'), 'x'), head(n('D5', 0.5), 'diamond'), r(0.5)])
    p.append(m)
    m = stream.Measure(number=4)
    m.append([n('C5', 0.25), n('D5', 0.25), r(0.25), r(0.125), n('E5', 0.125),
              n('F5', 0.0625), n('E5', 0.0625), r(0.0625), r(0.0625), n('D5', 0.75), n('C5', 2)])
    p.append(m)
    m = stream.Measure(number=5)
    g = n('D5').getGrace()
    m.append([g, n('C5', 2), with_(n('B4'), articulations.BreathMark()), n('A4')])
    m.insert(0, repeat.Segno())
    p.append(m)
    m = stream.Measure(number=6)
    m.append([meter.TimeSignature('6/8'), with_(n('C5', 3), expressions.Fermata())])
    m.insert(0, repeat.Coda())
    m.rightBarline = bar.Barline('final')
    p.append(m)
    return p


def bass():
    p = stream.Part(id='B')
    p.partName = 'Bass'
    m = stream.Measure(number=1)
    m.append([clef.BassClef(), key.KeySignature(0), meter.TimeSignature('4/4'), n('C3', 4)])
    p.append(m)
    m = stream.Measure(number=2)
    m.append([n('G2', 2), n('C3', 2)])
    p.append(m)
    m = stream.Measure(number=3)
    m.append([clef.Bass8vbClef(), n('E3', 2), n('A2', 2)])
    p.append(m)
    m = stream.Measure(number=4)
    m.append([clef.Treble8vaClef(), n('C6', 4)])
    p.append(m)
    m = stream.Measure(number=5)
    m.append([clef.BassClef(), n('G2', 4)])
    p.append(m)
    m = stream.Measure(number=6)
    m.append([meter.TimeSignature('6/8'), n('C3', 3)])
    m.rightBarline = bar.Barline('final')
    p.append(m)
    return p


def score():
    s = stream.Score()
    from music21 import metadata
    s.metadata = metadata.Metadata(title='ungrave gap score', composer='ungrave tests')
    s.append([voice(), bass()])
    return s


if __name__ == '__main__':
    score().write('musicxml', fp=sys.argv[1] if len(sys.argv) > 1 else 'gaps.musicxml')
