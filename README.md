# SP-16 bootloader

The start menu for programs that run on the Pioneer DJ TORAIZ SP-16, or the DJS-1000, from a USB stick. [DriftOS](https://github.com/hdslave/DriftOS)
and [DriftMix](https://github.com/hdslave/DriftMix) come with it, and any other program can. It began as the folder `boot/` in
DriftOS. Here it is a project of its own, with its history, for everybody who wants to use or improve it.

- **To use it**, take `autoexec.bin` from the [latest release](https://github.com/PimpMySP16/sp16-bootloader/releases). You need
  neither the unit's key nor a compiler. [How to add it to your project](#in-your-own-project)
- **One file is for both units**, because they have the same board, display and key. On the DJS-1000 it follows the
  [freesp16 boot menu 1.3.0](https://github.com/freesp16/bootmenu/releases/tag/v1.3.0), which was tried on one. This launcher
  itself was not yet. [What differs there](#the-djs-1000)

The rest of this page calls it the launcher. It is `autoexec.bin` at the top of a stick: it finds the programs on the
stick, shows a menu, draws the chosen program's own start screen, starts it, puts the unit back when it ends and switches
the unit off safely. It starts DriftOS, EMBER16 (on the unit's own Linux or on Linux 6.12), other programs for the TORAIZ
SP-16 and the unit's own software.

It is EMBER16's boot launcher ([spember16/ember16](https://github.com/spember16/ember16), `boot/`) with the parts of
DriftOS's former menu, a patched [freesp16 boot menu](https://github.com/freesp16/bootmenu), that EMBER16's lacks: icons,
programs that are a single file, a loading screen that waits for the first picture, settings on the screen, and a
power-off that unmounts the stick first. It is level with EMBER16's start menu of 2026-12-24
([PimpMySP16/newkernel `8a6311e64b3e`](https://github.com/PimpMySP16/newkernel/tree/8a6311e64b3ebc2527f31b215a373fdbfa312afb/bootmenu),
version 0.4.2) and follows its boot contract, draft 0.4, [with a few differences](#the-boot-contract).
[Credits and licenses](#credits-and-licenses) are below.

## The stick

```text
autoexec.bin          this launcher
apps/                 every program, one folder each
├── driftos/          DriftOS
├── sp16app/          EMBER16
└── sp16app612/       EMBER16 on Linux 6.12
data/                 the programs' settings, one folder each. No update touches them
kernel/               Linux 6.12, for every program that brings it
Plugins/              plug-ins, for every program
updates/              put new files here
PIONEER DJ SAMPLER/   the user's projects, samples, scenes, renders and MIDI files. The launcher only adds sample packs
```

The rules for all of it are in sp16plugins' [STICK.md](https://github.com/PimpMySP16/sp16plugins/blob/main/STICK.md).

The launcher's own files are in `data/bootmenu/`: `log.txt` with what happened, `replaced/` with what the last update
replaced (at the path it had: `replaced/apps/driftos/`), `plugins.txt` with the plug-ins that programs brought,
`first-sector.bin` ([why](#keep-the-stick-in)), `partition-table.bin` ([why](#format-it-with-one-partition)), and `update/` while it installs something.

### Format it with one partition

The stick is FAT32, with one partition in a Master Boot Record. The unit puts every partition of a stick in the same folder
and sees only the one that came last, and that can be another one at each start. When it is not the one with `autoexec.bin`,
no menu comes up and the unit's own software stays.

A Mac makes a second partition, small and hidden, when it formats a stick with a **GUID Partition Map**. Formatting the stick
again with a right-click on Windows leaves it there.

On an SP-16 the menu offers to fix such a stick, once it has come up. **Fix it** writes a plain partition table, with the one
partition that has the files. They stay where they are, and the hidden partition goes ([`src/table.c`](src/table.c)). It asks
once for each stick. To be asked again, delete `data/bootmenu/partition-table.asked`. The old table is kept as
`data/bootmenu/partition-table.bin`. The menu leaves the stick as it is, and the log says why, when there is a file on the
hidden partition (the unit may have saved there), when there is more than one partition for files, when the table is damaged,
and when the partition is not FAT32's kind or ends behind 2 TB. Then, and on a DJS-1000, format it. That erases the whole
stick, so copy everything off it first.

| | See whether there is one | Format it |
| --- | --- | --- |
| Mac | **Disk Utility**, **View › Show All Devices**, the stick's top line. **Partition Map** says Master Boot Record | On that line choose **Erase**, with **Scheme** Master Boot Record and **Format** MS-DOS (FAT) |
| Windows | Right-click the Start button, **Disk Management**. The stick's row has one block | One block: right-click the stick in **This PC**, **Format**, FAT32. More than one: a tool that writes the whole stick, such as [Rufus](https://rufus.ie), with **Non bootable**, **MBR** and **FAT32** |
| Linux | `lsblk` shows one line under the stick | **Disks**, the stick's menu, **Format Disk**, **MBR / DOS**, then one new partition of the type **FAT** |

### Keep the stick in

**The first time, switch the SP-16 on and then plug the stick in.** The menu comes up and prepares the stick. That takes
about a second and there is nothing to press. Leave the stick in until the menu is there. From then on it can stay in when
the SP-16 is switched on.

An SP-16 looks for `autoexec.bin` only once at power-on. At about every second start, a stick is there before the unit has
made the loop device that it needs to open that file. Then the unit's own software stays, and no file on the stick can change
that. So the launcher gives the unit something to read first: an empty folder that is scattered over the drive, in the unused
space before the partition. Reading it takes the unit longer than it needs for its loop devices ([`src/wait.c`](src/wait.c)).

The partition and its files are not touched, and Windows, macOS and Linux see the stick as before. The drive's first sector
is saved as `data/bootmenu/first-sector.bin` before it changes. Updates keep the wait, and so does formatting the stick with a
right-click on Windows. Erasing the whole stick takes it away. Then the first time comes again.

Some sticks cannot have it, and `data/bootmenu/log.txt` says why: one that keeps its GUID Partition Map, more than one partition or
no partition table, one where the partition begins right at the start or something else is in front of it, one that a PC
can start from, and one that does not take the change. The menu then says that at some starts no menu comes up. [Formatting the whole stick](#format-it-with-one-partition)
helps. Until then: when the unit's own software comes up with the stick in, pull it, wait three seconds and put it back in.

`wait=no` in `bootmenu.conf` takes the wait off the stick when the menu comes up the next time. On a DJS-1000 the launcher
adds none.

## Updates

Before the menu, the launcher installs what is in `updates/` ([`src/install/`](src/install)):

| In `updates/` | |
| --- | --- |
| A ZIP with a `package.txt`, or the folder that Safari made of it | Programs go to `apps/<id>/`, their plug-ins to `Plugins/`, Linux 6.12 to `kernel/`. [The release ZIP](https://github.com/hdslave/DriftOS/blob/main/docs/release-zip.md) says what such a ZIP is and what is checked |
| An older ZIP without the list | Programs in `apps/<id>/`, plug-ins, or `kernel/`. The launcher skips manuals, EMBER16's license texts and optional MIDI guides, and the other menu's files |
| A folder or ZIP of sounds | Goes to `PIONEER DJ SAMPLER/Samples/<name>/` after a yes on the screen. A name that is taken gets a number |

What is installed leaves `updates/`. What cannot be installed stays there, and the menu says why. A `package.txt` at the
top of the stick is a release that somebody unpacked there to set up a new stick, and is put away in the same way.

Everything is checked and unpacked first. Then a plan with every step is written to `data/bootmenu/update/plan.txt`, and
only then do names change. The plan has a mark for each step that is done. If the stick is pulled, the next start finishes
the plan from there, or begins again if nothing was done yet. A second copy, `data/bootmenu/plan.bak`, is there in case the
cut damages the first. FAT32 can be left with one file under two names in between.
[`twins.c`](src/install/twins.c) says how that is put right. [The tests](tests/test_updates.py) cut an install before every
single change, and on a real FAT32 stick a second time while the next start repairs it.

Only the menu installs. A program that is asked for with `ctl.sh run` or `bootmenu.next` starts without that, unless an
update was cut off: then the menu comes first and finishes it.

A stick that a program made read-only, as EMBER16's USB STOP does, is only opened for writing when there is something to
install, or when the next program starts. Linux makes a stick read-only itself when it finds an error on it. Then updates stop, the stick stays read-only, and
the menu asks to repair it on a computer. Only what a cut left half done is still finished.

DriftOS's settings from before `data/` (`driftos-data/`) move there once. EMBER16's stay in `sp16app-data/` where a
stick has that folder, because EMBER16's own launcher looks for them there. Manuals that DriftOS releases up to 0.0.7 put
on the stick are deleted by their content ([`manuals.h`](src/install/manuals.h)). Any other document stays.

What the user added to a program's folder goes along to the new version. If the new version has a file with the name of a
folder of theirs, that folder gets a number, such as `Extras 2`. What the new version replaced is in
`data/bootmenu/replaced/` until the next update.

A name that is not UTF-8 may not be possible on the unit's FAT32 driver. A ZIP with one is refused as a whole, but in a pack
of sounds each such letter becomes a `_`.

A release that is only for the other unit is installed too, because a stick can go from one to the other. It never takes the
place of a program that works on this one, whether that is a folder in `apps/` or only a file.

## What starts

The menu always comes first, with the stick in at power-on as well as when it is plugged in later. It opens at the program
that ran last. That one starts after 8 seconds, unless something is touched or the menu has something to say, such as an
update that could not be installed. A stick with two programs or more waits until the first choice was made. After a program
ends, the menu waits.

**Settings**, the last row, says what starts by itself (the last one used, a program, or nothing), and when: after the unit
was switched on with the stick in, and after the stick was plugged in. It also shows the free room. It writes
`bootmenu.conf` at the top of the stick, and leaves the lines and comments in it that it does not know:

| Line | |
| --- | --- |
| `default=` | `last` (as without the line), `none`, or a program's id. `official` is the unit's own software |
| `timeout=` | seconds after the stick was plugged in. `0`: the menu waits |
| `power_on_timeout=` | the same with the stick in at power-on. Without the line: `timeout` |
| `show_official=0` | leaves the unit's own software out of the list. BACK twice still starts it |
| `show_settings=0` | leaves the settings out of the list, for as long as something else is in it |
| `scan_root=0` | program files at the top of the stick are not listed, only what is in `apps/` |
| `wait=no` | the stick does without what [lets it stay in at power-on](#keep-the-stick-in) |

A program can leave `bootmenu.next` at the top of the stick: one line, `menu` or a program's id, for the next start only.

A program that ends within 10 seconds with an error leaves a line in the menu. After three in a row the launcher starts
the unit's own software. What happened is in `data/bootmenu/log.txt`.

With the stick in at power-on, the unit reads it before it has started its own software. The launcher keeps its files in
`/dev/bootmenu` then, because the unit has not put its `/tmp` in place yet, and waits until that software runs, as it would
otherwise come up over the menu. When the stick is pulled, the unit's own software starts, once.

While an SP-16's own software ends, one more client keeps the unit's X server running. That would start over with its last
client and set the display's mode again, and the picture under the menu would show for a moment.

The menu is touched where the unit's own software would be: it reads the calibration that was made in the unit's own
settings, or the factory's, or takes the usual numbers when there is none or it makes no sense.

### How the menu looks

A theme is a folder on the stick, `data/bootmenu/theme/`. It takes no other `autoexec.bin` and no program: only pictures
and a text file, and each of them can be left out. [`examples/theme/`](examples/theme) is one to begin with.

![The menu with the example's theme](examples/theme.png)

| File | |
| --- | --- |
| `menu.png` or `menu.bmp` | the picture behind the menu |
| `<id>.png` or `<id>.bmp` | the picture instead of it while this program is chosen, such as `driftos.png`. `official` is the unit's own software and `settings` the last row |
| `theme.ini` | the letters, colours and places below |

Pictures are like [start screens](#its-own-start-screen): up to 800 x 480 pixels and 4 MB, a PNG that is not interlaced
or a BMP with 24 or 32 bits. Smaller ones are in the middle. A program's picture that the stick is slow to give comes a
moment after the menu.

| Line in `theme.ini` | Without it | |
| --- | --- | --- |
| `title`, `title_at` | `Choose a program`, `32,48` | the words at the top, and where they begin. Nothing behind the `=`: no words |
| `help` | what the controls do | the grey line at the bottom |
| `list` | `24,74,752,348` | the list: left, top, width, height |
| `rows`, `gap` | `6`, `6` | the rows in that height, and the pixels between two |
| `icons` | `1` | `0`: no icons |
| `countdown_at` | `768,46` | where the countdown ends |
| `bottom` | `452` | how far down the help and the messages are |
| `background` | `#101010` | |
| `row`, `text`, `dim` | `#1a1d22`, `#e6e8ec`, `#8b9099` | a row, its name, and the smaller letters |
| `selected`, `selected_text`, `selected_dim` | `#e6e8ec`, `#15171b`, `#4a4f58` | the same for the chosen row |

A colour is `#rrggbb`, or `none` for what is not drawn. Boxes can also let the picture through: `#rrggbbaa`. Places are
where letters stand, not their upper edge. So a picture for each program, one for `settings` and `none` for all the rest
make a menu that is only pictures. A tap still goes by `list` and `rows`. When the theme draws neither the box nor the
name of the chosen row, and there is no picture of its own for it, that row looks as usual: you always see what is
chosen.

What is damaged or does not fit is left out, and `data/bootmenu/log.txt` says why. The launcher's messages are always
shown, on a dark strip of their own. HOME reads the theme again. No update touches it. The settings and the pages of an
update look as usual.

### What is in RAM

The launcher itself: `bootmenu`, `runner.sh` and `ctl.sh`, under 250 KB, with its log and its notes on the session. The
unit runs `autoexec.bin` as an image that lies on the stick, and a program that is open in there would keep the stick
from being closed. From RAM the launcher can

- bring the unit's own software back when the stick is pulled,
- let that software close the stick at USB STOP,
- unmount the stick before the power goes off.

A program is copied to RAM as well, so that the stick can go while it runs. With `run_from=stick`, which a script always
has, neither it nor its `preload` library is. Then the stick has to stay in until it ends, and it is only read once
before its start, so that it starts faster. Pictures are read into the launcher's own memory, and their files are closed
at once.

A mod of the unit's own software (`exe=official`) always has its library in RAM, because that software closes the stick
itself. With `data=none`, which is usual on a DJS-1000, it needs nothing else of the stick. So after USB STOP the stick
can go and the mod plays on, until the unit is switched off or a stick with this launcher comes in. What it prints is
not in the log. With a folder of the stick for its settings, or when the stick is pulled without USB STOP, the unit's
own software starts again without the mod.

## The DJS-1000

The launcher tells the unit by its own software, `EP085_Main_R` or `EP113_Main_R` in `/root/pdj`. The controls are the same:
the rotary selector or the first knob under the screen chooses, its push or PLAY starts, and BACK, HOME and the touch screen
do what they do on the SP-16. What differs:

- **Programs.** One with an `app.ini` starts there only if that says so, with [`units=`](#a-program-for-this-launcher).
  Otherwise the menu says which unit it is for. `kernel=6.12` is only for the SP-16. A DJS-1000 starts Linux 6.12 with
  [newkernel's own program](https://github.com/PimpMySP16/newkernel/tree/main/bootmenu-app), from files that are built for
  that one unit. It has not been tried from this launcher.
- **The screen.** The launcher draws on `/dev/fb0`, as the freesp16 boot menu and the programs do there. Nobody has seen the
  overlay `/dev/fb1` at work on a DJS-1000, so it is left alone. The menu comes up once the unit's own software has ended,
  and a start animation ends when the program starts.
- **The unit's own software** is asked to end (SIGTERM) and has 8 seconds for it. It starts again with the variables and
  signal settings that the unit had given it, and is told of the stick again. Started from the USB hook as it is, it would
  not see the stick.
- **The panel** has its lamps off and its outputs muted while the menu is up. It goes on like that until a program sends a
  frame without the mute.
- **POWER** counts at the moment when its signal goes off, as for the unit's own software. Its state at rest is not known,
  so the launcher never asks for it. It works in the menu, and in a program that looks at it. A press is not seen while a
  program loads, while the unit's own software is being ended, and while a program or the menu hangs. Pulling the stick
  brings the unit's own software back, and POWER works there. `BOOTMENU_POWER_ON` and `BOOTMENU_STANDBY_KEEP_TIMER` are
  not set, and for each receipt of a [power-off](#power-off) the launcher sends its own frame.

Two things are not known until somebody has looked at them on a DJS-1000:

- **Whether the touch screen has the SP-16's numbers.** From what is
  [known of the unit's own software](https://github.com/commit-collective/djs1000-emulator/blob/main/docs/panel-protocol.md), a
  touch could be up to about 20 pixels off near the edges. Each one is in the log with the number of the panel and the place
  on the screen.
- **What POWER reads at rest.**

## Beside EMBER16's start menu

A stick has one start menu, the `autoexec.bin` at its top, and either one starts the programs of the other. An update that
comes in through `updates/` never replaces a start menu with one that is not this launcher.

- `bootmenu.last` is what EMBER16's menu started last. The menu opens there, once, and then goes by `data/bootmenu/last`
  again.
- `bootmenu.stay`, which that menu leaves for its next start, is deleted, and so is `bootmenu.version`, because that number
  belongs to another `autoexec.bin`.
- EMBER16's menu does not know `animation=`, so DriftOS brings a `splash.png` for it.

EMBER16's menu can also be installed inside the unit. This launcher installs nothing there and starts nothing from there. With
the stick in at power-on, the stick's menu comes up and the one inside the unit stays away: a link in `/tmp/bootmenu`, where
that one looks for a session, is there before it looks, and goes with the session. With the stick plugged in later, that menu
has the session already, and the stick is only read for its programs.

## A program for this launcher

A folder in `apps/` with the program and an optional `app.ini`. The folder's name is the program's id: up to 32 of `a`
to `z`, `0` to `9`, `_` and `-`. Without `app.ini` the program is the file with the id for a name, and its name, version
and icon come from its app-info note
([`gen_app_info.py`](https://github.com/hdslave/DriftOS/blob/main/tools/gen/gen_app_info.py)). A program can also be a
single file, at the top of the stick or in `apps/`. As in the freesp16 boot menu, an `<id>.ini` beside it does what
`app.ini` does: then the file can end in `.bin`, `.elf` or `.app`, and its settings are in `<id>-data`. `app.ini` has
`key=value` lines, `#` at the start of a line for a comment, and values of up to 255 bytes. A program with a longer one
is not listed:

| Key | |
| --- | --- |
| `name`, `description`, `version` | shown in the menu |
| `exe` | the program's file in this folder, or a script that ends in `.sh`: one that lies on the stick without a folder of its own is not listed. `official`: the unit's own software |
| `units` | the units it is for: `sp16`, `djs1000` or both, with a comma. Without it, `sp16`. A program without an `app.ini` is offered on both and looks at `BOOTMENU_UNIT` itself |
| `needs_official`, `official_md5` | with `exe=official`: the release of the unit's own software that it is made for, such as `1.60` or `1.22`, and the MD5 of the very file. On another one it does not start. The release also says which unit it is for |
| `args`, `env` | arguments, and `VARIABLE=value`, one a line. `${STICK}` and `${APP_DIR}` are filled in |
| `data` | the folder of the stick that becomes `/root/data`. Without it: `data/<id>`. `data/<id>` and the earlier `<id>-data` count as one place: the earlier folder is used for as long as it has settings. `none`: 16 MB in RAM, and nothing in it is kept; with `exe=official` it is the unit's own, and a DJS-1000 takes that by itself when no folder is named |
| `conf`, `prefix` | a file at the top of the stick whose `key=value` lines become variables with this prefix |
| `run_from` | `ram` (the default: the stick can go while it runs) or `stick`: [nothing of it is copied](#what-is-in-ram) |
| `preload` | a library in this folder for `LD_PRELOAD` |
| `icon` | a square PNG in this folder. Without it: `icon.png`, else the icon of the app-info note, else the first letter |
| `splash` | a picture in this folder for the start. Without it: `splash.bmp` or `splash.png`. See below |
| `animation` | `vhs`: DriftOS's start animation. See below |
| `hidden` | `1`: not in the menu. Another program can still start it by its id |
| `kernel`, `image`, `cmdline` | `kernel=6.12`: the program brings [Linux 6.12](#linux-612) |

EMBER16's `app.ini`, as its `tools/make_stick.sh` writes it, works as it is.

### Its own start screen

Every program has a start screen of its own, with a loading bar over it. The launcher takes the first of these that it finds
in the program's folder, or the program's icon and name:

1. `animation.gif`, which moves
2. the picture that `splash=` names, or `splash.bmp`, or `splash.png`: up to 800 x 480 pixels, a
   BMP with 24 or 32 bits that is not compressed, or a PNG. EMBER16's start menu only shows one of exactly 800 x 480

So two programs that are the same one, like EMBER16 on both kinds of Linux, can look different while they start. The bar
shows real progress: how much of the program has been copied from the stick to RAM. Then it is full and says "Starting",
because no program tells how far its own start is.

For an animation of your own, put a file named `animation.gif` in the program's folder. That is all.

- At most 800 x 480 pixels and 4 MB. It is shown in the middle of a dark screen, `#101010`, and starts again at its end.
- The loading bar is drawn over it at the lower edge, from line 424. Keep that part quiet.
- 10 to 15 frames a second are enough. If the stick is too slow for more, the animation gets slower, not jumpy.
- To make one from a film of 800 x 480:

  ```sh
  ffmpeg -i film.mp4 -vf "fps=12,scale=800:480,split[a][b];[a]palettegen=max_colors=64[p];[b][p]paletteuse=dither=none" animation.gif
  ```

- To see it, open the file in a browser. The SP-16 plays the same frames at the same speed.

If the GIF or the picture is damaged or too large, the next one of the list is shown, and the log says why. A start never
fails because of it.

DriftOS has `animation=vhs` in its `app.ini`: the menu torn by a worn tape's tracking, then static. An animation in the
launcher itself is one file in [`src/animation`](src/animation) with four functions. `animation.h` describes them.

### The first picture

A program that says when its first picture is up keeps the animation on the screen until then. It sets the four bytes
at offset 128 of its app-info note, `FRM1`, in a version 1 descriptor with a header of at least 132 bytes. Then it
gets a path in `BOOTMENU_FRAME_READY` and creates that file once, after its first complete frame
([`FirstFrameReceipt.h`](https://github.com/hdslave/DriftOS/blob/main/src/app/FirstFrameReceipt.h)). Without the flag the animation ends when the program starts.
The animation is drawn on the overlay `/dev/fb1`, above a program that draws on `/dev/fb0`. On a DJS-1000, and where there is no
overlay, everything is on `/dev/fb0`: there the animation ends when the program starts, too, and its last picture stays until
the program draws.

### What a program gets

`BOOTMENU_STICK` (the top of the stick), `BOOTMENU_APP_DIR` (its folder), `BOOTMENU_APP_ID`, `BOOTMENU_UNIT` (`sp16` or `djs1000`), `HOME`
and `/root/data` (its data folder), `BOOTMENU_FRAME_READY`, `BOOTMENU_STANDBY_READY`, `BOOTMENU_STANDBY_KEEP_TIMER=2`, and
`BOOTMENU_POWER_ON=1` when the POWER switch was last seen on: a program that then finds it off was switched off while it
started. It starts in its folder. The menu has switched the panel's lamps off and muted the outputs: a frame of the program's
own ends that, and on an SP-16 the mute also ends about a second after the menu has let go of the panel. The unit's own software (`exe=official`) starts in `/root/pdj`, because from a folder of the
stick it could not unmount that when POWER goes off. A program runs in a process group of its own. What is left of that when
the program has ended is ended too, because `/root/data` is the unit's own again from then on. `/tmp/bootmenu/runner.caps` holds `release-log`: a program that unmounts the stick itself creates
`/tmp/bootmenu/release_log` and waits for `log_moved`, as EMBER16 does.

### Linux 6.12

A program with `kernel=6.12` runs on a Linux of its own, which the unit's own Linux loads from the stick. Nothing in the
unit is changed: the next start has the unit's Linux again. The stick needs `kernel/zImage-sp16-dtb` and
`kernel/kexec_ram.ko`, each with its `.sha256`. A program with a `zImage-sp16-dtb` and its `.sha256` in its own folder gets
that one, and `image=` names one with another name. `cmdline=` adds words for the kernel. All of them together may have 960
characters, because the kernel cuts off what is longer.

[`src/linux.c`](src/linux.c) checks both files, copies the image to RAM, mutes the outputs, writes the log out, makes the
stick and the internal storage read-only, switches the other processor cores and the network off, and loads the kernel. If a
step fails, it takes back what it did, and the menu says why. The new Linux finds its program with `sp16_app`,
`sp16_source`, `sp16_folder` and `sp16_splash`, as in the boot contract.

A program with a picture keeps it on the screen until its Linux draws the same one, when the kernel and `kexec_ram.ko` can do
that. An older `kexec_ram.ko` is not asked to, because it would refuse to load.

EMBER16's start menu inside the unit counts each power-on as a bad one until half a minute after the unit has come up, or
about a minute and a half when it did not see that, and stays away after three. So a start of Linux 6.12 waits until that
count is back at 0, or until two and a half minutes after power-on. POWER works meanwhile. The count itself is never written.

`k612.boots` at the top of the stick counts the starts that nobody chose by hand. Linux 6.12 sets it back to 0 when it has
come up. After three in a row that did not, the menu waits, so that a kernel that hangs cannot restart the unit for ever.

### Power-off

**POWER always switches the unit off** ([on a DJS-1000](#the-djs-1000) with exceptions): in the menu, during an update, while a program starts, in a program, and when a
program crashes or hangs. Nothing that goes wrong on the way keeps the unit on or puts a question on the screen. It is
written to the log. Only POWER switched back on before the power has gone keeps the unit on, and the session goes on. A stick
that is pulled while the unit switches off does not keep it on either.

While a program runs it has the panel, and only it can read the switch. So a program looks at POWER from its first moment
(`BOOTMENU_POWER_ON`) and has a time limit of its own for a hang, as DriftOS does. The launcher looks again when the program
has loaded and when it has ended.

A program does not cut the power itself while the stick is mounted. It saves, writes a line to the file that
`BOOTMENU_STANDBY_READY` names and exits with status 76. The launcher then releases `/root/data`, ends what still uses the
stick, writes the last log lines, syncs, unmounts the stick, and only then asks the panel for standby. A stick that cannot be
unmounted is written out and left, which is how the unit's own software switches off.

| Line in the file | |
| --- | --- |
| `panel-power` | POWER was switched off. The program leaves its last panel frame of 128 bytes in `<file>.panel`. The launcher reads the switch again |
| `panel-software` | the program asked, with the same frame. The switch is not read |
| `keep-timer` | an earlier form, without a frame |
| empty, with a `<file>.power` | POWER was switched off, and the program could not hand its panel link over. `<file>.power` may say why, for the log |
| empty | the oldest form |

A receipt that is not complete does not count, but the switch does: whenever a program has ended, POWER off switches the unit
off. A program that wrote its receipt and then hangs is ended after 30 seconds, or after 5 when it said why.
[`StandbyHandoff.h`](https://github.com/hdslave/DriftOS/blob/main/src/app/StandbyHandoff.h) is DriftOS's side.

## Test it on a PC

```sh
tests/run.sh
```

That builds the launcher for this computer, with pictures in place of the display, and runs every test. The whole sessions
need Linux, root, busybox and mkfs.vfat. Each has a FAT32 stick of its own, and they run side by side. To look at a screen:
`BOOTMENU_FRAMES=<folder>` gets each picture as a file, and `BOOTMENU_KEYS` presses the keys (`src/main.c`).

## Build autoexec.bin

The units only take an image that is encrypted with their key, which is the same for both. This repository does not have the
key, so that step is done by hand, once for each version of the launcher:

1. Get `launcher.iso`. Each run of the CI here has it as the artifact `launcher`. To make it yourself, with
   [DriftOS's toolchain image](https://github.com/hdslave/DriftOS/tree/main/toolchain):

   ```sh
   docker build -t sp16-toolchain:v2-gcc13 "https://github.com/hdslave/DriftOS.git#main:toolchain"
   docker run --rm -v "$PWD":/w -w /w sp16-toolchain:v2-gcc13 sh -c './build.sh unit build/bootmenu && sp16-check-glibc build/bootmenu'
   ./build.sh iso build/launcher.iso build/bootmenu
   ```

   The program holds the number of the source it was built from, and `iso` takes no other. `bootmenu version` says it.

2. Encrypt it. Only Python 3 is needed. The first line of the key file is the key:

   ```sh
   python3 encrypt.py launcher.iso KEYFILE
   ```

3. Commit `autoexec.bin` and `autoexec.txt`. Never commit the key.

`autoexec.txt` says which state of the source the image was made from, and `./check-image.sh` compares the two. A release
stops when they differ, so it always has the launcher whose source is beside it.

To try an image: keep the stick's old `autoexec.bin` under another name on the computer, copy the new one to the top of the
stick, and copy the old one back to return.

## In your own project

Two ways, and both give you a launcher that starts every other project's programs too:

- **Only the file.** Put `autoexec.bin` of a release into your ZIP as it is. Its source is in the same release.
- **As a submodule**, when your build packs or tests it:

  ```sh
  git submodule add https://github.com/PimpMySP16/sp16-bootloader.git boot
  ```

  Pin the commit of a release. GitHub's checkout action needs `submodules: true`, and `git archive` leaves a submodule out, so
  a source archive needs `git -C boot archive` as well.

A ZIP that brings the launcher says so in its `package.txt`: `launcher=driftos 4`, with `LAUNCHER` and `LAUNCHER_VERSION` from
[`src/boot.h`](src/boot.h). An update replaces the launcher on a stick only if the name is the same and the number is not
lower. **So the name stays `driftos` in every project, and nobody ships a changed launcher under it.** Two different ones with
the same number would replace each other on a stick with both programs. Make the change here instead, and everybody gets it.

### The boot contract

What lets every start menu start every program is the
[boot contract](https://github.com/PimpMySP16/newkernel/blob/8a6311e64b3ebc2527f31b215a373fdbfa312afb/bootmenu/boot/BOOT-CONTRACT.md),
draft 0.4, which EMBER16's start menu follows too. A program that keeps to it works here as it is. What this launcher does
differently, or adds:

| Contract | Here |
| --- | --- |
| **2** At power-on the last program starts at once, unless MODE is held | The menu comes first, and the program starts after [a time that can be set](#what-starts). MODE does nothing |
| **2.2** A session can also be on the internal storage | Only on the stick |
| **3** The log is `bootmenu.log`, and the last choice `bootmenu.last` | `log.txt` and `last` in `data/bootmenu/`. A `bootmenu.last` from the other menu is followed once |
| **3** A folder in `apps/` with capitals in its name is skipped | It counts as if they were small letters, because FAT32 does not tell them apart |
| **4.2** Keys of `app.ini` | All of them, and `units`, `icon`, `animation`, `needs_official` and `official_md5`. `needs` has no effect. A start screen can also be a PNG or a GIF |
| **5** `BOOTMENU_UNIT` is `sp16`, and the unit's own software is only ever killed | It can also be `djs1000`, and there that software is asked to end first |
| **5.1** The unit stays on when a program could not save or a drive cannot be closed | [POWER always switches it off](#power-off). An empty file and status 76 work as in the contract. With `BOOTMENU_STANDBY_KEEP_TIMER=2` a program may also leave its panel frame |
| **7.1** SSH, telnet and status pages on test units | None. `devaccess.conf` is not read |

A change that other menus or programs have to know about goes into the contract first, and all who use it agree on it. This
launcher then follows.

## Change it

1. Open a pull request here. The tests run for each one.
2. Raise `LAUNCHER_VERSION` in `src/boot.h` by one with the first change after a release.
3. Try it on an SP-16: a start with the stick in at power-on, one with the stick plugged in later, and POWER in the menu and
   in a program. A change to what [the DJS-1000](#the-djs-1000) does needs the same there.
4. For the release, [make `autoexec.bin`](#build-autoexecbin) and tag the commit `v` and the number, such as `v5`. The CI
   drafts the release. Then the projects move their submodule to it.

## Credits and licenses

- **EMBER16's launcher**: `autoexec.sh`, `runner.sh`, `ctl.sh`, and in `src/` the search for programs and `app.ini`, the
  order of a start, the stop of the unit's software, the touch calibration, the start of Linux 6.12 and the PNG reader.
  Copyright (C) 2026 the EMBER16 authors, AGPL-3.0.
- **The freesp16 boot menu** v1.3.0: the panel driver, POWER, the standby handoff, the settings, the start with the stick in
  at power-on, the main screen's way back to its first page and the app-info note. Also all that this launcher knows of the DJS-1000, which Jérémi Panneton
  ([Commit Collective](https://github.com/commit-collective)) brought to that menu and tried on one. GPL-3.0-or-later
  ([license](licenses/BOOTMENU-LICENSE.txt)).
- **DriftOS**: the display, the loading screen and its animations, the updates, the look, the tests and the changes to
  the above. AGPL-3.0-only ([license](LICENSE)).
- **Letters**: drawn from Inter, SIL OFL 1.1 ([license](licenses/INTER-LICENSE.txt)).
- **zlib** 1.3.2: `third_party/zlib`, without the parts that it does not need here ([license](third_party/zlib/LICENSE)).

Each file names what it comes from. The launcher as a whole is under AGPL-3.0.
