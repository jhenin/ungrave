"""Convert the test PDFs (MuseScore, Finale) and compare them with the scores they were exported from.

Run with `python -m unittest discover tests` (or pytest). Skipped when the test files are absent.
Besides the score in this directory, every `X.pdf` + `X.mxl` pair in `tests/private/` (not versioned)
is tested the same way, with the expected values taken from the reference.
"""
import os

# (the user's own glyph data, read over the package's, must not change the results)
os.environ['UNGRAVE_DATA'] = ''
import html
import json
import pathlib
import re
import sys
import tempfile
import unittest
import zipfile

HERE = pathlib.Path(__file__).parent
PRIVATE = HERE / "private"
sys.path.insert(0, str(HERE.parent / "scripts"))


def reference_xml(path):
    """MusicXML text of a .mxl (compressed) or .musicxml/.xml reference."""
    if path.suffix != ".mxl":
        return path.read_text(encoding="utf-8")
    with zipfile.ZipFile(path) as z:
        root = re.search(r'full-path="([^"]+)"', z.read("META-INF/container.xml").decode()).group(1)
        return z.read(root).decode("utf-8")


class Base:
    """Converts PDF once and compares it with REF. TOTAL (measures in all parts) and TITLE are
    checked when given; KNOWN: (part index, measure) pairs (or (part index, 'slurs')) that differ for a
    known reason; KNOWN_WARNINGS: regular expressions of expected warnings."""
    PDF = REF = TITLE = None
    TOTAL = None
    BACKEND = "musescore"
    KNOWN = ()
    KNOWN_WARNINGS = ()
    # for a score expected to fail in places: ceilings instead of KNOWN/KNOWN_WARNINGS (a regression guard)
    MAX_DIFFERING = None
    MAX_WARNINGS = None
    FERMATA_ANY_PART = False  # compare fermata positions without their part (when parts can't be told apart)
    # ceiling on the self-assessment's total over the systems (vector.assess_system): a guard on the metric,
    # each score's value accounted for in its class; None: not checked
    MAX_ASSESSMENT = None
    LYRICS = True  # False: the reference was exported without lyrics
    FERMATAS = True  # False: the reference was exported without the printed fermatas
    GROUPS = True  # False: the reference was exported without its staff groups
    INVISIBLE_DASHES = []  # texts of the reference's text lines printed without their dashes (read as words)
    scores = None  # (see `parsed`)

    @classmethod
    def setUpClass(cls):
        from ungrave import convert, detect
        cls.backend = detect(str(cls.PDF))
        cls.tmp = tempfile.TemporaryDirectory()
        cls.out = pathlib.Path(cls.tmp.name) / "out.musicxml"
        cls.warnings = convert(str(cls.PDF), str(cls.out))
        cls.xml = cls.out.read_text(encoding="utf-8")
        cls.ref_xml = reference_xml(cls.REF)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()
        cls.scores = None

    @classmethod
    def parsed(cls):
        """The conversion and the reference as music21 reads them (once for the class)."""
        if cls.scores is None:
            from music21 import converter
            cls.scores = converter.parse(str(cls.out)), converter.parse(str(cls.REF))
        return cls.scores

    def test_detected(self):
        self.assertEqual(self.backend, self.BACKEND)

    def test_no_warnings(self):
        if self.MAX_WARNINGS is not None:
            self.assertLessEqual(len([w for w in self.warnings if not w.startswith("header:")]), self.MAX_WARNINGS)
            return
        self.assertEqual([w for w in self.warnings if not w.startswith("header:")
                          and not any(re.search(k, w) for k in self.KNOWN_WARNINGS)], [])

    def test_self_assessment(self):
        """Every system is assessed (the assessment never fails), its total at most MAX_ASSESSMENT."""
        res = getattr(self.warnings, 'assessment', None)
        if res is None:
            self.skipTest("no self-assessment for this backend")
        self.assertEqual([p for p, r in res if 'error' in r], [])
        self.assertTrue(all('links' in r for _, r in res))
        if self.MAX_ASSESSMENT is not None:
            self.assertLessEqual(sum(r['total'] for _, r in res), self.MAX_ASSESSMENT,
                                 "\n".join(f"{p}: {r}" for p, r in res if r['total']))

    def test_same_as_reference(self):
        from compare import compare
        bad, total, report = compare(*self.parsed(), ignore=set(self.KNOWN), lyrics=self.LYRICS)
        if self.TOTAL is not None:
            self.assertEqual(total, self.TOTAL)
        if self.MAX_DIFFERING is not None:
            self.assertLessEqual(bad, self.MAX_DIFFERING, "\n".join(report[-1:]))
            return
        self.assertEqual(bad, 0, "\n".join(report))

    def test_fermatas(self):
        """Fermatas on the same notes, the same way up. (Read from the XML: a <fermata> without a type
        is upright, but music21 reads it as inverted.)"""
        def where(score):
            return sorted(((0 if self.FERMATA_ANY_PART else pi), n.measureNumber, float(n.offset))
                          for pi, p in enumerate(score.parts)
                          for n in p.recurse().notesAndRests for e in n.expressions if e.classes[0] == 'Fermata')

        def types(xml):
            return sorted(re.findall(r'<fermata(?:\s[^>]*?type="(\w+)")?[^>]*?/?>', xml))
        if not self.FERMATAS:
            self.skipTest("the reference was exported without the printed fermatas")
        out, ref = self.parsed()
        self.assertEqual(where(out), where(ref))
        self.assertEqual([t or 'upright' for t in types(self.xml)], [t or 'upright' for t in types(self.ref_xml)])

    def test_dashes(self):
        """Text lines ("rit. - - -"): same texts and number of dashed lines as the reference."""
        def lines(xml):
            starts = re.findall(r'(?:<words[^>]*>([^<]*)</words>\s*</direction-type>\s*<direction-type>\s*)?'
                                r'<dashes type="start"', xml)
            return sorted(starts), xml.count('<dashes type="stop"')
        ref, stops = lines(self.ref_xml)
        for t in self.INVISIBLE_DASHES:
            ref.remove(t)
        self.assertEqual(lines(self.xml), (ref, stops - len(self.INVISIBLE_DASHES)))

    def test_groups(self):
        """Staff groups (brackets...) around the same parts as in the reference."""
        if not self.GROUPS:
            self.skipTest("the reference has no staff groups")
        def groups(xml):
            pl = re.search(r'<part-list>(.*?)</part-list>', xml, re.S).group(1)
            out = []
            for m in re.finditer(r'<part-group[^>]*type="(start|stop)"[^>]*?(/>|>(.*?)</part-group>)|<score-part ', pl, re.S):
                if m.group(1) is None:
                    out.append('part')
                elif m.group(1) == 'start':
                    sym = re.search(r'<group-symbol[^>]*>([^<]*)<', m.group(3) or '')
                    out.append('start ' + (sym.group(1) if sym else 'none'))
                else:
                    out.append('stop')
            # a brace around a single (multi-staff) part is implied: some programs write it, some don't
            s_ = " ".join(out).replace("start brace part stop", "part")
            return s_.split(" ")
        self.assertEqual(groups(self.xml), groups(self.ref_xml))

    def test_header(self):
        self.assertIn("<credit-type>title</credit-type>", self.xml)
        title = self.TITLE
        if title is None:
            m = re.search(r'<credit-type>title</credit-type>.*?<credit-words[^>]*>([^<]+)<', self.ref_xml, re.S)
            title = m and html.unescape(m.group(1).strip())
        if title:
            self.assertIn(title, html.unescape(self.xml))


