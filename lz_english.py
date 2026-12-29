"""Legion Zone English patch.

Translates the Chinese interface of Lenovo Legion Zone into English by
replacing UI text in the app's local web files. Originals are backed up
first and can be restored at any time.

Usage (run as administrator, or let the script ask for it):
    python lz_english.py install    apply the English translation
    python lz_english.py restore    put the original Chinese files back
    python lz_english.py status     show what is installed

Options:
    --dir PATH   Legion Zone install folder
                 (default: C:\\Program Files (x86)\\Lenovo\\LegionZone)
    --no-restart don't close/reopen Legion Zone
"""
import argparse
import ctypes
import glob
import os
import re
import shutil
import subprocess
import sys
import time

FROZEN = getattr(sys, "frozen", False)  # running as the packaged LegionTweak.exe
HERE = os.path.dirname(sys.executable if FROZEN else os.path.abspath(__file__))
# translations bundled inside the exe; a translations folder next to it takes priority
BUNDLED = getattr(sys, "_MEIPASS", HERE)
DEFAULT_DIR = r"C:\Program Files (x86)\Lenovo\LegionZone"
BACKUP_ROOT = os.path.join(os.environ.get("ProgramData", r"C:\ProgramData"), "LegionZoneEnglish", "backup")
PROCESSES = ("LegionZone.exe", "LZMain.exe")

# Leave strings alone where the code uses them as data rather than display text
# (object keys, comparisons, lookups); translating those would break features.
BEFORE_DATA = re.compile(r"(===|!==|==|!=|case |includes\(|indexOf\(|startsWith\(|endsWith\(|\[|has\(|get\()\s*[\"'`]$")
AFTER_DATA = re.compile(r"^[\"'`]\s*(:|===|!==|==|!=|\]|in\b)")
EDGE = re.compile(r"^((?:\s|\\[nrt])*)(.*?)((?:\s|\\[nrt])*)$", re.S)


def is_admin():
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return False


def relaunch_as_admin():
    script = [] if FROZEN else [os.path.abspath(__file__)]
    args = " ".join(f'"{a}"' for a in script + sys.argv[1:])
    rc = ctypes.windll.shell32.ShellExecuteW(None, "runas", sys.executable, args, HERE, 1)
    if rc <= 32:
        sys.exit("Administrator rights are needed to change files in Program Files.")
    os._exit(0)  # the elevated copy takes over; close this window


def find_version_dir(base):
    cands = [d for d in glob.glob(os.path.join(base, "*")) if os.path.isdir(os.path.join(d, "localhtml"))]
    if not cands:
        sys.exit(f"Legion Zone not found in {base}. Use --dir to point to its install folder.")
    def key(d):
        try:
            return tuple(int(x) for x in os.path.basename(d).split("."))
        except ValueError:
            return (0,)
    return max(cands, key=key)


def target_files(vdir):
    files = []
    for sub in ("localhtml/js", "localhtml/legion-zone-plugin", "localhtml/plugins"):
        for p in glob.glob(os.path.join(vdir, sub, "**", "*"), recursive=True):
            if p.endswith((".js", ".html")) and not (sub == "localhtml/plugins" and "vendor" in p):
                files.append(p)
    files.append(os.path.join(vdir, "localhtml", "index.html"))
    files += glob.glob(os.path.join(vdir, "ui", "*.html"))
    return [f for f in files if os.path.isfile(f)]


def load_translations():
    mapping = {}
    tdir = os.path.join(HERE, "translations")
    if not glob.glob(os.path.join(tdir, "*.tsv")):
        tdir = os.path.join(BUNDLED, "translations")
    for path in sorted(glob.glob(os.path.join(tdir, "*.tsv"))):
        for line in open(path, encoding="utf-8-sig"):
            line = line.rstrip("\r\n")
            if not line or line.startswith("#") or "\t" not in line:
                continue
            zh, en = line.split("\t", 1)
            lead, _, trail = EDGE.match(zh).groups()
            new = lead + en.strip() + trail
            # keep a space the English needs to separate it from neighbouring text
            if en.startswith(" ") and not lead:
                new = " " + new.lstrip()
            if en.endswith(" ") and not trail:
                new = new.rstrip() + " "
            # never add quote characters that could end a JS/HTML string early
            new = new.replace('"', "\u201d").replace("'", "\u2019").replace("`", "\u2019")
            mapping[zh] = new
    if not mapping:
        sys.exit("No translations found in the translations folder.")
    return mapping


def translate(text, mapping, pat, stats):
    def repl(m):
        s, a, b = m.string, m.start(1), m.end(1)
        if BEFORE_DATA.search(s[max(0, a - 14):a]) or AFTER_DATA.search(s[b:b + 6]):
            ternary = re.match(r"^[\"'`]\s*:", s[b:b + 6]) and re.search(r"\?\s*[\"'`]$", s[max(0, a - 3):a])
            if not ternary:
                stats["kept"] += 1
                return m.group(1)
        stats["replaced"] += 1
        return mapping[m.group(1)]
    return pat.sub(repl, text)


