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
EXPECT = {
    "01": ("ok", "match the original", ""),
    "02": ("ok", "Transparency found", ""),
    "03": ("ok", "Transparency found", ""),
    "04": ("ok", "is not inside the PDF and not on this computer", ""),
    "04c": ("ok", "installed on this computer", ""),   # 04 renamed to an installed SHREE font
    "05": ("ok", "restrictions were removed", ""),
    "06": ("needs_password", "locked with a password", ""),
    "06b": ("ok", "match the original", "1234"),
    "07": ("ok", "scaled to", ""),
    "08": ("ok", "File size reduced", ""),
    "09": ("ok", "match the original", ""),
    "10": ("error", "incomplete", ""),
    "11": ("not_pdf", "WebP", ""),
    "12": ("ok", "match the original", ""),
    "13": ("ok", "match the original", ""),
    "14": ("ok", "Transparency found", ""),
    "15": ("ok", "20 page", ""),
}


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
    ed = next(wd.glob("*-editable-text.pdf"))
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


def main():
    want = sys.argv[1:]
    if OUT.exists() and not want:
        shutil.rmtree(OUT)
    fails = 0
    for key, (status, text, pw) in EXPECT.items():
        prefix = key[:2]
        if want and prefix not in want and key not in want:
            continue
        src = next(PDFS.glob(f"{prefix}-*.pdf"), None)
        if src is None:
            print(f"SKIP {key} (no test file; see testset/make_testset.py)\n")
            continue
        wd = OUT / key
        if wd.exists():
            shutil.rmtree(wd)
        data = src.read_bytes()
        if key == "04c":
            data = renamed_font(src, "/SHREE_GUJ_OTF_0768")
        r = fixer.fix(data, src.name, wd, password=pw, make_cdr=(key == "01"))
        msgs = " | ".join(f"[{m['level']}] {m['text']}" for m in r.messages)
        good = r.status == status and text in msgs
        cdr = next(wd.glob("*.cdr"), None)
        if cdr and good:
            # Every filled shape of the corel-safe PDF must still be filled in the CDR
            # (open outlines lost their fill: card 78's heading vanished, 2026-12-11).
            a = filled_shapes(next(wd.glob("*-corel-safe.pdf")))
            b = filled_shapes(cdr)
            good = a == b
            msgs += f" | [test] filled shapes PDF={a} CDR={b}"
        if key == "04" and good:
            # The missing font must NOT be packed into the editable file as a look-alike.
            good = "Look-alike font packed" not in msgs and not packed(wd, "SHREE-GUJ7")
        fails += not good
        print(f"{'PASS' if good else 'FAIL'} {key} {r.status:15} {r.seconds:5.1f}s "
              f"files={[f['name'] for f in r.files]}")
        print(f"     {msgs}\n")
    print(f"{fails} failed")
    sys.exit(1 if fails else 0)


if __name__ == "__main__":
    main()
