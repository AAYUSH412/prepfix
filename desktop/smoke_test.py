"""Start the frozen prepfix-server the way the desktop app does and check that it works.

    python desktop/smoke_test.py desktop/build/payload

Checks: it prints its port, /api/setup sees the bundled Ghostscript and TraceDraw, it fixes
testset/pdfs/01 (when present) with a .cdr, and it stops by itself when its stdin closes.
Runs with a bare PATH, so a Homebrew Ghostscript can't hide a broken bundle.
"""
import json
import os
import secrets
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

payload = Path(sys.argv[1]).resolve()
exe = ".exe" if os.name == "nt" else ""
server = payload / "server" / f"prepfix-server{exe}"
gs = payload / "bin" / ("gswin64c.exe" if os.name == "nt" else "gs")
td = payload / "bin" / f"tracedraw-cli{exe}"
sample = Path(__file__).resolve().parent.parent / "testset/pdfs/01-control-normal.pdf"

token = secrets.token_hex(8)
env = {k: v for k, v in os.environ.items() if k in ("HOME", "USERPROFILE", "SYSTEMROOT", "WINDIR",
                                                    "LOCALAPPDATA", "APPDATA", "TEMP", "TMP")}
env.update(PORT="0", PREPFIX_DESKTOP_TOKEN=token, PREPFIX_GS=str(gs), TRACEDRAW_CLI=str(td),
           PYTHONUNBUFFERED="1",
           PATH="/usr/bin:/bin" if os.name != "nt" else os.environ.get("SYSTEMROOT", r"C:\Windows"))
p = subprocess.Popen([str(server)], env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                     stderr=subprocess.STDOUT, text=True)
t0 = time.time()
line = p.stdout.readline()
print(f"started in {time.time() - t0:.1f}s: {line.strip()}")
assert line.startswith("prepfix: http://127.0.0.1:"), line
base = line.split()[1]

setup = json.load(urllib.request.urlopen(f"{base}/api/setup"))
print("ghostscript:", setup["ghostscript"]["version"], "| tracedraw:", setup["tracedraw_cli"]["version"])
assert setup["ghostscript"]["version"], "bundled Ghostscript does not run"
assert setup["tracedraw_cli"]["version"], "bundled tracedraw-cli does not run"
assert setup.get("desktop"), "desktop mode is off"
label = td.with_name("tracedraw-cli.version")
if not label.exists() and os.environ.get("CI"):
    print("bin:", sorted(p.name for p in td.parent.iterdir()))
    sys.exit(f"FAIL: {label} is missing (the build writes it)")
if label.exists():
    want = f"TraceDraw {label.read_text().strip()}"
    if setup["tracedraw_cli"]["version"] != want:
        print("bin:", sorted(p.name for p in td.parent.iterdir()),
              "| setup path:", setup["tracedraw_cli"].get("path"))
        sys.exit(f"FAIL: Setup shows {setup['tracedraw_cli']['version']!r}, expected {want!r}")

if not sample.exists() and os.environ.get("CI"):
    sys.exit(f"FAIL: {sample.name} is missing (make it with testset/make_testset.py)")
if sample.exists():
    req = urllib.request.Request(f"{base}/api/fix", data=sample.read_bytes(), method="POST",
                                 headers={"X-Filename": sample.name, "X-Cdr": "1"})
    r = json.load(urllib.request.urlopen(req, timeout=300))
    names = [f["name"] for f in r["files"]]
    print("fix:", r["status"], names)
    assert r["status"] == "ok" and any(n.endswith(".cdr") for n in names), r["messages"]

p.stdin.close()                      # what happens when the app quits or crashes
try:
    p.wait(timeout=10)
    print("stopped after stdin closed: yes")
except subprocess.TimeoutExpired:
    p.kill()
    sys.exit("FAIL: the server kept running after its stdin closed")
print("SMOKE TEST PASSED")
