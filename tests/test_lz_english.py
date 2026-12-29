"""Tests for lz_english.py. They only touch a fake Legion Zone folder and a fake
backup folder in a temp directory, never the real installation.

Run from the repository folder:  python -m unittest discover -s tests -v

Tests that lock down the backup folder need an administrator prompt; without
one they are skipped and the others run with the permission step stubbed out.
"""
import contextlib
import ctypes
import io
import os
import shutil
import subprocess
import sys
import tempfile
import textwrap
import unittest
from ctypes import wintypes
from unittest import mock

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO)
import lz_english as lz  # noqa: E402

ADMIN = lz.is_admin()
REAL_LOCK_DOWN = lz.lock_down  # tests without admin rights replace it with a stub
VER = "3.0.1.12093"
BOM = b"\xef\xbb\xbf"
FAKE_FILES = {
    # path inside the version folder: content (all keys exist in translations/en.tsv)
    r"localhtml\js\app.js": BOM + 'var a="关闭",b="一键加速";if(x==="关闭")y();'.encode(),
    r"localhtml\js\sub\deep.js": 'm({msg:"空间管理"})'.encode(),
    r"localhtml\js\plain.js": b"var x=1;",
    r"localhtml\plugins\vendor\v.js": 'q("关闭")'.encode(),
    r"localhtml\index.html": "<title>关闭</title>".encode(),
    r"ui\a.html": "<b>一键加速</b>".encode(),
}
CHANGED = [r"localhtml\js\app.js", r"localhtml\js\sub\deep.js", r"localhtml\index.html", r"ui\a.html"]


def read(path):
    with open(path, "rb") as f:
        return f.read()


def write(path, data):
    with open(path, "wb") as f:
        f.write(data)


def snapshot(root):
    out = {}
    for d, _, names in os.walk(root):
        for n in names:
            p = os.path.join(d, n)
            out[os.path.relpath(p, root)] = read(p)
    return out


def run(fn, *args):
    """Call fn, return (printed output, exit message or None)."""
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        try:
            fn(*args)
            code = None
        except SystemExit as e:
            code = str(e.code)
    return buf.getvalue(), code


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="lztweak-test-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.vdir = os.path.join(self.tmp, "LegionZone", VER)
        for rel, data in FAKE_FILES.items():
            p = os.path.join(self.vdir, rel)
            os.makedirs(os.path.dirname(p), exist_ok=True)
            write(p, data)
        self.home = os.path.join(self.tmp, "LegionZoneEnglish")
        self.bdir = os.path.join(self.home, "backup", VER)
        for name, value in [("BACKUP_HOME", self.home)] + ([] if ADMIN else [("lock_down", lambda home: None)]):
            p = mock.patch.object(lz, name, value)
            p.start()
            self.addCleanup(p.stop)

    def install(self):
        out, code = run(lz.install, self.vdir, False)
        self.assertIsNone(code, out)
        return out

    def plant(self, rel, data):
        p = os.path.join(self.bdir, rel)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        write(p, data)


