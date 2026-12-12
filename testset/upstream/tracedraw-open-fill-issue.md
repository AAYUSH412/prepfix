<!-- Posted 2026-12-11 as https://github.com/tracedraw/tracedraw/issues/5890  — fixed upstream in v0.60.1 (released 2026-12-12) -->

**Title:** PDF import: a filled path without a closing `h` loses its fill when saved as .cdr

### What happened

In PDF, a fill closes open subpaths by itself. ISO 32000-1:2008 says, under the `f` operator (8.5.3, Table 60): "Any subpaths that are open shall be implicitly closed before being filled." So `20 20 m 90 20 l 55 90 l f`, with no `h`, is a filled triangle. TraceDraw draws it filled after opening the PDF. **Saved as .cdr, though, it becomes an open curve with no fill**, and the shape disappears.

- The same triangle with `h` before `f` comes through filled.
- The same open shape coming from **SVG** (`<path d="M20 90 L90 90 L55 20" fill="#0000ff"/>`, no `Z`) also keeps its fill in the .cdr. So only the PDF import path is affected.

**How I hit it:** Ghostscript's `pdfwrite -dNoOutputFonts` (text to curves) writes many glyph outlines this way. On one real card, 336 of 1,906 filled shapes on page 1 lost their fill in the .cdr, including a whole Devanagari heading. Every PDF viewer, and TraceDraw's own PNG export of the PDF, shows them filled (I did not check the canvas).

| Same PDF (`open-fill.pdf` below) | Open triangle (no `h`) | Closed triangle (`h`) |
|---|---|---|
| `convert open-fill.pdf out.png` | filled blue ✓ | filled red ✓ |
| `convert open-fill.pdf out.cdr`, then the .cdr to PNG | **white: fill lost** | filled red ✓ |
| `convert out.cdr out.svg` | **`fill="none"`** | `fill="#ff0000"` |

**Expected:** a subpath that a PDF fill closes comes in **closed** (or at least filled), the way SVG import already does it, so it keeps its fill in the .cdr.

### Steps to repeat it

1. Make a one-page PDF whose content stream is:
   ```
   0 0 1 rg
   20 20 m 90 20 l 55 90 l f
   1 0 0 rg
   110 20 m 180 20 l 145 90 l h f
   ```
   (page 200 × 110 pt; for example with pikepdf: `page.obj.Contents = pdf.make_stream(content)`).
2. Run `TRACEDRAW_CDR_VERSION=24 tracedraw-cli convert open-fill.pdf out.cdr`.
3. Run `tracedraw-cli convert out.cdr out.svg`. The blue triangle has `fill="none"`, and out.png shows only the red one.

I worked around it by adding `h` before every fill in the PDF before converting. The rendering is identical, and every shape stays filled in the .cdr.

### Where

macOS (Apple silicon), `tracedraw-cli`.

### TraceDraw version

0.60.0, built from source (Rust 1.100.1). It happens the same in 0.54.0.

### Before sending

- [x] This issue is about one problem only.
- [x] It still happens in the latest release.
