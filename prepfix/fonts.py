"""Find font files by name without fontconfig, so the packaged app works on any Mac or PC.

Reads only each file's name table (TrueType/OpenType/TTC) or /FontName (Type 1).
"""
from __future__ import annotations

import os
import re
import struct
import sys
from pathlib import Path

FONT_SUFFIXES = (".ttf", ".otf", ".ttc", ".otc", ".pfb", ".pfa")


def norm(name: str) -> str:
    return re.sub(r"[^a-z0-9]", "", name.lower())


def system_font_dirs() -> list[Path]:
    home = Path.home()
    if sys.platform == "darwin":
        dirs = [Path("/System/Library/Fonts"), Path("/Library/Fonts"), home / "Library/Fonts"]
    elif os.name == "nt":
        dirs = [Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts"]
        if os.environ.get("LOCALAPPDATA"):
            dirs.append(Path(os.environ["LOCALAPPDATA"]) / "Microsoft/Windows/Fonts")
    else:
        dirs = [Path("/usr/share/fonts"), Path("/usr/local/share/fonts"),
                home / ".local/share/fonts", home / ".fonts"]
    return [d for d in dirs if d.is_dir()]


def _sfnt_names(f, offset: int) -> dict[int, set[str]]:
    """{name id: names} for family (1), full (4) and PostScript (6) of the font at `offset`."""
    f.seek(offset + 4)
    num_tables = struct.unpack(">H", f.read(2))[0]
    f.seek(offset + 12)
    name_off = None
    for _ in range(num_tables):
        tag, _cs, toff, _len = struct.unpack(">4sIII", f.read(16))
        if tag == b"name":
            name_off = toff
            break
    if name_off is None:
        return {}
    f.seek(name_off)
    _fmt, count, str_off = struct.unpack(">HHH", f.read(6))
    recs = [struct.unpack(">HHHHHH", f.read(12)) for _ in range(count)]
    names: dict[int, set[str]] = {}
    for plat, enc, _lang, nid, length, off in recs:
        if nid not in (1, 4, 6):
            continue
        f.seek(name_off + str_off + off)
        raw = f.read(length)
        if plat == 3 or (plat == 0):
            s = raw.decode("utf-16-be", "ignore")
        elif plat == 1 and enc == 0:
            s = raw.decode("mac_roman", "ignore")
        else:
            continue
        if s.strip():
            names.setdefault(nid, set()).add(s.strip())
    return names


def _ranked(names: dict[int, set[str]], sub: int) -> list[tuple[str, int, int]]:
    """(name, subfont, rank): a lower rank wins when two files answer to the same name.
    Bold and regular files often share one PostScript name (SHREE6/SHREE7 do), so the file
    whose full name is also that name (the regular one) comes first."""
    ps, full, fam = names.get(6, set()), names.get(4, set()), names.get(1, set())
    out = []
    for n in ps | full | fam:
        rank = 0 if (n in ps and n in full) else 1 if n in ps else 2 if n in full else 3
        out.append((n, sub, rank))
    return out


def font_names(path: Path) -> list[tuple[str, int, int]]:
    """[(name, subfont index, rank)] for every name the file answers to."""
    try:
        with open(path, "rb") as f:
            head = f.read(4)
            if path.suffix.lower() in (".pfb", ".pfa"):
                f.seek(0)
                m = re.search(rb"/FontName\s*/([^\s/]+)", f.read(65536))
                return [(m.group(1).decode("latin-1"), 0, 0)] if m else []
            if head == b"ttcf":
                f.seek(8)
                n = struct.unpack(">I", f.read(4))[0]
                offs = struct.unpack(f">{n}I", f.read(4 * n))
                return [t for i, o in enumerate(offs) for t in _ranked(_sfnt_names(f, o), i)]
            if head in (b"\x00\x01\x00\x00", b"OTTO", b"true"):
                return _ranked(_sfnt_names(f, 0), 0)
    except (OSError, struct.error):
        pass
    return []


def font_index(extra_dirs: list[Path] = ()) -> dict[str, tuple[Path, int]]:
    """norm(name) -> (file, subfont). Folders given first win over system fonts;
    within that, the best-ranked match wins."""
    best: dict[str, tuple[int, int, Path, int]] = {}
    for order, d in enumerate([*extra_dirs, *system_font_dirs()]):
        if not d.is_dir():
            continue
        for p in sorted(d.rglob("*")):
            if p.suffix.lower() in FONT_SUFFIXES and p.is_file():
                for name, sub, rank in font_names(p):
                    key, cand = norm(name), (order, rank, p, sub)
                    if key not in best or cand[:2] < best[key][:2]:
                        best[key] = cand
    return {k: (v[2], v[3]) for k, v in best.items()}
