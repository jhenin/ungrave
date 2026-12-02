"""The glyph data files and the development tool that fills them (`ungrave.glyphs`).

Besides the scores in this directory, every PDF in `tests/private/` with a `X.json` holding
`"DIAGNOSIS": {"step": ..., "family": ...}` is diagnosed and checked (such a PDF needs no reference: some are
there because they can't be converted).
"""
import json
import pathlib
import re
import tempfile
import unittest

HERE = pathlib.Path(__file__).parent
PRIVATE = HERE / "private"
SCHUTZ = HERE / "Schütz die mit Tränen.pdf"
DOWLAND = HERE / "Dowland_lachrimae_antiquae_Flow_my_tears_a_5.pdf"
MAGNUM = HERE / "IMSLP19716-PMLP46230-O_Magnum_Mysterium.pdf"
# each readable test score's music font family, found by `diagnose` without metadata
FAMILIES = {"Schütz die mit Tränen.pdf": "smufl", "Victoria.pdf": "maestro", "1.DixitDominus-RV595.pdf": "maestro",
            "Brahms-Neue_Liebeslieder-15.pdf": "opus", "Zum_schluss,_op.65_no.15_Brahms.pdf": "capella",
            "IMSLP19716-PMLP46230-O_Magnum_Mysterium.pdf": "emmentaler",
            "CS-015_Panis_ecce_panis_ewus_etc-v1.pdf": "opus"}


class TestTables(unittest.TestCase):
    def test_keys(self):
        from ungrave.fonts import tables
        self.assertEqual(tables.char("U+E0A4"), "")
        self.assertEqual(tables.key(""), "U+E0A4")
        self.assertEqual(tables.key("œ"), "œ")
        self.assertEqual(tables.key(" "), "U+0020")

    def test_families_load(self):
        from fractions import Fraction as F
        from ungrave.fonts import opus, smufl, tables
        self.assertEqual(smufl.FONT.NOTEHEADS[""], "black")
        self.assertEqual(smufl.FONT.RESTS[""], F(1, 2))
        self.assertEqual(smufl.FONT.TIME_SYMBOLS[""], (4, 4, "common"))
        # metronome notes: metNoteDoubleWholeSquare, metNoteWhole, metNoteHalfDown
        self.assertEqual([smufl.FONT.MET_NOTES[c] for c in ""], ["breve", "whole", "half"])
        # opus extends maestro: Maestro's entries and its own
        self.assertEqual(opus.FONT.ACCID["b"], -1)
        self.assertEqual(opus.FONT.ACCID["∫"], -2)
        self.assertEqual(tables.role_of(smufl.FONT, ""), ("single", "dot"))

    def test_todo_entries(self):
        # completed [todo] entries are read like their section's, the others not; a one-character single is replaced
        from ungrave.fonts import tables
        with tempfile.TemporaryDirectory() as d:
            old = tables.DATA
            try:
                tables.DATA = pathlib.Path(d)
                (tables.DATA / "base.toml").write_text('[notehead]\n"a" = "black"\n[single]\ndot = "."\n')
                (tables.DATA / "x.toml").write_text(
                    'extends = "base"\n[todo]\n'
                    '"U+E0A3" = { role = "notehead", value = "half", ok = true, why = "" }\n'
                    '"b" = { role = "rest", value = "1/2", ok = false, why = "" }\n'
                    '"c" = { role = "single", value = "dot", ok = true, why = "" }\n'
                    '"d" = { role = "ignored", value = "", ok = true, why = "" }\n')
                tables.raw.cache_clear()
                t = tables.load("x")
            finally:
                tables.DATA = old
                tables.raw.cache_clear()
        self.assertEqual(t["NOTEHEADS"], {"a": "black", "": "half"})
        self.assertNotIn("RESTS", t)
        self.assertEqual(t["DOT"], "c")
        self.assertEqual(t["IGNORED"], {"d"})


@unittest.skipUnless(SCHUTZ.exists(), "test score not present")
class TestSurvey(unittest.TestCase):
    def test_nothing_unknown(self):
        from ungrave import glyphs
        self.assertEqual(glyphs.survey(str(SCHUTZ), [1]).unknown(), [])

    def test_missing_entry(self):
        # a glyph left out of the tables: reported, its SMuFL name gives the guess, the snippet says where
        from ungrave import glyphs, musescore, vector
        heads = dict(musescore.PROFILE.NOTEHEADS)
        del heads[""]
        fnt = vector.profile(musescore.PROFILE, NOTEHEADS=heads)
        sv = glyphs.survey(str(SCHUTZ), [1], fnt=fnt)
        sv.file = "src/ungrave/fonts/data/smufl.toml"
        unknown = sv.unknown()
        self.assertEqual([c.decoded for c in unknown], [""])
        self.assertEqual(unknown[0].guess[:2], ("notehead", "black"))
        self.assertIn("[notehead]", glyphs.snippet(sv))
        self.assertIn('"U+E0A4" = "black"', glyphs.snippet(sv))
        with tempfile.TemporaryDirectory() as d:
            path = pathlib.Path(d) / "t.toml"
            self.assertEqual(glyphs.write_todo(unknown, path)[0], 1)
            self.assertEqual(glyphs.write_todo(unknown, path)[0], 0)  # not written twice
            self.assertIn('"U+E0A4" = { role = "notehead", value = "black", ok = false', path.read_text())
            sheet = pathlib.Path(d) / "s.pdf"
            glyphs.context_sheet(sv, str(sheet), unknown)
            self.assertTrue(sheet.stat().st_size > 1000)


