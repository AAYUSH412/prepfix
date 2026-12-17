"""prepfix: the PDF fixer on the command line (for people, scripts and AI agents).

    prepfix card.pdf                    # writes card-fixed.pdf next to it
    prepfix *.pdf --cdr -o fixed/       # also a CorelDRAW .cdr, into fixed/
    prepfix card.pdf --editable         # card-editable.pdf instead: text stays editable
    prepfix card.pdf --json             # one JSON object per file, for scripts and agents
    prepfix logo.png                    # a black-and-white picture: logo.cdr, logo.pdf, logo.png
    prepfix scan.pdf --trace            # a PDF that is one scanned picture, traced the same way
    prepfix --doctor                    # are Ghostscript, TraceDraw and potrace installed?

Exit code: 0 all files fixed, 1 at least one file was not, 2 bad usage or setup.
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from . import __version__, fixer

ICON = {"ok": "✓", "info": "·", "warn": "!", "error": "✗"}


def fix_file(path: str | Path, out_dir: str | Path | None = None, *, cdr: bool = False,
             cmyk: bool = False, password: str = "", previews: bool = False,
             editable: bool = False, mode: str = "fix", trace_opts: dict | None = None) -> dict:
    """Fix one file and put the results in out_dir (default: the input's folder).
    Returns a plain dict (status, messages, files with full paths). Never raises for a bad
    customer file; status tells what happened."""
    src = Path(path).expanduser().resolve()
    out = Path(out_dir).expanduser().resolve() if out_dir else src.parent
    result = {"input": str(src), "status": "error", "kind": "", "pages": 0, "seconds": 0.0,
              "messages": [], "files": []}
    if not src.is_file():
        result["messages"] = [{"level": "error", "text": f"File not found: {src}"}]
        return result
    if src.stat().st_size > fixer.MAX_BYTES:
        result["messages"] = [{"level": "error", "text": "The file is over the 50 MB limit."}]
        return result
    out.mkdir(parents=True, exist_ok=True)
    # Work in a temporary folder so the input copies and scratch files never reach out_dir.
    with tempfile.TemporaryDirectory(prefix="prepfix-") as tmp:
        r = fixer.fix(src.read_bytes(), src.name, Path(tmp), password=password,
                      cmyk=cmyk, make_cdr=cdr, editable=editable, mode=mode,
                      trace_opts=trace_opts)
        for f in r.files:
            dst = out / f["name"]
            shutil.move(str(Path(tmp) / f["name"]), dst)
            result["files"].append({"label": f["label"], "path": str(dst), "size": f["size"]})
        if previews and r.previews:
            pdir = out / f"{fixer.safe_stem(src.name)}-previews"
            shutil.rmtree(pdir, ignore_errors=True)
            shutil.copytree(Path(tmp) / "previews", pdir)
            result["previews"] = str(pdir)
    result.update(status=r.status, kind=r.kind, pages=r.pages, seconds=r.seconds,
                  messages=r.messages)
    return result


def _tracedraw_version() -> str | None:
    """tracedraw-cli has no --version; it prints its usage. Read the version from the
    source tree when it is our own build, else just say it runs."""
    exe = shutil.which(fixer.TRACEDRAW) or fixer.TRACEDRAW
    try:
        p = subprocess.run([exe], capture_output=True, text=True, timeout=20, **fixer.NO_WINDOW)
    except (OSError, subprocess.TimeoutExpired):
        return None
    if "tracedraw-cli convert" not in p.stdout + p.stderr:
        return None
    label = Path(exe).with_name("tracedraw-cli.version")   # written by the desktop build
    if label.exists():
        return f"TraceDraw {label.read_text().strip()}"
    cargo = Path(exe).resolve().parents[2] / "Cargo.toml"
    if cargo.exists():
        import re
        m = re.search(r'^version\s*=\s*"([^"]+)"', cargo.read_text(), re.M)
        if m:
            return f"TraceDraw {m.group(1)} (own build)"
    return "installed"


def doctor() -> dict:
    """What the fixer needs, and whether this computer has it."""
    def version(cmd):
        try:
            p = subprocess.run(cmd, capture_output=True, text=True, timeout=20,
                               **fixer.NO_WINDOW)
            return (p.stdout or p.stderr).strip().splitlines()[0] if p.returncode == 0 else None
        except (OSError, subprocess.TimeoutExpired, IndexError):
            return None
    from . import trace
    gs = version([fixer.GS, "--version"])
    pt = version([trace.POTRACE, "--version"])
    pt = pt.split(". Copyright")[0] if pt else pt          # "potrace 1.16"
    td = _tracedraw_version()
    return {
        "prepfix": __version__,
        "ghostscript": {"path": fixer.GS, "version": gs, "needed": "always"},
        "tracedraw_cli": {"path": fixer.TRACEDRAW, "version": td, "needed": "for .cdr files"},
        "potrace": {"path": trace.POTRACE, "version": pt, "needed": "to trace black-and-white pictures"},
        "fonts_folder": str(fixer.FONTS_DIR),
        "ready": gs is not None,
    }


def _print_result(res: dict):
    name = Path(res["input"]).name
    print(f"\n{name}: {res['status'].upper()}"
          + (f"  ({res['pages']} page(s), {res['seconds']} s)" if res["pages"] else ""))
    for m in res["messages"]:
        print(f"  {ICON.get(m['level'], '-')} {m['text']}")
        for link in m.get("links", []):
            print(f"      {link['label']}: {link['url']}")
    for f in res["files"]:
        print(f"  → {f['label']}: {f['path']}")
    if res.get("previews"):
        print(f"  → Previews: {res['previews']}")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        prog="prepfix",
        description="Make customer PDFs (also AI/EPS) open right in CorelDRAW. For each file "
                    "it writes NAME-fixed.pdf (PDF 1.3, text as curves, transparency flattened), "
                    "or NAME-editable.pdf (PDF 1.4, text kept) with --editable.")
    ap.add_argument("files", nargs="*",
                    help="PDF, AI or EPS files; or black-and-white pictures (PNG, JPG, WebP) to trace")
    ap.add_argument("-o", "--out", help="output folder (default: next to each input file)")
    ap.add_argument("--cdr", action="store_true", help="also write a CorelDRAW .cdr (needs tracedraw-cli)")
    ap.add_argument("--cmyk", action="store_true", help="convert colours to CMYK")
    ap.add_argument("--editable", action="store_true",
                    help="keep text editable (PDF 1.4; needs the fonts; may show transparency wrong)")
    ap.add_argument("--password", default=os.environ.get("PREPFIX_PASSWORD", ""),
                    help="password to open a locked PDF (or set PREPFIX_PASSWORD)")
    ap.add_argument("--previews", action="store_true", help="also save before/after page pictures")
    ap.add_argument("--trace", action="store_true",
                    help="trace a PDF that is only one picture, like a picture (CDR, PDF, PNG)")
    ap.add_argument("--threshold", type=int, default=55,
                    help="pictures: line thickness, 35-70 (darker than this %% becomes black; default 55)")
    ap.add_argument("--uneven", action="store_true", help="pictures: uneven light (phone photo)")
    ap.add_argument("--simpler", action="store_true", help="pictures: simpler shapes, fewer nodes")
    ap.add_argument("--json", action="store_true", help="print JSON (one object per line) instead of text")
    ap.add_argument("--doctor", action="store_true", help="check that Ghostscript and TraceDraw are installed")
    ap.add_argument("--version", action="version", version=f"prepfix {__version__}")
    a = ap.parse_args(argv)

    if a.doctor:
        d = doctor()
        if a.json:
            print(json.dumps(d))
        else:
            print(f"prepfix {d['prepfix']}")
            for key, label in (("ghostscript", "Ghostscript"), ("tracedraw_cli", "TraceDraw CLI"),
                               ("potrace", "potrace")):
                t = d[key]
                state = t["version"] or "NOT FOUND"
                print(f"  {'✓' if t['version'] else '✗'} {label} ({t['needed']}): {state}  [{t['path']}]")
            print(f"  · Fonts folder: {d['fonts_folder']}")
        return 0 if d["ready"] else 2
    if not a.files:
        ap.print_usage(sys.stderr)
        print("prepfix: give at least one file (or --doctor)", file=sys.stderr)
        return 2
    if doctor()["ghostscript"]["version"] is None:
        print("Ghostscript was not found. Install it (Mac: brew install ghostscript; "
              "Windows: ghostscript.com) or set PREPFIX_GS.", file=sys.stderr)
        return 2

    failed = 0
    for f in a.files:
        res = fix_file(f, a.out, cdr=a.cdr, cmyk=a.cmyk, password=a.password,
                       previews=a.previews, editable=a.editable,
                       mode="trace" if a.trace else "fix",
                       trace_opts={"threshold": a.threshold, "uneven": a.uneven, "simpler": a.simpler})
        failed += res["status"] != "ok"
        if a.json:
            print(json.dumps(res, ensure_ascii=False), flush=True)
        else:
            _print_result(res)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