class InstallRestore(Base):
    def test_install_then_restore_is_byte_identical(self):
        before = snapshot(self.vdir)
        self.install()
        after = snapshot(self.vdir)
        for rel in CHANGED:
            self.assertNotEqual(after[rel], before[rel], rel)
        self.assertTrue(after[r"localhtml\js\app.js"].startswith(BOM))
        self.assertIn(b"===\"\xe5\x85\xb3\xe9\x97\xad\"", after[r"localhtml\js\app.js"])  # data string kept
        self.assertEqual(after[r"localhtml\plugins\vendor\v.js"], before[r"localhtml\plugins\vendor\v.js"])
        self.assertEqual(sorted(lz.load_manifest(self.bdir)), sorted(r.replace("\\", "/") for r in CHANGED))
        out, code = run(lz.restore, self.vdir, False)
        self.assertIsNone(code, out)
        self.assertEqual(snapshot(self.vdir), before)
        self.assertFalse(os.path.exists(self.bdir), "backup should be removed after a full restore")

    def test_installing_twice_translates_from_original(self):
        before = snapshot(self.vdir)
        self.install()
        once = snapshot(self.vdir)
        self.install()
        self.assertEqual(snapshot(self.vdir), once)
        for rel in CHANGED:
            self.assertEqual(read(os.path.join(self.bdir, rel)), before[rel])

    def test_planted_extra_files_are_not_restored(self):
        before = snapshot(self.vdir)
        self.install()
        self.plant(r"localhtml\js\evil.js", b"evil()")           # not a Legion Zone file
        self.plant(r"localhtml\js\plain.js", b"evil()")          # real file, never backed up
        self.plant(r"localhtml\js\evil.dll", b"MZ")
        out, code = run(lz.restore, self.vdir, False)
        self.assertIsNotNone(code, "restore should report that the backup was kept")
        self.assertIn(r"evil.js (not a Legion Zone file", out)
        self.assertIn(r"plain.js (not recorded when the backup was made)", out)
        self.assertIn(r"evil.dll (not a file Legion Tweak changes)", out)
        self.assertFalse(os.path.exists(os.path.join(self.vdir, r"localhtml\js\evil.js")))
        self.assertEqual(snapshot(self.vdir), before)
        self.assertTrue(os.path.isdir(self.bdir), "backup must be kept when files were skipped")

    def test_modified_backup_is_skipped_and_reported(self):
        self.install()
        patched = snapshot(self.vdir)
        self.plant(r"localhtml\js\app.js", b"tampered")
        out, code = run(lz.install, self.vdir, False)
        self.assertIn(r"localhtml\js\app.js", out)
        self.assertEqual(snapshot(self.vdir)[r"localhtml\js\app.js"], patched[r"localhtml\js\app.js"])
        out, code = run(lz.restore, self.vdir, False)
        self.assertIsNotNone(code)
        self.assertIn(r"localhtml\js\app.js (changed since the backup was made)", out)
        self.assertEqual(snapshot(self.vdir)[r"localhtml\js\app.js"], patched[r"localhtml\js\app.js"])
        self.assertEqual(snapshot(self.vdir)[r"ui\a.html"], FAKE_FILES[r"ui\a.html"])
        self.assertTrue(os.path.isdir(self.bdir))

    def test_old_backup_without_manifest_restores(self):
        before = snapshot(self.vdir)
        self.install()
        os.remove(os.path.join(self.bdir, lz.MANIFEST))  # what v1.0.1 / v1.0.2 left behind
        self.plant(r"localhtml\js\evil.js", b"evil()")
        out, code = run(lz.restore, self.vdir, False)
        self.assertIn("no checksums", out)
        self.assertIn("evil.js", out)
        self.assertEqual(snapshot(self.vdir), before)

    def test_install_over_old_backup_records_checksums(self):
        before = snapshot(self.vdir)
        self.install()
        os.remove(os.path.join(self.bdir, lz.MANIFEST))
        out = self.install()
        self.assertIn("without checksums", out)
        self.assertEqual(len(lz.load_manifest(self.bdir)), len(CHANGED))
        out, code = run(lz.restore, self.vdir, False)
        self.assertIsNone(code, out)
        self.assertEqual(snapshot(self.vdir), before)

    def test_damaged_manifest_stops(self):
        self.install()
        write(os.path.join(self.bdir, lz.MANIFEST), b"{not json")
        out, code = run(lz.restore, self.vdir, False)
        self.assertIn("damaged", code)

    def test_junction_in_backup_is_refused(self):
        self.install()
        patched = snapshot(self.vdir)
        outside = os.path.join(self.tmp, "outside")
        os.makedirs(outside)
        write(os.path.join(outside, "app.js"), b"evil()")
        link = os.path.join(self.bdir, "localhtml", "linked")
        subprocess.run(["cmd", "/c", "mklink", "/J", link, outside], check=True, capture_output=True)
        out, code = run(lz.restore, self.vdir, False)
        self.assertIn("link or junction", code)
        self.assertEqual(snapshot(self.vdir), patched)

    def test_backup_home_junction_is_refused(self):
        os.makedirs(os.path.join(self.tmp, "elsewhere"))
        subprocess.run(["cmd", "/c", "mklink", "/J", self.home, os.path.join(self.tmp, "elsewhere")],
                       check=True, capture_output=True)
        out, code = run(lz.install, self.vdir, False)
        self.assertIn("link or junction", code)
        self.assertEqual(snapshot(self.vdir), FAKE_FILES)

    def test_restore_target_rejects_unsafe_paths(self):
        allowed = {os.path.normcase(os.path.relpath(f, self.vdir)): f for f in lz.target_files(self.vdir)}
        ok, _ = lz.restore_target(r"localhtml\js\app.js", self.vdir, allowed)
        self.assertEqual(os.path.normpath(ok), os.path.join(self.vdir, r"localhtml\js\app.js"))
        for rel in [r"..\evil.js", r"localhtml\..\..\evil.js", r"C:\Windows\evil.js", r"\evil.js",
                    r"localhtml\js\app.dll", r"localhtml\plugins\vendor\v.js", "LegionZone.exe"]:
            self.assertIsNone(lz.restore_target(rel, self.vdir, allowed)[0], rel)


