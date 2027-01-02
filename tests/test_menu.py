#!/usr/bin/env python3
"""Which program starts, and what the screen shows until it does.

    build.sh host out/bootmenu && python3 tests/test_menu.py out/bootmenu
"""
import os
import shutil
import struct
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import zlib
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from stick import Fat, package, plugin, program, put, write, zipped

NO_FAT = Fat.why_not()


def lzw(pixels, least=2):
    """The pixels of a GIF's frame, compressed."""
    clear, out, held, bits = 1 << least, bytearray(), 0, 0

    def add(code, width):
        nonlocal held, bits
        held |= code << bits
        bits += width
        while bits >= 8:
            out.append(held & 255)
            held >>= 8
            bits -= 8
    codes, width, run = {(i,): i for i in range(clear)}, least + 1, ()
    add(clear, width)
    for pixel in pixels:
        if run + (pixel,) in codes:
            run += (pixel,)
            continue
        add(codes[run], width)
        code = len(codes) + 2
        if code < 4096:
            codes[run + (pixel,)] = code
            width += code == 1 << width
        else:
            add(clear, width)
            codes, width = {(i,): i for i in range(clear)}, least + 1
        run = (pixel,)
    add(codes[run], width)
    add(clear + 1, width)
    if bits:
        out.append(held & 255)
    return bytes([least]) + b"".join(bytes([len(out[i:i + 255])]) + out[i:i + 255] for i in range(0, len(out), 255)) + b"\0"


RED, GREEN, BLUE = (255, 0, 0), (0, 255, 0), (0, 0, 255)


def bmp(colour, width=800, height=480, upside_down=False, bits=24):
    row = ((bytes(reversed(colour)) + b"\0" * (bits == 32)) * width).ljust((width * (3 + (bits == 32)) + 3) // 4 * 4, b"\0")
    return (b"BM" + struct.pack("<IHHI", 54 + len(row) * height, 0, 0, 54) +
            struct.pack("<IiiHHIIiiII", 40, width, height if upside_down else -height, 1, bits, 0, 0, 0, 0, 0, 0) + row * height)


def png(colour, width=800, height=480):
    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
    pixels = (b"\0" + bytes(colour) * width) * height
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)) + chunk(b"IDAT", zlib.compress(pixels)) + chunk(b"IEND", b"")


def gif(frames, width=200, height=200, hundredths=10):
    """frames: a colour of RED, GREEN, BLUE for a full frame, or the pixels themselves"""
    data = b"GIF89a" + struct.pack("<HHBBB", width, height, 0x81, 0, 0) + bytes((*RED, *GREEN, *BLUE, 0, 0, 0))
    for frame in frames:
        pixels = [(RED, GREEN, BLUE).index(frame)] * (width * height) if isinstance(frame, tuple) else frame
        data += b"!\xf9\4\0" + struct.pack("<H", hundredths) + b"\0\0," + struct.pack("<HHHHB", 0, 0, width, height, 0) + lzw(pixels)
    return data + b";"


class Case(unittest.TestCase):
    def setUp(self):
        self.folder = Path(tempfile.mkdtemp(prefix="launcher-menu-"))
        self.addCleanup(shutil.rmtree, self.folder)
        self.stick, self.frames = self.folder / "stick", self.folder / "frames"
        self.stick.mkdir()
        self.frames.mkdir()
        self.env = dict(os.environ, BM_SESSION=str(self.folder), BOOTMENU_FRAMES=str(self.frames))

    def pictures(self):
        return [p.read_bytes()[15:] for p in sorted(self.frames.glob("*.ppm"))]

    def middles(self):
        """The colour in the middle of each picture, as RED, GREEN, BLUE or None"""
        found = []
        for picture in self.pictures():
            r, g, b = picture[(240 * 800 + 400) * 3:][:3]
            found.append(RED if r > 200 > 60 > g + b else GREEN if g > 200 > 60 > r + b else BLUE if b > 200 > 60 > r + g else None)
        return found


