# Third-party software

The fixer uses these programs and libraries. None of them are copied into this repository except the Google Sans Flex font files. Each one keeps its own license.

| Part | Used for | License | Source |
|---|---|---|---|
| Ghostscript | Rewriting PDFs, text to curves, transparency flattening | AGPL-3.0 (or a commercial license from Artifex) | https://ghostscript.com |
| TraceDraw (`tracedraw-cli`) | Writing `.cdr` files | MIT or Apache-2.0 | https://github.com/tracedraw/tracedraw |
| potrace | Tracing black-and-white pictures into curves | GPL-2.0-or-later | https://potrace.sourceforge.net |
| pikepdf / qpdf | Opening, decrypting and repairing PDFs | MPL-2.0 / Apache-2.0 | https://github.com/pikepdf/pikepdf |
| pypdfium2 / PDFium | Rendering pages to check them | Apache-2.0 or BSD-3-Clause | https://github.com/pypdfium2-team/pypdfium2 |
| Pillow | Comparing page pictures | MIT-CMU (HPND) | https://python-pillow.org |
| MCP Python SDK | The agent (MCP) server | MIT | https://github.com/modelcontextprotocol/python-sdk |
| Google Sans Flex | The page's font (bundled in `prepfix/static/fonts/`) | SIL OFL 1.1 (`OFL-google-sans-flex.txt`) | https://github.com/googlefonts/googlesans-flex |

If you give someone a copy of this program together with Ghostscript and potrace, their licenses (AGPL and GPL) require that you also offer them the source code. That means this repository's code, plus the Ghostscript source for the version you ship (from https://ghostscript.com/releases/) and the potrace source (https://potrace.sourceforge.net/#downloading).
