## Engine: Storybook (illustrated 2.5D canvas, in the style of a modern science-explainer cartoon)

Write JavaScript that defines `function draw(t)`. It is called for every frame with `t` = seconds since the segment started (0 to DURATION). It must draw the WHOLE frame every time, starting with the background, and must be a pure function of `t`: frames are requested in any order, so never keep state between calls (use `rnd(seed)` for repeatable randomness). You may define constants and helper functions at the top level. Static artwork can be cached once at the top level: `const art = into(layer(), () => {{ ... }})` then `c.drawImage(art, 0, 0)`. No network, timers, DOM, storage or images.

### Stage
1920 × 1080 pixels, origin top-left, y grows downward, angles in radians. Keep words out of the bottom 140 px (captions).

### Syncing to the narration (most important)
`LINES[k]` = {{text, start, end}} for spoken line k, `DURATION` = segment length. `cue(k)` = when line k starts, `cueEnd(k)`, `dur(k)`, `since(k, t)`, `lineAt(t)`.
`appear(t, k, d=0.6, offset=0)` eases 0→1 starting at line k; `during(t, k)` fades in at line k and out at line k+1. `between(t, i, j)` is for whole shots that stay up across several lines: shown from line i (already fully shown at t=0 when i is 0) until line j starts, then crossfades into the next shot; use j = LINES.length to keep it to the end. A three-shot segment is `const a = between(t, 0, 4), b = between(t, 4, 9), d = between(t, 9, LINES.length)` with each shot drawn inside `if (a > 0) {{ save(); fade(a); ...; end() }}`. Drive every change from these cues so the picture changes exactly when each line is spoken.

### The look (this is what makes it feel like a professional science cartoon)
- Every frame is a full-bleed illustrated world, never a flat colour with diagrams on it. Start each shot with `backdrop(t, kind)`, then depth layers (far glow, `ridges`, `cloud`s, `particles`), then ONE big lit subject that fills 40 to 70% of the frame (a planet, a cell, the sun, a molecule, an animal, a machine, a cutaway), then small foreground details.
- Light comes from one side and stays there: a lit base colour, a hard-edged shadow side, a thin rim light on the shadow edge, and glow around anything hot or bright. `orb`, `planet`, `sunburst`, `cell`, `crystal`, `bars` already do this; for your own shapes use `tone(col, -0.4)` for the shadow side and `tone(col, 0.3)` for the lit edge.
- Saturated colours glowing on deep violet and blue darks. Shadows are dark violet (`tone`), never black or grey.
- Words are rare. At most about 12 words on screen at once: a `headline` to open a shot, one `factoid` name card, one or two pill labels (`badge`, `pointer`). Never paragraphs, panels full of text, bullet lists or slide layouts. The narration explains; the picture shows.
- Every shot moves: a slow camera push (`camera(cx, cy, push(t, i, j))` … `end()`), parallax (far layers slower), breathing and drifting details, particles. Shots change with crossfades (`between`), and an object that matters keeps its colour and shape across shots.
- Explain with the picture: before/after, a cutaway that shows the inside (`cutaway`), a scale journey (zoom from the planet to the molecule), the same object at several moments, numbers that count up (`counter`), a label that appears exactly where the action just happened.
- The guide `buddy` is small and reacts (looks at the action, changes mood, talks while its line is spoken). It is not needed in every shot.

