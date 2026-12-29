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
import hashlib
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import time

FROZEN = getattr(sys, "frozen", False)  # running as the packaged LegionTweak.exe
HERE = os.path.dirname(sys.executable if FROZEN else os.path.abspath(__file__))
# translations bundled inside the exe; a translations folder next to it takes priority
BUNDLED = getattr(sys, "_MEIPASS", HERE)
DEFAULT_DIR = r"C:\Program Files (x86)\Lenovo\LegionZone"
PROCESSES = ("LegionZone.exe", "LZMain.exe")
TARGET_EXTS = (".js", ".html")
MANIFEST = "manifest.json"  # SHA-256 of every original, inside each version's backup folder
# Well-known SIDs, so icacls works on Windows in any language
SID_SYSTEM, SID_ADMINS, SID_USERS = "*S-1-5-18", "*S-1-5-32-544", "*S-1-5-32-545"


def _windows_dir(get, fallback):
    """System folder from the Windows API, not from environment variables a user can change."""
    buf = ctypes.create_unicode_buffer(260)
    try:
        if get(buf) and buf.value:
            return buf.value
    except Exception:
        pass
    return fallback


def program_data():
    # CSIDL_COMMON_APPDATA = 0x23; SHGetFolderPathW returns 0 on success
    return _windows_dir(lambda b: ctypes.windll.shell32.SHGetFolderPathW(None, 0x23, None, 0, b) == 0,
                        r"C:\ProgramData")


def system_exe(name):
    return os.path.join(_windows_dir(lambda b: ctypes.windll.kernel32.GetSystemDirectoryW(b, 260),
                                     r"C:\Windows\System32"), name)


# The backup folder. There is no option or environment variable to change it; only the tests point it elsewhere.
BACKUP_HOME = os.path.join(program_data(), "LegionZoneEnglish")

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
            if p.endswith(TARGET_EXTS) and not (sub == "localhtml/plugins" and "vendor" in p):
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


# ---- Backups -----------------------------------------------------------------
# install and restore run as administrator and write into Program Files, so the
# backup folder must not be writable by normal users: otherwise any program could
# plant files there for us to copy into Legion Zone.

def backup_dir(vdir):
    return os.path.join(BACKUP_HOME, "backup", os.path.basename(vdir))


