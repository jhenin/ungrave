"""The glyph data files and the development tool that fills them (`ungrave.glyphs`).

Besides the scores in this directory, every PDF in `tests/private/` with a `X.json` holding
`"DIAGNOSIS": {"step": ..., "family": ...}` is diagnosed and checked (such a PDF needs no reference: some are
there because they can't be converted).
"""
import os

# (the user's own glyph data, read over the package's, must not change the results)
os.environ['UNGRAVE_DATA'] = ''
import json
import pathlib
import re
import tempfile
import unittest

from ungrave.model import Glyph, Measure, Rest, Staff, StaffRead, SystemRead, Text

HERE = pathlib.Path(__file__).parent
PRIVATE = HERE / "private"
SCHUTZ = HERE / "Schütz die mit Tränen.pdf"
DOWLAND = HERE / "Dowland_lachrimae_antiquae_Flow_my_tears_a_5.pdf"
MAGNUM = HERE / "IMSLP19716-PMLP46230-O_Magnum_Mysterium.pdf"
DIXIT = HERE / "1.DixitDominus-RV595.pdf"
ZUM_SCHLUSS = HERE / "Zum_schluss,_op.65_no.15_Brahms.pdf"
VICTORIA = HERE / "Victoria.pdf"
BERCEAUX = HERE / "IMSLP121417-PMLP54698-Les_Berceaux.pdf"


def private_rule(rule):
    """The private score checking a reading rule (`private/rules.json`: rule -> PDF name; private scores are not
    named in versioned files), or None."""
    try:
        pdf = PRIVATE / json.loads((PRIVATE / "rules.json").read_text(encoding="utf-8"))[rule]
    except (OSError, ValueError, KeyError):
        return None
    return pdf if pdf.exists() else None


# each readable test score's music font family, found by `diagnose` without metadata
FAMILIES = {"Schütz die mit Tränen.pdf": "smufl", "Victoria.pdf": "maestro", "1.DixitDominus-RV595.pdf": "maestro",
            "Brahms-Neue_Liebeslieder-15.pdf": "opus", "Zum_schluss,_op.65_no.15_Brahms.pdf": "capella",
            "IMSLP19716-PMLP46230-O_Magnum_Mysterium.pdf": "emmentaler",
            "CS-015_Panis_ecce_panis_ewus_etc-v1.pdf": "opus"}


def one_note(clef='treble', name='P', steps=(2,), figures=()):
    """The `Score` of one 2/4 measure per staff position of `steps`, a half note on each, `figures` under the first."""
    from fractions import Fraction as F
    from ungrave.model import Note
    from ungrave.score import make_score
    ms = []
    for st in steps:
        n = Note(Glyph('', 10, 0, 1, '', (10, 0, 12, 2)), 'half', st)
        n.dur, n.clef = F(2), clef
        ms.append(Measure(events=[('c', 10, [n])], meter=(2, 4), time=None, key=0, clef=clef, xa=0, xb=50))
    ms[0].events[0][2][0].figures = list(figures)
    return make_score([ms], '', print, [name], [None])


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
        self.assertEqual(tables.role_of(smufl.FONT, ""), ("symbol", "dot"))

    def test_todo_entries(self):
        # completed [todo] entries are read like their section's, the others not; a one-character single is replaced
        from ungrave.fonts import tables
        with tempfile.TemporaryDirectory() as d:
            old = tables.DATA
            try:
                tables.DATA = pathlib.Path(d)
                (tables.DATA / "base.toml").write_text('[notehead]\n"a" = "black"\n[symbol]\n"." = "dot"\n')
                (tables.DATA / "x.toml").write_text(
                    'extends = "base"\n[todo]\n'
                    '"U+E0A3" = { role = "notehead", value = "half", ok = true, why = "" }\n'
                    '"b" = { role = "rest", value = "1/2", ok = false, why = "" }\n'
                    '"c" = { role = "symbol", value = "dot", ok = true, why = "" }\n'
                    '"d" = { role = "blank", value = "", ok = true, why = "" }\n')
                tables.clear()
                t = tables.load("x")
            finally:
                tables.DATA = old
                tables.clear()
        self.assertEqual(t["NOTEHEADS"], {"a": "black", "": "half"})
        self.assertNotIn("RESTS", t)
        self.assertEqual(t["DOT"], "c")
        self.assertEqual(t["IGNORED"], {"d"})

    def test_smufl_shapes(self):
        # other notehead shapes are read by their value; repeat barline dots are their own symbol
        from ungrave.fonts import smufl
        self.assertEqual(smufl.FONT.NOTEHEADS["\ue0d9"], "half")  # noteheadDiamondHalf
        self.assertEqual(smufl.FONT.NOTEHEADS["\ue0a9"], "black")  # noteheadXBlack
        self.assertIn("\ue044", smufl.FONT.REPEAT_DOTS)  # repeatDot

    def test_symbols(self):
        # [symbol] "glyph" = which symbol: a one-glyph symbol in a family replaces its parent's, others add to it;
        # two glyphs for a one-glyph symbol in one file are an error
        from ungrave.fonts import tables
        with tempfile.TemporaryDirectory() as d:
            old = tables.DATA
            try:
                tables.DATA = pathlib.Path(d)
                (tables.DATA / "base.toml").write_text('[symbol]\n"." = "dot"\n"{" = "brace"\n')
                (tables.DATA / "x.toml").write_text('extends = "base"\n[symbol]\n"z" = "dot"\n"[" = "brace"\n')
                (tables.DATA / "bad.toml").write_text('[symbol]\n"." = "dot"\n"z" = "dot"\n')
                tables.clear()
                t = tables.load("x")
                with self.assertRaises(ValueError):
                    tables.load("bad")
            finally:
                tables.DATA = old
                tables.clear()
        self.assertEqual((t["DOT"], set(t["BRACE_GLYPHS"])), ("z", {"{", "["}))

    def test_unset(self):
        # [unset] chars: the parent's characters a family doesn't read leave every section of the parent's; a
        # character the family defines itself keeps its parent's meanings otherwise (opus: "w" a whole head and a
        # metronome note); engraver.toml: Maestro's tuplet digits at 0xA2-0xBC are brackets in Engraver
        from ungrave.fonts import tables
        with tempfile.TemporaryDirectory() as d:
            old = tables.DATA
            try:
                tables.DATA = pathlib.Path(d)
                (tables.DATA / "base.toml").write_text('[notehead]\n"a" = "black"\n"b" = "half"\n[rest]\n"a" = 1\n'
                                                       '[blank]\nchars = ["a", "c"]\n')
                (tables.DATA / "x.toml").write_text('extends = "base"\n[unset]\nchars = ["a"]\n[flag]\n"b" = 1\n')
                tables.clear()
                t = tables.load("x")
            finally:
                tables.DATA = old
                tables.clear()
        self.assertEqual((t["NOTEHEADS"], t["RESTS"], t["IGNORED"], t["FLAGS"]),
                         ({"b": "half"}, {}, {"c"}, {"b": 1}))
        eng, mae = tables.load("engraver"), tables.load("maestro")
        self.assertIn("£", mae["TUPLET_DIGITS"])
        self.assertNotIn("£", eng["TUPLET_DIGITS"])
        # (Engraver draws a parenthesised head at 0xB4 and a head with a piece of tie at 0x84, not Maestro's
        # whole diamond and cross, and nothing at 0xC6, Maestro's hollow inverted triangle: seen in the fonts,
        # scripts/check_legacy.py)
        self.assertEqual(set(mae["NOTEHEADS"]) - set(eng["NOTEHEADS"]), {"¥", "Ñ", "∆"})
        self.assertIn("w", tables.load("opus")["NOTEHEADS"])


class DataDir:
    """A copy of the data files in a temporary directory, as `tables.DATA` (with `files`: name -> text added)."""
    def __init__(self, **files):
        self.files = files

    def __enter__(self):
        import shutil
        from ungrave.fonts import tables
        self.tmp = tempfile.TemporaryDirectory()
        self.old = tables.DATA
        d = pathlib.Path(self.tmp.name) / "data"
        shutil.copytree(self.old, d)
        for name, text in self.files.items():
            (d / f"{name}.toml").write_text(text, encoding="utf-8")
        tables.DATA = d
        tables.clear()
        return d

    def __exit__(self, *exc):
        from ungrave.fonts import tables
        tables.DATA = self.old
        tables.clear()
        self.tmp.cleanup()


class UserDir:
    """A temporary user data folder, as `tables.USER`."""
    def __enter__(self):
        from ungrave.fonts import tables
        self.tmp = tempfile.TemporaryDirectory()
        self.old = tables.USER
        tables.USER = pathlib.Path(self.tmp.name)
        tables.clear()
        return tables.USER

    def __exit__(self, *exc):
        from ungrave.fonts import tables
        tables.USER = self.old
        tables.clear()
        self.tmp.cleanup()


class TestUserData(unittest.TestCase):
    """The user's glyph data, merged over the package's (`tables.overlay`)."""

    def test_overlay(self):
        from ungrave.fonts import tables
        base = {"extends": "p", "notehead": {"a": "black", "b": "half"}, "rest": {"c": 1},
                "symbol": {".": "dot", "{": "brace"}, "blank": {"chars": ["x", "y"]}, "names": {"n1": "U+E050"}}
        user = {"rest": {"b": 2}, "symbol": {"z": "dot"}, "blank": {"chars": ["a"]}, "names": {"n2": "U+E062"}}
        got = tables.overlay(base, user)
        # a character the user defines leaves the package's other sections; one-glyph symbols are replaced
        self.assertEqual(got["notehead"], {})
        self.assertEqual(got["rest"], {"c": 1, "b": 2})
        self.assertEqual(got["symbol"], {"{": "brace", "z": "dot"})
        self.assertEqual(got["blank"], {"chars": ["x", "y", "a"]})
        self.assertEqual(got["names"], {"n1": "U+E050", "n2": "U+E062"})
        self.assertEqual(got["extends"], "p")

    def test_family_read_with_user_data(self):
        from ungrave.fonts import tables
        with DataDir(base='[font]\nnames = ["B"]\n[notehead]\n"a" = "black"\n[rest]\n"r" = 1\n'), UserDir() as u:
            (u / "base.toml").write_text('[rest]\n"a" = 2\n', encoding="utf-8")
            (u / "mine.toml").write_text('extends = "base"\n[font]\nnames = ["M"]\n', encoding="utf-8")
            t = tables.load("base")
            self.assertEqual((t["NOTEHEADS"], t["RESTS"]), ({}, {"r": 1, "a": 2}))
            self.assertIn("mine", tables.data_families())
            self.assertEqual(tables.load("mine")["RESTS"], {"r": 1, "a": 2})
            self.assertTrue(tables.exists("mine") and not tables.path("mine").exists())

    def test_tidy(self):
        # what the packaged data now holds alike leaves the user's files (comments kept); an override stays, and so
        # does an entry whose character has a second packaged meaning (the user's entry takes it away); once per
        # change of the packaged data
        from ungrave.fonts import shapes, tables, userdata
        base = '[notehead]\n"a" = "black"\n"b" = "half"\n[rest]\n"r" = 1\n[articulation]\n"b" = "accent"\n'
        with DataDir(base=base) as d, UserDir() as u, tempfile.TemporaryDirectory() as pk:
            old = shapes.PACKAGED
            shapes.PACKAGED = pathlib.Path(pk)
            try:
                (u / "base.toml").write_text('# my answers\n\n[notehead]  # heads\n"a" = "black"  # same\n'
                                             '"b" = "half"  # also an articulation there\n\n[rest]\n"r" = 2\n',
                                             encoding="utf-8")
                sig = [0.0, -0.1, 0.3, 0.1, "0" * 64]
                shapes.write(pathlib.Path(pk) / "base.shapes.json", {"a": [sig]})
                shapes.write(u / "base.shapes.json", {"a": [sig]})
                done = userdata.tidy_if_changed()
                self.assertEqual(done, ['base.toml [notehead] "a"', 'base.shapes.json: 1 shape'])
                text = (u / "base.toml").read_text(encoding="utf-8")
                self.assertEqual(text, '# my answers\n\n[notehead]  # heads\n'
                                       '"b" = "half"  # also an articulation there\n\n[rest]\n"r" = 2\n')
                self.assertFalse((u / "base.shapes.json").exists())
                self.assertEqual(userdata.tidy_if_changed(), [])  # (packaged data unchanged: nothing to do)
                # the packaged data changes: the next run tidies again; a file left without entries goes
                (d / "base.toml").write_text(base.replace('"r" = 1', '"r" = 2'), encoding="utf-8")
                (u / "base.toml").write_text('[rest]\n"r" = 2\n', encoding="utf-8")
                tables.clear()
                self.assertEqual(userdata.tidy_if_changed(), ['base.toml [rest] "r"'])
                self.assertFalse((u / "base.toml").exists())
            finally:
                shapes.PACKAGED = old
                tables.clear()

    @unittest.skipUnless(SCHUTZ.exists(), "test score not present")
    def test_session(self):
        # answers go to the user's file, read over the package's at the next survey; the package is untouched
        from ungrave import glyphs
        from ungrave.fonts import tables
        with DataDir() as d, UserDir() as u:
            before = (d / "smufl.toml").read_text(encoding="utf-8")
            s = glyphs.prepare(str(SCHUTZ), [1], user=True)
            self.assertEqual((s.path, s.todo()), (u / "smufl.toml", []))
            c = s.sv.fonts[next(f for f in s.sv.fonts if s.sv.fonts[f].usage == "music")].chars["\ue0a4"]
            s.record(c, "notehead", "half")
            self.assertEqual(tables.load("smufl")["NOTEHEADS"]["\ue0a4"], "half")
            s.record(c, "rest", 1)  # (an answer changed: the earlier one goes)
            self.assertNotIn("\ue0a4", tables.load("smufl")["NOTEHEADS"])
            s.later(c)
            text = (u / "smufl.toml").read_text(encoding="utf-8")
            self.assertNotIn("[rest]\n\"U+E0A4\"", text)
            self.assertIn('"U+E0A4" = { role = "notehead", value = "black", ok = false', text)
            self.assertIn("merged over ungrave's", text)
            self.assertEqual((d / "smufl.toml").read_text(encoding="utf-8"), before)


