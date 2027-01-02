#!/usr/bin/env python3
"""A Mac's stick with a GUID Partition Map gets a plain table and keeps its files (src/table.c), on pictures of sticks.

    build.sh host out/bootmenu && python3 tests/test_table.py out/bootmenu
"""
import os
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
import uuid
import zlib
from pathlib import Path

from test_wait import vol_id

EFI, DATA = uuid.UUID("c12a7328-f81f-11d2-ba4b-00a0c93ec93b"), uuid.UUID("ebd0a0a2-b9e5-4433-87c0-68b6b72699c7")
RESERVED, LINUX = uuid.UUID("e3c9e316-0b5c-4db8-817d-f92df00215ae"), uuid.UUID("0fc63daf-8483-4772-8e79-3d69d8477de4")
SECTORS = 500000
HIDDEN = (EFI, 40, 409639, "EFI System Partition")
MUSIC = (DATA, 411648, SECTORS - 2048, "")
FINE, OLD, NEW = 0, 1, 2


def guid_table(parts, sectors=SECTORS):
    """The first 34 sectors and the last 33"""
    entries = b"".join(kind.bytes_le + uuid.uuid4().bytes_le + struct.pack("<QQQ", a, b, 0) + name.encode("utf-16-le").ljust(72, b"\0")
                       for kind, a, b, name in parts).ljust(128 * 128, b"\0")

    def header(own, other, at):
        raw = lambda crc: struct.pack("<8sIIIIQQQQ16sQIII", b"EFI PART", 0x10000, 92, crc, 0, own, other, 34, sectors - 34, b"d" * 16, at, 128, 128, zlib.crc32(entries))
        return raw(zlib.crc32(raw(0))).ljust(512, b"\0")
    first = b"\0" * 446 + struct.pack("<B3sB3sII", 0, b"\0\2\0", 0xee, b"\xff\xff\xff", 1, sectors - 1) + b"\0" * 48 + b"\x55\xaa"
    return first + header(1, sectors - 1, 2) + entries, entries + header(sectors - 1, 1, sectors - 33)


def folder_entry(name, attribute, cluster=0, size=0):
    return name.encode().ljust(11) + bytes([attribute]) + b"\0" * 8 + struct.pack("<H", cluster >> 16) + b"\0" * 4 + struct.pack("<HI", cluster & 0xffff, size)


def fat32(count, folders):
    """A FAT32 as newfs_msdos makes it: {cluster: (next, entries)}"""
    length = 3200
    b = bytearray(512)
    b[:11] = b"\xeb\x58\x90BSD  4.4"
    struct.pack_into("<HBHBHHBH", b, 11, 512, 1, 32, 2, 0, 0, 0xf0, 0)
    struct.pack_into("<IIHHI", b, 32, count, length, 0, 0, 2)
    b[82:90], b[510:] = b"FAT32   ", b"\x55\xaa"
    table = bytearray(512 * 2)
    struct.pack_into("<II", table, 0, 0x0ffffff0, 0x0fffffff)
    data = {}
    for cluster, (then, entries) in folders.items():
        struct.pack_into("<I", table, 4 * cluster, then)
        data[32 + 2 * length + cluster - 2] = entries
    return {0: bytes(b), 32: bytes(table), **data}


NAME = folder_entry("EFI", 8)
END = 0x0fffffff


