"""Run the PDF fixer on every test file and check the expected outcome.

    .venv/bin/python testset/run_tests.py            # all files
    .venv/bin/python testset/run_tests.py 02 06      # some files
"""
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from prepfix import fixer  # noqa: E402

PDFS = ROOT / "testset/pdfs"
OUT = ROOT / "testset/mac-out/run"

# file prefix -> (expected status, text that must appear in the messages, extra password)
# Keys ending in "e" run with editable=True (and a .cdr).
EXPECT = {
    "01": ("ok", "match the original", ""),
    "02": ("ok", "Transparency found", ""),
    "03": ("ok", "Transparency found", ""),
    "01e": ("ok", "with its text kept editable", ""),    # no transparency: CDR keeps text
    "04": ("ok", "is not inside the PDF and not on this computer", ""),
    "04e": ("ok", "is not inside the PDF and not on this computer", ""),
    "04c": ("ok", "installed on this computer", ""),   # 04 renamed to an installed SHREE font
    "05": ("ok", "restrictions were removed", ""),
    "06": ("needs_password", "locked with a password", ""),
    "06b": ("ok", "match the original", "1234"),
    "07": ("ok", "scaled to", ""),
    "08": ("ok", "File size reduced", ""),
    "09": ("ok", "match the original", ""),
    "10": ("error", "incomplete", ""),
    "11": ("ok", "Traced with potrace", ""),           # a WebP renamed .pdf: a picture, traced
    "12": ("ok", "match the original", ""),
    "13": ("ok", "match the original", ""),
    "14": ("ok", "Transparency found", ""),
    "14e": ("ok", "with text as curves", ""),          # transparency: CDR from the flattened PDF
    "15": ("ok", "20 page", ""),
    "16": ("ok", "traced as a picture", ""),           # B/W tab: a scan saved as PDF
    "16p": ("ok", "drop it on the “B/W to CDR” tab", ""),  # the same file on the PDF tab: no hang
    "17": ("ok", "Traced with potrace (line thickness 55%)", ""),
    "18": ("ok", "Traced with potrace", ""),
    "19": ("ok", "uneven-light threshold", ""),
    "20": ("ok", "This picture has colours", ""),
}

# Phase 2 (black-and-white pictures, the "B/W to CDR" tab): the trace options for each file.
PICTURES = {"11": {}, "16": {}, "17": {}, "18": {}, "19": {"uneven": True}, "20": {}}


def renamed_font(src: Path, name: str) -> bytes:
    import io
    import pikepdf
    with pikepdf.open(src) as p:
        for f in p.pages[0].Resources.Font.values():
            if "SHREE" in str(f.BaseFont):
                f.BaseFont = pikepdf.Name(name)
        buf = io.BytesIO()
        p.save(buf)
        return buf.getvalue()


def packed(wd: Path, font: str) -> bool:
    import pikepdf
    ed = next(wd.glob("*-editable.pdf"))
    with pikepdf.open(ed) as p:
        return any(font_core(n) == font and emb for n, emb in fixer.scan(p)["fonts"].items())


font_core = fixer.font_core


def filled_shapes(path: Path) -> int:
    """Paths with a fill in TraceDraw's SVG export of a PDF or CDR.
    TraceDraw's SVG export writes the FIRST page only (TRACEDRAW_PAGE applies to PNG),
    so this compares page 1."""
    import re
    import subprocess
    import tempfile
    with tempfile.TemporaryDirectory() as d:
        svg = Path(d) / "x.svg"
        subprocess.run([fixer.TRACEDRAW, "convert", str(path), str(svg)], capture_output=True)
        t = svg.read_text() if svg.exists() else ""
    return sum(1 for a in re.findall(r"<path\b([^>]*)>", t)
               if re.search(r'fill="(?!none)[^"]+"', a))


def check_trace(key: str, wd: Path, r, stem: str) -> str:
    """'' when a traced picture's files are right, else what is wrong."""
    import subprocess
    import pikepdf
    from PIL import Image
    names = {f["name"] for f in r.files}
    want = [f"{stem}.pdf", f"{stem}.png"] + ([f"{stem}.cdr"] if Path(fixer.TRACEDRAW).exists() else [])
    missing = [n for n in want if n not in names]
    if missing or len(names) != len(want):
        return f"files {sorted(names)}, expected {want}"
    text = " ".join(m["text"] for m in r.messages)
    if "Checked: the curves match" not in text:
        return "the curves don't match the picture"
    png = Image.open(wd / f"{stem}.png")
    if png.mode != "RGBA" or max(png.size) != 2000 or png.getpixel((0, 0))[3] != 0:
        return f"PNG is {png.mode} {png.size}, corner alpha {png.getpixel((0, 0))[-1]}"
    # Where the PNG is solid, it must be black: the brightest colour under a solid mask.
    from PIL import ImageChops
    solid = png.getchannel("A").point(lambda v: 255 if v > 200 else 0)
    brightest = ImageChops.multiply(png.convert("L"), solid).getextrema()[1]
    if solid.getbbox() is None or brightest > 40:
        return "PNG is not pure black on transparent"
    with pikepdf.open(wd / f"{stem}.pdf") as p:
        page = p.pages[0]
        if any(x.get("/Subtype") == "/Image" for x in (page.Resources.get("/XObject") or {}).values()):
            return "PDF has a picture inside, not only curves"
        ops = {str(op) for _, op in pikepdf.parse_content_stream(page)}
        if "c" not in ops and "l" not in ops:
            return "PDF has no curves"
    cdr = wd / f"{stem}.cdr"
    if cdr.exists():
        info = subprocess.run([fixer.TRACEDRAW, "info", str(cdr)], capture_output=True, text=True).stdout
        if "CDR version 15" not in info:
            return "CDR is not version 15"
        a, b = filled_shapes(wd / f"{stem}.pdf"), filled_shapes(cdr)
        if a != b or a == 0:
            return f"filled shapes PDF={a} CDR={b}"
    if key == "16" and r.seconds > 60:
        return f"took {r.seconds} s"
    return ""


