"""Build self-contained SVG assets from the editable mark and local HK fonts.

Run with a Python environment containing fonttools and uharfbuzz.
Dependencies: fonttools, uharfbuzz. Font licence: src/ontoreview_web/landing/assets/font-license.txt.
"""

from math import sqrt
from pathlib import Path

import uharfbuzz as hb
from fontTools.pens.svgPathPen import SVGPathPen
from fontTools.pens.transformPen import TransformPen
from fontTools.ttLib import TTFont

ROOT = Path(__file__).resolve().parents[1]
ASSETS = ROOT / "src/ontoreview_web/landing/assets"

DEFS = """<defs>
    <linearGradient id="brand-blue" x1="8" y1="8" x2="56" y2="58" gradientUnits="userSpaceOnUse">
      <stop stop-color="#139FF0"/>
      <stop offset=".52" stop-color="#2F4FD8"/>
      <stop offset="1" stop-color="#6144DF"/>
    </linearGradient>
  </defs>"""
HEXAGON = """<path d="M28 3.3a8 8 0 0 1 8 0l20 11.55a8 8 0 0 1 4 6.93v20.44a8 8 0 0 1-4 6.93L36 60.7a8 8 0 0 1-8 0L8 49.15a8 8 0 0 1-4-6.93V21.78a8 8 0 0 1 4-6.93Z" fill="url(#brand-blue)"/>"""
# Uniform graph nodes and equal centre-to-centre connections give equal visible edges.
# The document, left graph nodes and review badge each sit about 6.8 units inside
# their nearest hexagon edge. The graph is optically shifted right and down
# to align its lower nodes with the review check, retaining equal edge lengths.
GRAPH_EDGE = 7 * sqrt(2)
GRAPH_LEAF_Y = 31.5 + GRAPH_EDGE
SYMBOLS = f'''<g fill="none" stroke="#fff" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">
    <path d="M30.5 14.8h10l7 7v9.7"/>
    <path d="M40.5 14.8v7h7M33 25.8h8.5M35 30.5h3.5"/>
  </g>
  <g transform="translate(1.2 1.5)">
    <path d="M20.1 24.5 13.1 31.5v{GRAPH_EDGE:.6f}M20.1 24.5l7 7v{GRAPH_EDGE:.6f}" fill="none" stroke="#fff" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"/>
    <g fill="#fff">
      <circle cx="20.1" cy="24.5" r="2.3"/>
      <circle cx="13.1" cy="31.5" r="2.3"/>
      <circle cx="27.1" cy="31.5" r="2.3"/>
      <circle cx="13.1" cy="{GRAPH_LEAF_Y:.6f}" r="2.3"/>
      <circle cx="27.1" cy="{GRAPH_LEAF_Y:.6f}" r="2.3"/>
    </g>
  </g>
  <circle cx="43.5" cy="41" r="6.5" fill="#fff"/>
  <path d="m40.45 41 2.05 2.1 4.2-4.35" fill="none" stroke="#414DD6" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"/>'''


def outline(text, filename, size, x, baseline, tracking=0):
    """Use HarfBuzz kerning and convert the positioned glyphs to SVG paths."""
    data = (ASSETS / filename).read_bytes()
    face = hb.Face(data)
    font = hb.Font(face)
    buf = hb.Buffer()
    buf.add_str(text)
    buf.guess_segment_properties()
    hb.shape(font, buf)
    tt = TTFont(ASSETS / filename)
    glyphs = tt.getGlyphSet()
    order = tt.getGlyphOrder()
    scale = size / face.upem
    pen = SVGPathPen(
        glyphs,
        ntos=lambda n: (
            str(round(n, 3)).rstrip("0").rstrip(".")
            if "." in str(round(n, 3))
            else str(round(n, 3))
        ),
    )
    for info, pos in zip(buf.glyph_infos, buf.glyph_positions):
        glyphs[order[info.codepoint]].draw(
            TransformPen(
                pen,
                (
                    scale,
                    0,
                    0,
                    -scale,
                    x + pos.x_offset * scale,
                    baseline - pos.y_offset * scale,
                ),
            )
        )
        x += pos.x_advance * scale + tracking
    return pen.getCommands()


wordmark = outline("OntoReview", "hk-bold.otf", 28, 63, 36.5, -0.45)

for variant, ink in (("light", "#101D35"), ("dark", "#F4F7FF")):
    (
        ASSETS / f"logo-{variant}.svg"
    ).write_text(f'''<svg xmlns="http://www.w3.org/2000/svg" width="216" height="56" viewBox="0 0 216 56" role="img" aria-labelledby="logo-title logo-description">
  <title id="logo-title">OntoReview</title>
  <desc id="logo-description">A blue hexagon with connected ontology nodes, a document and a review check.</desc>
  {DEFS}
  <g transform="scale(.875)">{HEXAGON}{SYMBOLS}</g>
  <g fill="{ink}" aria-hidden="true"><path d="{wordmark}"/></g>
</svg>
''')

(
    ASSETS / "icon.svg"
).write_text(f"""<svg xmlns="http://www.w3.org/2000/svg" width="64" height="64" viewBox="0 0 64 64" role="img" aria-labelledby="mark-title">
  <title id="mark-title">OntoReview</title>
  {DEFS}
  {HEXAGON}
  {SYMBOLS}
</svg>
""")

# The 16px mark retains the ontology and review motifs without document microdetail.
(ASSETS / "favicon.svg").write_text(f"""<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64">
  <title>OntoReview</title>{DEFS}{HEXAGON}
  <path d="m27 19-12 17 12 13m0-30 20 17" fill="none" stroke="#fff" stroke-width="4" stroke-linecap="round" stroke-linejoin="round"/>
  <g fill="#fff"><circle cx="27" cy="19" r="5"/><circle cx="15" cy="36" r="4.5"/><circle cx="27" cy="49" r="4.5"/><circle cx="46" cy="38" r="10"/></g>
  <path d="m41.5 38 3 3 6-6.5" fill="none" stroke="#414DD6" stroke-width="3" stroke-linecap="round" stroke-linejoin="round"/>
</svg>
""")

# Keep editable typography beside the portable outlined deliverables.
(
    ROOT / "docs/brand/logo-editable.svg"
).write_text(f"""<svg xmlns="http://www.w3.org/2000/svg" width="216" height="56" viewBox="0 0 216 56">
  <title>OntoReview, editable typography</title>
  <style>@font-face{{font-family:HK;src:url('../../src/ontoreview_web/landing/assets/hk-bold.otf');font-weight:700}}</style>
  {DEFS}<g transform="scale(.875)">{HEXAGON}{SYMBOLS}</g>
  <text x="63" y="36.5" font-family="HK, sans-serif" font-size="28" font-weight="700" letter-spacing="-.45" fill="#101D35">OntoReview</text>
</svg>
""")
print("Generated light and dark logo SVGs, main mark, favicon and editable source.")

# A reversed mark for the blue get-started section.
white_hexagon = HEXAGON.replace('url(#brand-blue)', '#fff')
white_symbols = SYMBOLS.replace('#fff', '#2f4fd8').replace('#414DD6', '#fff')
(ASSETS / "icon-white.svg").write_text(f'''<svg xmlns="http://www.w3.org/2000/svg" width="64" height="64" viewBox="0 0 64 64" role="img" aria-label="OntoReview">{white_hexagon}{white_symbols}</svg>
''')
