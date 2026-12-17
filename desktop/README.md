# prepfix desktop app

The same fixer as the web page, in its own window. Nothing to install besides the app:
Ghostscript, TraceDraw (`.cdr`), potrace and Python are packed inside it.

Status: **macOS on Apple Silicon** (M1 and newer) and **64-bit Windows 10/11** (Intel/AMD; not
ARM, not Windows 7). Download: [latest release](https://github.com/AAYUSH412/prepfix/releases/latest).

## Install (Mac)

1. Open `prepfix_<version>_aarch64.dmg` and drag **prepfix** into **Applications**.
2. The app is not signed with a paid Apple certificate, so macOS stops it the first time:
   - double-click **prepfix**, and close the warning;
   - open **System Settings → Privacy & Security**, scroll down, click **Open Anyway**, and confirm.

   Or, in Terminal, once: `xattr -dr com.apple.quarantine /Applications/prepfix.app`
3. After that it opens normally.

## Install (Windows)

1. Run `prepfix_<version>_x64-setup.exe`. It installs for your Windows user only, so it asks for
   no administrator password.
2. The installer is not signed with a paid certificate, so Windows SmartScreen may show
   **"Windows protected your PC"**. Click **More info**, then **Run anyway**. (On some office PCs
   an administrator has hidden that button; then they must allow it.)
3. Windows 10 and 11 normally have Microsoft's WebView2 already. If a PC doesn't, the installer
   downloads it (needs internet once).

Remove it from **Settings → Apps** like any other program.

## Using it

Two tabs at the top, one per job:
- **PDF for CorelDRAW:** customer PDFs, fixed so CorelDRAW opens them right (below).
- **B/W to CDR:** a black-and-white picture (PNG, JPG, WebP, or a PDF that is one scanned picture)
  becomes pure black curves: `name.cdr` (version 15, CorelDRAW X5 and newer), `name.pdf` and a
  transparent `name.png`. Pick the **line thickness** from the 8 small previews; **Uneven light** is
  for a phone photo with shadows, **Simpler shapes** for fewer nodes.

A picture dropped on the PDF tab moves to "B/W to CDR" by itself (with a note); a PDF dropped on
"B/W to CDR" that is a layout, not one picture, moves to the PDF tab.

On the PDF tab:
- **Drop files** on the window, or click the drop zone.
- You get **one PDF** (`name-fixed.pdf`: text as curves, transparency flattened) and **one `.cdr`**.
- **Also make a .cdr file** is on by default. **Convert colours to CMYK** and **Keep text editable**
  are off. Keep text editable gives `name-editable.pdf` instead, with real text (the fonts must be
  installed). The `.cdr` then keeps its text editable too, unless the file has transparency.
- Changing a switch fixes the open file again with the new setting.
- **Save all** saves the results into **Downloads**. **Change…** picks another folder; the app remembers it.
  Files are never overwritten: a second copy is saved as `name (2).pdf`.
- **Open in CorelDRAW** saves the `.cdr` (or the PDF when there is no `.cdr`)
  and opens it with the program this computer uses for that file type.
- **Show in Finder** (Windows: **Show in folder**) shows the saved file.
- **What was done** lists every step; click it to expand. Warnings stay visible above it.
- **×** closes a file and deletes its working copies at once.
- Missing fonts: put the `.ttf` in `~/.prepfix/fonts` (or install it), then **Fix again**.

### Where files are kept, and when they are deleted

| What | Where | Deleted |
|---|---|---|
| Working copies (results, previews) | `<temp>/prepfix/session-…/` (Mac: `$TMPDIR`, Windows: `%TEMP%`) | When you close the file (×), fix it again, or quit the app |
| Leftovers after a crash | same | At the next start: each running app locks its session folder, so an unlocked one is left over |
| The server log (`desktop.log`) | the session folder | With it, when you quit |
| Files you saved | Downloads, or the folder you chose | Never. They are yours |
| Fonts, chosen save folder | `~/.prepfix/fonts`, `~/.prepfix/desktop.json` | Never |

If fixed files are not saved yet when you quit, the app asks first: "Quit anyway" or "Cancel".
That covers ⌘Q, the menu, closing the window and, on a Mac, **Quit** from the Dock icon (and
logging out).

### New versions

Once a day the app asks GitHub for the latest release (one request to `api.github.com`; no files
and nothing about you are sent). When a newer version exists, a **New version x.y.z** button
appears at the top; it opens the download page in your browser. Nothing installs by itself.

## How it is built

```
prepfix.app
├── Contents/MacOS/prepfix-desktop        Tauri 2 window (Rust, src-tauri/)
└── Contents/Resources/payload/
    ├── server/prepfix-server             prepfix's web server, frozen with PyInstaller (one folder)
    └── bin/gs, bin/tracedraw-cli, bin/potrace   Ghostscript, TraceDraw and potrace
```

On Windows the same layout sits in the install folder, with `prepfix-server.exe`,
`gswin64c.exe` + `gsdll64.dll`, `tracedraw-cli.exe` and `potrace.exe`.

On start the window shows a local "Starting…" page and runs `prepfix-server` with
`PORT=0` (it takes 48765–48767 if free, else any port) and a random token. When the server prints
its address, the window opens `http://127.0.0.1:<port>/?t=<token>&v=<app version>`.

- **Only on 127.0.0.1.** Nothing is reachable from other computers.
- **The token** guards the endpoints that write files (`/api/save`, `/api/save-dir`), so a website
  open in a browser can't use them.
- **Native actions** (choose a folder, show in Finder, open a file or link) are Tauri commands.
  The page counts as a remote origin to Tauri, so `build.rs` declares those four commands as
  permissions and `main.rs` grants exactly them to that one address at run time.
- **The server stops with the app.** It is killed on quit, and it also exits by itself when its stdin
  pipe closes, so a crashed app doesn't leave it running.
- **Ghostscript** 10.08.1. Mac: built from Artifex's source release with its own bundled
  libraries and no Homebrew (`otool -L` must show only `/usr/lib` and `/System`); its resource
  files are compiled into the one binary. Windows: Artifex's official 64-bit release, unpacked
  (not installed) during the build.
- **TraceDraw** 0.60.2: `tracedraw-cli` from TraceDraw's official release for each system. It
  uses only the system's own libraries.
- **potrace** 1.16 (GPL-2.0-or-later). Mac: built from potrace's source release (there is no official
  Apple Silicon build), using only the system's libraries. Windows: potrace's official 64-bit build.