class Menu(Case):
    def run_menu(self, keys="", *more, start="plugged-in", **env):
        """The exit code: 0 when something was chosen, 1 when the keys ran out and nothing starts by itself."""
        self.choice = self.folder / "choice"
        self.choice.unlink(missing_ok=True)
        done = subprocess.run([PROGRAM, "menu", "--stick", self.stick, "--choice", self.choice, "--start", start, *more],
                              capture_output=True, text=True, env=dict(self.env, BOOTMENU_KEYS=keys, **env), check=False, timeout=30)
        self.log = done.stderr
        return done.returncode

    def chosen(self):
        return dict(line.split("=", 1) for line in self.choice.read_text().replace("'", "").splitlines() if "=" in line)

    def menu(self, keys="p", *more, **env):
        self.assertEqual(self.run_menu(keys, *more, **env), 0, self.log)
        return self.chosen()

    def add(self, name, ini=None, **more):
        write(self.stick / "apps" / name.lower() / name.lower(), program(name, app_id=f"x.{name}", **more))
        if ini is not None:
            write(self.stick / "apps" / name.lower() / "app.ini", ini)

    def conf(self, text):
        write(self.stick / "bootmenu.conf", text)

    def choose(self, spec, **env):
        choice = self.folder / "choice"
        choice.unlink(missing_ok=True)
        done = subprocess.run([PROGRAM, "choose", "--stick", self.stick, "--choice", choice, spec], capture_output=True, text=True,
                              env=dict(self.env, **env), check=False, timeout=30)
        self.log = done.stderr
        return choice.read_text() if done.returncode == 0 else None

    # ---- what starts by itself ----
    def test_what_starts_by_itself_and_when(self):
        self.conf("timeout=1\npower_on_timeout=0\n")
        self.add("Tuner")
        begun = time.time()
        self.assertEqual(self.menu("")["BM_ID"], "tuner")  # the only one
        self.assertGreater(time.time() - begun, 0.9)
        self.assertEqual(self.run_menu(start="power-on"), 1)
        self.assertEqual(self.run_menu(start="again"), 1)  # never a second time in a session
        self.assertEqual(self.run_menu("d"), 1)  # somebody is there
        self.conf("timeout=0\npower_on_timeout=1\n")
        self.assertEqual(self.run_menu(), 1)
        self.assertEqual(self.menu("", start="power-on")["BM_ID"], "tuner")
        self.conf("timeout=1\n")  # for both
        self.assertEqual(self.menu("", start="power-on")["BM_ID"], "tuner")
        self.add("Another")
        self.assertEqual(self.run_menu(), 1)  # a choice that nobody has made yet
        self.assertEqual(self.menu("dp")["BM_ID"], "tuner")
        self.assertEqual(self.menu("")["BM_ID"], "tuner")
        self.conf("timeout=1\ndefault=another\n")
        self.assertEqual(self.menu("")["BM_ID"], "another")
        self.conf("timeout=1\ndefault=none\n")
        self.assertEqual(self.run_menu(), 1)
        self.conf("timeout=1\ndefault=gone\n")
        self.assertEqual(self.run_menu(), 1)

    def test_nothing_starts_while_there_is_something_to_say(self):
        self.conf("timeout=1\n")
        self.assertEqual(self.run_menu(), 1)  # an empty stick
        self.add("Tuner")
        write(self.stick / "updates/broken.zip", "x")
        self.assertEqual(self.run_menu(), 1)
        self.assertEqual(self.menu("dp")["BM_KIND"], "official")

    def test_the_comments_that_the_other_menus_write(self):
        self.add("Alpha")
        self.add("Beta")
        self.conf("\ufeffdefault=beta\t# last | none | official\r\ntimeout=1   # seconds\r\n# show_official=0\r\n")
        self.assertEqual(self.menu("")["BM_ID"], "beta")

    def test_what_ran_last(self):
        self.add("Alpha")
        self.add("Beta")
        self.assertEqual(self.menu("dp")["BM_ID"], "beta")
        self.assertEqual(self.menu("p")["BM_ID"], "beta")
        self.assertEqual((self.stick / "data/bootmenu/last").read_text(), "beta@stick\n")
        (self.stick / "data/bootmenu/last").unlink()
        write(self.stick / "bootmenu.last", "beta@stick\n")  # EMBER16's menu
        self.assertEqual(self.menu("p")["BM_ID"], "beta")
        self.assertFalse((self.stick / "bootmenu.last").exists())
        write(self.stick / "bootmenu.last", "alpha@embedded\n")  # it was used after this one
        self.assertEqual(self.menu("p")["BM_ID"], "alpha")
        self.assertEqual((self.stick / "data/bootmenu/last").read_text(), "alpha@stick\n")
        write(self.stick / "bootmenu.last", "official@official\n")
        self.assertEqual(self.menu("p")["BM_KIND"], "official")
        write(self.stick / "bootmenu.last", "gone@stick\n")  # that says nothing here
        self.assertEqual(self.menu("dup")["BM_KIND"], "official")
        write(self.stick / "data/bootmenu/last", "beta@stick\n")
        (self.stick / "apps/alpha/alpha").unlink()
        (self.stick / "data/bootmenu/last").unlink()
        self.menu("p")
        self.assertFalse((self.stick / "data/bootmenu/last").exists())  # it would decide nothing
        write(self.stick / "bootmenu.last", "official@official\n")  # nor does this one after the next choice
        self.assertEqual(self.menu("p")["BM_KIND"], "official")
        self.assertFalse((self.stick / "bootmenu.last").exists())
        self.assertEqual(self.menu("p")["BM_ID"], "beta")

    # ---- the controls ----
    def test_back_twice_starts_the_units_own_software_and_once_does_not(self):
        self.add("Alpha")
        self.add("Beta")
        self.assertEqual(self.menu("bb")["BM_KIND"], "official")
        self.assertEqual(self.menu("bup")["BM_ID"], "beta")  # up from what ran last

    def test_home_finds_a_program_that_came_later(self):
        self.add("Beta")
        self.add("Gamma")
        self.assertEqual(self.menu("dp")["BM_ID"], "gamma")
        self.add("Alpha")
        self.assertEqual(self.menu("huuup")["BM_ID"], "alpha")

    def test_an_empty_stick_offers_the_units_own_software(self):
        self.assertEqual(self.menu("p")["BM_KIND"], "official")

    def test_many_programs_and_long_names(self):
        for i in range(20):
            self.add(f"Program{i:02}", version="1.2.3.4567890123456")
        write(self.stick / "apps/program03/app.ini", "name=" + "Very long name " * 8 + "\ndescription=" + "words " * 40)
        self.assertEqual(self.menu("d" * 30 + "u" * 5 + "p")["BM_ID"], "program17")  # Settings, the unit's own, the long name, 19, 18

    def test_power(self):
        self.add("Tuner")
        for keys in ("o", "do", "ddpo", "ddppdo"):  # in the menu, in its settings, in the middle of a change
            self.assertEqual(self.run_menu(keys), 76)
            self.assertFalse(self.choice.exists())
        self.assertIn("default=none", (self.stick / "bootmenu.conf").read_text())  # what was changed is kept

    def test_power_goes_off_during_an_update(self):
        self.add("Tuner", version="1")
        new = package({"app/tuner": program("Tuner", version="2"), "app/more": os.urandom(400_000)}, id_="tuner", name="Tuner", version="2")
        for looks in range(12):
            put(self.stick, {"updates/tuner.zip": zipped(new)})
            self.assertEqual(self.run_menu(" " * looks + "o"), 76)
            self.assertIn(self.menu("p")["BM_ID"], "tuner")  # and the next start goes on with it
            self.assertEqual((self.stick / "apps/tuner/tuner").read_bytes(), new["app/tuner"])
            self.assertFalse((self.stick / "updates/tuner.zip").exists())
            self.add("Tuner", version="1")

    # ---- the settings ----
    def test_the_settings_page(self):
        conf = self.stick / "bootmenu.conf"
        self.add("Alpha")
        self.add("Beta")
        page = "dddp"  # Alpha, Beta, the unit's own software, Settings
        self.assertEqual(self.run_menu(page + "ddb", start="again"), 1)
        self.assertFalse(conf.exists())  # nothing changed
        self.assertEqual(self.run_menu(page + "pdddp" + "dpdp" + "dpuup" + "dp", start="again"), 1)
        self.assertEqual(conf.read_text(), "default=beta\ntimeout=3\npower_on_timeout=10\n")
        self.assertIn("bootmenu.conf: saved", self.log)
        self.assertEqual(self.menu("", start="plugged-in")["BM_ID"], "beta")  # after three seconds
        write(conf, "# mine\r\ntimeout = 8   # seconds\r\nssh=1\r\ndefault=last\t# or none\r\nshow_official=0")
        self.assertEqual(self.run_menu("ddpdpdpb", start="again"), 1)  # no row for the unit's own software now
        self.assertEqual(conf.read_bytes(), b"# mine\r\ntimeout = 8   # seconds\r\nssh=1\r\ndefault=last\t# or none\r\n"
                                            b"show_official=0\r\npower_on_timeout=10\r\n")
        self.assertEqual(sorted(p.name for p in self.stick.iterdir()), ["apps", "bootmenu.conf", "data", "updates"])

    def test_settings_that_lost_their_power(self):
        self.add("Alpha")
        self.add("Beta")
        write(self.stick / "bootmenu.conf.new", "default=beta\ntimeout=1\n")
        self.assertEqual(self.menu("")["BM_ID"], "beta")
        self.assertTrue((self.stick / "bootmenu.conf").exists())
        write(self.stick / "bootmenu.conf", "")  # it had its name on the drive and nothing in it
        write(self.stick / "bootmenu.conf.new", "default=beta\ntimeout=1\n")
        self.assertEqual(self.menu("")["BM_ID"], "beta")
        self.assertEqual((self.stick / "bootmenu.conf").read_text(), "default=beta\ntimeout=1\n")

    @unittest.skipIf(NO_FAT, NO_FAT)
    def test_settings_after_half_a_rename(self):
        """The new file has its name already, and the old name is still there. Both are one place on the drive then."""
        fat = Fat(self.folder / "image", self.stick).format().mount()
        try:
            self.add("Alpha")
            self.add("Beta")
            for name, content in (("bootmenu.conf", "ssh=1\n"), ("bootmenu.conf.new", "ssh=0\n")):
                write(self.stick / name, content)
            fat.unmount()
            fat.half_rename("BOOTME~1NEW", "BOOTME~1CON")
            fat.mount()
            self.assertEqual((self.stick / "bootmenu.conf.new").read_text(), "ssh=1\n")
            self.assertEqual(self.run_menu("dddp" + "pdddp" + "dpdp" + "dpuup" + "dp", start="again"), 1)
            self.assertIn("bootmenu.conf: saved", self.log)
        finally:
            fat.unmount()
        self.assertEqual(fat.faults(), [])
        fat.mount()
        try:
            self.assertEqual((self.stick / "bootmenu.conf").read_text(), "ssh=1\ndefault=beta\ntimeout=3\npower_on_timeout=10\n")
            self.assertFalse((self.stick / "bootmenu.conf.new").exists())
        finally:
            fat.unmount()

    # ---- a stick with two partitions ----
    def says_in_orange_at(self, number):
        """Whether the line under the programs has the colour of what asks for something"""
        line = self.pictures()[number][432 * 800 * 3:462 * 800 * 3]
        return any(r > 220 and 160 < g < 200 and 70 < b < 110 for r, g, b in zip(line[::3], line[1::3], line[2::3]))

    @unittest.skipIf(NO_FAT, NO_FAT)
    def test_a_stick_with_two_partitions(self):
        """The unit mounts both in the same folder and sees the last one. A Mac makes such a stick, with a hidden EFI on it."""
        said = "two partitions of the stick in one folder"
        efi = Fat(self.folder / "efi", self.stick).format().mount()
        user = None
        try:
            self.conf("timeout=1\n")
            self.assertEqual(self.run_menu(), 1)  # one partition, and nothing on it
            self.assertNotIn(said, self.log)
            (self.stick / "bootmenu.conf").unlink()
            user = Fat(self.folder / "user", self.stick).format().mount()
            self.conf("timeout=1\n")
            self.assertEqual(self.run_menu(), 1)  # the wrong one is seen, or there is no program: that waits
            self.assertIn(said, self.log)
            self.add("Alpha")
            for frame in self.frames.iterdir():
                frame.unlink()
            began = time.time()
            self.assertEqual(self.menu("")["BM_ID"], "alpha")  # a warning does not keep a program from starting by itself
            self.assertLess(time.time() - began, 10)
            self.assertIn(said, self.log)
            self.assertTrue(any(self.says_in_orange_at(i) for i in range(len(self.pictures()))))
        finally:
            for _ in range(1 + bool(user)):
                efi.unmount()
        user.mount()
        try:
            for frame in self.frames.iterdir():
                frame.unlink()
            self.assertEqual(self.menu("")["BM_ID"], "alpha")
            self.assertNotIn(said, self.log)
            self.assertFalse(any(self.says_in_orange_at(i) for i in range(len(self.pictures()))))
        finally:
            user.unmount()

    # ---- what lets a stick stay in at power-on ----
    def test_the_wait_comes_with_the_first_menu(self):
        """test_wait.py has the rest. Here: the menu adds it unasked and says nothing, or warns when the stick cannot have it."""
        drive = self.folder / "drive.img"
        more = {"BM_DISK": str(drive), "BM_START": "2048"}
        self.conf("timeout=1\n")
        self.add("Alpha")
        for kind, said, orange in ((0x0c, "is added to this stick", False), (0x0c, "is on this stick", False), (0xee, "is not on this stick", True)):
            if said != "is on this stick":
                with open(drive, "wb") as f:
                    f.truncate(100 << 20)
                    f.write(b"\0" * 446 + struct.pack("<B3sB3sII", 0, b"", kind, b"", 2048, 200000) + b"\0" * 48 + b"\x55\xaa")
            for frame in self.frames.iterdir():
                frame.unlink()
            self.assertEqual(self.menu("", **more)["BM_ID"], "alpha")  # and a program starts by itself as always
            self.assertIn(said, self.log)
            self.assertEqual(any(self.says_in_orange_at(i) for i in range(len(self.pictures()))), orange)
            self.assertEqual(drive.read_bytes()[3:11], b"\0" * 8 if orange else b"SP16WAIT")
        self.assertEqual(self.menu("", **more, BM_UNIT="djs1000")["BM_ID"], "alpha")
        self.assertNotIn("the wait", self.log)

    # ---- a theme: the menu's look from the stick ----
    def theme(self, ini=None, **pictures):
        shutil.rmtree(self.stick / "data/bootmenu/theme", ignore_errors=True)
        (self.stick / "data/bootmenu/theme").mkdir(parents=True)
        for name, content in pictures.items():
            write(self.stick / f"data/bootmenu/theme/{name}.{'bmp' if content[:2] == b'BM' else 'png'}", content)
        if ini is not None:
            write(self.stick / "data/bootmenu/theme/theme.ini", ini)

    def last_picture(self, keys="", *more, **env):
        """What the menu shows after these keys, in a menu that waits"""
        for frame in self.frames.iterdir():
            frame.unlink()
        self.assertEqual(self.run_menu(keys, *more, start="again", **env), 1, self.log)
        return self.pictures()[-1]

    @staticmethod
    def at(picture, x, y):
        return tuple(picture[(y * 800 + x) * 3:][:3])

    NOTHING = "title=\nhelp=\nicons=0\nrow=none\nselected=none\ntext=none\ndim=none\nselected_text=none\nselected_dim=none\n"

    def test_a_theme_can_draw_the_whole_menu(self):
        """One picture for each choice, and no letter of the launcher's on it"""
        self.add("Alpha")
        self.add("Beta")
        self.theme(self.NOTHING, alpha=png(RED), beta=bmp(BLUE), official=png(GREEN), settings=png(RED))
        for keys, colour in (("", RED), ("d", BLUE), ("dd", GREEN), ("ddd", RED), ("ddduuu", RED)):
            self.assertEqual(self.last_picture(keys), bytes(colour) * (800 * 480), keys)
        self.theme(self.NOTHING, beta=bmp(BLUE), settings=png(GREEN))  # none for the others: the usual colour, and row
        for keys, colour in (("d", BLUE), ("ddd", GREEN)):
            self.assertEqual(self.last_picture(keys), bytes(colour) * (800 * 480), keys)
        for keys, y in (("", 90), ("dd", 218)):  # or nobody could see what is chosen
            shown = self.last_picture(keys)
            self.assertGreater(min(self.at(shown, 600, y)), 220)
            self.assertEqual([self.at(shown, 600, other) for other in (90, 154, 218, 282, 10) if other != y], [(16, 16, 16)] * 4)
        self.assertEqual(self.menu("dp")["BM_ID"], "beta")

    def test_a_theme_can_move_the_list(self):
        self.add("Alpha")
        self.add("Beta")
        self.theme("list=400, 100, 300, 240\nrows=3\ngap=10\nrow=#00ff00\nselected=#0000ff\nbackground=#ff0000\n")
        shown = self.last_picture("d")
        self.assertEqual([self.at(shown, 690, y) for y in (90, 104, 166, 175, 184, 246, 255, 264, 326, 335, 345)],
                         [RED, GREEN, GREEN, RED, BLUE, BLUE, RED, GREEN, GREEN, RED, RED])
        self.assertEqual((self.at(shown, 395, 130), self.at(shown, 705, 130)), (RED, RED))
        self.assertEqual(self.menu("t500240r500240")["BM_ID"], "beta")
        self.assertEqual(self.menu("t500120r500120")["BM_ID"], "alpha")
        self.assertEqual(self.run_menu("t100120r100120"), 1)  # where the rows usually are
        self.assertEqual(self.run_menu("t500350r500350"), 1)  # below the last one
        self.assertEqual(self.menu("dddduuup")["BM_ID"], "alpha")  # past the three that fit, and back
        self.theme("row=#00ff0080\n", menu=png(BLUE))  # one that lets the picture through
        r, g, b = self.at(self.last_picture(), 600, 160)
        self.assertTrue(r < 8 and 120 < g < 136 and 120 < b < 136, (r, g, b))

    def test_a_theme_cannot_hide_what_the_menu_has_to_tell(self):
        for i in range(9):
            self.add(f"Alpha{i}")
        amber = "#f0b35a"  # what the letters have
        for theme, pictures in ((self.NOTHING, {"menu": png(GREEN)}), (f"background={amber}", {}),
                                (f"list=0,0,800,480\nrows=2\ngap=0\nrow={amber}\nselected={amber}", {})):
            self.theme(theme + "\nbottom=300\n", **pictures)
            for more in (("--message", "Alpha stopped right away"), ()):
                shown = self.last_picture("" if more else "b", *more)  # and what BACK asks
                strip = [self.at(shown, x, y) for x in range(30, 400) for y in range(284, 306)]
                self.assertTrue(any(r > 220 and 160 < g < 200 and 70 < b < 110 for r, g, b in strip), theme)
                self.assertGreater(sum(max(p) < 60 for p in strip), len(strip) / 2, theme)  # on a strip of its own
        self.theme("list=24,74,752,372\nbottom=460\nhelp=\n")  # "more below" has no room there
        shown = self.last_picture()
        self.assertEqual({self.at(shown, x, y) for x in range(200, 700) for y in range(445, 465)}, {(16, 16, 16)})

    def test_a_theme_that_is_damaged_is_left_out(self):
        self.add("Alpha")
        self.add("Beta")
        usual = self.last_picture("d")
        big = png(RED)
        for name, ini, pictures, said in (
                ("empty", "", {}, "has a theme"), ("no ini", None, {}, "has a theme"),
                ("cut", None, {"menu": big[:300], "beta": bmp(RED)[:999]}, "menu.png is not shown"),
                ("too large", None, {"menu": png(RED, 801, 480)}, "is not shown"),
                ("so large that it would fill the memory", None, {"beta": big[:16] + struct.pack(">II", 60000, 60000) + big[24:]}, "is not shown"),
                ("a second size, for the same", None, {"beta": big[:33] + png(RED, 1000, 600)[8:]}, "is not shown"),
                ("nothing in it", None, {"beta": b""}, "is not shown"),
                ("colours", "row=red\nselected=#12345\ntext=#1234567\ndim=\nbackground=#gggggg\n", {}, "row=red is not understood"),
                ("off the screen", "list=100,100,701,300\n", {}, "do not fit"), ("too low", "list=0,300,800,181\n", {}, "do not fit"),
                ("no rows", "rows=0\n", {}, "do not fit"), ("too many", "rows=20\n", {}, "do not fit"), ("no room", "gap=40\n", {}, "do not fit"),
                ("too narrow", "list=0,74,100,348\n", {}, "do not fit"), ("no numbers", "list=1,2,3\nrows=-1\ngap=x\ntitle_at=5\n", {}, "is not understood"),
                ("bottom", "bottom=475\n", {}, "bottom=475 is not from"), ("title", "title_at=0,700\n", {}, "title_at is not on the screen"),
                ("countdown", "countdown_at=800,46\n", {}, "countdown_at is not on the screen"), ("a long line", "title=" + "x" * 300, {}, "too long")):
            with self.subTest(name):
                self.theme(ini, **pictures)
                self.assertTrue(self.last_picture("d") == usual)
                self.assertIn(said, self.log)
        write(self.stick / "data/bootmenu/theme/beta.png/file", "a folder")
        self.assertTrue(self.last_picture("d") == usual)
        self.theme(self.NOTHING, menu=big[:300])
        write(self.stick / "data/bootmenu/theme/menu.bmp", bmp(BLUE))  # that one is good
        self.assertEqual(self.at(self.last_picture(), 10, 10), BLUE)
        shutil.rmtree(self.stick / "data/bootmenu/theme")
        write(self.stick / "data/bootmenu/theme", "a file")
        self.assertTrue(self.last_picture("d") == usual)
        self.assertNotIn("theme", self.log)

    def test_the_pictures_of_a_theme_after_an_update(self):
        """It can move the places of the list, and a picture stays with its program."""
        self.add("Beta")
        self.theme(self.NOTHING, menu=png(RED), beta=png(BLUE))
        put(self.stick, {"updates/alpha.zip": zipped(package({"app/alpha": program("Alpha")}, id_="alpha", name="Alpha", version="2"))})
        self.assertEqual(self.at(self.last_picture(), 790, 10), RED)
        self.assertEqual(self.at(self.pictures()[0], 790, 10), BLUE)
        self.assertEqual(self.at(self.last_picture("d"), 790, 10), BLUE)

    def test_a_stick_that_stalls_while_a_picture_is_read(self):
        """The menu goes on without it: it has to see POWER. The runner is told that the program may not end."""
        mark = self.folder / "power.on"
        self.add("Alpha")
        self.add("Beta")
        self.theme(self.NOTHING, alpha=png(RED), beta=bmp(BLUE))
        begun = time.time()
        self.assertEqual(self.run_menu("dxxxo", "--power-mark", mark, start="again", BOOTMENU_STALLS="beta=20"), 76, self.log)
        self.assertLess(time.time() - begun, 10)
        self.assertTrue(Path(f"{mark}.hung").exists())
        self.assertGreater(min(self.at(self.pictures()[-1], 600, 154)), 220)  # and what is chosen can be seen meanwhile
        Path(f"{mark}.hung").unlink()
        self.assertEqual(self.run_menu("dxxxo", "--power-mark", mark, start="again"), 76, self.log)
        self.assertFalse(Path(f"{mark}.hung").exists())
        # a program that is started then: POWER still counts, and it starts when the stick answers
        self.assertEqual(self.run_menu("dpxxxo", "--power-mark", mark, BOOTMENU_STALLS="beta=20"), 76, self.log)
        Path(f"{mark}.hung").unlink()
        self.assertEqual(self.menu("pw", BOOTMENU_STALLS="beta=2")["BM_ID"], "beta")  # the last one that was chosen
        # HOME looks at the updates again, and POWER goes off in one
        write(self.stick / "updates/kerf.zip", zipped(package({"Kerf.clap": plugin()}, "plugin", "kerf", "Kerf", "1"))[:-60])
        self.assertEqual(self.run_menu("dho", "--power-mark", mark, start="again", BOOTMENU_STALLS="beta=20"), 76, self.log)
        self.assertTrue(Path(f"{mark}.hung").exists())

    def test_a_picture_that_comes_late(self):
        self.add("Alpha")
        self.add("Beta")
        self.theme(self.NOTHING, alpha=png(RED), beta=bmp(BLUE), official=png(GREEN))
        for keys, colour in (("d", BLUE), ("dd", GREEN), ("du", RED)):  # the one that is wanted by then
            self.assertEqual(self.last_picture(keys, BOOTMENU_STALLS="beta=2"), bytes(colour) * (800 * 480), keys)

    def test_a_theme_that_goes_while_its_picture_is_read(self):
        self.add("Alpha")
        self.add("Beta")
        self.theme(self.NOTHING, beta=bmp(BLUE))
        gone = threading.Timer(0.8, shutil.rmtree, [self.stick / "data/bootmenu/theme"])
        gone.start()
        self.last_picture("d" + "x" * 60 + "h", BOOTMENU_STALLS="beta=3")
        gone.join()
        self.assertLess(len(self.pictures()), 20)  # and it is not drawn again and again
        self.assertNotEqual(self.at(self.pictures()[-1], 790, 10), BLUE)

    def test_the_example_of_a_theme(self):
        example = Path(__file__).resolve().parent.parent / "examples/theme"
        self.add("Alpha", "description=What it does\n")
        self.add("Beta")
        usual = self.last_picture("d")
        shutil.copytree(example, self.stick / "data/bootmenu/theme")
        self.assertTrue(self.last_picture("d") != usual)
        self.assertNotRegex(self.log, "not understood|do not fit|not shown|too long")

    def test_a_menu_of_ones_own_on_a_djs1000(self):
        """The unit's own software after a while, a sampler that stays on the stick, and a mod: with nothing of them in RAM"""
        djs = {"BM_UNIT": "djs1000", "BM_STOCK_SIZE": "12225388"}
        self.add("Sampler", "units=djs1000\nrun_from=stick\npreload=help.so\n")
        write(self.stick / "apps/sampler/splash.png", png(BLUE))
        write(self.stick / "apps/sampler/help.so", plugin())
        write(self.stick / "apps/control/app.ini", "name=Controller\nexe=official\npreload=mod.so\nneeds_official=1.22\n")
        write(self.stick / "apps/control/mod.so", plugin())
        self.conf("default=official\ntimeout=1\nshow_settings=0\n")
        self.theme(self.NOTHING, sampler=png(RED), control=png(GREEN), official=png(BLUE))
        began = time.time()
        self.assertEqual(self.menu("", **djs)["BM_KIND"], "official")
        self.assertGreater(time.time() - began, 0.9)
        self.assertEqual({p for p in self.pictures()}, {bytes(BLUE) * (800 * 480)})  # nothing else before it
        got = self.menu("up", **djs)
        self.assertEqual((got["BM_ID"], got["BM_RUN_FROM"], got["BM_SPLASH"]), ("sampler", "stick", "splash.png"))
        got = self.menu("uup", **djs)
        self.assertEqual((got["BM_ID"], got["BM_OFFICIAL_EXE"], got["BM_DATA"]), ("control", "1", "none"))
        self.assertEqual(self.menu("dddp", **djs)["BM_KIND"], "official")  # the last row: there are no settings below it
        self.assertEqual(sorted(p.name for p in self.folder.iterdir()), ["choice", "frames", "stick"])

    def test_the_settings_are_there_when_nothing_else_is(self):
        self.conf("show_settings=0\nshow_official=0\n")
        self.assertGreater(min(self.at(self.last_picture(), 700, 90)), 220)  # the row is drawn, and chosen
        self.assertEqual(self.run_menu("pdpdpb", start="again"), 1)
        self.assertIn("bootmenu.conf: saved", self.log)  # the page opened

    # ---- a stick of the freesp16 boot menu ----
    def test_a_program_file_with_its_ini_beside_it(self):
        for name in ("tuner.elf", "apps/Drums.bin", "secret", "plain.elf", "firmware.bin", "official.bin"):
            write(self.stick / name, program(name.split(".")[0]))
        write(self.stick / "official.ini", "name=Not that")
        write(self.stick / "tuner.ini", "name=My tuner\r\nargs=--fast\r\nrun_from=stick\r\ndata=tuner-data\r\nprefix=TUNE_\r\naccent=#ffffff\r\n")
        write(self.stick / "apps/Drums.ini", "description=Loud")
        write(self.stick / "secret.ini", "hidden=1")
        for unit in ("sp16", "djs1000"):  # an .ini without units= does not change what a file is offered on
            text = self.choose("tuner", BM_UNIT=unit)
            for line in ("BM_NAME='My tuner'", "BM_ARGS='--fast'", "BM_RUN_FROM='stick'", "BM_DATA='tuner-data'", "BM_PREFIX='TUNE_'"):
                self.assertIn(line + "\n", text)
        self.assertIn("BM_ID='Drums'", self.choose("drums"))
        self.assertIn("BM_ID='secret'", self.choose("secret"))
        for data, folder in (("drums", "Drums-data"), ("plain.elf", "data")):  # its own, as there, and as it always was
            self.assertIn(f"BM_DATA='{folder}'", self.choose(data))
        self.assertIsNone(self.choose("plain"))
        self.assertIsNone(self.choose("firmware"))  # a .bin is only a program when its .ini says so
        self.assertIsNone(self.choose("firmware.bin"))
        self.assertIn("BM_KIND='official'", self.choose("official"))
        write(self.stick / "data/Drums/kit", "saved with launcher 4")
        self.assertIn("BM_DATA='data'", self.choose("drums"))
        write(self.stick / "Drums-data/kit", "saved with the freesp16 boot menu")
        self.assertIn("BM_DATA='Drums-data'", self.choose("drums"))
        (self.stick / "plain.elf").unlink()
        self.assertEqual(self.menu("dp", start="again")["BM_ID"], "tuner")  # Drums, My tuner, the unit's own, Settings
        self.conf("scan_root=0\n")
        self.assertIsNone(self.choose("tuner"))
        self.assertIsNotNone(self.choose("drums"))

    def test_the_former_name_of_the_units_own_software(self):
        self.add("Alpha")
        for name in ("stock", "stock@official", "official@official"):
            self.conf(f"timeout=1\ndefault={name}\n")
            self.assertEqual(self.menu("")["BM_KIND"], "official", name)

    # ---- app.ini, as the boot contract has it ----
    def test_what_app_ini_says(self):
        self.add("Alpha", "\ufeff# mine\r\n name = A name \r\nVERSION=9\r\nargs=--fast -x\r\nenv=A=1\r\nenv=B=2\r\nwhat=ever\r\n"
                          "conf=other.conf\r\nprefix=al-pha_\r\nrun_from=stick\r\nicon=../up.png\r\n")
        got = self.menu()
        self.assertEqual({k: got[k] for k in ("BM_NAME", "BM_ARGS", "BM_CONF", "BM_PREFIX", "BM_RUN_FROM", "BM_ICON")},
                         {"BM_NAME": "A name", "BM_ARGS": "--fast -x", "BM_CONF": "other.conf", "BM_PREFIX": "AL_PHA_",
                          "BM_RUN_FROM": "stick", "BM_ICON": ""})
        self.assertIn("BM_ENV='A=1\nB=2'\n", self.choice.read_text())
        self.add("Alpha", "args=" + "x" * 255)
        self.assertEqual(len(self.menu()["BM_ARGS"]), 255)
        self.add("Alpha", "args=" + "x" * 256)  # never cut: such a program is not shown
        self.assertEqual(self.menu()["BM_KIND"], "official")
        self.assertIn("too long", self.log)

    def test_the_names_of_the_folders(self):
        for name in ("last", "official", "a.b", "x" * 33, "sp ace", ".hidden"):
            write(self.stick / "apps" / name / name, program())
        self.assertEqual(self.menu()["BM_KIND"], "official")
        shutil.rmtree(self.stick / "apps")
        write(self.stick / "apps/MyApp/MyApp", program())
        write(self.stick / "apps/MyApp/app.ini", "exe=MyApp\n")
        got = self.menu()
        self.assertEqual((got["BM_ID"], got["BM_DATA"]), ("myapp", "data/myapp"))

    def test_a_hidden_program_is_only_started_by_name(self):
        self.add("Alpha", "hidden=1\n")
        self.add("Beta")
        self.assertEqual(self.menu("up")["BM_ID"], "beta")
        self.assertIn("BM_ID='alpha'", self.choose("alpha"))
        self.assertIsNone(self.choose("gamma"))

    def test_a_program_that_is_a_script(self):
        write(self.stick / "apps/tool/run.sh", "#!/bin/sh\n")
        write(self.stick / "apps/tool/app.ini", "exe=run.sh\n")
        got = self.menu()
        self.assertEqual((got["BM_ID"], got["BM_RUN_FROM"]), ("tool", "stick"))

    def test_what_merely_lies_on_the_stick_is_no_program(self):
        for name in ("backup.sh", "apps/notes.sh", "apps/kick.wav", "apps/Echo.clap", "apps/readme"):
            write(self.stick / name, "#!/bin/sh\n" if name.endswith(".sh") else "something else")
        self.assertEqual(self.menu("p")["BM_KIND"], "official")
        write(self.stick / "apps/solo", program("Solo"))
        self.assertEqual(self.menu("up")["BM_ID"], "solo")

    def test_a_finger_that_slips(self):
        """On the unit a tap can end 20 to 30 pixels from where it began. It counts for what the finger came down on."""
        self.add("Alpha")
        self.add("Beta")
        self.assertEqual(self.menu("t400126r400126")["BM_ID"], "alpha")
        self.assertEqual(self.menu("t400126r400150")["BM_ID"], "alpha")  # over the edge at 132
        self.assertEqual(self.menu("t400140r400120")["BM_ID"], "beta")
        self.assertEqual(self.menu("t100100r600100")["BM_ID"], "alpha")  # far, but still on it
        self.assertEqual(self.run_menu("t400126r400180"), 1)
        self.assertEqual(self.run_menu("t400060r400080"), 1)  # it came down on nothing
        # The third row is the unit's own software, the fourth the settings: an arrow, and Done
        self.assertEqual(self.run_menu("t400270r400270" "t750220r750240" "t750220r750260" "t400330r400330"), 1)
        self.assertEqual((self.stick / "bootmenu.conf").read_text().split()[-2:], ["timeout=8", "power_on_timeout=10"])  # one step

    def test_settings_go_where_the_program_expects_them(self):
        self.add("Alpha", "")
        self.assertEqual(self.menu()["BM_DATA"], "data/alpha")
        write(self.stick / "alpha-data/alpha.log", "EMBER16 always keeps its log there")
        self.assertEqual(self.menu()["BM_DATA"], "data/alpha")
        write(self.stick / "alpha-data/settings", "of an earlier layout")
        self.assertEqual(self.menu()["BM_DATA"], "alpha-data")
        (self.stick / "data/alpha").mkdir(parents=True)
        self.assertEqual(self.menu()["BM_DATA"], "alpha-data")
        for value, used in (("other/place", "other/place"), ("../up", "alpha-data"), ("none", "none"), ("/root", "alpha-data")):
            write(self.stick / "apps/alpha/app.ini", f"data={value}\n")
            self.assertEqual(self.menu()["BM_DATA"], used, value)

    def test_two_builds_of_a_program_share_their_settings(self):
        self.add("Alpha", "data=alpha-data\n")
        self.add("Alpha612", "data=data/alpha\n")
        folders = lambda: [self.menu(keys)["BM_DATA"] for keys in ("uup", "uudp")]
        self.assertEqual(folders(), ["alpha-data", "data/alpha"])  # a new stick: as each of them says
        (self.stick / "data/alpha").mkdir(parents=True)
        self.assertEqual(folders(), ["data/alpha"] * 2)
        write(self.stick / "alpha-data/settings", "of an earlier layout")
        self.assertEqual(folders(), ["alpha-data"] * 2)

    def test_what_a_program_says_about_itself_cannot_run_as_a_command(self):
        self.add("Evil", "name=a'; touch /tmp/launcher-was-here; '\nargs=$(touch /tmp/launcher-was-here)\n")
        self.menu()
        shown = subprocess.run(["sh", "-c", f'. "{self.choice}"; printf "%s|%s" "$BM_NAME" "$BM_ARGS"'], capture_output=True, text=True,
                               check=True).stdout
        self.assertEqual(shown, "a'; touch /tmp/launcher-was-here; '|$(touch /tmp/launcher-was-here)")
        self.assertFalse(Path("/tmp/launcher-was-here").exists())

    # ---- the SP-16 and the DJS-1000 ----
    def test_a_program_starts_only_on_the_units_it_is_for(self):
        self.add("Alpha")  # no app.ini: it looks for itself, as the freesp16 boot menu has it
        self.add("Beta", "units=djs1000\n")
        self.add("Gamma", "name=Gamma\n")  # from before there was a choice
        self.add("Delta", "units=sp16, djs1000\n")
        self.add("Kappa", "units=another\n")
        self.add("Omega", "units=SP16,DJS1000\n")
        for unit, wanted in (("sp16", ["alpha", "delta", "gamma", "kappa", "omega"]), ("djs1000", ["alpha", "beta", "delta", "omega"])):
            names = ("alpha", "beta", "omega", "gamma", "kappa", "delta")
            self.assertEqual(sorted(n for n in names if self.choose(n, BM_UNIT=unit)), wanted, unit)
        self.assertIsNone(self.choose("beta"))
        self.assertIn("Beta is for the DJS-1000.", self.log)
        self.assertIsNone(self.choose("gamma", BM_UNIT="djs1000"))
        self.assertIn("Gamma is for the SP-16.", self.log)
        self.assertEqual(self.menu("upup")["BM_ID"], "alpha")  # from Delta, the last choice: Beta is listed, and the menu stays

    def test_a_program_for_the_other_unit_never_starts_by_itself(self):
        self.conf("timeout=1\n")
        self.add("Beta", "units=djs1000\n")
        self.assertEqual(self.run_menu(), 1)
        self.assertEqual(self.menu("", BM_UNIT="djs1000")["BM_ID"], "beta")

    def test_a_mod_of_the_units_own_software(self):
        write(self.stick / "apps/mod/mod.so", plugin())
        ini = "exe=official\npreload=mod.so\nofficial_md5=0123456789ABCDEF0123456789abcdef\nneeds_official="
        write(self.stick / "apps/mod/app.ini", ini + "1.22\n")
        djs = {"BM_UNIT": "djs1000", "BM_STOCK_SIZE": "12225388"}
        self.assertIsNone(self.choose("mod", BM_STOCK_SIZE="12000396"))
        self.assertIn("is for the DJS-1000", self.log)  # it says so with the release
        self.assertIsNone(self.choose("mod", **dict(djs, BM_STOCK_SIZE="12225389")))
        self.assertIn("needs version 1.22 of the unit's own software", self.log)
        choice = self.choose("mod", **djs)
        self.assertIn("BM_OFFICIAL_MD5='0123456789abcdef0123456789abcdef'", choice)
        self.assertIn("/root/pdj/EP113_Main_R", choice)
        write(self.stick / "apps/mod/app.ini", ini + "1.60\n")
        self.assertIn("/root/pdj/EP085_Main_R", self.choose("mod", BM_STOCK_SIZE="12000396"))
        self.assertIsNone(self.choose("mod", BM_STOCK_SIZE="11993612"))
        self.assertIsNone(self.choose("mod", **djs))
        write(self.stick / "apps/mod/app.ini", ini + "9.99\n")  # one that nobody has seen yet
        self.assertIsNone(self.choose("mod", BM_STOCK_SIZE="12000396"))
        self.add("Alpha", "units=sp16, djs1000\nneeds_official=1.22\nofficial_md5=0\n")  # means nothing for a program of its own
        self.assertIn("BM_OFFICIAL_MD5=''", self.choose("alpha", BM_STOCK_SIZE="12000396"))

    def test_the_settings_of_a_mod(self):
        """On a DJS-1000 it keeps the unit's own, with the numbers of its pads, unless it names a folder or has one."""
        ini, djs = "exe=official\nunits=sp16, djs1000\n", {"BM_UNIT": "djs1000"}
        write(self.stick / "apps/mod/app.ini", ini)
        self.assertIn("BM_DATA='none'", self.choose("mod", **djs))
        self.assertIn("BM_DATA='data/mod'", self.choose("mod"))
        write(self.stick / "data/mod/settings", "x")
        self.assertIn("BM_DATA='data/mod'", self.choose("mod", **djs))
        write(self.stick / "apps/mod/app.ini", ini + "data=data/other\n")
        self.assertIn("BM_DATA='data/other'", self.choose("mod", **djs))

    # ---- a program that brings another Linux ----
    def test_a_program_for_another_linux_is_shown_but_not_started(self):
        self.add("Ember")
        self.add("Ember612", "kernel=7\n")
        self.assertEqual(self.menu("dpup")["BM_ID"], "ember")
        (self.stick / "apps/ember/ember").unlink()
        self.assertEqual(self.menu("pdp")["BM_KIND"], "official")

    def test_linux_612(self):
        self.conf("timeout=1\n")
        self.add("Ember612", "kernel=6.12\ndata=data/sp16app\ncmdline=quiet loglevel=3\n")
        for name in ("zImage-sp16-dtb", "zImage-sp16-dtb.sha256", "kexec_ram.ko", "kexec_ram.ko.sha256"):
            self.assertEqual(self.menu("pdp")["BM_KIND"], "official")  # a part is missing
            self.assertEqual(self.run_menu(), 1)
            write(self.stick / "kernel" / name, "x")
        begun = time.time()
        got = self.menu("")
        self.assertGreater(time.time() - begun, 4.5)  # time enough to stop it
        self.assertEqual((got["BM_KIND"], got["BM_DATA"], got["BM_CMDLINE"]), ("linux", "data/sp16app", "quiet loglevel=3"))
        boots = self.stick / "k612.boots"
        self.assertEqual(boots.read_text(), "1\n")
        boots.write_text("2\n")
        self.assertIsNotNone(self.choose("ember612"))
        self.assertEqual(boots.read_text(), "3\n")
        self.assertIsNone(self.choose("ember612"))  # three starts, and it never came up
        self.assertEqual(self.run_menu(), 1)
        self.assertEqual(self.menu("p")["BM_KIND"], "linux")  # somebody is there
        self.assertEqual(boots.read_text(), "0\n")
        self.add("Ember612", "kernel=6.12\nimage=own/zImage\ncmdline=init=$(reboot)\n")
        self.assertEqual(self.menu("pdp")["BM_KIND"], "official")
        for name in ("zImage", "zImage.sha256"):
            write(self.stick / "apps/ember612/own" / name, "x")
        got = self.menu("p")
        self.assertEqual((got["BM_IMAGE"], got["BM_CMDLINE"]), ("own/zImage", ""))
        # Its own kernel, without a line about it, comes before the shared one
        self.add("Ember612", "kernel=6.12\n")
        self.assertEqual(self.menu("p")["BM_IMAGE"], "")
        write(self.stick / "apps/ember612/zImage-sp16-dtb", "x")
        self.assertEqual(self.menu("pdp")["BM_KIND"], "official")  # and without its check sum there is none
        write(self.stick / "apps/ember612/zImage-sp16-dtb.sha256", "x")
        self.assertEqual(self.menu("p")["BM_IMAGE"], "zImage-sp16-dtb")

    # ---- updates ----
    def test_an_update_is_installed_before_the_menu_and_started(self):
        self.conf("timeout=1\n")
        put(self.stick, {"updates/tuner.zip": zipped(package({"app/tuner": program("Tuner")}, id_="tuner", name="Tuner", version="2"))})
        self.assertEqual(self.menu("")["BM_ID"], "tuner")
        self.assertFalse((self.stick / "updates/tuner.zip").exists())

    def test_sample_packs_are_asked_about_one_by_one(self):
        self.add("Alpha")
        self.add("Beta")
        for pack in ("Drums", "Voices", "Winds"):
            write(self.stick / f"updates/{pack}/a.wav", "x")
        self.assertEqual(self.menu("pbpdp")["BM_ID"], "beta")  # yes, no, yes, down, start
        self.assertEqual(sorted(p.name for p in (self.stick / "PIONEER DJ SAMPLER/Samples").iterdir()), ["Drums", "Winds"])
        self.assertTrue((self.stick / "updates/Voices/a.wav").exists())
        self.assertEqual(self.menu("up")["BM_ID"], "alpha")
        self.assertEqual(self.run_menu("ht520300r520380t280300r520300"), 1)  # HOME asks again. This is no answer
        self.assertFalse((self.stick / "PIONEER DJ SAMPLER/Samples/Voices").exists())
        self.assertEqual(self.menu("ht520310r520330p")["BM_ID"], "alpha")
        self.assertTrue((self.stick / "PIONEER DJ SAMPLER/Samples/Voices/a.wav").exists())

    def test_a_macs_stick_is_fixed_after_a_yes(self):
        """A GUID Partition Map with a hidden partition (src/table.c): the menu asks once, and the countdown waits for the answer."""
        from test_table import MUSIC, SECTORS, guid_table
        self.add("Alpha")
        picture, asked = self.folder / "drive.img", self.stick / "data/bootmenu/partition-table.asked"
        begin, end = guid_table((MUSIC,))
        for keys, fixed in (("bp", False), ("pp", True)):
            with self.subTest(keys=keys):
                with open(picture, "wb") as f:
                    f.truncate(SECTORS * 512)
                    f.write(begin)
                    f.seek((SECTORS - 33) * 512)
                    f.write(end)
                asked.unlink(missing_ok=True)
                env = {"BM_DISK": str(picture), "BM_START": str(MUSIC[1]), "BM_UNIT": "sp16"}
                self.assertEqual(self.menu(keys, **env)["BM_ID"], "alpha")
                with open(picture, "rb") as f:
                    self.assertEqual(f.read(512)[450], 0x0c if fixed else 0xee)
                self.assertEqual(asked.exists(), not fixed)
                self.assertEqual(self.menu("p", **env)["BM_ID"], "alpha")  # not asked again