PANIS = HERE / "CS-015_Panis_ecce_panis_ewus_etc-v1.pdf"


@unittest.skipUnless(PANIS.exists() and PANIS.with_suffix(".mxl").exists(), "test score not present")
class TestPanis(Base, unittest.TestCase):
    """Finale v27 with Sibelius's Opus fonts, through iLovePDF (no program metadata: read with the Opus
    profile), CPDL. An early-music edition: incipits (original clefs) left of the first system, unmetered
    measures (senza misura) of varying length, breves and breve rests, barlines as thin as stems, treble-8
    clefs, the voices' ranges as small notes before the first note."""
    PDF, REF = PANIS, PANIS.with_suffix(".mxl")
    TOTAL, TITLE, BACKEND = 230, "Panis evus typicatus", "sibelius"
    MAX_ASSESSMENT = 10  # the voices' ranges, small notes ignored on purpose (10 warnings)
    LYRICS = False  # the reference was exported without its lyrics
    FERMATAS = False  # nor the fermatas printed over the breve rests of m37 (read here)
    # m1: the reference has each voice's range (two small notes before the first note) as a quarter-note
    # chord; they are ignored here (not part of the music)
    KNOWN = [(p, 1) for p in range(5)]
    KNOWN_WARNINGS = (r"small notehead \(grace/cue note\) at x\d+ ignored",)


