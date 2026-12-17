# prepfix

Customer PDFs that won't open right in **CorelDRAW**? Drop them in. The fixer repairs each file and gives you **one PDF** that CorelDRAW opens right, plus a `.cdr`. Every page is checked against the original.

It runs **on your own computer**. Nothing is uploaded.

Built for print designers who receive customer files, including Gujarati wedding cards. It is free for anyone to use and change (AGPL-3.0).

| You get | What it is |
|---|---|
| `name-fixed.pdf` | PDF 1.3. Always opens right in CorelDRAW. Text becomes curves, and a page with transparency becomes one picture. |
| `name.cdr` | A CorelDRAW file, version 24 (CorelDRAW 2022/2023), made with [TraceDraw](https://github.com/tracedraw/tracedraw). On by default in the app; `--cdr` on the command line. |

**Black-and-white pictures too** (the **B/W to CDR** tab, or `prepfix logo.png`): clipart, line art, a logo or a scan becomes pure black curves:

| You get | What it is |
|---|---|
| `name.cdr` | CorelDRAW file, version 15: opens in CorelDRAW X5 and every newer one |
| `name.pdf` | the same curves as a PDF (no picture inside) |
| `name.png` | transparent, 2000 px on the long edge |

You pick the **line thickness** from 8 small previews (thin to thick), and the files are made again. **Uneven light** handles a phone photo with shadows; **Simpler shapes** gives fewer nodes. Traced with [potrace](https://potrace.sourceforge.net). A colour picture becomes black only, with a note. Nothing is ever recoloured or turned into a coloured vector.

Need to change the wording? Turn on **Keep text editable** (`--editable`). You then get `name-editable.pdf` instead: PDF 1.4 with real text (the fonts must be installed). The `.cdr` keeps its text editable too when the file has no transparency. With transparency it is made from the flattened version, because a CDR made from a file with blends loses them.

## What it fixes

- **Transparency, soft masks and blend modes** (black boxes, missing objects): flattened in the PDF.
- **Fonts not inside the PDF.** It names the font and links to [gujaratifontstyle.com](https://gujaratifontstyle.com) to find it. Put the font in `fonts/` and fix again. It never packs a wrong look-alike font under the real name.
- **Letters that come out empty in CorelDRAW** (unclosed outlines): closed so they fill.
- **Locked files:**
  - a permissions-only password is removed;
  - an open password is asked for.
- **Damaged structure** (broken xref): rebuilt.
- **Half-downloaded files:** detected, with a message to ask the customer to send the file again.
- **Pages over 200 inches:** scaled down, and the scale is reported.
- **Huge images:** down-sampled to 300 dpi.
- **Illustrator's private data:** removed.
- **AI and EPS files:** converted first.
- **Images saved with a `.pdf` name** (WebP, PNG, JPEG): detected and traced like a picture.
- **A PDF that is only one photo** (macOS Preview, WhatsApp): no longer hangs. On the B/W tab (or with `--trace`) it is traced like a picture.

## Desktop app (Mac and Windows)

The easiest way: one app with everything inside (Ghostscript, TraceDraw, potrace, Python). Results save to
Downloads (or a folder you pick), and **Open in CorelDRAW** opens the `.cdr` directly.

**Download:** [latest release](https://github.com/AAYUSH412/prepfix/releases/latest): `.dmg` for
Mac, `-setup.exe` for Windows.

For Apple Silicon Macs and 64-bit Windows 10/11. It isn't signed with a
paid certificate, so the first time you allow it once:
- **Mac:** System Settings → Privacy & Security → **Open Anyway**;
- **Windows:** "Windows protected your PC" → **More info** → **Run anyway**.

See [desktop/README.md](desktop/README.md) for install steps and how to build it.

## Install (from source)

You need **Python 3.11+**, **[uv](https://docs.astral.sh/uv/)** and **Ghostscript**:

| | Ghostscript |
|---|---|
| Mac | `brew install ghostscript` |
| Windows | Install from [ghostscript.com](https://ghostscript.com/releases/gsdnld.html) (`gswin64c` must be on PATH, or set `PREPFIX_GS`) |
| Linux | `sudo apt install ghostscript` |

Then:

```sh
git clone https://github.com/AAYUSH412/prepfix.git
cd prepfix
./run.sh               # Mac/Linux: sets up Python and opens http://127.0.0.1:8765
```

On Windows, or without `run.sh`: `uv run prepfix-web`.

**For `.cdr` output** you need `tracedraw-cli` ([TraceDraw](https://github.com/tracedraw/tracedraw), version 0.60.1 or newer; the app bundles 0.60.2). Put it in `bin/` or on your PATH, or set `TRACEDRAW_CLI`. Either:
- take it from TraceDraw's [official release](https://github.com/tracedraw/tracedraw/releases) (Windows: the portable zip; Mac: `TraceDraw.app/Contents/MacOS/tracedraw-cli`); or
- build it:

```sh
git clone https://github.com/tracedraw/tracedraw.git tracedraw-src
cd tracedraw-src && git checkout v0.60.2 && cargo build --release -p tracedraw-cli
# copy target/release/tracedraw-cli(.exe) into prepfix/bin/
```

**For black-and-white pictures** you need **potrace** 1.16 (`brew install potrace`; Windows:
[potrace's own build](https://potrace.sourceforge.net/#downloading)), on PATH or set `PREPFIX_POTRACE`.

Check everything with `uv run prepfix --doctor`.

## Three ways to use it

**1. The web page.** `./run.sh` opens it in your browser. You can:
- drop files on it;
- switch the `.cdr` and CMYK options on or off;
- download the results;
- compare before and after with a slider.

It works in English and Gujarati, in light and dark mode.

**2. The command line**, for scripts:

```sh
uv run prepfix card.pdf                 # writes the results next to card.pdf
uv run prepfix *.pdf --cdr -o fixed/    # many files, with .cdr, into fixed/
uv run prepfix card.pdf --json          # one JSON object per file
uv run prepfix locked.pdf --password 1234
uv run prepfix logo.png                 # a B/W picture: logo.cdr, logo.pdf, logo.png
uv run prepfix logo.png --threshold 45  # thinner lines (35-70; default 55)
uv run prepfix photo.jpg --uneven       # a phone photo with shadows
uv run prepfix scan.pdf --trace         # a PDF that is one scanned picture
```

Exit codes:
- `0`: every file was fixed;
- `1`: at least one file was not;
- `2`: bad usage, or Ghostscript is missing.

**3. AI agents (MCP).** The `prepfix-mcp` server gives agents two tools:
- `fix_pdf` (path, out_dir, cdr, cmyk, password);
- `check_setup`.

For Claude Code:

```sh
claude mcp add prepfix -- uv run --directory /full/path/to/prepfix --extra mcp prepfix-mcp
```

## Settings

| Variable | Default | What it does |
|---|---|---|
| `PREPFIX_GS` | `gs` / `gswin64c` on PATH | Ghostscript program |
| `TRACEDRAW_CLI` | `bin/`, a `tracedraw*/target/release/` build, PATH, or the Mac app | TraceDraw for `.cdr` |
| `PREPFIX_CDR_VERSION` | `24` | CDR version for fixed PDFs (CorelDRAW 2022/2023); traced pictures are always 15 |
| `PREPFIX_POTRACE` | `potrace` on PATH, or `bin/` | potrace, for black-and-white pictures |
| `PREPFIX_FONTS` | `fonts/` (or `~/.prepfix/fonts`) | Extra fonts folder |
| `PREPFIX_HOME` | this folder (or `~/.prepfix`) | Where `fonts/` lives |
| `PREPFIX_WORK` | `<temp>/prepfix-web/work` | Where the web page works on files (deleted when a file is closed, or after 24 hours) |
| `PREPFIX_DESKTOP_TOKEN` | unset | Set by the desktop app: turns on saving into a folder |
| `PORT` | `8765` | Web page port (it only listens on 127.0.0.1) |

## Tests

```sh
uv run --with pymupdf --with pillow testset/make_testset.py testset/pdfs   # build the test files once
uv run testset/run_tests.py                                                # every check must PASS
```

The test files are synthetic. Each one reproduces a real CorelDRAW failure. No customer files are in this repository, and none should ever be added.

## License

**AGPL-3.0-or-later** (see `LICENSE`). It's AGPL because the fixer works with Ghostscript, which is AGPL. See `THIRD_PARTY.md` for the other parts and their licenses.

Two bugs found while building this were reported to TraceDraw and fixed in 0.60.1: [#5887](https://github.com/tracedraw/tracedraw/issues/5887) and [#5890](https://github.com/tracedraw/tracedraw/issues/5890).