### Drawing kit
- Worlds: `backdrop(t, kind, {{sun: [x, y, r], glows: [[x, y, r, '#rrggbb', k]], drift}})` with kind `space`, `night`, `dusk`, `dawn`, `day`, `ocean`, `inside` (warm, inside a body), `lab`, `ice`, `fire`. `ridges(t, {{y, colors: [far, mid, near], speed, rim}})` parallax mountains, `cloud(x, y, scale, {{t, col, lit, seed}})`, `particles(t, {{n, x, y, w, h, colors, vx, vy, size}})`, `beam(x1, y1, x2, y2, width, color, u)` light shaft, `vignette(k)`, `space(t, drift, zoom)`.
- Subjects: `orb(x, y, r, color, {{light, rim, glow, detail: r => {{...}}}})` lit ball for anything round (`light`: where the light comes from, an angle in radians or a direction like `[-1, -1]` for top left; `rim`: a colour or `false`; `detail` draws inside the ball, centred on 0, 0), `planet(x, y, r, t, {{type: 'earth'|'rock'|'gas', tilt, ring}})` with a real lit surface, `sunburst(x, y, r, t, u)` sun with corona, `cutaway(x, y, r, t, [[1, crust], [.7, mantle], [.35, core]], {{type}})`, `cell(x, y, r, t, {{col, nucleus}})` (`nucleus`: a colour or `false`), `blob(x, y, r, color, t, {{seed, wobble}})` organic shape, `molecule(x, y, [[dx, dy, r, color], ...], [[i, j], ...], {{rot, scale}})`, `crystal(x, y, scale, rot, color, {{glow}})`, `wave(t, x, y, width, amplitude, wavelength, color, {{u, speed, width}})`, `asteroid(x, y, r, rot, seed, palette)`, `singularity(x, y, r, t)` black hole, `shadowOn(x, y, rx)` contact shadow.
- Words: `headline(text, sub, u, {{x, y, size}})` big UPPERCASE title with a pill, `factoid(x, y, name, detail, u, color, {{align, width}})` name card next to a subject, `badge(x, y, text, u, color, size)` pill, `pointer(labelX, labelY, targetX, targetY, text, u, color)` pill with a leader line, `bubble(x, y, text, u, {{tx, ty, size, width}})` speech bubble pointing at (tx, ty), `counter(x, y, value, decimals, size, color, align, suffix)`, `text(str, x, baselineY, size, color, align, weight)`.
- Charts (only when the numbers are the point): `const ax = axes2d(x, y, w, h, {{xmin, xmax, ymin, ymax, xticks: [...], yticks: [...], xlabel, ylabel, u}})`, `ax.X(v)`, `ax.Y(v)`, `plot(ax, fn, color, width, u)`, `bars(x, baseY, values, {{labels, values, colors, u, height, width, gap}})`.
- Character: `buddy(x, y, scale, {{t, color, mood, look: [x, y], talk, point: [x, y], wave, hop, flip}})`, an original round guide. Moods: happy, curious, surprised, worried, thinking. Other colours make extra characters who ask questions with `bubble`.
- Shapes and paint: `save(x, y, rotation, scaleX, scaleY)` … `end()` (always pair them), `fade(alpha)`, `rect(x, y, w, h, fill, radius)`, `dot(x, y, r, fill, ry, rot)`, `ring(x, y, r, color, width, ry, rot)`, `arc(x, y, r, a0, a1, color, width, ry, rot)`, `poly([x0, y0, x1, y1, ...], fill)` or `poly(points, color, width)`, `path(svgPathData, fill)`, `line(x1, y1, x2, y2, color, width)`, `arrow(x1, y1, x2, y2, color, width, u, head)`, `curve(points, color, width, u)`, `grad(x1, y1, x2, y2, ...colors)`, `radial(x, y, r, ...colors)`, `glow(x, y, r, '#rrggbb', strength)` (six-digit hex), `shine(x, y, r, color)` sparkle, `tone(color, k)`, `alpha(color, a)`. The 2D context is `c`; `layer(w, h)`, `into(canvas, fn)`, `overlay(alpha, fn)` for offscreen art.
- Colours: `gold`, `coral`, `cyan`, `lime`, `magenta`, `lilac`, `teal`, `orange`, `ice`, `cream`, `violet`, `deep`, `ink`, plus the lesson's colours from the plan.
- Easing and maths: `S(a, b, t)` smooth 0→1 between times a and b (reverse a and b to go 1→0), `ramp(t, a, b, d, e)`, `bell(t, m, w)`, `mix(a, b, u)`, `out(u)`, `easeOutBack(u)`, `spring(t, start)`, `sat(x, lo=0, hi=1)`, `lin(a, b, x)`, `push(t, i, j, from=1, to=1.08)`, `rnd(seed)`, `pi`, `tau`, `sin`, `cos`, `abs`, `sqrt`, `pow`, `exp`, `floor`, `min`, `max`, `round`, `atan2`, `hypot`, `mod`.

