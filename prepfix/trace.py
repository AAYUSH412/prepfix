"""prepfix Phase 2: a black-and-white picture becomes a CorelDRAW vector.

    <name>.cdr   pure black curves, CDR version 15 (CorelDRAW X5 and newer)
    <name>.pdf   the same curves as PDF (potrace's own PDF: no picture inside)
    <name>.png   transparent, 2000 px on the long edge, drawn from the curves

The method comes from a clipart workflow proven on about a hundred designs, done here with Pillow
so the app needs no ImageMagick:

    1 prep       greyscale, trim + white border, enlarge 300%, despeckle
    2 threshold  one cut-off turns grey into black/white; "quality is won here, not in the
                 tracer". 8 choices are shown (35-70%) and the person clicks one; default 55%.
                 "Uneven light": a local threshold instead (Bradley-Roth), for phone photos.
    3 trace      potrace (turdsize 4, alphamax 1.0, opttolerance 0.3); "simpler": 16 and 2.0
    4 clean      every path pure black, no strokes; nodes counted (over 1500 = heavy to edit)
    5 emit       CDR (tracedraw-cli), PDF (potrace), PNG (drawn from the PDF)

Colour is never kept: a colour picture becomes black only, with a note.
"""
from __future__ import annotations

import io
import os
import re
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path

from PIL import Image, ImageChops, ImageFilter, ImageOps, ImageStat

from . import fixer

POTRACE = fixer._find_tool("PREPFIX_POTRACE", ["potrace"], [
    fixer.REPO / "bin" / f"potrace{fixer._EXE}"])
CDR_VERSION = "15"              # opens in CorelDRAW X5 and every newer one
THRESHOLDS = (35, 40, 45, 50, 55, 60, 65, 70)
DEFAULT_THRESHOLD = 55
UPSCALE = 3                     # 300%: smoother curves from small pictures
MAX_WORK_SIDE = 6000            # the working bitmap's long side, at most (time and memory)
MAX_INPUT = 60_000_000          # pixels a picture may have at all
PNG_SIDE = 2000                 # the PNG: 2000 px on the long edge
HEAVY_NODES = 1500              # over this, slower to edit (a note only: detailed clipart is fine)
POTRACE_TIMEOUT = 180
PICTURE_PPI = 300               # the picture's original pixels map to this print size


@dataclass
class TraceOpts:
    threshold: int = DEFAULT_THRESHOLD     # percent; darker than this becomes black
    uneven: bool = False                   # local threshold, for uneven light (phone photos)
    simpler: bool = False                  # fewer nodes (looser fit, bigger specks dropped)

    @classmethod
    def from_dict(cls, d: dict | None) -> "TraceOpts":
        d = d or {}
        o = cls()
        try:
            o.threshold = max(5, min(95, int(d.get("threshold") or DEFAULT_THRESHOLD)))
        except (TypeError, ValueError):
            o.threshold = DEFAULT_THRESHOLD
        o.uneven = bool(d.get("uneven"))
        o.simpler = bool(d.get("simpler"))
        return o


# ---------------------------------------------------------------- reading

def load(data: bytes) -> Image.Image:
    img = Image.open(io.BytesIO(data))
    if img.width * img.height > MAX_INPUT:
        raise fixer.FixError("error", f"This picture is {img.width}×{img.height} px; the limit is "
                             f"{MAX_INPUT // 1_000_000} million pixels.")
    img.load()
    return ImageOps.exif_transpose(img)


