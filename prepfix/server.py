"""Local web app for the PDF fixer. Python standard library only.

    ./run.sh   (or: prepfix-web)   then open http://127.0.0.1:8765

Listens on 127.0.0.1 only (this computer). Nothing is exposed to the internet.
Job folders in work/ are deleted after 24 hours.
"""
from __future__ import annotations

import json
import mimetypes
import os
import re
import shutil
import time
import uuid
from dataclasses import asdict
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import quote, unquote

from . import fixer
from .cli import doctor

HERE = Path(__file__).resolve().parent
WORK = fixer.HOME / "work"
STATIC = HERE / "static"
HOST = "127.0.0.1"
PORT = int(os.environ.get("PORT", "8765"))
KEEP_SECONDS = 24 * 3600
JOB_RE = re.compile(r"^[0-9a-f]{32}$")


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
        print(f"{self.log_date_time_string()}  {fmt % args}")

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
            return self._json(200, doctor())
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

    def do_POST(self):
        if self.path.split("?", 1)[0] != "/api/fix":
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
        cleanup()
        job = uuid.uuid4().hex
        try:
            r = fixer.fix(data, name, WORK / job, password=password, cmyk=cmyk, make_cdr=cdr)
        except Exception as e:      # never leave the page hanging
            print("ERROR", repr(e))
            return self._json(500, {"status": "error", "messages": [
                {"level": "error", "text": f"Unexpected error: {e}"}]})
        out = asdict(r)
        out["job"] = job
        out["input"] = name
        # The input copies hold the customer's original; keep only what the page needs.
        for f in ("input.pdf", "input.eps", "input.ps", "clean.pdf", "from-eps.pdf"):
            (WORK / job / f).unlink(missing_ok=True)
        self._json(200, out)


def main():
    WORK.mkdir(exist_ok=True)
    cleanup()
    httpd = ThreadingHTTPServer((HOST, PORT), Handler)
    print(f"prepfix: http://{HOST}:{PORT}  (Ctrl+C to stop)", flush=True)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