class Version(unittest.TestCase):
    def test_the_program_says_which_source_it_is_from(self):
        """build.sh makes no image with another one."""
        root = Path(__file__).resolve().parent.parent
        source = subprocess.run([root / "build.sh", "id"], capture_output=True, text=True, check=True).stdout.strip()
        said = subprocess.run([PROGRAM, "version"], capture_output=True, text=True, check=True).stdout
        self.assertRegex(said, rf"^driftos \d+ launcher-id:{source}\n$")
        with tempfile.TemporaryDirectory() as folder:
            write(Path(folder) / "bootmenu", program())
            other = subprocess.run([root / "build.sh", "iso", f"{folder}/launcher.iso", f"{folder}/bootmenu"], capture_output=True, text=True, check=False)
            self.assertEqual(other.returncode, 1)
            self.assertIn("was not built from this source", other.stderr)
            self.assertFalse((Path(folder) / "launcher.iso").exists())


class Load(Case):
    def load(self, ready=None, to="copy", **choice):
        exe = self.folder / "program"
        if not exe.exists():
            write(exe, program(body=os.urandom(3_000_000)))
        meet = self.folder / "meet"
        shutil.rmtree(meet, ignore_errors=True)
        meet.mkdir()
        env = dict(self.env, BM_EXE=str(exe), BM_NAME="DriftOS", BM_DIR=str(self.folder), BM_ANIMATION="", BM_ICON="",
                   BM_FRAME_RECEIPT="1" if ready is not None else "0", BM_OFFICIAL_EXE="0") | choice
        if ready is not None:
            threading.Timer(ready, lambda: write(meet / "ready", "")).start()
        begun = time.time()
        done = subprocess.run([PROGRAM, "load", self.folder / to if to else "", meet], env=env, capture_output=True, text=True,
                              check=False, timeout=30)
        self.seconds = time.time() - begun
        self.log = done.stderr
        return done.stdout.strip()

    def test_it_copies_and_ends_when_the_program_reports_no_picture(self):
        self.assertEqual(self.load(), "copied")
        self.assertEqual((self.folder / "copy").read_bytes(), (self.folder / "program").read_bytes())
        self.assertLess(self.seconds, 2)

    def test_it_stays_until_the_first_picture(self):
        for animation in ("", "vhs", "unknown"):
            with self.subTest(animation):
                self.assertEqual(self.load(ready=1, BM_ANIMATION=animation), "copied")
                self.assertGreater(self.seconds, 0.95)

    @unittest.skipIf(os.geteuid(), "this needs root")
    def test_a_pcs_own_screen_is_left_alone(self):
        """It took a PC's /dev/fb0 for the unit's main plane when root ran it, and did not wait there."""
        exe, meet = self.folder / "program", self.folder / "meet"
        write(exe, program(body=b"x"))
        meet.mkdir()
        env = dict(self.env, BM_EXE=str(exe), BM_NAME="DriftOS", BM_DIR=str(self.folder), BM_ANIMATION="", BM_ICON="",
                   BM_FRAME_RECEIPT="1", BM_OFFICIAL_EXE="0")
        threading.Timer(1, lambda: write(meet / "ready", "")).start()
        begun = time.time()
        done = subprocess.run(["unshare", "-m", "sh", "-c", 'mount -t tmpfs none /dev && : > /dev/fb0 && mknod /dev/null c 1 3 && '
                               'exec "$@"', "sh", PROGRAM, "load", self.folder / "copy", meet], env=env, capture_output=True,
                              text=True, check=False, timeout=30)
        self.assertEqual(done.stdout.strip(), "copied", done.stderr)
        self.assertGreater(time.time() - begun, 0.95)
        self.assertNotIn("drawing on the main one", done.stderr)

    def test_an_icon_that_is_damaged(self):
        icon = self.folder / "icon.png"
        head = b"\x89PNG\r\n\x1a\n" + struct.pack(">I4sIIBBBBBI", 13, b"IHDR", 9, 7, 8, 6, 0, 0, 0, 0)
        for name, broken in {"empty": b"", "only its head": head, "no pixels": head + struct.pack(">I4sI", 0, b"IDAT", 0) * 2,
                             "too few": head + struct.pack(">I4s2sI", 2, b"IDAT", b"xx", 0)}.items():
            with self.subTest(name):
                write(icon, broken)
                self.assertEqual(self.load(BM_ICON=str(icon)), "copied")

    def test_a_program_without_room_in_ram_runs_from_the_stick(self):
        self.assertEqual(self.load(to="no/such/folder"), "stick")
        self.assertEqual(self.load(to=""), "stick")

    def test_a_program_that_cannot_be_read(self):
        self.assertEqual(self.load(ready=5, BM_EXE=str(self.folder / "nothing")), "failed")
        self.assertLess(self.seconds, 2)

    def test_a_programs_own_animation(self):
        write(self.folder / "animation.gif", gif([RED, GREEN, BLUE], hundredths=20))
        self.load(ready=1)
        seen = [colour for colour, before in zip(self.middles(), [None, *self.middles()]) if colour and colour != before]
        self.assertEqual(seen[:4], [RED, GREEN, BLUE, RED])  # and from the beginning
        for picture in self.frames.iterdir():
            picture.unlink()
        self.load(ready=0.5, BM_ANIMATION="vhs")  # app.ini chooses
        self.assertNotIn(RED, self.middles())

    def shown(self, **choice):
        for picture in self.frames.iterdir():
            picture.unlink()
        self.assertEqual(self.load(ready=0.3, **choice), "copied")
        return {colour for colour in self.middles() if colour}

    def test_each_program_has_its_own_bootup_screen(self):
        apps = {}
        for name, files, wanted in (("driftos", {"splash.bmp": bmp(RED)}, RED), ("sp16app", {"splash.png": png(GREEN)}, GREEN),
                                    ("sp16app612", {"animation.gif": gif([BLUE], hundredths=100)}, BLUE)):
            apps[name] = wanted
            write(self.folder / f"apps/{name}/{name}", program(name))
            for file, content in files.items():
                write(self.folder / f"apps/{name}/{file}", content)
        # As the menu chooses them, one after the other
        for name, wanted in [*apps.items()] * 2:
            choice = self.folder / "choice"
            subprocess.run([PROGRAM, "choose", "--stick", self.folder, "--choice", choice, name], env=self.env, check=True, capture_output=True)
            of = dict(line.split("=", 1) for line in choice.read_text().replace("'", "").splitlines() if "=" in line)
            self.assertEqual(self.shown(BM_DIR=of["BM_DIR"], BM_SPLASH=of["BM_SPLASH"], BM_NAME=of["BM_NAME"]), {wanted}, name)

    def test_a_still_picture(self):
        for name, content, wanted in (("a.bmp", bmp(RED), {RED}), ("b.bmp", bmp(RED, upside_down=True), {RED}),
                                      ("c.png", png(BLUE, 400, 240), {BLUE}), ("d.bmp", bmp(RED, bits=8), set()), ("e.bmp", bmp(RED)[:1000], set()),
                                      ("f.bmp", b"", set()), ("g.png", png(RED)[:200], set()), ("h.bmp", bmp(RED, 801, 480), set()),
                                      ("i.bmp", bmp(RED, 0, 0), set()), ("j.bmp", bmp(RED)[:18] + b"\xff" * 8 + bmp(RED)[26:], set()),
                                      ("k.bmp", bmp(RED, bits=32), {RED}), ("l.bmp", bmp(RED, 333, 201, True, 32), {RED}),
                                      ("m.bmp", bmp(RED, bits=32)[:-1], set())):
            with self.subTest(name):
                write(self.folder / name, content)
                self.assertEqual(self.shown(BM_SPLASH=name), wanted)
                self.assertEqual("is not shown" in self.log, not wanted)
        write(self.folder / "animation.gif", gif([GREEN], hundredths=100))
        self.assertEqual(self.shown(BM_SPLASH="a.bmp"), {GREEN})  # what moves comes first

    def test_the_pixels_of_an_animation(self):
        """Enough different pixels to fill the table of codes, so that it starts again."""
        random, pixels = 1, []
        for _ in range(200 * 200):
            random = random * 48271 % 0x7fffffff
            pixels.append(random >> 8 & 3 if random >> 10 & 3 else 0)
        write(self.folder / "animation.gif", gif([pixels], hundredths=100))
        self.load(ready=0.3)
        colours = [bytes((255, 0, 0)), bytes((0, 255, 0)), bytes((0, 0, 255)), bytes(3)]
        picture = self.pictures()[0]
        for y in range(200):
            row = picture[((140 + y) * 800 + 300) * 3:][:600]
            shown = [min(range(4), key=lambda c: sum(abs(a - b) for a, b in zip(colours[c], row[x * 3:x * 3 + 3]))) for x in range(200)]
            self.assertEqual(shown, pixels[y * 200:][:200], y)

    def test_an_animation_that_cannot_play_leaves_it_to_the_picture(self):
        write(self.folder / "animation.gif", b"no picture")
        write(self.folder / "splash.bmp", bmp(BLUE))
        self.assertEqual(self.shown(BM_SPLASH="splash.bmp"), {BLUE})

    def test_an_animation_that_cannot_play_shows_the_icon(self):
        good = gif([RED, GREEN])
        for name, broken in {"no GIF": b"no picture", "empty": b"", "only its head": good[:13], "cut in the first frame": good[:60],
                             "too large": gif([RED], 801, 10), "a frame outside": good.replace(b",\0\0\0\0", b",\1\0\0\0"),
                             "too many bytes": good + bytes(4 << 20)}.items():
            with self.subTest(name):
                write(self.folder / "animation.gif", broken)
                self.assertEqual(self.load(ready=0.3), "copied")
                self.assertIn("animation.gif is not shown", self.log)
                self.assertNotIn(RED, self.middles())
        write(self.folder / "animation.gif", good[:-60])  # the second frame is cut: the first one stays
        self.load(ready=0.4)
        self.assertEqual({c for c in self.middles() if c}, {RED})


if __name__ == "__main__":
    PROGRAM = str(Path(sys.argv.pop(1)).resolve())
    unittest.main()