MAGNUM = HERE / "IMSLP19716-PMLP46230-O_Magnum_Mysterium.pdf"


@unittest.skipUnless(MAGNUM.exists() and MAGNUM.with_suffix(".mxl").exists(), "test score not present")
class TestMagnum(Base, unittest.TestCase):
    """LilyPond 2.18 through Ghostscript (IMSLP): an early-music edition, SATB, 3 pages, 74 measures.
    Emmentaler re-encoded in order of use (read by the glyph names of its /Differences), incipits with
    mensural clefs and the voices' ranges, musica ficta (accidentals above notes), a treble-8 clef whose
    '8' is italic text, upright measure numbers, mensural signs over the staff at the meter changes.
    No independent reference: the .mxl is ungrave's own output, checked by eye against the PDF (a
    regression snapshot, not ground truth)."""
    PDF, REF = MAGNUM, MAGNUM.with_suffix(".mxl")
    TOTAL, TITLE, BACKEND = 296, "O magnum mysterium", "lilypond"
    MAX_ASSESSMENT = 1  # the final breves, overfull as printed
    # the final breve fills two 2/2 measures: printed so in the source (overfull last measure)
    KNOWN_WARNINGS = (r"m74: duration 8 != 4",)


WERRECORE = HERE / "WerrecoreOCruxTutti.pdf"


@unittest.skipUnless(WERRECORE.exists() and WERRECORE.with_suffix(".mxl").exists(), "test score not present")
class TestWerrecore(Base, unittest.TestCase):
    """LilyPond 2.23 through Ghostscript; reference exported by Finale 27.4. 4 voices, 6 pages, 157 measures in
    two sections, each opening with the voices' ranges (ambitus: two heads joined by a thin line, left of the clef;
    the line had been read as a barline), breves, musica ficta. The lyrics were added to the PDF by hand with
    another tool; the reference has none."""
    PDF, REF = WERRECORE, WERRECORE.with_suffix(".mxl")
    TOTAL, TITLE, BACKEND = 628, "O crux viride lignum", "lilypond"
    LYRICS = False
    GROUPS = False  # the reference lost the bracket around the four staves
    KNOWN = ([(p, 89) for p in range(4)]  # the second section's ranges: a quarter chord in the reference
             # ties printed off the end of a system, missing in the reference
             + [(1, m) for m in (6, 7, 37, 38, 56, 57, 69, 70)]
             # musica ficta: the reference keeps the written pitch (the accidental as words); read as altering it
             + [(1, 74), (1, 80), (2, 60), (3, 77)])


VICTORIA = HERE / "Victoria.pdf"


@unittest.skipUnless(VICTORIA.exists() and VICTORIA.with_suffix(".mxl").exists(), "test score not present")
class TestVictoria(Base, unittest.TestCase):
    """Finale NotePad 2002 through the PScript5 driver and Distiller (CPDL); reference exported by Finale
    2014 (Dolet). SATB, 4 pages, 74 measures. Maestro as Mac Roman text; every line is a bundle of
    hairlines (staff lines, stems, barlines, beams), arcs are flattened into polygons; lyric syllables set
    without spaces ("vis-ce-ra"). The reference numbers the Alto's only verse 2 (compare ranks verses)."""
    PDF, REF = VICTORIA, VICTORIA.with_suffix(".mxl")
    TOTAL, BACKEND = 296, "finale"
    MAX_ASSESSMENT = 1  # m33: notes of two beats printed at one x (the onset warning)
    # Bajo m67: the PDF prints a stray hyphen between "ia," and "Al" (a layout leftover)
    KNOWN = [(3, 67)]
    # m33: the Alto's eighths (beat 3) are printed at the x of the Bajo's second half note (beat 2)
    KNOWN_WARNINGS = (r"p2 s3 Bajo/Alto m33: notes at x280 start at 2 and 3",)