def main():
    want = sys.argv[1:]
    if OUT.exists() and not want:
        shutil.rmtree(OUT)
    fails = 0
    for key, (status, text, pw) in EXPECT.items():
        prefix = key[:2]
        if want and prefix not in want and key not in want:
            continue
        src = next(iter(sorted(PDFS.glob(f"{prefix}-*"))), None)
        if src is None:
            print(f"SKIP {key} (no test file; see testset/make_testset.py)\n")
            continue
        if key == "04c" and "shreegujotf0768" not in fixer.installed_fonts():
            # Needs SHREE7.TTF (SHREE_GUJ_OTF_0768) installed or in the fonts folder; a
            # build machine doesn't have it.
            print(f"SKIP {key} (font SHREE_GUJ_OTF_0768 is not installed here)\n")
            continue
        wd = OUT / key
        if wd.exists():
            shutil.rmtree(wd)
        data = src.read_bytes()
        if key == "04c":
            data = renamed_font(src, "/SHREE_GUJ_OTF_0768")
        editable = key.endswith("e") or key == "04c"
        if key in PICTURES:
            r = fixer.fix(data, src.name, wd, mode="trace", trace_opts=PICTURES[key])
            msgs = " | ".join(f"[{m['level']}] {m['text']}" for m in r.messages)
            good = r.status == status and text in msgs
            if good:
                why = check_trace(key, wd, r, fixer.safe_stem(src.name))
                good = not why
                msgs += f" | [test] {why or 'CDR v15, PDF curves, PNG transparent black, shapes equal'}"
            fails += not good
            print(f"{'PASS' if good else 'FAIL'} {key} {r.status:15} {r.seconds:5.1f}s "
                  f"files={[f['name'] for f in r.files]}")
            print(f"     {msgs}\n")
            continue
        r = fixer.fix(data, src.name, wd, password=pw, editable=editable,
                      make_cdr=key in ("01", "01e", "14e", "16p"))
        if key == "16p" and r.seconds > 60:
            print(f"FAIL {key}: took {r.seconds} s (the /Interpolate hang)")
            fails += 1
            continue
        # One PDF is handed over (plus the .cdr when asked).
        pdfs = [f["name"] for f in r.files if f["name"].endswith(".pdf")]
        if r.status == "ok" and pdfs != [f"{src.stem}-{'editable' if editable else 'fixed'}.pdf"]:
            print(f"FAIL {key}: expected one PDF, got {pdfs}")
            fails += 1
            continue
        msgs = " | ".join(f"[{m['level']}] {m['text']}" for m in r.messages)
        good = r.status == status and text in msgs
        cdr = next(wd.glob("*.cdr"), None)
        if cdr and good and not editable:
            # Every filled shape of the corel-safe PDF must still be filled in the CDR
            # (open outlines lost their fill: card 78's heading vanished, 2026-12-11).
            a = filled_shapes(next(wd.glob("*-fixed.pdf")))
            b = filled_shapes(cdr)
            good = a == b
            msgs += f" | [test] filled shapes PDF={a} CDR={b}"
        if key == "04e" and good:
            # The missing font must NOT be packed into the editable file as a look-alike.
            good = "Look-alike font packed" not in msgs and not packed(wd, "SHREE-GUJ7")
        if key == "04c" and good:
            # The installed font must really be used (packed into the editable file),
            # not only reported: the packaged app has no fontconfig to find it.
            good = packed(wd, "SHREE_GUJ_OTF_0768")
            msgs += f" | [test] installed font packed={good}"
        fails += not good
        print(f"{'PASS' if good else 'FAIL'} {key} {r.status:15} {r.seconds:5.1f}s "
              f"files={[f['name'] for f in r.files]}")
        print(f"     {msgs}\n")
    print(f"{fails} failed")
    sys.exit(1 if fails else 0)


if __name__ == "__main__":
    main()
