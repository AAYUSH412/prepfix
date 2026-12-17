"""prepfix: turns a customer PDF into one PDF CorelDRAW opens right, plus an optional .cdr.

    <name>-fixed.pdf      default: PDF 1.3, transparency flattened, all text as curves
    <name>-editable.pdf   instead, with editable=True: PDF 1.4, text and transparency kept
    <name>.cdr            optional, CDR version 24 (CorelDRAW 2022/2023) via tracedraw-cli.
                          Made from the editable PDF when text is kept and the file has no
                          transparency (its text stays text); otherwise from the flattened one,
                          because a CDR made from a file with blends loses them (measured, file 14).

Pipeline (PLAN.md section 3): identify -> gate -> diagnose -> repair -> rewrite -> verify.
"""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path

import pikepdf
import pypdfium2 as pdfium
from PIL import Image, ImageChops, ImageStat

from .fonts import font_index

MAX_BYTES = 50 * 1024 * 1024
MAX_PAGES = 20
MAX_SIDE_PT = 200 * 72          # PDF/CorelDRAW page limit: 200 inches
BIG_PAGE_PT = 30 * 72           # above 30 in, flatten at 150 dpi instead of 300
GS_TIMEOUT = 300
CDR_VERSION = os.environ.get("PREPFIX_CDR_VERSION", "24")   # CorelDRAW 2022/2023
REPO = Path(__file__).resolve().parent.parent
# Where fonts/ and work/ live: the source checkout when run from one, else ~/.prepfix.
HOME = Path(os.environ.get("PREPFIX_HOME") or (
    REPO if (REPO / "pyproject.toml").exists() else Path.home() / ".prepfix"))


def _find_tool(env: str, names: list[str], extra: list[Path] = ()) -> str:
    """A helper program: the env setting, else a copy next to the project, else on PATH."""
    if os.environ.get(env):
        return os.environ[env]
    for p in extra:
        if p.exists():
            return str(p)
    for n in names:
        if shutil.which(n):
            return shutil.which(n)
    return names[0]


_EXE = ".exe" if os.name == "nt" else ""
# On Windows, keep Ghostscript and TraceDraw from flashing a console window (the desktop app
# runs without one). Pass as **NO_WINDOW to every subprocess call.
NO_WINDOW = {"creationflags": 0x08000000} if os.name == "nt" else {}
# Ghostscript is "gs" on Mac/Linux and "gswin64c" on Windows.
GS = _find_tool("PREPFIX_GS", ["gs", "gswin64c", "gswin32c"])
# TraceDraw 0.60.1+ (our upstream fixes #5887 and #5890 are in it). Newest local build first.
TRACEDRAW = _find_tool("TRACEDRAW_CLI", ["tracedraw-cli"], [
    REPO / "bin" / f"tracedraw-cli{_EXE}",
    *sorted(REPO.glob(f"tracedraw*/target/release/tracedraw-cli{_EXE}"),
           key=lambda p: p.stat().st_mtime, reverse=True),
    Path("/Applications/TraceDraw.app/Contents/MacOS/tracedraw-cli")])
PREVIEW_WIDTH = 700
DIFF_LIMIT = 10.0               # mean pixel difference (0-255) that counts as "looks different"

FONTS_DIR = Path(os.environ.get("PREPFIX_FONTS") or HOME / "fonts")   # drop downloaded .ttf here
FONT_SITE = "https://gujaratifontstyle.com"

LEGACY_GUJARATI = re.compile(
    r"shree|guj|saumil|gopika|terafont|lmg|krishna|akruti|harekrishna|ghanshyam|avantika", re.I)
STANDARD_14 = {
    "Courier", "Courier-Bold", "Courier-Oblique", "Courier-BoldOblique", "Helvetica",
    "Helvetica-Bold", "Helvetica-Oblique", "Helvetica-BoldOblique", "Times-Roman",
    "Times-Bold", "Times-Italic", "Times-BoldItalic", "Symbol", "ZapfDingbats"}


class FixError(Exception):
    """A file we must stop on, with a plain-language reason."""

    def __init__(self, status: str, text: str):
        super().__init__(text)
        self.status, self.text = status, text


@dataclass
class Result:
    status: str = "ok"            # ok | needs_password | wrong_password | error | not_pdf
    kind: str = ""                # real file type
    pages: int = 0
    messages: list = field(default_factory=list)   # [{"level": ok|info|warn|error, "text": str}]
    files: list = field(default_factory=list)      # [{"label", "name", "size"}]
    previews: list = field(default_factory=list)   # [{"page", "original", "safe", "editable"}]
    seconds: float = 0.0
    picture: bool = False         # traced as a black-and-white picture (Phase 2), not fixed as a PDF
    thresholds: list = field(default_factory=list)   # [{"threshold", "image"}]: the line-thickness choices

    def say(self, level: str, text: str, links: list | None = None):
        m = {"level": level, "text": text}
        if links:
            m["links"] = links            # [{"label", "url"}], shown as buttons on the page
        self.messages.append(m)


# ---------------------------------------------------------------- fonts

def _norm(name: str) -> str:
    return re.sub(r"[^a-z0-9]", "", name.lower())


