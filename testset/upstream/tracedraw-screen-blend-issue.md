<!-- Posted 2026-12-11 as https://github.com/tracedraw/tracedraw/issues/5887  — fixed upstream in v0.60.1 (released 2026-12-12) -->

**Title:** Screen blend mode on SVG/PDF import: the part of the object over the empty page disappears

### What happened

Since 0.60.0, SVG and PDF import keep an object's blend mode. For **Screen**, the part of the object that lies over the **empty page** disappears (it is drawn white). Only the part over another object shows, and that part is correct.

A red square with a blue square on top, the blue square set to `mix-blend-mode: screen`. Pixel colours in the exported PNG:

| Renderer | Blue square, over the empty page | Overlap | Red square alone |
|---|---|---|---|
| Chrome (reference) | `0,0,255` blue | `255,0,255` magenta | `255,0,0` |
| TraceDraw **0.54.0** | `0,0,255` blue | `0,0,255` (blend ignored) | `255,0,0` |
| TraceDraw **0.60.0** | **`255,255,255` white: missing** | `255,0,255` magenta ✓ | `255,0,0` |

**Expected:** the part over nothing shows unchanged. In SVG and PDF the page is a transparent backdrop, so screen over nothing leaves the colour as it is. Chrome draws it that way, and so do Ghostscript (`png16m`) and Poppler (`pdftoppm`) for the same drawing as a PDF with `/BM /Screen`. **Actual:** it looks blended with the white page, and screen over white is white.

The same happens with a PDF graphics state `/BM /Screen /ca 0.7`. With the blue square at 70%:
- Ghostscript and Poppler give `76,76,255` over the empty page.
- 0.60.0 gives `255,255,255`.

The object is still in the document: `info` counts 3 objects, and the SVG export keeps it. Only the drawing is wrong.

### Steps to repeat it

1. Save this as `screen.svg`:
   ```svg
   <svg xmlns="http://www.w3.org/2000/svg" width="200" height="200" viewBox="0 0 200 200">
     <rect x="20" y="20" width="100" height="100" fill="#ff0000"/>
     <rect x="80" y="80" width="100" height="100" fill="#0000ff" style="mix-blend-mode:screen"/>
   </svg>
   ```
2. Run `tracedraw-cli convert screen.svg screen.png`.
3. In `screen.png`, the blue square's lower-right part (over the empty page) is white. It should be blue.

I tested only through `tracedraw-cli convert` (to PNG, and to `.cdr` version 24 and back to PNG). I haven't checked the canvas.

### Where

macOS (Apple silicon), `tracedraw-cli`.

### TraceDraw version

0.60.0, built from source (`cargo build --release -p tracedraw-cli`, Rust 1.100.1). 0.54.0 (the release app) does not lose the shape, but it ignores the blend.

### Before sending

- [x] This issue is about one problem only.
- [x] It still happens in the latest release.
