## What's new

- (Write the changes here before pressing Publish.)

## Download

| Computer | File |
|---|---|
| Mac with Apple Silicon (M1 or newer), macOS 12+ | `prepfix_{version}_aarch64.dmg` |
| Windows 10/11, 64-bit (Intel/AMD) | `prepfix_{version}_x64-setup.exe` |

Ghostscript, TraceDraw and Python are inside. Nothing else to install.

## Install

The app isn't signed with a paid certificate, so you allow it once.

- **Mac:** open the `.dmg` and drag **prepfix** into **Applications**. Double-click it, close the warning, then open **System Settings → Privacy & Security**, click **Open Anyway** and confirm.
- **Windows:** run the setup. If **"Windows protected your PC"** appears, click **More info** → **Run anyway**. It installs for your user only (no administrator password).

`SHA256SUMS.txt` lists the SHA-256 of both files. AGPL-3.0; bundles Ghostscript (AGPL-3.0) and TraceDraw (MIT/Apache-2.0); see `THIRD_PARTY.md`.