def font_core(name: str) -> str:
    """'ABCDEF+SHREE-GUJ7,Bold' -> 'SHREE-GUJ7'."""
    name = re.sub(r"^[A-Z]{6}\+", "", name)
    return re.split(r"[,]", name)[0]


def installed_fonts() -> set[str]:
    """Normalised PostScript, full and family names of the fonts installed on this computer
    plus the fonts/ folder. Read from the font files themselves (no fontconfig), so the
    packaged desktop app works the same on any Mac or PC."""
    return set(font_index([FONTS_DIR]))


def font_search_word(name: str) -> str:
    """The word to search the font site with: 'SHREE-GUJ7' -> 'SHREE' (the site names
    files SHREE1..9, so the full name finds nothing; measured 2026-12-11)."""
    core = font_core(name)
    m = re.match(r"[A-Za-z]{3,}", re.sub(r"^[^A-Za-z]+", "", core))
    return m.group(0) if m else core


def font_links(name: str) -> list[dict]:
    from urllib.parse import quote
    q = quote(font_search_word(name))
    return [
        {"label": f"Search “{font_search_word(name)}” in font library",
         "url": f"{FONT_SITE}/search-fonts/?search={q}"},
        {"label": "Search community uploads", "url": f"{FONT_SITE}/uploads/?search={q}"},
    ]


def _ps_name(name: str) -> str:
    return "(" + name.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)") + ") cvn"


# ---------------------------------------------------------------- 1. identify

def identify(data: bytes) -> str:
    head = data[:1024]
    if b"%PDF-" in head:
        return "pdf"
    if head.startswith(b"%!PS"):
        return "eps" if b"EPSF" in head[:64] else "ps"
    if head.startswith(b"\xc5\xd0\xd3\xc6"):
        return "eps"                      # binary EPS with preview
    if head.startswith(b"RIFF") and head[8:12] == b"WEBP":
        return "webp"
    if head.startswith(b"\x89PNG"):
        return "png"
    if head.startswith(b"\xff\xd8\xff"):
        return "jpeg"
    if head[4:8] == b"ftyp" and head[8:12] in (b"heic", b"heix", b"mif1", b"msf1", b"avif"):
        return "heic" if head[8:12] != b"avif" else "avif"
    if head.startswith(b"PK\x03\x04"):
        return "zip"                      # .docx/.xlsx/.cdr (X4+) are zip packages
    if head.startswith(b"RIFF") and head[8:11] == b"CDR":
        return "cdr"
    if head.startswith(b"\xd0\xcf\x11\xe0"):
        return "doc"
    if re.match(rb"\s*<(!doctype html|html)", head, re.I):
        return "html"
    return "unknown"


NOT_PDF_ADVICE = {
    "heic": "This is an iPhone HEIC photo. prepfix can't read HEIC: export it as JPG on the "
            "iPhone or Mac, then drop the JPG.",
    "zip": "This is a Word/Excel/zip file, not a PDF. Ask the customer to send it as a PDF.",
    "doc": "This is an old Word (.doc) file, not a PDF. Ask the customer to send it as a PDF.",
    "cdr": "This is already a CorelDRAW file. Open it directly in CorelDRAW.",
    "html": "This is a web page saved with a .pdf name, not a PDF. "
            "Ask the customer to download the real PDF.",
    "unknown": "This file is not a PDF and the type is not recognised.",
}


# ---------------------------------------------------------------- 2. diagnose helpers

def _walk_resources(res, seen: set, info: dict):
    """Collect transparency and fonts from a resource dictionary, recursing into forms/patterns."""
    if not isinstance(res, pikepdf.Dictionary):
        return
    key = res.objgen if res.is_indirect else None
    if key and key in seen:
        return
    if key:
        seen.add(key)

    for gs in (res.get("/ExtGState") or {}).values():
        if not isinstance(gs, pikepdf.Dictionary):
            continue
        smask = gs.get("/SMask")
        if smask is not None and smask != pikepdf.Name.None_:
            info["transparency"].add("soft mask")
        bm = gs.get("/BM")
        if bm is not None:
            names = [str(b) for b in bm] if isinstance(bm, pikepdf.Array) else [str(bm)]
            if any(n not in ("/Normal", "/Compatible") for n in names):
                info["transparency"].add("blend mode")
        for k in ("/CA", "/ca"):
            v = gs.get(k)
            if v is not None and float(v) < 1:
                info["transparency"].add("opacity")

    for xo in (res.get("/XObject") or {}).values():
        if not isinstance(xo, pikepdf.Stream):
            continue
        sub = xo.get("/Subtype")
        if sub == pikepdf.Name.Image:
            if "/SMask" in xo:
                info["transparency"].add("see-through image")
            try:
                info["max_image_px"] = max(info["max_image_px"], int(xo.Width) * int(xo.Height))
            except Exception:
                pass
        elif sub == pikepdf.Name.Form:
            grp = xo.get("/Group")
            if isinstance(grp, pikepdf.Dictionary) and grp.get("/S") == pikepdf.Name.Transparency:
                info["transparency"].add("transparency group")
            if xo.is_indirect and xo.objgen in seen:
                continue
            if xo.is_indirect:
                seen.add(xo.objgen)
            _walk_resources(xo.get("/Resources"), seen, info)

    for pat in (res.get("/Pattern") or {}).values():
        if isinstance(pat, (pikepdf.Dictionary, pikepdf.Stream)):
            _walk_resources(pat.get("/Resources"), seen, info)

    for font in (res.get("/Font") or {}).values():
        if not isinstance(font, pikepdf.Dictionary):
            continue
        if font.is_indirect:
            if ("font", font.objgen) in seen:
                continue
            seen.add(("font", font.objgen))
        name = str(font.get("/BaseFont", "/Type3"))[1:]
        name = re.sub(r"^[A-Z]{6}\+", "", name)
        subtype = font.get("/Subtype")
        if subtype == pikepdf.Name.Type3:
            info["fonts"][name] = True
            continue
        desc = font.get("/FontDescriptor")
        if subtype == pikepdf.Name.Type0:
            kids = font.get("/DescendantFonts")
            if kids and len(kids):
                desc = kids[0].get("/FontDescriptor")
        embedded = isinstance(desc, pikepdf.Dictionary) and any(
            k in desc for k in ("/FontFile", "/FontFile2", "/FontFile3"))
        info["fonts"][name] = info["fonts"].get(name, False) or embedded


