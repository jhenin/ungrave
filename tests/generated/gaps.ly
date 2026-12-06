% The gap score for old LilyPond (2.10, 2.12; generate.py): the glyph names emmentaler.toml lists but no test score
% uses (old accidental names, cross heads, the classical quarter rest, the percussion clef). No MusicXML export: the
% truth is test_scores.TestGeneratedLilyPond (and the proof).
\version "2.10.0"
\header { title = "ungrave gap score (LilyPond)" composer = "ungrave tests" tagline = ##f }
\score {
  <<
    \new Staff \with { instrumentName = "Voice" } \relative c'' {
      \clef treble \key c \major \time 4/4
      c4\fff d\staccatissimo e\ppp f-- |
      fisis,4 beses c'8 d8 r4 |
      \override NoteHead #'style = #'cross c4 d e2 \revert NoteHead #'style |
      \override Rest #'style = #'classical r4 \revert Rest #'style c8[ d] e16[ f g a] g4 |
      c,1\fermata \bar "|."
    }
    \new DrumStaff \with { instrumentName = "Perc." } \drummode {
      \time 4/4
      sn4 sn sn sn | bd2 bd | sn4 sn bd2 | sn1 | bd1 |
    }
  >>
  \layout { }
}