def picture_in_pdf(pdf) -> Image.Image | None:
    """The picture when a one-page PDF is only that picture (a scan, or a JPEG saved as PDF),
    else None."""
    import pikepdf
    if len(pdf.pages) != 1:
        return None
    page = pdf.pages[0]
    res = page.obj.get("/Resources") or {}
    if res.get("/Font"):
        return None
    xobjs = res.get("/XObject") or {}
    images = [x for x in xobjs.values() if x.get("/Subtype") == "/Image"]
    if len(images) != 1 or len(xobjs) != 1:
        return None
    allowed = {"q", "Q", "cm", "Do", "gs", "re", "W", "W*", "n"}
    try:
        ops = [str(op) for _, op in pikepdf.parse_content_stream(page)]
        if ops.count("Do") != 1 or any(op not in allowed for op in ops):
            return None
        pim = pikepdf.PdfImage(images[0])
        if pim.width * pim.height > MAX_INPUT:
            return None
        return pim.as_pil_image()
    except Exception:
        return None


def colourful(img: Image.Image) -> bool:
    """True when a real share of the picture is coloured (not black, white or grey)."""
    rgb = _on_white(img).convert("RGB")
    rgb.thumbnail((400, 400))
    sat = rgb.convert("HSV").getchannel("S")
    strong = sat.point(lambda v: 255 if v > 60 else 0)
    return ImageStat.Stat(strong).mean[0] / 255 > 0.05


def _on_white(img: Image.Image) -> Image.Image:
    """Transparent parts become white: tracing looks for dark ink on light paper."""
    if img.mode in ("RGBA", "LA", "PA") or (img.mode == "P" and "transparency" in img.info):
        rgba = img.convert("RGBA")
        bg = Image.new("RGBA", rgba.size, (255, 255, 255, 255))
        return Image.alpha_composite(bg, rgba).convert("RGB")
    return img.convert("RGB") if img.mode not in ("RGB", "L") else img


# ---------------------------------------------------------------- 1. prep

BORDER = 16                     # a white margin around the trimmed artwork


def prep(img: Image.Image) -> tuple[Image.Image, float]:
    """Greyscale, trim to the artwork with a 16 px white border, enlarge (300%, or less for a big
    picture), despeckle. Returns the working image and its scale against the original."""
    g = _on_white(img).convert("L")
    # Trim: what differs from the corner colour (with a little tolerance for JPEG noise).
    bg = Image.new("L", g.size, g.getpixel((0, 0)))
    box = ImageChops.difference(g, bg).point(lambda v: 255 if v > 24 else 0).getbbox()
    if box:
        g = g.crop(box)
    g = ImageOps.expand(g, border=BORDER, fill=255)
    scale = min(UPSCALE, MAX_WORK_SIDE / max(g.size))
    if abs(scale - 1) > 0.01:
        g = g.resize((max(1, round(g.width * scale)), max(1, round(g.height * scale))),
                     Image.Resampling.LANCZOS)
    return g.filter(ImageFilter.MedianFilter(3)), scale


# ---------------------------------------------------------------- 2. threshold

def _pad_edges(im: Image.Image, b: int) -> Image.Image:
    """The picture with its edge pixels stretched outwards by b, so a neighbourhood average
    near the edge sees more paper, not an invented white or black margin."""
    w, h = im.size
    out = Image.new("L", (w + 2 * b, h + 2 * b))
    out.paste(im, (b, b))
    out.paste(im.crop((0, 0, 1, h)).resize((b, h)), (0, b))
    out.paste(im.crop((w - 1, 0, w, h)).resize((b, h)), (w + b, b))
    out.paste(out.crop((0, b, w + 2 * b, b + 1)).resize((w + 2 * b, b)), (0, 0))
    out.paste(out.crop((0, h + b - 1, w + 2 * b, h + b)).resize((w + 2 * b, b)), (0, h + b))
    return out


UNEVEN_DARKER = 0.20            # ink is this much darker than its neighbourhood (measured on test 19)