class TestDataFamily(unittest.TestCase):
    """A font family defined by a data file alone ([font] section)."""

    def test_migrated(self):
        # smufl, maestro and capella are data families; the symbol encoding decodes U+F000 + byte as Mac Roman
        from ungrave.fonts import capella, generic, maestro, tables
        self.assertTrue({"smufl", "maestro", "capella"} <= set(tables.data_families()))
        self.assertEqual(maestro.decode(chr(0xF0CF)), "œ")
        self.assertEqual(capella.FONT.DOT_IN_BOX, (0.12, 0.035))
        self.assertEqual(generic.program("maestro"), "finale")
        self.assertEqual(generic.program("opus"), "sibelius")

    def test_settings_checked(self):
        from ungrave.fonts import generic
        with DataDir(x='[font]\nnames = ["X"]\ncolour = "red"\n'):
            with self.assertRaisesRegex(ValueError, "colour"):
                generic.family_font("x")
        with DataDir(x='[font]\nencoding = "ebcdic"\n'):
            with self.assertRaisesRegex(ValueError, "ebcdic"):
                generic.family_font("x")

    def test_inherits_settings_not_names(self):
        from ungrave.fonts import generic, tables
        with DataDir(x='extends = "capella"\n[font]\nnames = ["capella3Regular"]\n'):
            f = tables.font_section("x")
            self.assertEqual((f["names"], f["program"], f["music_fonts_by_heads"]), (("capella3Regular",), "capella", 3))
            self.assertEqual(generic.family_font("x").DOT_IN_BOX, (0.12, 0.035))
            self.assertNotIn("names", tables.font_section("capella"))

    @unittest.skipUnless(SCHUTZ.exists(), "test score not present")
    def test_generic_backend(self):
        # a family named by its font beats the one recognised by content (and the one it extends); read with the
        # habits its [font] names, the generic backend gives exactly the musescore backend's output
        import pymupdf
        import ungrave
        from ungrave import fonts
        norm = lambda t: re.sub(r'"P[0-9a-f]{32}"', '"P"', re.sub(r"encoding-date>[^<]*", "", t))
        with tempfile.TemporaryDirectory() as out:
            ref = pathlib.Path(out) / "ref.musicxml"
            ungrave.convert(str(SCHUTZ), str(ref), source="musescore")
            with DataDir(x='extends = "smufl"\n[font]\nnames = ["Leland"]\nprogram = "musescore"\n'):
                self.assertEqual(fonts.identify(pymupdf.open(str(SCHUTZ))), "x")
                self.assertEqual(ungrave.detect_why(str(SCHUTZ)), ("musescore", None))  # (metadata first)
                got = pathlib.Path(out) / "got.musicxml"
                ungrave.convert(str(SCHUTZ), str(got), source="generic")
            self.assertEqual(norm(got.read_text()), norm(ref.read_text()))

    def test_wizard_font(self):
        # the wizard's [font] step: guesses confirmed or changed from menus, written before the other sections
        from ungrave import glyphs
        from ungrave.fonts import generic, tables
        settings = {"names": ["Foo"], "encoding": "unicode", "program": "generic"}
        answers = iter(["2", "5"])
        got = glyphs.ask_font(settings, lambda _: next(answers), lambda _: None)
        self.assertEqual((got["encoding"], got["program"]), ("symbol", "capella"))
        with DataDir() as d:
            path = d / "foo.toml"
            path.write_text('# glyph tables for the font Foo (from secret.pdf): see fonts/tables.py\n\n[notehead]\n'
                            '"œ" = "black"\n', encoding="utf-8")
            self.assertTrue(glyphs.set_font(path, got, blank=[" "]))
            self.assertFalse(glyphs.set_font(path, got))  # (once)
            text = path.read_text(encoding="utf-8")
            self.assertNotIn("secret", text)
            self.assertLess(text.index("[font]"), text.index("[notehead]"))
            self.assertIn("foo", tables.data_families())
            fnt = generic.family_font("foo")
            self.assertEqual(fnt.decode(chr(0xF0CF)), "œ")
            self.assertEqual(fnt.IGNORED, {" "})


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


@unittest.skipUnless(DIXIT.exists(), "test score not present")
class TestInk(unittest.TestCase):
    """Glyph outlines from the embedded font programs: what a glyph draws, not its line-height text box."""

    @classmethod
    def setUpClass(cls):
        from ungrave import glyphs, vector
        try:
            import fontTools  # noqa: F401
        except ImportError:
            raise unittest.SkipTest("fontTools not installed")
        # (no tables: every character is guessed from where it is drawn and its shape)
        cls.sv = glyphs.survey(str(DIXIT), [1, 2, 3], fnt=vector.BASE)
        cls.chars = {c.raw: c for f in cls.sv.fonts.values() for c in f.chars.values() if f.name == "F1"}

    def test_shapes(self):
        head, flag = self.chars[chr(0xF0CF)], self.chars[chr(0xF06A)]
        w, h = head.ink_size()
        self.assertTrue(1.1 < w < 1.5 and 0.8 < h < 1.2, (w, h))
        self.assertGreater(flag.ink_size()[1], 2.5)  # (its text box is as tall as a line of the font)
        self.assertGreater(head.share("head-sized"), 0.9)
        self.assertGreater(flag.share("tall"), 0.9)

    def test_guesses(self):
        # flags and noteheads both sit at stem ends on the grid: their ink tells them apart
        self.assertEqual(self.chars[chr(0xF0CF)].guess[0], "notehead")
        self.assertEqual(self.chars[chr(0xF06A)].guess[0], "flag")
        self.assertEqual(self.chars[chr(0xF04A)].guess[0], "flag")

    def test_rest_values(self):
        # a flat rest hangs from its line (whole) or sits on one (half)
        self.assertEqual(self.chars[chr(0xF0B7)].guess[:2], ("rest", 4))
        self.assertGreater(self.chars[chr(0xF0EE)].share("sits"), 0.7)

    def test_doubts(self):
        # an entry the shapes contradict (whole rest recorded as a half one) is reported
        from fractions import Fraction as F
        from ungrave import glyphs, profile_for, vector
        fnt = profile_for(str(DIXIT))
        rests = dict(fnt.RESTS, **{"∑": F(2)})
        sv = glyphs.survey(str(DIXIT), [1, 2, 3], fnt=vector.profile(fnt, RESTS=rests))
        d = [(c.decoded, role, g[:2]) for c, role, g in glyphs.doubts(sv)]
        self.assertIn(("∑", ("rest", 2), ("rest", 4)), d)
        self.assertEqual(glyphs.doubts(glyphs.survey(str(DIXIT), [1, 2, 3])), [])

    def test_conventions(self):
        # the time symbol's origin vs its ink: agrees with the profile (nothing proposed), or measures a
        # wrong setting
        from ungrave import glyphs, profile_for, vector
        self.assertEqual(glyphs.conventions(glyphs.survey(str(DIXIT), [1])), [])
        sv = glyphs.survey(str(DIXIT), [1], fnt=vector.profile(profile_for(str(DIXIT)), TIME_SYMBOL_DY=1))
        self.assertEqual([c[:3] for c in glyphs.conventions(sv)], [("TIME_SYMBOL_DY", 0.0, 1)])
        with DataDir() as d:
            path = d / "foo.toml"
            path.write_text('[font]\nnames = ["Foo"]\n\n[notehead]\n"a" = "black"\n', encoding="utf-8")
            glyphs.set_font_setting(path, "TIME_SYMBOL_DY", 1.0)
            glyphs.set_font_setting(path, "TIME_SYMBOL_DY", 0.5)
            from ungrave.fonts import generic
            self.assertEqual(generic.family_font("foo").TIME_SYMBOL_DY, 0.5)
            self.assertEqual(path.read_text(encoding="utf-8").count("TIME_SYMBOL_DY"), 1)

    def test_several_roles(self):
        # Capella's '.' is a dot and a staccato: no doubt when the shape says either; digits of a text font
        # (years, measure numbers) don't measure time-digit conventions
        from ungrave import glyphs
        from ungrave.fonts import capella, tables
        self.assertEqual({r for r, _ in tables.roles_of(capella.FONT, ".")}, {"symbol", "articulation"})
        zum = HERE / "Zum_schluss,_op.65_no.15_Brahms.pdf"
        if zum.exists():
            sv = glyphs.survey(str(zum), [1, 2])
            self.assertEqual((glyphs.doubts(sv), glyphs.conventions(sv)), ([], []))

    @unittest.skipUnless(SCHUTZ.exists(), "test score not present")
    def test_hollow_heads(self):
        from ungrave import glyphs, vector
        sv = glyphs.survey(str(SCHUTZ), [1], fnt=vector.BASE)
        ch = sv.fonts["Leland"].chars
        self.assertEqual(ch["\ue0a3"].guess[:2], ("notehead", "half"))
        self.assertEqual(ch["\ue0a4"].guess[:2], ("notehead", "black"))

    def test_sheet_draws_glyphs(self):
        # the glyph is drawn over in red from its outline
        from ungrave import glyphs
        import pymupdf
        with tempfile.TemporaryDirectory() as d:
            out = pathlib.Path(d) / "s.pdf"
            glyphs.context_sheet(self.sv, str(out), [self.chars[chr(0xF06A)]])
            fills = [p for p in pymupdf.open(str(out))[0].get_drawings() if p.get("fill") and p["fill"][0] > 0.8
                     and p["fill"][1] < 0.1]
        self.assertGreaterEqual(len(fills), 1)
        self.assertTrue(any(it[0] == "c" for p in fills for it in p["items"]))


@unittest.skipUnless(DOWLAND.exists(), "test score not present")
class TestWizard(unittest.TestCase):
    def test_answers(self):
        # Enter takes the guessed role, a menu number the value; b goes back and replaces; l leaves a pre-filled
        # entry; q stops. The answers go to their sections, read by `tables.load`; [todo] keeps the one left.
        from ungrave import glyphs
        from ungrave.fonts import tables
        dg = glyphs.diagnose(str(DOWLAND))
        chars = dg.unread[:3]
        answers = iter(['', '1', 'r', '5', 'b', 'r', '4', 'l'])
        out = []
        with tempfile.TemporaryDirectory() as d:
            path = pathlib.Path(d) / "dowland.toml"
            res = glyphs.wizard(chars, path, ask=lambda _: next(answers), say=out.append)
            text = path.read_text()
            old = tables.DATA
            try:
                tables.DATA = pathlib.Path(d)
                tables.clear()
                t = tables.load("dowland")
            finally:
                tables.DATA = old
                tables.clear()
        self.assertEqual((res["done"], res["later"]), (2, 1))
        self.assertEqual(t["NOTEHEADS"], {chars[0].decoded: "black"})
        self.assertEqual(t["RESTS"], {chars[1].decoded: 2})  # (5 = quarter, then back: 4 = half)
        self.assertEqual(text.count(tables.key(chars[1].decoded) + '"'), 1)
        self.assertIn("ok = false", text)
        self.assertNotIn(", ok = true,", text)
        self.assertIn(f'[notehead]  # ', text)
        self.assertEqual(text.count("[rest]"), 1)

    def test_typed_value(self):
        # a value no menu item gives can be typed after '=', checked with the tables' parser
        from ungrave import glyphs
        out = []
        for role, answers, want in (('rest', ['=16'], 16), ('rest', ['=x', '=3/2'], '3/2'), ('rest', ['1'], 16),
                                    ('time_symbol', ['=3 2 cut'], (3, 2, 'cut')), ('clef', ['=foo', '=bass'], 'bass')):
            it = iter(answers)
            self.assertEqual(glyphs._ask_value(role, None, lambda _: next(it), out.append), want)
        self.assertTrue(any("not a value of rest" in o for o in out))

    def test_settle(self):
        # completed [todo] entries move to their sections (a role, [symbol], [blank]); [todo] and its legend
        # go once empty; the tables read the same
        from ungrave import glyphs
        from ungrave.fonts import tables
        text = ('[notehead]\n"a" = "black"\n\n[symbol]\n"." = "dot"\n\n'
                '# To complete: legend\n#   more legend\n[todo]\n'
                '"b" = { role = "notehead", value = "half", ok = true, why = "" }\n'
                '"c" = { role = "time_symbol", value = [2, 2, "cut"], ok = true, why = "" }\n'
                '"d" = { role = "symbol", value = "brace", ok = true, why = "" }\n'
                '"e" = { role = "blank", value = "", ok = true, why = "" }\n')
        with tempfile.TemporaryDirectory() as d:
            path = pathlib.Path(d) / "x.toml"
            path.write_text(text)
            old = tables.DATA
            try:
                tables.DATA = pathlib.Path(d)
                tables.clear()
                before = tables.load("x")
                self.assertEqual(glyphs.settle(path), 4)
                tables.clear()
                after = tables.load("x")
            finally:
                tables.DATA = old
                tables.clear()
            out = path.read_text()
        self.assertEqual(before, after)
        self.assertNotIn("[todo]", out)
        self.assertNotIn("legend", out)
        self.assertIn('[notehead]\n"a" = "black"\n"b" = "half"\n\n', out)
        self.assertIn('"c" = [2, 2, "cut"]', out)
        self.assertIn('chars = ["e"]', out)
        self.assertIn('"." = "dot"\n"d" = "brace"', out)