def scan(pdf: pikepdf.Pdf) -> dict:
    info = {"transparency": set(), "fonts": {}, "max_image_px": 0,
            "transparent_pages": [], "sizes": []}
    for i, page in enumerate(pdf.pages):
        # Fresh 'seen' per page: shared resources must still count for every page using them.
        probe = {"transparency": set(), "fonts": {}, "max_image_px": 0}
        _walk_resources(page.obj.get("/Resources"), set(), probe)
        if probe["transparency"]:
            info["transparent_pages"].append(i + 1)
        info["transparency"] |= probe["transparency"]
        for name, emb in probe["fonts"].items():
            info["fonts"][name] = info["fonts"].get(name, False) or emb
        info["max_image_px"] = max(info["max_image_px"], probe["max_image_px"])
        mb = [float(v) for v in page.mediabox]
        unit = float(page.obj.get("/UserUnit", 1))
        info["sizes"].append((abs(mb[2] - mb[0]) * unit, abs(mb[3] - mb[1]) * unit))
    return info


# ---------------------------------------------------------------- 4. repair helpers

def scale_oversized(pdf: pikepdf.Pdf) -> list[tuple[int, float]]:
    """Scale pages over 200 in down to 200 in. Returns [(page number, scale)]."""
    done = []
    for i, page in enumerate(pdf.pages):
        unit = float(page.obj.get("/UserUnit", 1))
        mb = [float(v) for v in page.mediabox]
        x0, y0 = min(mb[0], mb[2]), min(mb[1], mb[3])
        w, h = abs(mb[2] - mb[0]), abs(mb[3] - mb[1])
        side = max(w, h) * unit
        if side <= MAX_SIDE_PT:
            continue
        s = MAX_SIDE_PT / max(w, h)          # result in plain points, UserUnit dropped
        cm = f"q {s:.6f} 0 0 {s:.6f} {-x0 * s:.4f} {-y0 * s:.4f} cm\n".encode()
        page.contents_add(pikepdf.Stream(pdf, cm), prepend=True)
        page.contents_add(pikepdf.Stream(pdf, b"\nQ\n"), prepend=False)
        page.mediabox = pikepdf.Array([0, 0, round(w * s, 3), round(h * s, 3)])
        for box in ("/CropBox", "/BleedBox", "/TrimBox", "/ArtBox", "/UserUnit", "/Annots"):
            if box in page.obj:
                del page.obj[box]
        done.append((i + 1, s * unit))
    return done


# ---------------------------------------------------------------- 5. rewrite

def gs_rewrite(src: Path, dst: Path, *, safe: bool, dpi: int, cmyk: bool,
               never_embed: list[str] = (), no_interpolate: bool = False) -> str:
    cmd = [GS, "-q", "-dSAFER", "-dBATCH", "-dNOPAUSE", "-sDEVICE=pdfwrite",
           "-dAutoRotatePages=/None", f"-sFONTPATH={FONTS_DIR}",
           "-dDownsampleColorImages=true", "-dColorImageResolution=300",
           "-dColorImageDownsampleThreshold=1.5",
           "-dDownsampleGrayImages=true", "-dGrayImageResolution=300",
           "-dGrayImageDownsampleThreshold=1.5",
           "-dDownsampleMonoImages=true", "-dMonoImageResolution=1200",
           "-dEmbedAllFonts=true", f"-r{dpi}"]
    if safe:
        cmd += ["-dCompatibilityLevel=1.3", "-dNoOutputFonts"]
    else:
        cmd += ["-dCompatibilityLevel=1.4"]
    if cmyk:
        cmd += ["-sColorConversionStrategy=CMYK"]
    if no_interpolate:
        # A photo marked /Interpolate (macOS Preview, WhatsApp) would otherwise be written as
        # ~855,000 one-pixel boxes and hang the .cdr step (measured 2026-12-12).
        cmd += ["-dNOINTERPOLATE"]
    cmd += [f"-sOutputFile={dst}"]
    if never_embed:
        # A font missing from the PDF and from this computer would otherwise be replaced by a
        # look-alike AND packed into the file under the real name (measured on file 04),
        # so CorelDRAW would keep the wrong letters even after the designer installs the font.
        names = " ".join(_ps_name(n) for n in never_embed)
        cmd += ["-c", f"<< /NeverEmbed [{names}] >> setdistillerparams", "-f"]
    cmd += [str(src)]
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=GS_TIMEOUT, **NO_WINDOW)
    except subprocess.TimeoutExpired:
        raise FixError("error", f"Ghostscript took longer than {GS_TIMEOUT} s and was stopped.")
    log = (p.stdout + p.stderr).strip()
    if p.returncode != 0 or not dst.exists() or dst.stat().st_size == 0:
        raise FixError("error", "Ghostscript could not rewrite this file: "
                       + (log.splitlines()[-1] if log else f"exit code {p.returncode}"))
    return log


