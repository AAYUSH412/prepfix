# Build the prepfix desktop app for 64-bit Windows: desktop\src-tauri\target\release\bundle\nsis\
#
#   pwsh desktop\build-win.ps1
#
# Runs on GitHub Actions (.github/workflows/desktop.yml) or on any Windows PC with
# uv, Rust, the Tauri CLI (cargo install tauri-cli --version "^2" --locked) and 7-Zip.
# Ghostscript comes from Artifex's official Windows release and tracedraw-cli from TraceDraw's,
# both checked against pinned checksums. Nothing is installed on the build machine: the
# Ghostscript installer is only unpacked, so no registry settings can help it during the
# smoke test that a customer's PC would not have.
#Requires -Version 7
$ErrorActionPreference = "Stop"
$PSNativeCommandUseErrorActionPreference = $true

$GS_VERSION = "10.08.1"
$GS_TAG     = "gs10081"
$GS_SHA512  = "495f06bd98760fc35eb37fc95c1e5934780bed8934cc0180cac58e66464aa09c92b020ff3d3e622a3ac5db792284444967a59b263c54d5fd364f221295e8852f"  # gs10081w64.exe
$TD_VERSION = "0.60.2"
$TD_SHA256  = "248a2f2d57e99a574e2eae023a2ab6c3bf20af19468a40021373d6a3e86a463e"  # tracedraw-0.60.2-windows-x86_64-portable.zip
$PT_VERSION = "1.16"   # potrace (GPL-2.0-or-later), traces black-and-white pictures
$PT_SHA256  = "63699f9885b5ed053977fd94452a7bdbb77ee62b77bf28a3f17b2f14b9b9c65d"  # potrace-1.16.win64.zip

$Root    = (Resolve-Path "$PSScriptRoot\..").Path
$Desk    = "$Root\desktop"
$Deps    = "$Root\build-deps"
$Build   = "$Desk\build"
$Payload = "$Build\payload"
New-Item -ItemType Directory -Force "$Deps\src" | Out-Null

function Get-Checked($Url, $Out, $Algorithm, $Hash) {
  if (-not (Test-Path $Out)) {
    Write-Host "== Downloading $Url"
    Invoke-WebRequest -Uri $Url -OutFile $Out
  }
  $got = (Get-FileHash $Out -Algorithm $Algorithm).Hash.ToLower()
  if ($got -ne $Hash) {
    Remove-Item $Out
    throw "Checksum mismatch for $Out (got $got)"
  }
}

if (-not (Get-Command 7z -ErrorAction SilentlyContinue)) {
  $sz = "$env:ProgramFiles\7-Zip"
  if (Test-Path "$sz\7z.exe") { $env:PATH = "$sz;$env:PATH" } else { throw "7-Zip (7z) is needed." }
}

# ---------------------------------------------------------------- 1. Ghostscript
$GsDir = "$Deps\gs-$GS_VERSION-win64"
if (-not (Test-Path "$GsDir\bin\gswin64c.exe")) {
  $inst = "$Deps\src\${GS_TAG}w64.exe"
  Get-Checked "https://github.com/ArtifexSoftware/ghostpdl-downloads/releases/download/$GS_TAG/${GS_TAG}w64.exe" `
              $inst SHA512 $GS_SHA512
  # The installer is an NSIS archive; 7-Zip unpacks it without running it.
  7z x $inst "-o$GsDir" -y | Out-Null
}
foreach ($f in "gswin64c.exe", "gsdll64.dll") {
  if (-not (Test-Path "$GsDir\bin\$f")) { throw "Ghostscript's $f is missing from $GsDir\bin" }
}

# ---------------------------------------------------------------- 2. tracedraw-cli
$TdDir = "$Deps\tracedraw-$TD_VERSION-win64"
if (-not (Test-Path "$TdDir\tracedraw-cli.exe")) {
  $zip = "$Deps\src\tracedraw-$TD_VERSION-windows-x86_64-portable.zip"
  Get-Checked "https://github.com/tracedraw/tracedraw/releases/download/v$TD_VERSION/tracedraw-$TD_VERSION-windows-x86_64-portable.zip" `
              $zip SHA256 $TD_SHA256
  7z e $zip "-o$TdDir" tracedraw-cli.exe -r -y | Out-Null
}