class TestVectorRules(unittest.TestCase):
    """General reading rules found with the wizard's scores."""

    @unittest.skipUnless((HERE / "1918wewillrememberthem.pdf").exists(), "test score not present")
    def test_metronome_glyph(self):
        # Capella's metronome note is a music-font glyph drawing "q=", set in the blanks of the text "Slowly (    60)"
        import ungrave
        with tempfile.TemporaryDirectory() as d:
            out = pathlib.Path(d) / "r.musicxml"
            warnings = ungrave.convert(str(HERE / "1918wewillrememberthem.pdf"), str(out))
            xml = out.read_text(encoding="utf-8")
        self.assertFalse([w for w in warnings if "unknown glyph" in w])
        self.assertIn("<beat-unit>quarter</beat-unit>", xml)
        self.assertIn("<per-minute>60</per-minute>", xml)
        self.assertIn('<words font-weight="bold">Slowly</words>', xml)

    @unittest.skipUnless(private_rule("broken_off_word"), "private score not present")
    def test_broken_off_word(self):
        # "ist ab-, ist abgefallen": a '-' followed by punctuation only is a word broken off, one syllable
        import ungrave
        with tempfile.TemporaryDirectory() as d:
            warnings = ungrave.convert(str(private_rule("broken_off_word")), f"{d}/r.musicxml")
            xml = pathlib.Path(f"{d}/r.musicxml").read_text(encoding="utf-8")
        self.assertFalse([w for w in warnings if "placed" in w or "syllables for" in w])
        self.assertIn("<text>ab-,</text>", xml)

    @unittest.skipUnless(private_rule("figured_bass"), "private score not present")
    def test_figured_bass(self):
        # figures under a continuo staff: small digits in a text font (not lyrics), the music font's accidentals
        # in their rows (not a note's), a slash drawn across a 6; written as <figured-bass>
        import ungrave
        with tempfile.TemporaryDirectory() as d:
            warnings = ungrave.convert(str(private_rule("figured_bass")), f"{d}/r.musicxml")
            xml = pathlib.Path(f"{d}/r.musicxml").read_text(encoding="utf-8")
        self.assertFalse([w for w in warnings if "not attached" in w or "lyric" in w])
        self.assertNotIn("<lyric", xml)
        self.assertFalse(re.findall(r"<words[^>]*>[0-9 ]+</words>", xml))
        figs = [re.sub(r"\s+", "", f) for f in re.findall(r"<figured-bass>.*?</figured-bass>", xml, re.S)]
        self.assertGreater(len(figs), 100)
        # m7: 7 over 3, then 6 over 4, then 4, then 3 (a quarter each, over two half notes)
        m7 = re.search(r'<measure[^>]*number="7">(.*?)</measure>', xml, re.S).group(1)
        self.assertEqual([re.findall(r"<figure-number>(\d+)</figure-number>", f)
                          for f in re.findall(r"<figured-bass>.*?</figured-bass>", m7, re.S)],
                         [["7", "3"], ["6", "4"], ["4"], ["3"]])
        self.assertIn("<figure><prefix>sharp</prefix></figure>", "".join(figs))
        self.assertEqual("".join(figs).count("<figure-number>6</figure-number><suffix>slash</suffix>"), 4)

    def test_figure_columns(self):
        # columns by x, figures from the top; an accidental before a digit is its prefix, after it its suffix, alone
        # a figure of its own; a digit with a slash drawn across it; tight digits on one row are separate columns
        from ungrave import vector
        size = 8
        items = [[10, 14, 100, 'digit', '6'], [10, 14, 109, 'digit', '4'],                        # 6 over 4
                 [30, 33, 100, 'acc', 'sharp'],                                                   # a sharp alone
                 [50, 53, 100, 'acc', 'flat'], [53.5, 57.5, 100, 'digit', '7'],                   # flat 7
                 [70, 74, 100, 'digit', '6', 'slash'], [70, 73, 109, 'acc', 'natural'],           # 6 slashed over natural
                 [90, 94, 100, 'digit', '3'], [94, 98, 100, 'digit', '4']]                        # "34" set tight
        cols = vector.figure_columns(items, size)
        self.assertEqual([figs for _, figs in cols],
                         [[(None, '6', None), (None, '4', None)], [('sharp', None, None)], [('flat', '7', None)],
                          [(None, '6', 'slash'), ('natural', None, None)], [(None, '3', None)], [(None, '4', None)]])

    def test_figure_times(self):
        # several columns over one note: each lasts until the next, on a grid of the note's halves, quarters...
        from fractions import Fraction as F
        from ungrave import musicxml, score as score_
        a, b, c = [(None, '7', None)], [(None, '6', None)], [(None, '5', None)]
        self.assertEqual(score_.figure_times([(0.0, a)], F(4)), [(None, a)])
        self.assertEqual(score_.figure_times([(0.0, a), (0.45, b)], F(2)), [(F(1), a), (F(1), b)])
        # (columns set close: each its own place, in order)
        self.assertEqual(score_.figure_times([(0.0, a), (0.1, b), (0.2, c)], F(4)),
                         [(F(1), a), (F(1), b), (F(2), c)])
        score = one_note(figures=[(0, [('sharp', '6', None), (None, '4', None)]), (0.5, [(None, '5', 'slash')])])
        out = re.sub(r"\s+", "", musicxml.score_xml(score, {}))
        self.assertIn("<figured-bass><figure><prefix>sharp</prefix><figure-number>6</figure-number></figure>"
                      "<figure><figure-number>4</figure-number></figure><duration>1</duration></figured-bass>"
                      "<figured-bass><figure><figure-number>5</figure-number><suffix>slash</suffix></figure>"
                      "<duration>1</duration></figured-bass><note>", out)

    @unittest.skipUnless(private_rule("one_glyph_notes"), "private score not present")
    def test_one_glyph_notes(self):
        # notes drawn as one glyph (head and stem, Capella's "£" ...) are read as a notehead with its stem
        import ungrave
        with tempfile.TemporaryDirectory() as d:
            warnings = ungrave.convert(str(private_rule("one_glyph_notes")), f"{d}/r.musicxml")
        self.assertFalse([w for w in warnings if not w.startswith(("header:", "source:"))])

    @unittest.skipUnless(private_rule("percussion"), "private score not present")
    def test_percussion(self):
        # one-line percussion staves (Finale, Maestro): x heads, percussion clef, staff names printed above the staves,
        # each staff its own part (a bracket's hooks reach past the line: not a brace), no key; written unpitched
        import ungrave
        with tempfile.TemporaryDirectory() as d:
            warnings = ungrave.convert(str(private_rule("percussion")), f"{d}/r.musicxml")
            xml = pathlib.Path(f"{d}/r.musicxml").read_text(encoding="utf-8")
        self.assertFalse([w for w in warnings if not w.startswith(("header:", "source:"))])
        self.assertEqual(re.findall(r"<part-name>([^<]*)", xml)[-3:], ["Shaker", "Djembe", "Bongos"])
        perc = re.findall(r"<part id=.*?</part>", xml, re.S)[-3:]
        for p_ in perc:
            self.assertIn("<staff-lines>1</staff-lines>", p_)
            self.assertNotIn("<pitch>", p_)
            self.assertEqual(set(re.findall(r"<fifths>(-?\d+)", p_)), {"0"})
        self.assertIn('<notehead>x</notehead>', perc[0])
        # x heads printed in the space above the line (E4 on a one-line staff), stems up as printed
        # the translation in italics under the lyrics: verse 2
        self.assertIn("march ing in the light of God,",
                      " ".join(re.findall(r'<lyric number="2">.*?<text>(.*?)</text>', xml, re.S)))
        self.assertEqual(set(re.findall(r"<display-step>(\w)</display-step>\s*<display-octave>(\d)", perc[0])), {("F", "4")})
        self.assertNotIn("<stem>down</stem>", perc[0])
        self.assertIn("<per-minute>100</per-minute>", xml)  # "(q = ca. 100)"
        # page margins from what is kept, not the printer's crop marks at the page edges or the purchase footer
        margins = {k: int(v) for k, v in re.findall(r"<(\w+)-margin>(\d+)<", xml)}
        self.assertGreater(min(margins['left'], margins['right']), 40)
        self.assertGreater(margins['bottom'], 100)
        # measure numbers below a system's last staff, at its start: neither figures nor texts
        self.assertNotIn("<figured-bass>", xml)
        self.assertFalse(re.findall(r"<(?:words|text)[^>]*>[^<]*\d", xml))

    @unittest.skipUnless(private_rule("piano_voices"), "private score not present")
    def test_piano_voices(self):
        # MuseScore piano voices: crossed voices sharing a stem line (overlapping heads), a half rest on its ledger line
        # over a whole note, a half note stem down over a whole note, a whole-note chord holding a second (one head
        # beside the others), a chord 5 sp above its staff with its ledger lines; arpeggio wiggles
        import ungrave
        with tempfile.TemporaryDirectory() as d:
            warnings = ungrave.convert(str(private_rule("piano_voices")), f"{d}/r.musicxml")
            xml = pathlib.Path(f"{d}/r.musicxml").read_text(encoding="utf-8")
        self.assertFalse([w for w in warnings if not w.startswith(("header:", "source:"))])
        self.assertEqual(xml.count("<arpeggiate"), 16)

    @unittest.skipUnless(private_rule("string_marks"), "private score not present")
    def test_string_marks(self):
        # bowings and harmonics (SMuFL); voices: two chords of different values at one x with their stems the same way,
        # two whole notes in unison side by side; a dot beside its head above the staff goes with the head's staff
        import ungrave
        with tempfile.TemporaryDirectory() as d:
            warnings = ungrave.convert(str(private_rule("string_marks")), f"{d}/r.musicxml")
            xml = pathlib.Path(f"{d}/r.musicxml").read_text(encoding="utf-8")
        self.assertIn("<up-bow", xml)
        self.assertIn("<harmonic", xml)
        # left: a rest shared by two voices (one printed, m85/87), sextuplets without their number (m1038-1041)
        self.assertLessEqual(len([w for w in warnings if "duration" in w]), 9)
        self.assertFalse([w for w in warnings if "U+E61" in w or "U+E4F5" in w])

    def test_one_line_staves(self):
        # a long line as long as a five-line staff of the page, crossed by its closing barline (a thick one: its
        # centre inside the staff's end), is a one-line staff; one without a barline at its end is not
        from ungrave import vector
        hl = [(0, 200, y, 0.5) for y in (0, 4, 8, 12, 16)] + [(0, 200, 50, 0.5), (0, 200, 80, 0.5), (0, 200, 110, 0.5)]
        vl = [(199, 46, 54, 0.5), (198.9, 76, 84, 2.2)]
        staves = vector.find_staves(hl, vl)
        self.assertEqual([(s.lines, round(s.center)) for s in staves], [(5, 8), (1, 50), (1, 80)])
        st = staves[1]
        self.assertEqual((st.bar0, st.bar1), (48, 52))
        self.assertEqual(len(vector.staff_barlines(st, [(100, 46, 54, 0.5), (150, 49, 51, 0.5)], 4)), 1)

    def test_notehead_values(self):
        # a [notehead] value is the kind, then the shape if another (MusicXML's names); SMuFL names give both
        from ungrave import glyphs
        from ungrave.fonts import tables
        self.assertEqual(tables.head_value("black"), ("black", None))
        self.assertEqual(tables.head_value("half inverted triangle"), ("half", "inverted triangle"))
        with self.assertRaises(ValueError):
            tables.head_value("black blob")
        out = tables.split_heads({'NOTEHEADS': {'a': 'black x', 'b': 'half'}})
        self.assertEqual((out['NOTEHEADS'], out['HEAD_SHAPES']), ({'a': 'black', 'b': 'half'}, {'a': 'x'}))
        smufl = tables.load('smufl')
        self.assertEqual((smufl['NOTEHEADS']['\ue0a9'], smufl['HEAD_SHAPES']['\ue0a9']), ('black', 'x'))
        self.assertEqual(glyphs.smufl_role('noteheadDiamondHalfWide'), ('notehead', 'half diamond'))
        self.assertEqual(glyphs.smufl_role('noteheadSlashHorizontalEnds'), ('notehead', 'black slash'))
        self.assertEqual(glyphs.smufl_role('noteheadMoonBlack'), ('notehead', 'black'))
        self.assertEqual(glyphs.smufl_role('unpitchedPercussionClef1'), ('clef', 'percussion'))
        self.assertEqual(glyphs._typed_value('notehead', 'whole  slash'), 'whole slash')
        self.assertIsNone(glyphs._typed_value('notehead', 'black blob'))
        self.assertEqual(glyphs._typed_value('articulation', 'accent staccato'), 'accent staccato')
        self.assertIsNone(glyphs._typed_value('articulation', 'accent blob'))

    def test_x_shaped(self):
        # two crossing diagonal strokes: an x notehead; a filled square or a diamond is not
        from ungrave import glyphs

        def stroke(a, b, w=0.08):
            (x0, y0), (x1, y1) = a, b
            dx, dy = y1 - y0, x0 - x1
            n = (dx * dx + dy * dy) ** 0.5
            dx, dy = dx / n * w, dy / n * w
            return [('m', (x0 + dx, y0 + dy)), ('l', (x1 + dx, y1 + dy)), ('l', (x1 - dx, y1 - dy)),
                    ('l', (x0 - dx, y0 - dy)), ('z',)]
        self.assertTrue(glyphs.x_shaped(stroke((0, 0), (1, 1)) + stroke((0, 1), (1, 0))))
        self.assertFalse(glyphs.x_shaped([('m', (0, 0)), ('l', (1, 0)), ('l', (1, 1)), ('l', (0, 1)), ('z',)]))
        self.assertFalse(glyphs.x_shaped([('m', (0.5, 0)), ('l', (1, 0.5)), ('l', (0.5, 1)), ('l', (0, 0.5)), ('z',)]))

    def test_page_margins(self):
        # margins from the kept extent when given (crossing marks and footers left out), else from the drawing
        import types
        import pymupdf
        from ungrave import common, vector
        doc = pymupdf.open()
        page = doc.new_page(width=200, height=300)
        page.draw_line((-10, 5), (5, 5))  # a crop mark crossing the page's edge
        page.draw_rect(pymupdf.Rect(30, 40, 170, 250))
        self.assertEqual(common.page_layout(page, 2)['margins'], (29.5, 39.5, 29.5, 49.5))
        self.assertEqual(common.page_layout(page, 2, (20, 30, 180, 200))['margins'], (20, 30, 20, 100))
        st = Staff(116, 20, 180, 4)
        g = types.SimpleNamespace(bbox=(10, 0, 18, 200), y=110)
        texts = [Text(kind='lyric', x0=25, x1=60, y=130, size=10, top=121, text='la'),
                 Text(kind='footer', x0=0, x1=200, y=290, size=8, text='Copyright'),
                 Text(kind='header', x0=90, x1=95, y=10, size=8, text='3')]
        self.assertEqual(vector.kept_extent([st], [g], texts, 4), (10, 100, 180, 130))

    def test_unpitched(self):
        # notes under a percussion clef are written unpitched, at their place on the staff, each place an instrument
        # named after the part and the place (MuseScore places a note without one by its default drum set, and
        # applies its own drum set to an instrument named like one of its own)
        from ungrave import musicxml
        out = musicxml.score_xml(one_note(clef='percussion', name='Bongos', steps=(1, -1)), {})
        flat = re.sub(r">\s+<", "><", out)
        self.assertIn('<unpitched><display-step>F</display-step><display-octave>4</display-octave></unpitched>'
                      '<duration>2</duration><instrument id="P1-I1" /><voice>1</voice><type>half</type>', flat)
        self.assertIn('<instrument id="P1-I2" />', out)
        self.assertNotIn('<pitch>', out)
        self.assertEqual(re.findall(r'<instrument-name>([^<]*)', out), ['Bongos F4', 'Bongos D4'])
        self.assertEqual(re.findall(r'<midi-unpitched>(\d+)', out), ['66', '63'])

    def test_note_shape(self):
        # a one-glyph note: the ink half a head beyond the origin on one side, a stem's length on the other; a flag
        # whose origin is at its end is not one
        import types
        from ungrave import glyphs
        st = types.SimpleNamespace(sp=4.0, top=84.0, yb=100.0, x0=0.0, dist=lambda y: max(0.0, 84.0 - y, y - 100.0))
        hints = lambda ink, contours=1: glyphs._hints(50, 92, ink, [st], [], ink=ink, contours=contours)
        self.assertIn('stem up', hints((50, 92 - 14, 54.8, 94)))
        self.assertIn('stem down', hints((50, 90, 54.8, 92 + 14)))
        self.assertIn('hollow', hints((50, 90, 54.8, 92 + 14), contours=2))
        self.assertFalse({'stem up', 'stem down'} & hints((50, 92 - 12, 54, 92)))  # (a flag hanging from its origin)
        self.assertEqual(glyphs._typed_value('note', 'half down'), ('half', 'down'))
        self.assertIsNone(glyphs._typed_value('note', 'half'))
        self.assertEqual(glyphs.smufl_role('noteQuarterUp')[:2], ('note', ('black', 'up')))

    @unittest.skipUnless(private_rule("italic_underlay"), "private score not present")
    def test_italic_underlay(self):
        # an editor's underlay in italics (whole lines, or words inside an upright line) is lyrics, not expressions
        # of the staff below; a syllable printed over another is dropped, the line kept; capella3's "U" is a breve
        import ungrave
        with tempfile.TemporaryDirectory() as d:
            warnings = ungrave.convert(str(private_rule("italic_underlay")), f"{d}/r.musicxml")
            xml = pathlib.Path(f"{d}/r.musicxml").read_text(encoding="utf-8")
        parts = re.split(r'(?=<part id=)', xml)[1:]
        self.assertTrue(all(p.count("<lyric") > 330 for p in parts[:-1]))
        self.assertEqual(parts[-1].count("<lyric"), 0)
        self.assertFalse([w for w in re.findall(r"<words[^>]*>([^<]*)</words>", parts[-1]) if w[0].isalpha()])
        self.assertEqual(len([w for w in warnings if "printed over" in w]), 2)
        self.assertFalse([w for w in warnings if "syllables for" in w or "placed" in w])
        self.assertIn("<type>breve</type>", parts[0])

    @unittest.skipUnless(private_rule("extension_flags"), "private score not present")
    def test_extension_flags(self):
        # Finale's 16ths: the 8th flag and an extension flag (Petrucci 0xF0/0xFB) on one stem add up
        import ungrave
        with tempfile.TemporaryDirectory() as d:
            warnings = ungrave.convert(str(private_rule("extension_flags")), f"{d}/r.musicxml")
        self.assertFalse([w for w in warnings if "unknown glyph" in w])
        self.assertFalse([w for w in warnings if "duration 17/4 != 4" in w])

    def test_beam_pieces(self):
        # a beam drawn as one polygon per pair of stems is one beam; a secondary beam stays apart
        import pymupdf
        from ungrave import common, vector

        def beam(x0, x1, y0, y1):
            return common.Beam(pymupdf.Rect(x0, y0, x1, y1), [(x0, y0), (x1, y0), (x1, y1), (x0, y1)])
        out = vector.merge_beam_pieces([beam(10, 20, 0, 2), beam(20, 30, 0, 2), beam(20, 30, 4, 6)])
        self.assertEqual(sorted((round(b.x0), round(b.x1), round(b.y0)) for b in out), [(10, 30, 0), (20, 30, 4)])
        # (a beam continuing at another height, or another slope, is not the same beam)
        self.assertEqual(len(vector.merge_beam_pieces([beam(10, 20, 0, 2), beam(20, 30, 3, 5)])), 2)

    def test_bar_contours(self):
        # a glyph whose ink is thin axis-aligned bars (Encore's staff segment: five of them) is read as lines
        from ungrave import vector

        def rect(x0, y0, x1, y1):
            return [('m', (x0, y0)), ('l', (x1, y0)), ('l', (x1, y1)), ('l', (x0, y1)), ('z',)]
        five = [op for k in range(5) for op in rect(0, 4 * k, 10, 4 * k + 0.4)]
        self.assertEqual(len(vector.bar_contours(five)), 5)
        self.assertEqual(vector.bar_contours(rect(2, 0, 2.5, 20)), [(2, 0, 2.5, 20)])  # a stem piece
        self.assertIsNone(vector.bar_contours(rect(0, 0, 3, 2)))  # (a square: not a line)
        # (a notehead: a curved contour)
        head = [('m', (0, 0)), ('c', (0, -2), (4, -2), (4, 0)), ('c', (4, 2), (0, 2), (0, 0)), ('z',)]
        self.assertIsNone(vector.bar_contours(head))
        self.assertIsNone(vector.bar_contours(rect(0, 0, 10, 0.4) + head))  # (a glyph drawing more than lines)

    def test_merge_collinear(self):
        # pieces of one line end to end (stacked stem glyphs, staff segments) are one line; another width or a gap
        # keeps them apart
        from ungrave import vector
        self.assertEqual(vector.merge_collinear([(10, 20, 5, 0.4), (0, 10.05, 5.01, 0.4), (19, 30, 5, 0.4)])[0][:2],
                         (0, 30))
        self.assertEqual(len(vector.merge_collinear([(0, 10, 5, 0.4), (10, 20, 5, 1.0)])), 2)
        self.assertEqual(len(vector.merge_collinear([(0, 10, 5, 0.4), (11, 20, 5, 0.4)])), 2)
        self.assertEqual(len(vector.merge_collinear([(0, 10, 5, 0.4), (0, 10, 6, 0.4)])), 2)

    def test_stroked_arcs(self):
        # an arc stroked in two halves meeting end to end, each stroked twice (Encore): one arc, its tips the outer ends
        import pymupdf
        from ungrave import vector

        def half(a, b, dy=0.0):
            (xa, ya), (xb, yb) = a, b
            p = [pymupdf.Point(xa, ya + dy), pymupdf.Point(xa + 3, ya - 4 + dy), pymupdf.Point(xb - 3, yb - 4 + dy),
                 pymupdf.Point(xb, yb + dy)]
            return {"type": 's', "items": [('c', *p)], "rect": pymupdf.Rect(xa, min(ya, yb) - 4 + dy, xb, max(ya, yb) + dy),
                    "dashes": "[] 0"}
        draws = [half((10, 50), (30, 46)), half((10, 50), (30, 46), 0.1), half((30, 46), (50, 50)),
                 half((30, 46), (50, 50), 0.1), half((80, 50), (100, 50))]
        arcs = sorted(vector.stroked_arcs(draws), key=lambda a: a.xa)
        self.assertEqual([(round(a.xa), round(a.xb)) for a in arcs], [(10, 50), (80, 100)])
        # (a dashed curve is not an arc)
        self.assertEqual(vector.stroked_arcs([dict(half((0, 0), (20, 0)), dashes="[2 2] 0")]), [])

    @unittest.skipUnless(private_rule("tremolo_glyph"), "private score not present")
    def test_tremolo_glyph(self):
        # a measured tremolo drawn as one glyph (Maestro '@': two strokes) across the stems of beamed eighths
        import ungrave
        from ungrave import glyphs
        self.assertEqual(glyphs.smufl_role("tremolo2"), ("tremolo", 2))
        with tempfile.TemporaryDirectory() as d:
            warnings = ungrave.convert(str(private_rule("tremolo_glyph")), f"{d}/r.musicxml")
            xml = pathlib.Path(f"{d}/r.musicxml").read_text(encoding="utf-8")
        self.assertFalse([w for w in warnings if not w.startswith("header:")])
        self.assertEqual(re.findall(r"<tremolo[^>]*>(\d)<", xml), ["2"] * 6)

    @unittest.skipUnless(private_rule("cue_notes"), "private score not present")
    def test_cue_notes(self):
        # an instrumental part's cue notes (small notes in a measure without normal-size ones: in its time), its
        # multi-measure rests (an H-bar with the count above, its end strokes no barlines), two dynamics side by
        # side ("f mf", 0.5 sp apart); a single part without a label has no name
        import ungrave
        with tempfile.TemporaryDirectory() as d:
            warnings = ungrave.convert(str(private_rule("cue_notes")), f"{d}/r.musicxml")
            xml = pathlib.Path(f"{d}/r.musicxml").read_text(encoding="utf-8")
        self.assertFalse([w for w in warnings if not w.startswith("header:")])
        self.assertEqual(xml.count("<cue />"), 41)
        self.assertEqual(re.findall(r"<multiple-rest[^>]*>(\d+)<", xml), ["12", "3", "9", "6", "2"])
        self.assertEqual(len(re.findall(r"<measure ", xml)), 160)  # (four parts of 40)
        self.assertIn("<part-name />", xml)

    def test_ossia_or_grace(self):
        # a small note whose head overlaps a normal one's sounds with it (an ossia); one clear of it is a grace note
        from ungrave.graph import LinkGraph
        from ungrave.model import Note
        from ungrave.staff import small_chords

        def chord(x, y, w, small):
            n = Note(Glyph('q', x, y, 16, '', (x, y - 8, x + w, y + 8)), 'black', 0)
            n.w, n.grace, n.stem = w, small, (x + w, y - 14, -1)
            return [n]
        for x, ossias, graces in ((97, 1, 0), (102, 1, 0), (95, 0, 1)):
            main, small = chord(100, 50, 5.5, False), chord(x, 42, 4.4, True)
            links = LinkGraph()
            self.assertEqual(small_chords([small, main], [200], 4, '', self.fail, links), [main])
            self.assertEqual((len(main[0].ossias), len(main[0].graces)), (ossias, graces), x)
            self.assertEqual((small[0].ossia, small[0].cue, small[0].grace), (bool(ossias), bool(ossias), bool(graces)))
            self.assertEqual([k.kind for k in links.links], ['ossia' if ossias else 'grace'])
        # (a grace note set tight, touching the note before its own)
        before, small, main = chord(89.8, 50, 5.5, False), chord(95, 42, 4.4, True), chord(101, 50, 5.5, False)
        self.assertEqual(small_chords([before, small, main], [200], 4, '', self.fail, LinkGraph()), [before, main])
        self.assertEqual((before[0].ossias, main[0].graces), ([], [small]))

    @unittest.skipUnless(BERCEAUX.exists(), "score not present")
    def test_ossia(self):
        # three small notes against the last three of the voice's m9: cue notes at their times, in a second voice
        import xml.etree.ElementTree as ET
        import ungrave
        with tempfile.TemporaryDirectory() as d:
            ungrave.convert(str(BERCEAUX), f"{d}/r.musicxml")
            root = ET.parse(f"{d}/r.musicxml").getroot()
        self.assertEqual(len(root.findall(".//cue")), 3)
        self.assertEqual(len(root.findall(".//grace")), 0)
        m = root.find("part").find("measure[@number='9']")
        voices = {}
        for n in m.findall("note"):
            voices.setdefault(n.findtext("voice"), []).append(
                (n.findtext("pitch/step"), n.findtext("type"), len(n.findall("dot")), n.findtext("stem")))
        self.assertEqual(voices["2"], [(None, "half", 1, None), ("G", "quarter", 1, "up"), ("F", "quarter", 0, "up"),
                                       ("E", "eighth", 0, "up")])
        self.assertEqual([v[0] for v in voices["1"]], list("GEFGDBC"))

    @unittest.skipUnless(BERCEAUX.exists(), "score not present")
    def test_berceaux(self):
        # Finale with the Engraver fonts: elisions drawn in the music font, a hyphen in the gap inside a text ("vais seaux,"),
        # the tempo's note in EngraverTextT; the right hand's notes printed on the left hand's staff without a beam (m20-21),
        # a flag whose stem touches the other hand's beam and ties starting after a dot, near another voice's note (m19)
        import xml.etree.ElementTree as ET
        import ungrave
        with tempfile.TemporaryDirectory() as d:
            warnings = ungrave.convert(str(BERCEAUX), f"{d}/r.musicxml")
            root = ET.parse(f"{d}/r.musicxml").getroot()
        self.assertFalse([w for w in warnings if not w.startswith(("header:", "source:"))])
        voice, piano = root.findall("part")

        def measure(part, n):
            return part.find(f"measure[@number='{n}']")
        self.assertEqual([(ly.findtext("text"), ly.findtext("syllabic")) for n in (4, 5) for ly in measure(voice, n).iter("lyric")],
                         [("grands", "single"), ("vais", "begin"), ("seaux,", "end"), ("Que", "single"), ("la", "single"),
                          ("hou", "begin"), ("le\u203fin", "middle"), ("cli", "middle"), ("ne\u203fen", "end"), ("si", "begin")])
        met = measure(voice, 1).find(".//metronome")
        self.assertEqual([(e.tag, e.text) for e in met], [("beat-unit", "quarter"), ("beat-unit-dot", None), ("per-minute", "58")])
        self.assertEqual(measure(voice, 1).findtext(".//words"), "Andante")
        for n, crossing in ((19, []), (20, ["G3"]), (21, ["G3", "G3"])):
            hand = [x for x in measure(piano, n).findall("note") if x.findtext("voice") == "1"]
            ticks = sum(int(x.findtext("duration")) for x in hand if x.find("chord") is None)
            self.assertEqual(ticks, 6 * int(root.findtext(".//divisions")), n)
            self.assertEqual([x.findtext("pitch/step") + x.findtext("pitch/octave") for x in hand if x.findtext("staff") == "2"],
                             crossing)
        self.assertEqual(len(measure(piano, 19).findall(".//slur")), 0)
        self.assertEqual(len(measure(piano, 19).findall(".//tied[@type='start']")), 6)

    @unittest.skipUnless(private_rule("cluster_chords"), "private score not present")
    def test_cluster_chords(self):
        # a double choir in clusters (Finale, MaestroWide): ties continued before a wide column of accidentals, G flat and
        # G natural side by side, cautionary accidentals after the clef (no key signature), rests moved out of a beam's
        # way (one voice), the brackets' names ("Coro I"), a metronome mark drawn in the music font then "rit."
        import ungrave
        with tempfile.TemporaryDirectory() as d:
            warnings = ungrave.convert(str(private_rule("cluster_chords")), f"{d}/r.musicxml")
            xml = pathlib.Path(f"{d}/r.musicxml").read_text(encoding="utf-8")
        self.assertFalse([w for w in warnings if not w.startswith(("header:", "source:"))])
        self.assertEqual(re.findall(r"<group-name>([^<]*)<", xml), ["Coro I", "Coro II"])
        self.assertEqual(re.findall(r"<part-name>([^<]*)<", xml), list("SATB") * 2)
        self.assertEqual(set(re.findall(r"<fifths>([^<]*)<", xml)), {"0"})
        self.assertNotIn("<voice>2</voice>", xml)
        self.assertEqual(re.findall(r"<per-minute>(\d+)<", xml),
                         "48 96 48 108 48 54 48 96 48 48 44 40 36".split())
        self.assertEqual(xml.count(">inverted triangle</notehead>"), 4)
        part = re.findall(r"<part id.*?</part>", xml, re.S)[0]
        self.assertIn(">rit.<", re.search(r'<measure [^>]*number="18".*?</measure>', part, re.S)[0])
        for n in (11, 12):  # (G flat and G natural in one chord, each tied to its own)
            m = re.search(rf'<measure [^>]*number="{n}".*?</measure>', part, re.S)[0]
            alters = [a for a in re.findall(r"<step>G</step>\s*(?:<alter>([^<]*)</alter>)?", m)][-2:]
            self.assertEqual([float(a or 0) for a in alters], [-1, 0])

    @unittest.skipUnless(private_rule("dashed_mensurstriche"), "private score not present")
    def test_dashed_mensurstriche(self):
        # barlines between the staves drawn as dashed lines (LilyPond): notes and rests printed across them are split
        import ungrave
        with tempfile.TemporaryDirectory() as d:
            warnings = ungrave.convert(str(private_rule("dashed_mensurstriche")), f"{d}/r.musicxml")
            xml = pathlib.Path(f"{d}/r.musicxml").read_text(encoding="utf-8")
        self.assertFalse([w for w in warnings if not w.startswith("header:")])
        self.assertEqual(len(re.findall(r"<measure ", xml)), 5 * 87)

    @unittest.skipUnless(private_rule("clef_15ma"), "private score not present")
    def test_clef_15ma(self):
        # a treble clef two octaves up, one-stroke caesuras, syllables going on in another font ("[", a phonetic sign,
        # "]"), elision signs, a title on the title page while the tempo line ends in a bold "pp"; every notehead read
        import ungrave
        with tempfile.TemporaryDirectory() as d:
            warnings = ungrave.convert(str(private_rule("clef_15ma")), f"{d}/r.musicxml")
            xml = pathlib.Path(f"{d}/r.musicxml").read_text(encoding="utf-8")
        self.assertLessEqual(len([w for w in warnings if not w.startswith("header:")]), 3)
        self.assertIn("<clef-octave-change>2</clef-octave-change>", xml)
        self.assertEqual(xml.count("<caesura>single</caesura>"), 24)
        self.assertEqual(xml.count("<pitch>"), 1090)
        self.assertEqual(re.findall(r"<rehearsal[^>]*>([^<]*)<", xml), list("12345"))  # (numbers, not of measures)
        self.assertIn("<text>[\u0254\u0303]</text>", xml)
        self.assertEqual(xml.count("\u203f"), 4)
        title = json.loads((PRIVATE / "rules.json").read_text(encoding="utf-8"))["clef_15ma title"]
        self.assertIn(f"'title': '{title}'", next(w for w in warnings if w.startswith("header:")))

    @unittest.skipUnless(private_rule("mixed_sources"), "private score not present")
    def test_mixed_sources(self):
        # pages taken from a long score put together from several sources: an almost black ink, Opus's layout under
        # another name, dashed slurs drawn dash by dash, a brace taller than its font's size, two choirs of the same
        # labels, pages in a music font renumbered by a printer (three subsets of one name), a scanned page, a page whose
        # notes are pictures
        import ungrave
        with tempfile.TemporaryDirectory() as d:
            warnings = ungrave.convert(str(private_rule("mixed_sources")), f"{d}/r.musicxml")
            xml = pathlib.Path(f"{d}/r.musicxml").read_text(encoding="utf-8")
        self.assertTrue(any(w.startswith("p6-7: another music font") and w.endswith("as opus") for w in warnings), warnings)
        self.assertTrue(any(w.startswith("p10: scanned images") for w in warnings), warnings)
        self.assertTrue(any(w.startswith("p12: staves whose notes are in no font") for w in warnings), warnings)
        self.assertFalse([w for w in warnings if "no clef" in w or "neither labels" in w])
        self.assertLessEqual(sum("unmatched arc" in w for w in warnings), 16)  # (each dash had been one)
        # (the piano's voices, beams across its staves; p7 has measures painted over in white, which are read)
        self.assertEqual([w for w in warnings if "duration" in w and not w.startswith("p7 s4 ")], [])
        piano = xml[xml.rindex("<part id"):]
        m56 = re.search(r'<measure [^>]*number="56".*?</measure>', piano, re.S).group(0)
        self.assertEqual(re.findall(r"<voice>5</voice>.*?<staff>(\d)</staff>", m56, re.S)[:4],
                         ["2", "2", "2", "1"])  # (a beam of the lower staff's voice, its last note on the upper staff)
        self.assertEqual(re.findall(r"<part-name[^>]*>([^<]*)<", xml)[:8], ["Soprano", "Alto", "Tenore", "Basso"] * 2)
        self.assertEqual(len(re.findall(r"<score-part ", xml)), 9)  # (two choirs and a piano on two staves)
        self.assertEqual(set(re.findall(r"<group-name>([^<]*)<", xml)), {"Coro I", "Coro II"})
        self.assertGreater(len(re.findall(r'<slur [^>]*line-type="dashed"', xml)), 0)

    def test_voices_by_rhythm(self):
        import types
        from fractions import Fraction as F
        from ungrave import common

        def ch(x, dur, stem, voice=1, cross=False):
            return ("c", x, [types.SimpleNamespace(x=x, w=6, dur=F(dur), stem=stem and (x, 0, stem), voice=voice, cross=cross,
                                                   home=0, steps=0, clef=None, acc=None, slur_keys_start=[],
                                                   slur_keys_stop=[], tuplet=None)])

        def voices(*ev):
            common.voices_by_rhythm([[Measure(events=list(ev), meter=(4, 4))]])
            return [e[2][0].voice for e in ev]
        # stems turned mid-measure: one voice; not when two notes stand at one x
        self.assertEqual(voices(ch(0, 2, 1, 2), ch(20, 2, -1, 1)), [1, 1])
        self.assertEqual(voices(ch(0, 2, 1, 2), ch(1, 2, -1, 1)), [2, 1])
        # a whole note beside the first of four quarters; not four quarters after it
        self.assertEqual(voices(ch(0, 4, None), *(ch(6 + 20 * k, 1, 1) for k in range(4))), [1, 2, 2, 2, 2])
        self.assertEqual(voices(ch(0, 4, None), *(ch(20 + 20 * k, 1, 1) for k in range(4))), [1] * 5)
        # a held note, and a beam across two staves in its voice: a third voice
        self.assertEqual(voices(ch(0, 4, -1), ch(20, "1/2", -1, cross=True), ch(30, "1/2", 1, cross=True)), [1, 3, 3])

    def test_dashed_arcs(self):
        # a slur of many small dashes is one arc; three short ties in a row are not
        import types
        import pymupdf
        from ungrave import vector

        def arc(x0, y0, x1, y1):
            return types.SimpleNamespace(xa=x0, ya=y0, xb=x1, yb=y1, rect=pymupdf.Rect(x0, min(y0, y1) - 1, x1, max(y0, y1)))
        dashes = [arc(100 + 3.6 * k, 50 - k * (9 - k) / 5, 102.2 + 3.6 * k, 50 - k * (9 - k) / 5) for k in range(10)]
        other = arc(100, 80, 130, 80)
        out = vector.dashed_arcs(dashes + [other])
        self.assertEqual(len(out), 2)
        self.assertIs(out[0], other)
        self.assertEqual((out[1].xa, out[1].xb), (dashes[0].xa, dashes[-1].xb))
        self.assertEqual(len(vector.dashed_arcs(dashes[:3])), 3)

    def test_boxed_numbers(self):
        # numbers in boxes: measure numbers (removed) when they count the measures, else rehearsal marks
        from ungrave import common

        def left(marks, n=40):
            part = [Measure() for _ in range(n)]
            for i, text in marks:
                part[i - 1].words.append((0, text, 'rehearsal'))
            common.boxed_numbers([part])
            return [w[1] for m in part for w in m.words]
        self.assertEqual(left([(5, "5"), (10, "10"), (16, "15")]), [])
        self.assertEqual(left([(5, "105"), (10, "110")]), [])
        self.assertEqual(left([(9, "1"), (14, "2"), (19, "3")]), ["1", "2", "3"])
        self.assertEqual(left([(5, "A"), (10, "10")]), ["A"])

    def test_link_graph(self):
        # links are found from either end and taken back; lines (tuples) are told apart by value
        from ungrave.graph import LinkGraph
        links = LinkGraph()
        a, b, stem = [], [], (10.0, 0.0, 30.0, 0.5)  # (equal, but two objects)
        links.add('stem', a, stem, 0.1, 'up')
        links.add('stem', b, (10.0, 0.0, 30.0, 0.5))
        links.add('dot', a, b)
        self.assertEqual([id(n) for n in links.ends(stem, 'stem')], [id(a), id(b)])
        self.assertEqual(links.ends(a, 'stem'), [stem])
        self.assertEqual([k.kind for k in links.of(a)], ['stem', 'dot'])
        links.remove('stem', a, stem)
        self.assertEqual([id(n) for n in links.ends(stem, 'stem')], [id(b)])
        self.assertEqual([k.kind for k in links.links], ['stem', 'dot'])

    @unittest.skipUnless(SCHUTZ.exists(), "test score not present")
    def test_link_check(self):
        # nothing is wrong with the links of a score read rightly (every page); each kind of fault is found once made
        import pymupdf
        from ungrave import graph, profile_for, vector
        fnt = profile_for(str(SCHUTZ), 'musescore')

        def read():
            doc = pymupdf.open(SCHUTZ)
            systems = [s for p in range(len(doc)) for s in vector.parse_page(doc[p], p + 1, lambda m: None, fnt=fnt)[0]]
            for s in systems:
                self.assertEqual(graph.check(s, fnt), [])
            return systems

        def fault(change):
            """What `change`(links, a link of the kind, the system) makes the check say."""
            kind, f = change
            for s in read():
                if s.links.kind(kind):
                    f(s.links, s.links.kind(kind)[0], s)
                    return {what for what, _, _ in graph.check(s, fnt)}
            self.fail(f"no {kind} in the score")

        def other_note(s, h):
            return next(n for sd in s for ch in sd.chords for n in ch if n is not h)
        self.assertEqual(fault(('dot', lambda g, k, s: g.remove('dot', k.a))), {'dot of nothing'})
        self.assertEqual(fault(('dot', lambda g, k, s: g.add('dot', k.a, other_note(s, k.b)))), {'dot of two'})
        self.assertEqual(fault(('flag', lambda g, k, s: g.remove('flag', k.a))), {'flag without a stem'})
        self.assertEqual(fault(('flag', lambda g, k, s: g.add('beam', other_note(s, None), k.b))),
                         {'flag and beam on a stem'})
        self.assertIn('note without its stem', fault(('stem', lambda g, k, s: g.remove('stem', k.a))))
        self.assertEqual(fault(('accidental', lambda g, k, s: g.add('accidental', other_note(s, k.b), k.b))),
                         {'two accidentals on a note'})

    def test_join_accents(self):
        # letters made of several characters: an accent drawn over its letter, a sideways parenthesis tying two letters; the
        # pieces touching are one text; an accent character beside the letters is left alone
        from ungrave import extract

        def text(s, x, y=100, size=10, w=3, **kw):
            cs = [(c, x + i * w, x + (i + 1) * w) for i, c in enumerate(s)]
            return Text(font='T', size=size, text=s, x0=x, x1=cs[-1][2], y=y, flags=0, chars=cs, **kw)
        tie = text('(', 14.5, y=94, size=5, w=3)
        tie.upwards = True
        got = extract.join_accents([text('l', 10), text('˜', 10, y=98), text('\u0131u', 13.1), tie, text('bo', 40)])
        self.assertEqual([t.text for t in got], ['l\u0303i\u0361u', 'bo'])
        plain = [text('a', 10), text('~', 30)]
        self.assertEqual([t.text for t in extract.join_accents(plain)], ['a', '~'])

    def test_text_fonts(self):
        # fonts drawing Cyrillic under the codes of other characters: the letters drawn
        from ungrave.fonts import textfonts
        letters = textfonts.letters('ABCDEF+CyrillicLasCC')
        self.assertEqual(''.join(letters.get(c, c) for c in '¢—§Ù,'), 'бовь,')
        self.assertEqual(textfonts.letters('Tambov-Bold')['L'], 'Л')
        self.assertEqual(textfonts.letters('Times-Roman'), {})

    @unittest.skipUnless(private_rule("verse_other_alphabet"), "private score not present")
    def test_verse_in_another_alphabet(self):
        # a transliteration with composed letters, the Cyrillic text under it: two verses, syllable by syllable
        import ungrave
        with tempfile.TemporaryDirectory() as d:
            ungrave.convert(str(private_rule("verse_other_alphabet")), f"{d}/r.musicxml")
            xml = pathlib.Path(f"{d}/r.musicxml").read_text(encoding="utf-8")
        solo = re.findall(r"<part id=.*?</part>", xml, re.S)[0]
        one, two = (re.findall(rf'<lyric number="{n}">.*?<text>(.*?)</text>', solo, re.S) for n in (1, 2))
        self.assertEqual((len(one), one[1], two[:3]), (len(two), 'l\u0303i\u0361u', ['Ты', 'лю', 'бовь,']))
        self.assertNotIn('<lyric number="3">', xml)

    def test_tempo_on_top(self):
        # a mark printed over each staff group is written once, with the text only one of them has
        from ungrave.score import tempo_on_top
        mark = ('quarter', 0, 50)
        top, low = Measure(words=[(20, '', 'tempo', mark)]), Measure(words=[(25, 'Slowly', 'tempo', mark), (9, 'dolce')])
        tempo_on_top([[top], [low]])
        self.assertEqual((top.words, low.words), ([(25, 'Slowly', 'tempo', mark)], [(9, 'dolce')]))

    def test_voices_search(self):
        # the voices of a measure that doesn't add up: found when a voice fills it with what is printed and no convention is
        # much broken; notes that follow each other are never put together; several overfull parts: the meter's fault
        from fractions import Fraction as F
        from ungrave import voices
        from ungrave.model import Note

        def note(x, dur, up, y=10):
            n = Note(Glyph('', x, y, 16, '', (x, y - 8, x + 5, y + 8)), 'black', 0)
            n.w, n.dur, n.stem = 5, F(dur), (x, y - 14, -1) if up else (x, y + 14, 1)
            return ('c', x, [n])

        def rest(x, dur):
            return ('r', x, Rest(F(dur), x=x, y=10))

        def read(*parts):
            ms = [Measure(events=list(ev), meter=(4, 4), xa=0, xb=200, key=0, clef='treble') for ev in parts]
            voices.repair([[m] for m in ms])
            return [[(voices.voice_of(k, o), x) for k, x, o in m.events if not (k == 'r' and o.invisible)] for m in ms]
        whole = [note(10, 2, True), note(110, 2, True)]  # (another part: the measure is 4 long)
        # a held half note under two quarters, then one voice alone
        held = [note(10, 1, True), note(11, 2, False, 20), note(60, 1, True), note(110, 2, True)]
        self.assertEqual(read(whole, held)[1], [(1, 10), (2, 11), (1, 60), (1, 110)])
        apart = [note(10, 2, True), note(60, 2, True), note(110, 2, True)]  # (6 long, one after the other)
        self.assertEqual(read(whole, apart)[1], [(1, 10), (1, 60), (1, 110)])
        short = [note(10, 1, True), rest(60, 1)]  # (something wasn't read: no silence is put in its place)
        m = Measure(events=short, meter=(4, 4), xa=0, xb=200, key=0, clef='treble')
        voices.repair([[Measure(events=whole, meter=(4, 4), xa=0, xb=200, key=0, clef='treble')], [m]])
        self.assertEqual(len(m.events), 2)

    def test_dots_tell_voices(self):
        # whole notes over each other, the lower ones dotted, the upper one not: two voices; a chord drawn twice is one
        from ungrave import staff, vector
        from ungrave.graph import LinkGraph
        from ungrave.model import Note
        fnt = vector.BASE

        def head(y, kind='whole', stem=None):
            n = Note(Glyph('w', 50, y, 16, '', (50, y - 8, 57, y + 8)), kind, int(-y / 2))
            n.w, n.stem = 7, stem
            return n
        a, b, c = head(84), head(94), head(102)
        dots = [Glyph(fnt.DOT, 60, y, 16, '', (60, y, 62, y)) for y in (94, 102)]
        owner = {id(dots[0]): id(b), id(dots[1]): id(c)}
        got = staff.split_by_dots([[a, b, c]], dots, 4, fnt, owner, LinkGraph())
        self.assertEqual([[h.y for h in ch] for ch in got], [[94, 102], [84]])
        stem = (50, 110, 1)
        self.assertEqual(len(staff.once([[head(90, 'half', stem)], [head(90, 'half', stem)], [head(90, 'half', (57, 70, -1))]])), 2)

    def test_score_conventions(self):
        # what the score's pages show: a height where lyrics usually stand (not one seen once in a crowded score), the
        # side of the dynamics once the votes are clear, the page's hyphens before the score's
        import collections
        from ungrave import vector
        from ungrave.conventions import Conventions, dynamics_side
        conv = Conventions(lyric_heights=collections.Counter({3.5: 15, 4.0: 10, 6.0: 1}))
        self.assertTrue(conv.lyrics_at(3.8, 0.3))
        self.assertFalse(conv.lyrics_at(6.1, 0.3))
        self.assertTrue(conv.lyrics_at(6.1, 0.3, share=0))
        self.assertFalse(conv.lyrics_at(9, 0.3, share=0))
        votes = {'lyric': collections.Counter(above=3, below=1), 'plain': collections.Counter(above=2, below=3)}
        self.assertEqual([dynamics_side(votes, k) for k in ('lyric', 'plain')], ['above', None])
        fnt = vector.BASE
        self.assertTrue(vector.lyric_convention(fnt, (3, 0), (3, 50)).LYRIC_HYPHEN_SPLIT)
        self.assertFalse(vector.lyric_convention(fnt, (0, 0), (3, 50)).LYRIC_HYPHEN_SPLIT)
        self.assertIs(vector.lyric_convention(fnt, (0, 0), (0, 0)), fnt)

    @unittest.skipUnless(VICTORIA.exists(), "test score not present")
    def test_pages_read_alone(self):
        # a page depends on the others only by the conventions: read in another order, the same
        import pymupdf
        from ungrave import profile_for, vector
        fnt, doc = profile_for(str(VICTORIA), 'finale'), pymupdf.open(VICTORIA)

        def read(order):
            pages = vector.read_pages({n: vector.lay_out_staves(vector.read_page(doc[n - 1], fnt), fnt) for n in order})
            return [[[(h.x, h.y, h.dur, h.voice, h.lyrics) for ch in sd.chords for h in ch] + sd.dyn for s in pages[n][0] for sd in s]
                    for n in sorted(order)]
        numbers = list(range(1, len(doc) + 1))
        self.assertEqual(read(numbers), read(numbers[::-1]))

    def test_hairline_hairpin(self):
        # a hairpin whose lines are bundles of hairlines (a PostScript driver) is one hairpin
        from ungrave import extract
        slants = [(x0, y0 + 0.06 * k, x1, y1 + 0.06 * k) for x0, y0, x1, y1 in ((10, 50, 60, 47), (10, 50, 60, 53))
                  for k in range(4)]
        self.assertEqual(len(extract.read_hairpins(slants)), 4)
        merged = extract.merge_slants(slants)
        self.assertEqual(len(merged), 2)
        self.assertEqual([h[3] for h in extract.read_hairpins(merged)], ['crescendo'])
        self.assertEqual(extract.merge_slants([(0, 0, 50, 3), (0, 1, 50, 4)]), [(0, 0, 50, 3), (0, 1, 50, 4)])

    def test_collinear_pieces(self):
        # the pieces of a stem are one line; a stem further down the page, a hair to the left, is another
        from ungrave import vector
        low = (516.9, 531.7, 108.74, 0.3)
        pieces = [(384.5, 388.9, 108.754, 0.3), (380.3, 384.7, 108.754, 0.3), (376.1, 380.5, 108.754, 0.3)]
        self.assertEqual(vector.merge_collinear([low] + pieces), [low, (376.1, 388.9, 108.754, 0.3)])

    def test_marks_between_staves(self):
        # a staccato over the lower staff's stem goes to it, from a note of the upper staff at the same x or from none; one
        # right under the upper staff's note stays there
        from ungrave import vector
        from ungrave.model import Note
        fnt = vector.profile(vector.BASE, ARTIC={'.': 'staccato'})

        def staff(top, y, stem, marks=()):
            st = Staff(top + 16, 0, 200, 4)
            h = Note(Glyph('q', 50, y, 16, '', (50, y - 8, 55, y + 8)), 'black', 0)
            h.w, h.stem = 5, stem
            return StaffRead(staff=st, chords=[[h]], glyphs=list(marks)), h
        for dot_y, attached, lower in ((132, True, True), (132, False, True), (112, True, False)):
            dot = Glyph('.', 54, dot_y, 16, '', (54, dot_y, 56, dot_y))
            up, h1 = staff(84, 108, (50, 120 if dot_y == 112 else 109, 1), [dot])
            low, h2 = staff(150, 148, (55, 135, -1))
            system = SystemRead([up, low])
            if attached:
                h1.artic.append('staccato')
                system.links.add('articulation', dot, h1)
            vector.marks_between_staves(system, fnt)
            self.assertEqual((h1.artic, h2.artic), ([], ['staccato']) if lower else (['staccato'], []))
            self.assertEqual(system.links.ends(dot, 'articulation'), [h2 if lower else h1])

    def test_span_numbers(self):
        # slurs open at a time have different numbers; a number is used again once free; an end may be written before
        # its start (in an earlier voice)
        from xml.etree import ElementTree as ET
        from ungrave.model import Span
        from ungrave.musicxml import SpanNumbers
        a, b, c, w = Span('slur'), Span('slur'), Span('slur'), Span('crescendo')
        numbers, ends = SpanNumbers(), []
        for span in (a, b, w, a, c, b, c, w):
            ends.append((span, ET.Element('x')))
            numbers.add(*ends[-1])
        numbers.assign()
        got = {}
        for span, el in ends:
            got.setdefault(id(span), set()).add(el.get('number'))
        self.assertEqual([got[id(s)] for s in (a, b, c, w)], [{'1'}, {'2'}, {'1'}, {'1'}])

    def test_agreed_length(self):
        # a measure no part gives its meter's length lasts what most of them do, in all of them; that is one warning, and the
        # part that differs is the suspect
        from fractions import Fraction as F

        from ungrave.common import agreed_length
        from ungrave.model import Note, Rest
        from ungrave.score import make_score
        self.assertEqual(agreed_length([F(12), F(12), F(4)], F(8)), 12)
        self.assertIsNone(agreed_length([F(12), F(12), F(8)], F(8)))  # (one has the meter's: the others are wrong)
        self.assertIsNone(agreed_length([F(12), F(4)], F(8)))
        self.assertIsNone(agreed_length([F(12)], F(8)))
        self.assertIsNone(agreed_length([], F(8)))

        def score(*staves):
            # a staff: what its measures of 4/4 hold, in quarters (None: printed blank; 'R': a whole measure's rest)
            def event(t):
                if t == 'R':
                    return [('r', 10, Rest(F(4), x=10))]
                n = Note(Glyph('', 10, 0, 1, '', (10, 0, 12, 2)), 'black', 2)
                n.dur, n.clef = F(t or 1), 'treble'
                return [('c', 10, [n])] if t else []
            parts = [[Measure(events=event(t), meter=(4, 4), time=None if k else (4, 4), clef='treble', xa=0, xb=50, where='p1 s1')
                      for k, t in enumerate(st)] for st in staves]
            out = []
            return make_score(parts, '', out.append, ['A', 'B', 'B'][:len(parts)], [None] * len(parts)), out

        def warnings(*staves):
            return [w.split('  events')[0] for w in score(*staves)[1]]
        self.assertEqual(warnings([4, 6, 6, 4], [4, 6, 6, 4]), ["p1 s1 all parts m2-3: duration 6 != 4"])
        self.assertEqual(warnings([6, 6], [6, 6], [6, 5]),
                         ["p1 s1 all parts m1: duration 6 != 4", "p1 s1 most parts m2: duration 6 != 4",
                          "p1 s1 B m2: duration 5 != 6"])
        self.assertEqual(warnings([6], [4], [6]), ["p1 s1 A m1: duration 6 != 4", "p1 s1 B m1: duration 6 != 4"])
        self.assertEqual(warnings([6], ['R']), ["p1 s1 A m1: duration 6 != 4"])  # (a part alone agrees with nobody)
        self.assertEqual(warnings([6]), ["p1 s1 A m1: duration 6 != 4"])
        self.assertEqual(warnings([4, 4, 4], [None, None, 4]), ["p1 s1 B m1-2: nothing printed on this staff"])
        # several of one length: the change of meter is written, and the one before comes back; one alone: nothing is.
        # A part resting lasts as long as the others
        s = score([4, 6, 6, 4], [4, 6, 6, 4], [4, 'R', 'R', 4])[0]
        self.assertEqual([m.time for m in s.parts[2].staves[0]], [(4, 4), (6, 4), None, (4, 4)])
        self.assertEqual([m.voices[1][0].dur for m in s.parts[2].staves[0]], [4, 6, 6, 4])
        s = score([4, 6, 4], [4, 6, 4], [4, 'R', 4])[0]
        self.assertEqual([m.time for m in s.parts[2].staves[0]], [(4, 4), None, None])
        self.assertEqual([m.voices[1][0].dur for m in s.parts[2].staves[0]], [4, 6, 4])
        s = score([4, 6, 6, 7, 4], [4, 6, 6, 7, 4])[0]
        self.assertEqual([m.time for m in s.parts[0].staves[0]], [(4, 4), (6, 4), None, (4, 4), None])

    def test_notes_before_a_signature(self):
        # heads before the first time signature of a staff are a voice's range only without stems, one or two together
        from ungrave.fonts import smufl
        from ungrave.model import Note, Staff
        from ungrave.staff import drop_ambitus
        st = Staff(40, 0, 300, 5)

        def kept(*xs, stems=(), rests=()):
            heads = [Note(Glyph('\ue0a4', x, 30, 20, '', (x, 25, x + 6, 35)), 'black', 4) for x in (*xs, 200)]
            for h in heads:
                h.w = 6
            gs = [Glyph('\ue4e5', x, 30, 20, '', (x, 25, x + 6, 35)) for x in rests]
            return [h.x for h in drop_ambitus(st, gs, heads, [], [], set(), [(150, 4, 4)],
                                              [(x, 30, 48, 0.5) for x in stems], smufl.FONT)[0]]
        self.assertEqual(kept(40), [200])
        self.assertEqual(kept(40, 46), [200])
        self.assertEqual(kept(40, 80), [40, 80, 200])  # two notes one after the other: a signature in mid-measure
        self.assertEqual(kept(40, stems=[40]), [40, 200])
        self.assertEqual(kept(40, rests=[70]), [40, 200])

    def test_tempo_notes_of_the_staff(self):
        # LilyPond draws the note of "q = 60" as those of the staff, of another size, its stem a line: a tempo mark
        from ungrave.extract import drawn_tempo_notes
        from ungrave.fonts import smufl
        from ungrave.model import Text

        def glyph(c, x, y, w, size=18):
            return Glyph(c, x, y, size, 'Emmentaler', (x, y - 9, x + w, y + 9))
        staff = [glyph('\ue0a4', x, 57, 6.5, 20) for x in (53, 82, 111)]

        def read(symbols, text, x0, x1, lines=()):
            texts = [Text(text, x0, x1, 45.6, 11, chars=[])]
            mus, vl = drawn_tempo_notes(staff + symbols, texts, [*lines, (20, 40, 70, 0.4)], smufl.FONT)
            return [t.text for t in texts[1:]], len(mus) - len(staff), len(vl) - 1
        quarter, stem = glyph('\ue0a4', 53.3, 43.2, 5.7), (58.7, 30, 42.3, 0.4)
        self.assertEqual(read([quarter], ' = 60', 59, 84, [stem]), (['\ueca5'], 0, 0))
        self.assertEqual(read([quarter, glyph('\ue1e7', 60.5, 43.2, 2)], ' = 40', 62.5, 84, [stem]), (['\ueca5\uecb7'], 0, 0))
        self.assertEqual(read([quarter, glyph('\ue240', 58.5, 30, 4)], ' = 120', 63, 90, [stem]), (['\ueca7'], 0, 0))
        breve = glyph('\ue0a0', 44, 43.2, 8)
        self.assertEqual(read([breve, glyph('\ue0a0', 65, 43.2, 8)], ' = ', 52, 65), (['\ueca0', '\ueca0'], 0, 0))
        # not: a head without its stem, one far from the text or not on its line, a text without '='
        self.assertEqual(read([quarter], ' = 60', 59, 84), ([], 1, 0))
        self.assertEqual(read([quarter], ' = 60', 70, 84, [stem]), ([], 1, 1))
        self.assertEqual(read([glyph('\ue0a2', 53, 60, 6)], ' = 60', 59, 84), ([], 1, 0))
        self.assertEqual(read([quarter], 'dolce', 59, 84, [stem]), ([], 1, 1))

    def test_resize(self):
        # a page with all it draws, on a tree whose pages inherit their size, with a corner that isn't at 0
        import pymupdf
        from ungrave.extract import resize
        doc = pymupdf.open()
        page = doc.new_page(width=300, height=400)
        page.insert_text((50, 100), "Freude", fontsize=10)
        page.draw_line((20, 30), (220, 30), width=0.5)
        doc.xref_set_key(page.xref, 'MediaBox', 'null')
        doc.xref_set_key(int(doc.xref_get_key(page.xref, 'Parent')[1].split()[0]), 'MediaBox', '[-10 -20 290 380]')
        doc = pymupdf.open('pdf', doc.tobytes())

        def drawn(page):
            s = page.get_text('dict')['blocks'][0]['lines'][0]['spans'][0]
            d = page.get_drawings()[0]
            return [*page.rect, s['size'], *s['origin'], *d['rect'], d['width']]
        for a, b in zip(drawn(doc[0]), drawn(resize(doc, 2.5)[0])):
            self.assertAlmostEqual(2.5 * a, b, places=2)

    def test_hairline_bundles(self):
        # a beam drawn as hairlines a device pixel apart, at the resolution of a driver and at half of it; bundles whose ends
        # differ by a rounding are one
        from ungrave.extract import hairline_beams, merge_hairlines, merge_slants
        for pixel in (0.06, 0.12):
            slant = [(100 + 0.02 * (i % 2), 50 + i * pixel, 120, 52.05 + i * pixel, pixel) for i in range(int(2 / pixel))]
            self.assertEqual(len(hairline_beams([], slant)[0]), 1)
            self.assertEqual(len(merge_hairlines([(100.04 + 0.02 * (i % 2), 200, 50 + i * pixel, pixel) for i in range(5)])), 1)
            self.assertEqual(len(merge_slants([s[:4] for s in slant[:4]])), 1)

    def test_start_line_is_no_barline(self):
        # the line at a staff's start stands a little inside it, its closing barline a little past its end, at any size
        from ungrave.layout import staff_barlines
        for sp in (2, 4, 8):
            st = Staff(100, 50, 50 + 40 * sp, sp)
            bars = [(x, st.top, st.yb, 0.2) for x in (50 + 0.15 * sp, 50 + 20 * sp, 50 + 40.1 * sp)]
            self.assertEqual(staff_barlines(st, bars, sp), bars[1:])

    def test_verses_told_by_the_text_size(self):
        # a syllable moved down by hand, nothing above it: the same verse; under another one, or a text size lower: the next
        from ungrave.model import Note
        from ungrave.texts import lyrics_for_staff

        def verses(*syllables):
            st = Staff(100, 0, 400, 4)
            heads = [Note(Glyph('q', x, 100, 16, 'F', (x, 92, x + 5, 108)), 'black', 0) for x in (50, 100, 150)]
            for h, x in zip(heads, (50, 100, 150)):
                h.x, h.w, h.y = x, 5, 100
            texts = [Text(t, x, x + 5 * len(t), y, 10, 'T', chars=[(c, x + 5 * i, x + 5 * i + 5) for i, c in enumerate(t)])
                     for t, x, y in syllables]
            lyrics_for_staff(st, StaffRead(staff=st, chords=[[h] for h in heads]), texts, [], 4, '', lambda m: None)
            return [{v: t for v, (t, _) in h.lyrics.items()} for h in heads]
        self.assertEqual(verses(('of', 50, 120), ('the', 100, 126), ('day', 150, 120)), [{1: 'of'}, {1: 'the'}, {1: 'day'}])
        self.assertEqual(verses(('of', 50, 120), ('in', 50, 126), ('the', 100, 120)), [{1: 'of', 2: 'in'}, {1: 'the'}, {}])
        self.assertEqual(verses(('of', 50, 120), ('A', 100, 120), ('...', 105, 120)), [{1: 'of'}, {1: 'A...'}, {}])

    def test_voices_sounding_together(self):
        # heads displaced for a second sound together, at any size; a note further right comes after
        from ungrave.score import other_voice_onset
        for sp in (2, 4, 8):
            main = [(100, 1), (100 + 10 * sp, 2)]
            self.assertEqual(other_voice_onset(100 + 1.8 * sp, 0, [], main, main, sp), 1)
            self.assertEqual(other_voice_onset(100 + 2.3 * sp, 0, [], main, main, sp), 0)

    def test_characters_not_for_xml(self):
        # a text in a font with renumbered characters: the file can still be read
        from ungrave.musicxml import NOT_XML
        self.assertEqual(NOT_XML.sub('', '<words>\x01\x02a\té\n</words>'), '<words>a\té\n</words>')

    def test_parts_of_an_orchestra(self):
        # half the staves of 24 alike hidden: millions of choices, found at once
        import time
        from types import SimpleNamespace as NS
        from ungrave.parts import PartProfile

        class System(list):
            groups = ()

        def staves(steps):
            return System(NS(staff=NS(clef='treble'), staffno=None,
                             chords=[[NS(clef=None, steps=s)]]) for s in steps)
        profile = PartProfile(staves([0] * 24))
        for i, (sd, part) in enumerate(zip(staves(range(0, 48, 2)), range(24))):
            sd.part = part
            profile.add([sd])
        t = time.monotonic()
        self.assertEqual(profile.match(staves(range(2, 48, 4)), [], [None] * 12), list(range(1, 24, 2)))
        self.assertLess(time.monotonic() - t, 2)

    def test_word_printed_twice(self):
        # a word drawn twice at one place (to look bold) is one; the same word elsewhere is another
        import pymupdf
        from ungrave import musescore, vector
        page = pymupdf.open().new_page()
        for x in (50, 50, 120):
            page.insert_text((x, 100), "Freude", fontsize=10)
        self.assertEqual([t.text.strip() for t in vector.read_page(page, musescore.PROFILE).texts], ["Freude"] * 2)

    def test_signatures_not_written(self):
        # a digit alone on the middle line (early music's triple time), a signature after notes of its measure: warned about
        from ungrave.fonts import smufl
        from ungrave.model import Note, Rest, Staff, StaffRead
        from ungrave.staff import lone_time_digits, times_in_mid_measure
        st = Staff(40, 0, 300, 5)
        sd = StaffRead(staff=st, bars=[100, 200, 300], times=[(10, 4, 4), (105, 3, 4), (250, 2, 2)], rests=[],
                       chords=[[Note(Glyph('', x, 30, 20, '', (x, 25, x + 6, 35)), 'black', 4)] for x in (40, 130, 220)])
        self.assertEqual(times_in_mid_measure(sd), [250])
        three = next(c for c, n in smufl.FONT.TIME_DIGITS.items() if n == 3)
        y = st.center + smufl.FONT.TIME_DIGIT_DY * st.sp
        sd.glyphs = [Glyph(three, x, y + dy, 20, '', (x, y - 5, x + 5, y + 5)) for x, dy in ((170, 0), (170, 5), (106, 0))]
        self.assertEqual(lone_time_digits(sd, smufl.FONT), [(170, 3)])

    def test_locate_a_run(self):
        # a warning about several measures, or all parts, is marked over all of them, a box per system
        from ungrave.proof import locate
        geo = {'systems': {}, 'measures': {('A', 1): [(1, (0, 0, 10, 5))], ('B', 1): [(1, (0, 20, 10, 25))],
                                           ('A', 2): [(1, (10, 0, 20, 5))], ('B', 2): [(1, (10, 20, 20, 25))],
                                           ('A', 3): [(2, (0, 0, 10, 5))], ('B', 3): [(2, (0, 20, 10, 25))]}}
        self.assertEqual(locate("p1 s1 all parts m1-3: duration 6 != 4", geo), [(1, (0, 0, 20, 25)), (2, (0, 0, 10, 25))])
        self.assertEqual(locate("p1 s1 most parts m2: duration 6 != 4", geo), [(1, (10, 0, 20, 25))])
        self.assertEqual(locate("p1 s1 B m1-2: nothing printed on this staff", geo), [(1, (0, 20, 20, 25))])
        self.assertEqual(locate("p1 s1 B m2: duration 5 != 4", geo), [(1, (10, 20, 20, 25))])

    def test_square_breves(self):
        # both forms of LilyPond's modern square breve are notes; the ancient ones are the editor's display
        from ungrave.fonts.emmentaler import NAMES
        self.assertEqual(NAMES['noteheads.srM1neomensural'], NAMES['noteheads.sM1'])
        self.assertNotIn('noteheads.srM1mensural', NAMES)

    @unittest.skipUnless(private_rule("mensurstriche"), "private score not present")
    def test_mensurstriche(self):
        # barlines between the staves only: notes printed across them are tied across them; the duration check
        # finds only the final longas (in a 2/2 measure, as printed; LilyPond's plain u/dM2neomensural too)
        import ungrave
        with tempfile.TemporaryDirectory() as d:
            warnings = ungrave.convert(str(private_rule("mensurstriche")), f"{d}/r.musicxml")
        self.assertEqual(sorted(w.split(': ', 1)[1] for w in warnings if 'duration' in w),
                         ["duration 16 != 4", "duration 16 != 4  events=[('c', 507)]"])
        self.assertFalse([w for w in warnings if 'start at' in w])

    def test_drawn_breves_lines(self):
        # |=| drawn with lines: two thick bars between two thin verticals reaching beyond them, one of which may go on
        # as a stem; not without both verticals (a beam pair, ledger lines)
        from types import SimpleNamespace
        from ungrave import common, vector
        fnt = SimpleNamespace(NOTEHEADS={'b': 'black', 'B': 'breve'})
        mus = [common.Glyph('b', 50, 100, 16, 'F', (50, 92, 55, 108))]
        bars = [(100, 108, 98.4, 1.2), (100, 108, 101.6, 1.2)]
        sides = [(100, 96, 104, 0.4), (108, 96, 114, 0.4)]
        staff = [(20, 300, 92 + 4 * i, 0.4) for i in range(5)]
        got, used = vector.drawn_breves(bars + staff, sides, mus, fnt)
        self.assertEqual([(g.c, g.x, g.y, g.size) for g in got], [('B', 100, 100, 16)])
        self.assertEqual(used, set(bars + sides))
        self.assertEqual(vector.drawn_breves(bars + staff, sides[:1], mus, fnt), ([], set()))

    @unittest.skipUnless(private_rule("drawn_breves"), "private score not present")
    def test_drawn_breves(self):
        # the final note of each of the 7 parts, two breves side by side drawn with lines: its fermata on the second
        import ungrave
        with tempfile.TemporaryDirectory() as d:
            warnings = ungrave.convert(str(private_rule("drawn_breves")), f"{d}/r.musicxml")
            xml = pathlib.Path(f"{d}/r.musicxml").read_text(encoding="utf-8")
        self.assertFalse([w for w in warnings if "not attached" in w or "syllables for" in w])
        self.assertEqual(xml.count("<fermata"), 7)
        self.assertNotRegex(xml, r"<words[^>]*>[\s-]*</words>")  # (the dashes typed inside the drawn breves)
        for part in re.findall(r"<part id.*?</part>", xml, re.S):
            last = re.findall(r"<note\b.*?</note>", part, re.S)[-2:]
            self.assertTrue(all("<type>breve</type>" in n for n in last))
            self.assertEqual(["<fermata" in n for n in last], [False, True])

    @unittest.skipUnless(private_rule("lilypond_figures"), "private score not present")
    def test_lilypond_figures(self):
        # LilyPond: figured bass set in the music font (time digits of a smaller size under the staff, small
        # accidentals in their rows); a word's syllables set closer than a word space, no hyphen drawn, are one word
        import ungrave
        with tempfile.TemporaryDirectory() as d:
            warnings = ungrave.convert(str(private_rule("lilypond_figures")), f"{d}/r.musicxml")
            xml = pathlib.Path(f"{d}/r.musicxml").read_text(encoding="utf-8")
        self.assertFalse([w for w in warnings if "not attached" in w or "syllables for" in w])
        self.assertGreater(len(re.findall(r"<figured-bass", xml)), 200)
        syl = re.findall(r"<syllabic>(\w+)</syllabic>\s*<text>([^<]*)</text>", xml)
        self.assertNotIn(("single", "un"), syl)
        self.assertIn(("begin", "un"), syl)
        self.assertIn(("end", "ter"), syl)

    @unittest.skipUnless(private_rule("encore_glyph_lines"), "private score not present")
    def test_encore_glyph_lines(self):
        # Encore draws staves, stems, barlines with glyphs, read as lines from their ink; ties stroked in halves;
        # its end repeat sign is one glyph drawing both dots (Microsoft Print to PDF, anonymous font subset)
        import ungrave
        with tempfile.TemporaryDirectory() as d:
            warnings = ungrave.convert(str(private_rule("encore_glyph_lines")), f"{d}/r.musicxml")
            xml = pathlib.Path(f"{d}/r.musicxml").read_text(encoding="utf-8")
        self.assertFalse([w for w in warnings if not w.startswith("header:")])
        self.assertEqual(len(re.findall(r"<score-part ", xml)), 4)
        self.assertEqual(len(re.findall(r'<repeat direction="backward"', xml)), 4)
        self.assertGreater(len(re.findall(r"<tied ", xml)), 4)

    @unittest.skipUnless(private_rule("near_black_fills"), "private score not present")
    def test_near_black_fills(self):
        # a PDF printer filling beams with a grey of 0.004 (PrimoPDF): still black
        import ungrave
        with tempfile.TemporaryDirectory() as d:
            warnings = ungrave.convert(str(private_rule("near_black_fills")), f"{d}/r.musicxml")
            xml = pathlib.Path(f"{d}/r.musicxml").read_text(encoding="utf-8")
        self.assertFalse([w for w in warnings if not w.startswith("header:")])
        self.assertEqual(len(re.findall(r"<score-part ", xml)), 4)
        self.assertIn("<beam number=\"1\">begin</beam>", xml)

    def test_missing_barline(self):
        # a barline every other staff of a system has is added to the one lacking it (2 others at least)
        import types
        from ungrave import vector
        staves = [Staff(t + 16, 0, 200, 4) for t in (0, 40, 80)]
        barls = [(100, 0, 56, 0.6), (150, 0, 96, 0.6), (200, 0, 96, 0.6)]
        self.assertEqual(vector.missing_barlines(staves, barls, 4), [(100, 80, 96, 0.6)])
        self.assertEqual(vector.missing_barlines(staves[:2], barls[:1], 4), [])

    def test_group_label(self):
        # a label naming a group of parts ("Sopran" for "Sopran 1" and "Sopran 2") is the first of them
        import types
        from ungrave import vector

        def sysd(labels):
            return SystemRead(StaffRead(label=lb, page=1, sysno=1, staff=types.SimpleNamespace(clef=c))
                              for lb, c in labels)
        full = sysd([('Sopran 1', 'treble'), ('Sopran 2', 'treble'), ('Alt', 'treble'), ('Tenor', 'treble8'),
                     ('Bass', 'bass')])
        choral = sysd([('Sopran', 'treble'), ('Alt', 'treble'), ('Tenor', 'treble8'), ('Bass', 'bass')])
        vector.assign_parts([full, choral], print)
        self.assertEqual([sd.part for sd in choral], [0, 2, 3, 4])

    def test_short_barlines(self):
        # a short stroke of barline width inside each staff, at one x in every staff: a barline of each staff
        import types
        from ungrave import vector
        staves = [Staff(t + 16, 0, 200, 4) for t in (0, 40)]
        ticks = [(100, 4, 12, 0.65), (100, 44, 52, 0.65), (150, 4, 12, 0.65)]  # (x 150: one staff only)
        self.assertEqual(vector.tick_barlines(staves, ticks, 4), [(100, 0, 16, 0.65), (100, 40, 56, 0.65)])
        # between the staves (Mensurstrich): across every gap, without entering the staves
        staves3 = staves + [Staff(96, 0, 200, 4)]
        strokes = [(120, 16, 40, 0.65), (120, 56, 80, 0.65), (170, 16, 40, 0.65)]  # (x 170: one gap only)
        mensur = []
        self.assertEqual(vector.tick_barlines(staves3, strokes, 4, mensur=mensur),
                         [(120, 0, 16, 0.65), (120, 40, 56, 0.65), (120, 80, 96, 0.65)])
        self.assertEqual(mensur, [(120, st) for st in staves3])
        # a barline through the whole system is not one of these (it enters the staves)
        self.assertEqual(vector.tick_barlines(staves3, [(60, 0, 96, 0.65)], 4), [])

    def test_carry_over(self):
        # a note printed across a barline between the staves (Mensurstrich) is tied across it: a whole note after a
        # half rest in 2/2 (the next measure: its second half, then a half); a breve covering the next measure; the
        # carried note pushing the next measure's last note across its barline. Not across an ordinary barline.
        import types
        from fractions import Fraction as F
        from ungrave import common

        def chord(d):
            n = common.Note(types.SimpleNamespace(x=0, y=0), 'whole', 0)
            n.dur = d
            return [n]

        def meas(evs, open_bar=True):
            return Measure(meter=(2, 2), open_bar=open_bar,
                           events=[('c', i, chord(d)) if d > 0 else ('r', i, Rest(dur=-d)) for i, d in enumerate(evs)])

        def durs(ms):
            return [[(o[0].dur, o[0].tie_start, o[0].tie_stop) if k == 'c' else -o.dur for k, _, o in m.events]
                    for m in ms]
        ms = [meas([-2, 4]), meas([2])]
        common.carry_over([ms])
        self.assertEqual(durs(ms), [[-2, (2, True, False)], [(2, False, True), (2, False, False)]])
        ms = [meas([8]), meas([]), meas([4])]
        common.carry_over([ms])
        self.assertEqual(durs(ms), [[(4, True, False)], [(4, False, True)], [(4, False, False)]])
        ms = [meas([-2, 4]), meas([1, 2]), meas([1, 2])]
        common.carry_over([ms])
        self.assertEqual(durs(ms), [[-2, (2, True, False)], [(2, False, True), (1, False, False), (1, True, False)],
                                    [(1, False, True), (1, False, False), (2, False, False)]])
        ms = [meas([-2, 4], open_bar=False), meas([2])]
        common.carry_over([ms])
        self.assertEqual(durs(ms), [[-2, (4, False, False)], [(2, False, False)]])

    def test_measured_symbols(self):
        # cut C over measures of a breve in every part means 4/2; over measures of 2/2 it stays 2/2
        from fractions import Fraction as F
        from ungrave import common

        def part(durs, meter=(2, 2, 'cut')):
            return [Measure(meter=meter, time=meter if i == 0 else None,
                            events=[('r', 0, Rest(dur=F(d)))]) for i, d in enumerate(durs)]
        parts = [part([8, 8, 8, 4]), part([8, 8, 8, 8])]
        common.measured_symbols(parts)
        self.assertEqual(parts[0][0].meter, (4, 2, 'cut'))
        self.assertEqual(parts[1][0].time, (4, 2, 'cut'))
        parts = [part([4, 4, 8])]
        common.measured_symbols(parts)
        self.assertEqual(parts[0][0].meter, (2, 2, 'cut'))

    def test_blank_last_measure(self):
        # a staff left blank after its last barline while another staff plays there keeps that measure
        # (an invisible measure rest); blank in every staff, it is a cautionary area and no measure
        import types
        from fractions import Fraction as F
        from ungrave import common

        def staff(xs, bars):
            st = types.SimpleNamespace(x0=0, x1=bars[-1], sp=4, top=0, yb=16, key=0, clef='G', clef_at=lambda x: 'G')
            return StaffRead(staff=st, bars=bars, rests=[Rest(x=x, y=8, dur=F(4), glyph='w') for x in xs],
                             times=[(1, 4, 4)], page=1, sysno=1)
        parts = common.build([SystemRead([staff((25, 75, 125), [50, 100, 150]), staff((25, 75), [50, 100, 150])])], print, 2)
        self.assertEqual([len(ms) for ms in parts], [3, 3])
        self.assertTrue(parts[1][2].events[0][2].invisible)
        parts = common.build([SystemRead([staff((25, 75), [50, 100, 150]), staff((25, 75), [50, 100, 150])])], print, 2)
        self.assertEqual([len(ms) for ms in parts], [2, 2])

    def test_barline_fermata(self):
        # a fermata over a barline (no note or rest under it) is written in that barline, with its style
        import types
        from fractions import Fraction as F
        from ungrave import common, musicxml, score
        st = types.SimpleNamespace(x0=0, x1=100, sp=4, top=0, yb=16, key=0, clef='treble', clef_at=lambda x: 'treble')
        sd = StaffRead(staff=st, bars=[50, 100], rests=[Rest(x=x, y=8, dur=F(4), glyph='w') for x in (25, 75)],
                       times=[(1, 4, 4)], page=1, sysno=1,
                       barstyles={100: 'final'}, bar_fermatas={50: 'fermata', 100: 'fermata-below'})
        sc = score.make_score(common.build([SystemRead([sd])], print, 1), 'T', print, ['P'], ['P'])
        self.assertEqual([(m.barstyle, m.bar_fermata) for m in sc.parts[0].staves[0]],
                         [(None, 'fermata'), ('final', 'fermata-below')])
        self.assertEqual(re.findall(r'<barline location="right">\s*(?:<bar-style>([^<]*)</bar-style>\s*)?'
                                    r'<fermata type="(\w+)"', musicxml.score_xml(sc, {})),
                         [('', 'upright'), ('light-heavy', 'inverted')])


