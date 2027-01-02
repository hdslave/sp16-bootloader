/* The boot launcher's shared declarations. One small C program (`bootmenu`) that runner.sh runs a command at a
 * time: it draws on the display's overlay plane, so it needs no GPU, no X window and no font library.
 *
 * Copyright (C) 2026 the EMBER16 authors (AGPL-3.0): the menu, discovery and session design, from Ember16 boot.
 * Copyright (C) the freesp16 boot menu authors (GPL-3.0-or-later): panel.c, backlight.c, the app-info note, standby.
 * Changes and new parts: DriftOS (AGPL-3.0-only). README.md lists what came from where. */
#ifndef BOOT_H
#define BOOT_H

#include <stddef.h>
#include <stdint.h>

#define SCREEN_W 800
#define SCREEN_H 480
#define PATH_LEN 512
#define MAX_PROGRAMS 48
#define LAUNCHER_FOLDER "data/bootmenu" /* on the stick */

/* ---- main.c ---- */
double boot_now(void); /* CLOCK_MONOTONIC, seconds */
void boot_log(const char* fmt, ...) __attribute__((format(printf, 1, 2)));
const char* session_folder(void); /* in RAM: $BM_SESSION, from runner.sh */

/* ---- unit.c ---- */
enum {UNIT_SP16 = 1, UNIT_DJS1000 = 2}; /* bits: a program can be for both */
typedef struct
{
    int id;
    const char *key, *name, *comm, *exe; /* key: BOOTMENU_UNIT and units= in app.ini. comm, exe: its own software */
} Unit;
const Unit* unit(void);
int unit_named(const char* key, size_t length); /* 0: none has this key */
const char* unit_release(void);                 /* of its own software, "" when it is not a known one */
int unit_of_release(const char* release);       /* 0: not a known one */

/* ---- picture.c: a canvas of 0x00RRGGBB, pictures of 0xAARRGGBB (straight alpha), letters ---- */
typedef struct
{
    int w, h;
    uint32_t* px;
} Picture;
enum
{
    FONT_SMALL,
    FONT_BODY,
    FONT_NAME,
    FONT_TITLE
};
extern uint32_t canvas[SCREEN_W * SCREEN_H];
void draw_fill(int x, int y, int w, int h, uint32_t argb);
void draw_box(int x, int y, int w, int h, int radius, uint32_t argb);
void draw_picture(const Picture* p, int x, int y, int w, int h);
int text_width(int font, const char* s);
int text_capital(int font);
/* `s` on the baseline `y`, cut off with dots at `max` pixels; align 0 left, 1 centred on x, 2 right */
void draw_text(int font, const char* s, int x, int y, int max, int align, uint32_t rgb);
Picture* picture_fit(Picture* p, int size); /* `p`, or one of this size in its place */
void picture_free(Picture* p);
/* png.c */
Picture* png_decode(const uint8_t* data, size_t size);
Picture* png_load(const char* path);
/* bmp.c */
Picture* picture_load(const char* path); /* a BMP or a PNG that fits on the screen. NULL: the log says that it is not shown */

/* ---- screen.c: the overlay plane /dev/fb1, or a DJS-1000's main one ---- */
/* Its earlier set-up is kept in the session folder ($BM_SESSION, in RAM) until the plane is given back, so a command
 * that dies can be cleaned up after. A picture stays up between two commands: the next one draws over it. */
int screen_open(void);               /* -1: no plane, but the canvas can be drawn. 1: an earlier picture is up */
int screen_is_main(void);            /* it draws on the main plane, where programs and the unit's own software do, too */
void screen_keep(void);              /* and again now and then, while a page waits: others may have drawn over it */
void screen_present(void);           /* canvas -> the plane, at its next refresh */
uint16_t* screen_draw(int* stride);  /* a buffer in the plane's own format, then screen_show() */
void screen_show(void);
int screen_alpha(int alpha);         /* 0..255 */
int screen_capture(uint8_t* rgba);   /* what the display showed before screen_open(), bottom row first */
void screen_paint_under(void);       /* the last picture -> the main plane, so nothing flashes when ours goes */
void screen_close(int give_back);    /* 0 leaves the picture up */
int screen_give_back(void);          /* undo what an earlier command or a program left; 0 when nothing is left to undo */