# ---------------------------------------------------------------- 5b. close filled shapes

_FILL_ONLY = {"f": "f", "F": "f", "f*": "f*"}
_FILL_STROKE = {"B": ("f", "S"), "B*": ("f*", "S"), "b": ("f", "s"), "b*": ("f*", "s")}
_PATH_OPS = {"m", "l", "c", "v", "y", "h", "re"}


def _close_ops(ops) -> tuple[list, int]:
    """Close every subpath of a filled path.

    A PDF fill closes open subpaths by itself, so this changes nothing on screen. But a
    .cdr (and CorelDRAW's import) keeps an unclosed outline as an OPEN curve, and an open
    curve gets no fill: Ghostscript's text-to-curves leaves ~1,200 glyph outlines unclosed
    on card 78, and the heading vanished in the CDR (measured 2026-12-11)."""
    out, path, fixed = [], [], 0
    for operands, op in ops:
        name = str(op)
        if name in _PATH_OPS or name in ("W", "W*"):
            path.append((operands, op))
            continue
        if path and (name in _FILL_ONLY or name in _FILL_STROKE):
            clip = [x for x in path if str(x[1]) in ("W", "W*")]
            geom = [x for x in path if str(x[1]) not in ("W", "W*")]
            closed, changed = [], False
            for i, (o, p) in enumerate(geom):
                if str(p) == "m" and closed and str(closed[-1][1]) not in ("h", "re"):
                    closed.append(([], pikepdf.Operator("h")))
                    changed = True
                closed.append((o, p))
            if closed and str(closed[-1][1]) not in ("h", "re"):
                closed.append(([], pikepdf.Operator("h")))
                changed = True
            if not changed:
                out += path
                out.append((operands, op))
            elif name in _FILL_ONLY:
                out += closed + clip + [([], pikepdf.Operator(_FILL_ONLY[name]))]
                fixed += 1
            else:   # fill + stroke: closed fill, then the original outline stroked (clip last)
                fill_op, stroke_op = _FILL_STROKE[name]
                out += closed + [([], pikepdf.Operator(fill_op))]
                out += geom + clip + [([], pikepdf.Operator(stroke_op))]
                fixed += 1
            path = []
            continue
        out += path
        path = []
        out.append((operands, op))
    out += path
    return out, fixed


# Fast path: edit the raw content bytes. Path operators are found with one regex (C speed);
# strings, hex strings, comments and inline images are skipped so their bytes never match.
_OP_RE = re.compile(rb"(?<![^\s\[\]()<>{}/%])(re|f\*|B\*|b\*|W\*|[mlcvyhfFBbSsnW])(?=[\s\[\]()<>{}/%]|$)")
_NUM_RE = re.compile(rb"[+-]?(?:\d+\.?\d*|\.\d+)\s*$")
_OPERANDS = {b"m": 2, b"l": 2, b"c": 6, b"v": 4, b"y": 4, b"re": 4}
_FILLS = {b"f": b"f", b"F": b"f", b"f*": b"f*"}
_FILLSTROKE = {b"B": (b"f", b"S"), b"B*": (b"f*", b"S"), b"b": (b"f", b"s"), b"b*": (b"f*", b"s")}


def _skipped_ranges(data: bytes) -> list[tuple[int, int]]:
    spans, i, n = [], 0, len(data)
    for m in re.finditer(rb"[(%<]|(?<![^\s])BI(?=\s)", data):
        s = m.start()
        if s < i:
            continue
        ch = data[s:s + 1]
        if ch == b"(":
            depth, j = 0, s
            while j < n:
                c = data[j]
                if c == 0x5C:            # backslash escape
                    j += 2
                    continue
                if c == 0x28:
                    depth += 1
                elif c == 0x29:
                    depth -= 1
                    if depth == 0:
                        break
                j += 1
            i = j + 1
        elif ch == b"%":
            j = data.find(b"\n", s)
            i = n if j < 0 else j
        elif ch == b"<":
            if data[s + 1:s + 2] == b"<":
                i = s + 2
                continue                 # dictionary, not a string
            j = data.find(b">", s)
            i = n if j < 0 else j + 1
        else:                            # inline image: BI ... ID <binary> EI
            j = data.find(b"ID", s)
            k = re.compile(rb"\sEI(?=[\s]|$)").search(data, j if j >= 0 else s)
            i = n if not k else k.end()
        spans.append((s, i))
    return spans