class TestNames(unittest.TestCase):
    """Glyph names no table maps: matched to SMuFL glyphs by name, recorded by the wizard."""

    def test_candidates(self):
        from ungrave.fonts import names
        best = {n: names.smufl_candidates(n, 1)[0][0] for n in ("scripts.mordent", "scripts.trill", "scripts.turn",
                                                                  "scripts.segno")}
        self.assertEqual(best, {"scripts.mordent": "ornamentMordent", "scripts.trill": "ornamentTrill",
                                "scripts.turn": "ornamentTurn", "scripts.segno": "segno"})

    def test_ornaments_read(self):
        # LilyPond's ornament names and SMuFL's ornaments are in the tables
        from ungrave.fonts import emmentaler, smufl
        self.assertEqual(smufl.FONT.ARTIC[emmentaler.NAMES["scripts.trill"]], "trill")
        self.assertEqual(smufl.FONT.ARTIC[emmentaler.NAMES["scripts.prall"]], "inverted-mordent")

    def test_wizard_records_name(self):
        # the name is matched (Enter: the best SMuFL match), written to [names]; the profile reads the glyph:
        # no role asked
        from ungrave import glyphs
        from ungrave.fonts import smufl
        c = glyphs.Char("Emmentaler-16", "\x11", "<scripts.mordent>",
                        occ=[glyphs.Occ(1, 10.0, 20.0, (9, 10, 12, 22), 16.0)])
        out = []
        with tempfile.TemporaryDirectory() as d:
            names_path = pathlib.Path(d) / "emm.toml"
            names_path.write_text('[names]\n"clefs.G" = "U+E050"\n', encoding="utf-8")
            res = glyphs.wizard([c], pathlib.Path(d) / "smufl.toml", ask=lambda _: "", say=out.append,
                                names_path=names_path, fnt=smufl.FONT)
            text = names_path.read_text(encoding="utf-8")
        self.assertIn('"scripts.mordent" = "U+E56D"  # ornamentMordent', text)
        self.assertLess(text.index("clefs.G"), text.index("scripts.mordent"))
        self.assertEqual(res["done"], 1)
        self.assertTrue(any("read as articulation mordent" in o for o in out))


