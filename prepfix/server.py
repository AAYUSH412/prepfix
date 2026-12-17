"""Local web app for the PDF fixer. Python standard library only.

    ./run.sh   (or: prepfix-web)   then open http://127.0.0.1:8765

Listens on 127.0.0.1 only (this computer). Nothing is exposed to the internet.
Customer files are worked on in the system temp folder (prepfix-web/work, or the desktop app's
session folder via PREPFIX_WORK). A job folder is deleted when its file is closed or fixed
again, and any older than 24 hours when the server starts or fixes a file.

Desktop mode (started by the prepfix desktop app): PREPFIX_DESKTOP_TOKEN is set. The page then
saves results into a folder on this computer (Downloads unless the person picks another one)
instead of downloading them, and the save endpoints need that token so no website can use them.
"""
from __future__ import annotations

import hmac
import json
import mimetypes
import os
import re
import shutil
import sys
import tempfile
import threading
import time
import uuid
from dataclasses import asdict
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import quote, unquote

from . import fixer
from .cli import doctor

HERE = Path(__file__).resolve().parent
WORK = Path(os.environ.get("PREPFIX_WORK") or Path(tempfile.gettempdir()) / "prepfix-web" / "work")
STATIC = HERE / "static"
HOST = "127.0.0.1"
PORT = int(os.environ.get("PORT", "8765"))
KEEP_SECONDS = 24 * 3600
JOB_RE = re.compile(r"^[0-9a-f]{32}$")
TOKEN = os.environ.get("PREPFIX_DESKTOP_TOKEN", "")
# Tried first in desktop mode, so the page keeps one address and remembers language and theme.
DESKTOP_PORTS = (48765, 48766, 48767)
PREFS = fixer.HOME / "desktop.json"


def default_save_dir() -> Path:
    d = Path.home() / "Downloads"
    return d if d.is_dir() else Path.home()


def save_dir() -> Path:
    try:
        d = Path(json.loads(PREFS.read_text())["save_dir"])
        if d.is_dir():
            return d
    except (OSError, ValueError, KeyError, TypeError):
        pass
    return default_save_dir()


def set_save_dir(d: Path):
    PREFS.parent.mkdir(parents=True, exist_ok=True)
    PREFS.write_text(json.dumps({"save_dir": str(d)}))


def free_name(folder: Path, name: str) -> Path:
    """card.pdf, then card (2).pdf, card (3).pdf ... never overwrite a file."""
    p = folder / name
    stem, suffix, n = p.stem, p.suffix, 2
    while p.exists():
        p = folder / f"{stem} ({n}){suffix}"
        n += 1
    return p


def cleanup():
    if not WORK.exists():
        return
    now = time.time()
    for d in WORK.iterdir():
        if d.is_dir() and now - d.stat().st_mtime > KEEP_SECONDS:
            shutil.rmtree(d, ignore_errors=True)


