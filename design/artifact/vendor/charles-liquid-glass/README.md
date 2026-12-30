# Vendored: charles-liquid-glass

Source: https://github.com/LemonFace0309/charles-skills (MIT, Copyright (c) 2026 Charles Liu)
Path: `skills/drops/charles-liquid-glass/kit/`

Files fetched 2026-12-30:
- `liquid-glass.js` — WebGL 2 liquid-glass tile (prism, dome, crystal, frost), draggable press/lift/tilt motion.
- `liquid-glass.d.ts` — TypeScript types.
- `frost.css` — CSS frost veil for live UI: 4.1% blur, white rim, two inner lips, two soft shadows.
- `LICENSE` — MIT licence.

Used in `index.html`:
- `.liquid-stage[data-glass="crystal"]` — draggable crystal lens over the state board.
- `.frost-card.liquid-frost` — frost veil card using `frost.css` directly.
- The notch surface adopts the kit's measured frost rim/lips/blur formula in `app.css`.