def stop_app():
    for p in PROCESSES:
        subprocess.run(["taskkill", "/f", "/im", p], capture_output=True)
    time.sleep(2)


def start_app(vdir):
    exe = os.path.join(vdir, "LegionZone.exe")
    if not os.path.exists(exe):
        return
    # Start it through Explorer: that runs Legion Zone as a normal (non-admin)
    # app with a clean environment. Launching it directly from the packaged exe
    # passes on PyInstaller's DLL search path and env vars, and it fails to start.
    env = {k: v for k, v in os.environ.items() if not k.startswith(("_MEI", "_PYI"))}
    try:
        ctypes.windll.kernel32.SetDllDirectoryW(None)
    except Exception:
        pass
    windir = os.environ.get("WINDIR", r"C:\Windows")
    subprocess.Popen([os.path.join(windir, "explorer.exe"), exe], cwd=windir, env=env, close_fds=True)


def install(vdir, restart):
    mapping = load_translations()
    keys = sorted(mapping, key=len, reverse=True)
    pat = re.compile(r"(?<=[\"'`>])(" + "|".join(re.escape(k) for k in keys) + r")(?=[\"'`<])")
    bdir = os.path.join(BACKUP_ROOT, os.path.basename(vdir))
    stats = {"replaced": 0, "kept": 0}
    if restart:
        stop_app()
    changed = 0
    for f in target_files(vdir):
        rel = os.path.relpath(f, vdir)
        bak = os.path.join(bdir, rel)
        # always translate from the original, so re-running with new translations works
        src = bak if os.path.exists(bak) else f
        raw = open(src, "rb").read()
        bom = raw.startswith(b"\xef\xbb\xbf")
        text = raw.decode("utf-8-sig", errors="surrogateescape")
        new = translate(text, mapping, pat, stats)
        if new == text:
            continue
        if not os.path.exists(bak):
            os.makedirs(os.path.dirname(bak), exist_ok=True)
            shutil.copy2(f, bak)
        open(f, "wb").write((b"\xef\xbb\xbf" if bom else b"") + new.encode("utf-8", errors="surrogateescape"))
        changed += 1
    print(f"Legion Zone {os.path.basename(vdir)}: {changed} files translated, "
          f"{stats['replaced']} texts replaced, {stats['kept']} internal strings left unchanged.")
    print(f"Originals backed up in {bdir}")
    if restart:
        start_app(vdir)


def restore(vdir, restart):
    bdir = os.path.join(BACKUP_ROOT, os.path.basename(vdir))
    if not os.path.isdir(bdir):
        sys.exit("No backup found for this Legion Zone version; nothing to restore.")
    if restart:
        stop_app()
    n = 0
    for root, _, names in os.walk(bdir):
        for name in names:
            b = os.path.join(root, name)
            shutil.copy2(b, os.path.join(vdir, os.path.relpath(b, bdir)))
            n += 1
    shutil.rmtree(bdir)
    print(f"Restored {n} original files.")
    if restart:
        start_app(vdir)


def status(vdir):
    bdir = os.path.join(BACKUP_ROOT, os.path.basename(vdir))
    n = sum(len(f) for _, _, f in os.walk(bdir)) if os.path.isdir(bdir) else 0
    print(f"Legion Zone version: {os.path.basename(vdir)}")
    print("English patch: " + (f"installed ({n} files changed)" if n else "not installed"))


def menu():
    """Shown when the exe is double-clicked without arguments."""
    print("Legion Tweak - Legion Zone in English\n")
    print("  1  Install English")
    print("  2  Restore original (Chinese)")
    print("  3  Show status")
    print("  4  Exit\n")
    choice = input("Choose 1-4: ").strip()
    return {"1": "install", "2": "restore", "3": "status"}.get(choice)


def main():
    ap = argparse.ArgumentParser(description="Legion Tweak - Legion Zone English patch")
    ap.add_argument("action", nargs="?", choices=["install", "restore", "status"])
    ap.add_argument("--dir", default=DEFAULT_DIR)
    ap.add_argument("--no-restart", action="store_true")
    a = ap.parse_args()
    # pause before closing when started by double-click, so the result can be read
    interactive = (a.action is None or FROZEN) and not a.no_restart
    try:
        if a.action is None:
            a.action = menu()
            if a.action is None:
                return
            if a.action != "status" and not is_admin():
                sys.argv.append(a.action)
                relaunch_as_admin()
        vdir = find_version_dir(a.dir)
        if a.action == "status":
            return status(vdir)
        if not is_admin():
            relaunch_as_admin()
        (install if a.action == "install" else restore)(vdir, not a.no_restart)
    except SystemExit as e:
        if e.code not in (0, None):
            print(e.code)
    finally:
        if interactive:
            try:
                input("\nPress Enter to close...")
            except EOFError:
                pass


if __name__ == "__main__":
    main()