class CrashSafety(Base):
    def test_failed_write_leaves_original_intact(self):
        with mock.patch.object(lz.os, "replace", side_effect=OSError("disk full")):
            with self.assertRaises(OSError):
                run(lz.install, self.vdir, False)
        self.assertEqual(snapshot(self.vdir), FAKE_FILES)  # and no temp files left behind

    def test_crash_mid_write_leaves_original_intact(self):
        # Kill the process at the 3rd fsync: the first file's backup and the manifest
        # are written, its translated version is in a temp file but not swapped in yet.
        script = os.path.join(self.tmp, "crash.py")
        write(script, textwrap.dedent(f"""
            import os, sys
            sys.path.insert(0, {REPO!r})
            import lz_english as lz
            lz.BACKUP_HOME = {self.home!r}
            if not lz.is_admin():
                lz.lock_down = lambda home: None
            calls, real = [0], os.fsync
            def fsync(fd):
                calls[0] += 1
                if calls[0] == 3:
                    os._exit(9)
                real(fd)
            os.fsync = fsync
            lz.install({self.vdir!r}, False)
        """).encode("utf-8"))
        r = subprocess.run([sys.executable, script], capture_output=True)
        self.assertEqual(r.returncode, 9, r.stderr)
        now = snapshot(self.vdir)
        leftovers = [p for p in now if os.path.basename(p).startswith(".lztweak-")]
        self.assertEqual(len(leftovers), 1, now.keys())  # the unfinished temp file
        for rel, data in FAKE_FILES.items():
            self.assertEqual(now[rel], data, rel)
        # the next run picks up from there and everything still restores
        self.install()
        out, code = run(lz.restore, self.vdir, False)
        self.assertIsNone(code, out)
        now = snapshot(self.vdir)
        self.assertEqual({k: v for k, v in now.items() if k not in leftovers}, FAKE_FILES)


# ---- Permissions (Windows, needs an administrator prompt) ----------------------

advapi32 = ctypes.WinDLL("advapi32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
kernel32.GetCurrentProcess.restype = wintypes.HANDLE
kernel32.LocalFree.argtypes = [ctypes.c_void_p]
advapi32.OpenProcessToken.argtypes = [wintypes.HANDLE, wintypes.DWORD, ctypes.POINTER(wintypes.HANDLE)]
advapi32.ConvertStringSidToSidW.argtypes = [wintypes.LPCWSTR, ctypes.POINTER(ctypes.c_void_p)]
advapi32.ConvertSidToStringSidW.argtypes = [ctypes.c_void_p, ctypes.POINTER(wintypes.LPWSTR)]
advapi32.CreateRestrictedToken.argtypes = [wintypes.HANDLE, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p,
                                           wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD, ctypes.c_void_p,
                                           ctypes.POINTER(wintypes.HANDLE)]
advapi32.ImpersonateLoggedOnUser.argtypes = [wintypes.HANDLE]
advapi32.GetNamedSecurityInfoW.argtypes = [wintypes.LPCWSTR, ctypes.c_int, wintypes.DWORD,
                                           ctypes.POINTER(ctypes.c_void_p), ctypes.c_void_p, ctypes.c_void_p,
                                           ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p)]
