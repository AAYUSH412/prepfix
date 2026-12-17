"""Build the PDF fixer's test set: one file per known CorelDRAW failure.

Most files are SIMULATIONS of real-world failures. Real failing customer files
replace them as the designers send them in. Run with PyMuPDF available:

    uv run --with pymupdf --with pillow testset/make_testset.py testset/pdfs [real_file_03.pdf]

File 03 is a real PDF with soft masks that rendered black; it is not in the repository, so
it is only made when you pass such a file. The Gujarati line uses Hind Vadodara (SIL OFL,
Google Fonts) when it is installed or HIND_FONT points at it; otherwise it is skipped.
"""
import io, os, random, shutil, sys
import fitz  # PyMuPDF
from PIL import Image, ImageDraw

OUT = sys.argv[1]
QR = sys.argv[2] if len(sys.argv) > 2 else None
os.makedirs(OUT, exist_ok=True)
MM = 72 / 25.4
HIND = os.environ.get("HIND_FONT") or os.path.expanduser("~/Library/Fonts/HindVadodara-Regular.ttf")
A5 = (148 * MM, 210 * MM)


def p(name):
    return os.path.join(OUT, name)


def card(page, title="Test card"):
    """A small wedding-card-like page: frame, English and Gujarati text, shapes."""
    w, h = page.rect.width, page.rect.height
    page.draw_rect(fitz.Rect(20, 20, w - 20, h - 20), color=(0.6, 0.1, 0.1), width=2)
    page.insert_text((50, 90), title, fontname="helv", fontsize=20)
    if os.path.exists(HIND):
        page.insert_font(fontname="hind", fontfile=HIND)
        page.insert_text((50, 130), "શ્રી ગણેશાય નમઃ", fontname="hind", fontsize=22)
        page.insert_text((50, 165), "ચિ. રાહુલ  સંગ  ચિ. પ્રિયા", fontname="hind", fontsize=16)
    for i in range(6):
        page.draw_circle((w / 2, h - 150), 20 + i * 12, color=(0.8, 0.5, 0.1), width=1)


def raw_pdf(objs, version="1.7", junk_after_header=b""):
    """Write a PDF by hand. objs: list of bytes (object bodies, 1-based)."""
    out = io.BytesIO()
    out.write(f"%PDF-{version}\n%\xe2\xe3\xcf\xd3\n".encode("latin-1"))
    out.write(junk_after_header)
    offs = []
    real = len(junk_after_header)  # offsets are recorded as if the junk were absent
    for i, body in enumerate(objs, 1):
        offs.append(out.tell() - real)
        out.write(f"{i} 0 obj\n".encode() + body + b"\nendobj\n")
    x = out.tell() - real
    out.write(f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n".encode())
    for o in offs:
        out.write(f"{o:010d} 00000 n \n".encode())
    out.write(f"trailer\n<< /Size {len(objs) + 1} /Root 1 0 R >>\nstartxref\n{x}\n%%EOF\n".encode())
    return out.getvalue()


def stream(content: bytes, extra=b""):
    return b"<< /Length %d %s>>\nstream\n" % (len(content), extra) + content + b"\nendstream"


manifest = []


def note(name, what, expect):
    manifest.append((name, what, expect))


# 01 control: a clean file that should pass straight through
d = fitz.open(); card(d.new_page(width=A5[0], height=A5[1]), "01 control"); d.save(p("01-control-normal.pdf"))
note("01-control-normal.pdf", "Clean card, embedded fonts (control)", "passes, nothing to fix")

# 02 soft-mask images + opacity (the black-box case)
d = fitz.open(); pg = d.new_page(width=A5[0], height=A5[1])
pg.draw_rect(pg.rect, fill=(0.95, 0.85, 0.6), color=None)
im = Image.new("RGBA", (800, 800), (0, 0, 0, 0)); dr = ImageDraw.Draw(im)
for r in range(380, 0, -20):
    dr.ellipse((400 - r, 400 - r, 400 + r, 400 + r), fill=(180, 20, 60, int(255 * (1 - r / 400))))
buf = io.BytesIO(); im.save(buf, "PNG")
pg.insert_image(fitz.Rect(60, 150, 360, 450), stream=buf.getvalue())
pg.draw_rect(fitz.Rect(40, 480, 380, 560), fill=(0.1, 0.3, 0.8), color=None, fill_opacity=0.45)
card(pg, "02 transparency")
d.save(p("02-transparency-softmask.pdf"))
note("02-transparency-softmask.pdf", "PNG with alpha (SMask) and 45% opacity shape", "flattened, no black boxes")

# 03 the real Google QR PDF that showed black in TraceDraw
if QR:
    shutil.copy(QR, p("03-real-google-qr.pdf"))
    note("03-real-google-qr.pdf", "REAL file: Google review PDF, soft masks rendered black", "flattened, matches original")

# 04 legacy Gujarati font, not embedded -> gibberish on a PC without SHREE-GUJ7
content = b"BT /F1 28 Tf 60 500 Td (\xa9I g\xf8E\xa3aAy nm:) Tj ET\nBT /F2 18 Tf 60 440 Td (Legacy SHREE-GUJ7 text above, font not embedded) Tj ET"
objs = [
    b"<< /Type /Catalog /Pages 2 0 R >>",
    b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
    b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 420 595] /Contents 4 0 R "
    b"/Resources << /Font << /F1 5 0 R /F2 6 0 R >> >> >>",
    stream(content),
    b"<< /Type /Font /Subtype /TrueType /BaseFont /SHREE-GUJ7 /FirstChar 32 /LastChar 255 "
    b"/Widths [" + b" 500" * 224 + b"] /FontDescriptor 7 0 R >>",
    b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    b"<< /Type /FontDescriptor /FontName /SHREE-GUJ7 /Flags 32 /FontBBox [0 -250 1000 900] "
    b"/ItalicAngle 0 /Ascent 900 /Descent -250 /CapHeight 700 /StemV 80 >>",
]
open(p("04-legacy-gujarati-font-not-embedded.pdf"), "wb").write(raw_pdf(objs))
note("04-legacy-gujarati-font-not-embedded.pdf", "Old SHREE-GUJ7 font referenced, not embedded", "report: font missing, text will be wrong")