@unittest.skipUnless(DOWLAND.exists(), "test score not present")
class TestWizard(unittest.TestCase):
    def test_answers(self):
        # Enter takes the guessed role, a menu number the value; b goes back and replaces; l leaves a pre-filled
        # entry; q stops. The answers are completed [todo] entries, read by `tables.load`.
        from ungrave import glyphs
        from ungrave.fonts import tables
        dg = glyphs.diagnose(str(DOWLAND))
        chars = dg.unread[:3]
        answers = iter(['', '1', 'r', '4', 'b', 'r', '3', 'l'])
        out = []
        with tempfile.TemporaryDirectory() as d:
            path = pathlib.Path(d) / "dowland.toml"
            res = glyphs.wizard(chars, path, ask=lambda _: next(answers), say=out.append)
            text = path.read_text()
            old = tables.DATA
            try:
                tables.DATA = pathlib.Path(d)
                tables.raw.cache_clear()
                t = tables.load("dowland")
            finally:
                tables.DATA = old
                tables.raw.cache_clear()
        self.assertEqual((res["done"], res["later"]), (2, 1))
        self.assertEqual(t["NOTEHEADS"], {chars[0].decoded: "black"})
        self.assertEqual(t["RESTS"], {chars[1].decoded: 2})  # (4 = quarter, then back: 3 = half)
        self.assertEqual(text.count(tables.key(chars[1].decoded) + '"'), 1)
        self.assertIn("ok = false", text)


class TestHints(unittest.TestCase):
    def test_unknown_glyphs(self):
        from ungrave.cli import hint_warnings
        self.assertIsNone(hint_warnings("a.pdf", ["header: {}"]))
        h = hint_warnings("a b.pdf", ["p1 s1 SOP: unknown glyph U+E566 x2 ignored", "p2 s1: unknown glyph U+E566 x1 ignored"])
        self.assertIn("1 kind(s)", h)
        self.assertIn("ungrave-glyphs 'a b.pdf' --wizard", h)

    @unittest.skipUnless(DOWLAND.exists(), "test score not present")
    def test_unsupported(self):
        from ungrave.cli import hint_unsupported
        h = hint_unsupported(str(DOWLAND))
        self.assertTrue(h.startswith("diagnosis: reencoded"))
        self.assertIn("--wizard", h)


class TestDiagnose(unittest.TestCase):
    def test_families(self):
        from ungrave import glyphs
        for name, fam in FAMILIES.items():
            if (HERE / name).exists():
                with self.subTest(name):
                    d = glyphs.diagnose(str(HERE / name))
                    self.assertEqual((d.step, d.family), ("family", fam))

    @unittest.skipUnless(DOWLAND.exists(), "test score not present")
    def test_reencoded(self):
        from ungrave import glyphs
        d = glyphs.diagnose(str(DOWLAND))
        self.assertEqual(d.step, "reencoded")
        self.assertIn('= "black"', d.skeleton)

    @unittest.skipUnless(MAGNUM.exists(), "test score not present")
    def test_names(self):
        # LilyPond's Emmentaler names its glyphs: they are read as SMuFL names
        import pymupdf
        from ungrave.fonts import names
        n = names.glyph_names(pymupdf.open(str(MAGNUM)))["Emmentaler-16"]
        self.assertEqual(names.smufl_name(names.to_smufl(n[3]))[0], "noteheadHalf")


# private PDFs with an expected diagnosis
for _pdf in sorted(PRIVATE.glob("*.pdf")):
    _cfg = _pdf.with_suffix(".json")
    if _cfg.exists() and "DIAGNOSIS" in json.loads(_cfg.read_text(encoding="utf-8")):
        _exp = json.loads(_cfg.read_text(encoding="utf-8"))["DIAGNOSIS"]

        def _test(self, pdf=_pdf, exp=_exp):
            from ungrave import glyphs
            d = glyphs.diagnose(str(pdf))
            self.assertEqual((d.step, d.family), (exp["step"], exp.get("family")))
        setattr(TestDiagnose, "test_private_" + re.sub(r"\W", "_", _pdf.stem), _test)


if __name__ == "__main__":
    unittest.main()