def _operand_start(data: bytes, op_start: int, count: int) -> int:
    # Look back only a short window (operands are a few numbers), never from byte 0.
    pos = op_start
    for _ in range(count):
        lo = max(0, pos - 48)
        m = _NUM_RE.search(data, lo, pos)
        if not m:
            raise ValueError("operand not a number")
        pos = m.start()
        # the match may start mid-number if the window cut it; extend left over digits
        while pos > 0 and data[pos - 1:pos] in b"0123456789.+-":
            pos -= 1
    return pos


def _close_bytes(data: bytes) -> tuple[bytes, int]:
    skips = _skipped_ranges(data)
    out, last, fixed = [], 0, 0
    path = []                    # [(op, start, end)] of the current path
    si = 0
    for m in _OP_RE.finditer(data):
        s = m.start()
        while si < len(skips) and skips[si][1] <= s:
            si += 1
        if si < len(skips) and skips[si][0] <= s < skips[si][1]:
            continue
        op = m.group(1)
        if op in _OPERANDS or op == b"h" or op in (b"W", b"W*"):
            path.append((op, s, m.end()))
            continue
        if path and (op in _FILLS or op in _FILLSTROKE):
            geom = [p for p in path if p[0] not in (b"W", b"W*")]
            first = geom[0] if geom else None
            if first is None or first[0] not in _OPERANDS:
                path = []
                continue
            start = _operand_start(data, first[1], _OPERANDS[first[0]])
            # Where an 'h' is needed: before each later 'm' not preceded by h/re, and at the end.
            need, prev = [], None
            for p in geom:
                if p[0] == b"m" and prev is not None and prev not in (b"h", b"re"):
                    need.append(_operand_start(data, p[1], 2))
                prev = p[0]
            tail_open = prev not in (b"h", b"re")
            if not need and not tail_open:
                path = []
                continue
            seg_end = s                              # up to the painting operator
            def closed_copy(drop_clip: bool) -> bytes:
                pieces, cur = [], start
                cuts = sorted(need)
                for c in cuts:
                    pieces.append(data[cur:c]); pieces.append(b"h\n"); cur = c
                body = data[cur:seg_end]
                if drop_clip:
                    body = re.sub(rb"(?<![^\s])W\*?(?=\s|$)", b"", body)
                pieces.append(body)
                if tail_open:
                    pieces.append(b"\nh\n")
                return b"".join(pieces)
            out.append(data[last:start])
            if op in _FILLS:
                out.append(closed_copy(False) + _FILLS[op])
            else:
                fill_op, stroke_op = _FILLSTROKE[op]
                out.append(closed_copy(True) + fill_op + b"\n" + data[start:seg_end] + stroke_op)
            last = m.end()
            fixed += 1
        path = []
    out.append(data[last:])
    return b"".join(out), fixed


def close_filled_paths(path: Path) -> int:
    """Rewrite a PDF in place so every filled shape is closed. Returns shapes fixed."""
    total, seen = 0, set()
    with pikepdf.open(path, allow_overwriting_input=True) as pdf:
        def do(stream_owner, res):
            nonlocal total
            try:
                if isinstance(stream_owner, pikepdf.Page):
                    raw = b"\n".join(c.read_bytes() for c in (
                        stream_owner.obj.Contents if isinstance(stream_owner.obj.Contents, pikepdf.Array)
                        else [stream_owner.obj.Contents]))
                else:
                    raw = stream_owner.read_bytes()
                data, n = _close_bytes(raw)
            except Exception:            # anything unusual: the slow, exact parser
                ops, n = _close_ops(pikepdf.parse_content_stream(stream_owner))
                data = pikepdf.unparse_content_stream(ops) if n else b""
            if n:
                if isinstance(stream_owner, pikepdf.Page):
                    stream_owner.obj.Contents = pdf.make_stream(data)
                else:
                    stream_owner.write(data)
                total += n
            for x in (res or {}).get("/XObject", {}).values() if isinstance(res, pikepdf.Dictionary) else []:
                if isinstance(x, pikepdf.Stream) and x.get("/Subtype") == pikepdf.Name.Form:
                    if x.objgen in seen:
                        continue
                    seen.add(x.objgen)
                    do(x, x.get("/Resources"))
        for page in pdf.pages:
            do(page, page.obj.get("/Resources"))
        if total:
            pdf.save(path)
    return total


# ---------------------------------------------------------------- 6. verify

# PDFium is not thread-safe, and the web server fixes and renders on several threads.
PDFIUM_LOCK = threading.Lock()


def render_pages(path: Path, width: int = PREVIEW_WIDTH) -> list[Image.Image]:
    with PDFIUM_LOCK:
        doc = pdfium.PdfDocument(str(path))
        out = []
        try:
            for i in range(len(doc)):
                page = doc[i]
                scale = width / max(page.get_width(), 1)
                out.append(page.render(scale=scale).to_pil().convert("RGB"))
        finally:
            doc.close()
    return out