def is_link(path):
    """True for symlinks, junctions and any other reparse point."""
    st = os.lstat(path)
    return stat.S_ISLNK(st.st_mode) or bool(getattr(st, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT)


def scan_tree(root):
    """Relative paths of all files under root. Stops on links, junctions and hard links."""
    files, todo = [], [root]
    while todo:
        with os.scandir(todo.pop()) as entries:
            entries = list(entries)
        for e in entries:
            if is_link(e.path):
                sys.exit(f"Unsafe backup folder: {e.path} is a link or junction. Nothing was changed.")
            if e.is_dir(follow_symlinks=False):
                todo.append(e.path)
            elif os.lstat(e.path).st_nlink > 1:
                sys.exit(f"Unsafe backup folder: {e.path} is a hard link. Nothing was changed.")
            else:
                files.append(os.path.relpath(e.path, root))
    return sorted(files)


def icacls(*args):
    r = subprocess.run([system_exe("icacls.exe"), *args], capture_output=True)
    if r.returncode:
        out = (r.stdout + r.stderr).decode("oem", errors="replace").strip()
        raise OSError(f"icacls {' '.join(args)} failed: {out}")


def lock_down(home):
    """Owner Administrators, no inherited permissions, SYSTEM and Administrators full
    control, Users read-only, for home and everything in it. /L makes icacls change a
    link itself instead of following it."""
    icacls(home, "/setowner", SID_ADMINS, "/L", "/Q")
    icacls(home, "/reset", "/L", "/Q")  # drop extra permissions someone else may have added
    icacls(home, "/inheritance:r", "/grant:r", f"{SID_SYSTEM}:(OI)(CI)F", f"{SID_ADMINS}:(OI)(CI)F",
           f"{SID_USERS}:(OI)(CI)RX", "/L", "/Q")
    scan_tree(home)  # no links anywhere before working recursively
    if os.listdir(home):
        everything = os.path.join(home, "*")
        icacls(everything, "/setowner", SID_ADMINS, "/T", "/L", "/Q")
        icacls(everything, "/reset", "/T", "/L", "/Q")  # inherit only the permissions set above


def secure_backup():
    """Make the backup folder admin-only before it is read or written. Stops if that fails."""
    home = BACKUP_HOME
    try:
        if os.path.lexists(home) and is_link(home):
            sys.exit(f"Unsafe backup folder: {home} is a link or junction. Nothing was changed.")
        os.makedirs(home, exist_ok=True)
        lock_down(home)
    except OSError as e:
        sys.exit(f"Could not secure the backup folder {home}, so nothing was changed.\n{e}")
    if is_link(home):
        sys.exit(f"Unsafe backup folder: {home} is a link or junction. Nothing was changed.")
    scan_tree(home)  # check again now that nobody else can write there


def write_atomic(path, data, times=None):
    """Write to a temporary file next to path, flush it to disk, then swap it in, so a
    crash leaves either the old file or the new one, never half of one."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=os.path.dirname(path), prefix=".lztweak-", suffix=".tmp")
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())
        if times:
            os.utime(tmp, ns=times)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.remove(tmp)
        except OSError:
            pass
        raise


def read_bytes(path):
    with open(path, "rb") as f:
        return f.read()


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def load_manifest(bdir):
    """{relative path: SHA-256} of the originals, or None for a backup made by an older Legion Tweak."""
    path = os.path.join(bdir, MANIFEST)
    if not os.path.exists(path):
        return None
    try:
        files = json.loads(read_bytes(path).decode("utf-8"))["files"]
        if all(isinstance(k, str) and isinstance(v, str) for k, v in files.items()):
            return files
    except (ValueError, KeyError, AttributeError, TypeError):
        pass
    sys.exit(f"The backup checksum file {path} is damaged. Nothing was changed.")


def save_manifest(bdir, files):
    data = json.dumps({"version": 1, "files": files}, indent=1, sort_keys=True).encode("utf-8")
    write_atomic(os.path.join(bdir, MANIFEST), data)


def manifest_key(rel):
    return rel.replace("\\", "/")


def restore_target(rel, vdir, allowed):
    """Where a backup file goes back to, or (None, reason) if it must not be restored.
    allowed maps normcase(relative path) to every file target_files() finds."""
    parts = rel.replace("/", "\\").split("\\")
    if os.path.isabs(rel) or os.path.splitdrive(rel)[0] or ".." in parts or "" in parts:
        return None, "unsafe path"
    if not rel.lower().endswith(TARGET_EXTS):
        return None, "not a file Legion Tweak changes"
    dest = allowed.get(os.path.normcase(rel))
    if dest is None:
        return None, "not a Legion Zone file Legion Tweak changes"
    root = os.path.realpath(vdir)
    if os.path.commonpath([root, os.path.realpath(dest)]) != root:
        return None, "outside the Legion Zone folder"
    return dest, None


def install(vdir, restart):
    mapping = load_translations()
    keys = sorted(mapping, key=len, reverse=True)
    pat = re.compile(r"(?<=[\"'`>])(" + "|".join(re.escape(k) for k in keys) + r")(?=[\"'`<])")
    bdir = backup_dir(vdir)
    secure_backup()
    manifest = load_manifest(bdir)
    if manifest is None:
        manifest = {}
    stats = {"replaced": 0, "kept": 0}
    if restart:
        stop_app()
    changed, skipped, unverified = 0, [], 0
    for f in target_files(vdir):
        rel = os.path.relpath(f, vdir)
        key = manifest_key(rel)
        bak = os.path.join(bdir, rel)
        # always translate from the original, so re-running with new translations works
        has_backup = os.path.exists(bak)
        raw = read_bytes(bak if has_backup else f)
        if has_backup and key in manifest and manifest[key] != sha256(raw):
            skipped.append(rel)
            continue
        bom = raw.startswith(b"\xef\xbb\xbf")
        text = raw.decode("utf-8-sig", errors="surrogateescape")
        new = translate(text, mapping, pat, stats)
        if new == text:
            continue
        if not has_backup:
            st = os.stat(f)
            write_atomic(bak, raw, (st.st_atime_ns, st.st_mtime_ns))
        if key not in manifest:
            unverified += has_backup  # backup made by an older version: record it as it is now
            manifest[key] = sha256(raw)
            save_manifest(bdir, manifest)
        write_atomic(f, (b"\xef\xbb\xbf" if bom else b"") + new.encode("utf-8", errors="surrogateescape"))
        changed += 1
    print(f"Legion Zone {os.path.basename(vdir)}: {changed} files translated, "
          f"{stats['replaced']} texts replaced, {stats['kept']} internal strings left unchanged.")
    print(f"Originals backed up in {bdir}")
    if unverified:
        print(f"Warning: {unverified} backup files were made by an older Legion Tweak without checksums. "
              "They were used as they are and their checksums are now recorded.")
    if skipped:
        print(f"Skipped {len(skipped)} files because their backup changed since it was made:")
        for rel in skipped:
            print("  " + rel)
    if restart:
        start_app(vdir)


def restore(vdir, restart):
    bdir = backup_dir(vdir)
    secure_backup()
    if not os.path.isdir(bdir):
        sys.exit("No backup found for this Legion Zone version; nothing to restore.")
    manifest = load_manifest(bdir)
    files = [r for r in scan_tree(bdir) if r != MANIFEST]
    if manifest is None:
        print("Warning: this backup was made by an older Legion Tweak and has no checksums. "
              "Only Legion Zone's own interface files will be restored.")
    allowed = {os.path.normcase(os.path.relpath(f, vdir)): f for f in target_files(vdir)}
    if restart:
        stop_app()
    restored, skipped = 0, []
    for rel in files:
        dest, reason = restore_target(rel, vdir, allowed)
        b = os.path.join(bdir, rel)
        if dest:
            try:
                data = read_bytes(b)
            except OSError as e:
                dest, reason = None, f"could not be read: {e}"
        if dest:
            if manifest is not None and manifest.get(manifest_key(rel)) is None:
                dest, reason = None, "not recorded when the backup was made"
            elif manifest is not None and manifest[manifest_key(rel)] != sha256(data):
                dest, reason = None, "changed since the backup was made"
        if not dest:
            skipped.append(f"{rel} ({reason})")
            continue
        try:
            st = os.stat(b)
            write_atomic(dest, data, (st.st_atime_ns, st.st_mtime_ns))
            restored += 1
        except OSError as e:
            skipped.append(f"{rel} (could not be written: {e})")
    present = {manifest_key(r) for r in files}
    skipped += [f"{k} (missing from the backup)" for k in sorted(manifest or {}) if k not in present]
    print(f"Restored {restored} original files.")
    if skipped:
        print(f"Not restored ({len(skipped)}):")
        for s in skipped:
            print("  " + s)
    else:
        shutil.rmtree(bdir)
    if restart:
        start_app(vdir)
    if skipped:
        sys.exit(f"The backup was kept in {bdir}.")


def status(vdir):
    # runs without admin rights: only reads, so the backup folder isn't secured here
    bdir = backup_dir(vdir)
    n = sum(len([x for x in f if x != MANIFEST]) for _, _, f in os.walk(bdir)) if os.path.isdir(bdir) else 0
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
