"""The jump score: a short MusicXML file with the marks that order the playing (segno, coda, To Coda, Fine, D.S., D.C.,
repeats and endings), for the notation programs `generate.py` runs to engrave.

    python tests/generated/jumps.py OUT.musicxml

A voice with lyrics and a bass part, 2/4, twelve measures on three systems. A real piece has one jump or two: all are here
to be drawn, not to be played. What each measure holds is listed in MARKS."""
import sys

# measure -> its marks: (where: 'start' | 'end', what, printed text or None for a sign, MusicXML <sound> attribute)
MARKS = {
    2: [('start', 'segno', None, 'segno="segno"')],
    4: [('end', 'tocoda', 'To Coda', 'tocoda="coda"')],
    6: [('end', 'dalsegno', 'D.S. al Coda', 'dalsegno="segno"')],
    7: [('start', 'coda', None, 'coda="coda"')],
    8: [('end', 'fine', 'Fine', 'fine="yes"')],
    12: [('end', 'dacapo', 'D.C. al Fine', 'dacapo="yes"')],
}
REPEATS = {9: 'forward', 10: 'backward', 11: 'backward'}
ENDINGS = {10: ('1', 'stop'), 11: ('2', 'stop')}
SYSTEMS = (5, 9)
WORDS = 'sing to the Lord a new and joyful sweet song of praise and thanks to him who made the'.split()


def direction(mark):
    _, what, text, sound = mark
    sign = f'<words>{text}</words>' if text else f'<{what}/>'
    return f'<direction placement="above"><direction-type>{sign}</direction-type><sound {sound}/></direction>'


def part(pid, pitches, octave, clef, lyrics):
    out = []
    for m in range(1, 13):
        el = []
        if m in SYSTEMS:
            el.append('<print new-system="yes"/>')
        if m == 1:
            el.append('<attributes><divisions>1</divisions><key><fifths>0</fifths></key><time><beats>2</beats>'
                      f'<beat-type>4</beat-type></time><clef><sign>{clef[0]}</sign><line>{clef[1]}</line></clef></attributes>')
        if m in ENDINGS or REPEATS.get(m) == 'forward':
            el.append('<barline location="left">'
                      + (f'<ending number="{ENDINGS[m][0]}" type="start"/>' if m in ENDINGS else '')
                      + ('<repeat direction="forward"/>' if REPEATS.get(m) == 'forward' else '') + '</barline>')
        marks = MARKS.get(m, []) if pid == 'P1' else []
        el += [direction(k) for k in marks if k[0] == 'start']
        for i in range(2):
            p = pitches[(2 * m + i) % len(pitches)]
            word = f'<lyric><syllabic>single</syllabic><text>{WORDS[(2 * m + i) % len(WORDS)]}</text></lyric>' if lyrics else ''
            el.append(f'<note><pitch><step>{p}</step><octave>{octave}</octave></pitch><duration>1</duration>'
                      f'<type>quarter</type>{word}</note>')
        el += [direction(k) for k in marks if k[0] == 'end']
        if m in ENDINGS or REPEATS.get(m) == 'backward' or m == 12:
            el.append('<barline location="right">' + ('<bar-style>light-heavy</bar-style>' if m == 12 else '')
                      + (f'<ending number="{ENDINGS[m][0]}" type="{ENDINGS[m][1]}"/>' if m in ENDINGS else '')
                      + ('<repeat direction="backward"/>' if REPEATS.get(m) == 'backward' else '') + '</barline>')
        out.append(f'<measure number="{m}">{"".join(el)}</measure>')
    return f'<part id="{pid}">{"".join(out)}</part>'


def score():
    return ('<?xml version="1.0" encoding="UTF-8"?>\n<!DOCTYPE score-partwise PUBLIC "-//Recordare//DTD MusicXML 3.1 Partwise//EN"'
            ' "http://www.musicxml.org/dtds/partwise.dtd">\n<score-partwise version="3.1"><work><work-title>ungrave jump score'
            '</work-title></work><identification><creator type="composer">ungrave tests</creator></identification><part-list>'
            '<score-part id="P1"><part-name>Voice</part-name></score-part><score-part id="P2"><part-name>Bass</part-name>'
            '</score-part></part-list>' + part('P1', 'GABCBA', 4, ('G', 2), True) + part('P2', 'CDEFED', 3, ('F', 4), False)
            + "</score-partwise>\n")


if __name__ == '__main__':
    with open(sys.argv[1] if len(sys.argv) > 1 else 'jumps.musicxml', 'w', encoding='utf-8') as f:
        f.write(score())