def page_diff(a: Image.Image, b: Image.Image) -> float:
    if a.size != b.size:
        b = b.resize(a.size)
    return sum(ImageStat.Stat(ImageChops.difference(a, b).convert("L")).mean)


def is_blank(img: Image.Image) -> bool:
    return ImageStat.Stat(img.convert("L")).stddev[0] < 1.0


# ---------------------------------------------------------------- main entry

def safe_stem(filename: str) -> str:
    # Keep letters, digits and combining marks (Gujarati vowel signs are marks, not \w).
    import unicodedata
    stem = unicodedata.normalize("NFC", Path(filename).stem or "file")
    stem = "".join(c if unicodedata.category(c)[0] in "LMN" or c in "-_. " else "-" for c in stem)
    stem = re.sub(r"-{2,}", "-", stem).strip(" .-")
    return (stem or "file")[:80]


def fix(data: bytes, filename: str, workdir: Path, *, password: str = "",
        cmyk: bool = False, make_cdr: bool = False, editable: bool = False,
        mode: str = "fix", trace_opts: dict | None = None) -> Result:
    """mode "fix": a PDF is fixed for CorelDRAW (Phase 1). mode "trace": a PDF that is only one
    picture is traced like a picture (Phase 2); any other PDF is still fixed. A picture file
    (PNG, JPG, WebP) is always traced. trace_opts: see trace.TraceOpts."""
    t0 = time.time()
    r = Result()
    workdir.mkdir(parents=True, exist_ok=True)
    stem = safe_stem(filename)
    try:
        _fix(data, stem, workdir, r, password, cmyk, make_cdr, editable, mode, trace_opts)
    except FixError as e:
        r.status = e.status
        r.say("error", e.text)
    r.seconds = round(time.time() - t0, 1)
    return r


def _mb(n: int) -> str:
    return f"{n / 1048576:.1f} MB" if n >= 1048576 else f"{max(n // 1024, 1)} KB"


def _add_file(r: Result, label: str, path: Path):
    r.files.append({"label": label, "name": path.name, "size": path.stat().st_size})