# 05 owner (permissions) password only
d = fitz.open(); card(d.new_page(width=A5[0], height=A5[1]), "05 permissions locked")
d.save(p("05-owner-password.pdf"), encryption=fitz.PDF_ENCRYPT_AES_256, owner_pw="owner-secret",
       user_pw="", permissions=fitz.PDF_PERM_ACCESSIBILITY)
note("05-owner-password.pdf", "AES-256, permissions password only (no copy/edit/print)", "restriction removed, fixed")

# 06 open password
d = fitz.open(); card(d.new_page(width=A5[0], height=A5[1]), "06 needs password 1234")
d.save(p("06-open-password-1234.pdf"), encryption=fitz.PDF_ENCRYPT_AES_256, owner_pw="owner-secret", user_pw="1234")
note("06-open-password-1234.pdf", "Needs a password to open (1234)", "asks for password; works with 1234")

# 07 oversized flex banner: 6000 x 3000 mm (> 200 in)
d = fitz.open(); pg = d.new_page(width=6000 * MM, height=3000 * MM)
pg.draw_rect(pg.rect, fill=(0.9, 0.2, 0.2), color=None)
pg.insert_text((2000, 4000), "07 OVERSIZED 6m x 3m BANNER", fontname="helv", fontsize=600)
d.save(p("07-oversized-6000x3000mm.pdf"))
note("07-oversized-6000x3000mm.pdf", "Page 6000 x 3000 mm, over CorelDRAW's 200 in limit", "scaled down, scale in report")

# 08 huge raster image in a small page
random.seed(1)
im = Image.new("RGB", (7000, 7000))
im.putdata([(x * 37 % 256, (x * 11 + random.randint(0, 40)) % 256, 120) for x in range(7000 * 7000)])
buf = io.BytesIO(); im.save(buf, "JPEG", quality=88)
d = fitz.open(); pg = d.new_page(width=A5[0], height=A5[1]); pg.insert_image(pg.rect, stream=buf.getvalue())
d.save(p("08-huge-image-7000px-on-A5.pdf"))
note("08-huge-image-7000px-on-A5.pdf", "7000x7000 px photo on an A5 page (~1200 dpi)", "downsampled to 300 dpi")

# 09 broken cross-reference: every object offset is wrong
objs = [
    b"<< /Type /Catalog /Pages 2 0 R >>",
    b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
    b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 420 595] /Contents 4 0 R "
    b"/Resources << /Font << /F1 5 0 R >> >> >>",
    stream(b"BT /F1 24 Tf 60 500 Td (09 broken xref table) Tj ET"),
    b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
]
open(p("09-broken-xref.pdf"), "wb").write(raw_pdf(objs, junk_after_header=b"% " + b"X" * 300 + b"\n"))
note("09-broken-xref.pdf", "All xref offsets point to the wrong place", "structure rebuilt")