class Handler(BaseHTTPRequestHandler):
    server_version = "prepfix/1"

    def log_message(self, fmt, *args):
        # flush: the desktop app reads this output through a pipe (frozen Python buffers it).
        print(f"{self.log_date_time_string()}  {fmt % args}", flush=True)

    def _send(self, code: int, body: bytes, ctype: str, extra: dict | None = None):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def _json(self, code: int, obj):
        self._send(code, json.dumps(obj).encode(), "application/json")

    def do_GET(self):
        path = unquote(self.path.split("?", 1)[0])
        if path in ("/", "/index.html"):
            return self._send(200, (STATIC / "index.html").read_bytes(), "text/html; charset=utf-8")
        if path == "/api/setup":
            info = doctor()
            if TOKEN:
                d = save_dir()
                info["desktop"] = {"save_dir": str(d), "save_name": d.name or str(d),
                                   "is_default": d == default_save_dir()}
            return self._json(200, info)
        if path.startswith("/static/"):
            target = (STATIC / path[len("/static/"):]).resolve()
            if not target.is_relative_to(STATIC.resolve()) or not target.is_file():
                return self._json(404, {"error": "not found"})
            ctype = mimetypes.guess_type(target.name)[0] or "application/octet-stream"
            if target.suffix == ".woff2":
                ctype = "font/woff2"
            return self._send(200, target.read_bytes(), ctype)
        m = re.match(r"^/files/([0-9a-f]{32})/(.+)$", path)
        if m:
            job, rel = m.groups()
            base = (WORK / job).resolve()
            target = (base / rel).resolve()
            if not target.is_relative_to(base) or not target.is_file():
                return self._json(404, {"error": "not found"})
            ctype = mimetypes.guess_type(target.name)[0] or "application/octet-stream"
            extra = {}
            if not ctype.startswith("image/"):
                extra["Content-Disposition"] = f"attachment; filename*=UTF-8''{quote(target.name)}"
            return self._send(200, target.read_bytes(), ctype, extra)
        self._json(404, {"error": "not found"})

    def _close_job(self):
        """The person closed this file: delete its folder (results, previews, original) now."""
        try:
            body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
        except ValueError:
            body = {}
        job = str(body.get("job", ""))
        if JOB_RE.match(job):
            shutil.rmtree(WORK / job, ignore_errors=True)
        return self._json(200, {"ok": True})

    def _desktop_post(self, path: str):
        """Save results into the chosen folder, or change that folder (desktop app only)."""
        if not TOKEN or not hmac.compare_digest(self.headers.get("X-Token", ""), TOKEN):
            return self._json(403, {"error": "desktop app only"})
        try:
            body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
        except ValueError:
            return self._json(400, {"error": "bad request"})
        if path == "/api/save-dir":
            d = Path(str(body.get("dir", ""))).expanduser()
            if not d.is_absolute() or not d.is_dir():
                return self._json(400, {"error": "That folder does not exist."})
            set_save_dir(d)
            return self._json(200, {"save_dir": str(d), "save_name": d.name or str(d)})
        job = str(body.get("job", ""))
        if not JOB_RE.match(job) or not (WORK / job).is_dir():
            return self._json(404, {"error": "These results are gone (older than 24 hours). Fix the file again."})
        folder = save_dir()
        saved = []
        for name in body.get("names") or []:
            src = (WORK / job / str(name)).resolve()
            if not src.is_relative_to((WORK / job).resolve()) or not src.is_file():
                continue
            dst = free_name(folder, src.name)
            shutil.copyfile(src, dst)
            saved.append({"name": dst.name, "path": str(dst)})
        if not saved:
            return self._json(404, {"error": "Nothing to save."})
        return self._json(200, {"folder": str(folder), "saved": saved})

    def do_POST(self):
        path = self.path.split("?", 1)[0]
        if path in ("/api/save", "/api/save-dir"):
            return self._desktop_post(path)
        if path == "/api/close":
            return self._close_job()
        if path != "/api/fix":
            return self._json(404, {"error": "not found"})
        length = int(self.headers.get("Content-Length") or 0)
        if length <= 0:
            return self._json(400, {"error": "empty file"})
        if length > fixer.MAX_BYTES:
            return self._json(413, {"status": "error", "messages": [
                {"level": "error", "text": f"File is {length // 1048576} MB; the limit is 50 MB."}]})
        data = self.rfile.read(length)
        name = unquote(self.headers.get("X-Filename", "file.pdf"))
        password = unquote(self.headers.get("X-Password", ""))
        cmyk = self.headers.get("X-Cmyk") == "1"
        cdr = self.headers.get("X-Cdr") == "1"
        editable = self.headers.get("X-Editable") == "1"
        mode = "trace" if self.headers.get("X-Mode") == "trace" else "fix"
        try:      # how to trace a black-and-white picture (Phase 2); see trace.TraceOpts
            trace_opts = json.loads(unquote(self.headers.get("X-Trace", "")) or "{}")
        except ValueError:
            trace_opts = {}
        cleanup()
        job = uuid.uuid4().hex
        try:
            r = fixer.fix(data, name, WORK / job, password=password, cmyk=cmyk, make_cdr=cdr,
                          editable=editable, mode=mode,
                          trace_opts=trace_opts if isinstance(trace_opts, dict) else {})
        except Exception as e:      # never leave the page hanging
            print("ERROR", repr(e), flush=True)
            return self._json(500, {"status": "error", "messages": [
                {"level": "error", "text": f"Unexpected error: {e}"}]})
        out = asdict(r)
        out["job"] = job
        out["input"] = name
        # The input copies hold the customer's original; keep only what the page needs.
        for f in ("input.pdf", "input.eps", "input.ps", "clean.pdf", "from-eps.pdf",
                  "cdr-source.pdf"):
            (WORK / job / f).unlink(missing_ok=True)
        self._json(200, out)


class Server(ThreadingHTTPServer):
    # On Windows SO_REUSEADDR lets a second server take a port that is already in use.
    allow_reuse_address = os.name != "nt"
    daemon_threads = True


def _bind() -> Server:
    if PORT != 0:
        return Server((HOST, PORT), Handler)
    for p in (*DESKTOP_PORTS, 0):          # PORT=0: a fixed one if free, else any free port
        try:
            return Server((HOST, p), Handler)
        except OSError:
            continue
    raise OSError("no free port")


def _exit_with_parent():
    """The desktop app starts this server with a pipe on stdin and never writes to it.
    When the app is gone, even after a crash, the pipe closes: stop then (Mac and Windows)."""
    try:
        while sys.stdin.buffer.read(1024):
            pass
    except (OSError, ValueError, AttributeError):
        pass
    os._exit(0)


def main():
    WORK.mkdir(parents=True, exist_ok=True)
    cleanup()
    httpd = _bind()
    port = httpd.server_address[1]
    if TOKEN:
        threading.Thread(target=_exit_with_parent, daemon=True).start()
    # The desktop app reads this line to learn the port; keep its format.
    print(f"prepfix: http://{HOST}:{port}  (Ctrl+C to stop)", flush=True)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