def _fix(data, stem, wd: Path, r: Result, password, cmyk, make_cdr, editable, mode="fix",
         trace_opts=None):
    from . import trace
    # 1. identify
    if len(data) > MAX_BYTES:
        raise FixError("error", f"File is {len(data) // 1048576} MB; the limit is 50 MB.")
    r.kind = identify(data)
    if r.kind in ("eps", "ps"):
        src = wd / f"input.{r.kind}"
        src.write_bytes(data)
        conv = wd / "from-eps.pdf"
        cmd = [GS, "-q", "-dSAFER", "-dBATCH", "-dNOPAUSE", "-sDEVICE=pdfwrite",
               "-dCompatibilityLevel=1.4", f"-sOutputFile={conv}"]
        cmd += (["-dEPSCrop"] if r.kind == "eps" else []) + [str(src)]
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=GS_TIMEOUT, **NO_WINDOW)
        if p.returncode != 0 or not conv.exists():
            raise FixError("error", f"Could not read this {r.kind.upper()} file.")
        r.say("info", f"This is an {r.kind.upper()} file; it was converted to PDF first.")
        data = conv.read_bytes()
    elif r.kind in ("png", "jpeg", "webp", "avif"):
        # Phase 2: a black-and-white picture (also one renamed to .pdf) becomes CDR, PDF and PNG.
        try:
            img = trace.load(data)
        except FixError:
            raise
        except Exception:
            raise FixError("error", f"This {r.kind.upper()} picture is damaged and can't be read.")
        trace.process(img, stem, wd, r, trace.TraceOpts.from_dict(trace_opts))
        return
    elif r.kind != "pdf":
        raise FixError("not_pdf", NOT_PDF_ADVICE.get(r.kind, NOT_PDF_ADVICE["unknown"]))

    # 3. gate: truncated download (pikepdf and Ghostscript both accept these silently)
    if b"%%EOF" not in data[-2048:]:
        raise FixError("error", "This PDF is incomplete (the download was cut off). "
                       "Ask the customer to send the file again.")

    src = wd / "input.pdf"
    src.write_bytes(data)

    # 3. gate: open password / damage
    try:
        pdf = pikepdf.open(src, password=password)
    except pikepdf.PasswordError:
        if password:
            raise FixError("wrong_password", "That password is wrong. Try again.")
        raise FixError("needs_password", "This PDF is locked with a password. "
                       "Ask the customer for it and type it in.")
    except Exception:
        raise FixError("error", "This file is too damaged to repair. "
                       "Ask the customer to export the PDF again.")

    with pdf:
        r.pages = len(pdf.pages)
        if r.pages == 0:
            raise FixError("error", "This PDF has no pages.")
        if r.pages > MAX_PAGES:
            raise FixError("error", f"This PDF has {r.pages} pages; the limit is {MAX_PAGES}. "
                           "Split it first.")

        # A page that is only one picture (a scan, or a JPEG saved as PDF).
        pic = trace.picture_in_pdf(pdf)
        if pic is not None and mode == "trace":
            r.say("info", "This PDF is just one picture, so it was traced as a picture.")
            trace.process(pic, stem, wd, r, trace.TraceOpts.from_dict(trace_opts))
            return
        if pic is not None:
            r.say("info", "This PDF is just one picture. To turn a black-and-white picture into "
                  "CorelDRAW curves, drop it on the “B/W to CDR” tab.")

        # 2. diagnose
        producer = str(pdf.docinfo.get("/Producer", "") or pdf.docinfo.get("/Creator", ""))[:60]
        r.say("info", f"PDF {pdf.pdf_version}, {r.pages} page(s)"
              + (f", made by {producer}" if producer else "") + ".")
        if pdf.is_encrypted:
            r.say("ok", "Copy/edit restrictions were removed.")
        info = scan(pdf)
        if info["transparency"]:
            pages = ", ".join(map(str, info["transparent_pages"]))
            kinds = ", ".join(sorted(info["transparency"]))
            one = len(info["transparent_pages"]) == 1
            if editable:
                r.say("warn", f"Transparency found ({kinds}) on page {pages}. The editable PDF "
                      "keeps it, and CorelDRAW may show it wrong (for example black boxes). "
                      "If it does, turn off “Keep text editable”."
                      + (" The .cdr is made from the flattened version, so it looks right but "
                         "its text is curves." if make_cdr else ""))
            else:
                r.say("warn", f"Transparency found ({kinds}) on page {pages}. In the PDF "
                      f"{'that page is' if one else 'those pages are'} flattened into one "
                      "picture (looks right, not editable).")
        missing = sorted({font_core(n) for n, emb in info["fonts"].items()
                          if not emb and font_core(n) not in STANDARD_14})
        have = installed_fonts() if missing else set()
        found = [n for n in missing if _norm(n) in have]
        still_missing = [n for n in missing if _norm(n) not in have]
        for n in found:
            r.say("ok", f"Font “{n}” was not inside the PDF, but it is installed on this computer "
                  "(or in the fonts folder), so it was used.")
        for n in still_missing:
            gujarati = bool(LEGACY_GUJARATI.search(n))
            r.say("warn",
                  f"Font “{n}” is not inside the PDF and not on this computer. "
                  + ("The Gujarati text will show as wrong letters. " if gujarati
                     else "A look-alike font is used; check the text. ")
                  + f"Download it, put the .ttf in the fonts folder ({FONTS_DIR}) "
                    "(or install it on this computer), then press Fix again."
                  + (" Designers: install it on your PC too before opening the editable PDF."
                     if editable else ""),
                  font_links(n))
        if still_missing:
            r.say("info", "Have a font the site doesn't list? Share it with the community.",
                  [{"label": "Upload a font to Gujarati Font Style", "url": f"{FONT_SITE}/uploads/"}])

        # 4. repair: decrypt, rebuild structure, drop private app data, scale oversized pages
        for page in pdf.pages:
            if "/PieceInfo" in page.obj:
                del page.obj["/PieceInfo"]
        if "/PieceInfo" in pdf.Root:
            del pdf.Root["/PieceInfo"]
        scaled = scale_oversized(pdf)
        for pno, s in scaled:
            r.say("warn", f"Page {pno} was bigger than 200 inches, so it was scaled to "
                  f"{s * 100:.1f}%. In CorelDRAW, scale it up by {100 / s:.0f}% to get the real size.")
        clean = wd / "clean.pdf"
        pdf.save(clean)                      # no encryption= → encryption removed

    # 5. rewrite
    biggest = max(max(w, h) for w, h in info["sizes"])
    if scaled:
        biggest = min(biggest, MAX_SIDE_PT)
    dpi = 150 if biggest > BIG_PAGE_PT else 300
    # One PDF is handed over. The flattened ("safe") version is also made, unseen, when the
    # .cdr has to come from it (text kept editable, but the file has transparency).
    cdr_from_editable = editable and not info["transparency"]
    safe = wd / (f"{stem}-fixed.pdf" if not editable else "cdr-source.pdf")
    edit = wd / f"{stem}-editable.pdf"
    made = {}
    if not editable or (make_cdr and not cdr_from_editable):
        gs_rewrite(clean, safe, safe=True, dpi=dpi, cmyk=cmyk, no_interpolate=pic is not None)
        made["safe"] = safe
    if editable:
        gs_rewrite(clean, edit, safe=False, dpi=dpi, cmyk=cmyk, never_embed=still_missing,
                   no_interpolate=pic is not None)
        made["editable"] = edit
    closed = sum(close_filled_paths(p) for p in made.values())
    if closed:
        r.say("ok", f"Closed {closed} open shape outline(s) so CorelDRAW fills them "
              "(letters turned to curves would otherwise come out empty).")

    # 6. verify
    result = "editable" if editable else "safe"
    _verify(clean, made, result, wd, r, still_missing)
    out = made[result]
    _add_file(r, "PDF, editable text" if editable else "PDF for CorelDRAW", out)
    size_in, size_out = len(data), out.stat().st_size
    if size_in > 2 * 1048576 and size_out < size_in / 2:
        r.say("ok", f"File size reduced from {_mb(size_in)} to {_mb(size_out)}.")
    if cmyk:
        r.say("info", "Colours were converted to CMYK.")

    if make_cdr:
        src = edit if cdr_from_editable else safe
        _make_cdr(src, wd / f"{stem}.cdr", r, text_kept=cdr_from_editable)
    if "safe" in made and editable:
        safe.unlink(missing_ok=True)          # only the .cdr needed it

    if not any(m["level"] in ("warn", "error") for m in r.messages):
        r.say("ok", "No problems found. Ready for CorelDRAW.")


