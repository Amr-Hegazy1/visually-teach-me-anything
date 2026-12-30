# Third-party notices

## Storybook drawing kit
`vtma/engines/canvas_runtime/engine.js` (drawing primitives, depth, lighting, planets, the
`grain`/`space`/`ball` helpers) is adapted from the "kutzergast" V6 canvas animation studio
(`main.js`) by Finn. Teaching helpers, the narration-timing API and the harness were added for
this project.

## Natural Earth
`vtma/engines/canvas_runtime/coastlines.js` contains coastline data derived from Natural Earth
(https://www.naturalearthdata.com/), which is in the public domain.

## Manim Community and matplotlib
The Chalkboard engine runs on Manim Community Edition (MIT License), installed as a dependency.
When LaTeX is not installed, formulas are laid out with matplotlib's mathtext (matplotlib License,
installed as a dependency) using the Computer Modern fonts that ship with matplotlib.

## Fonts (SIL Open Font License 1.1)
- `vtma/engines/manim_runtime/fonts/` holds CMU Serif (Computer Modern Unicode, by Andrey V. Panov,
  after Donald E. Knuth's Computer Modern) in regular, bold and italic. Licence and copyright
  notices: `vtma/engines/manim_runtime/fonts/OFL.txt`.
- `vtma/engines/canvas_runtime/fonts/` holds Montserrat (Copyright 2011 The Montserrat Project
  Authors) in weights 600 to 900. Licence: `vtma/engines/canvas_runtime/fonts/OFL.txt`.
- `vtma/web/fonts/` holds Instrument Sans (Copyright 2022 The Instrument Sans Project Authors), used by the web app.
  Licence: `vtma/web/fonts/OFL.txt`.
The fonts are unmodified and are not sold on their own.

## Web app styles and icons
`vtma/web/app.css` is compiled with Tailwind CSS (MIT License, Copyright Tailwind Labs, Inc.) and contains its base styles.
The icons in `vtma/web/js/icons.js` are from Lucide (https://lucide.dev), ISC License, Copyright Lucide Icons and Contributors;
some of them derive from Feather (MIT License, Copyright 2013-present Cole Bemis).

## Voice models
Local voice engines (Chatterbox, F5-TTS, Qwen3-TTS, Kokoro) are downloaded by the user at setup
time under their own licences; none are bundled. Check each model's licence before commercial use.