advapi32.GetNamedSecurityInfoW.restype = wintypes.DWORD


class SidAndAttributes(ctypes.Structure):
    _fields_ = [("Sid", ctypes.c_void_p), ("Attributes", wintypes.DWORD)]


def owner_of(path):
    owner, sd, text = ctypes.c_void_p(), ctypes.c_void_p(), wintypes.LPWSTR()
    rc = advapi32.GetNamedSecurityInfoW(path, 1, 1, ctypes.byref(owner), None, None, None, ctypes.byref(sd))
    assert rc == 0, rc
    assert advapi32.ConvertSidToStringSidW(owner, ctypes.byref(text))
    value = text.value
    kernel32.LocalFree(text)
    kernel32.LocalFree(sd)
    return value


@contextlib.contextmanager
def as_non_admin():
    """Run this thread as the current user with the Administrators group switched
    off and all admin privileges removed: what a normal program would have."""
    token, restricted, admins = wintypes.HANDLE(), wintypes.HANDLE(), ctypes.c_void_p()
    assert advapi32.OpenProcessToken(kernel32.GetCurrentProcess(), 0x1 | 0x2 | 0x4 | 0x8, ctypes.byref(token))
    assert advapi32.ConvertStringSidToSidW("S-1-5-32-544", ctypes.byref(admins))
    disable = SidAndAttributes(admins, 0)
    assert advapi32.CreateRestrictedToken(token, 0x1, 1, ctypes.byref(disable), 0, None, 0, None,
                                          ctypes.byref(restricted)), ctypes.get_last_error()
    assert advapi32.ImpersonateLoggedOnUser(restricted), ctypes.get_last_error()
    try:
        yield
    finally:
        advapi32.RevertToSelf()
        kernel32.CloseHandle(restricted)
        kernel32.CloseHandle(token)
        kernel32.LocalFree(admins)


def icacls(*args):
    subprocess.run([lz.system_exe("icacls.exe"), *args], check=True, capture_output=True)


class Permissions(Base):
    @unittest.skipIf(ADMIN, "only meaningful without admin rights")
    def test_without_admin_securing_fails_with_clear_error(self):
        with mock.patch.object(lz, "lock_down", REAL_LOCK_DOWN):
            out, code = run(lz.install, self.vdir, False)
        self.assertIn("Could not secure the backup folder", code)
        self.assertEqual(snapshot(self.vdir), FAKE_FILES)

    @unittest.skipUnless(ADMIN, "needs an administrator prompt")
    def test_non_admin_has_no_write_access(self):
        # start from the worst case: folder exists, Users own it, Everyone has full control
        old = os.path.join(self.bdir, "localhtml", "js", "app.js")
        os.makedirs(os.path.dirname(old))
        write(old, b"planted before the fix")
        icacls(self.home, "/grant", "*S-1-1-0:(OI)(CI)F", "/T")
        icacls(self.home, "/setowner", "*S-1-5-32-545", "/T")
        with as_non_admin():  # check the test itself: a normal program can write there now
            write(os.path.join(self.home, "probe.txt"), b"")
        os.remove(os.path.join(self.home, "probe.txt"))

        out, code = run(lz.secure_backup)
        self.assertIsNone(code, out)

        for p in (self.home, self.bdir, old):
            self.assertEqual(owner_of(p), "S-1-5-32-544", p)
        with as_non_admin():
            for attempt in (lambda: write(os.path.join(self.home, "new.txt"), b"x"),
                            lambda: write(os.path.join(self.bdir, "new.js"), b"x"),
                            lambda: open(old, "r+b").close(),
                            lambda: os.mkdir(os.path.join(self.bdir, "newdir")),
                            lambda: os.remove(old),
                            lambda: os.rename(old, old + ".x")):
                with self.assertRaises(PermissionError):
                    attempt()
            self.assertEqual(read(old), b"planted before the fix")  # reading still works


if __name__ == "__main__":
    unittest.main()
