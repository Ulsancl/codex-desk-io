# Draw a local SVG

Use Node.js 20 or newer. Work outside the installed skill folder. Set $scripts to the absolute path of its scripts directory and run

```sh
node "$scripts/draw.mjs" create plan.json picture.svg
```

Pass the path to the installed script when working in another directory. Paths are relative to the working directory. Use a new output name in an existing, trusted local folder. The command validates the plan before creating the file and refuses to replace an existing file. It does not launch an app or fetch assets.

## Example plan

Save this as UTF-8 JSON. The origin is at the top left. The x coordinate increases to the right and y increases downward. Shapes paint in array order, with the last shape in front.

```json
{
  "width": 480,
  "height": 280,
  "title": "아침 바다",
  "description": "주황색 해와 잔잔한 바다",
  "background": "#FAF0DB",
  "shapes": [
    {"type":"circle","cx":338,"cy":152,"r":72,"fill":"#F37A4B"},
    {"type":"path","d":"M0 160 Q120 130 240 160 T480 160 V280 H0 Z","fill":"#246C71"},
    {"type":"text","x":32,"y":80,"text":"아침 바다","fontSize":36,"fontFamily":"Malgun Gothic, sans-serif","fill":"#163F40"}
  ]
}
```

## Allowed fields

The root requires numeric `width` and `height` from 1 through 32768 and an array of up to 10,000 `shapes`. Optional `title` and `description` provide document metadata. Use a `background` color or omit it for transparency. The CLI accepts a regular JSON file up to 4 MiB.

| `type` | Required fields | Extra options |
| --- | --- | --- |
| `rect` | `x`, `y`, `width`, `height` | `rx`, `ry` for rounded corners |
| `circle` | `cx`, `cy`, `r` | |
| `ellipse` | `cx`, `cy`, `rx`, `ry` | |
| `line` | `x1`, `y1`, `x2`, `y2` | |
| `polyline` | `points` as an array of at least two `[x,y]` pairs | |
| `polygon` | `points` as an array of at least three `[x,y]` pairs | |
| `path` | `d` starting with `M` or `m` | |
| `text` | `x`, `y`, `text` as a string | `fontSize`, `fontFamily`, `fontWeight` (1–1000), `letterSpacing`, `anchor` (`start`, `middle`, `end`) |

Use finite JSON numbers within ±1,000,000 for coordinates. Sizes and radii must be nonnegative. All shapes accept the following options.

- `fill` and `stroke` accept `#RGB`, `#RRGGBB` or `none`. SVG defaults to black fill and no stroke. Set a stroke for lines and `fill` to `none` for open curves.
- `strokeWidth` is nonnegative. `lineCap` accepts `butt`, `square` or `round`. `lineJoin` accepts `miter`, `round` or `bevel`.
- `opacity` ranges from 0 to 1.

Path data supports absolute and relative `M L H V C S Q T A Z` commands and repeated coordinate groups. Separate arc flags with spaces. Use at most 65,536 characters per path.

Text uses a single baseline at `y`. Use separate shapes for multiple lines. Font families are comma-separated local names using letters, marks, numbers, spaces, underscores or hyphens. Include a generic fallback. Check Korean glyphs, spacing and clipping in the intended viewer because fonts are not embedded.

Unknown fields, raw markup as elements, styles, links and external resources are unsupported. Text is escaped as literal XML content. For programmatic use, import `renderSvg(plan)` from `scripts/draw.mjs` to validate a parsed plan and return an SVG string without writing a file.

## Repository check

From the source checkout root, run the tests and preview the full example with a fresh output name.

```sh
node --test tests/draw.test.mjs
node skills/jarvis-io/scripts/draw.mjs create examples/drawing.json drawing.svg
```

Expect a 1200 × 800 landscape with the heading “물빛의 아침”, a coral sun, overlapping hills and a sailboat. Check that the title renders completely and that the sails sit above the hull.