def _verify(clean: Path, made: dict, result: str, wd: Path, r: Result,
            never_embed: list[str] = ()):
    """Every PDF made (the one handed over, and the .cdr's source) must look like the
    original, page by page. Previews are kept for the one handed over."""
    prev = wd / "previews"
    prev.mkdir(exist_ok=True)
    orig = render_pages(clean)
    outs = {key: render_pages(path) for key, path in made.items()}
    names = {"safe": "flattened PDF", "editable": "editable PDF"}
    for key, imgs in outs.items():
        if len(imgs) != len(orig):
            raise FixError("error", f"The {names[key]} has {len(imgs)} pages instead of "
                           f"{len(orig)}. It was not handed over.")
    if "safe" in made:
        with pikepdf.open(made["safe"]) as p:
            if p.pdf_version != "1.3":
                r.say("warn", f"The flattened PDF is PDF {p.pdf_version}, expected 1.3.")
            left = scan(p)
            if left["transparency"]:
                r.say("warn", "Some transparency is still in the flattened PDF.")
            if left["fonts"]:
                r.say("warn", "Some text in the flattened PDF is still a font, not curves.")
    if "editable" in made:
        with pikepdf.open(made["editable"]) as p:
            packed = {font_core(n) for n, emb in scan(p)["fonts"].items() if emb}
            wrong = [n for n in never_embed if n in packed]
            if wrong:
                r.say("warn", f"Look-alike font packed into the editable PDF: {', '.join(wrong)}.")
    bad = []
    for i, o in enumerate(orig):
        row = {"page": i + 1, "original": f"previews/p{i + 1}-original.png",
               "result": f"previews/p{i + 1}-result.png"}
        o.save(prev / f"p{i + 1}-original.png")
        for key, imgs in outs.items():
            img = imgs[i]
            if key == result:
                img.save(prev / f"p{i + 1}-result.png")
            d = page_diff(o, img)
            if (is_blank(img) and not is_blank(o)) or d > DIFF_LIMIT:
                bad.append((i + 1, key, d))
        r.previews.append(row)
    for pno, key, d in bad:
        r.say("warn", f"Page {pno} of the {names[key]} looks different from the original "
              f"(difference {d:.0f}). Compare the preview before using it.")
    if not bad:
        r.say("ok", f"Checked: all {len(orig)} page(s) match the original.")


def _make_cdr(safe: Path, cdr: Path, r: Result, text_kept: bool = False):
    if not Path(TRACEDRAW).exists():
        r.say("warn", "CDR not made: tracedraw-cli was not found.")
        return
    env = dict(os.environ, TRACEDRAW_CDR_VERSION=CDR_VERSION)
    try:
        p = subprocess.run([TRACEDRAW, "convert", str(safe), str(cdr)], env=env,
                           capture_output=True, text=True, timeout=GS_TIMEOUT, **NO_WINDOW)
    except subprocess.TimeoutExpired:
        r.say("warn", "CDR not made: TraceDraw took too long.")
        return
    if p.returncode != 0 or not cdr.exists():
        r.say("warn", "CDR not made: " + (p.stderr.strip().splitlines() or ["TraceDraw failed"])[-1])
        return
    chk = subprocess.run([TRACEDRAW, "check", str(cdr)], capture_output=True, text=True,
                         timeout=120, **NO_WINDOW)
    # "subpath ends back at its start without closing" is cosmetic (Ghostscript's text
    # outlines end on their start point); any other finding is worth showing.
    lines = [ln.split(": ", 1)[-1] for ln in (chk.stdout + chk.stderr).splitlines()
             if ": obj " in ln and "ends back at its start" not in ln and "is not installed" not in ln]
    # "bbox ... reaches beyond the points": a box measurement off by ~0.1-0.2 mm (cards 72, 78);
    # the drawing is right, so it is only a note.
    minor = [ln for ln in lines if "reaches beyond the points" in ln]
    serious = [ln for ln in lines if ln not in minor]
    if minor:
        r.say("info", f"TraceDraw noted {len(minor)} tiny box-size difference(s) in the CDR "
              "(about 0.1 mm); the drawing is not affected.")
    if serious:
        r.say("warn", f"TraceDraw found {len(serious)} issue(s) in the CDR, e.g. {serious[0][:150]}")
    _add_file(r, f"CorelDRAW file (CDR v{CDR_VERSION})", cdr)
    r.say("info", f"CDR saved as version {CDR_VERSION} (CorelDRAW 2022/2023)"
          + (", with its text kept editable." if text_kept else ", with text as curves."))