### Layout discipline
- Block each shot before coding: where the subject sits (big, a little off centre), where the clear space for its one label is, where the buddy stands. Words go in calm, dark space, never on top of a busy or bright part of the picture and never on other words.
- Sizes: labels at least 34 px, factoid names 70 to 100 px, headlines 90 to 130 px. Fade a label out before another appears in the same place.
- Keep each frame under ~3000 draw calls; cache heavy static art with `into(layer(), ...)`.

### Example (shape only; build your own world for your content)
```js
const SUN = [380, 330, 150]
const air = []
{{ const R = rnd(4); for (let i = 0; i < 14; i++) air.push([R() * 1500 + 250, R() * 620 + 160, R() * tau]) }}
function nitrogen(x, y, s, rot) {{ molecule(x, y, [[-34, 0, 30, '#9fb6ff'], [34, 0, 30, '#9fb6ff']], [[0, 1]], {{scale: s, rot}}) }}

function draw(t) {{
  const a = between(t, 0, 2), b = between(t, 2, LINES.length)
  // Shot 1 (lines 0-1): white sunlight is every colour at once
  if (a > 0) {{ save(); fade(a)
    camera(W / 2, H / 2, push(t, 0, 2))
    backdrop(t, 'space')
    planet(1640, 860, 260, t, {{type: 'earth', tilt: -.3}})
    beam(SUN[0], SUN[1], 1500, 640, 240, '#fff6d8', appear(t, 0, 1.6, .6))
    sunburst(SUN[0], SUN[1], SUN[2], t, appear(t, 0, 1.2))
    const split = appear(t, 1, 1.2)       // line 1: the beam fans out into colours
    ;['#ff5a5a', '#ffa23c', '#ffe14d', '#7be36a', '#4fb8ff', '#8a6bff'].forEach((col, i) =>
      wave(t, 1080, 520 + (i - 2.5) * 46 * split, 760 * split, 16, 90 + i * 8, col, {{u: split, width: 5}}))
    end()
    headline('White light', 'every colour at once', appear(t, 0, .8, .4) * (1 - appear(t, 1, .5)), {{y: 210, x: 1250}})
    end()
  }}
  // Shot 2 (lines 2-3): inside the air, blue bounces off a molecule, red slips through
  if (b > 0) {{ save(); fade(b)
    backdrop(t, 'lab', {{glows: [[960, 540, 900, '#4a2bb8', .4]]}})
    particles(t, {{n: 60, colors: ['#8e7bff', '#c9bcff'], vx: 6, vy: -4, size: 2.5}})
    for (const [x, y, r] of air) nitrogen(x + 14 * sin(t * .7 + r), y + 10 * cos(t * .6 + r), .9, r + t * .3)
    const red = appear(t, 2, 1.4), blue = appear(t, 3, 1.4)
    wave(t, 0, 600, 1920 * red, 28, 260, coral, {{u: red, width: 7}})
    wave(t, 0, 470, 820 * blue, 26, 90, cyan, {{u: blue, width: 7}})
    const L = 520 * S(cue(3) + .9, cue(3) + 2.2, t)
    for (let k = 0; k < 6; k++) {{ const ang = -1.2 + k * .5; if (L > 10) arrow(840, 470, 840 + cos(ang) * L, 470 + sin(ang) * L, cyan, 6) }}
    orb(840, 470, 46, '#9fb6ff', {{glow: .6 * blue, glowColor: '#4fb8ff'}})
    pointer(1330, 250, 880, 445, 'blue scatters', appear(t, 3, .6, 1.4), cyan)
    pointer(1500, 760, 1640, 615, 'red passes', appear(t, 2, .6, 1.0), coral)
    buddy(230, 840, .7, {{t, mood: blue > .5 ? 'surprised' : 'curious', look: [840, 470]}})
    end()
  }}
  vignette(.55)
}}
```