/* ---- programs.c ---- */
typedef struct
{
    char id[48], name[64], description[96], source[12]; /* source: stick | official */
    char dir[PATH_LEN], exe[PATH_LEN], args[256], data[256], conf[256], prefix[256], preload[PATH_LEN], env[1024];
    char run_from[8];
    char animation[16]; /* animation= in app.ini: "vhs", or "" */
    char splash[208];   /* a picture in its folder, or "" */
    char icon_file[PATH_LEN], app_id[41], version[25];
    char needs_official[12], official_md5[33]; /* in app.ini with exe=official: the release, and the very file */
    int official, hidden, frame_receipt;
    int units; /* the units that it runs on */
    enum {KERNEL_STOCK, KERNEL_612, KERNEL_UNKNOWN} kernel; /* kernel= in app.ini: the Linux that it runs on */
    char image[208], cmdline[256]; /* for Linux 6.12: its own kernel in its folder, and more words for the kernel */
    long icon_at, size, mtime;
    int icon_w, icon_h;
} Program;
typedef struct
{
    char start[64];                /* default=: a program's id, official, last or none */
    int timeout, power_on_timeout; /* seconds until it starts: a stick that was just put in, one that was in at power-on */
    int show_official, show_settings;
    int scan_root; /* 0: a program file at the top of the stick is none */
    int wait;      /* 0: the stick does without the one of wait.c */
} Settings;
extern Program programs[MAX_PROGRAMS]; /* those of the menu, then the hidden ones */
extern int program_count;              /* those of the menu */
extern Settings settings;
void programs_find(const char* stick);
int programs_resolve(const char* spec); /* ID[@SOURCE]; -1 = none */
/* The one the menu opens at. `alone`: it may start without anybody there. `missing`: default= names none of these. */
int programs_first(const char* stick, int* alone, int* missing);
/* Writes what runner.sh needs to start it to `out`. `alone`: nobody chose it. */
int programs_choose(int index, const char* stick, const char* out, int alone);
/* Why it cannot start here, or "". `alone` as above: Linux 6.12 that did not come up three times waits for the user. */
const char* programs_refusal(int index, const char* stick, int alone);
int settings_save(const char* stick, const Settings* new, char* why, size_t size); /* default= and the two times */
int program_note(const char* path, Program* p); /* the app-info note: 0 when it has one */
int program_is_arm(const char* path, long* size, long* mtime, int* library);
Picture* program_icon(const Program* p);
void draw_icon(const Program* p, Picture* icon, int x, int y, int size);

int program_in(const char* folder, const char* id, Program* p); /* a program's folder: 0 when this unit can run it */
int program_units(const char* folder);                          /* those that its app.ini names. 0: it cannot be read */
int program_works_here(const char* stick, const char* id, Program* p); /* the menu has one with this id, for this unit */
int program_id_is_taken(const char* id);
typedef void (*IniLine)(void* to, const char* key, const char* value);
int ini_read(const char* path, IniLine use, void* to); /* key=value lines, # for a comment. -1: a value is too long */

/* ---- theme.c: how the menu looks. Colours are 0xAARRGGBB, and with 0 the thing is not drawn ---- */
#define THEME_FOLDER LAUNCHER_FOLDER "/theme"
typedef struct
{
    char title[128], help[256];
    int x, y, w, row_h, rows, gap, icon; /* the list. icon: the side of a program's, 0 for none */
    int title_x, title_y, countdown_x, countdown_y, bottom; /* where the letters stand. bottom: the messages and the help */
    uint32_t background, row, selected, text, dim, selected_text, selected_dim;
    int from_stick;
} Theme;
extern Theme theme;
extern const Theme usual_theme;
void theme_load(const char* stick); /* the launcher's own look, with what the stick has in THEME_FOLDER */
/* Behind the menu while this place of the list is chosen, or NULL. `its_own`: this program's, and not the one for all */
const Picture* theme_picture(int place, const char* id, int* its_own);
int theme_reads(void);    /* a picture is being read */
int theme_has_news(void); /* one is there that theme_picture() did not have yet */

