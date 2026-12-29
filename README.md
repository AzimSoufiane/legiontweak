# Legion Tweak

**Legion Zone in English.** An unofficial English translation for **Lenovo Legion Zone** (拯救者 Legion Zone), the control app that ships with China-market Legion laptops such as the Legion Y7000P / Y9000P series. Legion Zone has no English option, so this patch replaces the Chinese interface text with English.

> Not affiliated with or endorsed by Lenovo. Use at your own risk. Your original files are backed up and can be restored anytime.

[![Build release](https://github.com/AzimSoufiane/legiontweak/actions/workflows/release.yml/badge.svg)](https://github.com/AzimSoufiane/legiontweak/actions/workflows/release.yml) [![VirusTotal](https://img.shields.io/badge/VirusTotal-2%2F70-brightgreen)](https://www.virustotal.com/gui/file/a4fd9224345d7ed24f62fe6fd8100a01d55647a008c75831ffefe4e8441d49f6)

## Before and after

| Before | After |
|---|---|
| ![Legion Zone home screen in Chinese](docs/home-before.png) | ![Legion Zone home screen in English](docs/home-after.png) |
| ![Device Center in Chinese](docs/device-before.png) | ![Device Center in English](docs/device-after.png) |

The few Chinese labels left on the home screen (the search box, the radar chart, the AI companion button) come from Lenovo's servers or are part of images, so they can't be translated locally.

## What it does and doesn't do

**It does:**

- Change interface text in Legion Zone's own folder (`Program Files (x86)\Lenovo\LegionZone`), nothing else on your system
- Back up every file before changing it, to `C:\ProgramData\LegionZoneEnglish\backup`, a folder only administrators can change (see [Backups](#backups))
- Close Legion Zone while patching and reopen it afterwards
- Undo everything with one click (**Restore original**)

**It doesn't:**

- Connect to the internet. The code has no network functions at all.
- Collect or send any data
- Install drivers or services, change the registry, or run at startup
- Touch Legion Zone's settings, your fan curves, BIOS or anything else

It asks for administrator rights only because Windows protects files in `Program Files`.

The whole tool is one readable Python file, [`lz_english.py`](lz_english.py) (about 470 lines), plus the translation table. You're welcome to read it before running it.

## What gets translated

About 3,300 interface texts, including:

- Performance modes (Quiet / Balanced / Beast / Custom), overclocking, fan and power settings
- GPU mode (Hybrid / dGPU / iGPU), display, refresh rate, battery and charging
- Lighting, keyboard, touchpad and anti-mistouch settings
- Peripherals (Legion mice), OLED tools, Highlights recording, game tools
- Game Center, settings, messages, the DouDou AI companion

Some text will stay Chinese:

- Content loaded from Lenovo's servers (game listings, news, the search box hint)
- Text that is part of images (for example the labels on the home screen radar chart)
- A small number of strings the app uses internally to match data. They are left untouched on purpose so features keep working.

## Requirements

- Windows 10/11 with Legion Zone installed
- Tested with Legion Zone **3.0.1.12093**. Other versions will mostly work: every text that is still the same gets translated.

## Install

1. Download **`LegionTweak.exe`** from the [latest release](https://github.com/AzimSoufiane/legiontweak/releases/latest).
2. Double-click it, click **Yes** on the admin prompt, and choose **1  Install English**.

Legion Zone closes, gets patched, and opens again in English.

Windows SmartScreen may warn that the app is from an unknown publisher, because the exe isn't code-signed. Click **More info → Run anyway**, or use the Python version below if you prefer to run the source yourself.

### Verify the download

The exe isn't built on anyone's PC: [GitHub Actions](.github/workflows/release.yml) builds it from the public code in this repository for every release and signs a build attestation. To check that your download really came from this repository's code, unmodified:

```
gh attestation verify LegionTweak.exe --repo AzimSoufiane/legiontweak
```

(needs the [GitHub CLI](https://cli.github.com/)). Every release also includes `LegionTweak.exe.sha256` to compare against:

```
certutil -hashfile LegionTweak.exe SHA256
```

### Antivirus scan

[VirusTotal report for v1.0.1](https://www.virustotal.com/gui/file/a4fd9224345d7ed24f62fe6fd8100a01d55647a008c75831ffefe4e8441d49f6): **2 of 70** engines flag it. Every release is a new build with a new hash, so to scan the exact file you downloaded, upload it to [virustotal.com](https://www.virustotal.com/) or search for the SHA-256 from its `.sha256` file.

The two are Microsoft (`Trojan:Win32/Wacatac.B!ml`) and SecureAge (`Malicious`). The `!ml` suffix means Microsoft's machine-learning model guessed, rather than matching known malware. Exes made with PyInstaller (the tool that packages Python scripts into an exe) often get this kind of heuristic detection because of how PyInstaller unpacks itself, and we believe these two are false positives. Because Microsoft is one of them, **Windows Defender may block the download**.

You don't have to take our word for it:

- Read the source: it's one file, [`lz_english.py`](lz_english.py)
- Check the build attestation above, which proves the exe was built from that source
- Or skip the exe and run the Python version from source

### Without the exe (Python)

Install [Python 3](https://www.python.org/downloads/) (tick "Add Python to PATH"), download this repository (**Code → Download ZIP**), extract it and double-click **`install.bat`**.

## Restore the original

Run `LegionTweak.exe` and choose **2  Restore original**, or double-click **`restore.bat`**. The original Chinese files are copied back from the backup in `C:\ProgramData\LegionZoneEnglish\backup`.

## Backups

Before changing a file, Legion Tweak saves the original to `C:\ProgramData\LegionZoneEnglish\backup\<Legion Zone version>`, along with `manifest.json`, which records the SHA-256 checksum of every original.

Legion Tweak copies these files back into `Program Files` as administrator, so it protects them:

- **Only administrators can change the backup.** Before every install or restore, `C:\ProgramData\LegionZoneEnglish` and everything in it is set to: owner Administrators, no inherited permissions, full control for SYSTEM and Administrators, read-only for Users. This also fixes the folder if it already existed with other permissions, for example from an older version. If the permissions can't be set, Legion Tweak stops without changing anything.
- **Links are refused.** If the backup folder or anything inside it is a symbolic link, junction or hard link, Legion Tweak stops.
- **Restore only puts back Legion Zone's own interface files.** A backup file is restored only if it's one of the `.js` / `.html` files Legion Tweak translates, inside the Legion Zone version folder, and its checksum matches `manifest.json`. Anything else is skipped and listed, and the backup is then kept instead of deleted.
- **Backups from v1.0.2 and older** have no `manifest.json`. They still restore, with a warning, using the file name checks only. Running install over one records its checksums.
- **Crash-safe writes.** Every file (backups, translated files, the manifest, restored files) is written to a temporary file in the same folder, flushed to disk, then swapped in. If the PC crashes or loses power mid-way, each file is either the old version or the new one, never half-written. The backup is only deleted once every file has been restored.

## After a Legion Zone update

Updates replace the patched files with new Chinese ones. Run `LegionTweak.exe` (or `install.bat`) again after updating. To stay in English without redoing this, turn off auto-update in Legion Zone's settings ("Enable auto-update").

## Command line

`LegionTweak.exe` takes the same options as the script:

```
python lz_english.py install     apply the translation
python lz_english.py restore     put the original files back
python lz_english.py status      show whether the patch is installed
  --dir "D:\Path\To\LegionZone"  if Legion Zone is installed somewhere else
  --no-restart                   don't close and reopen Legion Zone
```

## How it works

Legion Zone's interface is a web app stored locally in `LegionZone\<version>\localhtml`. The script finds Chinese text inside string literals in those files and replaces it with the English from `translations/en.tsv`. Before changing a file it saves the original to the backup folder. Every run translates from that original, so running it again after improving the translations is safe.

This repository contains **no Lenovo files**, only the translation table and the script that patches your own installation.

## Improving the translation

Translations live in [`translations/en.tsv`](translations/en.tsv), one per line:

```
原始中文<TAB>English text
```

Fix a line or add a missing one, run `install.bat` again to test, then open a pull request. Keep `${...}`, `{name}` and `\n` sequences exactly as they appear in the Chinese text: they are code placeholders.

## License

The script and translations are released under the MIT License (see [LICENSE](LICENSE)). Legion Zone and Lenovo are trademarks of Lenovo.
