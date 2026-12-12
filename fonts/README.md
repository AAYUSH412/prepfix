# fonts/

Put font files (`.ttf`, `.otf`) here when a customer PDF uses a font that isn't inside the PDF.

The fixer's report names the missing font and links to gujaratifontstyle.com:
- **Font library:** `https://gujaratifontstyle.com/search-fonts/?search=WORD`
- **Community uploads:** `https://gujaratifontstyle.com/uploads/?search=WORD`

**How to use it:**
1. Download the font and copy it into this folder. Installing it on the computer (Font Book on Mac, right-click → Install on Windows) also works.
2. Press **Fix again** on the page. Ghostscript reads this folder (`-sFONTPATH`), so both output files come out with the right letters.

**Matching:**
- Matching uses the name **inside** the font file (its PostScript name), not the file name. For example, `SHREE7.TTF` from the site is internally `SHREE_GUJ_OTF_0768`.
- If the PDF asks for a different internal name, the font won't match. In that case the report keeps saying "not on this computer".

Font files are not committed to any repository, because they belong to their makers.