# 10 truncated download (first 60% of 02)
b = open(p("02-transparency-softmask.pdf"), "rb").read()
open(p("10-truncated-download.pdf"), "wb").write(b[: int(len(b) * 0.6)])
note("10-truncated-download.pdf", "Half-downloaded file, no %%EOF", "report: ask customer to resend")

# 11 fake .pdf (really a WebP image)
im = Image.new("RGB", (1200, 630), (30, 90, 160)); ImageDraw.Draw(im).text((40, 40), "11 I am a WebP", fill="white")
im.save(p("11-fake-pdf-actually-webp.pdf"), "WEBP")
note("11-fake-pdf-actually-webp.pdf", "WebP image renamed to .pdf", "detected as WebP, converted")

# 12 Illustrator-style hybrid: big private data blob in PieceInfo
blob = os.urandom(3_000_000)
objs = [
    b"<< /Type /Catalog /Pages 2 0 R >>",
    b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
    b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 420 595] /Contents 4 0 R "
    b"/Resources << /Font << /F1 5 0 R >> >> /PieceInfo << /Illustrator 6 0 R >> >>",
    stream(b"0.2 0.5 0.2 rg 60 300 300 200 re f BT /F1 22 Tf 60 520 Td (12 hybrid AI PDF) Tj ET"),
    b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    b"<< /LastModified (D:20261210) /Private 7 0 R >>",
    stream(blob, b"/AIMetaData true "),
]
open(p("12-illustrator-hybrid-private-data.pdf"), "wb").write(raw_pdf(objs, version="1.6"))
note("12-illustrator-hybrid-private-data.pdf", "SIMULATED Illustrator private data (3 MB PieceInfo)", "private data stripped, file smaller")

# 13 heavy vector: 40,000 paths
d = fitz.open(); pg = d.new_page(width=A5[0], height=A5[1]); sh = pg.new_shape(); random.seed(2)
for _ in range(40000):
    x, y = random.uniform(20, A5[0] - 20), random.uniform(20, A5[1] - 20)
    sh.draw_bezier((x, y), (x + 4, y - 6), (x + 8, y + 6), (x + 12, y))
sh.finish(color=(0.2, 0.2, 0.2), width=0.3); sh.commit()
d.save(p("13-heavy-vector-40k-paths.pdf"))
note("13-heavy-vector-40k-paths.pdf", "40,000 vector curves (GIS/clipart-heavy)", "passes; checks speed")

# 14 blend modes (Multiply / Screen) via ExtGState
content = (b"/GS1 gs 1 0 0 rg 60 300 200 200 re f\n/GS2 gs 0 0 1 rg 160 220 200 200 re f\n"
           b"/GS0 gs BT /F1 22 Tf 60 540 Td (14 blend modes) Tj ET")
objs = [
    b"<< /Type /Catalog /Pages 2 0 R >>",
    b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
    b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 420 595] /Contents 4 0 R /Group << /S /Transparency /CS /DeviceRGB >> "
    b"/Resources << /Font << /F1 5 0 R >> /ExtGState << /GS0 6 0 R /GS1 7 0 R /GS2 8 0 R >> >> >>",
    stream(content),
    b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    b"<< /Type /ExtGState /BM /Normal /ca 1 >>",
    b"<< /Type /ExtGState /BM /Multiply /ca 0.8 >>",
    b"<< /Type /ExtGState /BM /Screen /ca 0.7 >>",
]
open(p("14-blend-modes.pdf"), "wb").write(raw_pdf(objs))
note("14-blend-modes.pdf", "Multiply and Screen blend modes", "flattened, colours preserved")

# 15 twenty pages, mixed (speed test)
d = fitz.open()
for i in range(20):
    pg = d.new_page(width=A5[0], height=A5[1]); card(pg, f"15 page {i + 1}")
    if i % 2 == 0:
        pg.draw_rect(fitz.Rect(40, 420, 380, 500), fill=(0.1, 0.6, 0.3), color=None, fill_opacity=0.5)
d.save(p("15-twenty-pages-mixed.pdf"), garbage=3, deflate=True, use_objstms=1)
note("15-twenty-pages-mixed.pdf", "20 pages, opacity on half, object streams (Canva-like packing)", "all 20 pages fixed; speed")