def binarize(g: Image.Image, threshold: int, uneven: bool, border: int = 0) -> Image.Image:
    """Black (0) where the ink is, white (255) elsewhere, as a 1-bit image. border: the white
    margin prep added (left white)."""
    if not uneven:
        cut = threshold * 255 / 100
        return g.point(lambda v: 0 if v <= cut else 255).convert("1", dither=Image.Dither.NONE)
    # Bradley-Roth: a pixel is ink when it is clearly darker than its neighbourhood's average,
    # so a shadow across a phone photo doesn't turn into a black blob. The average is taken
    # inside prep's white margin, with the edges stretched (else the paper along the edges,
    # next to that white, would count as ink).
    core = g.crop((border, border, g.width - border, g.height - border)) if border else g
    radius = max(8, max(g.size) // 32)
    local = _pad_edges(core, 2 * radius).filter(ImageFilter.BoxBlur(radius)) \
        .crop((2 * radius, 2 * radius, 2 * radius + core.width, 2 * radius + core.height))
    darker = ImageChops.subtract(local.point(lambda v: v * (1 - UNEVEN_DARKER)), core)
    ink = darker.point(lambda v: 0 if v > 0 else 255)
    if border:
        full = Image.new("L", g.size, 255)
        full.paste(ink, (border, border))
        ink = full
    return ink.convert("1", dither=Image.Dither.NONE)


def threshold_strip(g: Image.Image, wd: Path) -> list[dict]:
    """The 8 choices as small pictures, for the person to click (a contact sheet)."""
    small = g.copy()
    small.thumbnail((360, 240))
    out = []
    (wd / "previews").mkdir(exist_ok=True)
    for t in THRESHOLDS:
        name = f"previews/th{t}.png"
        binarize(small, t, False).convert("L").save(wd / name)
        out.append({"threshold": t, "image": name})
    return out


# ---------------------------------------------------------------- 3-4. trace and clean

def run_potrace(bw: Image.Image, out: Path, backend: str, simpler: bool, dpi: float,
                speck: int | None = None):
    """speck: specks smaller than this many pixels are dropped (default 4, simpler 16)."""
    pbm = out.with_suffix(".pbm")
    bw.save(pbm)
    cmd = [POTRACE, "-b", backend, "-o", str(out),
           "--turdsize", str(speck or (16 if simpler else 4)), "--alphamax", "1.0",
           "--opttolerance", "2.0" if simpler else "0.3",
           "-r", f"{dpi:.3f}", str(pbm)]
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=POTRACE_TIMEOUT,
                           **fixer.NO_WINDOW)
    except subprocess.TimeoutExpired:
        raise fixer.FixError("error", "Tracing took too long: the picture has too much fine detail "
                             "(a photo?). Try “Simpler shapes”, or a cleaner picture.")
    except OSError:
        raise fixer.FixError("error", "The tracer (potrace) is missing. See Setup.")
    finally:
        pbm.unlink(missing_ok=True)
    if p.returncode != 0 or not out.exists():
        raise fixer.FixError("error", "Tracing failed: " + (p.stderr.strip()[:200] or "potrace stopped"))


def clean_svg(path: Path) -> int:
    """No metadata or comments, every fill pure black, no strokes. Returns the node count."""
    s = path.read_text(encoding="utf-8")
    s = re.sub(r"<!DOCTYPE[^>]*>\s*", "", s)
    s = re.sub(r"<metadata>.*?</metadata>\s*", "", s, flags=re.S)
    s = re.sub(r"<!--.*?-->\s*", "", s, flags=re.S)
    s = re.sub(r"<title>.*?</title>\s*", "", s, flags=re.S)
    s = re.sub(r'fill="(?!none)[^"]*"', 'fill="#000000"', s)
    s = re.sub(r'stroke="(?!none)[^"]*"', 'stroke="none"', s)
    s = re.sub(r"\n{2,}", "\n", s).strip() + "\n"
    path.write_text(s, encoding="utf-8")
    return count_nodes(s)


_ARGS = {"m": 2, "l": 2, "c": 6, "s": 4, "q": 4, "t": 2, "a": 7, "h": 1, "v": 1}


