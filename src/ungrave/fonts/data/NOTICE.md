# Licence and sources of the font data

The files of this folder (glyph tables `*.toml`, shape signatures `*.shapes.json`) are under the MIT License, see
`LICENSE` beside this file; `smufl_names.json` is under SMuFL's own terms (below). ungrave's code, which reads them,
is under the GNU GPL, version 3 or later. Whoever reuses these files should keep `LICENSE` and this notice with them.

# Sources of glyph-table entries taken from other projects

Most entries of these tables were read in test scores. Some were taken from the projects below, under their
licences. Each such entry, or its file's header, says where it comes from.

## copyist (fm-vector)

https://github.com/fermata-music/copyist: `crates/fm-vector/src/legacy.rs`, `mscore.rs` and `lilypond.rs`.
Used for `capella.toml`, `capella3regular.toml`, `opus.toml` ([special] dots and small flags), `emmentaler.toml`
(the names listed after "noteheads.s2") and `mscore.toml`.

    MIT License

    Copyright (c) 2026 Ed Wei and the copyist contributors

    Permission is hereby granted, free of charge, to any person obtaining a copy of this software and associated
    documentation files (the "Software"), to deal in the Software without restriction, including without limitation
    the rights to use, copy, modify, merge, publish, distribute, sublicense, and/or sell copies of the Software, and
    to permit persons to whom the Software is furnished to do so, subject to the following conditions:

    The above copyright notice and this permission notice shall be included in all copies or substantial portions
    of the Software.

    THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR IMPLIED, INCLUDING BUT NOT LIMITED TO
    THE WARRANTIES OF MERCHANTABILITY, FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
    AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER LIABILITY, WHETHER IN AN ACTION OF
    CONTRACT, TORT OR OTHERWISE, ARISING FROM, OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS
    IN THE SOFTWARE.

## smufl-mapping

https://github.com/openmusx/smufl-mapping: `source_json/legacy/Maestro.json` (seeded from the legacy-font
conversion data distributed with Finale 27; see that project's NOTICE.md on the data's provenance). Used for the
entries marked (F) in `maestro.toml`, which also confirm the copyist entries there, and for `engraver.toml`
(made from `Engraver Font Set.json` by `scripts/import_legacy_map.py`, compared with `Maestro.json`; its metronome
notes from `Engraver Text T.json`), `jazz.toml`
(`Jazz.json`) and `broadwaycopyist.toml` (`Broadway Copyist.json`), all checked against the fonts themselves.

    MIT License

    Copyright (c) 2025 Robert G. Patterson

    Permission is hereby granted, free of charge, to any person obtaining a copy of this software and associated
    documentation files (the "Software"), to deal in the Software without restriction, including without limitation
    the rights to use, copy, modify, merge, publish, distribute, sublicense, and/or sell copies of the Software, and
    to permit persons to whom the Software is furnished to do so, subject to the following conditions:

    The above copyright notice and this permission notice shall be included in all copies or substantial portions
    of the Software.

    THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR IMPLIED, INCLUDING BUT NOT LIMITED TO
    THE WARRANTIES OF MERCHANTABILITY, FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
    AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER LIABILITY, WHETHER IN AN ACTION OF
    CONTRACT, TORT OR OTHERWISE, ARISING FROM, OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS
    IN THE SOFTWARE.

## SMuFL

`smufl_names.json` holds the glyph names, code points and descriptions of the Standard Music Font Layout (SMuFL)
Specification, version 1.4 (https://www.w3.org/2021/03/smufl14/), made from its `metadata/glyphnames.json`
(https://github.com/w3c/smufl). The names and code points used in the other files are SMuFL's too.

Copyright © 2021 the Contributors to the Standard Music Font Layout Specification, published by the W3C Music
Notation Community Group under the W3C Community Final Specification Agreement (FSA),
https://www.w3.org/community/about/agreements/final/. It allows copies and derivative works, sublicensing included,
that name the specification and its version.

Finale is a trademark of MakeMusic, Inc.; font names are used only to identify the fonts.