SCHUTZ = HERE / "Schütz die mit Tränen.pdf"


@unittest.skipUnless(SCHUTZ.exists() and SCHUTZ.with_suffix(".mxl").exists(), "test score not present")
class TestSchutz(Base, unittest.TestCase):
    PDF, REF = SCHUTZ, SCHUTZ.with_suffix(".mxl")
    TOTAL, TITLE = 535, "HEINRICH SCHÜTZ"
    MAX_ASSESSMENT = 0


DIXIT = HERE / "1.DixitDominus-RV595.pdf"


@unittest.skipUnless(DIXIT.exists() and DIXIT.with_suffix(".mxl").exists(), "test score not present")
class TestDixitDominus(Base, unittest.TestCase):
    """Finale (CPDL): 11 parts, one of them on two staves (brace), hidden empty staves, two voices
    (Finale layers) on a staff, ties between voices, Finale's lyric hyphens as text."""
    PDF, REF = DIXIT, DIXIT.with_suffix(".mxl")
    TOTAL, TITLE, BACKEND = 696, "Dixit Dominus", "finale"
    MAX_ASSESSMENT = 0
    # The reference's lyric syllable types contradict the printed hyphens ("Se - de a", "is." then
    # "Se") in m35, m48, m49; Oboe m51-53: two whole notes in two voices, printed like a chord.
    KNOWN = [(p, m) for p in (2, 3, 4, 5, 6) for m in (48, 49)] + [(p, 35) for p in (4, 5, 6)] \
        + [(0, m) for m in (51, 52, 53)]


NEUE = HERE / "Brahms-Neue_Liebeslieder-15.pdf"


@unittest.skipUnless(NEUE.exists() and NEUE.with_suffix(".mxl").exists(), "test score not present")
class TestNeueLiebeslieder(Base, unittest.TestCase):
    """Sibelius (CPDL): SATB and two pianos (two braced staves each, several voices), octave clef as two
    glyphs, staccatos, voices entering mid-measure."""
    PDF, REF = NEUE, NEUE.with_suffix(".mxl")
    TOTAL, TITLE, BACKEND = 208, "Neue Liebeslieder", "sibelius"
    MAX_ASSESSMENT = 3  # 2 arcs from the previous system unmatched; a late-starting voice (no hidden rests modelled)
    # The reference keeps Sibelius's drawn hyphens as text ("- nug!", a lone "-") in m3, m15, m17, m18;
    # its last measure (m26) is 6/4 by an invisible time change; it encodes the ties of Soprano m8 and
    # Piano 1 m9 as slurs (the Capella engraving of the same piece has ties) and the slurs of Piano 2
    # m10-11 as ties; it has no slurs on the pianos' lower staves, though they are printed.
    KNOWN = [(p, m) for p in (0, 1, 2) for m in (3, 17, 18)] + [(0, 15), (3, 3), (3, 18)] \
        + [(p, 26) for p in range(8)] + [(0, 8), (4, 9), (7, 10), (7, 11)] + [(p, 'slurs') for p in (0, 4, 6)]
    KNOWN_WARNINGS = (r"m26: duration 6 != 9",  # the invisible 6/4
                      r"unmatched arc start")   # slurs from one staff to another: not handled


SCHLUSS = HERE / "Zum_schluss,_op.65_no.15_Brahms.pdf"