def count_nodes(svg_text: str) -> int:
    """Path segments: potrace writes run-length paths, so one letter can carry many segments;
    each letter's numbers divided by its argument count."""
    d = " ".join(re.findall(r'\sd="([^"]*)"', svg_text))
    total = 0
    for letter, run in re.findall(r"([MmLlCcSsQqTtAaHhVv])([^MmLlCcSsQqTtAaHhVv]*)", d):
        n = len(re.findall(r"-?\d*\.?\d+(?:[eE][-+]?\d+)?", run))
        total += max(1, n // _ARGS.get(letter.lower(), 2))
    return total


# ---------------------------------------------------------------- 5. emit and check

def render_pdf(pdf: Path, size: tuple[int, int], transparent: bool) -> Image.Image:
    import pypdfium2 as pdfium
    with fixer.PDFIUM_LOCK:
        doc = pdfium.PdfDocument(str(pdf))
        try:
            page = doc[0]
            scale = size[0] / page.get_width()
            img = page.render(scale=scale, fill_color=(255, 255, 255, 0 if transparent else 255)).to_pil()
        finally:
            doc.close()
    img = img.convert("RGBA" if transparent else "L")
    return img if img.size == size else img.resize(size, Image.Resampling.LANCZOS)


def make_cdr(svg: Path, cdr: Path, r: fixer.Result) -> bool:
    if not Path(fixer.TRACEDRAW).exists():
        r.say("warn", "CDR not made: tracedraw-cli was not found.")
        return False
    env = dict(os.environ, TRACEDRAW_CDR_VERSION=CDR_VERSION)
    try:
        p = subprocess.run([fixer.TRACEDRAW, "convert", str(svg), str(cdr)], env=env,
                           capture_output=True, text=True, timeout=fixer.GS_TIMEOUT, **fixer.NO_WINDOW)
    except subprocess.TimeoutExpired:
        r.say("warn", "CDR not made: TraceDraw took too long.")
        return False
    if p.returncode != 0 or not cdr.exists():
        r.say("warn", "CDR not made: " + (p.stderr.strip().splitlines() or ["TraceDraw failed"])[-1])
        return False
    chk = subprocess.run([fixer.TRACEDRAW, "check", str(cdr)], capture_output=True, text=True,
                         timeout=120, **fixer.NO_WINDOW)
    lines = [ln.split(": ", 1)[-1] for ln in (chk.stdout + chk.stderr).splitlines()
             if ": obj " in ln and "ends back at its start" not in ln
             and "reaches beyond the points" not in ln]
    if lines:
        r.say("warn", f"TraceDraw found {len(lines)} issue(s) in the CDR, e.g. {lines[0][:150]}")
    return True


def process(img: Image.Image, stem: str, wd: Path, r: fixer.Result, opts: TraceOpts):
    t0 = time.time()
    r.picture = True
    r.pages = 1
    r.say("info", f"Picture, {img.width}×{img.height} px.")
    if colourful(img):
        r.say("warn", "This picture has colours. The result is black only: pick the line "
              "thickness that keeps what you need.")
    g, scale = prep(img)
    if not opts.uneven:
        r.thresholds = threshold_strip(g, wd)
    # "Simpler": smooth the edges a little first (a re-trace from a smooth drawing works for the
    # same reason); measured 23-28% fewer nodes on two detailed motifs, the look unchanged.
    bw = binarize(g.filter(ImageFilter.GaussianBlur(1.0)) if opts.simpler else g,
                  opts.threshold, opts.uneven, border=round(BORDER * scale))
    # A phone photo's grain makes specks: drop those up to the usual speck size in the ORIGINAL
    # picture's pixels (4, or 16 for simpler), i.e. scaled to the working size. Lines are kept.
    speck = round((16 if opts.simpler else 4) * scale * scale) if opts.uneven else None
    if ImageStat.Stat(bw.convert("L")).mean[0] > 254.5:
        raise fixer.FixError("error", "Nothing dark enough to trace at this line thickness. "
                             "Pick a thicker one (a higher %).")
    if ImageStat.Stat(bw.convert("L")).mean[0] < 0.5:
        raise fixer.FixError("error", "Everything turned black at this line thickness. "
                             "Pick a thinner one (a lower %).")

    # The vector's size: the original picture's pixels at 300 ppi.
    dpi = PICTURE_PPI * scale
    svg, pdf = wd / "trace.svg", wd / f"{stem}.pdf"
    run_potrace(bw, svg, "svg", opts.simpler, dpi, speck)
    run_potrace(bw, pdf, "pdf", opts.simpler, dpi, speck)
    nodes = clean_svg(svg)
    how = "uneven-light threshold" if opts.uneven else f"line thickness {opts.threshold}%"
    r.say("ok", f"Traced with potrace ({how}{', simpler shapes' if opts.simpler else ''}): "
          f"{nodes:,} nodes, pure black.")
    if nodes > HEAVY_NODES:
        # Only a note: detailed clipart is often this heavy, and that is fine.
        r.say("info", f"{nodes:,} nodes: detailed, so slower to edit in CorelDRAW."
              + (" Turn on “Simpler shapes” for fewer." if not opts.simpler else ""))

    # Check: the curves, drawn back, cover the same ink as the black-and-white picture. Compared
    # at the picture's own size (as it is seen), not the 3x working size, where a half-pixel shift
    # along every thin line would count as a difference.
    small = (max(1, round(bw.width / scale)), max(1, round(bw.height / scale)))
    ink_a = bw.convert("L").point(lambda v: 255 - v).resize(small, Image.Resampling.BOX)
    ink_b = render_pdf(pdf, bw.size, transparent=False).point(lambda v: 255 - v) \
        .resize(small, Image.Resampling.BOX)
    diff = ImageStat.Stat(ImageChops.difference(ink_a, ink_b)).mean[0]
    ink = max(ImageStat.Stat(ink_a).mean[0], 0.01)
    match = max(0.0, 100 - diff / ink * 100)
    if match < 80:              # a rough 300 px JPEG, well traced, measures ~88%
        r.say("warn", f"The curves differ from the picture more than expected ({match:.0f}% match). "
              "Compare the preview.")
    else:
        r.say("ok", f"Checked: the curves match the black-and-white picture ({match:.1f}%).")

    # PNG: drawn from the curves, transparent, 2000 px on the long edge.
    side = PNG_SIDE / max(bw.size)
    png_size = (max(1, round(bw.width * side)), max(1, round(bw.height * side)))
    png = wd / f"{stem}.png"
    render_pdf(pdf, png_size, transparent=True).save(png, dpi=(PICTURE_PPI, PICTURE_PPI))

    cdr = wd / f"{stem}.cdr"
    if make_cdr(svg, cdr, r):
        fixer._add_file(r, f"CorelDRAW file (CDR v{CDR_VERSION})", cdr)
        r.say("info", f"CDR saved as version {CDR_VERSION}: opens in CorelDRAW X5 and every newer one.")
    fixer._add_file(r, "PDF (curves)", pdf)
    fixer._add_file(r, "PNG (transparent)", png)
    svg.unlink(missing_ok=True)

    # Preview: the picture (trimmed, as traced) against the curves, same size.
    prev = wd / "previews"
    prev.mkdir(exist_ok=True)
    w = fixer.PREVIEW_WIDTH
    size = (w, max(1, round(g.height * w / g.width)))
    g.resize(size, Image.Resampling.LANCZOS).save(prev / "p1-original.png")
    render_pdf(pdf, size, transparent=False).save(prev / "p1-result.png")
    r.previews.append({"page": 1, "original": "previews/p1-original.png",
                       "result": "previews/p1-result.png"})
    if not any(m["level"] in ("warn", "error") for m in r.messages):
        r.say("ok", "No problems found. Ready for CorelDRAW.")