class TestHints(unittest.TestCase):
    def test_unknown_glyphs(self):
        from ungrave.cli import hint_warnings
        self.assertIsNone(hint_warnings("a.pdf", ["header: {}"]))
        h = hint_warnings("a b.pdf", ["p1 s1 SOP: unknown glyph U+E566 x2 not read", "p2 s1: unknown glyph U+E566 x1 not read"])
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



class TestShapes(unittest.TestCase):
    """Characters recognised by their glyphs' shapes (`fonts.shapes`)."""

    @unittest.skipUnless(ZUM_SCHLUSS.exists(), "test score not present")
    def test_signature_size_free(self):
        # one glyph of one font has one signature at every size (Capella: a subset font per staff size)
        import pymupdf
        from ungrave.fonts import shapes
        chars = shapes.font_chars(pymupdf.open(str(ZUM_SCHLUSS)))
        heads = [sig for (f, c), (n, sig) in chars.items() if c == "Â" and sig]
        self.assertGreater(len(heads), 1)
        self.assertTrue(all(shapes.same(heads[0], h) for h in heads))
        self.assertFalse(shapes.same(heads[0], next(sig for (f, c), (n, sig) in chars.items() if c == "‰" and sig)))

    @unittest.skipUnless(DOWLAND.exists(), "test score not present")
    def test_recognise_renumbered(self):
        from ungrave import fonts
        from ungrave.fonts import shapes, tables
        m = shapes.recognise(str(DOWLAND))
        self.assertEqual(m.family, "capella3regular")
        fnt = fonts.family(m.family).font
        (decode,) = m.decode.values()
        self.assertEqual(tables.role_of(fnt, decode["\x07"]), ("notehead", "black"))  # (its 207 black heads)
        self.assertEqual(tables.role_of(fnt, decode["\x0d"]), ("time_symbol", (2, 2, "cut")))

    def test_nearest_common_reading(self):
        # two characters drawn alike (SMuFL's dot and repeat dot): the more common reading
        from ungrave import fonts
        from ungrave.fonts import shapes
        sig = [0.0, -0.1, 0.2, 0.1, "f" * 64]
        table = {"\ue044": [sig], "\ue1e7": [sig]}
        self.assertEqual(shapes.nearest(sig, table, fonts.family("smufl").font), "\ue1e7")
        self.assertIsNone(shapes.nearest([0.0, -0.1, 0.5, 0.1, "f" * 64], table, fonts.family("smufl").font))

    @unittest.skipUnless(VICTORIA.exists(), "test score not present")
    def test_new_family_files(self):
        # an entirely new family, known only from the user's folder: its tables (<family>.toml, as the wizard
        # writes them) and its shapes (<family>.shapes.json, learned from a PDF read with it) make a PDF readable
        # by shapes as that family; learning again adds nothing; without shapes, no match
        import pymupdf
        from ungrave import vector
        from ungrave.fonts import generic, shapes, tables
        old = tables.USER, shapes.PACKAGED
        with tempfile.TemporaryDirectory() as tmp:
            try:
                tables.USER = pathlib.Path(tmp) / "fonts"
                tables.USER.mkdir()
                shapes.PACKAGED = pathlib.Path(tmp) / "packaged"  # (none: the user's shapes only)
                text = (tables.DATA / "maestro.toml").read_text(encoding="utf-8")
                text = re.sub(r"^names = .*$", 'names = ["NoSuchFont"]', text, flags=re.M)
                (tables.USER / "newfamily.toml").write_text(text, encoding="utf-8")
                tables.clear()
                doc = pymupdf.open(str(VICTORIA))
                self.assertIsNone(shapes.recognise(doc))
                fnt = vector.profile(generic.profile("newfamily", doc))
                self.assertGreater(shapes.learn(doc, fnt, "newfamily"), 10)
                self.assertTrue((tables.USER / "newfamily.shapes.json").exists())
                self.assertEqual(shapes.learn(doc, fnt, "newfamily"), 0)
                m = shapes.recognise(doc)
                self.assertEqual(m.family, "newfamily")
                self.assertGreater(m.matched, 10)
            finally:
                tables.USER, shapes.PACKAGED = old
                tables.clear()


if __name__ == "__main__":
    unittest.main()