@unittest.skipUnless(SCHLUSS.exists() and SCHLUSS.with_suffix(".mxl").exists(), "test score not present")
class TestZumSchluss(Base, unittest.TestCase):
    """Capella (CPDL), the same piece as TestNeueLiebeslieder: music font in anonymous subset fonts (one
    per staff size), stems as filled rectangles, dots drawn at the right of their box, dynamics and
    fermatas as text, a hyphen typed at the end of a syllable, two rests for two voices."""
    PDF, REF = SCHLUSS, SCHLUSS.with_suffix(".mxl")
    TOTAL, TITLE, BACKEND = 208, "Neue Liebeslieder", "capella"
    MAX_ASSESSMENT = 3  # 2 dynamics outside the known names; a late-starting voice (no hidden rests modelled)
    # The reference keeps a syllable's hyphen as text ("Mu-", single) in the vocal measures listed
    # here; Capella ties a whole chord, so the reference ties notes that continue nowhere (Piano m1,
    # m9, m11, m15, m24, m25); its voice split of Piano II m24 differs; the last chord of Piano II is
    # two stemless voices; a slur of Piano I m22 ends at the same note, moved by an eighth rest the
    # reference has and the PDF doesn't print.
    KNOWN = [(0, m) for m in (2, 4, 5, 6, 8, 11, 16, 17, 18, 19, 20, 21)] \
        + [(1, m) for m in (3, 6, 7, 8, 11, 15, 16, 17, 18, 19, 20, 24)] \
        + [(2, m) for m in (7, 8, 15, 16, 17, 18, 19, 22)] + [(3, m) for m in (8, 16, 17, 18, 19, 20)] \
        + [(4, m) for m in (1, 9, 15)] + [(5, m) for m in (1, 9, 24)] + [(6, m) for m in (24, 26)] \
        + [(7, 11), (7, 25), (4, 'slurs')]
    KNOWN_WARNINGS = (r"m26: duration 6 != 9",  # as in the Sibelius engraving: a 6-beat last measure in 9/4
                      r"m22: duration 17/2 != 9",  # an eighth rest the source doesn't print
                      r"dynamic 's'",  # "sf" whose f isn't extractable text
                      r"slur end without a start")


SCHLUSS_MS = HERE / "Zum_Schluss-Wagner.pdf"


@unittest.skipUnless(SCHLUSS_MS.exists() and SCHLUSS_MS.with_suffix(".mxl").exists(), "test score not present")
class TestZumSchlussMuseScore(Base, unittest.TestCase):
    """MuseScore through macOS's PDF writer (CPDL, ed. Jes Wagner; the reference exported from its MuseScore
    source), the same piece as TestZumSchluss. MuseScore 2's MScore font; the pianos on small staves (0.7):
    stems, barlines, noteheads and the key signatures' place scale with each staff; both pianos labelled "Pno."
    where one of them is hidden."""
    PDF, REF = SCHLUSS_MS, SCHLUSS_MS.with_suffix(".mxl")
    TOTAL, TITLE, BACKEND = 208, "Neue Liebeslieder", "musescore"
    # Piano I m12-14: beams from one staff to the other (cross-staff). The source:
    # Alto m23 is a breve rest in a 9/4 measure (we write a measure rest); Piano I m20-21, hidden there, has no
    # rest in its lower staff; Piano II m14, m24 and m25, the same notes with the voices numbered otherwise (m24-25:
    # the eighths move from one voice to the other, the quarters sharing their heads in the other voice); Piano
    # II m26, the last chord printed as one chord of stemless notes, two voices in the source.
    KNOWN = [(1, 23), (5, 20), (5, 21)] \
        + [(6, m) for m in (14, 24, 25, 26)]
    KNOWN_WARNINGS = (r"m26: duration 6 != 9",)  # a 6-beat last measure in 9/4, as printed


TEDEUM = HERE / "Blacking_Te_Deum.pdf"


@unittest.skipUnless(TEDEUM.exists() and TEDEUM.with_suffix(".mxl").exists(), "test score not present")
class TestTeDeum(Base, unittest.TestCase):
    """Sibelius 2022 (CPDL): OpusStd fonts with Mac Roman text, an upbeat, additive time signatures,
    tuplet numbers and dynamics in the text font, divisi passages. Staff labels only in the first
    system while the number of staves changes (solo staves hidden): staves are matched to parts by clef,
    range and continuity, which fails for the solo parts (they can't be told from the tutti ones).
    Ceilings guard against regressions."""
    PDF, REF = TEDEUM, TEDEUM.with_suffix(".mxl")
    TOTAL, TITLE, BACKEND = 1365, "Te Deum", "sibelius"
    MAX_ASSESSMENT = 0
    MAX_DIFFERING = 591
    MAX_WARNINGS = 5
    FERMATA_ANY_PART = True


