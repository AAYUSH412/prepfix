"""Compare two tracedraw-cli builds on the fixer's outputs (PDF -> CDR v24).

    .venv/bin/python testset/compare_tracedraw.py OLD_CLI NEW_CLI

Needs testset/mac-out/run/ from run_tests.py. For each output PDF it converts to CDR with
each build, counts real findings from `check` (ignoring the cosmetic "ends back at its
start" ones), then converts the CDR back to PNG and compares it with the PDF's own render.
"""
import os
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from prepfix import fixer  # noqa: E402

RUN = ROOT / "testset/mac-out/run"
OUT = ROOT / "testset/mac-out/tracedraw-compare"
ENV = dict(os.environ, TRACEDRAW_CDR_VERSION="24")


def one(cli: str, pdf: Path, tag: str) -> str:
    cdr = OUT / f"{pdf.stem}.{tag}.cdr"
    png = OUT / f"{pdf.stem}.{tag}.png"
    t = time.time()
    p = subprocess.run([cli, "convert", str(pdf), str(cdr)], env=ENV, capture_output=True,
                       text=True, timeout=300)
    dt = time.time() - t
    if p.returncode != 0 or not cdr.exists():
        return f"FAILED ({(p.stderr.strip().splitlines() or ['?'])[-1][:50]})"
    chk = subprocess.run([cli, "check", str(cdr)], capture_output=True, text=True, timeout=120)
    lines = (chk.stdout + chk.stderr).splitlines()
    real = [ln for ln in lines if ": obj " in ln and "ends back at its start" not in ln]
    cosmetic = sum("ends back at its start" in ln for ln in lines)
    subprocess.run([cli, "convert", str(cdr), str(png)], capture_output=True, timeout=300)
    diff = "-"
    if png.exists():
        from PIL import Image
        Image.MAX_IMAGE_PIXELS = None          # our own test output; 07 is a 200-inch page
        ref = fixer.render_pages(pdf, 600)[0]
        img = Image.open(png).convert("RGB")
        diff = f"{fixer.page_diff(ref, img):.1f}"
    return f"{dt:4.1f}s {cdr.stat().st_size // 1024:5d}KB real={len(real)} cosmetic={cosmetic} diff={diff}"


def main():
    old, new = sys.argv[1], sys.argv[2]
    OUT.mkdir(parents=True, exist_ok=True)
    pdfs = sorted(RUN.glob("*/*-corel-safe.pdf")) + sorted(RUN.glob("*/*-editable-text.pdf"))
    for pdf in pdfs:
        print(f"{pdf.parent.name:4} {pdf.name[-22:]:22}  OLD {one(old, pdf, 'old')}")
        print(f"{'':27}  NEW {one(new, pdf, 'new')}")


if __name__ == "__main__":
    main()
