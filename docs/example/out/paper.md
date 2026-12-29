# How Long Does Tea Stay Warm?

> **Extraction note:** Sections labelled "(written during extraction, not paper text)", "*Explanation added during extraction*", figure transcriptions, and `> **Extraction note:**` callouts are extractor-generated aids or measurements, not statements by the paper's authors. Do not cite extractor-computed values as results reported by the paper.

**Source:** `paper.pdf` · 1 PDF pages

**Author block as printed (from page 1 of the PDF):**

> EXAMPLE PAGE. Written for the paper-extract README. The measurements are invented.  
> An example paper with three cups

*Extracted by the PDF route: arXiv has no TeX source for this paper, so every word below comes from the PDF text layer as printed. Equations: no LaTeX engine (disabled (PAPER_EXTRACT_DOCLING=off)); 1 display is printed from where the PDF draws its glyphs (structure inferred from positions).*

## Abstract

We pour tea at 90 degrees into three cups and follow it for one hour in a room at 20 degrees. The steel cup keeps the tea above 60 degrees for the whole hour. The glass cup falls below 60 degrees within 20 minutes.

## 1 Method

Each cup holds 250 ml. A probe in the middle of the cup reads the temperature every 10 minutes. We describe the cooling with

**Eq. (1).**

```text
T(t) = T_r + (T_0 − T_r)e^{−kt} (1)
```

*Automatic rendering: the glyphs the PDF prints, placed by where it draws them: scripts (_ ^), limits, fractions ((a)/(b)), radicals (√) and stacked cases ({ row ; row }) are inferred from glyph positions and sizes, not read from a source; its letters, digits and operators match the printed glyphs (check the structure against the crop). Not engine LaTeX: there is no LaTeX proposal for this display. Crop: `equations/eq1.png`.*

where Tr is the temperature of the room, T0 is the temperature at the start and k is the cooling rate of the cup.

## 2 Results

Figure 1 shows the three curves. Table 1 gives the rate for each cup and the time until the tea reaches 60 degrees.

**Figure 1.** Temperature of the tea in each cup over one hour.

*Printed label: "Figure 1". Image: `figures/fig1.png` (page 1 of the PDF, cropped). Measured values: `charts/fig1.csv`. The transcription below was written during extraction; it is not text from the paper.*

> **Extraction note:** no transcription written for this figure yet.

Text printed inside the figure, machine-extracted from the PDF text layer in block order (positions and meaning not interpreted):

- 0
- 10
- 20
- 30
- 40
- 50
- 60
- 20
- 40
- 60
- 80
- 100
- Time (minutes)
- Temperature (°C)
- Glass
- Stoneware
- Steel

**Table 1.** Cooling rate and time to 60 degrees.

*Printed label: "Table 1".*

| Cup | Hourly rate | Minutes to 60 °C |
|---|---|---|
| Glass | 1.88 | 18 |
| Stoneware | 1.12 | 30 |
| Steel | 0.38 | 88 |

*Data: `tables/table01.csv`*