DOWLAND = HERE / "Dowland_lachrimae_antiquae_Flow_my_tears_a_5.pdf"


ZUM_SCHLUSS = HERE / "Zum_schluss,_op.65_no.15_Brahms.pdf"


class TestDetection(unittest.TestCase):
    @unittest.skipUnless(ZUM_SCHLUSS.exists(), "test score not present")
    def test_by_font_without_metadata(self):
        # a printer driver may replace the program's name (Capella is recognised by metadata only): the
        # music font's content still names the family, and with it the backend
        import pymupdf
        from ungrave import detect_why
        doc = pymupdf.open(str(ZUM_SCHLUSS))
        doc.set_metadata({})
        with tempfile.TemporaryDirectory() as d:
            path = pathlib.Path(d) / "stripped.pdf"
            doc.save(str(path))
            self.assertEqual(detect_why(str(path)), ("capella", "capella"))


class TestSizes(unittest.TestCase):
    def test_any_size_of_page(self):
        # a score reads the same on pages of another size, its warnings are marked at the same place (`vector.lay_out_score`)
        import pymupdf
        from ungrave import convert, proof
        from ungrave.extract import resize
        from same_score import differences
        for pdf in (HERE / "Victoria.pdf", HERE / "IMSLP19716-PMLP46230-O_Magnum_Mysterium.pdf"):
            with self.subTest(pdf.name), tempfile.TemporaryDirectory() as d:
                d = pathlib.Path(d)
                places = {}
                for size in (1, 0.4, 3):
                    resize(pymupdf.open(pdf), size).save(d / "in.pdf")
                    geo = convert(str(d / "in.pdf"), str(d / f"{size}.musicxml")).geometry
                    places[size] = [v / size for v in proof.locate("p1 s1: x", geo)[0][1]]
                    staff = re.search(r"<millimeters>(.*?)<", (d / f"{size}.musicxml").read_text(encoding="utf-8"))
                    places[size].append(float(staff.group(1)) / size)
                    self.assertEqual([x for x in differences(d / "1.musicxml", d / f"{size}.musicxml")
                                      if not x[2:].startswith("header: defaults")], [])
                for size in (0.4, 3):
                    for a, b in zip(places[1], places[size]):
                        self.assertAlmostEqual(a, b, delta=0.1)

    def test_distances_in_staff_spaces(self):
        # ... and without being brought to the usual size: the distances that decide are in staff spaces
        import pymupdf
        from unittest import mock
        from ungrave import convert, vector
        from ungrave.extract import resize
        from same_score import differences
        with mock.patch.object(vector, "NORMAL_SIZES", (0, float("inf"))):
            for name in ("Victoria", "1.DixitDominus-RV595", "Brahms-Neue_Liebeslieder-15"):
                with self.subTest(name), tempfile.TemporaryDirectory() as d:
                    d = pathlib.Path(d)
                    for size in (1, 0.8, 1.25):
                        resize(pymupdf.open(HERE / f"{name}.pdf"), size).save(d / "in.pdf")
                        convert(str(d / "in.pdf"), str(d / f"{size}.musicxml"))
                        self.assertEqual([x for x in differences(d / "1.musicxml", d / f"{size}.musicxml")
                                          if not x[2:].startswith("header: defaults")], [])


