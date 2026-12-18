# Fonts, glyph tables and the glyph tool

- A family is `data/<family>.toml`, plus code only where data can't say it (`opus.py`: OpusSpecial's bytes; `emmentaler.py`: glyph
  names). `[font]`: `names`, `encoding` (unicode / symbol / glyph-names), `program` whose habits, settings. `fonts.families()` is the
  registry; `generic.py` builds the profile (font attributes `FONT_ATTRS` over the program's `PROFILE`).
- Tables (`tables.py`): sections = roles, keys = decoded characters ("U+XXXX" for invisible ones), `"glyph" = meaning`. A notehead's
  value may name a shape ("black x"); an articulation's, several ("accent staccato"). `extends` merges over a parent: a one-glyph
  symbol (dot, met_dot, clef8, time_plus) replaces the parent's; a child can't take a meaning away but by `[unset] chars`.
  `[blank]` chars replace the parent's: repeat the space. `[todo]` entries count only with `ok = true`. `tables.clear()` empties every cache.
- `fonts.identify(doc)`: the family from the fonts' content alone: noteheads made mostly (80%) of its symbols, in a font holding a
  tenth of the most noteheads any font of the PDF holds (a text font's few 'o's don't count). Named beats content, a family
  beats the one it extends.
- Sources of entries no test score shows are marked in the files and credited in `data/NOTICE.md`: Finale 27's conversion data
  (smufl-mapping, authoritative for Maestro's layout), copyist's tables. Data is MIT: never from GPL sources.
- `shapes.py`: characters recognised by what they draw (ink box in em + a 16x16 grid), `data/<family>.shapes.json`, the user's own
  beside their tables, learned after each conversion. For renumbered fonts (`recognise`, per character) and pages from another
  program (`decode_page`, per glyph: subsets may share a name and codes). A renumbered TrueType subset keeps its glyph numbers,
  which often follow the codes: a way to identify a character.
- `outlines.py`: a glyph's ink from the embedded font program. Subsets may share one name: picked by advance width, taken when they
  all draw it alike. Programs are cached on the document (an `id()` is reused).
- `textfonts.py`, `data/text_fonts.toml`: text fonts drawing another alphabet than their codes; letters not seen are missing.
- User data: `tables.USER` (`$UNGRAVE_DATA`; '' = none; else the platform's data folder): merged over the packaged files, its entries
  win. `userdata.py` removes what the packaged data now holds alike. `$UNGRAVE_TABLES` replaces the packaged folder (tests).
- Profiles are built when a backend is imported; `ungrave.profile_for` rebuilds the font attributes from the current tables.

`ungrave-glyphs` (`../glyphs.py`; not used by conversions): `survey`, `context_sheet`, `wizard`, `diagnose` (why a font isn't read).
`prepare` -> `Session`, shared by the command line and the window.

Scripts: `harvest_shapes.py` (from PDFs, or `--font` from a font file), `import_legacy_map.py` (a family from a conversion
mapping), `check_legacy.py` (draws each entry beside its SMuFL successor or its parent's: an inherited entry holds only where both draw
the same; the fonts are in `~/Projects/ungrave_related_software/fonts/`, never committed), `coverage.py` (entries no test PDF uses;
`--probe X.pdf`), `promote_user_data.py` (a user's entries into the package).