class Table(unittest.TestCase):
    def setUp(self):
        self.box = Path(tempfile.mkdtemp(dir="/dev/shm" if os.path.isdir("/dev/shm") else None))
        self.addCleanup(shutil.rmtree, self.box)
        self.stick, self.picture = self.box / "stick", self.box / "drive.img"
        self.stick.mkdir()
        self.saved = self.stick / "data/bootmenu/partition-table.bin"

    def make(self, parts=(HIDDEN, MUSIC), folders=None, head=None, start=None):
        begin, end = guid_table(parts)
        self.start = MUSIC[1] if start is None else start
        with open(self.picture, "wb") as f:
            f.truncate(SECTORS * 512)
            f.write(head or begin)
            f.seek((SECTORS - 33) * 512)
            f.write(end)
            for kind, at, to, _ in parts:
                if kind == EFI and folders != "none":
                    for sector, what in fat32(to - at + 1, folders or {2: (END, NAME)}).items():
                        f.seek((at + sector) * 512)
                        f.write(what)
            f.seek(MUSIC[1] * 512)
            f.write(b"\xeb\x58\x90MSDOS5.0 the partition".ljust(4096, b"!"))
            f.seek((SECTORS - 2048) * 512)
            f.write(b"its last sector".ljust(512, b"!"))
        return self.read()

    def put_back(self, whole, size=1 << 20):
        with open(self.picture, "wb") as f:
            f.truncate(len(whole))
            for at in range(0, len(whole), size):  # empty parts take no room
                if whole.count(0, at, at + size) < min(size, len(whole) - at):
                    f.seek(at)
                    f.write(whole[at:at + size])

    def read(self):
        return self.picture.read_bytes()

    def run_it(self, *words, status=FINE, cut=None, unit="sp16", command="table", bad="0"):
        env = {**os.environ, "BM_DISK": str(self.picture), "BM_START": str(self.start), "BM_UNIT": unit, "BM_WAIT_BAD": bad, **({"BM_WAIT_CUT": cut} if cut else {})}
        r = subprocess.run([PROGRAM, command, *words, "--stick", self.stick], env=env, capture_output=True, text=True, timeout=60)
        self.assertEqual(r.returncode, 9 if cut else status, r.stderr)
        self.assertNotIn("runtime error", r.stderr)
        return r.stderr

    def is_plain(self, before, whole=True):
        """One partition where the files always were, and not a byte of it written"""
        now = self.read()
        self.assertEqual(now[:446], before[:446])
        self.assertEqual(now[446:512], struct.pack("<B3sB3sII", 0, b"\xfe\xff\xff", 0x0c, b"\xfe\xff\xff", MUSIC[1], MUSIC[2] - MUSIC[1] + 1) + b"\0" * 48 + b"\x55\xaa")
        self.assertEqual(now[MUSIC[1] * 512:(MUSIC[2] + 1) * 512], before[MUSIC[1] * 512:(MUSIC[2] + 1) * 512])
        if whole:
            self.assertFalse(any(now[512:1040 * 512]))
            self.assertFalse(any(now[-512:]))

    def test_only_after_a_yes(self):
        before = self.make()
        self.assertIn("can get a plain table", self.run_it(status=OLD))
        self.assertEqual(self.read(), before)
        self.assertFalse(self.saved.exists())
        self.assertIn("plain table now", self.run_it("yes", status=NEW))
        self.is_plain(before)
        self.assertEqual(self.saved.read_bytes(), before[:34 * 512])
        after = self.read()
        self.assertEqual(self.run_it("yes"), "")
        self.assertEqual(self.read(), after)

    def test_then_it_gets_the_wait(self):
        before = self.make()
        self.assertIn("not on this stick", self.run_it(command="wait", status=1))
        self.run_it("yes", status=NEW)
        self.assertIn("is added", self.run_it(command="wait"))
        self.assertEqual(len(vol_id(self.picture)[0]), 100)
        self.assertEqual(self.read()[MUSIC[1] * 512:(MUSIC[2] + 1) * 512], before[MUSIC[1] * 512:(MUSIC[2] + 1) * 512])
        self.assertEqual(self.run_it(), "")

    def test_what_is_on_the_hidden_partition(self):
        below = {2: (END, NAME + folder_entry("PIONEER", 0x10, 3)), 3: (4, folder_entry(".", 0x10, 3) + folder_entry("..", 0x10) + folder_entry("SAMPLES", 0x10, 5) * 14),
                 4: (END, folder_entry("PROJECTS", 0x10, 6)), 5: (END, b""), 6: (END, b"")}
        for name, folders, status in (
                ("only its name", {2: (END, NAME)}, OLD), ("nothing", {2: (END, b"")}, OLD), ("never formatted", "none", OLD),
                ("a file that is gone", {2: (END, NAME + b"\xe5" + folder_entry("LD.TXT", 0x20, 3, 9)[1:].ljust(31))}, OLD),
                ("empty folders of the unit", below, OLD),
                ("a file", {2: (END, NAME + folder_entry("SONG    PRJ", 0x20, 3, 9))}, FINE),
                ("a file without a byte", {2: (END, folder_entry("SONG    PRJ", 0x20))}, FINE),
                ("a file far below", {**below, 6: (END, folder_entry("SONG    PRJ", 0x20, 9, 9))}, FINE),
                ("a file behind a full cluster", {2: (3, NAME * 16), 3: (END, folder_entry("SONG    PRJ", 0x20, 9, 9))}, FINE),
                ("a circle", {2: (2, NAME * 16)}, FINE), ("a folder in itself", {2: (END, folder_entry("A", 0x10, 2))}, FINE),
                ("a folder outside", {2: (END, folder_entry("A", 0x10, 0xfffff0))}, FINE), ("a chain that leads to nothing", {2: (0, NAME * 16)}, FINE)):
            with self.subTest(name):
                before = self.make(folders=folders)
                said = self.run_it("yes", status=NEW if status == OLD else FINE)
                if status == OLD:
                    self.is_plain(before)
                else:
                    self.assertIn("something on its hidden partition", said)
                    self.assertEqual(self.read(), before)
                    self.assertFalse(self.saved.exists())
                self.saved.unlink(missing_ok=True)

    def test_what_stays_as_it_is(self):
        good = guid_table((HIDDEN, MUSIC))[0]
        plain = b"\0" * 446 + struct.pack("<B3sB3sII", 0, b"\xfe\xff\xff", 0x0c, b"\xfe\xff\xff", MUSIC[1], 1000) + b"\0" * 48 + b"\x55\xaa"
        broken = lambda at: good[:at] + bytes([good[at] ^ 1]) + good[at + 1:]
        for why, how in {
                "more than one partition for files": dict(parts=(HIDDEN, MUSIC[:2] + (420000, ""), (DATA, 430000, 440000, ""))),
                "of another kind": dict(parts=(HIDDEN, (LINUX,) + MUSIC[1:])), "no partition for files": dict(parts=(HIDDEN,)),
                "larger than the stick": dict(parts=(HIDDEN, (DATA, MUSIC[1], SECTORS + 5, ""))), "another partition": dict(start=40),
                "damaged": dict(head=broken(512 + 40)), "damaged ": dict(head=broken(1024 + 200)),
                "": dict(head=plain), " ": dict(head=b"\0" * 1024), "  ": dict(head=plain + good[512:])}.items():
            with self.subTest(how=why):
                before = self.make(**how)
                said = self.run_it("yes")
                self.assertIn(why.strip(), said)
                self.assertEqual(bool(said), bool(why.strip()))
                self.assertEqual(self.read(), before)
                self.assertFalse(self.saved.exists())

    def test_one_partition_and_windows_own(self):
        for parts in ((MUSIC,), ((RESERVED, 34, 32801, "Microsoft reserved partition"), MUSIC)):
            with self.subTest(parts=len(parts)):
                before = self.make(parts=parts)
                self.assertIn("can get", self.run_it(status=OLD))
                self.run_it("yes", status=NEW)
                self.is_plain(before)

    def test_cut_at_any_moment(self):
        """Before the first sector is written it is the old stick, after that it is a plain one, and the next start does the rest."""
        before = self.make()
        self.run_it("yes", status=NEW)
        whole, seen = self.read(), set()
        for cut in ("1:0", "2:0", "2:1", "2:500", "2:1006", "3:0", "3:1", "4:0", "4:1", "4:20", "4:32", "5:0", "5:1"):
            with self.subTest(cut=cut):
                self.saved.unlink()
                self.put_back(before)
                self.run_it("yes", cut=cut)
                now = self.read()
                if now[:512] == before[:512]:
                    seen.add("old")
                    self.assertEqual(now, before)
                    self.run_it("yes", status=NEW)
                else:
                    seen.add("new")
                    self.is_plain(before, whole=False)
                    if now != whole:
                        self.assertIn("is gone now", self.run_it(status=NEW))  # without a question: it was asked before
                self.assertEqual(self.read(), whole)
        self.assertEqual(seen, {"old", "new"})

    def test_it_cannot_be_written(self):
        before = self.make()
        (self.stick / "data").write_text("a file")
        self.assertIn("could not be saved", self.run_it("yes"))
        self.assertEqual(self.read(), before)
        (self.stick / "data").unlink()
        self.assertIn("does not take it", self.run_it("yes", bad="1"))
        self.assertEqual(self.read(), before)

    def test_only_an_sp16s(self):
        before = self.make()
        self.assertEqual(self.run_it("yes", unit="djs1000"), "")
        self.assertEqual(self.read(), before)


if __name__ == "__main__":
    PROGRAM = str(Path(sys.argv.pop(1)).resolve())
    unittest.main()