class TestUnreadable(unittest.TestCase):
    """Scores whose music can't be read end in UnsupportedPDF or warnings, not a crash."""

    @unittest.skipUnless(DOWLAND.exists(), "test score not present")
    def test_reencoded_music_font(self):
        # Capella (2004) through the Windows PostScript driver and Ghostscript: the music font's characters are
        # renumbered in order of use, so no code is recognised; its glyphs' shapes are (`fonts.shapes`, the packaged
        # signatures), all 18. The last measure before the repeat is half a measure, as printed.
        import music21
        from ungrave import SHAPES_SOURCE, convert
        with tempfile.TemporaryDirectory() as d:
            out = pathlib.Path(d) / "out.musicxml"
            warnings = convert(str(DOWLAND), str(out))
            s = music21.converter.parse(str(out))
        self.assertTrue(warnings[0].startswith(f"{SHAPES_SOURCE} as capella3regular"))
        self.assertEqual([len(p.getElementsByClass('Measure')) for p in s.parts], [25] * 5)
        self.assertEqual(len(s.recurse().notes), 470)
        self.assertFalse([w for w in warnings if "unknown glyph" in w])
        # (Tenor and Quintus: the 8 under their clefs; the cut C is drawn over a covered 4/2)
        self.assertEqual([p.recurse().getElementsByClass('Clef')[0].octaveChange for p in s.parts], [0, 0, -1, -1, 0])
        times = [t for p in s.parts for t in p.recurse().getElementsByClass('TimeSignature')]
        self.assertEqual({(t.ratioString, t.symbol) for t in times}, {('4/2', 'cut')})
        durations = [w for w in warnings if 'duration' in w]
        self.assertEqual(durations, ["p2 s3 all parts m24: duration 4 != 8"])
        self.assertFalse(s.recurse().getElementsByClass('Fermata'))  # (a breve is not a fermata)

    def test_unmetered_empty_measure(self):
        # a measure without time signature that is empty in every part (nothing was read in it)
        from ungrave import common
        from ungrave.model import Measure
        parts = [[Measure()], [Measure()]]
        common.fill_unmetered(parts)
        self.assertEqual([ms[0].meter for ms in parts], [(32, 32)] * 2)


# one test class per private reference pair, and per pair made by tests/generated/generate.py (a program's PDF and its
# own MusicXML export); an optional X.json beside it sets the class attributes (BACKEND, KNOWN as [part, measure]
# pairs, KNOWN_WARNINGS, ...), each with its reason in "why"
for _pdf in sorted(PRIVATE.glob("*.pdf")) + sorted((HERE / "generated" / "out").glob("*.pdf")):
    _ref = _pdf.with_suffix(".mxl")
    if _ref.exists():
        _kind = "Private" if _pdf.parent == PRIVATE else "Generated"
        _name = f"Test{_kind}_" + re.sub(r"\W", "_", _pdf.stem)
        _attrs = dict(PDF=_pdf, REF=_ref)
        if _pdf.with_suffix(".json").exists():
            _cfg = json.loads(_pdf.with_suffix(".json").read_text(encoding="utf-8"))
            _cfg.pop("why", None)
            if "KNOWN" in _cfg:
                _cfg["KNOWN"] = [tuple(k) for k in _cfg["KNOWN"]]
            _attrs.update(_cfg)
        globals()[_name] = type(_name, (Base, unittest.TestCase), _attrs)


@unittest.skipUnless((HERE / "generated" / "out" / "gaps-lilypond2.12.3.pdf").exists(),
                     "made by tests/generated/generate.py")
class TestGeneratedLilyPond(unittest.TestCase):
    """The gap score engraved by LilyPond 2.12 (tests/generated/gaps.ly; LilyPond exports no MusicXML): no warning,
    and what it prints: old accidental names, cross heads, the classical quarter rest, the percussion clef, dynamics
    as letters of feta-alphabet20."""

    @classmethod
    def setUpClass(cls):
        from ungrave import convert
        cls.tmp = tempfile.TemporaryDirectory()
        out = pathlib.Path(cls.tmp.name) / "out.musicxml"
        cls.warnings = convert(str(HERE / "generated" / "out" / "gaps-lilypond2.12.3.pdf"), str(out))
        cls.xml = out.read_text(encoding="utf-8")

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_no_warnings(self):
        self.assertEqual([w for w in self.warnings if not w.startswith("header:")], [])

    def test_printed(self):
        count = lambda pat: len(re.findall(pat, self.xml))
        self.assertEqual([count(p) for p in (r"<accidental>double-sharp<", r"<accidental>flat-flat<",
                                             r"<notehead[^>]*>x<", r"<sign>percussion<", r"<staccatissimo",
                                             r'<fermata type="upright"', r"<fff ?/>", r"<ppp ?/>", r"<rest")],
                         [1, 1, 3, 1, 1, 1, 1, 1, 2])
        # the voice's 5 measures and the percussion staff's: 4/4 each, read without a duration warning above
        self.assertEqual(count(r"<measure "), 10)


if __name__ == "__main__":
    unittest.main()