- Every download in the build scripts is checked against a pinned checksum.
- **Fonts** are found by reading the font files' names (`prepfix/fonts.py`), not with fontconfig,
  so it works the same on any Mac or PC.

## Build it yourself (Mac, Apple Silicon)

You need: Xcode command line tools, [uv](https://docs.astral.sh/uv/), Rust and the Tauri CLI
(`cargo install tauri-cli --version "^2" --locked`). To bundle your own TraceDraw build instead
of the official one, set `TRACEDRAW_CLI` (and `TRACEDRAW_VERSION`).

```sh
./desktop/build-mac.sh
```

The script:
1. builds Ghostscript (about 3 minutes) and potrace (seconds) once into `build-deps/`, and
   downloads `tracedraw-cli`;
2. freezes the server with PyInstaller;
3. puts the server, `gs`, `tracedraw-cli` and `potrace` into `desktop/build/payload/`;
4. runs `desktop/smoke_test.py`, which starts the frozen server the way the app does, with a bare PATH.
   It checks Ghostscript, TraceDraw and potrace, fixes `testset/pdfs/01` with a `.cdr`, traces
   `testset/pdfs/17` (a black-and-white picture), and checks that the server stops when its stdin closes;
5. runs `cargo tauri build`.

The result is in `desktop/src-tauri/target/release/bundle/` (`macos/prepfix.app`, `dmg/*.dmg`).
The app is ad-hoc signed (`signingIdentity: "-"`), not notarized.

## Build both on GitHub (Mac and Windows)

**Actions → Desktop app → Run workflow** builds the Mac `.dmg` and the Windows setup `.exe` on
GitHub's machines. It runs only when started by hand. Each job also runs `testset/run_tests.py`
with the exact Ghostscript, TraceDraw and potrace its app bundles (03 and 04c are skipped there: the real
card isn't in the repo and the paid Gujarati font isn't installed). The results are on the run's
page under **Artifacts** (`prepfix-macos-arm64`, `prepfix-windows-x64`, kept 14 days). A run
started by hand never makes a release.

### Releasing a new version

1. Raise the version in `desktop/src-tauri/tauri.conf.json`, `desktop/src-tauri/Cargo.toml` and
   `pyproject.toml` (then `uv lock`), and commit.
2. Tag that commit and push the tag: `git tag v0.1.2 && git push origin v0.1.2`.
3. The workflow builds and tests both apps. Only if both pass, it makes a **draft** release with
   the `.dmg`, the `.exe` and `SHA256SUMS.txt`, and notes from `.github/release-notes.md`. If the
   tag doesn't match the app's version, it stops before building.
4. On GitHub, open **Releases**, edit the draft (fill in "What's new"), and press **Publish**.
   Until then nobody sees it, and the app's "New version" button doesn't show it.

## Build it (Windows)

The Windows job runs `desktop/build-win.ps1`, which you can also run on a Windows PC with uv, Rust,
the Tauri CLI and 7-Zip (`pwsh desktop\build-win.ps1`). The steps are the same as on the Mac.
Ghostscript, TraceDraw and potrace are downloaded and checked, test file 01 is made with
`testset/make_testset.py`, and the smoke test runs before `cargo tauri build --bundles nsis`.

To check the native actions without clicking: `PREPFIX_DIAG=1 prepfix.app/Contents/MacOS/prepfix-desktop`.
The page then calls one command and logs the answer as a `/diag?...` line in `desktop.log` in the session folder (`$TMPDIR/prepfix/session-*/`).

To check the "not saved" question on every way of quitting: start with `PREPFIX_DIAG_UNSAVED=1`
(the app then acts as if one fixed file were unsaved). On a Mac,
`osascript -e 'tell application id "io.github.aayush412.prepfix" to quit'` sends the same request
as Dock > Quit: the app must stay open and ask.

## Licenses

The app bundles Ghostscript (AGPL-3.0) and potrace (GPL-2.0-or-later), so the app is AGPL-3.0 like
the rest of prepfix. Whoever hands out the app must also offer the source: this repository,
Ghostscript's (<https://github.com/ArtifexSoftware/ghostpdl-downloads/releases>) and potrace's
(<https://potrace.sourceforge.net/#downloading>). `LICENSE` and `THIRD_PARTY.md`
are inside the app (`Contents/Resources/`).
