"""MuseScore backend: convert the test PDF and compare it with the score it was exported from.

Run with `python -m unittest discover tests` (or pytest). Skipped when the test files are absent.
"""
import pathlib
import sys
import tempfile
import unittest

HERE = pathlib.Path(__file__).parent
sys.path.insert(0, str(HERE.parent / "scripts"))

PDF = HERE / "Schütz die mit Tränen.pdf"
REF = HERE / "Schütz die mit Tränen.mxl"


@unittest.skipUnless(PDF.exists() and REF.exists(), "test score not present")
class TestMuseScore(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from pdf2musicxml import convert, detect
        cls.backend = detect(str(PDF))
        cls.tmp = tempfile.TemporaryDirectory()
        cls.out = pathlib.Path(cls.tmp.name) / "out.musicxml"
        cls.warnings = convert(str(PDF), str(cls.out))

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_detected(self):
        self.assertEqual(self.backend, "musescore")

    def test_no_warnings(self):
        self.assertEqual([w for w in self.warnings if not w.startswith("header:")], [])

    def test_same_as_reference(self):
        from compare import compare
        bad, total, report = compare(str(self.out), str(REF))
        self.assertEqual(total, 535)
        self.assertEqual(bad, 0, "\n".join(report))

    def test_header(self):
        xml = self.out.read_text(encoding="utf-8")
        self.assertIn("<credit-type>title</credit-type>", xml)
        self.assertIn("HEINRICH SCHÜTZ", xml)


if __name__ == "__main__":
    unittest.main()