/* ---- install/: the stick's `updates` folder ---- */
#define LAUNCHER "driftos"
#define LAUNCHER_VERSION 6 /* one more with every change to the launcher: an update never puts an older one in its place */
typedef void (*Progress)(const char* what, int permille);
typedef struct
{
    char problem[256];           /* something for the user to do, or "" */
    char news[256];              /* what was installed, or "" */
    char samples[256], pack[128]; /* a sample pack that waits for a yes, and what to call it */
} Notes;
void install_all(const char* stick, int ask_again, Progress progress, Notes* notes);
void install_samples(const char* stick, int yes, Progress progress, Notes* notes); /* the answer about notes->samples */

/* ---- wait.c: what lets the stick stay in at power-on ---- */
int stick_wait(const char* stick, int wanted); /* 0: this stick cannot have it */
enum
{
    TABLE_FINE, /* or nothing that is done about it here */
    TABLE_OLD,  /* a Mac's, with a hidden partition: it can get a plain one */
    TABLE_NEW   /* it has one now */
};
int stick_table(const char* stick, int yes); /* `yes`: write it. Before stick_wait() */

/* ---- load.c: the RAM copy, with a start animation (animation/) ---- */
int load_program(int argc, char** argv);

/* ---- linux.c: programs that bring Linux 6.12 (kernel=6.12) ---- */
#define KERNEL_FOLDER "kernel" /* on the stick: shared by every program */
#define KERNEL_NAME "zImage-sp16-dtb"
#define KERNEL_IMAGE KERNEL_FOLDER "/" KERNEL_NAME
#define KERNEL_LOADER KERNEL_FOLDER "/kexec_ram.ko"
int linux_start(int argc, char** argv);

/* ---- panel.c ---- */
typedef enum
{
    IN_TURN,
    IN_PUSH,
    IN_BACK,
    IN_HOME,
    IN_TOUCH_DOWN,
    IN_TOUCH_UP,
    IN_POWER /* the switch went off */
} InputKind;
typedef struct
{
    InputKind kind;
    int value, x, y;
} InputEvent;
int panel_open(char* info, size_t infolen);
int panel_is_open(void);
int panel_poll(InputEvent* out, int max);
int panel_frames(void); /* good frames since panel_open */
/* A file that is there once POWER was seen on in this session: from then on a switch that is off was switched off. */
void panel_power_mark(const char* path);
void panel_power_hung(void); /* the mark for the runner: POWER is off, and the kernel may not let this program end */
void panel_calibrate(const char* folder); /* the unit's settings: its touch calibration, which is only read */
int panel_power_off(void); /* POWER has been off in every frame since panel_open */
void panel_close(void);
int panel_power_state(void); /* 0 off, 2 on, 1 unreadable */
int panel_mute(void);        /* the outputs stay muted until panel_close() */
int panel_standby_now(int keep_timer, const char* frame_path, int check_power); /* 2: POWER is on. 1: did not work */
#define EXIT_POWER 76        /* the menu ended because of POWER */

/* ---- backlight.c ---- */
int backlight_wake(const char* settings_file, char* info, size_t infolen);

/* ---- stock.c ---- */
int stock_stop(void); /* not in the middle of a save, and an SP-16's with SIGKILL only. 0: none ran, -1: one stays */
int stock_running(void);
int stock_start(const char* library); /* only the DJS-1000's; returns when that failed */
int server_keep(void);
int cursor_hide(int seconds);
#endif