# ---- Phase 2: black-and-white pictures, traced to CDR + PDF + PNG (all drawn here, no real files)
def line_art(w, h, ink=(20, 20, 20), paper=(255, 255, 255)):
    """Clipart-like line art: a frame, circles, a lotus of petals, dots and a word."""
    s = 4                                                     # drawn big, then shrunk: soft grey edges
    im = Image.new("RGB", (w * s, h * s), paper); dr = ImageDraw.Draw(im)
    W, H = w * s, h * s
    dr.rounded_rectangle([20 * s, 20 * s, W - 20 * s, H - 20 * s], radius=30 * s, outline=ink, width=6 * s)
    cx, cy = W // 2, int(H * .45)
    for r in (120, 90, 60):
        dr.ellipse([cx - r * s, cy - r * s, cx + r * s, cy + r * s], outline=ink, width=5 * s)
    import math
    for i in range(10):                                       # lotus petals
        a = math.pi * (i / 9)
        x, y = cx + math.cos(a) * 170 * s, int(H * .78) - math.sin(a) * 60 * s
        dr.ellipse([x - 26 * s, y - 14 * s, x + 26 * s, y + 14 * s], outline=ink, width=4 * s)
    for i in range(16):                                       # a ring of dots
        a = 2 * math.pi * i / 16
        x, y = cx + math.cos(a) * 150 * s, cy + math.sin(a) * 150 * s
        dr.ellipse([x - 7 * s, y - 7 * s, x + 7 * s, y + 7 * s], fill=ink)
    dr.line([(60 * s, H - 60 * s), (W - 60 * s, H - 60 * s)], fill=ink, width=5 * s)
    return im.resize((w, h), Image.LANCZOS)


# 16 a scan saved as PDF (macOS Preview / WhatsApp style): one JPEG with /Interpolate true and an
# ICC profile. Ghostscript turned such a file into ~855,000 tiny boxes and the app hung (2026-12-12).
from PIL import ImageCms  # noqa: E402
buf = io.BytesIO(); line_art(900, 600).save(buf, "JPEG", quality=85)
d = fitz.open(); pg = d.new_page(width=900 * .48, height=600 * .48)
xref = pg.insert_image(pg.rect, stream=buf.getvalue())
icc = d.get_new_xref()
d.update_object(icc, "<< /N 3 >>")
d.update_stream(icc, ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB")).tobytes())
d.xref_set_key(xref, "ColorSpace", f"[/ICCBased {icc} 0 R]")
d.xref_set_key(xref, "Interpolate", "true")
d.save(p("16-scan-only-pdf.pdf"))
note("16-scan-only-pdf.pdf", "A line-art JPEG saved as PDF (/Interpolate, ICC), like macOS Preview makes",
     "B/W tab: traced like a picture, fast; PDF tab: fixed, no hang")

# 17 clipart line art, small and soft (a low-quality download)
line_art(600, 420).save(p("17-bw-line-art.png"))
note("17-bw-line-art.png", "Black-and-white line art, 600x420 PNG with grey edges", "traced: CDR v15, PDF, PNG")

# 18 a cut-out logo: black shapes on a transparent background
im = Image.new("RGBA", (400, 400), (0, 0, 0, 0)); dr = ImageDraw.Draw(im)
dr.ellipse([40, 40, 360, 360], fill=(0, 0, 0, 255)); dr.ellipse([120, 120, 280, 280], fill=(0, 0, 0, 0))
dr.rectangle([185, 20, 215, 380], fill=(0, 0, 0, 255))
im.save(p("18-transparent-logo.png"))
note("18-transparent-logo.png", "Cut-out logo: black shapes, transparent background", "traced; transparent parts are paper")

# 19 a phone photo of a drawing: grey paper, a shadow across one side, a little noise
im = line_art(700, 490, ink=(60, 55, 50), paper=(215, 210, 200)).convert("L")
shade = Image.linear_gradient("L").rotate(90).resize(im.size).point(lambda v: 60 + v * 0.75)   # dark left
im = Image.composite(im, Image.new("L", im.size, 0), shade.point(lambda v: v))
random.seed(19); im.putdata([max(0, min(255, v + random.randint(-12, 12))) for v in im.getdata()])
im.convert("RGB").save(p("19-phone-photo-uneven.jpg"), quality=80)
note("19-phone-photo-uneven.jpg", "Phone photo of a drawing: grey paper, a shadow, noise", "traced with Uneven light")

# 20 a colour picture: traced as black only, with a warning
im = line_art(600, 420, ink=(200, 30, 40)); ImageDraw.Draw(im).rectangle([40, 300, 560, 380], fill=(30, 120, 220))
im.save(p("20-colour-art.png"))
note("20-colour-art.png", "Colour art (red lines, blue panel)", "traced black only, with a colour warning")

with open(os.path.join(OUT, "MANIFEST.tsv"), "w") as f:
    f.write("file\tsimulates\texpected\n")
    for row in manifest:
        f.write("\t".join(row) + "\n")
for name, _, _ in manifest:
    print(f"{os.path.getsize(p(name)) / 1e6:8.2f} MB  {name}")