# ---------------------------------------------------------------- 3. potrace
# potrace's official 64-bit Windows build: one program, no DLLs.
$PtDir = "$Deps\potrace-$PT_VERSION-win64"
if (-not (Test-Path "$PtDir\potrace.exe")) {
  $zip = "$Deps\src\potrace-$PT_VERSION.win64.zip"
  Get-Checked "https://potrace.sourceforge.net/download/$PT_VERSION/potrace-$PT_VERSION.win64.zip" `
              $zip SHA256 $PT_SHA256
  7z e $zip "-o$PtDir" potrace.exe -r -y | Out-Null
}
if (-not (Test-Path "$PtDir\potrace.exe")) { throw "potrace.exe is missing from $PtDir" }

# ---------------------------------------------------------------- 4. the server (PyInstaller)
Write-Host "== Freezing the prepfix server"
Set-Location $Root
$Py = "$Root\.venv\Scripts\python.exe"
if (-not (Test-Path $Py)) { uv venv --python 3.13 .venv }
uv pip install --python $Py -q -e . pyinstaller
Remove-Item -Recurse -Force "$Build\pyi", "$Build\pyi-work" -ErrorAction SilentlyContinue
& "$Root\.venv\Scripts\pyinstaller.exe" --noconfirm --clean --log-level WARN `
  --onedir --name prepfix-server `
  --distpath "$Build\pyi" --workpath "$Build\pyi-work" --specpath "$Build" `
  --add-data "$Root\prepfix\static;prepfix\static" `
  --exclude-module tkinter --exclude-module mcp `
  "$Desk\server_entry.py"

# ---------------------------------------------------------------- 5. payload
Remove-Item -Recurse -Force $Payload -ErrorAction SilentlyContinue
New-Item -ItemType Directory -Force "$Payload\bin" | Out-Null
Copy-Item -Recurse "$Build\pyi\prepfix-server" "$Payload\server"
# Only the program and its DLL: Ghostscript's Windows build has its resources compiled in.
# The smoke test below runs it with no GS_LIB and no install, as a customer's PC would.
Copy-Item "$GsDir\bin\gswin64c.exe", "$GsDir\bin\gsdll64.dll" "$Payload\bin\"
Copy-Item "$TdDir\tracedraw-cli.exe" "$Payload\bin\"
[System.IO.File]::WriteAllText("$Payload\bin\tracedraw-cli.version", $TD_VERSION)
Copy-Item "$PtDir\potrace.exe" "$Payload\bin\"
Get-ChildItem "$Payload\bin" | ForEach-Object { "  bin\{0}  {1:N0} bytes" -f $_.Name, $_.Length }

# Smoke test: the frozen server, with the bundled gs, fixes a file before we package it.
if (-not (Test-Path "$Root\testset\pdfs\01-control-normal.pdf") -or -not (Test-Path "$Root\testset\pdfs\17-bw-line-art.png")) {
  Write-Host "== Making the test files"
  uv run --no-project --with pymupdf --with pillow python testset\make_testset.py testset\pdfs | Out-Null
}
Write-Host "== Smoke test"
& $Py "$Desk\smoke_test.py" $Payload

# ---------------------------------------------------------------- 6. the app
Write-Host "== Building the installer"
Set-Location "$Desk\src-tauri"
cargo tauri build --bundles nsis
Write-Host ""
Write-Host "Done:"
Get-ChildItem "$Desk\src-tauri\target\release\bundle\nsis\*.exe" | ForEach-Object { "{0}  {1:N1} MB" -f $_.FullName, ($_.Length / 1MB) }
